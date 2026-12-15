# Pruebas del agregador de 5 min y de la precarga tras reiniciar.
import unittest

import _path  # noqa: F401
from ble import bthome
from ble.sensors import SensorTable
from core import aggregate
from core.channels import Channels
from core.latest import RtdSample
from storage import record

DEFS = (
    ("a", "A", "ble", "A4:C1:38:00:00:01"),
    ("b", "B", "ble", ""),
    ("r0", "R0", "rtd", 0),
)
MAC = bytes([0xA4, 0xC1, 0x38, 0, 0, 1])
W0 = 1765000200          # múltiplo de 300


def Reading(pid, t, h):  # noqa: N802
    r = bthome.Reading()
    r.packet_id, r.temp_c100, r.hum_p100 = pid, t, h
    return r


class TestAggregator(unittest.TestCase):
    def test_window_average_and_close(self):
        agg = aggregate.Aggregator(2, 1, 300)
        self.assertIsNone(agg.add(W0 + 10, [2000, None], [5000, None], [100]))
        self.assertIsNone(agg.add(W0 + 40, [2003, None], [5100, None], [None]))
        self.assertIsNone(agg.add(W0 + 299, [2004, None], [5200, None], [103]))
        rec = agg.add(W0 + 300, [3000, None], [6000, None], [200])
        ts, tb, hb, tr = record.unpack(rec, 2, 1)
        self.assertEqual(ts, W0)
        self.assertEqual(tb, [2002, None])      # 6007/3 = 2002,33 → 2002
        self.assertEqual(hb, [5100, None])
        self.assertEqual(tr, [102])             # 203/2 = 101,5 → 102 (al más cercano)
        rec = agg.add(W0 + 600, [None, None], [None, None], [None])
        self.assertEqual(record.unpack(rec, 2, 1)[1], [3000, None])

    def test_negative_rounding(self):
        self.assertEqual(aggregate._avg(-3, 2), -2)    # -1,5 → -2
        self.assertEqual(aggregate._avg(-1, 3), 0)
        self.assertIsNone(aggregate._avg(0, 0))

    def test_sample_fresh_offsets_and_seeded(self):
        chs = Channels(DEFS)
        chs.items[0].t_offset_c100 = -50
        ble, rtd_chs = aggregate.layout(chs)
        self.assertEqual([c.id for c in ble], ["a", "b"])
        table = SensorTable(4)
        table.update(MAC, -60, Reading(1, 2100, 5000), 1000)
        rtd = [RtdSample(True, 2400, 1000)]
        tb, hb, tr = aggregate.sample(ble, rtd_chs, table, rtd, 5000, 90000)
        self.assertEqual((tb, hb, tr), ([2050, None], [5000, None], [2400]))
        tb, hb, tr = aggregate.sample(ble, rtd_chs, table, rtd, 200000, 90000)
        self.assertEqual((tb, hb, tr), ([None, None], [None, None], [None]))
        # un valor precargado no se vuelve a promediar
        t2 = SensorTable(4)
        t2.seed(MAC, 2100, 5000, 1000)
        tb, _hb, _tr = aggregate.sample(ble, rtd_chs, t2, None, 1000, 90000)
        self.assertEqual(tb, [None, None])

    def test_seed_removes_offsets(self):
        chs = Channels(DEFS)
        chs.items[0].t_offset_c100 = -50
        ble, _rtd = aggregate.layout(chs)
        rec = record.pack(W0, [2050, None], [5000, None], [2400])
        table = SensorTable(4)
        self.assertEqual(aggregate.seed(ble, table, rec, 1, 777), 1)
        s = table.get(MAC)
        self.assertEqual((s.temp_c100, s.hum_p100, s.last_value_ms, s.rssi, s.seeded),
                         (2100, 5000, 777, None, True))
        table.update(MAC, -60, Reading(1, 2200, 5100), 900)
        self.assertFalse(s.seeded)
        self.assertFalse(table.seed(MAC, 1, 1, 1))     # no pisa datos reales

    def test_dump_load_continues_window(self):
        """El reinicio de envío no cambia el registro: dump antes, load después."""
        ref = aggregate.Aggregator(2, 1, 300)
        a = aggregate.Aggregator(2, 1, 300)
        self.assertIsNone(a.dump())                       # sin ventana: nada que guardar
        for agg in (ref, a):
            agg.add(W0 + 5, [2000, None], [5000, None], [-2412])
        text = a.dump()
        self.assertNotIn(";", text)
        self.assertNotIn("=", text)
        b = aggregate.Aggregator(2, 1, 300)               # "tras el reinicio"
        self.assertTrue(b.load(text))
        for agg in (ref, b):
            agg.add(W0 + 95, [None, None], [None, None], [-2400])
        self.assertEqual(ref.add(W0 + 305, [0, 0], [0, 0], [0]),
                         b.add(W0 + 305, [0, 0], [0, 0], [0]))

    def test_load_rejects_other_layout(self):
        a = aggregate.Aggregator(2, 1, 300)
        a.add(W0, [1, 2], [3, 4], [5])
        b = aggregate.Aggregator(3, 1, 300)
        for bad in (a.dump(), "", "x/y", "1/2/3", None):
            self.assertFalse(b.load(bad))
        self.assertIsNone(b.window)


if __name__ == "__main__":
    unittest.main()
