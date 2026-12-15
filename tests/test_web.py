# Pruebas de la decodificación de la query del servidor web.
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
from web import server  # noqa: E402


class TestQuery(unittest.TestCase):
    def test_parse(self):
        q = server.parse_query("ch=hab_bebe%2Crtd_exterior&from=1&x=a+b&y=%E2%82%AC&z")
        self.assertEqual(q, {"ch": "hab_bebe,rtd_exterior", "from": "1", "x": "a b",
                             "y": "€", "z": ""})
        self.assertEqual(server.unquote("100%"), "100%")
        self.assertEqual(server.unquote("%zz"), "%zz")


if __name__ == "__main__":
    unittest.main()
