# scanner.py — Escaneo BLE pasivo de anuncios BTHome (UUID 0xFCD2).
#
# La IRQ de bluetooth solo busca el Service Data FCD2 (sin reservar memoria) y
# copia MAC, RSSI y datos a un anillo preasignado de config.BLE_RING_SLOTS
# ranuras. La tarea asyncio vacía el anillo cada 200 ms, decodifica con
# bthome.parse y actualiza la SensorTable. Si el anillo se llena, el anuncio
# se descarta y se cuenta en "dropped" (pvvx repite cada medición varias veces).
#
# BLE se enciende UNA vez por arranque y nunca se apaga: en MicroPython
# v1.22.1, alternar active(False)/active(True) colgó la tarjeta (Guru
# Meditation) al tercer ciclo en todas las pruebas de la sonda TLS. Los envíos
# HTTPS se hacen en un arranque aparte sin BLE (sync/runner.py).
import asyncio

import bluetooth

import config
from ble import bthome
from core import clock, timeutil
from system import health, log

_IRQ_SCAN_RESULT = 5
_IRQ_SCAN_DONE = 6

_SLOT = 40               # 6 MAC + 1 RSSI + 1 largo + 31 datos (+1)
_MAX_DATA = _SLOT - 8

table = None
_ble = None
_ring = [bytearray(_SLOT) for _ in range(config.BLE_RING_SLOTS)]
_head = 0                # próxima ranura que escribe la IRQ
_tail = 0                # próxima ranura que lee la tarea
_scanning = False


class Stats:
    def __init__(self):
        self.adverts = 0       # anuncios vistos (cualquier dispositivo)
        self.bthome = 0        # con Service Data FCD2
        self.packets = 0       # paquetes nuevos aplicados
        self.duplicates = 0    # mismo packet id
        self.encrypted = 0
        self.invalid = 0       # versión mala / vacío
        self.partial = 0       # objeto desconocido o truncado (se usa lo leído)
        self.dropped = 0       # anillo lleno
        self.restarts = 0      # el escaneo se detuvo solo y se relanzó

    def as_dict(self):
        return {"adverts": self.adverts, "bthome": self.bthome, "packets": self.packets,
                "duplicates": self.duplicates, "encrypted": self.encrypted,
                "invalid": self.invalid, "partial": self.partial,
                "dropped": self.dropped, "restarts": self.restarts}


stats = Stats()
per_min = None          # capture.PerMinute: capturas por sensor y minuto (se crea en start)
slot_of = None          # mac (bytes) → ranura del canal BLE o None (sin asignar)
_TICK_LOOPS = 25                               # muestreo cada 25 × 200 ms = 5 s


def _irq(event, data):
    global _head, _scanning
    if event == _IRQ_SCAN_RESULT:
        _addr_type, addr, _adv_type, rssi, adv = data
        stats.adverts += 1
        found = bthome.find_service_data(adv)
        if found is None:
            return
        stats.bthome += 1
        nxt = (_head + 1) % len(_ring)
        if nxt == _tail:
            stats.dropped += 1
            return
        start, length = found
        if length > _MAX_DATA:
            length = _MAX_DATA
        slot = _ring[_head]
        slot[0:6] = addr
        slot[6] = rssi & 0xFF
        slot[7] = length
        slot[8:8 + length] = adv[start:start + length]
        _head = nxt
    elif event == _IRQ_SCAN_DONE:
        _scanning = False


def _start_scan():
    global _scanning
    # duration 0 = indefinido; active=False = escaneo pasivo (sin SCAN_REQ).
    _ble.gap_scan(0, config.BLE_SCAN_INTERVAL_US, config.BLE_SCAN_WINDOW_US, False)
    _scanning = True


_paused = False


def pause():
    """Detiene el escaneo (envío TLS en vivo: más tiempo de aire para el WiFi y
    menos basura en el montón). task() no lo relanza hasta resume()."""
    global _paused, _scanning
    if _ble is None or _paused:
        return
    _paused = True
    try:
        _ble.gap_scan(None)
    except OSError as e:
        log.warn("ble", "no se pudo pausar el escaneo: %s", e)
    _scanning = False


def resume():
    global _paused
    if not _paused:
        return
    _paused = False
    try:
        _start_scan()
    except OSError as e:          # task() lo reintenta (cuenta como reinicio)
        log.error("ble", "gap_scan al reanudar falló: %s", e)


def start(sensor_table, mac_to_slot=None, n_slots=0):
    global _ble, table, per_min, slot_of
    table = sensor_table
    slot_of = mac_to_slot
    if config.BLE_PERMIN_KEEP:     # ble.capture (~1.5 KB) solo si está activado
        from ble.capture import PerMinute

        per_min = PerMinute(config.BLE_PERMIN_KEEP, n_slots)
    _ble = bluetooth.BLE()
    _ble.active(True)
    _ble.irq(_irq)
    _start_scan()
    log.info("ble", "escaneo pasivo: intervalo %d ms, ventana %d ms",
             config.BLE_SCAN_INTERVAL_US // 1000, config.BLE_SCAN_WINDOW_US // 1000)


def _drain(now_ms):
    global _tail
    while _tail != _head:
        slot = _ring[_tail]
        mac = bytes(slot[0:6])
        if per_min is not None:
            per_min.seen(slot_of(mac) if slot_of is not None else None, now_ms)
        rssi = slot[6] - 256 if slot[6] > 127 else slot[6]
        status, reading = bthome.parse(memoryview(slot)[8:8 + slot[7]])
        _tail = (_tail + 1) % len(_ring)
        if status == bthome.ENCRYPTED:
            stats.encrypted += 1
            continue
        if not bthome.usable(status):
            stats.invalid += 1
            continue
        if status != bthome.OK:
            stats.partial += 1
        if table.update(mac, rssi, reading, now_ms):
            stats.packets += 1
        else:
            stats.duplicates += 1


def summary():
    return "BLE: %d anuncios, %d BTHome, %d nuevos, %d dup, %d perdidos, %d sensores" % (
        stats.adverts, stats.bthome, stats.packets, stats.duplicates, stats.dropped,
        len(table) if table is not None else 0)


def minute_now():
    """Minuto para las filas por minuto: epoch // 60, o −(minutos de uptime) sin hora."""
    ts = timeutil.now_unix()
    return ts // 60 if ts else -(clock.uptime_s() // 60) - 1


def minute_label(m):
    if m < 0:
        return "+%dmin" % (-m - 1)
    return timeutil.format_hms(m * 60, config.TZ_OFFSET_S)[:5]


def _tick():
    if per_min is None:
        return
    try:
        free = health.idf()[0]
    except Exception:  # noqa: BLE001
        free = None
    per_min.tick(minute_now(), stats.adverts, stats.bthome, free)


async def task():
    n = 0
    while True:
        _drain(clock.ms())
        n += 1
        if n >= _TICK_LOOPS:
            n = 0
            _tick()
        if not _scanning and _ble is not None and not _paused:
            stats.restarts += 1
            log.warn("ble", "el escaneo se detuvo; relanzando")
            try:
                _start_scan()
            except OSError as e:
                log.error("ble", "gap_scan falló: %s", e)
        await asyncio.sleep_ms(200)
