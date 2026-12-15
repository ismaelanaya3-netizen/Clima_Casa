# server.py — Servidor HTTP/1.0 mínimo sobre asyncio.
#
# - Solo GET/HEAD; una petición por conexión (Connection: close).
# - Máximo config.HTTP_MAX_CONN conexiones a la vez; las demás reciben 503.
# - Lectura de la petición con tiempo límite (config.HTTP_TIMEOUT_S).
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

WWW = "/www"
_CHUNK = 512
_TYPES = {"html": "text/html; charset=utf-8", "js": "application/javascript",
          "css": "text/css", "json": "application/json", "svg": "image/svg+xml",
          "ico": "image/x-icon", "txt": "text/plain; charset=utf-8"}
_REASONS = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
            500: "Internal Server Error", 503: "Service Unavailable"}

routes = {}
active = 0
served = 0
rejected = 0
errors = 0
_buf = bytearray(_CHUNK)


class Request:
    def __init__(self, method, path, query):
        self.method = method
        self.path = path
        self.query = query


def _parse_query(q):
    out = {}
    for part in q.split("&"):
        if part:
            k, _, v = part.partition("=")
            out[k] = v
    return out


def _exists(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return None


async def _head(writer, status, ctype, length, extra=None):
    h = "HTTP/1.0 %d %s\r\nContent-Type: %s\r\nConnection: close\r\n" % (
        status, _REASONS.get(status, ""), ctype)
    if length is not None:
        h += "Content-Length: %d\r\n" % length
    if extra:
        for k, v in extra:
            h += "%s: %s\r\n" % (k, v)
    writer.write((h + "\r\n").encode())
    await writer.drain()


async def _send_stream(writer, status, ctype, parts, extra, head_only):
    await _head(writer, status, ctype, None, extra)
    if head_only:
        return
    batch = []
    size = 0
    for p in parts:
        batch.append(p)
        size += len(p)
        if size >= 256:
            writer.write("".join(batch).encode())
            await writer.drain()
            batch = []
            size = 0
    if batch:
        writer.write("".join(batch).encode())
        await writer.drain()


async def send(writer, status, ctype, body, extra=None, head_only=False):
    if not isinstance(body, (str, bytes, bytearray)):
        await _send_stream(writer, status, ctype, body, extra, head_only)
        return
    if isinstance(body, str):
        body = body.encode()
    await _head(writer, status, ctype, len(body), extra)
    if not head_only and body:
        writer.write(body)
        await writer.drain()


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
    await _head(writer, 200, ctype, size, extra)
    if head_only:
        return True
    with open(full, "rb") as f:
        while True:
            n = f.readinto(_buf)
            if not n:
                break
            writer.write(_buf if n == _CHUNK else _buf[:n])
            await writer.drain()
    return True


async def _read_request(reader):
    line = await reader.readline()
    if not line:
        return None
    # Descarta las cabeceras (no se usan).
    while True:
        h = await reader.readline()
        if not h or h == b"\r\n" or h == b"\n":
            break
    parts = line.decode().split()
    if len(parts) < 2:
        return Request("", "", {})
    path, _, query = parts[1].partition("?")
    return Request(parts[0], path, _parse_query(query))


async def _handle(reader, writer):
    global active, served, rejected, errors
    if active >= config.HTTP_MAX_CONN:
        rejected += 1
        try:
            await send(writer, 503, "text/plain", "ocupado\n", [("Retry-After", "2")])
        except Exception:  # noqa: BLE001
            pass
        await _close(writer)
        return
    active += 1
    try:
        req = await asyncio.wait_for(_read_request(reader), config.HTTP_TIMEOUT_S)
        if req is None:
            return
        head_only = req.method == "HEAD"
        if req.method not in ("GET", "HEAD"):
            await send(writer, 405, "text/plain", "solo GET\n")
            return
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
    srv = await asyncio.start_server(_handle, "0.0.0.0", config.HTTP_PORT, backlog=4)
    log.info("web", "servidor HTTP en puerto %d", config.HTTP_PORT)
    return srv


def stats():
    return {"served": served, "rejected": rejected, "errors": errors, "active": active}
