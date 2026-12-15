# Pruebas del parser BTHome v2 (mismos vectores que la versión C++).
import unittest

import _path  # noqa: F401
from ble import bthome as b

PVVX = bytes([0x40, 0x00, 0xA5, 0x01, 0x5C, 0x02, 0xE0, 0x0A, 0x03, 0xE8, 0x17])


class TestParse(unittest.TestCase):
    def test_pvvx_frame(self):
        st, r = b.parse(PVVX)
        self.assertEqual(st, b.OK)
        self.assertEqual(r.packet_id, 0xA5)
        self.assertEqual(r.battery, 92)
        self.assertEqual(r.temp_c100, 2784)
        self.assertEqual(r.hum_p100, 6120)
        self.assertIsNone(r.voltage_mv)
        self.assertFalse(r.trigger)
        self.assertEqual(r.objects, 4)

    def test_memoryview_input(self):
        st, r = b.parse(memoryview(bytearray(PVVX)))
        self.assertEqual(st, b.OK)
        self.assertEqual(r.temp_c100, 2784)

    def test_negative_temperature_and_voltage(self):
        st, r = b.parse(bytes([0x40, 0x02, 0xF3, 0xFD, 0x0C, 0x86, 0x0B]))
        self.assertEqual(st, b.OK)
        self.assertEqual(r.temp_c100, -525)
        self.assertEqual(r.voltage_mv, 2950)
        self.assertIsNone(r.packet_id)

    def test_encrypted(self):
        st, r = b.parse(bytes([0x41, 0x02, 0xE0, 0x0A, 1, 2, 3, 4, 5, 6, 7, 8]))
        self.assertEqual(st, b.ENCRYPTED)
        self.assertFalse(b.usable(st))
        self.assertFalse(r.has_measurement())

    def test_wrong_version(self):
        self.assertEqual(b.parse(bytes([0x20, 0x02, 0xE0, 0x0A]))[0], b.BAD_VERSION)

    def test_trigger_flag(self):
        st, r = b.parse(bytes([0x44, 0x01, 0x50]))
        self.assertEqual(st, b.OK)
        self.assertTrue(r.trigger)

    def test_empty_and_info_only(self):
        self.assertEqual(b.parse(b"")[0], b.EMPTY)
        self.assertEqual(b.parse(None)[0], b.EMPTY)
        st, r = b.parse(bytes([0x40]))
        self.assertEqual(st, b.OK)
        self.assertFalse(r.has_measurement())

    def test_truncated_keeps_previous(self):
        st, r = b.parse(bytes([0x40, 0x01, 0x5C, 0x02, 0xE0]))
        self.assertEqual(st, b.TRUNCATED)
        self.assertTrue(b.usable(st))
        self.assertEqual(r.battery, 92)
        self.assertIsNone(r.temp_c100)

    def test_unknown_object_stops(self):
        st, r = b.parse(bytes([0x40, 0x02, 0xE0, 0x0A, 0x30, 0x99, 0x03, 0xE8, 0x17]))
        self.assertEqual(st, b.UNKNOWN_OBJECT)
        self.assertEqual(r.temp_c100, 2784)
        self.assertIsNone(r.hum_p100)

    def test_skips_known_unused(self):
        st, r = b.parse(bytes([0x40, 0x04, 0x13, 0x8A, 0x01, 0x3E, 1, 2, 3, 4, 0x03, 0xE8, 0x17]))
        self.assertEqual(st, b.OK)
        self.assertEqual(r.hum_p100, 6120)
        self.assertEqual(r.objects, 3)

    def test_variable_length(self):
        f = bytes([0x40, 0x3B, 0x02, 0x10, 0xAA, 0xBB, 0x53, 0x03, 97, 98, 99,
                   0x54, 0x02, 0x01, 0x02, 0x57, 0x19])
        st, r = b.parse(f)
        self.assertEqual(st, b.OK)
        self.assertEqual(r.objects, 4)
        self.assertEqual(b.parse(bytes([0x40, 0x53, 0x09, 97]))[0], b.TRUNCATED)
        self.assertEqual(b.parse(bytes([0x40, 0x54]))[0], b.TRUNCATED)

    def test_first_occurrence_wins(self):
        st, r = b.parse(bytes([0x40, 0x02, 0xE0, 0x0A, 0x02, 0x00, 0x00]))
        self.assertEqual(r.temp_c100, 2784)

    def test_object_lengths(self):
        self.assertEqual(b.object_length(0x00), 1)
        self.assertEqual(b.object_length(0x01), 1)
        self.assertEqual(b.object_length(0x02), 2)
        self.assertEqual(b.object_length(0x03), 2)
        self.assertEqual(b.object_length(0x0C), 2)
        self.assertEqual(b.object_length(0x04), 3)
        self.assertEqual(b.object_length(0xF1), 4)
        self.assertEqual(b.object_length(0x53), 0xFF)
        self.assertEqual(b.object_length(0x30), 0)
        self.assertEqual(b.object_length(0xFF), 0)


class TestFindServiceData(unittest.TestCase):
    ADV = bytes([0x02, 0x01, 0x06,
                 0x0E, 0x16, 0xD2, 0xFC, 0x40, 0x00, 0xA5, 0x01, 0x5C,
                 0x02, 0xE0, 0x0A, 0x03, 0xE8, 0x17,
                 0x05, 0x09, 65, 84, 67, 49])

    def test_finds_bthome(self):
        start, n = b.find_service_data(self.ADV)
        self.assertEqual(n, 11)
        self.assertEqual(self.ADV[start:start + n], PVVX)

    def test_other_uuid(self):
        self.assertIsNone(b.find_service_data(self.ADV, 0x181A))

    def test_malformed(self):
        self.assertIsNone(b.find_service_data(bytes([0x02, 0x01, 0x06, 0x0E, 0x16, 0xD2, 0xFC, 0x40])))
        self.assertIsNone(b.find_service_data(bytes([0x00, 0x03, 0x16, 0xD2, 0xFC])))
        self.assertIsNone(b.find_service_data(b""))

    def test_uuid_only(self):
        self.assertEqual(b.find_service_data(bytes([0x03, 0x16, 0xD2, 0xFC])), (4, 0))


if __name__ == "__main__":
    unittest.main()
