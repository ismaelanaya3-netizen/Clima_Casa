# Pruebas de las capturas BLE por sensor y por minuto (memoria fija).
import unittest

import _path  # noqa: F401
from ble.capture import PerMinute


class TestPerMinute(unittest.TestCase):
    def test_counts_gaps_and_totals(self):
        p = PerMinute(keep=2, n_slots=2)        # ranuras 0, 1 y "otros" (2)
        size = len(p.data)
        p.seen(0, -5000)                         # antes del primer minuto: solo fija "último"
        p.tick(100, 1000, 10, 9000)
        p.seen(0, 0)
        p.seen(0, 2500)
        p.seen(0, 40000)                         # hueco de 37,5 s
        p.seen(1, 1000)
        p.seen(None, 1000)                       # sin canal → "otros"
        p.seen(7, 1000)                          # fuera de rango → "otros"
        p.tick(100, 1100, 14, 6000)
        p.tick(101, 1150, 15, 7000)              # cierra el minuto 100
        self.assertEqual(list(p.rows()), [(100, 150, 5, 6000, [(3, 37), (1, 0), (2, 0)])])
        p.seen(0, 100000)                        # el hueco cruza el minuto: cuenta en el nuevo
        p.tick(102, 1200, 16, None)
        p.tick(103, 1300, 17, None)
        rows = list(p.rows())
        self.assertEqual([r[0] for r in rows], [101, 102])        # keep=2
        self.assertEqual(rows[0][4][0], (1, 60))
        self.assertEqual(rows[1], (102, 100, 1, None, [(0, 0), (0, 0), (0, 0)]))
        self.assertEqual(p.last_row()[0], 102)
        for m in range(104, 200):                # memoria fija: nada crece
            p.tick(m, m, m)
            p.seen(1, m * 60000)
        self.assertEqual(len(p.data), size)
        self.assertEqual(len(list(p.rows())), 2)


if __name__ == "__main__":
    unittest.main()
