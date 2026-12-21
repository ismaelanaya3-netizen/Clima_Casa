# Pruebas del contexto TLS (sync/tlsctx.py): uno solo vivo, sin PEM retenido
# (0.7.4), varias CA en un contexto (0.7.7) y carga por certificado con
# diagnóstico del fallo (0.7.8).
import os
import shutil
import sys
import tempfile
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
from sync import tlsctx  # noqa: E402
from system import health  # noqa: E402

CERTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "device", "certs")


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

    def setUp(self):
        self.loads = []
        self.fail_on = None
        loads, me = self.loads, self

        class Ctx:
            verify_mode = None

            def load_verify_locations(self, cadata):
                loads.append(cadata)
                if me.fail_on == len(loads):
                    raise ValueError("invalid cert")
        fake = types.ModuleType("ssl")
        fake.SSLContext = lambda proto: Ctx()
        fake.PROTOCOL_TLS_CLIENT, fake.CERT_REQUIRED, fake.CERT_NONE = 0, 2, 0
        saved = sys.modules.get("ssl")
        sys.modules["ssl"] = fake
        self.addCleanup(lambda: sys.modules.__setitem__("ssl", saved) if saved is not None
                        else sys.modules.pop("ssl", None))
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for n in ("gts", "godaddy"):
            shutil.copy(os.path.join(CERTS, n + ".pem"), self.dir)
        self.addCleanup(setattr, tlsctx, "ROOT", tlsctx.ROOT)
        tlsctx.ROOT = self.dir

    def test_several_cas_one_cert_at_a_time(self):
        # 0.7.7: gts + godaddy en UN contexto; 0.7.8: cada certificado aparte
        self.assertIsNotNone(tlsctx.context(("gts", "godaddy"), True))
        self.assertEqual(len(self.loads), 3)                 # GTS R1, GTS R4, GoDaddy G2
        for b in self.loads:
            self.assertTrue(b.startswith(tlsctx.BEGIN) and b.rstrip().endswith(tlsctx.END))
            self.assertEqual(b.count(tlsctx.BEGIN), 1)
        self.loads.clear()
        tlsctx.context("gts", True)
        self.assertEqual(len(self.loads), 2)

    def test_failed_cert_is_named_with_boot_info(self):
        self.fail_on = 2                                     # GTS R4 (EC P-384)
        n0, hs = health.tls_ctx, health.tls_hs
        with self.assertRaises(tlsctx.CAError) as cm:
            tlsctx.context(("gts", "godaddy"), True)
        i = cm.exception.info
        self.assertIsInstance(cm.exception, ValueError)
        self.assertTrue(i["file"].endswith("/gts.pem"))
        self.assertEqual((i["cert"], i["certs"], i["begin"]), (2, 2, 2))
        self.assertTrue(i["pem_ok"])
        self.assertEqual(i["size"], i["stat"])
        self.assertEqual((i["ctx_n"], i["hs_n"]), (n0 + 1, hs))
        self.assertEqual(i["first"], n0 == 0)
        for k in ("cert_len", "err", "up_s", "idf", "big", "gc_free"):
            self.assertIn(k, i)
        self.assertIn("invalid cert", i["err"])

    def test_truncated_pem(self):
        p = os.path.join(self.dir, "gts.pem")
        with open(p, "rb") as f:
            data = f.read()
        with open(p, "wb") as f:
            f.write(data[:len(data) - 100])                  # sin el último END
        with self.assertRaises(tlsctx.CAError) as cm:
            tlsctx.context("gts", True)
        i = cm.exception.info
        self.assertFalse(i["pem_ok"])
        self.assertEqual((i["certs"], i["begin"]), (1, 2))
        self.assertEqual(self.loads, [])                     # no se carga nada a medias


if __name__ == "__main__":
    unittest.main()
