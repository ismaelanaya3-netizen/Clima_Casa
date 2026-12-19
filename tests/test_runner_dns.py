# Pruebas del DNS del modo envío (0.7.2): reintentos de getaddrinfo, OSError(-202)
# explicado, y un solo intento para los hosts siguientes si el DNS ya falló.
import socket
import sys
import time
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
for _n, _v in (("ticks_ms", lambda: 0), ("ticks_diff", lambda a, b: a - b),
               ("sleep_ms", lambda ms: None)):
    if not hasattr(time, _n):
        setattr(time, _n, _v)
import machine  # noqa: E402 — stub

if not hasattr(machine, "RTC"):
    machine.RTC = lambda: types.SimpleNamespace(memory=lambda *a: b"")
sys.modules.setdefault("esp32", None)
import config  # noqa: E402
from sync import runner  # noqa: E402


class TestDNS(unittest.TestCase):
    def setUp(self):
        self.real = socket.getaddrinfo
        self.addCleanup(setattr, socket, "getaddrinfo", self.real)
        runner._dns_down = False
        self.calls = 0

    def fail_then(self, fails):
        def gai(*a):
            self.calls += 1
            if self.calls <= fails:
                raise OSError(-202)
            return [(2, 1, 0, "", ("142.250.0.1", 443))]
        socket.getaddrinfo = gai

    def test_retries_until_ok(self):
        self.fail_then(config.SYNC_DNS_TRIES - 1)
        addr, tries = runner.resolve("script.google.com")
        self.assertEqual((addr, tries), (("142.250.0.1", 443), config.SYNC_DNS_TRIES))
        self.assertFalse(runner._dns_down)

    def test_gives_up_then_others_try_once(self):
        self.fail_then(99)
        with self.assertRaises(OSError) as cm:
            runner.resolve("script.google.com")
        self.assertIn("dns:", str(cm.exception))
        self.assertEqual(self.calls, config.SYNC_DNS_TRIES)
        self.calls = 0
        with self.assertRaises(OSError):
            runner.resolve("api.telegram.org")
        self.assertEqual(self.calls, 1)

    def test_net_reports_dns(self):
        w = types.SimpleNamespace(ifconfig=lambda: ("192.168.1.6", "255.255.255.0",
                                                    "192.168.1.1", "192.168.1.1"))
        self.assertEqual(runner._net(w), {"ip": "192.168.1.6", "gw": "192.168.1.1",
                                          "dns": "192.168.1.1"})


if __name__ == "__main__":
    unittest.main()
