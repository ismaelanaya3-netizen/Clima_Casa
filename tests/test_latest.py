# Pruebas de canales y del formato de /api/latest (contrato con el Roku, v1).
import json
import unittest

import _path  # noqa: F401
from ble.bthome import Reading
from ble.sensors import SensorTable
from core.channels import Channels, parse_mac
from core.latest import RtdSample, build_latest

DEFS = (
    ("hab_bebe", "Habitación bebé", "ble", ""),
    ("hab_culata_aire", "Habitación (junto a culata)", "ble", ""),
    ("sala", "Sala", "ble", ""),
    ("hab_2", "Habitación 2", "ble", ""),
    ("fachada", "Junto a fachada frente", "ble", ""),
    ("cielo_falso", "Sobre cielo falso", "ble", ""),
    ("cocina", "Cocina / pasillo", "ble", ""),
    ("rtd_culata", "Superficie culata", "rtd", 0),
    ("rtd_exterior", "Exterior sombra", "rtd", 1),
)
STALE = 900


def th(pid, t, h, bat):
    r = Reading()
    r.packet_id, r.temp_c100, r.hum_p100, r.battery = pid, t, h, bat
    return r


def build(ch, table, rtd, now_ms, ts=1765684800):
    d = build_latest(ch, table, rtd, now_ms, ts, 77, STALE, "rtd_exterior")
    return json.loads(json.dumps(d))  # garantiza que es serializable


class TestLatest(unittest.TestCase):
    def setUp(self):
        self.ch = Channels(DEFS)
        self.t = SensorTable(24)

    def test_defaults(self):
        self.assertEqual(len(self.ch), 9)
        self.assertEqual(self.ch.index_of("rtd_exterior"), 8)
        self.assertEqual(self.ch.index_of("nada"), -1)
        self.assertEqual(self.ch.items[8].rtd_index, 1)

    def test_no_data_and_unassigned(self):
        self.t.update(parse_mac("A4:C1:38:00:00:01"), -60, th(1, 2700, 6000, 90), 5000)
        d = build(self.ch, self.t, None, 10000, ts=0)
        self.assertIsNone(d["ts"])
        self.assertEqual(d["v"], 1)
        bebe = d["channels"][0]
        self.assertEqual(len(bebe), 8)
        self.assertFalse(bebe["ok"])
        self.assertIsNone(bebe["t"])
        self.assertEqual(len(d["unassigned"]), 1)
        u = d["unassigned"][0]
        self.assertEqual(u["mac"], "A4:C1:38:00:00:01")
        self.assertEqual((u["t"], u["age_s"]), (27.0, 5))

    def test_assigned_with_offsets_and_stale(self):
        m = parse_mac("A4:C1:38:00:00:01")
        self.ch.set_mac("hab_bebe", m)
        c = self.ch.items[0]
        c.t_offset_c100 = -30
        c.h_offset_p100 = 9950  # fuerza el recorte a 100 %
        self.t.update(m, -71, th(1, 2784, 6120, 92), 1000)
        d = build(self.ch, self.t, None, 46000)
        b = d["channels"][0]
        self.assertTrue(b["ok"])
        self.assertEqual((b["t"], b["h"], b["bat"], b["rssi"], b["age_s"]), (27.54, 100.0, 92, -71, 45))
        self.assertEqual(d["unassigned"], [])
        d = build(self.ch, self.t, None, 1000 + (STALE + 1) * 1000)
        self.assertFalse(d["channels"][0]["ok"])
        self.assertIsNotNone(d["channels"][0]["t"])

    def test_confirming_without_reference(self):
        m = parse_mac("A4:C1:38:00:00:01")
        self.ch.set_mac("hab_bebe", m)
        t = SensorTable(24, jump_c100=300, jump_confirm=3)
        t.update(m, -60, th(1, 2700, 6000, 90), 1000)        # 1.ª lectura, almacenamiento vacío
        b = build(self.ch, t, None, 2000)["channels"][0]
        self.assertEqual((b["t"], b.get("confirming"), "suspect" in b), (None, True, False))
        for pid in (2, 3):
            t.update(m, -60, th(pid, 2700, 6000, 90), 1000 + pid * 1000)
        b = build(self.ch, t, None, 5000)["channels"][0]
        self.assertEqual((b["t"], "confirming" in b), (27.0, False))   # sin campos sobrantes
        self.assertEqual(len(b), 8)

    def test_rtd_and_delta_ext(self):
        m = parse_mac("A4:C1:38:00:00:01")
        self.ch.set_mac("hab_bebe", m)
        self.t.update(m, -71, th(1, 2784, 6123, 92), 1000)
        rtd = [RtdSample(), RtdSample(True, 2410, 2000)]
        d = build(self.ch, self.t, rtd, 3000)
        ext = d["channels"][8]
        self.assertTrue(ext["ok"])
        self.assertEqual(ext["t"], 24.1)
        self.assertIsNone(ext["h"])
        self.assertIsNone(ext["bat"])
        self.assertFalse(d["channels"][7]["ok"])
        self.assertEqual(d["channels"][0]["h"], 61.2)
        self.assertEqual(d["delta_ext"], {"hab_bebe": 3.74})

    def test_set_mac_reassign(self):
        m = parse_mac("A4:C1:38:00:00:01")
        self.assertTrue(self.ch.set_mac("sala", m))
        self.assertEqual(self.ch.by_mac(m).id, "sala")
        self.assertTrue(self.ch.set_mac("sala", None))
        self.assertIsNone(self.ch.by_mac(m))
        self.assertFalse(self.ch.set_mac("rtd_culata", m))


if __name__ == "__main__":
    unittest.main()
