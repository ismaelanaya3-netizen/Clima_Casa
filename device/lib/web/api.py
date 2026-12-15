# api.py — Rutas JSON: /api/latest (v1, contrato con Roku) y /api/status.
#
# app.py llama a setup() con los objetos compartidos. Las rutas devuelven
# (status, content_type, cuerpo, cabeceras_extra) para web.server; el cuerpo
# es un generador de trozos JSON (web.jsonstream): no se arma un string grande
# y /api/status calcula cada sección justo antes de enviarla.

import config
from core import clock, timeutil
from core.channels import format_mac
from core.latest import build_latest
from system import log, mem, reset
from web.jsonstream import Lazy, chunks

_JSON = "application/json"
_HDR = [("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")]

channels = None
table = None
rtd = None          # lista de rtd.manager.RtdChannel; None = sin PT100
rtd_state = "not_started"


def setup(chs, sensor_table, rtd_samples=None):
    global channels, table, rtd
    channels = chs
    table = sensor_table
    rtd = rtd_samples


def latest_dict():
    return build_latest(channels, table, rtd, clock.ms(), timeutil.now_unix(),
                        clock.uptime_s(), config.SENSOR_STALE_S, config.EXTERIOR_ID)


def latest(_req):
    return 200, _JSON, chunks(latest_dict(), 2), _HDR


def _sensors(now_ms):
    out = []
    for s in table.values():
        c = channels.by_mac(s.mac)
        out.append({
            "mac": format_mac(s.mac),
            "channel": c.id if c is not None else None,
            "rssi": s.rssi,
            "last_rx_s": (now_ms - s.last_rx_ms) // 1000,
            "packets": s.packets,
            "adverts": s.adverts,
            "bat": s.battery,
            "voltage_mv": s.voltage_mv,
        })
    return out


def _rtd():
    if rtd is None:
        return rtd_state
    now = clock.ms()
    return [r.as_dict(now) for r in rtd]


def _status_items():
    """Pares (sección, valor) de /api/status, calculados uno a uno."""
    # Módulos con hardware: se importan aquí para que latest() sea probable en CPython.
    from ble import scanner
    from system import ntp, wifi
    from web import server

    yield "fw", config.FW_VERSION
    yield "uptime_s", clock.uptime_s()
    yield "reset", {"hw": reset.hw, "app": reset.app, "unexpected": reset.unexpected()}
    m = mem.snapshot()
    m["growths"] = mem.growths
    m["stages"] = [{"stage": n, "gc_free": g, "idf_free": i, "idf_largest": b, "gc_heap_est": h}
                   for n, g, i, b, h in mem.stages]
    m["marks"] = mem.marks
    yield "mem", m
    m = None
    yield "wifi", {"state": wifi.state, "connected": wifi.connected(), "ip": wifi.ip(),
                   "rssi": wifi.rssi(), "reconnects": wifi.reconnects()}
    ts = timeutil.now_unix()
    yield "time", {"valid": ts != 0, "ts": ts or None,
                   "local": timeutil.format_iso(ts, config.TZ_OFFSET_S) if ts else None,
                   "last_ntp": ntp.last_sync or None, "ntp_syncs": ntp.syncs,
                   "ntp_host": ntp.last_host, "ntp_failures": ntp.failures}
    ble = scanner.stats.as_dict()
    ble["paused"] = scanner.paused()
    ble["powered"] = scanner.powered()
    ble["sensors"] = len(table)
    yield "ble", ble
    ble = None
    yield "sensors", _sensors(clock.ms())
    yield "rtd", _rtd()
    yield "http", server.stats()
    if config.TLS_PROBE_ENABLED:
        from system import tlsprobe

        yield "tls_probe", tlsprobe.status()
    else:
        yield "tls_probe", {"enabled": False}
    yield "events", [{"up": u, "ts": t or None, "lvl": log.level_name(lv), "msg": msg}
                     for u, t, lv, msg in log.events()]


def status(_req):
    return 200, _JSON, chunks(Lazy(_status_items), 3), _HDR


def register(routes):
    routes["/api/latest"] = latest
    routes["/api/status"] = status
