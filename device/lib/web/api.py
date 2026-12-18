# api.py — Rutas JSON:
#   GET  /api/latest    último valor por canal (v1: contrato con el Roku "Clima TV";
#                       solo se AGREGAN campos, nunca se quitan ni renombran)
#   GET  /api/history   serie de 5 min por partes (core/history)
#   GET  /api/channels  canales, calibración y umbrales (core/settings)
#   POST /api/config    cambia nombres, MAC, offsets y umbrales (con token)
#   GET  /api/status    diagnóstico (web/api_status, cargado solo al pedirlo)
#
# app.py llama a setup() con los objetos compartidos. Las rutas devuelven
# (status, content_type, cuerpo, cabeceras_extra) para web.server; el cuerpo
# es un generador de trozos JSON (web.jsonstream): no se arma un string grande
# y /api/status calcula cada sección justo antes de enviarla.

import json

import config
from core import clock, timeutil
from core.channels import SENSOR_RANGE
from core.lazy import unload
from core.latest import build_latest
from storage import record
from system import log
from web.jsonstream import chunks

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


def status(req):
    from web import api_status     # bajo demanda (~3 KB): el generador lo retiene

    unload("web.api_status")       # mientras transmite; se libera al terminar
    return api_status.status(req)


def register(routes, post_routes):
    routes["/api/latest"] = latest
    routes["/api/status"] = status
    routes["/api/history"] = history_route
    routes["/api/channels"] = channels_route
    post_routes["/api/config"] = config_route
