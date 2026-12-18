# Pruebas de la carga bajo demanda (core.lazy): lo que se usa de vez en cuando
# se importa, se usa y se DESCARGA (0.6.1: menos código vivo en el montón).
import json
import sys
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import config  # noqa: E402
from core import lazy  # noqa: E402
from core.channels import Channels  # noqa: E402


class TestLazy(unittest.TestCase):
    def test_event_unloads_events(self):
        got = []
        fake = types.ModuleType("system.events")
        fake.add = lambda kind, detail="", force=False: got.append((kind, detail, force))
        import system

        self.addCleanup(sys.modules.pop, "system.events", None)
        sys.modules["system.events"] = fake
        setattr(system, "events", fake)
        lazy.event("x", "y", force=True)
        self.assertEqual(got, [("x", "y", True)])
        self.assertNotIn("system.events", sys.modules)
        self.assertFalse(hasattr(system, "events"))

    def test_status_loads_and_unloads(self):
        for name in ("bluetooth", "network", "ntptime"):    # radios: solo para importar
            if name not in sys.modules:
                m = types.ModuleType(name)
                m.__getattr__ = lambda attr: 0
                sys.modules[name] = m
                self.addCleanup(sys.modules.pop, name, None)
        from ble.sensors import SensorTable
        from system import health
        from web import api

        snap = health.snapshot                # gc.mem_free/idf: solo en MicroPython
        self.addCleanup(setattr, health, "snapshot", snap)
        health.snapshot = lambda: {"gc_alloc": 1}

        lazy_mods = [m for m in ("web.api_status", "system.bootview", "system.bootinfo",
                                 "system.events") if m not in sys.modules]   # otras pruebas
        api.setup(Channels(config.CHANNELS), SensorTable(4), None, None, {"x": 1})
        code, ctype, body, _hdr = api.status(None)
        self.assertEqual(code, 200)
        d = json.loads("".join(body))
        for k in ("fw", "reset", "mem", "wifi", "ble", "ble_min", "sensors", "rtd", "http",
                  "storage", "sync", "tlstest", "console", "boot_events", "events"):
            self.assertIn(k, d)          # /api/status no pierde secciones
        self.assertEqual(d["fw"], config.FW_VERSION)
        self.assertIn("boot_no", d["reset"])
        self.assertIn("web.api_status", lazy_mods)
        for m in lazy_mods:
            self.assertNotIn(m, sys.modules)

    def test_ble_min_off_by_default(self):
        self.assertEqual(config.BLE_PERMIN_KEEP, 0)


if __name__ == "__main__":
    unittest.main()
