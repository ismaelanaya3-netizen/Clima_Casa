# api.py — Rutas JSON:
#   GET  /api/latest    último valor por canal (v1: contrato con el Roku "Clima TV";
#                       solo se AGREGAN campos, nunca se quitan ni renombran)
#   GET  /api/history   serie de 5 min por partes (core/history)
#   GET  /api/channels  canales, calibración y umbrales (core/settings)
#   POST /api/config    cambia nombres, MAC, offsets y umbrales (con token)
#   GET  /api/status    diagnóstico
#
# app.py llama a setup() con los objetos compartidos. Las rutas devuelven
# (status, content_type, cuerpo, cabeceras_extra) para web.server; el cuerpo
# es un generador de trozos JSON (web.jsonstream): no se arma un string grande
# y /api/status calcula cada sección justo antes de enviarla.

import json

import config
from core import clock, timeutil
from core.channels import SENSOR_RANGE, format_mac
from core.lazy import unload
from core.latest import build_latest
from storage import record
from system import health, log
from web.jsonstream import Lazy, chunks

_JSON = "application/json"
_HDR = [("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")]

channels = None
table = None
store = None        # storage.store.Store; None = sin almacenamiento
th = None           # umbrales vigentes (dict); core.settings se carga solo al usarlo
settings_path = "/config.json"
rtd = None          # lista de rtd.manager.RtdChannel; None = sin PT100
rtd_state = "not_started"


def setup(chs, sensor_table, rtd_samples=None, data_store=None, user_settings=None):
    """user_settings: el core.settings.Settings ya cargado (se toman sus umbrales
    y su ruta; el objeto no se guarda) o directamente el dict de umbrales."""
    global channels, table, rtd, store, th, settings_path
    channels = chs
    table = sensor_table
    rtd = rtd_samples
    store = data_store
    th = getattr(user_settings, "th", user_settings)
    settings_path = getattr(user_settings, "path", settings_path)


def _settings():
    """Settings sobre los canales y umbrales vigentes (importa core.settings)."""
    from core.settings import Settings

    return Settings(settings_path, channels, th)


def latest_dict():
    return build_latest(channels, table, rtd, clock.ms(), timeutil.now_unix(),
                        clock.uptime_s(), config.SENSOR_STALE_S, config.EXTERIOR_ID)


def latest(_req):
    return 200, _JSON, chunks(latest_dict(), 2), _HDR


def _err(status, msg):
    return status, _JSON, json.dumps({"error": msg}), _HDR


def history_route(req):
    if store is None:
        return _err(503, "sin almacenamiento")
    from core import history     # bajo demanda: el generador lo retiene mientras transmite

    unload("core.history")         # se libera cuando termina la respuesta
    last = store.last()
    try:
        ids, frm, to, step = history.parse_args(
            req.query, timeutil.now_unix(), record.ts_of(last) if last else 0, config.HISTORY_MAX_DAYS,
            config.AGG_WINDOW_S)
        cols = history.columns(channels, ids)
    except ValueError as e:
        return _err(400, str(e))
    recs = store.iter_range(frm, to)
    return 200, _JSON, history.stream(recs, store.n_ble, store.n_rtd, cols, frm, to, step,
                                      config.TZ_OFFSET_S), _HDR


def channels_route(_req):
    d = _settings().as_dict()
    unload("core.settings")
    d["list"] = [{"id": c.id, "kind": c.kind,
                  "rtd": c.rtd_index if c.kind == "rtd" else None} for c in channels.items]
    d["exterior"] = config.EXTERIOR_ID
    d["baby"] = config.BABY_ID
    d["step_s"] = config.AGG_WINDOW_S
    d["history_max_days"] = config.HISTORY_MAX_DAYS
    d["tz_offset_s"] = config.TZ_OFFSET_S
    d["sensor_range"] = SENSOR_RANGE
    return 200, _JSON, chunks(d, 2), _HDR


def _token_ok(req):
    try:
        import secrets

        want = getattr(secrets, "API_TOKEN", "")
    except ImportError:
        want = ""
    if not want or want == "cambiar-este-token":
        return None             # sin token configurado: edición deshabilitada
    got = req.headers.get("x-token", "")
    auth = req.headers.get("authorization", "")
    if auth[:7].lower() == "bearer ":
        got = auth[7:].strip()
    if len(got) != len(want):
        return False
    diff = 0
    for a, b in zip(got, want):
        diff |= ord(a) ^ ord(b)
    return diff == 0


def config_route(req):
    ok = _token_ok(req)
    if ok is None:
        return _err(403, "falta API_TOKEN en secrets.py")
    if not ok:
        log.warn("web", "POST /api/config con token inválido")
        return _err(401, "token inválido")
    try:
        d = json.loads(req.body)
    except ValueError:
        return _err(400, "JSON inválido")
    global th
    s = _settings()
    try:
        s.update(d)
        th = s.th
    except ValueError as e:
        return _err(400, str(e))
    except OSError as e:
        return _err(500, "no se pudo guardar: %r" % e)
    finally:
        s = None
        unload("core.settings")
    log.info("web", "configuración actualizada (/config.json)")
    return channels_route(req)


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
            "jumps": s.jumps,
        })
    return out


def _rtd():
    if rtd is None:
        return rtd_state
    now = clock.ms()
    return [r.as_dict(now) for r in rtd]


def _storage():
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
    ble = [c for c in channels.items if c.kind == "ble"]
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


def _status_items():
    """Pares (sección, valor) de /api/status, calculados uno a uno."""
    # Módulos con hardware: se importan aquí para que latest() sea probable en CPython.
    from ble import scanner
    from system import ntp, wifi
    from web import server

    yield "fw", config.FW_VERSION
    yield "uptime_s", clock.uptime_s()
    from system import bootinfo

    r = bootinfo.as_dict()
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
    ble["sensors"] = len(table)
    yield "ble", ble
    ble = None
    yield "ble_min", _ble_min(scanner)
    yield "sensors", _sensors(clock.ms())
    yield "rtd", _rtd()
    yield "http", server.stats()
    yield "storage", _storage()
    from sync import trigger

    yield "sync", {"enabled": config.SYNC_ENABLED, "dry_run": config.SYNC_DRY_RUN,
                   "verify": config.SYNC_TLS_VERIFY, "last": trigger.last}
    import sys

    t = sys.modules.get("sync.tlstest")    # no se carga solo para /api/status
    yield "tlstest", t.last() if t else _read_json("/tlstest.json")
    from system import console, events

    yield "console", console.stats()
    yield "boot_events", events.recent()
    yield "events", [{"up": u, "ts": t or None, "lvl": log.level_name(lv), "msg": msg}
                     for u, t, lv, msg in log.events()]


def status(_req):
    return 200, _JSON, chunks(Lazy(_status_items), 3), _HDR


def register(routes, post_routes):
    routes["/api/latest"] = latest
    routes["/api/status"] = status
    routes["/api/history"] = history_route
    routes["/api/channels"] = channels_route
    post_routes["/api/config"] = config_route
