# Pruebas del evaluador de alertas (fase 5, alerts/engine.py): 30,0 °C sostenidos
# 15 min, histéresis a 29,0, cooldown 2 h, silencio 22–06 y la alerta que sigue
# activa a las 06:00 (solo en el resumen de las 7:00).
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import config  # noqa: E402
from alerts import engine  # noqa: E402

OFF = -5 * 3600
DAY = 1765065600 + 5 * 3600          # 2025-12-07 00:00 hora local (UTC−5)
TH = {"alert_t_on": 30.0, "alert_t_off": 29.0, "alert_min_s": 900, "alert_cooldown_s": 7200}


def at(h, m=0):
    return DAY + h * 3600 + m * 60


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.saved = (config.QUIET_START_H, config.QUIET_END_H)
        config.QUIET_START_H, config.QUIET_END_H = 22, 6
        self.e = engine.Engine()

    def tearDown(self):
        config.QUIET_START_H, config.QUIET_END_H = self.saved

    def run_temps(self, start, temps, step=30):
        """Una muestra cada step s desde start → lista de eventos."""
        out = []
        for i, t in enumerate(temps):
            out += self.e.step(start + i * step, t, TH, OFF)
        return out

    def test_quiet_hours(self):
        self.assertTrue(engine.quiet(at(22), OFF))
        self.assertTrue(engine.quiet(at(5, 59), OFF))
        self.assertFalse(engine.quiet(at(6), OFF))
        self.assertFalse(engine.quiet(at(21, 59), OFF))

    def test_sustained_15_min(self):
        ev = self.run_temps(at(14), [3010] * 30)              # 14:00 … 14:14:30
        self.assertEqual(ev, [])
        ev = self.e.step(at(14, 15), 3005, TH, OFF)
        self.assertEqual(ev, [("alerta", at(14, 15), 3005, at(14))])

    def test_dip_resets_count(self):
        self.run_temps(at(14), [3010] * 20 + [2990] + [3010] * 29)
        self.assertFalse(self.e.on)                           # el conteo volvió a empezar

    def test_none_does_not_reset(self):
        ev = self.run_temps(at(14), [3010] * 10 + [None] * 5 + [3010] * 16)
        self.assertEqual([k for k, *_ in ev], ["alerta"])

    def test_hysteresis_and_down(self):
        self.run_temps(at(14), [3100] * 31)
        self.assertEqual(self.run_temps(at(15), [2950, 2900, 3150]), [])   # 29,0 no libera
        ev = self.e.step(at(15, 10), 2899, TH, OFF)
        self.assertEqual(ev, [("bajo", at(15, 10), 2899, at(14))])
        self.assertEqual(self.e.peak, 3150)

    def test_cooldown(self):
        self.run_temps(at(14), [3100] * 31)
        self.e.step(at(15), 2800, TH, OFF)
        ev = self.run_temps(at(15, 30), [3100] * 31)         # 1 h 30 después: en cooldown
        self.assertEqual(ev, [])
        self.assertTrue(self.e.on)
        self.assertEqual(self.e.step(at(16, 30), 2800, TH, OFF), [])   # sin «ya bajó»
        ev = self.run_temps(at(16, 30), [3100] * 31)         # 2 h 15 después: avisa
        self.assertEqual([k for k, *_ in ev], ["alerta"])

    def test_quiet_silenced_and_06(self):
        ev = self.run_temps(at(23), [3100] * 31)
        self.assertEqual([k for k, *_ in ev], ["sil_a"])
        self.assertEqual(self.run_temps(at(30), [3100] * 60), [])      # 06:00–06:30: nada
        self.e.told = 1                                      # el resumen de las 7:00
        ev = self.e.step(at(31, 10), 2800, TH, OFF)
        self.assertEqual([k for k, *_ in ev], ["bajo"])

    def test_down_in_quiet_is_silenced(self):
        self.run_temps(at(21, 30), [3100] * 31)
        ev = self.e.step(at(22, 30), 2800, TH, OFF)
        self.assertEqual([k for k, *_ in ev], ["sil_b"])

    def test_dump_load(self):
        self.run_temps(at(14), [3100] * 31)
        e2 = engine.Engine()
        e2.load(self.e.dump())
        self.assertEqual(e2.dump(), self.e.dump())
        e2.load("basura")
        e2.load(None)
        self.assertEqual(e2.dump(), self.e.dump())


if __name__ == "__main__":
    unittest.main()
