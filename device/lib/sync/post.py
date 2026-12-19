# post.py — Envío a Apps Script (commit C, 0.7.3): el protocolo, sin política.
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
#     cabeceras del 302 y el JSON corto del 200);
#   - quiet (web 503, BLE en pausa) solo durante cada handshake, si se pasa.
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


# ---------------------------------------------------------------- cuerpo JSON

def cols():
    ble = [c[0] for c in config.CHANNELS if c[2] == "ble"]
    rtd = [c[0] for c in config.CHANNELS if c[2] == "rtd"]
    out = []
    for c in ble:
        out.append(c + "_t")
        out.append(c + "_h")
    for c in rtd:
        out.append(c + "_t")
    return out, len(ble), len(rtd)


def _c100(v):
    if v is None:
        return "null"
    s = "-" if v < 0 else ""
    v = -v if v < 0 else v
    return "%s%d.%02d" % (s, v // 100, v % 100)


def _p100(v):
    return "null" if v is None else "%d.%d" % (v // 100, (v % 100) // 10)


def row(buf, n_ble, n_rtd):
    """Registro binario → '[ts,T,H,…,T]' (str), como lo espera Code.gs."""
    from storage import record

    ts, tb, hb, tr = record.unpack(buf, n_ble, n_rtd)
    parts = [str(ts)]
    for i in range(n_ble):
        parts.append(_c100(tb[i]))
        parts.append(_p100(hb[i]))
    for v in tr:
        parts.append(_c100(v))
    return "[" + ",".join(parts) + "]"


def head(tok, names):
    return '{"token":%s,"device":"clima-casa","fw":%s,"cols":%s,"rows":[' % (
        json.dumps(tok), json.dumps(config.FW_VERSION), json.dumps(names))


def scan(store, cursor, limit, n_ble, n_rtd):
    """1.ª pasada: → (filas, bytes de las filas con sus comas, ts del último)."""
    from storage import record

    n = size = last = 0
    for r in store.iter_after(cursor, limit):
        size += len(row(r, n_ble, n_rtd)) + (1 if n else 0)
        last = record.ts_of(r)
        n += 1
    return n, size, last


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


async def hop(ctx, host, method, path, buf, body=None, quiet=None, watch=None):
    """Una petición HTTP/1.0 por TLS. body: None o (largo, async fn(out)).
    → (estado, Location, cuerpo, bytes enviados, ms)."""
    t = time.ticks_ms()
    await resolve(host)
    r = w = None
    began = False
    try:
        if quiet is not None:
            await quiet.begin()
            began = True
        if watch is not None:
            watch.phase(1)               # conexión + handshake
        r, w = await asyncio.open_connection(host, PORT, ssl=ctx or True, server_hostname=host)
        first = ("%s %s HTTP/1.0\r\nHost: %s\r\n" % (method, path, host)).encode()
        w.write(first)
        await w.drain()                  # aquí corre el handshake
        if began:
            quiet.end()                  # el resto ya no necesita silencio
            began = False
        if watch is not None:
            watch.phase(2)               # petición + respuesta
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
            quiet.end()
        if w is not None:
            try:
                w.close()
                await w.wait_closed()
            except Exception:  # noqa: BLE001
                pass


async def _apps(ctx, url, length, write, buf, quiet, watch, res):
    """POST + redirección → dict JSON de Code.gs."""
    host, path = split_url(url)
    st, loc, data, sent, ms = await hop(ctx, host, "POST", path, buf, (length, write),
                                        quiet, watch)
    res["bytes"] += sent
    res["hops"].append([host[:16], st, ms])
    if st in (301, 302, 303, 307, 308) and loc:
        host, path = split_url(loc)
        if not host_ok(host):
            raise ValueError("redirección a %s" % host[:32])
        st, loc, data, sent, ms = await hop(ctx, host, "GET", path, buf, None, quiet, watch)
        res["bytes"] += sent
        res["hops"].append([host[:16], st, ms])
    if st != 200:
        raise ValueError("HTTP %d" % st)
    return json.loads(data)


async def send(store, dry, quiet=None, watch=None):
    """Un lote (o la prueba sin datos). → dict de resultado; nunca lanza."""
    t = time.ticks_ms()
    res = {"ok": False, "dry": dry, "rows": 0, "bytes": 0, "hops": []}
    verify = config.SYNC_TLS_VERIFY
    buf = bytearray(config.SYNC_LIVE_RESP_B)
    try:
        if verify and not timeutil.now_unix():
            raise ValueError("sin hora válida")  # no se valida un certificado sin hora
        url, tok = _url()
        if url is None:
            if not dry:
                raise ValueError("falta APPS_SCRIPT_URL / APPS_SCRIPT_TOKEN en secrets.py")
            res["mode"] = "head"         # sin Apps Script: solo prueba TLS
            for host, ca in config.SYNC_TEST_HOSTS:
                if watch is not None:
                    watch.phase(0)
                ctx = tlsctx.get(ca, verify)
                st, _l, _d, sent, ms = await hop(ctx, host, "HEAD", "/", buf, None, quiet,
                                                 watch)
                res["bytes"] += sent
                res["hops"].append([host[:16], st, ms])
            res["ok"] = True
            return res
        if watch is not None:
            watch.phase(0)               # contexto + CA (uno para POST y redirección)
        ctx = tlsctx.get(CA, verify)
        if dry:
            res["mode"] = "test"
            b = json.dumps({"token": tok, "test": True})

            async def write(out):
                await out.put(b)

            j = await _apps(ctx, url, len(b), write, buf, quiet, watch, res)
            res["ok"] = bool(j.get("ok") and j.get("test"))
            if not res["ok"]:
                res["error"] = "apps: %s" % str(j.get("error"))[:40]
            return res
        res["mode"] = "data"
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

        j = await _apps(ctx, url, length, write, buf, quiet, watch, res)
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
    except Exception as e:  # noqa: BLE001 — OSError(12) sin memoria, ValueError, timeout…
        res["error"] = repr(e)[:80]
    finally:
        res["ms"] = time.ticks_diff(time.ticks_ms(), t)
    return res
