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


if __name__ == "__main__":
    unittest.main()
