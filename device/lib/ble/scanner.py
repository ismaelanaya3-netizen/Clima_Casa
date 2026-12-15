# scanner.py — Escaneo BLE pasivo de anuncios BTHome (UUID 0xFCD2).
#
# La IRQ de bluetooth solo busca el Service Data FCD2 (sin reservar memoria) y
# copia MAC, RSSI y datos a un anillo preasignado de config.BLE_RING_SLOTS
# ranuras. La tarea asyncio vacía el anillo cada 200 ms, decodifica con
# bthome.parse y actualiza la SensorTable. Si el anillo se llena, el anuncio
# se descarta y se cuenta en "dropped" (pvvx repite cada medición varias veces).
#
# pause()/resume(): detiene/reanuda el escaneo (gap_scan(None)); NimBLE sigue
# activo y conserva su memoria.
# power_off()/power_on(): apaga/enciende BLE (active(False/True)); libera la
# memoria de NimBLE en ESP-IDF. Lo usan la sonda TLS y (tentativo) la fase 5.
import asyncio

import bluetooth

import config
from ble import bthome
from core import clock
from system import log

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
_paused = False
_powered = False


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


def start(sensor_table):
    global _ble, table, _powered
    table = sensor_table
    _ble = bluetooth.BLE()
    _ble.active(True)
    _ble.irq(_irq)
    _powered = True
    _start_scan()
    log.info("ble", "escaneo pasivo: intervalo %d ms, ventana %d ms",
             config.BLE_SCAN_INTERVAL_US // 1000, config.BLE_SCAN_WINDOW_US // 1000)


def pause():
    global _paused, _scanning
    _paused = True
    if _ble is not None and _scanning:
        _ble.gap_scan(None)
        _scanning = False


def resume():
    global _paused
    if not _powered:
        power_on()
        return
    _paused = False
    if _ble is not None and not _scanning:
        _start_scan()


def paused():
    return _paused


def powered():
    return _powered


def power_off():
    """Apaga BLE por completo (libera NimBLE). La tarea no relanza el escaneo."""
    global _powered, _scanning, _paused
    _paused = True
    if _ble is None or not _powered:
        return
    try:
        if _scanning:
            _ble.gap_scan(None)
    except OSError:
        pass
    _scanning = False
    _ble.active(False)
    _powered = False


def power_on():
    """Enciende BLE y reanuda el escaneo."""
    global _powered, _paused
    if _ble is None:
        return
    if not _powered:
        _ble.active(True)
        _ble.irq(_irq)
        _powered = True
    _paused = False
    if not _scanning:
        _start_scan()


def _drain(now_ms):
    global _tail
    while _tail != _head:
        slot = _ring[_tail]
        mac = bytes(slot[0:6])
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


async def task():
    while True:
        _drain(clock.ms())
        if not _paused and _powered and not _scanning and _ble is not None:
            stats.restarts += 1
            log.warn("ble", "el escaneo se detuvo; relanzando")
            try:
                _start_scan()
            except OSError as e:
                log.error("ble", "gap_scan falló: %s", e)
        await asyncio.sleep_ms(200)
