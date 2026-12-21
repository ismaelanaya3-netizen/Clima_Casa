# Pruebas del contexto TLS (sync/tlsctx.py): uno solo vivo, sin PEM retenido
# (0.7.4) y varias CA en un contexto (0.7.7).
import sys
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
from sync import tlsctx  # noqa: E402


class TestTlsctx(unittest.TestCase):
    def test_one_context_no_pem_kept(self):
        made = []
        orig = tlsctx.context
        tlsctx.context = lambda ca, v: made.append(ca) or object()
        try:
            tlsctx.drop()
            a = tlsctx.get("gts", True)
            self.assertIs(tlsctx.get("gts", True), a)
            b = tlsctx.get("godaddy", True)
            self.assertIsNot(a, b)
            self.assertEqual(made, ["gts", "godaddy"])
            self.assertIs(tlsctx.get("godaddy", True), b)
            tlsctx.drop()
            self.assertIsNone(tlsctx._ctx)
        finally:
            tlsctx.context = orig
        self.assertFalse(hasattr(tlsctx, "_ca_cache"))

    def test_several_cas_in_one_context(self):
        # 0.7.7: gts + godaddy en UN contexto, cargando los PEM de a uno
        loads = []

        class Ctx:
            verify_mode = None

            def load_verify_locations(self, cadata):
                loads.append(cadata)
        fake = types.ModuleType("ssl")
        fake.SSLContext = lambda proto: Ctx()
        fake.PROTOCOL_TLS_CLIENT, fake.CERT_REQUIRED, fake.CERT_NONE = 0, 2, 0
        saved, orig_ca = sys.modules.get("ssl"), tlsctx.ca
        sys.modules["ssl"] = fake
        tlsctx.ca = lambda name: ("<%s>" % name).encode()
        try:
            tlsctx.context(("gts", "godaddy"), True)
            self.assertEqual(loads, [b"<gts>", b"<godaddy>"])
            loads.clear()
            tlsctx.context("gts", True)
            self.assertEqual(loads, [b"<gts>"])
        finally:
            tlsctx.ca = orig_ca
            if saved is None:
                sys.modules.pop("ssl", None)
            else:
                sys.modules["ssl"] = saved



if __name__ == "__main__":
    unittest.main()
