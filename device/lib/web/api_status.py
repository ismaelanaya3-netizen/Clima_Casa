# api_status.py — GET /api/status (diagnóstico). Se importa en cada petición
# desde web.api y se descarga en seguida (core.lazy): su código (~3 KB) vive
# solo mientras se transmite la respuesta. Lee los objetos compartidos de
# web.api (setup()); bootinfo y events también se cargan y se descargan aquí.
import json

import config
from core import clock, timeutil
from core.channels import format_mac
from core.lazy import unload
from system import health, log
from web import api as A
from web.jsonstream import Lazy, chunks

_JSON = "application/json"


def _sensors(now_ms):
    out = []
    for s in A.table.values():
        c = A.channels.by_mac(s.mac)
        out.append({
            "mac": format_mac(s.mac),
            "channel": c.id if c is not None else None,
            "rssi": s.rssi,
            "last_rx_s": (now_ms - s.last_rx_ms) // 1000,
            "packets": s.packets,
            "adverts": s.adverts,
            "bat": s.battery,
            "voltage_mv": s.voltage_mv,
            "jumps": s.jumps,
            "confirming": s.confirming,
        })
    return out


def _rtd():
    if A.rtd is None:
        return A.rtd_state
    now = clock.ms()
    return [r.as_dict(now) for r in A.rtd]


def _storage():
    store = A.store
    if store is None:
        return None
    st = store.stats()
    cur = store.cursor()
    st["cursor"] = cur or None
    st["pending"] = store.count_after(cur)
    return st


def _ble_min(scanner):
    """Capturas por sensor y por minuto (ver ble/capture.py)."""
    pm = scanner.per_min
    ble = [c for c in A.channels.items if c.kind == "ble"]
    rows = []
    if pm is not None:
        for m, a, b, i, per in pm.rows():
            sensors = {}
            for k, (n, g) in enumerate(per):
                if k < len(ble):
                    if ble[k].mac is not None or n:      # asignado (aunque sea 0) o con datos
                        sensors[ble[k].id] = [n, g if n else None]
                elif n:
                    sensors["otros"] = [n, g if n else None]
            rows.append({"t": scanner.minute_label(m), "all": a, "bthome": b, "idf_min": i,
                         "sensors": sensors})
    return {"scan_interval_ms": config.BLE_SCAN_INTERVAL_US // 1000,
            "scan_window_ms": config.BLE_SCAN_WINDOW_US // 1000,
            "note": "sensors: [anuncios, hueco_max_s]; all: anuncios de cualquier dispositivo",
            "rows": rows}


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _firmware():
    """Firmware propio (clima_build congelado, 0.7.0) o genérico, y si /lib lo tapa."""
    import sys

    try:
        import clima_build as b

        r = {"frozen": True, "version": b.FW_VERSION, "commit": b.COMMIT, "dirty": b.DIRTY,
             "date": b.DATE}
        unload("clima_build")
    except ImportError:
        r = {"frozen": False}
    p = sys.path
    r["micropython"] = "%d.%d.%d" % tuple(sys.implementation.version[:3])
    r["override"] = ".frozen" in p and "/lib" in p and p.index("/lib") < p.index(".frozen")
    return r


def _status_items():
    """Pares (sección, valor) de /api/status, calculados uno a uno."""
    # Módulos con hardware: se importan aquí para que latest() sea probable en CPython.
    from ble import scanner
    from system import ntp, wifi
    from web import server

    yield "fw", config.FW_VERSION
    yield "firmware", _firmware()
    yield "uptime_s", clock.uptime_s()
    from system import bootview

    r = bootview.as_dict()
    unload("system.bootview")
    r.update(hw=health.hw, app=health.app, unexpected=health.unexpected())
    yield "reset", r
    r = None
    m = health.snapshot()
    m["growths"] = health.growths
    m["stages"] = [{"stage": n, "gc_free": g, "idf_free": i, "idf_largest": b, "gc_heap_est": h}
                   for n, g, i, b, h in health.stages]
    m["marks"] = health.marks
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
    ble["sensors"] = len(A.table)
    yield "ble", ble
    ble = None
    yield "ble_min", _ble_min(scanner)
    yield "sensors", _sensors(clock.ms())
    yield "rtd", _rtd()
    yield "http", server.stats()
    yield "storage", _storage()
    from sync import trigger

    live = trigger.live_last or _read_json("/sync_live.json")
    yield "sync", {"enabled": config.SYNC_ENABLED, "dry_run": config.SYNC_DRY_RUN,
                   "verify": config.SYNC_TLS_VERIFY, "mode": config.SYNC_MODE,
                   "last": trigger.last, "live": live, "live_busy": trigger.live_busy,
                   "live_fails": trigger.live_fails}
    live = None
    try:
        from alerts import engine, outbox

        a = engine.state()
        a.update(enabled=config.TG_ENABLED, quiet=[config.QUIET_START_H, config.QUIET_END_H],
                 summary_at=list(config.SUMMARY_AT_H), silenced=len(engine.silenced()),
                 outbox=outbox.pending())
    finally:
        for m in ("alerts.engine", "alerts.outbox", "alerts"):   # nada residente (0.8.1)
            unload(m)
    yield "alerts", a                  # fase 5 (0.8.0)
    a = None
    import sys

    t = sys.modules.get("sync.tlstest")    # no se carga solo para /api/status
    yield "tlstest", t.last() if t else _read_json("/tlstest.json")
    from system import console

    yield "console", console.stats()
    from system import events

    ev = events.recent()
    unload("system.events")
    yield "boot_events", ev
    ev = None
    yield "events", [{"up": u, "ts": t or None, "lvl": log.level_name(lv), "msg": msg}
                     for u, t, lv, msg in log.events()]


def status(_req):
    return 200, _JSON, chunks(Lazy(_status_items), 3), A._HDR
