# Pruebas de /api/history: columnas, promedio por intervalo, JSON por partes.
import json
import os
import shutil
import tempfile
import unittest

import _path  # noqa: F401
from core import history
from core.channels import Channels
from storage import record
from storage.store import Store

DEFS = (
    ("a", "A", "ble", "A4:C1:38:00:00:01"),
    ("b", "B", "ble", ""),
    ("r0", "R0", "rtd", 0),
)
T0 = 1765065600          # 2025-12-07T00:00:00Z
DAY = 86400


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.st = Store(os.path.join(self.dir, "data"), 2, 1, 100, 0)
        self.ch = Channels(DEFS)
        # 2 días: cada 5 min; el canal a sube 1 c100 por registro; b sin dato
        self.ts = [T0 + k * 300 for k in range(2 * 288)]
        for k, t in enumerate(self.ts):
            self.st.append(record.pack(t, [2000 + k, None], [5000, None], [-100]))

    def tearDown(self):
        shutil.rmtree(self.dir)

    def get(self, ids, frm, to, step):
        cols = history.columns(self.ch, ids)
        recs = self.st.iter_range(frm, to)
        return json.loads("".join(history.stream(recs, 2, 1, cols, frm, to, step, -18000)))

    def test_columns(self):
        names = [c[0] for c in history.columns(self.ch)]
        self.assertEqual(names, ["a.t", "a.h", "b.t", "b.h", "r0.t"])
        self.assertEqual([c[0] for c in history.columns(self.ch, ["r0", "a"])],
                         ["r0.t", "a.t", "a.h"])
        with self.assertRaises(ValueError):
            history.columns(self.ch, ["zz"])

    def test_range_crosses_day_inclusive(self):
        frm, to = T0 + DAY - 600, T0 + DAY + 600
        d = self.get(["a", "b", "r0"], frm, to, 300)
        self.assertEqual([r[0] for r in d["rows"]], [frm, frm + 300, T0 + DAY, to - 300, to])
        k = 288 - 2
        self.assertEqual(d["rows"][0], [frm, (2000 + k) / 100, 50.0, None, None, -1.0])
        self.assertEqual(d["cols"], ["a.t", "a.h", "b.t", "b.h", "r0.t"])
        self.assertEqual((d["from"], d["to"], d["step"], d["tz_offset_s"]), (frm, to, 300, -18000))

    def test_step_average(self):
        d = self.get(["a"], T0, T0 + 3600 - 1, 1800)
        # registros 0..5 → 2002,5 → 2003 (al más cercano); 6..11 → 2008,5 → 2009
        self.assertEqual(d["rows"], [[T0, 20.03, 50.0], [T0 + 1800, 20.09, 50.0]])

    def test_empty(self):
        d = self.get(None, T0 - 5 * DAY, T0 - 4 * DAY, 300)
        self.assertEqual(d["rows"], [])

    def test_parse_args(self):
        now = T0 + 10 * DAY
        ids, frm, to, step = history.parse_args({}, now, 0, 7, 300)
        self.assertEqual((ids, frm, to, step), (None, now - DAY, now, 300))
        ids, frm, to, step = history.parse_args(
            {"ch": "a,r0", "from": "0", "to": str(now), "step": "1000"}, now, 0, 7, 300)
        self.assertEqual((ids, frm, step), (["a", "r0"], now - 7 * DAY, 1200))   # recorte y redondeo
        self.assertEqual(history.parse_args({}, 0, T0, 7, 300)[2], T0)       # sin hora: último registro
        for q in ({"from": "x"}, {"from": str(now + 1)}):
            with self.assertRaises(ValueError):
                history.parse_args(q, now, 0, 7, 300)
        with self.assertRaises(ValueError):
            history.parse_args({}, 0, 0, 7, 300)


if __name__ == "__main__":
    unittest.main()
