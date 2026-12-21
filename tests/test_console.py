# Pruebas de la UART del REPL (órdenes de deploy.py), la bitácora en flash y el
# modo seguro con vuelta automática.
import os
import sys
import tempfile
import time
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import machine  # noqa: E402 — stub

from system import console, events, rtcstate  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import deploy  # noqa: E402


def feed(m, data):
    return [r for r in (m.byte(b) for b in data) if r]


class TestMatcher(unittest.TestCase):
    def test_tokens_match_deploy(self):
        self.assertEqual(console.TOKEN_SAFE, deploy.TOKEN_SAFE)
        self.assertEqual(console.TOKEN_SYNC, deploy.TOKEN_SYNC)
        import devtests
        self.assertEqual(console.TOKEN_TLS, devtests.TOKEN_TLS)
        self.assertEqual({len(t) for t, _ in console.Matcher().tokens}, {17})

    def test_remote_dirs_include_parents(self):
        # tarjeta recién flasheada: sin /lib, os.mkdir("/lib/core") falla (ENOENT)
        d = deploy.remote_dirs(["lib/core/jump.mpy", "lib/alerts/__init__.mpy", "www/index.html.gz",
                                "main.py", "certs/gts.pem"])
        self.assertEqual(d, ["/certs", "/lib", "/www", "/lib/alerts", "/lib/core"])

    def test_diagnose_only_blames_thonny_for_busy_port(self):
        self.assertIn("Thonny", deploy.diagnose("mpremote: failed to access COM7 (it may be in use)"))
        self.assertIn("Thonny", deploy.diagnose("could not open port 'COM7': PermissionError(13)"))
        nf = deploy.diagnose("mpremote: cp: lib/alerts/__init__.mpy: No such file or directory")
        self.assertNotIn("Thonny", nf)
        self.assertIn("CARPETA", nf)
        self.assertIsNone(deploy.diagnose("Traceback ... ValueError"))

    def _versions(self, board_out, cross_out, use_mpy=True):
        import types

        import deploy_build

        saved = deploy_build.find_mpy_cross
        self.addCleanup(setattr, deploy_build, "find_mpy_cross", saved)
        mp = lambda *a, **k: types.SimpleNamespace(stdout=board_out, returncode=0)  # noqa: E731
        deploy_build.find_mpy_cross = lambda: (["mpy-cross"], cross_out)
        return deploy_build.check_versions("COM7", use_mpy, mp)[0]

    def test_versions_must_match_board(self):
        ok = "MicroPython v1.23.0 on 2024-06-01; mpy-cross emitting mpy v6.3"
        bad = "MicroPython v1.29.0 on 2026-01-01; mpy-cross emitting mpy v6.3"
        self.assertIsNone(self._versions("MPYVER 1.23.0\n", ok))
        why = self._versions("MPYVER 1.23.0\n", bad)
        self.assertIn("mpy-cross==1.23.0", why)
        self.assertIsNone(self._versions("MPYVER 1.23.0\n", bad, use_mpy=False))
        self.assertIn("no se pudo leer", self._versions("Traceback", ok))
        self.assertIsNone(self._versions("MPYVER 1.23.0\nFROZEN 0.7.0-mpy abc1234 False\n", ok))

    def test_requirements_pin_board_version(self):
        import deploy_build

        req = open(os.path.join(os.path.dirname(deploy_build.__file__), "requirements.txt")).read()
        self.assertIn(deploy_build.PIP_MPY_CROSS, req)
        self.assertIn("mpremote==1.29.0", req)
        self.assertEqual(deploy_build.PIP_MPY_CROSS, "mpy-cross==" + deploy_build.BOARD_MPY)

    def test_tls_order(self):
        m = console.Matcher()
        self.assertEqual(feed(m, b"xx\r" + console.TOKEN_TLS + b"\r"), ["tls"])
        self.assertEqual(console.tls_opts(m.tls_args), (None, False))

    def test_tls_options(self):
        import devtests
        # 0.7.6: deploy.py tlstest --path/--gate → letras tras la orden
        for path, gate in ((None, False), ("apps", False), ("tg", True), ("all", True),
                           ("head", False), ("ca", False), (None, True)):
            m = console.Matcher()
            self.assertEqual(feed(m, b"zz\r" + devtests.order(path, gate) + b"\r"), ["tls"])
            self.assertEqual(console.tls_opts(m.tls_args), (path, gate))
        m = console.Matcher()                                # sin terminador: aún no sale
        self.assertEqual(feed(m, console.TOKEN_TLS + b"ag"), [])
        self.assertEqual(feed(m, b"#"), ["tls"])
        self.assertEqual(feed(m, console.TOKEN_SYNC), ["sync"])   # la consola sigue
        m = console.Matcher()                                # tope de 8 letras
        self.assertEqual(feed(m, console.TOKEN_TLS + b"a" * 20), ["tls"])
        self.assertEqual(m.tls_args, b"a" * 8)

    def test_ctrl_c_and_noise_do_nothing(self):
        m = console.Matcher()
        noise = bytes(range(256)) * 20 + b"\x03" * 50 + b"\x04\x01\x02"
        self.assertEqual(feed(m, noise), [])
        self.assertEqual(m.ctrl_c, 20 + 50)
        self.assertEqual(m.rx, len(noise))

    def test_token_found_inside_noise(self):
        m = console.Matcher()
        got = feed(m, b"\x03##cl\x00#clima:s" + b"\r" + console.TOKEN_SAFE + b"\r>>>")
        self.assertEqual(got, ["safe"])
        self.assertEqual(feed(m, b"xx#clima:sync:9d4" + b"e#"), ["sync"])

    def test_partial_or_altered_token_ignored(self):
        m = console.Matcher()
        self.assertEqual(feed(m, console.TOKEN_SAFE[:-1] + b"\x03" + console.TOKEN_SAFE[1:]), [])


class TestOrderOnce(unittest.TestCase):
    """0.7.4: deploy.py repetía la orden cada 0,25 s; la tarjeta ejecuta una."""

    def setUp(self):
        if not hasattr(time, "ticks_diff"):
            time.ticks_diff = lambda a, b: a - b
        console._last.clear()
        self.dup0 = console.matcher.dup

    def test_repeats_ignored_and_counted(self):
        self.assertTrue(console.accept("sync", 1000))
        for k in range(10):
            self.assertFalse(console.accept("sync", 1250 + 250 * k))
        self.assertEqual(console.matcher.dup - self.dup0, 10)
        self.assertTrue(console.accept("sync", 1000 + console.ORDER_COOLDOWN_MS))
        self.assertTrue(console.accept("tls", 1000))      # otra orden: aparte
        self.assertTrue(console.accept("safe", 1001))     # modo seguro: siempre

    def test_busy_send_ignores_order(self):
        import types
        fake = types.SimpleNamespace(live_busy=True)
        sys.modules["sync.trigger"], old = fake, sys.modules.get("sync.trigger")
        try:
            self.assertFalse(console.accept("sync", 5000))
        finally:
            if old is None:
                sys.modules.pop("sync.trigger")
            else:
                sys.modules["sync.trigger"] = old

    def test_deploy_stops_on_ack(self):
        self.assertIn("expect", deploy.send_order.__code__.co_varnames)


class TestEvents(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "events.txt")

    def test_ring_keeps_last(self):
        for i in range(25):
            events.add("safe", "motivo %d" % i, path=self.path, keep=20)
        ev = events.recent(self.path)
        self.assertEqual(len(ev), 20)
        self.assertEqual(ev[0]["detail"], "motivo 5")
        self.assertEqual(ev[-1]["kind"], "safe")
        self.assertGreater(ev[-1]["ts"], 1600000000)

    def test_tolerates_truncated_lines(self):
        with open(self.path, "w") as f:
            f.write("1700000000 12 safe botón BOOT presionado\nbasura\n17000")
        ev = events.recent(self.path)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["detail"], "botón BOOT presionado")
        events.add("kbd", "x\ny", path=self.path)
        self.assertEqual(events.recent(self.path)[-1]["detail"], "x y")


class _RTC:
    mem = b""

    def memory(self, data=None):
        if data is None:
            return _RTC.mem
        _RTC.mem = bytes(data)


class _Timer:
    live = []

    def __init__(self, n):
        self.cb = None

    def init(self, period, mode, callback):
        self.cb = callback
        _Timer.live.append(self)

    def deinit(self):
        _Timer.live.remove(self)


class _Pin:
    OUT = 1

    def __init__(self, *a):
        self.v = None

    def value(self, v):
        self.v = v


class _Reset(Exception):
    pass


def _reset():
    raise _Reset()


class TestSafeMode(unittest.TestCase):
    def setUp(self):
        machine.RTC, machine.Timer, machine.Pin = _RTC, _Timer, _Pin
        machine.Timer.PERIODIC = 1
        machine.reset = _reset
        if not hasattr(time, "sleep_ms"):
            time.sleep_ms = lambda ms: None
        _RTC.mem = b""
        _Timer.live = []
        from system import safemode

        self.sm = safemode
        safemode._tim = None
        safemode._step = 0
        self.ev = []
        from core import lazy

        self._event = lazy.event        # system.events se carga y descarga en cada aviso
        self.addCleanup(setattr, lazy, "event", self._event)
        lazy.event = lambda kind, detail="", **k: self.ev.append((kind, detail))
        self.now = [1700000000]
        safemode._now = lambda: self.now[0]
        safemode.FLAG = os.path.join(tempfile.mkdtemp(), "safemode")
        open(safemode.FLAG, "w").close()

    def tick(self, n=10):
        for _ in range(n):
            _Timer.live[0].cb(None)

    def test_returns_to_normal_after_10_min(self):
        self.assertEqual(self.sm.start("existe /safemode"), 600)
        self.assertEqual(self.ev, [("safe", "existe /safemode")])
        self.now[0] += 599
        self.tick()
        self.now[0] += 1
        with self.assertRaises(_Reset):
            self.tick()
        self.assertFalse(os.path.exists(self.sm.FLAG))
        st = rtcstate.read()
        self.assertEqual(st.get("why"), "safe_timeout")
        self.assertNotIn("sd", st)
        self.assertEqual(self.ev[-1][0], "safe_timeout")

    def test_soft_reset_keeps_deadline(self):
        self.sm.start("botón BOOT presionado")
        self.now[0] += 400
        _Timer.live = []          # soft reset: los Timer desaparecen
        self.sm._tim = None
        self.sm.rearm()           # boot.py
        self.assertEqual(self.sm.start("existe /safemode"), 200)   # main.py otra vez
        self.assertEqual(len(self.ev), 1)                           # una sola entrada anotada

    def test_hold_extends(self):
        self.sm.start("orden de tools/deploy.py")
        self.now[0] += 500
        self.sm.hold()
        self.now[0] += 1000
        self.tick()
        self.assertEqual(self.sm.remaining(), 800)

    def test_stop_clears(self):
        self.sm.start("x")
        self.sm.stop()
        self.assertEqual(_Timer.live, [])
        self.assertIsNone(self.sm.deadline())
        self.sm.rearm()
        self.assertEqual(_Timer.live, [])


if __name__ == "__main__":
    unittest.main()
