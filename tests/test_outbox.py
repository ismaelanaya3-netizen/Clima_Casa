# Pruebas de la cola de Telegram (fase 5): alerts/outbox.py (sin duplicados,
# tope, antigüedad) y sync/tg.py (cuerpo JSON por partes con el Content-Length
# exacto; el archivo solo se borra con HTTP 200).
import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
for _n, _v in (("ticks_ms", lambda: 0), ("ticks_diff", lambda a, b: a - b)):
    if not hasattr(time, _n):
        setattr(time, _n, _v)
from alerts import outbox  # noqa: E402
from sync import tg  # noqa: E402

T0 = 1765065600


class _Out:
    def __init__(self):
        self.data = b""

    async def put(self, d):
        self.data += d.encode() if isinstance(d, str) else bytes(d)


class _Resp:
    def __init__(self, body):
        self.body = body

    def data(self):
        return self.body


class TestOutbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = outbox.DIR
        outbox.DIR = os.path.join(self.tmp, "tg_out")
        os.mkdir(outbox.DIR)

    def tearDown(self):
        outbox.DIR = self.saved
        shutil.rmtree(self.tmp)

    def test_put_once_and_order(self):
        self.assertEqual(outbox.put(T0 + 60, "b", "baja"), "%d_b" % (T0 + 60))
        self.assertEqual(outbox.put(T0, "a", "sube"), "%d_a" % T0)
        self.assertIsNone(outbox.put(T0, "a", "otra vez"))
        self.assertEqual(outbox.pending(), ["%d_a" % T0, "%d_b" % (T0 + 60)])
        self.assertEqual(outbox.pending(("b",)), ["%d_b" % (T0 + 60)])

    def test_cap_and_age(self):
        for i in range(outbox.MAX + 3):
            outbox.put(T0 + i, "r", "x")
        self.assertEqual(len(outbox.pending()), outbox.MAX)
        self.assertEqual(outbox.pending()[0], "%d_r" % (T0 + 3))   # se van los viejos
        outbox.prune(T0 + outbox.MAX_AGE_S + 5)
        self.assertEqual(len(outbox.pending()), outbox.MAX - 2)

    def run_flush(self, statuses, limit=None, until=None):
        sent = []

        async def fake_hop(c, host, method, path, body):
            out = _Out()
            await body[1](out)
            self.assertEqual(len(out.data), body[0])               # Content-Length exacto
            sent.append((host, method, path, json.loads(out.data.decode())))
            st = statuses.pop(0)
            return st, _Resp(b'{"ok":true,"result":{}}' if st == 200 else b'{"ok":false}'), \
                len(out.data), 5

        saved = (tg.hop, tg.creds)
        tg.hop, tg.creds = fake_hop, lambda: ("1:tok", "-100")
        res = {"bytes": 0, "hops": []}
        c = type("C", (), {"big": 1})()
        try:
            n = asyncio.run(tg.flush(c, res, None, until, limit))
        finally:
            tg.hop, tg.creds = saved
        return n, res, sent

    def test_flush_ok_and_fail(self):
        outbox.put(T0, "a", "🔥 Cuna muy caliente: 30,1 °C\n\"comillas\" " + "x" * 300)
        outbox.put(T0 + 1, "b", "✅ ya bajó")
        n, res, sent = self.run_flush([200, 500])
        self.assertEqual(n, 1)
        self.assertEqual(sent[0][2], "/bot1:tok/sendMessage")
        self.assertEqual(sent[0][3]["chat_id"], "-100")
        self.assertTrue(sent[0][3]["text"].startswith("🔥 Cuna muy caliente"))
        self.assertEqual(outbox.pending(), ["%d_b" % (T0 + 1)])     # el que falló queda
        self.assertTrue(res["tg"]["error"].startswith("HTTP 500"))
        self.assertEqual(res["tg"]["left"], 1)
        n, res, _ = self.run_flush([200])                          # el siguiente envío
        self.assertEqual((n, outbox.pending()), (1, []))

    def test_flush_skips_specs(self):
        with open(outbox.path("%d_r" % T0), "w") as f:     # registro mínimo sin armar
            f.write('{"s": {}}')
        outbox.put(T0 + 1, "a", "listo")
        n, res, sent = self.run_flush([200])
        self.assertEqual((n, [x[3]["text"] for x in sent]), (1, ["listo"]))
        self.assertEqual(outbox.pending(), ["%d_r" % T0])

    def test_flush_limit(self):
        for i in range(5):
            outbox.put(T0 + i, "r", "r%d" % i)
        n, res, _ = self.run_flush([200] * 5, limit=2)
        self.assertEqual((n, res["tg"]["left"]), (2, 3))

    def test_flush_deadline(self):
        outbox.put(T0, "a", "x")
        n, res, _ = self.run_flush([], until=-1)
        self.assertEqual((n, res["tg"]["error"]), (0, "sin tiempo"))


if __name__ == "__main__":
    unittest.main()
