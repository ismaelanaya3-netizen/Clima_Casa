# Pruebas del formato de la memoria RTC y del motivo del reinicio.
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
from system import rtcstate  # noqa: E402


class FakeRTC:
    mem = b""

    def memory(self, data=None):
        if data is None:
            return FakeRTC.mem
        FakeRTC.mem = bytes(data)


class TestFormat(unittest.TestCase):
    def test_parse_dump(self):
        d = rtcstate.parse(b"why=deploy;risk=sync:tls:api.telegram.org;lu=1765000000")
        self.assertEqual(d, {"why": "deploy", "risk": "sync:tls:api.telegram.org",
                             "lu": "1765000000"})
        self.assertEqual(rtcstate.parse(rtcstate.dump(d)), d)
        self.assertEqual(rtcstate.dump({"a": 1, "b": None}), b"a=1")

    def test_garbage(self):
        self.assertEqual(rtcstate.parse(b"\xff\xfe\x00"), {})
        self.assertEqual(rtcstate.parse(b""), {})
        self.assertEqual(rtcstate.parse(b"cc:crash"), {})    # formato anterior


class TestHealth(unittest.TestCase):
    def setUp(self):
        import machine

        self.m = machine
        machine.RTC = FakeRTC
        machine.PWRON_RESET, machine.HARD_RESET, machine.WDT_RESET = 1, 2, 3
        self.cause = 2
        machine.reset_cause = lambda: self.cause
        rtcstate.machine = machine
        import importlib

        from system import health
        self.h = importlib.reload(health)

    def boot(self, mem, cause):
        FakeRTC.mem = mem
        self.cause = cause
        self.h.begin()
        return self.h.app

    def test_reasons(self):
        self.assertEqual(self.boot(b"why=sync_ok", 2), "sync_ok")
        self.assertFalse(self.h.unexpected())
        self.assertEqual(self.boot(b"risk=sync:tls:script.google.com", 3),
                         "wdt@sync:tls:script.google.com")
        self.assertTrue(self.h.unexpected())
        self.assertEqual(self.boot(b"risk=ble_init", 2), "hard@ble_init")
        self.assertEqual(self.boot(b"", 2), "hard?")
        self.assertEqual(self.boot(b"why=crash", 2), "crash")
        self.assertTrue(self.h.unexpected())

    def test_keeps_only_persistent_keys(self):
        self.boot(b"why=sync_req;sync=1;sr=hourly;lu=123;risk=x", 2)
        self.assertEqual(rtcstate.read(), {"lu": "123"})

    def test_poweron_ignores_rtc(self):
        self.assertEqual(self.boot(b"why=deploy", 1), "none")


class TestMemThresholds(unittest.TestCase):
    """MEM_WARN/CRITICAL se evalúan sobre el libre REAL (0.6.1, MicroPython 1.23)."""

    def setUp(self):
        import importlib

        from system import health
        self.h = importlib.reload(health)
        self.restarts = []
        self.h.restart = lambda why, **k: self.restarts.append(why)

    def snap(self, gc_free, real):
        self.h.snapshot = lambda: {"gc_free": gc_free, "gc_alloc": 90000, "gc_min_free": 0,
                                   "gc_real_free_est": real, "gc_heap_est": 90000 + real,
                                   "idf_free": 8000, "idf_largest": gc_free - real,
                                   "idf_min_free": 0}

    def test_gc_free_with_idf_block_is_not_enough(self):
        import config

        self.snap(20000, config.MEM_CRITICAL_BYTES - 1)   # gc_free alto, libre real bajo
        for _ in range(config.MEM_CRITICAL_CHECKS):
            self.h.check()
        self.assertEqual(self.restarts, ["mem_low"])

    def test_recovery_resets_count(self):
        import config

        self.snap(20000, config.MEM_CRITICAL_BYTES - 1)
        self.h.check()
        self.snap(20000, config.MEM_WARN_BYTES)
        for _ in range(config.MEM_CRITICAL_CHECKS):
            self.h.check()
        self.assertEqual(self.restarts, [])


if __name__ == "__main__":
    unittest.main()
