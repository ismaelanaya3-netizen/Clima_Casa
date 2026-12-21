# Pruebas de la conexión por pasos (0.7.6, sync/conn.py): paso que falla, foto
# del fallo, reintento único por memoria y los caminos de tlstest (Apps Script,
# Telegram o los dos).
import asyncio
import json
import socket
import sys
import unittest

import _path  # noqa: F401
from test_post import TestSend, _Reader, _resp, _Writer
import config  # noqa: E402
from sync import conn, post, tlsctx  # noqa: E402

_REAL_OPEN = conn._open                  # TestSend pone uno falso
class _Sock:
    def __init__(self, log):
        self.log = log

    def setblocking(self, f):
        pass

    def connect(self, addr):
        import errno
        raise OSError(errno.EINPROGRESS, "en curso")

    def close(self):
        self.log.append("closed")


class TestConnSteps(TestSend):
    """0.7.6: conexión por pasos, foto del fallo y reintento por memoria."""

    def test_wrap_enomem_names_step_and_closes_raw_socket(self):
        ev = []

        class Ctx:
            def wrap_socket(self, s, **kw):
                raise OSError(12)
        c = conn.Conn()
        c.ctx = Ctx()

        async def go():                  # socket.socket falso solo dentro del bucle
            orig = socket.socket
            socket.socket = lambda *a: _Sock(ev)
            try:
                await _REAL_OPEN(c, "script.google.com")
            finally:
                socket.socket = orig
        with self.assertRaises(OSError):
            asyncio.run(go())
        self.assertEqual(c.step, "wrap")
        self.assertEqual(ev, ["closed"])                     # sin socket crudo colgado

    def flaky(self, fails, err=12, step="wrap"):
        good = self.fake_open
        n = [0]

        async def op(c, host):
            n[0] += 1
            if n[0] <= fails:
                c.step = step
                raise OSError(err)
            return await good(c, host)
        conn._open = op
        return n

    def test_enomem_retried_once_not_a_failure(self):
        self.reply = {"ok": True, "test": True}
        n = self.flaky(1)
        r = asyncio.run(post.send(self.store, True))
        self.assertTrue(r["ok"], r)
        self.assertEqual(n[0], 3)                            # 1 fallo + reintento + redirección
        self.assertEqual(len(r["retries"]), 1)
        self.assertEqual(r["retries"][0][1:3], ["wrap", 12])
        self.assertNotIn("error", r)
        self.assertNotIn("fail", r)

    def test_enomem_twice_fails_with_step(self):
        self.flaky(2)
        r = asyncio.run(post.send(self.store, True))
        self.assertFalse(r["ok"])
        self.assertEqual(r["step"], "wrap")
        f = r["fail"]
        self.assertEqual((f["host"], f["hop"]), ("script.google.com", 1))
        for k in ("idf", "big", "big_pre", "web_open", "web_tw", "err"):
            self.assertIn(k, f)
        self.assertEqual(len(r["retries"]), 1)               # un solo reintento

    def test_other_errors_not_retried(self):
        n = self.flaky(1, err=113, step="connect")
        r = asyncio.run(post.send(self.store, True))
        self.assertFalse(r["ok"])
        self.assertEqual(n[0], 1)
        self.assertNotIn("retries", r)
        self.flaky(1, step="dns")                            # DNS: tiene sus propios reintentos
        self.assertNotIn("retries", asyncio.run(post.send(self.store, True)))

    def test_refused_in_handshake_is_connect(self):
        import errno
        self.flaky(1, err=errno.ECONNREFUSED, step="handshake")
        r = asyncio.run(post.send(self.store, True))
        self.assertEqual(r["step"], "connect")               # el TCP no llegó a conectar
        self.assertNotIn("retries", r)

    def test_mbedtls_alloc_is_memory(self):
        self.assertTrue(conn.is_alloc(OSError(-0x7F00)))
        self.assertTrue(conn.is_alloc(OSError(-0x5180, "MBEDTLS_ERR_MD_ALLOC_FAILED")))
        self.assertFalse(conn.is_alloc(OSError(-0x2700)))    # certificado: no se reintenta
        self.assertFalse(conn.is_alloc(ValueError(12)))


class TestCaLoad(TestSend):
    """0.7.8: la CA se carga con quiet y un fallo se reintenta una vez (paso ca)."""

    def flaky_ctx(self, fails):
        good = self.fake_ctx
        n = [0]

        def ctx(ca, verify):
            n[0] += 1
            if n[0] <= fails:
                raise tlsctx.CAError({"file": "/certs/gts.pem", "cert": 2, "certs": 2,
                                      "err": "ValueError('invalid cert',)", "idf": 50000,
                                      "big": 40000, "first": n[0] == 1})
            return good(ca, verify)
        tlsctx.context = ctx
        return n

    def test_ca_failure_retried_once(self):
        self.reply = {"ok": True, "test": True}
        n = self.flaky_ctx(1)
        r = asyncio.run(post.send(self.store, True))
        self.assertTrue(r["ok"], r)
        self.assertEqual(n[0], 2)
        self.assertEqual(r["retries"], [["gts.pem#2", "ca", "ValueError('invalid cert",
                                         40000]])
        self.assertEqual(r["ca_fail"]["file"], "/certs/gts.pem")   # el diagnóstico queda
        self.assertNotIn("fail", r)

    def test_ca_failure_twice_names_step_and_file(self):
        self.flaky_ctx(2)
        r = asyncio.run(post.send(self.store, True))
        self.assertFalse(r["ok"])
        self.assertEqual((r["step"], r["fail"]["host"]), ("ca", "/certs/gts.pem"))
        self.assertEqual(r["fail"]["ca"]["cert"], 2)
        self.assertEqual(self.log, [])                       # no llegó a conectar

    def test_quiet_before_context(self):
        self.reply = {"ok": True, "test": True}
        ev = []
        good = self.fake_ctx
        tlsctx.context = lambda ca, v: ev.append("ctx") or good(ca, v)

        class Q:
            async def begin(self):
                ev.append("begin")

            def end(self):
                ev.append("end")
        r = asyncio.run(post.send(self.store, True, quiet=Q()))
        self.assertTrue(r["ok"], r)
        self.assertEqual(ev, ["begin", "ctx", "end"])

    def test_route_ca_loads_all_without_network(self):
        r = asyncio.run(post.send(self.store, True, route="ca"))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["mode"], self.cas), ("ca", [("gts", "godaddy")]))
        self.assertEqual(self.log, [])
        self.assertIn("solo en prueba", asyncio.run(post.send(self.store, False,
                                                              route="ca"))["error"])


class TestRoutes(TestSend):
    """0.7.6: tlstest prueba Apps Script, Telegram o los dos por separado."""

    def open_tg(self):
        good = self.fake_open

        async def op(c, host):
            if host == config.SYNC_TG_HOST:
                self.log.append(("open", host, c.ctx))
                return _Reader(_resp(200, (), b'{"ok":true,"result":{"id":1}}')), _Writer(self.log)
            return await good(c, host)
        conn._open = op

    def test_telegram_alone_and_all(self):
        self.reply = {"ok": True, "test": True}
        sys.modules["secrets"].TELEGRAM_BOT_TOKEN = "123:secreto"
        self.open_tg()
        r = asyncio.run(post.send(self.store, True, route="tg"))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["mode"], len(r["hops"]), self.ctxs), ("tg", 1, 1))
        self.assertTrue(self.sent(0).startswith(b"GET /bot123:secreto/getMe HTTP/1.0"))
        self.assertNotIn("secreto", json.dumps(r))           # el token no sale en el resultado
        tlsctx.drop()
        r = asyncio.run(post.send(self.store, True, route="all"))
        self.assertTrue(r["ok"], r)
        self.assertEqual([h[1] for h in r["hops"]], [302, 200, 200])
        self.assertEqual(self.ctxs, 2)                       # + UNO con gts y godaddy (0.7.7)
        self.assertEqual(self.cas[-1], ("gts", "godaddy"))

    def test_telegram_without_token_heads(self):
        self.open_tg()
        r = asyncio.run(post.send(self.store, True, route="tg"))
        self.assertTrue(r["ok"], r)
        self.assertTrue(self.sent(0).startswith(b"HEAD / HTTP/1.0"))

    def test_route_rules(self):
        r = asyncio.run(post.send(self.store, False, route="tg"))
        self.assertIn("solo en prueba", r["error"])          # nunca con datos reales
        sys.modules["secrets"].APPS_SCRIPT_URL = "https://script.google.com/macros/s/XXXX/exec"
        r = asyncio.run(post.send(self.store, True, route="apps"))
        self.assertIn("falta APPS_SCRIPT_URL", r["error"])
        self.assertEqual(self.log, [])


del TestSend                             # que no se corra dos veces

if __name__ == "__main__":
    unittest.main()
