# Pruebas del resumen diario (fase 5, alerts/summary.py): tramos de las 7:00 y
# las 21:00, mín/máx/prom por canal, horas ≥ 30 °C, pico y delta con el
# exterior, silenciadas, alerta activa, sensores sin datos y batería baja.
import importlib
import json
import os
import shutil
import tempfile
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
import config  # noqa: E402
from alerts import summary  # noqa: E402
from core.aggregate import layout  # noqa: E402
from core.channels import Channels  # noqa: E402
from storage import record  # noqa: E402
from storage.store import Store  # noqa: E402

OFF = -5 * 3600
DAY = 1765065600 + 5 * 3600          # 2025-12-07 00:00 hora local (domingo)
TH = dict(config.THRESHOLDS, alert_t_on=30.0, alert_t_off=29.0, bat_low=15)


def at(h, m=0):
    return DAY + h * 3600 + m * 60


engine = outbox = None


class TestBuild(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(summary.bounds(at(31), OFF), ("noche", at(22), at(30)))
        self.assertEqual(summary.bounds(at(21), OFF), ("día", at(6), at(21)))

    def test_head(self):
        self.assertEqual(summary.head("noche", at(22), at(30), OFF), "🌙 Noche 22:00–06:00 · lun 8/12")
        self.assertIn("[PRUEBA] Últimas 15 h", summary.head("prueba", at(6), at(21), OFF))

    def test_build(self):
        chans = [("hab_principal", "Cuna", 0, 10, 45), ("sala", "Sala", 1, 10, 45),
                 ("rtd_exterior", "Exterior", 2, 5, 45)]
        rows = []
        for i in range(12):                     # 22:00 … 22:55, cada 5 min
            cuna = 3100 if 3 <= i < 9 else 2850  # 30 min ≥ 30 °C
            if i == 5:
                cuna = 3240                      # pico a las 22:25
            rows.append((at(22, 5 * i), [cuna, None if i else 9999, 2500 - i * 10]))
        text = summary.build("T", iter(rows), chans, "hab_principal", "rtd_exterior", TH, OFF,
                             sil=[["a", at(23, 10), 3105]], active=(at(23, 10), 3240),
                             low_bat=[("Sala", 12)])
        lines = text.split("\n")
        self.assertEqual(lines[0], "T")
        self.assertEqual(lines[1], "👶 Cuna: 28,5–32,4 °C · prom 29,9")
        self.assertEqual(lines[2], "   ≥ 30,0 °C: 30 min · pico 32,4 a las 22:25 (7,9 °C más caliente que afuera)")
        self.assertNotIn("Sala:", text)          # 99,99 °C fuera del rango plausible
        self.assertEqual(lines[3], "Exterior: 23,9–25,0 °C · prom 24,5")
        self.assertIn("🔕 Silenciadas: alerta 23:10 (31,1 °C)", text)
        self.assertIn("⚠️ Alerta activa desde las 23:10 (pico 32,4 °C)", text)
        self.assertIn("🪫 Batería baja: Sala 12 %", text)

    def test_vs_out_and_humidity(self):
        self.assertEqual(summary.vs_out(-300), "3,0 °C más fresca que afuera")
        self.assertEqual(summary.vs_out(790), "7,9 °C más caliente que afuera")
        self.assertEqual(summary.vs_out(-4), "igual que afuera")
        chans = [("hab_principal", "Cuna", 0, 10, 45)]
        rows = [(at(22), [2800], 5549), (at(22, 5), [2900], 6851), (at(22, 10), [2850], None)]
        text = summary.build("T", iter(rows), chans, "hab_principal", "x", TH, OFF)
        self.assertEqual(text.split("\n")[1], "👶 Cuna: 28,0–29,0 °C · prom 28,5 · HR 55–69 %")

    def test_empty(self):
        text = summary.build("T", iter(()), [("x", "X", 0, None, None)], "x", "y", TH, OFF)
        self.assertIn("Sin datos en este tramo.", text)

    def test_alert_texts(self):
        a = summary.alert_text(3012, at(14), at(14, 15), 2710, TH, OFF)
        self.assertEqual(a, "🔥 Cuna muy caliente: 30,1 °C\n≥ 30,0 °C desde las 14:00 (15 min)."
                            " Exterior: 27,1 °C.")
        b = summary.down_text(2890, 3120, at(14, 35), at(14), TH, OFF)
        self.assertIn("ya bajó: 28,9 °C (< 29,0 °C)", b)
        self.assertIn("Pico 31,2 °C a las 14:35", b)


class TestRender(unittest.TestCase):
    """0.8.2: el modo normal deja registros mínimos; el modo envío arma el texto."""

    def setUp(self):
        # los de sys.modules AHORA (otra prueba pudo descargarlos): render los importa
        global engine, outbox
        engine = importlib.import_module("alerts.engine")
        outbox = importlib.import_module("alerts.outbox")
        self.render = importlib.import_module("alerts.render")
        self.tmp = tempfile.mkdtemp()
        self.saved = (outbox.DIR, engine.SIL_FILE, engine.E, config.TZ_OFFSET_S)
        outbox.DIR = os.path.join(self.tmp, "tg_out")
        os.mkdir(outbox.DIR)
        engine.SIL_FILE = os.path.join(self.tmp, "alerts.json")
        engine.E = engine.Engine()
        config.TZ_OFFSET_S = OFF
        ble, rtd = layout(Channels(config.CHANNELS))
        self.ble = ble
        self.store = Store(os.path.join(self.tmp, "data"), len(ble), len(rtd), 30, 0)
        nb = len(ble)
        for i in range(9 * 12):                  # 22:00 → 06:55
            ts = at(22, 5 * i)
            tb = [3050 if i < 24 else 2800] + [None] * (nb - 1)
            self.store.append(record.pack(ts, tb, [6000] + [None] * (nb - 1),
                                          [None, 2400] + [None] * (len(rtd) - 2)))
        self.cfg = os.path.join(self.tmp, "no_config.json")

    def tearDown(self):
        outbox.DIR, engine.SIL_FILE, engine.E, config.TZ_OFFSET_S = self.saved
        shutil.rmtree(self.tmp)

    def put(self, name, spec):                   # = sync.trigger.tg_put
        with open(outbox.path(name), "w") as f:
            f.write(json.dumps(spec))

    def text(self, name):
        with open(outbox.path(name)) as f:
            return json.load(f)

    def run_render(self):
        return self.render.run(self.store, self.cfg)

    def test_night_summary(self):
        engine._silence("sil_a", at(23), 3100)
        name = "%d_r" % at(31)
        self.put(name, {"s": {self.ble[0].id: [9, at(30, 55)], "sala": [80, at(20, 10)]}})
        self.assertTrue(outbox.is_spec(name))
        self.assertEqual(self.run_render(), (1, None))
        self.assertFalse(outbox.is_spec(name))
        text = self.text(name)
        self.assertTrue(text.startswith("🌙 Noche 22:00–06:00"))
        self.assertIn("≥ 30,0 °C: 2 h 00 min", text)         # 24 registros de 5 min
        self.assertIn("(6,5 °C más caliente que afuera)", text)
        self.assertIn(" · HR 60–60 %", text.split("\n")[1])           # la cuna
        self.assertIn("🔕 Silenciadas: alerta 23:00", text)
        self.assertIn("🪫 Batería baja: %s 9 %%" % self.ble[0].name, text)
        self.assertIn("⚠️ Sin datos: Sala (último 20:10), Superficie culata", text)
        self.assertEqual(engine.silenced(), [])              # el resumen las consumió
        self.assertEqual(self.run_render(), (0, None))       # ya armado: no se repite

    def test_test_summary_keeps_silenced(self):
        engine._silence("sil_a", at(23), 3100)
        name = "%d_p" % at(31)
        self.put(name, {"s": {}})
        self.run_render()
        self.assertIn("[PRUEBA] Últimas 15 h", self.text(name))
        self.assertEqual(len(engine.silenced()), 1)

    def test_alert_and_down(self):
        self.put("%d_a" % at(14, 15), {"t": 3012, "since": at(14), "ext": 2710})
        self.put("%d_b" % at(15, 10), {"t": 2890, "since": at(14), "peak": 3120,
                                       "pts": at(14, 35)})
        self.assertEqual(self.run_render(), (2, None))
        self.assertTrue(self.text("%d_a" % at(14, 15)).startswith("🔥 Cuna muy caliente: 30,1"))
        self.assertIn("Pico 31,2 °C a las 14:35", self.text("%d_b" % at(15, 10)))

    def test_bad_spec_stays(self):
        self.put("%d_a" % at(14), {"t": 3012})
        n, err = self.run_render()
        self.assertEqual(n, 0)
        self.assertIn("KeyError", err)
        self.assertTrue(outbox.is_spec("%d_a" % at(14)))   # se reintenta después

    def test_active_alert_marked_told(self):
        e = engine.E
        e.on, e.told, e.since, e.peak, e.peak_ts = 1, 0, at(23), 3150, at(2)
        saved = engine._save
        engine._save = lambda e: None
        try:
            self.put("%d_r" % at(31), {"s": {}})
            self.run_render()
        finally:
            engine._save = saved
        self.assertEqual(e.told, 1)
        self.assertIn("⚠️ Alerta activa desde las 23:00 (pico 31,5 °C)",
                      self.text("%d_r" % at(31)))


if __name__ == "__main__":
    unittest.main()
