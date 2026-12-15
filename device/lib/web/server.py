# server.py — Servidor HTTP/1.0 mínimo sobre asyncio.
#
# - GET/HEAD para `routes`; POST solo para `post_routes`, con cuerpo de hasta
#   MAX_BODY bytes (más → 413). De las cabeceras solo se guardan las de
#   _KEEP (largo del cuerpo y token). Una petición por conexión (Connection: close).
# - MEMORIA DE ESP-IDF: cada byte que se escribe en un socket queda en búferes
#   de lwIP/WiFi (memoria de ESP-IDF, no del montón de Python) hasta que el
#   cliente confirma. lwIP acepta hasta ~5,7 KB por conexión de golpe, y con
#   BLE activo quedan ~10 KB libres. Por eso:
#     · se responde UNA petición a la vez (config.HTTP_MAX_CONN); si llega otra
#       mientras tanto recibe 503 + Retry-After (el dashboard reintenta; una
#       página recibe un HTML que se recarga solo);
#     · se envía en trozos de config.HTTP_CHUNK = 1440 B, EXACTAMENTE un segmento
#       TCP (MSS de lwIP en ESP-IDF). Con trozos menores, Nagle (activo en lwIP;
#       TCP_NODELAY no se puede poner desde MicroPython 1.22.1) retiene cada
#       segmento chico hasta el ACK, el navegador demora el ACK (ACK retardado,
#       40–200 ms) y lo que se sigue escribiendo se acumula en ESP-IDF;
#     · tras cada trozo se mide el ESP-IDF libre y, si está por debajo de
#       config.HTTP_IDF_FLOOR, se espera (hasta config.HTTP_IDF_WAIT_MS) a que
#       los ACK lo devuelvan antes de mandar el siguiente;
#     · sockets abiertos a la vez (incluye los que aún no mandan la petición,
#       p. ej. las preconexiones del navegador): config.HTTP_MAX_OPEN; uno más se
#       cierra sin respuesta. La petición se lee con tiempo límite
#       (config.HTTP_TIMEOUT_S) y el socket se cierra apenas termina la respuesta.
#     · Se mide el ESP-IDF libre tras cada trozo: stats() → idf_min_resp (mínimo
#       durante respuestas desde el arranque) e idf_min_last (última respuesta).
#   MicroPython 1.22.1 no implementa SO_LINGER ni SO_SNDBUF en ESP32 (solo
#   SO_REUSEADDR/SO_BROADCAST): el ritmo de envío es la única palanca.
# - Rutas: dict ruta → función(req) que devuelve (status, content_type, body,
#   headers_extra). body puede ser str/bytes o un ITERABLE de str: entonces se
#   envía por partes (lotes de ~256 B) sin Content-Length; el cierre de la
#   conexión marca el final (HTTP/1.0). Así no se arma un string grande.
# - gc.collect() antes de cada ruta: la respuesta se construye con el montón
#   limpio y no obliga a MicroPython a crecer tomando memoria de ESP-IDF.
# - Estáticos desde /www: si existe <archivo>.gz se envía con
#   Content-Encoding: gzip, en trozos de 512 B para no cargar todo en RAM.
import asyncio
import gc
import os

import config
from system import log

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
refused = 0         # cerradas sin respuesta: demasiados sockets abiertos
errors = 0
idf_min_resp = None     # ESP-IDF libre mínimo medido durante respuestas
idf_min_last = None     # … durante la última respuesta
idf_waits = 0           # trozos que esperaron a que ESP-IDF se recuperara
idf_wait_ms = 0         # tiempo total de esas esperas
_buf = bytearray(_CHUNK)
_BUSY_HTML = ('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="2">'
              "<p>Clima Casa: ocupado, reintentando…</p>")


def _idf_free():
    if esp32 is None:
        return None
    free = 0
    for _t, f, _b, _m in esp32.idf_heap_info(esp32.HEAP_DATA):
        free += f
    return free


async def _put(writer, data):
    """Escribe un trozo, espera a que lwIP lo tome y deja pasar HTTP_PACE_MS
    para que el cliente confirme antes del siguiente (búferes de ESP-IDF)."""
    global idf_min_resp, idf_min_last, idf_waits, idf_wait_ms
    writer.write(data)
    await writer.drain()
    f = _idf_free()
    if f is None:
        f = 1 << 30             # CPython (pruebas)
    if idf_min_last is None or f < idf_min_last:
        idf_min_last = f
    if idf_min_resp is None or f < idf_min_resp:
        idf_min_resp = f
    waited = 0
    while f < config.HTTP_IDF_FLOOR and waited < config.HTTP_IDF_WAIT_MS:
        await asyncio.sleep(0.02)
        waited += 20
        f = _idf_free() or 0
    if waited:
        idf_waits += 1
        idf_wait_ms += waited
    if config.HTTP_PACE_MS:
        await asyncio.sleep(config.HTTP_PACE_MS / 1000)


class Request:
    def __init__(self, method, path, query, headers=None):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers or {}
        self.body = None


def unquote(s):
    """Decodifica %XX y '+' (lo que manda URLSearchParams del navegador)."""
    if "%" not in s and "+" not in s:
        return s
    s = s.replace("+", " ")
    parts = s.split("%")
    out = bytearray(parts[0].encode())
    for p in parts[1:]:
        try:
            out.append(int(p[:2], 16))
            out.extend(p[2:].encode())
        except ValueError:
            out.extend(b"%" + p.encode())
    return bytes(out).decode()


def parse_query(q):
    out = {}
    for part in q.split("&"):
        if part:
            k, _, v = part.partition("=")
            out[unquote(k)] = unquote(v)
    return out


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
        # Se llena _buf (una sola respuesta a la vez: se comparte con _static)
        # y sale en trozos de exactamente _CHUNK bytes.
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
        # Si el cliente cortó a mitad, cierra el generador (y los archivos que
        # tenga abiertos, p. ej. /api/history) sin esperar al recolector.
        close = getattr(parts, "close", None)
        if close is not None:
            close()


async def send(writer, status, ctype, body, extra=None, head_only=False):
    if not isinstance(body, (str, bytes, bytearray)):
        await _send_stream(writer, status, ctype, body, extra, head_only)
        return
    if isinstance(body, str):
        body = body.encode()
    h = _head(status, ctype, len(body), extra)
    if head_only or not body:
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
    """503 mientras hay otra respuesta en curso."""
    global rejected
    rejected += 1
    extra = [("Retry-After", "1"), ("Cache-Control", "no-store")]
    if req.path.startswith("/api/"):
        await send(writer, 503, "application/json", '{"error":"ocupado"}', extra)
    else:
        await send(writer, 503, "text/html; charset=utf-8", _BUSY_HTML, extra)


async def _handle(reader, writer):
    global active, busy, served, errors, refused, idf_min_last
    if active >= config.HTTP_MAX_OPEN:
        refused += 1                 # ni siquiera se lee: cerrar libera lo antes posible
        await _close(writer)
        return
    active += 1
    mine = False
    try:
        req = await asyncio.wait_for(_read_request(reader), config.HTTP_TIMEOUT_S)
        if req is None:
            return
        if busy >= config.HTTP_MAX_CONN:
            await _busy(writer, req)
            return
        busy += 1
        mine = True
        idf_min_last = None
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
        served += 1
    except asyncio.TimeoutError:
        pass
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
        if mine:
            busy -= 1
        active -= 1
        await _close(writer)
        gc.collect()


async def _close(writer):
    try:
        writer.close()
        await writer.wait_closed()
    except Exception:  # noqa: BLE001
        pass


async def start():
    srv = await asyncio.start_server(_handle, "0.0.0.0", config.HTTP_PORT, backlog=2)
    log.info("web", "servidor HTTP en puerto %d", config.HTTP_PORT)
    return srv


def stats():
    return {"served": served, "rejected": rejected, "refused": refused, "errors": errors,
            "active": active, "busy": busy, "idf_min_resp": idf_min_resp,
            "idf_min_last": idf_min_last, "idf_waits": idf_waits, "idf_wait_ms": idf_wait_ms}
