# Pruebas del reintento del WiFi en nivel 2 (system/degraded.py).
import asyncio
import sys
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import machine  # noqa: E402 — stub

import config  # noqa: E402
from core import lazy  # noqa: E402
from system import bootstate, rtcstate  # noqa: E402


class _RTC:
    mem = b""

    def memory(self, data=None):
        if data is None:
            return _RTC.mem
        _RTC.mem = bytes(data)


class TestDegraded(unittest.TestCase):
    def setUp(self):
        machine.RTC = _RTC
        _RTC.mem = b""
        self.ev, self.calls = [], []
        fw = types.ModuleType("system.wifi")
        fw.init = lambda tx=None, stage=None: (self.calls.append(("init", tx)), stage("wifi.act"))
        fw.connected = lambda: True
        fw.ip = lambda: "192.168.1.9"

        async def task(*a):
            self.calls.append(("task",) + a)
        fw.task = task
        fn = types.ModuleType("system.ntp")

        async def ntask():
            pass
        fn.task = ntask
        sec = types.ModuleType("secrets")
        sec.WIFI_SSID, sec.WIFI_PASS = "IA-KJ ", "x"
        saved = {k: sys.modules.get(k) for k in ("system.wifi", "system.ntp", "secrets")}
        sys.modules.update({"system.wifi": fw, "system.ntp": fn, "secrets": sec})
        for k, v in saved.items():
            self.addCleanup(lambda k=k, v=v: sys.modules.__setitem__(k, v) if v else sys.modules.pop(k, None))
        ev = lazy.event
        lazy.event = lambda kind, detail="", force=False: self.ev.append((kind, detail, force))
        self.addCleanup(setattr, lazy, "event", ev)
        lazy.unload("system.degraded")         # importarlo de nuevo con event parcheado
        from system import degraded
        self.d = degraded
        self.addCleanup(lazy.unload, "system.degraded")
        self.addCleanup(setattr, bootstate, "degraded", 0)
        ok = config.WIFI_RETRY_OK_S
        config.WIFI_RETRY_OK_S = 0
        self.addCleanup(setattr, config, "WIFI_RETRY_OK_S", ok)

    def test_backoff(self):
        a, m = config.WIFI_RETRY_AFTER_S, config.WIFI_RETRY_MAX_S
        self.assertEqual(self.d.retry_after_s(0), a)
        self.assertEqual(self.d.retry_after_s(1), 2 * a)
        self.assertEqual(self.d.retry_after_s(40), m)
        rtcstate.update(wr=2)
        self.assertEqual(self.d.retry_after_s(), min(4 * a, m))

    def test_retry_ok_goes_level_1(self):
        bootstate.degraded = 2
        rtcstate.update(dg=2, wr=1)
        seen = []
        stage = bootstate.stage
        bootstate.stage = lambda n: (seen.append(n), stage(n))
        self.addCleanup(setattr, bootstate, "stage", stage)
        self.assertTrue(asyncio.run(self.d.retry()))
        self.assertIn(("init", config.WIFI_TXPOWER_DEGRADED), self.calls)
        self.assertEqual(seen[:2], ["wifi.retry", "wifi.retry.act"])
        st = rtcstate.read()
        self.assertEqual(st.get("dg"), "1")
        self.assertNotIn("wr", st)
        self.assertEqual(st.get("sg"), "app")
        self.assertEqual(bootstate.degraded, 1)
        kinds = [e[0] for e in self.ev]
        self.assertEqual(kinds, ["wifi_retry", "wifi_retry_ok"])
        self.assertIn("intento 2", self.ev[0][1])
        self.assertTrue(all(e[2] for e in self.ev))

    def test_reset_during_retry_keeps_level_2(self):
        bootstate.degraded = 2
        rtcstate.update(dg=2)
        import system.wifi as w
        w.init = lambda *a: (_ for _ in ()).throw(SystemExit("brownout"))   # «reinicio»
        with self.assertRaises(SystemExit):
            asyncio.run(self.d.retry())
        st = rtcstate.read()
        self.assertEqual(st.get("dg"), "2")
        self.assertEqual(st.get("wr"), "1")
        self.assertTrue(st.get("sg").startswith("wifi.retry"))


if __name__ == "__main__":
    unittest.main()
