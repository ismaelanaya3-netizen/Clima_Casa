# Pruebas del registro binario de 5 min.
import unittest

import _path  # noqa: F401
from storage import record


class TestRecord(unittest.TestCase):
    def test_size_29(self):
        self.assertEqual(record.size(7, 2), 29)
        rec = record.pack(1765000000, [2150] * 7, [5530] * 7, [2400, -510])
        self.assertEqual(len(rec), 29)

    def test_roundtrip_and_none(self):
        t = [2150, None, -1234, 0, 3999, None, 2000]
        h = [5530, 4000, None, 0, 10000, None, 4975]
        rec = record.pack(1765000200, t, h, [None, -510])
        ts, tb, hb, tr = record.unpack(rec, 7, 2)
        self.assertEqual(ts, 1765000200)
        self.assertEqual(tb, t)
        # humedad en pasos de 0,5 %: 55,30 → 55,5 ; 49,75 → 50,0
        self.assertEqual(hb, [5550, 4000, None, 0, 10000, None, 5000])
        self.assertEqual(tr, [None, -510])
        self.assertEqual(record.ts_of(rec), 1765000200)

    def test_clamps(self):
        rec = record.pack(1, [99999, -99999], [-300, 20000], [])
        _ts, tb, hb, _tr = record.unpack(rec, 2, 0)
        self.assertEqual(tb, [32767, -32767])   # -32768 queda para "sin dato"
        self.assertEqual(hb, [0, 10000])


if __name__ == "__main__":
    unittest.main()
