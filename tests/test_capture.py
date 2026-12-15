# Pruebas de las capturas BLE por sensor y por minuto.
import unittest

import _path  # noqa: F401
from ble.capture import PerMinute

A = b"\xa4\xc1\x38\x00\x00\x01"
B = b"\xa4\xc1\x38\x00\x00\x02"


class TestPerMinute(unittest.TestCase):
    def test_counts_gaps_and_totals(self):
        p = PerMinute(keep=2)
        p.tick(100, 1000, 10, 9000)
        p.seen(A, 0)
        p.seen(A, 2500)
        p.seen(A, 40000)          # hueco de 37,5 s
        p.seen(B, 1000)
        p.tick(100, 1100, 14, 6000)
        p.tick(101, 1150, 15, 7000)     # cierra el minuto 100
        rows = p.as_list(lambda m: m[-1:].hex(), str)
        self.assertEqual(rows, [{"t": "100", "all": 150, "bthome": 5, "idf_min": 6000,
                                 "sensors": {"01": [3, 37], "02": [1, 0]}}])
        p.seen(A, 100000)               # el hueco cruza el minuto: cuenta en el nuevo
        p.tick(102, 1200, 16, None)
        p.tick(103, 1300, 17, None)
        rows = p.as_list(lambda m: m[-1:].hex(), str)
        self.assertEqual([r["t"] for r in rows], ["101", "102"])       # keep=2
        self.assertEqual(rows[0]["sensors"], {"01": [1, 60]})
        self.assertEqual(rows[1], {"t": "102", "all": 100, "bthome": 1, "idf_min": None,
                                   "sensors": {}})

    def test_forget(self):
        p = PerMinute()
        p.seen(A, 0)
        p.seen(B, 0)
        p.forget({A})
        self.assertEqual(list(p._last), [A])


if __name__ == "__main__":
    unittest.main()
