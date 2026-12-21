# Pruebas del «silencio» durante un envío TLS en vivo (0.7.1): web en 503 con
# Retry-After: 5 sin contar para el watchdog, BLE en pausa y reanudado.
import asyncio
import sys
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
if "bluetooth" not in sys.modules:          # radio: solo para importar ble.scanner
    _bt = types.ModuleType("bluetooth")
    _bt.__getattr__ = lambda attr: 0
    sys.modules["bluetooth"] = _bt
import config  # noqa: E402
from ble import scanner  # noqa: E402
from web import server  # noqa: E402

from test_web import _get  # noqa: E402


class _BLE:
    def __init__(self):
        self.calls = []

    def gap_scan(self, *a):
        self.calls.append(a[0] if a else "?")


class TestQuiet(unittest.TestCase):
    def setUp(self):
        self.routes = dict(server.routes)
        server.routes["/api/small"] = lambda req: (200, "application/json", '{"ok":1}', None)
        self.ble = _BLE()
        self.saved = (scanner._ble, scanner._paused, scanner._scanning)
        scanner._ble, scanner._paused, scanner._scanning = self.ble, False, True

    def tearDown(self):
        server.routes = self.routes
        server.hold = False
        scanner._ble, scanner._paused, scanner._scanning = self.saved

    def test_hold_gives_sync_503_not_counted(self):
        r0, h0 = server.rejected, server.held
        server.hold = True
        w = asyncio.run(_get("/api/small"))
        self.assertTrue(w.out.startswith(b"HTTP/1.0 503"))
        self.assertIn(b"Retry-After: 10", w.out)
        self.assertIn(b"X-Clima-Sync: 1", w.out)            # el dashboard conserva lo último
        self.assertIn(b'"sync":true', w.out)
        self.assertEqual((server.rejected - r0, server.held - h0), (0, 1))
        self.assertEqual(server.stats()["held"], server.held)
        server.hold = False
        self.assertTrue(asyncio.run(_get("/api/small")).out.startswith(b"HTTP/1.0 200"))

    def test_hold_limits_open_sockets(self):
        # 0.7.6: durante el envío, más de WEB_SYNC_MAX_OPEN sockets → cerrar sin leer
        from test_web import FakeWriter
        server.hold = True
        a0, d0, r0 = server.active, server.dropped, server.refused
        server.active = config.WEB_SYNC_MAX_OPEN
        try:
            w = FakeWriter()
            asyncio.run(server._handle(None, w))
        finally:
            server.active = a0
        self.assertEqual(w.out, b"")
        self.assertEqual((server.dropped - d0, server.refused - r0), (1, 1))
        server.hold = False                                  # fuera del envío: no cuenta
        server.active = config.WEB_SYNC_MAX_OPEN - 1
        try:
            if config.WEB_SYNC_MAX_OPEN - 1 < config.HTTP_MAX_OPEN:
                self.assertTrue(asyncio.run(_get("/api/small")).out.startswith(b"HTTP/1.0 200"))
        finally:
            server.active = a0
        self.assertEqual(server.dropped - d0, 1)

    def test_hold_read_timeout_counted(self):
        # 0.7.7: durante el envío, una petición que no se lee a tiempo se cierra sin
        # respuesta; ahora cuenta en hold_lost (antes no lo veía ningún contador)
        from test_web import FakeWriter

        class Slow:
            async def readline(self):
                await asyncio.sleep(5)
        saved = config.WEB_SYNC_READ_S
        self.assertEqual(saved, 3)                          # 1 s vencía con el handshake
        config.WEB_SYNC_READ_S = 0.05
        server.hold = True
        n0 = server.hold_lost
        try:
            w = FakeWriter()
            asyncio.run(server._handle(Slow(), w))
        finally:
            config.WEB_SYNC_READ_S = saved
        self.assertEqual(w.out, b"")
        self.assertEqual(server.hold_lost - n0, 1)
        self.assertEqual(server.stats()["hold_lost"], server.hold_lost)
        server.hold = False                                 # fuera del envío: no cuenta
        config.HTTP_TIMEOUT_S, t = 0.05, config.HTTP_TIMEOUT_S
        try:
            asyncio.run(server._handle(Slow(), FakeWriter()))
        finally:
            config.HTTP_TIMEOUT_S = t
        self.assertEqual(server.hold_lost - n0, 1)

    def test_time_wait_estimate(self):
        saved = (server._closes[:], server._nclose, server._now)
        try:
            server._closes[:] = [0] * len(server._closes)
            server._nclose = 0
            now = [100000]
            server._now = lambda: now[0]
            for k in range(3):
                asyncio.run(_get("/api/small"))
            self.assertEqual(server.tw(), 3)
            now[0] += config.LWIP_TIME_WAIT_MS + 1
            self.assertEqual(server.tw(), 0)
            for k in range(40):                              # tope: el anillo
                asyncio.run(_get("/api/small"))
            self.assertEqual(server.tw(), len(server._closes))
            self.assertIn("tw", server.stats())
        finally:
            server._closes[:], server._nclose, server._now = saved

    def test_pause_resume(self):
        scanner.pause()
        self.assertTrue(scanner._paused)
        self.assertFalse(scanner._scanning)
        self.assertEqual(self.ble.calls, [None])          # gap_scan(None) = detener
        scanner.pause()                                   # idempotente
        self.assertEqual(self.ble.calls, [None])
        scanner.resume()
        self.assertFalse(scanner._paused)
        self.assertTrue(scanner._scanning)
        self.assertEqual(self.ble.calls[1], 0)            # gap_scan(0, …) = indefinido

    def test_quiet_begin_end(self):
        from sync import quiet

        async def go():
            await quiet.begin()
            during = (server.hold, scanner._paused)
            quiet.end()
            return during

        self.assertEqual(asyncio.run(go()), (config.TLS_WEB_HOLD, config.TLS_PAUSE_BLE))
        self.assertFalse(server.hold)
        self.assertFalse(scanner._paused)


if __name__ == "__main__":
    unittest.main()
