# Pruebas de la tabla de sensores y de las MAC.
import unittest

import _path  # noqa: F401
from ble.bthome import Reading
from ble.sensors import SensorTable
from core.channels import format_mac, parse_mac


def mac(last):
    return bytes([0xA4, 0xC1, 0x38, 0, 0, last])


def reading(pid, t, h):
    r = Reading()
    r.packet_id, r.temp_c100, r.hum_p100 = pid, t, h
    return r


class TestMac(unittest.TestCase):
    def test_parse_format(self):
        m = parse_mac("a4:c1:38:12:34:5f")
        self.assertEqual(format_mac(m), "A4:C1:38:12:34:5F")
        self.assertEqual(parse_mac("A4-C1-38-12-34-5F"), m)
        for bad in ("A4:C1:38:12:34", "A4:C1:38:12:34:5F:00", "G4:C1:38:12:34:5F", "", None,
                    "A4:C1:38:12:34:5"):
            self.assertIsNone(parse_mac(bad), bad)


class TestTable(unittest.TestCase):
    def setUp(self):
        self.t = SensorTable(24)

    def test_new_sensor(self):
        self.assertTrue(self.t.update(mac(1), -70, reading(1, 2500, 6000), 1000))
        s = self.t.get(mac(1))
        self.assertEqual((s.temp_c100, s.rssi, s.packets, s.last_value_ms), (2500, -70, 1, 1000))

    def test_duplicate(self):
        self.t.update(mac(1), -70, reading(7, 2500, 6000), 1000)
        self.assertFalse(self.t.update(mac(1), -65, reading(7, 2600, 6100), 2000))
        s = self.t.get(mac(1))
        self.assertEqual(s.temp_c100, 2500)
        self.assertEqual(s.rssi, -65)
        self.assertEqual(s.last_rx_ms, 2000)
        self.assertEqual(s.last_value_ms, 1000)
        self.assertEqual((s.packets, s.adverts), (1, 2))
        self.assertTrue(self.t.update(mac(1), -65, reading(8, 2600, 6100), 3000))
        self.assertEqual(self.t.get(mac(1)).temp_c100, 2600)

    def test_partial_merge(self):
        self.t.update(mac(1), -70, reading(1, 2500, 6000), 1000)
        v = Reading()
        v.packet_id, v.voltage_mv = 2, 2950
        self.t.update(mac(1), -70, v, 2000)
        s = self.t.get(mac(1))
        self.assertEqual((s.temp_c100, s.voltage_mv), (2500, 2950))

    def test_without_packet_id(self):
        r = reading(None, 2500, 6000)
        self.assertTrue(self.t.update(mac(1), -70, r, 1000))
        self.assertTrue(self.t.update(mac(1), -70, r, 2000))
        self.assertEqual(self.t.get(mac(1)).packets, 2)

    def test_eviction(self):
        for i in range(24):
            self.t.update(mac(i), -70, reading(1, 2500, 6000), 1000 + i)
        self.t.update(mac(200), -70, reading(1, 2500, 6000), 99999)
        self.assertEqual(len(self.t), 24)
        self.assertIsNone(self.t.get(mac(0)))
        self.assertIsNotNone(self.t.get(mac(1)))
        self.assertIsNotNone(self.t.get(mac(200)))


class TestJumpBle(unittest.TestCase):
    def test_spike_not_applied_then_confirmed(self):
        from ble.bthome import Reading
        from core.latest import RtdSample  # noqa: F401
        t = SensorTable(4, jump_c100=300, jump_confirm=3)
        mac = b"\xa4\xc1\x38\x00\x00\x09"

        def rd(pid, temp):
            r = Reading()
            r.packet_id = pid
            r.temp_c100 = temp
            r.hum_p100 = 6000
            return r
        t.seed(mac, 2500, 6000, -10000)                # referencia: último registro
        t.update(mac, -60, rd(1, 2500), 0)
        t.update(mac, -60, rd(2, 1500), 10000)        # −10 °C: sospechoso
        s = t.get(mac)
        self.assertEqual((s.temp_c100, s.suspect, s.jumps), (2500, True, 1))
        t.update(mac, -60, rd(3, 2490), 20000)        # vuelve
        self.assertEqual((s.temp_c100, s.suspect), (2490, False))
        for k, pid in enumerate((4, 5, 6)):            # nivel nuevo sostenido
            t.update(mac, -60, rd(pid, 1800 - k), 30000 + k * 10000)
        self.assertEqual((s.temp_c100, s.suspect, s.jumps), (1798, False, 3))

    def test_boot_without_seed_and_plausible_range(self):
        from ble.bthome import Reading
        from core.channels import Channels
        mac = b"\xa4\xc1\x38\x00\x00\x0a"
        chs = Channels([("x", "X", "ble", "A4:C1:38:00:00:0A")])
        chs.items[0].t_min, chs.items[0].t_max = 10, 45
        t = SensorTable(4, jump_c100=300, jump_confirm=3)
        t.channels = chs

        def rd(pid, temp):
            r = Reading()
            r.packet_id = pid
            r.temp_c100 = temp
            return r
        for pid in (1, 2, 3):                          # 55 °C: fuera de 10..45
            t.update(mac, -60, rd(pid, 5500), pid * 10000)
        s = t.get(mac)
        # sin referencia no hay salto: ni jumps ni suspect, solo «confirming»
        self.assertEqual((s.temp_c100, s.suspect, s.confirming, s.jumps, s.jump_n),
                         (None, False, True, 0, 0))
        for pid in (4, 5):                             # sin referencia: 3 coherentes
            t.update(mac, -60, rd(pid, 2300 + pid), pid * 10000)
            self.assertEqual((s.temp_c100, s.suspect, s.confirming, s.jumps),
                             (None, False, True, 0))
        t.update(mac, -60, rd(6, 2306), 60000)
        self.assertEqual((s.temp_c100, s.suspect, s.confirming, s.jumps), (2306, False, False, 0))
        t.update(mac, -60, rd(7, 1500), 70000)         # con referencia: esto SÍ es un salto
        self.assertEqual((s.temp_c100, s.suspect, s.confirming, s.jumps), (2306, True, False, 1))

    def test_seed_is_reference_even_if_old(self):
        from ble.bthome import Reading
        mac = b"\xa4\xc1\x38\x00\x00\x0b"
        t = SensorTable(4, jump_c100=300, jump_confirm=3)
        t.seed(mac, 2400, 5000, -20 * 60000)           # registro de hace 20 min
        r = Reading()
        r.packet_id = 1
        r.temp_c100 = 2420
        t.update(mac, -60, r, 0)
        self.assertEqual((t.get(mac).temp_c100, t.get(mac).suspect), (2420, False))


if __name__ == "__main__":
    unittest.main()
