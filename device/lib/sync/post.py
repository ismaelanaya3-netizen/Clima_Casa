# post.py — Envío a Apps Script (commit C, 0.7.3; 0.7.4): el protocolo, sin política.
# La conexión (por pasos, con diagnóstico y reintento por memoria) está en
# sync/conn.py (0.7.6).
# Lo usan el envío en vivo (sync/live.py, modo normal con BLE y web) y el modo
# envío por reinicio (sync/runner.py con SYNC_DRY_RUN = False).
#
#   1. POST a APPS_SCRIPT_URL (/exec) → 302 con Location en
#      script.googleusercontent.com (misma CA "gts": se reutiliza el contexto).
#   2. GET a esa Location → 200 con {"ok": true, "written": n, "skipped": m, …}.
#   Con ok y written + skipped = filas, el cursor pasa al ts del último registro
#   enviado. Si algo falla, el cursor no se mueve: Apps Script ignora los ts
#   repetidos, así que reintentar no duplica.
#
# Memoria (lo que pide el envío en vivo):
#   - el cuerpo se manda POR PARTES: el lote se recorre dos veces desde la flash
#     (Store.iter_after), una para el Content-Length y otra para mandarlo, por un
#     bytearray fijo (el de la respuesta); nunca está entero en RAM;
#   - la respuesta se lee con readinto() en un bytearray fijo de
#     config.SYNC_LIVE_RESP_B y la analiza sync/httpresp.py sin crear cadenas
#     (estado y Location en búferes fijos; 0.7.5); se reserva DESPUÉS del primer
#     handshake (no ocupa Python durante él); el cuerpo sale por el mismo búfer;
#   - un solo contexto TLS por envío (tlsctx.get), sin PEM retenido; con
#     Google y Telegram en el mismo envío, uno con las dos CA (0.7.7);
#   - quiet (web 503, BLE en pausa) durante TODO el envío (0.7.5): desde la
#     primera conexión hasta el final de la última respuesta;
#   - gate (envío en vivo, 0.7.4): justo antes de cada handshake se mide ESP-IDF
#     (idf_pre_hs); si es < config.SYNC_LIVE_PRE_HS_MIN, el bloque mayor <
#     SYNC_LIVE_PRE_HS_BIG_MIN o el montón de Python ya creció, se aborta SIN
#     intentarlo (res["aborted"], no es error) y live.py manda esa misma ventana
#     por el modo por reinicio.
# Sin datos reales (dry=True): POST {"token": …, "test": true}, que Code.gs
# valida sin escribir. Sin APPS_SCRIPT_URL en secrets.py, HEAD / a los hosts de
# config.SYNC_TEST_HOSTS (solo prueba TLS). tlstest elige además el camino
# (route, 0.7.6): Apps Script (2 saltos), Telegram (1, otra CA) o los dos (3).
import asyncio
import gc
import json
import time

import config
from core import timeutil
from sync import tlsctx
from sync.conn import Abort, Conn, Out, hop, resolve  # noqa: F401 (pruebas, runner)

CA = "gts"
_HOSTS = ("script.google.com", "script.googleusercontent.com")


def _url():
    try:
        import secrets

        url = getattr(secrets, "APPS_SCRIPT_URL", "") or ""
        tok = getattr(secrets, "APPS_SCRIPT_TOKEN", "") or ""
    except ImportError:
        return None, None
    if "XXXX" in url or not url.startswith("https://") or not tok:
        return None, None
    return url, tok


def split_url(url):
    """'https://host/ruta?x' → ('host', '/ruta?x')."""
    if not url.startswith("https://"):
        raise ValueError("url no https: %s" % url[:40])
    rest = url[8:]
    i = rest.find("/")
    return (rest, "/") if i < 0 else (rest[:i], rest[i:])


def host_ok(host):
    """La redirección solo puede ir a Google (misma CA, y el token no sale de ahí)."""
    return host in _HOSTS or host.endswith(".googleusercontent.com")


def _hop_res(c, res, host, st, sent, ms):
    res["bytes"] += sent
    res["hops"].append([host[:16], st, ms, c.big])   # big: bloque antes del handshake


async def _apps(c, url, length, write, res):
    """POST + redirección (mismo contexto) → dict JSON de Code.gs."""
    host, path = split_url(url)
    st, resp, sent, ms = await hop(c, host, "POST", path, (length, write))
    _hop_res(c, res, host, st, sent, ms)
    loc = resp.location() if st in (301, 302, 303, 307, 308) else None
    if loc:
        host, path = split_url(loc)
        loc = None
        if not host_ok(host):
            raise ValueError("redirección a %s" % host[:32])
        st, resp, sent, ms = await hop(c, host, "GET", path)
        _hop_res(c, res, host, st, sent, ms)
    if st != 200:
        raise ValueError("HTTP %d" % st)
    return json.loads(resp.data())


async def _ctx(c, ca, verify):
    """Contexto de la CA (fase 0 medida). tlsctx.get lo crea una sola vez.
    0.7.8: quiet ANTES (la CA se analiza con la web en 503 y BLE en pausa) y, si
    la carga falla (tlsctx.CAError: «invalid cert» puede ser memoria o algo de la
    primera vez), un reintento tras gc.collect() y SYNC_LIVE_RETRY_MS. El
    diagnóstico queda en c.ca_fail aunque el reintento salga."""
    if c.watch is not None:
        c.watch.phase(0)                 # contexto + CA
    await c.hold()
    for k in (0, 1):
        c.step = "ca"
        try:
            c.ctx = tlsctx.get(ca, verify)
            c.step = None
            c.fail = None                # el reintento salió: no es un fallo
            return
        except tlsctx.CAError as e:
            c.ca_fail = e.info
            c.failed_ca(e.info)
            if k:
                raise
            c.retries.append(["%s#%d" % (e.info["file"][7:16], e.info["cert"]), "ca",
                              e.info["err"][:24], e.info["big"]])
            gc.collect()
            await asyncio.sleep_ms(config.SYNC_LIVE_RETRY_MS)
            gc.collect()


def _tg_token():
    try:
        import secrets

        tok = getattr(secrets, "TELEGRAM_BOT_TOKEN", "") or ""
    except ImportError:
        return None
    return tok if ":" in tok and "ABC" not in tok else None


async def _tg(c, verify, res):
    """Camino de Telegram (alertas; 0.7.6), sin mandar mensajes: otra CA
    (config.SYNC_TG_CA), así que el contexto de Apps Script se libera antes.
    Con TELEGRAM_BOT_TOKEN: GET /bot…/getMe (valida el token); sin él: HEAD /.
    Si ya hay contexto (route "all": gts + godaddy, 0.7.7) se usa ese."""
    if c.ctx is None:
        await _ctx(c, config.SYNC_TG_CA, verify)
    host, tok = config.SYNC_TG_HOST, _tg_token()
    st, resp, sent, ms = await hop(c, host, "GET" if tok else "HEAD",
                                   "/bot%s/getMe" % tok if tok else "/")
    _hop_res(c, res, "telegram" if tok else host, st, sent, ms)
    if tok and (st != 200 or not resp.data().startswith(b'{"ok":true')):
        raise ValueError("telegram: HTTP %d" % st)


async def _test(c, url, tok, res):
    """POST de prueba {"token", "test": true}: Code.gs valida sin escribir."""
    b = json.dumps({"token": tok, "test": True})

    async def write(out):
        await out.put(b)

    j = await _apps(c, url, len(b), write, res)
    if not (j.get("ok") and j.get("test")):
        raise ValueError("apps: %s" % str(j.get("error"))[:40])


def cas(tg=True):
    """Las CA de SYNC_TEST_HOSTS (y la de Telegram), sin repetir y en orden."""
    out = []
    extra = ((None, config.SYNC_TG_CA),) if tg else ()
    for _h, ca in config.SYNC_TEST_HOSTS + extra:
        if ca not in out:
            out.append(ca)
    return tuple(out)


ROUTES = ("apps", "tg", "all", "head", "ca")
TG_KINDS = ("a", "b", "r")              # la cola de siempre; "p" = prueba (tlstest)


async def _flush(c, res, tgm, kinds, until):
    """Telegram tras Apps Script (0.8.0): un fallo aquí no tumba el envío de
    datos (queda en res["tg"] y la cola se reintenta en el siguiente)."""
    try:
        await tgm.flush(c, res, kinds, until)
    except Abort:
        raise
    except Exception as e:  # noqa: BLE001
        r = res.setdefault("tg", {})
        r["error"] = repr(e)[:60]
        if c.fail is not None:
            r["fail"] = c.fail


async def send(store, dry, quiet=None, watch=None, gate=False, route=None, tg=False,
               tg_only=False, tg_until=None):
    """Un lote (o la prueba sin datos). → dict de resultado; nunca lanza.
    gate=True (envío en vivo): sin memoria para el handshake → res["aborted"].
    route (solo con dry; tlstest, 0.7.6): "apps" (POST de prueba + redirección,
    2 saltos), "tg" (Telegram, 1 salto, CA godaddy), "all" (los dos: 3 saltos y
    cambio de CA, como un envío con alerta), "head" (HEAD a SYNC_TEST_HOSTS).
    None: "apps" si hay APPS_SCRIPT_URL, si no "head".
    tg (0.8.0): True = después, la cola de Telegram (si TG_ENABLED) con el mismo
    contexto (gts + godaddy); "test" = solo los mensajes de prueba, aunque
    TG_ENABLED sea False. tg_only: solo Telegram (envío urgente). tg_until:
    ticks_ms límite para empezar un mensaje (modo por reinicio)."""
    t = time.ticks_ms()
    res = {"ok": False, "dry": dry, "rows": 0, "bytes": 0, "hops": []}
    verify = config.SYNC_TLS_VERIFY
    c = Conn(quiet, watch, gate)
    try:
        if route == "ca" and dry:        # solo cargar las CA, sin red (0.7.8)
            res["mode"] = "ca"
            await _ctx(c, cas(), True)
            res["ok"] = True
            return res
        if verify and not timeutil.now_unix():
            raise ValueError("sin hora válida")  # no se valida un certificado sin hora
        want = tgm = None
        kinds = ("p",) if tg == "test" else TG_KINDS
        if tg or tg_only:
            from sync import tg as tgm

            want = tgm.wanted(kinds, tg == "test")
        if tg_only:                      # envío urgente: solo Telegram
            res["mode"] = "tg"
            if want:
                await _ctx(c, config.SYNC_TG_CA, verify)
                await _flush(c, res, tgm, kinds, tg_until)
            res["ok"] = "error" not in (res.get("tg") or {})
            return res
        if route is not None and (not dry or route not in ROUTES):
            raise ValueError("ruta %s (solo en prueba)" % route)
        url, tok = _url()
        if url is None and not dry:
            raise ValueError("falta APPS_SCRIPT_URL / APPS_SCRIPT_TOKEN en secrets.py")
        if route is None:
            route = "head" if url is None else "apps"
        if url is None and route in ("apps", "all"):
            raise ValueError("ruta %s: falta APPS_SCRIPT_URL en secrets.py" % route)
        if dry:
            res["mode"] = "test" if route == "apps" else route
            if route == "head":          # sin Apps Script: solo prueba TLS
                # UN contexto con todas las CA (0.7.7): sin crear otro a mitad
                await _ctx(c, cas(bool(want)), verify)
                for host, _ca in config.SYNC_TEST_HOSTS:
                    st, _r, sent, ms = await hop(c, host, "HEAD", "/")
                    _hop_res(c, res, host, st, sent, ms)
            if route in ("apps", "all"):
                # uno para el POST y su redirección; con "all", también Telegram
                await _ctx(c, CA if route == "apps" and not want else (CA, config.SYNC_TG_CA),
                           verify)
                await _test(c, url, tok, res)
            if route in ("tg", "all"):
                await _tg(c, verify, res)
            if want:
                await _flush(c, res, tgm, kinds, tg_until)
            res["ok"] = True
            return res
        # uno para el POST y su redirección (y Telegram si hay cola: 0.8.0)
        await _ctx(c, (CA, config.SYNC_TG_CA) if want else CA, verify)
        res["mode"] = "data"
        from sync.payload import cols, head, row, scan

        names, n_ble, n_rtd = cols()
        cur = store.cursor()
        n, size, last = scan(store, cur, config.SYNC_LIVE_BATCH, n_ble, n_rtd)
        res["cursor"], res["rows"] = cur, n
        if not n:
            res["ok"] = True             # nada pendiente: sin conexión a Apps Script
            if want:
                await _flush(c, res, tgm, kinds, tg_until)
            return res
        hd = head(tok, names)
        length = len(hd.encode()) + size + 2

        async def write(out):
            await out.put(hd)
            k = 0
            for r in store.iter_after(cur, n):
                await out.put(("," if k else "") + row(r, n_ble, n_rtd))
                k += 1
            if k != n:                   # la flash cambió entre pasadas (poda)
                raise ValueError("lote cambió: %d de %d filas" % (k, n))
            await out.put("]}")

        j = await _apps(c, url, length, write, res)
        res["written"], res["skipped"] = j.get("written"), j.get("skipped")
        if not j.get("ok"):
            res["error"] = "apps: %s" % str(j.get("error"))[:40]
        elif (j.get("written") or 0) + (j.get("skipped") or 0) != n:
            res["error"] = "apps aceptó %s+%s de %d filas" % (j.get("written"),
                                                               j.get("skipped"), n)
        else:
            store.set_cursor(last)
            res["ok"] = True
            res["last_ts"] = last
        if want:
            await _flush(c, res, tgm, kinds, tg_until)
    except Abort as e:
        res["aborted"] = str(e)          # no es un error: no se intentó (gate)
    except Exception as e:  # noqa: BLE001 — OSError(12) sin memoria, ValueError, timeout…
        res["error"] = repr(e)[:80]
        if c.fail is not None:           # en qué paso y con cuánta memoria/sockets (0.7.6)
            res["fail"] = c.fail
            res["step"] = c.fail["step"]
        w = watch
        # Un fallo TLS con el montón crecido o ESP-IDF casi agotado es de MEMORIA,
        # aunque mbedTLS diga "certificate is not correctly signed" (0.7.5).
        if w is not None and (w.grown() or w.idf_min < config.SYNC_MEM_FAIL_IDF):
            res["mem"] = True
            res["error"] = "mem: " + res["error"][:72]
    finally:
        c.release()                      # la web vuelve a atender
        c.ctx = None
        if c.retries:
            res["retries"] = c.retries   # reintentos por memoria (salieron o no)
        if c.ca_fail is not None:
            res["ca_fail"] = c.ca_fail   # diagnóstico de la carga de la CA (0.7.8)
        res["ms"] = time.ticks_diff(time.ticks_ms(), t)
    return res
