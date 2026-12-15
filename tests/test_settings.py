# Pruebas de /config.json: validación todo-o-nada, MAC, offsets y umbrales.
import json
import os
import shutil
import tempfile
import unittest

import _path  # noqa: F401
from core.channels import Channels, parse_mac
from core.settings import Settings

DEFS = (
    ("a", "A", "ble", "A4:C1:38:00:00:01"),
    ("b", "B", "ble", ""),
    ("r0", "R0", "rtd", 0),
)
TH = {"baby_amber": 24.0, "baby_red": 26.0, "adult_amber": 26.0, "adult_red": 28.0,
      "vent_margin": 0.5, "alert_t_on": 27.0,
      "alert_t_off": 26.5, "alert_min_s": 600, "alert_cooldown_s": 1800,
      "stale_alert_s": 900, "bat_low": 15}


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "config.json")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def make(self):
        ch = Channels(DEFS)
        return ch, Settings(self.path, ch, TH)

    def test_update_saves_and_reloads(self):
        ch, s = self.make()
        s.update({"channels": {"b": {"name": " Sala ", "mac": "a4-c1-38-00-00-02",
                                     "t_off": -0.35, "h_off": 2.5},
                               "r0": {"t_off": 0.1}},
                  "thresholds": {"baby_red": 27}})
        b = ch.items[1]
        self.assertEqual((b.name, b.t_offset_c100, b.h_offset_p100), ("Sala", -35, 250))
        self.assertIs(ch.by_mac(parse_mac("A4:C1:38:00:00:02")), b)
        self.assertEqual(ch.items[2].t_offset_c100, 10)
        self.assertEqual(s.th["baby_red"], 27)
        ch2, s2 = self.make()
        self.assertEqual(s2.load(), (True, None))
        self.assertEqual(s2.as_dict(), s.as_dict())
        self.assertEqual(s2.as_dict()["channels"]["b"]["mac"], "A4:C1:38:00:00:02")

    def test_plausible_defaults_and_edit(self):
        ch = Channels(DEFS)
        s = Settings(self.path, ch, TH, {"ble": (10, 45), "rtd": (5, 45), "b": (-5, 30)})
        a, b, r0 = ch.items
        self.assertEqual((a.t_min, a.t_max, r0.t_min, r0.t_max), (10, 45, 5, 45))
        self.assertEqual((b.t_min, b.t_max), (0, 30))         # recortado al rango del BLE
        s.update({"channels": {"r0": {"t_max": 70}}})
        self.assertEqual((r0.t_min, r0.t_max), (5, 70))
        for bad in ({"t_min": 46}, {"t_min": 44.5}, {"t_max": 61}, {"t_min": "x"}):
            with self.assertRaises(ValueError):
                s.update({"channels": {"a": bad}})
        self.assertEqual((a.t_min, a.t_max), (10, 45))
        ch2 = Channels(DEFS)
        s2 = Settings(self.path, ch2, TH, {"rtd": (0, 40)})
        self.assertEqual(s2.load(), (True, None))
        self.assertEqual((ch2.items[2].t_min, ch2.items[2].t_max), (5, 70))   # config.json manda
        self.assertEqual(s2.as_dict()["channels"]["r0"]["t_max"], 70)

    def test_all_or_nothing(self):
        ch, s = self.make()
        bad = [
            {"channels": {"a": {"name": "X"}, "zz": {}}},
            {"channels": {"a": {"name": "X"}, "b": {"mac": "A4:C1:38:00:00:01"}}},  # duplicada
            {"channels": {"a": {"name": "X", "t_off": 11}}},
            {"channels": {"r0": {"h_off": 1}}},
            {"channels": {"r0": {"mac": "A4:C1:38:00:00:09"}}},
            {"channels": {"a": {"mac": "zz"}}},
            {"thresholds": {"baby_red": 23}},          # menor que ámbar
            {"thresholds": {"adult_red": 26}},         # igual que ámbar adulto
            {"thresholds": {"alert_t_off": 28}},       # sin histéresis
            {"thresholds": {"nuevo": 1}},
            {"thresholds": {"bat_low": True}},
        ]
        for d in bad:
            with self.assertRaises(ValueError, msg=str(d)):
                s.update(d)
        self.assertEqual(ch.items[0].name, "A")
        self.assertFalse(os.path.exists(self.path))

    def test_move_and_clear_mac(self):
        ch, s = self.make()
        s.update({"channels": {"a": {"mac": ""}, "b": {"mac": "A4:C1:38:00:00:01"}}})
        self.assertIsNone(ch.items[0].mac)
        self.assertIs(ch.by_mac(parse_mac("A4:C1:38:00:00:01")), ch.items[1])

    def test_load_bad_or_stale_file(self):
        ch, s = self.make()
        self.assertEqual(s.load(), (False, None))            # no existe
        with open(self.path, "w") as f:
            f.write("{no json")
        ok, err = s.load()
        self.assertFalse(ok)
        self.assertIn("JSON", err)
        with open(self.path, "w") as f:
            json.dump({"channels": {"viejo": {"name": "x"}, "a": {"name": "Bebé"}},
                       "thresholds": {"quitado": 1, "bat_low": 20}}, f)
        self.assertEqual(s.load(), (True, None))
        self.assertEqual((ch.items[0].name, s.th["bat_low"]), ("Bebé", 20))


if __name__ == "__main__":
    unittest.main()
