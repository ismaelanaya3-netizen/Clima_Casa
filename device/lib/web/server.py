# server.py — Servidor HTTP/1.0 mínimo sobre asyncio.
#
# - GET/HEAD para `routes`; POST solo para `post_routes`, con cuerpo de hasta
#   MAX_BODY bytes (más → 413). De las cabeceras solo se guardan las de
#   _KEEP (largo del cuerpo y token). Una petición por conexión (Connection: close).
# - MEMORIA DE ESP-IDF: lo escrito en un socket queda en búferes de lwIP/WiFi
#   (ESP-IDF, no Python) hasta el ACK; lwIP acepta ~5,7 KB por conexión de golpe
#   y con BLE activo quedan ~10 KB libres. Por eso:
#     · UNA respuesta a la vez (config.HTTP_MAX_CONN); otra petición: 503 +
#       Retry-After. Envío TLS (hold): 503 con Retry-After: 10 y X-Clima-Sync: 1,
#       petición leída en WEB_SYNC_READ_S (0.7.7: 3 s; con 1 s el handshake, que
#       bloquea el bucle ~1 s, la hacía vencer: cierre sin respuesta = hold_lost) y
#       como mucho WEB_SYNC_MAX_OPEN sockets (el resto se cierra: dropped);
#     · FRENO POR MEMORIA: un trozo (HTTP_CHUNK) solo se escribe si ESP-IDF libre
#       alcanza HTTP_IDF_FLOOR + 2 × trozo; si no, se espera a los ACK; si en
#       HTTP_IDF_WAIT_MS no vuelve, se ABORTA la respuesta. Sin memoria al
#       empezar: 503. Así lwIP nunca se llena (ni drain() ni el FIN se atascan).
#     · PLAZOS: petición HTTP_TIMEOUT_S, respuesta HTTP_RESPONSE_MAX_S. CIERRE:
#       lwip_close() BLOQUEA hasta el FIN (risk=web:close); quien cierra primero
#       deja el PCB en TIME_WAIT 2 × TCP_MSL (tw() lo estima, 0.7.6).
#     · WATCHDOG LÓGICO (web/watchdog.py): respuesta > HTTP_BUSY_MAX_S → se
#       cancela; rechazos sin nada servido en HTTP_STALL_S → reinicio del
#       servidor; otro HTTP_STALL_S igual → reinicio de la tarjeta (web_hung).
#     · sockets abiertos: HTTP_MAX_OPEN (uno más se cierra sin respuesta); ESP-IDF
#       libre tras cada trozo: stats() → idf_min_resp / idf_min_last.
#   Sin SO_LINGER ni SO_SNDBUF en ESP32; TCP_NODELAY sí (query.nodelay).
# - Rutas: ruta → función(req) → (status, ctype, body, extra); body str/bytes o
#   ITERABLE de str (por partes, sin Content-Length: el cierre marca el final).
# - gc.collect() antes de cada ruta: montón limpio, sin crecer a costa de ESP-IDF.
# - Estáticos desde /www: <archivo>.gz con Content-Encoding: gzip, trozos de 512 B.
import asyncio
import gc
import os
import time

import config
from system import health, log
from web.query import Request, nodelay, parse_query, unquote  # noqa: F401 (api y pruebas)

try:
    import esp32
except ImportError:  # CPython (pruebas)
    esp32 = None

WWW = "/www"
_CHUNK = config.HTTP_CHUNK
_TYPES = {"html": "text/html; charset=utf-8", "js": "application/javascript",
          "css": "text/css", "json": "application/json", "svg": "image/svg+xml",
          "ico": "image/x-icon", "txt": "text/plain; charset=utf-8"}
_REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
            404: "Not Found", 405: "Method Not Allowed", 413: "Payload Too Large",
            500: "Internal Server Error", 503: "Service Unavailable"}
_KEEP = ("content-length", "authorization", "x-token")
MAX_BODY = 2048

routes = {}
post_routes = {}
active = 0          # sockets abiertos (leyendo la petición o respondiendo)
busy = 0            # respuestas en curso (≤ HTTP_MAX_CONN)
served = 0
rejected = 0        # 503: ya había una respuesta en curso
hold = False        # envío TLS en curso: 503 a todo, sin contar como rechazo
held = 0            # 503 por hold
refused = 0         # cerradas sin respuesta: demasiados sockets abiertos
dropped = 0         # … de ellas, durante un envío (WEB_SYNC_MAX_OPEN)
hold_lost = 0       # durante un envío: petición no leída a tiempo (cerrada sin respuesta)
_closes, _nclose = [0] * 16, 0   # ticks de los últimos cierres (tw())
errors = 0
idf_min_resp = None     # ESP-IDF libre mínimo medido durante respuestas
idf_min_last = None     # … durante la última respuesta
idf_waits = 0           # trozos que esperaron a que ESP-IDF se recuperara
idf_wait_ms = 0         # tiempo total de esas esperas
aborted = 0             # respuestas cortadas (sin memoria o fuera de plazo)
mem_busy = 0            # 503 por falta de memoria al empezar
wd_cancels = 0          # respuestas canceladas por el watchdog lógico
restarts = 0            # reinicios del servidor por el watchdog lógico
_srv = None
_gen = 0                # sube en cada reinicio del servidor: las tareas viejas no tocan contadores
_task = None            # tarea que está respondiendo
_busy_ms = 0            # desde cuándo
_last_served_ms = 0
_waiting_mark = 0       # rechazos acumulados al último servido
_buf = bytearray(_CHUNK)
_BUSY_HTML = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="2">'
              "<p>Clima Casa: ocupado, reintentando…</p>")


def _idf_free():
    if esp32 is None:
        return None
    return sum(f for _t, f, _b, _m in esp32.idf_heap_info(esp32.HEAP_DATA))


class Abort(Exception):
    """Respuesta cortada a propósito (sin memoria de ESP-IDF)."""


def _need(n):
    return config.HTTP_IDF_FLOOR + 2 * n


async def _put(writer, data):
    """Escribe un trozo SOLO si ESP-IDF tiene memoria de sobra (ver arriba)."""
    global idf_min_resp, idf_min_last, idf_waits, idf_wait_ms
    need = _need(len(data))
    f = _idf_free()
    waited = 0
    while f is not None and f < need:
        if waited >= config.HTTP_IDF_WAIT_MS:
            raise Abort("ESP-IDF libre %d < %d tras %d ms" % (f, need, waited))
        await asyncio.sleep(0.02)
        waited += 20
        f = _idf_free()
    if waited:
        idf_waits += 1
        idf_wait_ms += waited
    writer.write(data)
    await writer.drain()
    f = _idf_free()
    if f is not None:
        if idf_min_last is None or f < idf_min_last:
            idf_min_last = f
        if idf_min_resp is None or f < idf_min_resp:
            idf_min_resp = f
    if config.HTTP_PACE_MS:
        await asyncio.sleep(config.HTTP_PACE_MS / 1000)


def _exists(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return None


def _head(status, ctype, length, extra=None):
    h = "HTTP/1.0 %d %s\r\nContent-Type: %s\r\nConnection: close\r\n" % (
        status, _REASONS.get(status, ""), ctype)
    if length is not None:
        h += "Content-Length: %d\r\n" % length
    if extra:
        for k, v in extra:
            h += "%s: %s\r\n" % (k, v)
    return (h + "\r\n").encode()


async def _send_stream(writer, status, ctype, parts, extra, head_only):
    try:
        await _put(writer, _head(status, ctype, None, extra))
        if head_only:
            return
        # _buf (una respuesta a la vez: compartido con _static), trozos de _CHUNK
        n = 0
        for p in parts:
            b = memoryview(p.encode() if isinstance(p, str) else p)
            i = 0
            while i < len(b):
                k = min(_CHUNK - n, len(b) - i)
                _buf[n:n + k] = b[i:i + k]
                n += k
                i += k
                if n == _CHUNK:
                    await _put(writer, _buf)
                    n = 0
        if n:
            await _put(writer, memoryview(_buf)[:n])
    finally:
        # cliente cortó: cerrar el generador (y sus archivos) sin esperar al gc
        close = getattr(parts, "close", None)
        if close is not None:
            close()


async def send(writer, status, ctype, body, extra=None, head_only=False, gate=True):
    if not isinstance(body, (str, bytes, bytearray)):
        await _send_stream(writer, status, ctype, body, extra, head_only)
        return
    if isinstance(body, str):
        body = body.encode()
    h = _head(status, ctype, len(body), extra)
    if not gate:                          # respuestas mínimas (503): sin freno por memoria
        writer.write(h + body if not head_only else h)
        await writer.drain()
    elif head_only or not body:
        await _put(writer, h)
    elif len(h) + len(body) <= _CHUNK:
        await _put(writer, h + body)          # un solo segmento TCP
    else:
        await _put(writer, h)
        mv = memoryview(body)
        for i in range(0, len(body), _CHUNK):
            await _put(writer, mv[i:i + _CHUNK])


async def _static(writer, path, head_only):
    if path.endswith("/"):
        path += "index.html"
    if ".." in path:
        return False
    full = WWW + path
    ext = path.rsplit(".", 1)[-1] if "." in path else ""
    ctype = _TYPES.get(ext, "application/octet-stream")
    extra = [("Cache-Control", "no-cache")]
    size = _exists(full + ".gz")
    if size is not None:
        full += ".gz"
        extra.append(("Content-Encoding", "gzip"))
    else:
        size = _exists(full)
        if size is None:
            return False
    await _put(writer, _head(200, ctype, size, extra))
    if head_only:
        return True
    with open(full, "rb") as f:
        while True:
            n = f.readinto(_buf)
            if not n:
                break
            await _put(writer, _buf if n == _CHUNK else _buf[:n])
    return True


async def _read_request(reader):
    line = await reader.readline()
    if not line:
        return None
    headers = {}
    while True:
        h = await reader.readline()
        if not h or h == b"\r\n" or h == b"\n":
            break
        k, sep, v = h.decode().partition(":")
        k = k.strip().lower()
        if sep and k in _KEEP:
            headers[k] = v.strip()
    parts = line.decode().split()
    if len(parts) < 2:
        return Request("", "", {})
    path, _, query = parts[1].partition("?")
    req = Request(parts[0], path, parse_query(query), headers)
    if req.method == "POST":
        try:
            n = int(headers.get("content-length", "0"))
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            req.body = n                 # el despachador responde 413
        elif n:
            req.body = await reader.readexactly(n)
        else:
            req.body = b""
    return req


async def _busy(writer, req):
    """503 mientras hay otra respuesta en curso (o un envío TLS: hold)."""
    global rejected, held
    held, rejected = (held + 1, rejected) if hold else (held, rejected + 1)  # held: sin watchdog
    # envío (0.7.5): X-Clima-Sync: 1 y "sync": true → el cliente conserva lo último y
    # espera Retry-After (el envío dura ~7–10 s), sin mostrar error
    extra = [("Retry-After", "10" if hold else "1"), ("Cache-Control", "no-store"),
             ("X-Clima-Sync", "1" if hold else "0")]
    if req.path.startswith("/api/"):
        await send(writer, 503, "application/json", '{"error":"sincronizando","sync":true}'
                   if hold else '{"error":"ocupado"}', extra, gate=False)
    else:
        await send(writer, 503, "text/html; charset=utf-8", _BUSY_HTML, extra, gate=False)


async def _respond(writer, req):
    head_only = req.method == "HEAD"
    if req.method == "POST":
        handler = post_routes.get(req.path)
        if handler is None:
            await send(writer, 405, "application/json", '{"error":"metodo"}')
            return
        if isinstance(req.body, int):
            await send(writer, 413, "application/json", '{"error":"cuerpo_grande"}')
            return
    elif req.method not in ("GET", "HEAD"):
        await send(writer, 405, "application/json", '{"error":"metodo"}')
        return
    else:
        handler = routes.get(req.path)
    if handler is not None:
        gc.collect()
        status, ctype, body, extra = handler(req)
        await send(writer, status, ctype, body, extra, head_only)
    elif not await _static(writer, req.path, head_only):
        await send(writer, 404, "application/json", '{"error":"not_found"}', None, head_only)


async def _handle(reader, writer):
    global active, busy, served, errors, refused, idf_min_last, aborted, mem_busy
    global _task, _busy_ms, _last_served_ms, _waiting_mark, dropped, hold_lost
    if active >= (config.WEB_SYNC_MAX_OPEN if hold else config.HTTP_MAX_OPEN):
        refused += 1                 # ni siquiera se lee: cerrar libera lo antes posible
        dropped += 1 if hold else 0
        await _close(writer)
        return
    gen = _gen
    active += 1
    mine = False
    nodelay(writer)
    try:
        req = await asyncio.wait_for(_read_request(reader), config.WEB_SYNC_READ_S if hold
                                     else config.HTTP_TIMEOUT_S)
        if req is None:
            return
        if busy >= config.HTTP_MAX_CONN or hold:
            await _busy(writer, req)
            return
        f = _idf_free()
        if f is not None and f < _need(_CHUNK):
            mem_busy += 1
            await _busy(writer, req)
            return
        busy += 1
        mine = True
        _task = asyncio.current_task()
        _busy_ms = _now()
        idf_min_last = None
        await asyncio.wait_for(_respond(writer, req), config.HTTP_RESPONSE_MAX_S)
        served += 1
        _last_served_ms = _now()
        _waiting_mark = rejected + refused
    except Abort as e:
        aborted += 1
        log.warn("web", "respuesta cortada: %s", e)
    except asyncio.TimeoutError:
        if mine:
            aborted += 1
            log.warn("web", "respuesta cortada: más de %d s", config.HTTP_RESPONSE_MAX_S)
        elif hold:
            hold_lost += 1
    except asyncio.CancelledError:
        pass                         # watchdog lógico
    except OSError:
        pass  # cliente cerró la conexión
    except Exception as e:  # noqa: BLE001 — un error en una ruta no tumba el servidor
        errors += 1
        log.error("web", "error atendiendo petición: %r", e)
        try:
            await send(writer, 500, "text/plain", "error\n")
        except Exception:  # noqa: BLE001
            pass
    finally:
        if gen == _gen:
            if mine:
                busy -= 1
                _task = None
            active -= 1
        await _close(writer)
        gc.collect()


async def _close(writer):
    global _nclose
    health.risk("web:close")         # si lwip_close() no vuelve, el WDT lo dirá
    try:
        writer.close()
        await writer.wait_closed()
    except Exception:  # noqa: BLE001
        pass
    health.risk(None)
    _closes[_nclose % len(_closes)] = _now()
    _nclose += 1


def tw():
    """PCB web estimados en TIME_WAIT (cierres en LWIP_TIME_WAIT_MS; tope 16)."""
    n = min(_nclose, len(_closes))
    return sum(1 for t in _closes[:n] if _age(t) < config.LWIP_TIME_WAIT_MS)


def _now():
    return time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)


def _age(t0):
    return time.ticks_diff(_now(), t0) if hasattr(time, "ticks_diff") else _now() - t0


async def start():
    global _srv, _last_served_ms
    _srv = await asyncio.start_server(_handle, "0.0.0.0", config.HTTP_PORT, backlog=2)
    _last_served_ms = _now()
    log.info("web", "servidor HTTP en puerto %d", config.HTTP_PORT)
    return _srv


def stats():
    return {"served": served, "rejected": rejected, "refused": refused, "errors": errors,
            "active": active, "busy": busy, "idf_min_resp": idf_min_resp,
            "idf_min_last": idf_min_last, "idf_waits": idf_waits, "idf_wait_ms": idf_wait_ms,
            "aborted": aborted, "mem_busy": mem_busy, "wd_cancels": wd_cancels,
            "restarts": restarts, "held": held, "dropped": dropped, "hold_lost": hold_lost,
            "tw": tw()}
