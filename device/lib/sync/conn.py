# conn.py — Una petición HTTPS del envío, POR PASOS (0.7.6). Separado de post.py
# (que queda con el protocolo: Apps Script, Telegram, la prueba sin datos).
#
# 0.7.5 abría con asyncio.open_connection(): un OSError(12) no decía si falló
# getaddrinfo, socket, connect o wrap_socket. Aquí cada paso se nombra (c.step):
#   dns → socket → connect → wrap → handshake → send → response
# y si falla queda en c.fail: host, paso, salto, ESP-IDF libre y bloque mayor en
# el momento del fallo, sockets web abiertos y PCB web estimados en TIME_WAIT
# (web.server.tw(): cierres en los últimos config.LWIP_TIME_WAIT_MS; lwIP no los
# expone a Python). Lo imprime live.py / tlstest y va al log.
# Cómo se ve cada causa (MicroPython 1.23 + ESP-IDF 5.0.4):
#   - sin sockets de lwIP (CONFIG_LWIP_MAX_SOCKETS=10): socket → OSError(23) ENFILE
#     (modsocket.c ya recolecta y reintenta una vez);
#   - sin PCB TCP (MAX_ACTIVE_TCP=16; con MEMP_MEM_MALLOC=1 son malloc): connect;
#   - sin bloque contiguo para mbedTLS (in_buf ~16,7 KB): wrap → OSError(12)
#     (MBEDTLS_ERR_SSL_ALLOC_FAILED se convierte en ENOMEM), o handshake con un
#     MBEDTLS_ERR_*_ALLOC_FAILED.
# Reintento (0.7.6): un salto que falla por memoria en socket/connect/wrap/
# handshake (nada de HTTP salió todavía) se reintenta UNA vez tras
# config.SYNC_LIVE_RETRY_MS y gc.collect(); si sale bien no es un fallo (queda en
# c.retries). El gate se vuelve a evaluar antes del reintento.
import asyncio
import gc
import time

import config
from system import health

PORT = 443
RETRY_STEPS = ("socket", "connect", "wrap", "handshake")
# errores de memoria: los *_ALLOC_FAILED de mbedTLS (SSL, MD, PK, X509, CIPHER,
# MPI, ECP), además de ENOMEM y ENOBUFS
_ALLOC = (-0x7F00, -0x5180, -0x3F80, -0x2880, -0x6180, -0x0010, -0x4D80)


def _errno(e):
    return e.args[0] if isinstance(e, OSError) and e.args else None


def is_alloc(e):
    import errno

    n = _errno(e)
    return n is not None and (n in _ALLOC or n in (errno.ENOMEM, errno.ENOBUFS))


def _tcp_err(n):
    """¿Error de la conexión TCP? (con connect no bloqueante sale en el 1.er write)."""
    import errno

    return n in (errno.ECONNREFUSED, errno.ETIMEDOUT, errno.EHOSTUNREACH, errno.ECONNRESET,
                 errno.ENOTCONN, errno.ECONNABORTED)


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


async def resolve(host):
    """DNS con reintentos (OSError(-202) = EAI_FAIL de lwIP). _open resuelve
    otra vez, pero ya de la caché de lwIP."""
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


def net():
    """(sockets web abiertos, PCB web estimados en TIME_WAIT); None si no hay web."""
    import sys

    s = sys.modules.get("web.server")
    if s is None:
        return None, None
    return s.active, s.tw()


class Conn:
    """Lo que comparten los saltos de UN envío: el contexto TLS (uno, creado una
    vez), el búfer fijo de respuesta (se reserva tras el primer handshake),
    quiet, la medición, el control previo al handshake (gate) y el diagnóstico."""

    def __init__(self, quiet=None, watch=None, gate=False):
        self.quiet, self.watch, self.gate = quiet, watch, gate
        self.ctx = None
        self.held = False
        self._buf = self._resp = None
        self.step = None
        self.nhop = 0          # saltos empezados
        self.big = None        # bloque mayor de ESP-IDF antes del último handshake
        self.fail = None
        self.ca_fail = None    # diagnóstico de la carga de la CA (0.7.8)
        self.retries = []

    async def hold(self):
        """quiet desde la PRIMERA conexión hasta el final de la última respuesta
        (0.7.5): la web no atiende nada durante todo el envío."""
        if self.quiet is not None and not self.held:
            await self.quiet.begin()
            self.held = True

    def release(self):
        if self.held:
            self.quiet.end()
            self.held = False

    def bufs(self):
        """(búfer de lectura/escritura, httpresp.Resp): fijos, reservados tras el
        primer handshake y reutilizados en los saltos siguientes."""
        if self._buf is None:
            from sync import httpresp

            self._buf = bytearray(config.SYNC_LIVE_RESP_B)
            self._resp = httpresp.Resp()
        self._resp.reset()
        return self._buf, self._resp

    def check(self, host):
        """Justo antes del handshake: mide ESP-IDF (idf_pre_hs) y, con gate,
        aborta SIN intentarlo si no alcanza o si el montón de Python ya creció."""
        w = self.watch
        if w is None:
            return
        f, b = w.pre_handshake()
        self.big = b
        if not self.gate:
            return
        if w.grown():
            raise Abort("el montón de Python creció (%d) antes de %s" % (w.grown(), host[:24]))
        if f < config.SYNC_LIVE_PRE_HS_MIN or b < config.SYNC_LIVE_PRE_HS_BIG_MIN:
            raise Abort("idf_pre_hs %d (bloque %d) < %d (%d) antes de %s" % (
                f, b, config.SYNC_LIVE_PRE_HS_MIN, config.SYNC_LIVE_PRE_HS_BIG_MIN, host[:24]))

    def failed(self, host, e):
        """Foto del momento del fallo (memoria y sockets): c.fail."""
        if self.step == "handshake" and _tcp_err(_errno(e)):
            self.step = "connect"        # el TCP no llegó a conectar
        f, b, _ = health.idf()
        web, tw = net()
        self.fail = {"host": host[:24], "step": self.step, "hop": self.nhop, "idf": f,
                     "big": b, "big_pre": self.big, "web_open": web, "web_tw": tw,
                     "err": repr(e)[:48]}
        return self.fail

    def failed_ca(self, info):
        """Fallo al cargar la CA (paso "ca", 0.7.8): info de tlsctx.CAError."""
        web, tw = net()
        self.fail = {"host": info["file"], "step": "ca", "hop": self.nhop, "idf": info["idf"],
                     "big": info["big"], "big_pre": None, "web_open": web, "web_tw": tw,
                     "err": info["err"], "ca": info}
        return self.fail


def _writable(s):
    from asyncio import core

    yield core._io_queue.queue_write(s)


async def _open(c, host):
    """open_connection de asyncio 1.23, paso a paso (c.step) y sin dejar el socket
    crudo abierto si wrap_socket falla. → (r, w)."""
    import socket
    from errno import EINPROGRESS

    c.step = "dns"
    ai = socket.getaddrinfo(host, PORT, 0, socket.SOCK_STREAM)[0]
    c.step = "socket"
    s = socket.socket(ai[0], ai[1], ai[2])
    try:
        s.setblocking(False)
        c.step = "connect"
        try:
            s.connect(ai[-1])
        except OSError as e:
            if e.errno != EINPROGRESS:
                raise
        c.step = "wrap"
        s = c.ctx.wrap_socket(s, server_hostname=host, do_handshake_on_connect=False)
        s.setblocking(False)
        c.step = "connect"
        await _writable(s)               # TCP conectado (o error en el primer write)
    except BaseException:
        s.close()
        raise
    ss = asyncio.StreamReader(s)      # = Stream (asyncio 1.23 no exporta "Stream")
    return ss, ss


async def _close(w):
    if w is not None:
        try:
            w.close()
            await w.wait_closed()
        except Exception:  # noqa: BLE001
            pass


async def _connect(c, host, first):
    """Conexión + handshake (la primera línea de la petición lo dispara)."""
    if c.watch is not None:
        c.watch.phase(1)                 # conexión + handshake
    c.check(host)
    r = w = None
    try:
        r, w = await _open(c, host)
        c.step = "handshake"
        w.write(first)
        await w.drain()                  # aquí corre el handshake
        health.tls_hs += 1               # desde el arranque (diagnóstico del paso ca)
        return r, w
    except BaseException:
        await _close(w)
        raise


async def hop(c, host, method, path, body=None):
    """Una petición HTTP/1.0 por TLS con c.ctx. body: None o (largo, async fn(out)).
    → (estado, httpresp.Resp, bytes enviados, ms)."""
    t = time.ticks_ms()
    c.nhop += 1
    c.step = "dns"
    await resolve(host)
    first = ("%s %s HTTP/1.0\r\nHost: %s\r\n" % (method, path, host)).encode()
    r = w = None
    try:
        await c.hold()
        for k in (0, 1):
            try:
                r, w = await _connect(c, host, first)
                break
            except Abort:
                raise
            except Exception as e:  # noqa: BLE001
                c.failed(host, e)
                if k or c.step not in RETRY_STEPS or not is_alloc(e):
                    raise
                c.retries.append([host[:16], c.step, e.args[0], c.fail["big"]])
                gc.collect()
                await asyncio.sleep_ms(config.SYNC_LIVE_RETRY_MS)
                gc.collect()
        c.fail = None                    # el reintento salió: no es un fallo
        if c.watch is not None:
            c.watch.phase(2)             # petición + respuesta
        c.step = "send"
        buf, resp = c.bufs()
        out = Out(w, buf)
        if body is None:
            await out.put("Connection: close\r\n\r\n")
        else:
            await out.put("Content-Type: application/json\r\nContent-Length: %d\r\n"
                          "Connection: close\r\n\r\n" % body[0])
            await body[1](out)
        await out.flush()
        sent = len(first) + out.sent
        from sync import httpresp

        c.step = "response"
        await httpresp.read(r, buf, resp)
        c.step = None
        return resp.status, resp, sent, time.ticks_diff(time.ticks_ms(), t)
    except Abort:
        raise
    except Exception as e:  # noqa: BLE001
        if c.fail is None:
            c.failed(host, e)
        raise
    finally:
        await _close(w)
