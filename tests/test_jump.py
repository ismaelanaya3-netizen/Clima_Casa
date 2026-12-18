# Pruebas de la detección de saltos bruscos.
import unittest

import _path  # noqa: F401
from core.jump import check

S = 30000   # 30 s entre lecturas


class Probe:
    """Estado mínimo como el que guardan RtdChannel y SensorState."""
    def __init__(self, max_c100=300, confirm=3, reset_ms=300000):
        self.ok = None
        self.ok_ms = 0
        self.cand = None
        self.n = 0
        self.args = (max_c100, confirm, reset_ms)
        self.rejected = 0

    def seed(self, v, now):
        self.ok, self.ok_ms = v, now

    def feed(self, v, now):
        acc, self.cand, self.n = check(self.ok, self.ok_ms, self.cand, self.n, v, now, *self.args)
        if acc:
            self.ok, self.ok_ms = v, now
        else:
            self.rejected += 1
        return acc


class TestJump(unittest.TestCase):
    def test_spike_rejected(self):
        j = Probe()
        j.seed(2230, 0)
        self.assertFalse(j.feed(1430, S))           # −8 °C en 30 s: pico
        self.assertTrue(j.feed(2210, 2 * S))        # vuelve: se acepta
        self.assertEqual((j.rejected, j.ok, j.cand), (1, 2210, None))

    def test_sustained_change_confirmed(self):
        j = Probe()
        j.seed(2230, 0)
        self.assertFalse(j.feed(1800, S))
        self.assertFalse(j.feed(1790, 2 * S))
        self.assertTrue(j.feed(1780, 3 * S))        # 3.ª seguida en el nuevo nivel
        self.assertEqual((j.ok, j.rejected), (1780, 2))
        self.assertTrue(j.feed(1700, 4 * S))

    def test_gradual_change_never_flagged(self):
        j = Probe()
        t = 2230
        j.seed(t, -S)
        for k in range(50):                         # −8 °C en 25 min: 0,16 °C cada 30 s
            t -= 16
            self.assertTrue(j.feed(t, k * S))

    def test_noisy_candidates_restart_count(self):
        j = Probe()
        j.seed(2200, 0)
        self.assertFalse(j.feed(1400, S))
        self.assertFalse(j.feed(2800, 2 * S))       # otro nivel: la cuenta vuelve a 1
        self.assertFalse(j.feed(1400, 3 * S))
        self.assertEqual(j.n, 1)

    def test_reset_after_gap_and_disabled(self):
        j = Probe()
        j.seed(2200, 0)
        self.assertFalse(j.feed(1400, 400000))      # sin referencia reciente: confirma
        self.assertFalse(j.feed(1410, 400000 + S))
        self.assertTrue(j.feed(1395, 400000 + 2 * S))
        off = Probe(max_c100=0)
        self.assertTrue(off.feed(0, 0))
        self.assertTrue(off.feed(9000, 1))

    def test_boot_without_reference(self):
        j = Probe()
        self.assertFalse(j.feed(2200, 0))
        self.assertFalse(j.feed(2240, S))
        self.assertTrue(j.feed(2180, 2 * S))        # 3 coherentes (±0,5 °C de la 1.ª)
        self.assertEqual(j.ok, 2180)

    def test_boot_incoherent_never_accepted(self):
        j = Probe()
        for k, v in enumerate((2200, 2300, 2200, 2300, 2200, 2300)):
            self.assertFalse(j.feed(v, k * S))      # 1 °C entre lecturas: no se fija

    def test_drifting_candidates_not_confirmed(self):
        j = Probe()
        j.seed(2200, 0)
        for k, v in enumerate((1800, 1760, 1720, 1680)):  # −0,4 °C por lectura
            j.feed(v, (k + 1) * S)
        self.assertEqual(j.ok, 2200)                # ninguna tanda de 3 a ±0,5 °C

    def test_implausible_level_rejected(self):
        j = Probe()
        j.seed(2200, 0)
        for k in range(5):
            acc, j.cand, j.n = check(j.ok, j.ok_ms, j.cand, j.n, 6000, (k + 1) * S,
                                     300, 3, 300000, 50, 500, 4500)
            self.assertEqual((acc, j.cand, j.n), (False, None, 0))
        # dentro del rango plausible sí se confirma
        for k in range(3):
            acc, j.cand, j.n = check(j.ok, j.ok_ms, j.cand, j.n, 3000, (k + 9) * S,
                                     300, 3, 300000, 50, 500, 4500)
        self.assertTrue(acc)


if __name__ == "__main__":
    unittest.main()
