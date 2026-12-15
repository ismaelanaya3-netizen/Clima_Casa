# Pruebas de la decodificación de la query del servidor web.
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import asyncio  # noqa: E402

import config  # noqa: E402
from web import server  # noqa: E402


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

    def test_full_segments_and_idf_floor_wait(self):
        frees = iter([3000, 3500, 9000] + [9000] * 200)    # 1.er trozo: bajo el piso
        saved = server._idf_free
        server._idf_free = lambda: next(frees)
        w0, ms0 = server.idf_waits, server.idf_wait_ms
        try:
            w = asyncio.run(_get("/api/big"))
        finally:
            server._idf_free = saved
        body = w.writes[1:]                                 # sin la cabecera
        self.assertTrue(all(n == config.HTTP_CHUNK for n in body[:-1]))
        self.assertEqual(sum(body), 7000)
        self.assertEqual((server.idf_waits - w0, server.idf_wait_ms - ms0), (1, 40))
        self.assertEqual(server.stats()["idf_min_last"], 3000)

    def test_too_many_open_sockets_closed_without_reply(self):
        server.active = config.HTTP_MAX_OPEN
        try:
            w = asyncio.run(_get("/api/small"))
        finally:
            server.active = 0
        self.assertEqual((bytes(w.out), w.closed), (b"", True))


if __name__ == "__main__":
    unittest.main()
