# Pruebas de utilidades de tiempo (UTC ↔ hora de Colombia).
import unittest

import _path  # noqa: F401
from core import timeutil as tu

COL = -5 * 3600


class TestTime(unittest.TestCase):
    def test_valid(self):
        self.assertFalse(tu.is_valid(0))
        self.assertFalse(tu.is_valid(1735689599))
        self.assertTrue(tu.is_valid(1735689600))

    def test_window(self):
        self.assertEqual(tu.window_start(1765684800 + 299, 300), 1765684800)
        self.assertEqual(tu.window_start(1765684800 + 300, 300), 1765685100)
        self.assertEqual(tu.window_start(12345, 0), 12345)

    def test_civil_and_iso(self):
        self.assertEqual(tu.civil(1765684800), (2025, 12, 14, 4, 0, 0))
        self.assertEqual(tu.civil(1765684800, COL), (2025, 12, 13, 23, 0, 0))
        self.assertEqual(tu.civil(951782400)[:3], (2000, 2, 29))
        self.assertEqual(tu.format_iso(1765684800, COL), "2025-12-13T23:00:00-05:00")
        self.assertEqual(tu.format_iso(1765684800), "2025-12-14T04:00:00Z")
        self.assertEqual(tu.format_hms(1765684800, COL), "23:00:00")

    def test_yyyymmdd(self):
        self.assertEqual(tu.yyyymmdd(1765684800), 20251214)
        self.assertEqual(tu.yyyymmdd(1765684800, COL), 20251213)
        self.assertEqual(tu.yyyymmdd(1735689600, COL), 20241231)


if __name__ == "__main__":
    unittest.main()
