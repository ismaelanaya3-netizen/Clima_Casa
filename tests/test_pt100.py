import unittest

import _path  # noqa: F401
from rtd import pt100


class Pt100Test(unittest.TestCase):
    def test_reference_board(self):
        # Medidas en esta tarjeta (3 hilos, Rref 430 Ω).
        self.assertAlmostEqual(pt100.temperature(110.70), 27.50, delta=0.03)
        self.assertAlmostEqual(pt100.temperature(111.21), 28.83, delta=0.03)

    def test_iec_table(self):
        for t, r in ((0, 100.00), (25, 109.73), (100, 138.51), (-20, 92.16),
                     (-40, 84.27), (125, 147.95)):
            self.assertAlmostEqual(pt100.temperature(r), t, delta=0.02, msg=r)

    def test_roundtrip(self):
        for t10 in range(-400, 1260, 37):
            t = t10 / 10
            self.assertAlmostEqual(pt100.temperature(pt100.resistance(t)), t, delta=0.02)

    def test_raw(self):
        self.assertEqual(pt100.raw_for(110.70, 430), 8436)
        self.assertAlmostEqual(pt100.ohms(8436, 430), 110.70, delta=0.01)
        self.assertEqual(pt100.raw_for(1000, 430), 0x7FFF)

    def test_invalid(self):
        self.assertIsNone(pt100.temperature(0))


if __name__ == "__main__":
    unittest.main()
