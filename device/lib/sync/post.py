# post.py — Envío a Apps Script (commit C, 0.7.3; 0.7.4): el protocolo, sin política.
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
#     bytearray fijo de config.SYNC_LIVE_CHUNK_B; nunca está entero en RAM;
#   - la respuesta se lee con readinto() en un bytearray fijo de
#     config.SYNC_LIVE_RESP_B (lo que no cabe se descarta: solo importan las
#     cabeceras del 302 y el JSON corto del 200); desde 0.7.4 se reserva DESPUÉS
#     del primer handshake (no ocupa Python durante él);
#   - un solo contexto TLS por envío (tlsctx.get), sin PEM retenido;
#   - quiet (web 503, BLE en pausa) solo durante cada handshake, si se pasa;
#   - gate (envío en vivo, 0.7.4): justo antes de cada handshake se mide ESP-IDF
#     (idf_pre_hs); si es < config.SYNC_LIVE_PRE_HS_MIN o el montón de Python ya
#     creció, se aborta SIN intentarlo (res["aborted"]) y live.py pasa directo al
#     respaldo por reinicio.
# Sin datos reales (dry=True): POST {"token": …, "test": true}, que Code.gs
# valida sin escribir. Sin APPS_SCRIPT_URL en secrets.py, HEAD / a los hosts de
# config.SYNC_TEST_HOSTS (solo prueba TLS).
import asyncio
import json
import time

import config
from core import timeutil
from sync import tlsctx

CA = "gts"
PORT = 443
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


# ---------------------------------------------------------------- HTTP

class Out:
    """Escritura por partes a través de un bytearray fijo."""

    def __init__(self, w, buf):
        self.w, self.buf, self.n, self.sent = w, buf, 0, 0

    async def put(self, data):
        if isinstance(data, str):
            data = data.encode()
        mv = memoryview(data)
        size = len(self.buf)
        while len(mv):
            k = min(len(mv), size - self.n)
            self.buf[self.n:self.n + k] = mv[:k]
            self.n += k
            mv = mv[k:]
            if self.n == size:
                await self.flush()

    async def flush(self):
        if self.n:
            self.w.write(memoryview(self.buf)[:self.n])
            await self.w.drain()
            self.sent += self.n
            self.n = 0


async def read_resp(r, buf):
    """Lee la respuesta con readinto() en buf hasta EOF o hasta llenarlo → bytes leídos."""
    mv = memoryview(buf)
    n = 0
    while n < len(buf):
        try:
            k = await r.readinto(mv[n:])
        except OSError:
            if n:
                break                    # cierre brusco tras la respuesta: vale lo leído
            raise
        if k is None:
            continue
        if not k:
            break
        n += k
    return n


def _dechunk(b):
    out = b""
    while b:
        i = b.find(b"\r\n")
        if i < 0:
            break
        size = int(b[:i].decode().split(";")[0], 16)
        if not size:
            break
        out += b[i + 2:i + 2 + size]
        b = b[i + 4 + size:]
    return out


def parse(data):
    """bytes de la respuesta → (estado, Location o None, cuerpo bytes)."""
    end = data.find(b"\r\n\r\n")
    if not data.startswith(b"HTTP/") or end < 0:
        raise ValueError("respuesta: %r" % data[:40])
    hd = data[:end].decode()
    status = int(hd[9:12])
    loc = None
    chunked = False
    for line in hd.split("\r\n")[1:]:
        k, _, v = line.partition(":")
        k = k.strip().lower()
        if k == "location":
            loc = v.strip()
        elif k == "transfer-encoding" and "chunked" in v.lower():
            chunked = True
    body = data[end + 4:]
    return status, loc, (_dechunk(body) if chunked else body)


async def resolve(host):
    """DNS con reintentos (OSError(-202) = EAI_FAIL de lwIP). open_connection
    resuelve otra vez, pero ya de la caché de lwIP."""
    import socket

    n = config.SYNC_DNS_TRIES
    for i in range(n):
        try:
            socket.getaddrinfo(host, PORT, 0, socket.SOCK_STREAM)
            return i + 1
        except OSError as e:
            if i + 1 == n:
                raise OSError("dns: %r tras %d intentos" % (e, n)) from None
            await asyncio.sleep_ms(config.SYNC_DNS_RETRY_MS)


class Abort(Exception):
    """El envío no se intenta: no hay memoria para un handshake (0.7.4)."""


class Conn:
    """Lo que comparten los saltos de UN envío: el contexto TLS (uno, creado una
    vez), el búfer fijo de respuesta (se reserva tras el primer handshake),
    quiet, la medición y el control previo al handshake (gate)."""

    def __init__(self, quiet=None, watch=None, gate=False):
        self.quiet, self.watch, self.gate = quiet, watch, gate
        self.ctx = None
        self._buf = None

    def buf(self):
        if self._buf is None:
            self._buf = bytearray(config.SYNC_LIVE_RESP_B)
        return self._buf

    def check(self, host):
        """Justo antes del handshake: mide ESP-IDF (idf_pre_hs) y, con gate,
        aborta SIN intentarlo si no alcanza o si el montón de Python ya creció."""
        w = self.watch
        if w is None:
            return
        f, _b = w.pre_handshake()
        if not self.gate:
            return
        if w.grew:
            raise Abort("el montón de Python creció (%d) antes de %s" % (w.grew, host[:24]))
        if f < config.SYNC_LIVE_PRE_HS_MIN:
            raise Abort("idf_pre_hs %d < %d antes de %s" % (f, config.SYNC_LIVE_PRE_HS_MIN,
                                                           host[:24]))


async def hop(c, host, method, path, body=None):
    """Una petición HTTP/1.0 por TLS con c.ctx. body: None o (largo, async fn(out)).
    → (estado, Location, cuerpo, bytes enviados, ms)."""
    t = time.ticks_ms()
    await resolve(host)
    r = w = None
    began = False
    try:
        if c.quiet is not None:
            await c.quiet.begin()
            began = True
        if c.watch is not None:
            c.watch.phase(1)             # conexión + handshake
        c.check(host)
        r, w = await asyncio.open_connection(host, PORT, ssl=c.ctx or True,
                                             server_hostname=host)
        first = ("%s %s HTTP/1.0\r\nHost: %s\r\n" % (method, path, host)).encode()
        w.write(first)
        await w.drain()                  # aquí corre el handshake
        if began:
            c.quiet.end()                # el resto ya no necesita silencio
            began = False
        if c.watch is not None:
            c.watch.phase(2)             # petición + respuesta
        buf = c.buf()
        out = Out(w, buf)
        if body is None:
            await out.put("Connection: close\r\n\r\n")
        else:
            await out.put("Content-Type: application/json\r\nContent-Length: %d\r\n"
                          "Connection: close\r\n\r\n" % body[0])
            await body[1](out)
        await out.flush()
        sent = len(first) + out.sent
        n = await read_resp(r, buf)
        status, loc, data = parse(bytes(memoryview(buf)[:n]))
        return status, loc, data, sent, time.ticks_diff(time.ticks_ms(), t)
    finally:
        if began:
            c.quiet.end()
        if w is not None:
            try:
                w.close()
                await w.wait_closed()
            except Exception:  # noqa: BLE001
                pass


async def _apps(c, url, length, write, res):
    """POST + redirección (mismo contexto) → dict JSON de Code.gs."""
    host, path = split_url(url)
    st, loc, data, sent, ms = await hop(c, host, "POST", path, (length, write))
    res["bytes"] += sent
    res["hops"].append([host[:16], st, ms])
    if st in (301, 302, 303, 307, 308) and loc:
        host, path = split_url(loc)
        if not host_ok(host):
            raise ValueError("redirección a %s" % host[:32])
        st, loc, data, sent, ms = await hop(c, host, "GET", path)
        res["bytes"] += sent
        res["hops"].append([host[:16], st, ms])
    if st != 200:
        raise ValueError("HTTP %d" % st)
    return json.loads(data)


def _ctx(c, ca, verify):
    """Contexto de la CA (fase 0 medida). tlsctx.get lo crea una sola vez."""
    if c.watch is not None:
        c.watch.phase(0)                 # contexto + CA
    c.ctx = tlsctx.get(ca, verify)


async def send(store, dry, quiet=None, watch=None, gate=False):
    """Un lote (o la prueba sin datos). → dict de resultado; nunca lanza.
    gate=True (envío en vivo): sin memoria para el handshake → res["aborted"]."""
    t = time.ticks_ms()
    res = {"ok": False, "dry": dry, "rows": 0, "bytes": 0, "hops": []}
    verify = config.SYNC_TLS_VERIFY
    c = Conn(quiet, watch, gate)
    try:
        if verify and not timeutil.now_unix():
            raise ValueError("sin hora válida")  # no se valida un certificado sin hora
        url, tok = _url()
        if url is None:
            if not dry:
                raise ValueError("falta APPS_SCRIPT_URL / APPS_SCRIPT_TOKEN en secrets.py")
            res["mode"] = "head"         # sin Apps Script: solo prueba TLS
            # agrupados por CA: un contexto por CA, el anterior se libera antes
            for host, ca in sorted(config.SYNC_TEST_HOSTS, key=lambda h: h[1]):
                _ctx(c, ca, verify)
                st, _l, _d, sent, ms = await hop(c, host, "HEAD", "/")
                res["bytes"] += sent
                res["hops"].append([host[:16], st, ms])
            res["ok"] = True
            return res
        _ctx(c, CA, verify)              # uno para el POST y su redirección
        if dry:
            res["mode"] = "test"
            b = json.dumps({"token": tok, "test": True})

            async def write(out):
                await out.put(b)

            j = await _apps(c, url, len(b), write, res)
            res["ok"] = bool(j.get("ok") and j.get("test"))
            if not res["ok"]:
                res["error"] = "apps: %s" % str(j.get("error"))[:40]
            return res
        res["mode"] = "data"
        from sync.payload import cols, head, row, scan

        names, n_ble, n_rtd = cols()
        cur = store.cursor()
        n, size, last = scan(store, cur, config.SYNC_LIVE_BATCH, n_ble, n_rtd)
        res["cursor"], res["rows"] = cur, n
        if not n:
            res["ok"] = True             # nada pendiente: sin conexión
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
    except Abort as e:
        res["aborted"] = res["error"] = str(e)
    except Exception as e:  # noqa: BLE001 — OSError(12) sin memoria, ValueError, timeout…
        res["error"] = repr(e)[:80]
    finally:
        c.ctx = None
        res["ms"] = time.ticks_diff(time.ticks_ms(), t)
    return res
