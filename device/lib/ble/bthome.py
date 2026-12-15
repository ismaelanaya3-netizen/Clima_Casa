# bthome.py — Decodificador BTHome v2 sin cifrar (Python puro: MicroPython
# v1.22.1 y CPython).
#
# Entrada: Service Data del UUID 0xFCD2 SIN el UUID (empieza por el byte de
# información del dispositivo):
#   bit 0    cifrado (1 → se descarta)
#   bit 2    envío por evento (trigger based)
#   bits 5-7 versión (debe ser 2)
# Siguen objetos [id][dato]. En v2 los objetos NO llevan longitud: se toma de
# una tabla por id, generada desde MEAS_TYPES de Bluetooth-Devices/bthome-ble
# (const.py, commit 6dc1221, 2026-12-14). Excepción: 0x3B (comando), 0x53
# (texto) y 0x54 (raw) llevan un byte de longitud. Ante un id desconocido se
# corta el paquete (no se sabe cuánto avanzar) y se conservan los valores ya
# leídos. Si un objeto se repite, vale la primera aparición.
#
# Nota de compatibilidad: int.from_bytes de MicroPython 1.22 no acepta
# signed=…; los enteros con signo se leen con struct.
import struct

SERVICE_UUID = 0xFCD2

OK = 0
UNKNOWN_OBJECT = 1   # cortado en un id desconocido; lo anterior es válido
TRUNCATED = 2        # un objeto se sale del buffer; lo anterior es válido
EMPTY = 3
BAD_VERSION = 4
ENCRYPTED = 5
STATUS_NAMES = ("ok", "unknown_object", "truncated", "empty", "bad_version", "encrypted")

_UNKNOWN = 0
_VAR = 0xFF

_GROUPS = (
    (1, (0x00, 0x01, 0x09, 0x0F, 0x10, 0x11, 0x15, 0x16, 0x17, 0x18, 0x19,
         0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x24,
         0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F,
         0x3A, 0x46, 0x57, 0x58, 0x59, 0x60, 0x64, 0x65, 0x67)),
    (2, (0x02, 0x03, 0x06, 0x07, 0x08, 0x0C, 0x0D, 0x0E, 0x12, 0x13, 0x14,
         0x3C, 0x3D, 0x3F, 0x40, 0x41, 0x43, 0x44, 0x45, 0x47, 0x48, 0x49,
         0x4A, 0x51, 0x52, 0x56, 0x5A, 0x5D, 0x5E, 0x5F, 0x61, 0x66, 0xF0)),
    (3, (0x04, 0x05, 0x0A, 0x0B, 0x42, 0x4B, 0xF2)),
    (4, (0x3E, 0x4C, 0x4D, 0x4E, 0x4F, 0x50, 0x55, 0x5B, 0x5C, 0x62, 0x63, 0xF1)),
    (_VAR, (0x3B, 0x53, 0x54)),
)


def _build_table():
    t = bytearray(256)  # 0 = desconocido
    for length, ids in _GROUPS:
        for i in ids:
            t[i] = length
    return bytes(t)


_LEN = _build_table()


def object_length(obj_id):
    """>0 longitud fija · 0xFF variable (lleva byte de largo) · 0 desconocido."""
    return _LEN[obj_id]


def usable(status):
    return status <= TRUNCATED


class Reading:
    """Valores leídos. None = el paquete no traía ese objeto."""

    def __init__(self):
        self.packet_id = None
        self.battery = None      # %
        self.temp_c100 = None    # °C × 100
        self.hum_p100 = None     # % × 100
        self.voltage_mv = None
        self.trigger = False
        self.objects = 0

    def has_measurement(self):
        return (self.temp_c100 is not None or self.hum_p100 is not None
                or self.battery is not None or self.voltage_mv is not None)


def _store(obj_id, data, p, r):
    if obj_id == 0x00:
        if r.packet_id is None:
            r.packet_id = data[p]
    elif obj_id == 0x01:
        if r.battery is None:
            r.battery = data[p]
    elif obj_id == 0x02:
        if r.temp_c100 is None:
            r.temp_c100 = struct.unpack_from("<h", data, p)[0]
    elif obj_id == 0x03:
        if r.hum_p100 is None:
            r.hum_p100 = struct.unpack_from("<H", data, p)[0]
    elif obj_id == 0x0C:
        if r.voltage_mv is None:
            r.voltage_mv = struct.unpack_from("<H", data, p)[0]


def parse(data):
    """Devuelve (estado, Reading). data: bytes/bytearray/memoryview."""
    r = Reading()
    n = len(data) if data is not None else 0
    if n < 1:
        return EMPTY, r
    info = data[0]
    if info & 0x01:
        return ENCRYPTED, r
    if (info >> 5) & 0x07 != 2:
        return BAD_VERSION, r
    r.trigger = bool(info & 0x04)

    pos = 1
    while pos < n:
        obj_id = data[pos]
        flen = _LEN[obj_id]
        if flen == _UNKNOWN:
            return UNKNOWN_OBJECT, r
        if flen == _VAR:
            if pos + 1 >= n:
                return TRUNCATED, r
            lb = data[pos + 1]
            start = pos + 2
            # 0x3B (comando): 5 bits bajos = largo de argumentos + 1 de opcode.
            length = 1 + (lb & 0x1F) if obj_id == 0x3B else lb
        else:
            start = pos + 1
            length = flen
        if start + length > n:
            return TRUNCATED, r
        _store(obj_id, data, start, r)
        r.objects += 1
        pos = start + length
    return OK, r


def find_service_data(adv, uuid=SERVICE_UUID):
    """Busca un AD 0x16 (Service Data, UUID de 16 bits) en un anuncio crudo.

    Devuelve (inicio, largo) de los bytes que siguen al UUID, o None. No
    reserva memoria: sirve dentro de la IRQ de BLE.
    """
    n = len(adv)
    pos = 0
    lo = uuid & 0xFF
    hi = uuid >> 8
    while pos < n:
        ad_len = adv[pos]
        if ad_len == 0 or pos + 1 + ad_len > n:
            return None
        if adv[pos + 1] == 0x16 and ad_len >= 3 and adv[pos + 2] == lo and adv[pos + 3] == hi:
            return pos + 4, ad_len - 3
        pos += 1 + ad_len
    return None
