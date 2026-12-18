# wifi.py — WiFi en modo estación con reconexión y backoff (tarea asyncio).
#
# El SSID se usa EXACTO (la red de la casa termina en espacio: "IA-KJ "); al
# conectar se registra su largo para detectar un espacio faltante. El ahorro
# de energía del módem queda en su valor por defecto (encendido), necesario
# para que WiFi y BLE convivan.
import asyncio

import network

import config
from core import clock
from system import log

IDLE, CONNECTING, CONNECTED, BACKOFF = "idle", "connecting", "connected", "backoff"
state = IDLE
connects = 0
_wlan = None

_STATUS = {}
for _n in ("STAT_IDLE", "STAT_CONNECTING", "STAT_WRONG_PASSWORD", "STAT_NO_AP_FOUND",
           "STAT_CONNECT_FAIL", "STAT_GOT_IP", "STAT_BEACON_TIMEOUT", "STAT_ASSOC_FAIL",
           "STAT_HANDSHAKE_TIMEOUT"):
    _v = getattr(network, _n, None)
    if _v is not None:
        _STATUS[_v] = _n[5:].lower()


def connected():
    return _wlan is not None and _wlan.isconnected()


def ip():
    if not connected():
        return None
    try:
        return _wlan.ipconfig("addr4")[0]     # MicroPython ≥1.24
    except (AttributeError, ValueError, OSError, TypeError):
        return _wlan.ifconfig()[0]


def rssi():
    try:
        return _wlan.status("rssi") if connected() else None
    except Exception:  # noqa: BLE001
        return None


def reconnects():
    return connects - 1 if connects > 0 else 0


def _status_text():
    try:
        s = _wlan.status()
    except Exception:  # noqa: BLE001
        return "?"
    return "%s (%s)" % (_STATUS.get(s, "?"), s)


def init(txpower=None, stage=None):
    """Enciende la radio (síncrono) para que mem.stage("wifi") mida su costo.

    txpower: potencia máxima de transmisión en dBm (modo degradado ante un ciclo
    de reinicios; menos corriente en los picos de TX). None = la de fábrica.
    stage: bootstate.stage, para que un reinicio aquí diga en qué paso fue
    (wifi.act = active(True): calibración de RF, el pico de corriente mayor)."""
    global _wlan
    if _wlan is not None:
        return
    stage = stage or (lambda name: None)
    try:
        network.hostname(config.HOSTNAME)
    except Exception:  # noqa: BLE001 — no todas las versiones lo exponen
        pass
    _wlan = network.WLAN(network.STA_IF)
    stage("wifi.act")
    _wlan.active(True)
    if txpower is not None:
        stage("wifi.tx")
        try:
            _wlan.config(txpower=txpower)
            log.warn("wifi", "potencia de TX limitada a %s dBm", txpower)
        except Exception as e:  # noqa: BLE001
            log.error("wifi", "no se pudo limitar la potencia de TX: %r", e)


async def task(ssid, password):
    global state, connects
    init()
    backoff = config.WIFI_BACKOFF_MIN_S

    while True:
        if _wlan.isconnected():
            if state != CONNECTED:
                state = CONNECTED
                connects += 1
                backoff = config.WIFI_BACKOFF_MIN_S
                log.info("wifi", "conectado: IP %s, RSSI %s dBm%s", ip(), rssi(),
                         " (reconexión)" if connects > 1 else "")
            await asyncio.sleep(2)
            continue

        if state == CONNECTED:
            log.warn("wifi", "desconectado: %s", _status_text())

        state = CONNECTING
        log.info("wifi", 'conectando a "%s" (%d caracteres)…', ssid, len(ssid))
        try:
            _wlan.disconnect()
        except Exception:  # noqa: BLE001
            pass
        try:
            _wlan.connect(ssid, password)
        except OSError as e:
            log.error("wifi", "connect() falló: %s", e)
        t0 = clock.ms()
        while not _wlan.isconnected() and clock.ms() - t0 < config.WIFI_CONNECT_TIMEOUT_S * 1000:
            await asyncio.sleep_ms(250)
        if _wlan.isconnected():
            continue

        state = BACKOFF
        log.warn("wifi", "sin conexión tras %d s: %s; reintento en %d s",
                 config.WIFI_CONNECT_TIMEOUT_S, _status_text(), backoff)
        try:
            _wlan.disconnect()
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, config.WIFI_BACKOFF_MAX_S)
