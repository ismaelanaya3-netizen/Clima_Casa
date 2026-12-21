# Pruebas del registro de arranque (motivo, etapa, contador, modo degradado).
import os
import tempfile
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import machine  # noqa: E402 — stub

from system import bootinfo, bootstate, events, rtcstate  # noqa: E402


class _RTC:
    mem = b""

    def memory(self, data=None):
        if data is None:
            return _RTC.mem
        _RTC.mem = bytes(data)


class _Pin:
    IN, PULL_UP = 1, 2
    level = 1

    def __init__(self, *a):
        pass

    def value(self):
        return _Pin.level


class _Mem:
    v = 15
    strap = 0x1b

    def __getitem__(self, addr):
        if addr == bootinfo.STRAP_REG:
            return 0xFF00 | _Mem.strap          # bits altos: se descartan
        assert addr == bootinfo.RESET_STATE_REG
        return 0xF000 | _Mem.v      # bits altos = CPU APP: se descartan


class TestBootInfo(unittest.TestCase):
    def setUp(self):
        for n, v in (("PWRON_RESET", 1), ("HARD_RESET", 2), ("WDT_RESET", 3), ("DEEPSLEEP_RESET", 4),
                     ("SOFT_RESET", 5)):
            setattr(machine, n, v)
        machine.RTC, machine.Pin, machine.mem32 = _RTC, _Pin, _Mem()
        self.cause = 1
        machine.reset_cause = lambda: self.cause
        _RTC.mem = b""
        self.path = os.path.join(tempfile.mkdtemp(), "events.txt")
        self._add = events.add
        self.addCleanup(setattr, events, "add", self._add)
        self.addCleanup(setattr, bootstate, "quiet", False)
        for k in ("cause", "raw", "idf", "prev", "gpio0", "strap"):     # estado del módulo: no contagiar
            self.addCleanup(setattr, bootstate, k, None)
        self.addCleanup(setattr, bootstate, "degraded", 0)
        self.addCleanup(setattr, bootstate, "boot_no", 0)
        self.addCleanup(setattr, bootstate, "deg_new", False)
        self.addCleanup(bootstate.deg_boot.clear)
        events.add = lambda kind, detail="", **k: self._add(kind, detail, path=self.path, **k)

    def boot(self, now, raw=15, cause=1):
        _Mem.v, self.cause = raw, cause
        return bootinfo.record(now)

    def test_idf_names(self):
        n = bootinfo.idf_name
        self.assertEqual(n(15, "pwron", False), "BROWNOUT")
        self.assertEqual(n(1, "pwron", False), "POWERON")
        # ISR del detector de brownout de ESP-IDF → esp_restart(): registro 12 (o 3/14)
        for r in (3, 12, 14):
            self.assertEqual(n(r, "pwron", False), "BROWNOUT")
        self.assertEqual(n(12, "hard", False), "PANIC")
        self.assertEqual(n(12, "hard", True), "SW")
        self.assertEqual(n(12, "wdt", False), "TASK_WDT")
        self.assertEqual(n(8, "wdt", False), "INT_WDT")
        self.assertEqual(n(None, "pwron", False), "UNKNOWN")

    def test_brownout_loop_goes_degraded_and_writes_little(self):
        d = self.boot(1000)
        self.assertIn("pwron/BROWNOUT(15)", d)
        self.assertIn("prev=-", d)
        bootinfo.stage("wifi")                       # el arranque murió aquí
        self.boot(1007)
        self.assertEqual(bootstate.prev, "wifi")
        for i in range(2, 4):
            self.boot(1000 + 7 * i)
        self.assertTrue(bootstate.boot_loop)
        self.assertEqual(bootstate.boots, 4)
        self.assertEqual(bootstate.degraded, 1)
        self.assertTrue(bootstate.quiet)
        events.add("uart_rx", "silenciado")          # en ciclo, nada más se anota
        for i in range(4, 40):
            self.boot(1000 + 3 * i)
        self.assertEqual(bootstate.degraded, 2)
        ev = events.recent(self.path)
        self.assertEqual({e["kind"] for e in ev}, {"boot", "degraded"})
        boots = [e for e in ev if e["kind"] == "boot"]
        self.assertEqual(len(boots), 10 + 3)         # 1..10 y luego cada 10 (20, 30)
        self.assertIn("LOOP dg=2", boots[-1]["detail"])
        self.assertTrue(boots[-1]["detail"].startswith("#40 "), boots[-1])   # n=40
        deg = [e["detail"] for e in ev if e["kind"] == "degraded"]
        self.assertEqual(len(deg), 2)                # uno por nivel, aunque el ciclo silencie
        self.assertTrue(deg[0].startswith("nivel 1 activado en el arranque #4 "), deg[0])
        self.assertTrue(deg[1].startswith("nivel 2 activado en el arranque #9 "), deg[1])
        st = bootinfo.as_dict()
        self.assertEqual((st["boot_no"], st["degraded_since_boot"], st["degraded_levels"],
                          st["degraded_new"]), (40, 9, {"1": 4, "2": 9}, False))
        self.assertIn("desde el arranque #9", st["degraded_text"])
        self.assertIn("arranque actual #40", st["degraded_text"])

    def test_context_and_wifi_retry_fail(self):
        self.boot(1000, raw=1)
        rtcstate.update(risk="sync:tls:api.example", sg="wifi.retry", su=605, wr=2, dg=2)
        d = self.boot(1700, raw=12)
        self.assertIn("pwron/BROWNOUT(12)", d)
        self.assertIn("prev=wifi.retry@605s", d)
        self.assertIn("risk=sync:tls:api.example", d)
        ev = [e for e in events.recent(self.path) if e.get("kind") == "wifi_retry_fail"]
        self.assertEqual(len(ev), 1)
        self.assertIn("intento 2", ev[0]["detail"])

    def test_window_and_planned_resets(self):
        for i in range(3):
            self.boot(1000 + i)
        rtcstate.update(why="deploy")
        self.boot(1004, raw=12, cause=2)             # planeado: no cuenta
        self.assertEqual(bootstate.idf, "SW")
        self.assertEqual(bootstate.boots, 3)
        self.assertFalse(bootstate.boot_loop)
        rtcstate.update(why=None)                    # health.begin() lo consume
        self.boot(1004 + 121)                        # fuera de la ventana: vuelve a 1
        self.assertEqual(bootstate.boots, 1)

    def test_soft_reset_not_counted_keeps_degraded(self):
        rtcstate.update(dg=1, sg="app", bn=2, bt=1000)
        self.assertIsNone(self.boot(1001, cause=5))
        self.assertEqual(bootstate.degraded, 1)
        self.assertEqual(rtcstate.read()["bn"], "2")
        self.assertEqual(events.recent(self.path), [])


class TestStrap(TestBootInfo):
    """0.7.9: pines de arranque (GPIO_STRAP_REG) en cada arranque."""

    def test_strap_in_line_and_status(self):
        from system import bootview
        _Mem.strap = 0x19
        d = self.boot(1000, raw=1)
        self.assertIn(" strap=0x19 ", d)
        r = bootview.as_dict()
        self.assertEqual((r["strap"], r["strap_hex"]), (0x19, "0x19"))
        self.assertEqual(r["strap_pins"], {"gpio12": 0, "gpio0": 1, "gpio2": 1, "gpio4": 0,
                                           "gpio15": 0, "gpio5": 1})
        _Mem.strap = 0x1b

    def test_decode(self):
        self.assertEqual(bootinfo.strap_pins(0x13)["gpio0"], 1)        # arranque normal
        p = bootinfo.strap_pins(0x03)                                  # modo descarga
        self.assertEqual((p["gpio0"], p["gpio2"], p["gpio15"], p["gpio5"]), (0, 0, 1, 1))
        self.assertIsNone(bootinfo.strap_pins(None))


if __name__ == "__main__":
    unittest.main()
