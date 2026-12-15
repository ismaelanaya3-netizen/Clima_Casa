# api.py — Rutas JSON: /api/latest (v1, contrato con Roku) y /api/status.
#
# app.py llama a setup() con los objetos compartidos. Las rutas devuelven
# (status, content_type, cuerpo, cabeceras_extra) para web.server.
import json

import config
from core import clock, timeutil
from core.channels import format_mac
from core.latest import build_latest
from system import log, mem, reset

_JSON = "application/json"
_HDR = [("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")]

channels = None
table = None
rtd = None          # lista de RtdSample (M2); None = aún sin PT100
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
    return 200, _JSON, json.dumps(latest_dict()), _HDR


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
    out = []
    for i, r in enumerate(rtd):
        out.append({"index": i, "valid": r.valid,
                    "t": round(r.temp_c100 / 100, 2) if r.valid else None,
                    "age_s": (now - r.last_ms) // 1000 if r.last_ms else None})
    return out


def status_dict():
    # Módulos con hardware: se importan aquí para que latest() sea probable en CPython.
    from ble import scanner
    from system import ntp, wifi
    from web import server

    now_ms = clock.ms()
    ts = timeutil.now_unix()
    m = mem.snapshot()
    m["stages"] = [{"stage": n, "gc_free": g, "idf_free": i} for n, g, i in mem.stages]
    ble = scanner.stats.as_dict()
    ble["paused"] = scanner.paused()
    ble["sensors"] = len(table)
    return {
        "fw": config.FW_VERSION,
        "uptime_s": clock.uptime_s(),
        "reset": {"hw": reset.hw, "app": reset.app, "unexpected": reset.unexpected()},
        "mem": m,
        "wifi": {"state": wifi.state, "connected": wifi.connected(), "ip": wifi.ip(),
                 "rssi": wifi.rssi(), "reconnects": wifi.reconnects()},
        "time": {"valid": ts != 0, "ts": ts or None,
                 "local": timeutil.format_iso(ts, config.TZ_OFFSET_S) if ts else None,
                 "last_ntp": ntp.last_sync or None, "ntp_syncs": ntp.syncs},
        "ble": ble,
        "sensors": _sensors(now_ms),
        "rtd": _rtd(),
        "http": server.stats(),
        "events": [{"up": u, "ts": t or None, "lvl": log.level_name(lv), "msg": msg}
                   for u, t, lv, msg in log.events()],
    }


def status(_req):
    return 200, _JSON, json.dumps(status_dict()), _HDR


def register(routes):
    routes["/api/latest"] = latest
    routes["/api/status"] = status
