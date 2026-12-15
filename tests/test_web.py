# Pruebas de la decodificación de la query del servidor web.
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import asyncio  # noqa: E402

import config  # noqa: E402
from web import server  # noqa: E402
from web import watchdog  # noqa: E402


class FakeWriter:
    def __init__(self):
        self.out = bytearray()
        self.writes = []
        self.closed = False

    def write(self, b):
        self.out += b
        self.writes.append(len(b))

    async def drain(self):
        await asyncio.sleep(0)

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


def _reader(text):
    r = asyncio.StreamReader()
    r.feed_data(text.encode())
    r.feed_eof()
    return r


async def _get(path):
    w = FakeWriter()
    await server._handle(_reader("GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % path), w)
    return w


class TestQuery(unittest.TestCase):
    def test_parse(self):
        q = server.parse_query("ch=hab_bebe%2Crtd_exterior&from=1&x=a+b&y=%E2%82%AC&z")
        self.assertEqual(q, {"ch": "hab_bebe,rtd_exterior", "from": "1", "x": "a b",
                             "y": "€", "z": ""})
        self.assertEqual(server.unquote("100%"), "100%")
        self.assertEqual(server.unquote("%zz"), "%zz")



class TestOneAtATime(unittest.TestCase):
    def setUp(self):
        self.saved = (config.HTTP_PACE_MS, dict(server.routes))
        config.HTTP_PACE_MS = 1
        server.routes["/api/big"] = lambda req: (200, "application/json",
                                                 ('"%04d",' % i for i in range(1000)), None)
        server.routes["/api/small"] = lambda req: (200, "application/json", '{"ok":1}', None)

    def tearDown(self):
        config.HTTP_PACE_MS, server.routes = self.saved[0], self.saved[1]

    def test_second_request_gets_503_and_chunks_are_small(self):
        async def go():
            big = asyncio.ensure_future(_get("/api/big"))
            await asyncio.sleep(0.003)                 # la grande está respondiendo
            busy_api = await _get("/api/small")
            busy_page = await _get("/")
            w = await big
            after = await _get("/api/small")
            return w, busy_api, busy_page, after
        w, busy_api, busy_page, after = asyncio.run(go())
        self.assertTrue(w.out.startswith(b"HTTP/1.0 200"))
        self.assertTrue(w.out.endswith(b'"0999",'))
        self.assertLessEqual(max(w.writes), config.HTTP_CHUNK + 16)
        self.assertGreater(len(w.writes), 3)
        self.assertTrue(busy_api.out.startswith(b"HTTP/1.0 503"))
        self.assertIn(b"Retry-After: 1", busy_api.out)
        self.assertIn(b"refresh", busy_page.out)       # la página se recarga sola
        self.assertTrue(after.out.startswith(b"HTTP/1.0 200"))
        self.assertEqual(after.writes, [len(after.out)])  # cabecera + cuerpo en 1 escritura
        self.assertTrue(all(x.closed for x in (w, busy_api, busy_page, after)))
        st = server.stats()
        self.assertEqual((st["active"], st["busy"]), (0, 0))
        self.assertGreaterEqual(st["rejected"], 2)

    def _with_free(self, values, path="/api/big"):
        it = iter(values)
        saved = server._idf_free
        server._idf_free = lambda: next(it)
        try:
            return asyncio.run(_get(path))
        finally:
            server._idf_free = saved

    def test_memory_gate_waits_then_sends_small_chunks(self):
        hi, lo = 50000, 5000
        w0, ms0 = server.idf_waits, server.idf_wait_ms
        # inicio, antes/después de la cabecera, 1.er trozo espera 2 vueltas, luego todo bien
        w = self._with_free([hi, hi, hi, lo, lo, hi] + [hi] * 400)
        body = w.writes[1:]
        self.assertTrue(all(n == config.HTTP_CHUNK for n in body[:-1]))
        self.assertEqual(sum(body), 7000)
        self.assertEqual((server.idf_waits - w0, server.idf_wait_ms - ms0), (1, 40))
        self.assertGreaterEqual(server.stats()["idf_min_last"], hi)

    def test_memory_never_returns_aborts(self):
        saved = config.HTTP_IDF_WAIT_MS
        config.HTTP_IDF_WAIT_MS = 60
        a0 = server.aborted
        try:
            w = self._with_free([50000, 50000, 50000] + [3000] * 50)
        finally:
            config.HTTP_IDF_WAIT_MS = saved
        self.assertEqual(server.aborted - a0, 1)
        self.assertEqual(len(w.writes), 1)            # solo la cabecera
        self.assertTrue(w.closed)
        self.assertEqual((server.busy, server.active), (0, 0))

    def test_no_memory_at_start_503(self):
        m0 = server.mem_busy
        w = self._with_free([3000], "/api/small")
        self.assertTrue(w.out.startswith(b"HTTP/1.0 503"))
        self.assertEqual(server.mem_busy - m0, 1)

    def test_response_deadline(self):
        saved = (config.HTTP_RESPONSE_MAX_S, config.HTTP_IDF_WAIT_MS)
        config.HTTP_RESPONSE_MAX_S, config.HTTP_IDF_WAIT_MS = 0.1, 100000
        a0 = server.aborted
        try:
            w = self._with_free([50000, 50000, 50000] + [3000] * 1000)
        finally:
            config.HTTP_RESPONSE_MAX_S, config.HTTP_IDF_WAIT_MS = saved
        self.assertEqual(server.aborted - a0, 1)
        self.assertTrue(w.closed)
        self.assertEqual(server.busy, 0)

    def test_too_many_open_sockets_closed_without_reply(self):
        server.active = config.HTTP_MAX_OPEN
        try:
            w = asyncio.run(_get("/api/small"))
        finally:
            server.active = 0
        self.assertEqual((bytes(w.out), w.closed), (b"", True))



class _Reset(Exception):
    pass


class TestWatchdog(unittest.TestCase):
    def test_cancels_long_response_then_restarts_then_resets_board(self):
        calls = []
        saved = (watchdog.WD_EVERY_S, watchdog.restart_server, watchdog.health.restart,
                 config.HTTP_STALL_S)
        watchdog.WD_EVERY_S = 0.01
        config.HTTP_STALL_S = 0

        async def fake_restart():
            calls.append("server")

        def fake_reset(why, **kw):
            calls.append(why)
            raise _Reset()                             # machine.reset() no vuelve
        watchdog.restart_server, watchdog.health.restart = fake_restart, fake_reset

        async def go():
            # 1) respuesta trabada más de HTTP_BUSY_MAX_S → cancelada
            stuck = asyncio.ensure_future(asyncio.sleep(10))
            server.busy, server._task = 1, stuck
            server._busy_ms = server._now() - (config.HTTP_BUSY_MAX_S + 1) * 1000
            wd = asyncio.ensure_future(watchdog.run())
            await asyncio.sleep(0.05)
            self.assertTrue(stuck.cancelled())
            server.busy, server._task = 0, None
            # 2) clientes rechazados sin servir nada → reinicia el servidor y luego la tarjeta
            server._waiting_mark = server.rejected
            server.rejected += 3
            while "server" not in calls:
                await asyncio.sleep(0.01)
            server.rejected += 2                       # tras reiniciar, siguen rechazados
            try:
                await asyncio.wait_for(wd, 1)
            except _Reset:
                pass
        try:
            c0 = server.wd_cancels
            asyncio.run(go())
            self.assertEqual(server.wd_cancels - c0, 1)
        finally:
            (watchdog.WD_EVERY_S, watchdog.restart_server, watchdog.health.restart,
             config.HTTP_STALL_S) = saved
        self.assertEqual(calls[:2], ["server", "web_hung"])


if __name__ == "__main__":
    unittest.main()
