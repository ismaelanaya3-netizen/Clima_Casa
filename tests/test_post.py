# Pruebas del envío a Apps Script (0.7.3, sync/post.py): cuerpo JSON por partes
# con el Content-Length exacto, respuesta por readinto en búfer fijo, redirección
# con UN contexto TLS, cursor solo si Apps Script aceptó todo, y la prueba sin datos.
import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
for _n, _v in (("ticks_ms", lambda: 0), ("ticks_diff", lambda a, b: a - b)):
    if not hasattr(time, _n):
        setattr(time, _n, _v)
if not hasattr(asyncio, "sleep_ms"):
    asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
import config  # noqa: E402
from storage import record  # noqa: E402
from storage.store import Store  # noqa: E402
from sync import payload, post, tlsctx  # noqa: E402

T0 = 1765065600
N_BLE = sum(1 for c in config.CHANNELS if c[2] == "ble")
N_RTD = len(config.CHANNELS) - N_BLE
URL = "https://script.google.com/macros/s/ABC/exec"
LOC = "https://script.googleusercontent.com/macros/echo?user_content_key=k1&lib=L"


def rec(ts, t=2784):
    tb = [t] + [None] * (N_BLE - 1)
    hb = [6150] + [None] * (N_BLE - 1)
    return record.pack(ts, tb, hb, [-125, None][:N_RTD] + [None] * max(0, N_RTD - 2))


class _Reader:
    """Respuesta servida en trozos pequeños por readinto (como el TLS real)."""

    def __init__(self, data, step=37):
        self.data, self.pos, self.step = data, 0, step

    async def readinto(self, mv):
        k = min(self.step, len(mv), len(self.data) - self.pos)
        mv[:k] = self.data[self.pos:self.pos + k]
        self.pos += k
        return k


class _Writer:
    def __init__(self, log):
        self.log = log
        self.buf = b""

    def write(self, b):
        self.buf += bytes(b)

    async def drain(self):
        pass

    def close(self):
        self.log.append(("close", self.buf))

    async def wait_closed(self):
        pass


def _resp(status, headers=(), body=b""):
    h = "".join("%s: %s\r\n" % kv for kv in headers)
    return ("HTTP/1.1 %d X\r\n%s\r\n" % (status, h)).encode() + body


class TestFormat(unittest.TestCase):
    def test_cols_and_row(self):
        names, nb, nr = payload.cols()
        self.assertEqual(len(names), 2 * nb + nr)
        self.assertEqual(names[0], config.CHANNELS[0][0] + "_t")
        r = json.loads(payload.row(rec(T0), nb, nr))
        self.assertEqual(r[:3], [T0, 27.84, 61.5])
        self.assertEqual(len(r), len(names) + 1)
        self.assertEqual(r[1 + 2 * nb], -1.25)            # negativo con 2 decimales
        self.assertIsNone(r[3])

    def test_split_and_host(self):
        self.assertEqual(post.split_url(URL), ("script.google.com", "/macros/s/ABC/exec"))
        self.assertEqual(post.split_url("https://h"), ("h", "/"))
        self.assertTrue(post.host_ok("script.googleusercontent.com"))
        self.assertTrue(post.host_ok("n-abc.googleusercontent.com"))
        self.assertFalse(post.host_ok("evil.com"))
        self.assertFalse(post.host_ok("googleusercontent.com.evil.com"))

    def test_resp_parser_any_split(self):
        from sync import httpresp
        data = _resp(302, [("Content-Type", "text/html"), ("LOCATION", LOC),
                           ("X-Loc", "nada")], b"<HTML>" + b"x" * 300)
        for step in (1, 7, 37, 384):                       # cortado en cualquier byte
            r = httpresp.Resp()
            for i in range(0, len(data), step):
                part = bytearray(data[i:i + step])
                r.feed(part, len(part))
            self.assertEqual((r.status, r.location()), (302, LOC), step)
            self.assertTrue(r.headers_done())

    def test_resp_body_and_chunked(self):
        from sync import httpresp
        r = httpresp.Resp()
        d = _resp(200, [("transfer-encoding", "chunked")],
                  b"5\r\n{\"ok\"\r\n6\r\n:true}\r\n0\r\n\r\n")
        r.feed(bytearray(d), len(d))
        self.assertEqual(json.loads(r.data()), {"ok": True})
        r = httpresp.Resp()
        d = _resp(200, [], b"y" * 1000)
        r.feed(bytearray(d), len(d))
        self.assertEqual(r.nbody, config.SYNC_LIVE_BODY_B)  # lo que no cabe se descarta
        self.assertIsNone(r.location())

    def test_resp_read_fixed_buffer(self):
        from sync import httpresp
        r = httpresp.Resp()
        buf = bytearray(config.SYNC_LIVE_RESP_B)
        data = _resp(302, [("Location", LOC)], b"<HTML>" + b"z" * 5000)
        reader = _Reader(data, step=10 ** 6)
        n = asyncio.run(httpresp.read(reader, buf, r))
        self.assertLess(n, len(data))                        # 302: no lee el HTML entero
        self.assertEqual(r.location(), LOC)
        with self.assertRaises(ValueError):
            asyncio.run(httpresp.read(_Reader(b""), buf, httpresp.Resp()))

    def test_long_location_rejected(self):
        from sync import httpresp
        r = httpresp.Resp()
        d = _resp(302, [("Location", "https://x/" + "a" * 600)])
        r.feed(bytearray(d), len(d))
        with self.assertRaises(ValueError):
            r.location()

    def test_out_chunks(self):
        w = _Writer([])
        out = post.Out(w, bytearray(16))

        async def go():
            await out.put("a" * 40)
            await out.put(b"bc")
            await out.flush()
        asyncio.run(go())
        self.assertEqual(w.buf, b"a" * 40 + b"bc")
        self.assertEqual(out.sent, 42)


class TestSend(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = Store(os.path.join(self.dir, "data"), N_BLE, N_RTD, 100, 0)
        for k in range(5):
            self.store.append(rec(T0 + k * 300, 2000 + k))
        self.old = {n: sys.modules.get(n) for n in ("secrets",)}
        sec = types.ModuleType("secrets")
        sec.APPS_SCRIPT_URL, sec.APPS_SCRIPT_TOKEN = URL, "tok"
        sys.modules["secrets"] = sec
        self.addCleanup(self._restore)
        for obj, name, val in ((asyncio, "open_connection", self.fake_open),
                               (socket, "getaddrinfo", lambda *a: [(2, 1, 0, "", ("1.2.3.4", 443))]),
                               (post.timeutil, "now_unix", lambda: T0 + 9999),
                               (tlsctx, "context", self.fake_ctx)):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, val)
        tlsctx.drop()
        self.ctxs = 0
        self.log = []
        self.reply = None

    def _restore(self):
        for n, m in self.old.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m

    def fake_ctx(self, ca, verify):
        self.ctxs += 1
        return object()

    async def fake_open(self, host, port, ssl=None, server_hostname=None):
        self.log.append(("open", host, ssl))
        if host == "script.google.com":
            data = _resp(302, [("Location", LOC)], b"<HTML>moved</HTML>")
        else:
            data = _resp(200, [("Content-Type", "application/json")],
                         json.dumps(self.reply).encode())
        return _Reader(data), _Writer(self.log)

    def sent(self, i):
        return [e for e in self.log if e[0] == "close"][i][1]

    def test_data_batch_moves_cursor(self):
        self.reply = {"ok": True, "written": 5, "skipped": 0, "last_ts": T0 + 1200}
        r = asyncio.run(post.send(self.store, False))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["rows"], 5)
        self.assertEqual(self.store.cursor(), T0 + 1200)
        self.assertEqual(self.ctxs, 1)                      # un contexto, dos conexiones
        opens = [e for e in self.log if e[0] == "open"]
        self.assertEqual([e[1] for e in opens], ["script.google.com",
                                                 "script.googleusercontent.com"])
        self.assertIs(opens[0][2], opens[1][2])
        req = self.sent(0)
        hd, _, body = req.partition(b"\r\n\r\n")
        self.assertTrue(hd.startswith(b"POST /macros/s/ABC/exec HTTP/1.0\r\n"))
        clen = int(hd.split(b"Content-Length: ")[1].split(b"\r\n")[0])
        self.assertEqual(clen, len(body))                   # Content-Length exacto
        j = json.loads(body)
        self.assertEqual(j["token"], "tok")
        self.assertEqual(len(j["rows"]), 5)
        self.assertEqual(len(j["rows"][0]), len(j["cols"]) + 1)
        self.assertEqual(r["bytes"], len(req) + len(self.sent(1)))
        self.assertTrue(self.sent(1).startswith(b"GET /macros/echo?user_content_key=k1"))

    def test_partial_accept_keeps_cursor(self):
        self.reply = {"ok": True, "written": 3, "skipped": 0}
        r = asyncio.run(post.send(self.store, False))
        self.assertFalse(r["ok"])
        self.assertIn("3+0 de 5", r["error"])
        self.assertEqual(self.store.cursor(), 0)

    def test_batch_limit_and_nothing_pending(self):
        self.reply = {"ok": True, "written": 2, "skipped": 0}
        old = config.SYNC_LIVE_BATCH
        config.SYNC_LIVE_BATCH = 2
        try:
            r = asyncio.run(post.send(self.store, False))
        finally:
            config.SYNC_LIVE_BATCH = old
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.store.cursor(), T0 + 300)
        self.store.set_cursor(T0 + 1200)
        self.log.clear()
        r = asyncio.run(post.send(self.store, False))
        self.assertTrue(r["ok"])
        self.assertEqual(r["rows"], 0)
        self.assertEqual(self.log, [])                      # sin conexión

    def test_dry_posts_test_token(self):
        self.reply = {"ok": True, "test": True}
        r = asyncio.run(post.send(self.store, True))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mode"], "test")
        body = self.sent(0).partition(b"\r\n\r\n")[2]
        self.assertEqual(json.loads(body), {"token": "tok", "test": True})
        self.assertEqual(self.store.cursor(), 0)

    def test_bad_redirect_rejected(self):
        global LOC
        old = LOC
        LOC = "https://evil.example.com/x"
        try:
            r = asyncio.run(post.send(self.store, True))
        finally:
            LOC = old
        self.assertFalse(r["ok"])
        self.assertIn("redirecci", r["error"])

    def test_no_url_dry_heads_test_hosts(self):
        sys.modules["secrets"].APPS_SCRIPT_URL = "https://script.google.com/macros/s/XXXX/exec"
        self.reply = {}
        r = asyncio.run(post.send(self.store, True))
        self.assertEqual(r["mode"], "head")
        self.assertEqual(len(r["hops"]), len(config.SYNC_TEST_HOSTS))
        # agrupados por CA: un contexto por CA distinta, no uno por host
        self.assertEqual(self.ctxs, len(set(c for _h, c in config.SYNC_TEST_HOSTS)))
        r = asyncio.run(post.send(self.store, False))
        self.assertFalse(r["ok"])
        self.assertIn("APPS_SCRIPT_URL", r["error"])

    def test_no_time_no_send(self):
        post.timeutil.now_unix = lambda: 0
        r = asyncio.run(post.send(self.store, False))
        self.assertFalse(r["ok"])
        self.assertIn("hora", r["error"])
        self.assertEqual(self.log, [])


class _Watch:
    """memwatch falso: ESP-IDF antes del handshake y crecimientos a elección."""

    def __init__(self, pre, grew=0, big=None, idf_min=50000):
        self.pre, self.grew, self.checks = pre, grew, 0
        self.big = pre if big is None else big
        self.idf_min = idf_min

    def phase(self, i):
        pass

    def grown(self):
        return self.grew

    def pre_handshake(self):
        self.checks += 1
        return self.pre, self.big


class TestGate(TestSend):
    def test_low_idf_aborts_before_handshake(self):
        self.reply = {"ok": True, "test": True}
        w = _Watch(config.SYNC_LIVE_PRE_HS_MIN - 1)
        r = asyncio.run(post.send(self.store, True, watch=w, gate=True))
        self.assertFalse(r["ok"])
        self.assertIn("idf_pre_hs", r["aborted"])
        self.assertNotIn("error", r)                         # gate: no es un error
        self.assertEqual([e for e in self.log if e[0] == "open"], [])   # sin intentarlo

    def test_growth_aborts(self):
        w = _Watch(10 ** 6, grew=1)
        r = asyncio.run(post.send(self.store, True, watch=w, gate=True))
        self.assertIn("creció", r["aborted"])
        self.assertEqual(self.log, [])

    def test_small_block_aborts(self):
        w = _Watch(10 ** 6, big=config.SYNC_LIVE_PRE_HS_BIG_MIN - 1)
        r = asyncio.run(post.send(self.store, True, watch=w, gate=True))
        self.assertIn("bloque", r["aborted"])
        self.assertEqual(self.log, [])

    def test_tls_fail_with_growth_is_memory(self):
        async def boom(*a, **k):
            raise ValueError("certificate is not correctly signed")
        asyncio.open_connection = boom
        for w in (_Watch(10 ** 6, grew=1), _Watch(10 ** 6, idf_min=5024)):
            r = asyncio.run(post.send(self.store, True, watch=w, gate=False))
            self.assertTrue(r["mem"])
            self.assertTrue(r["error"].startswith("mem: "), r["error"])
        r = asyncio.run(post.send(self.store, True, watch=_Watch(10 ** 6), gate=False))
        self.assertNotIn("mem", r)                           # con memoria: error real

    def test_quiet_covers_whole_send(self):
        self.reply = {"ok": True, "test": True}
        ev = []
        self.log = ev

        class Q:
            async def begin(self):
                ev.append(("begin",))

            def end(self):
                ev.append(("end",))
        r = asyncio.run(post.send(self.store, True, quiet=Q()))
        self.assertTrue(r["ok"], r)
        kinds = [e[0] for e in ev]
        self.assertEqual(kinds[0], "begin")                  # antes de la 1.ª conexión
        self.assertEqual(kinds[-1], "end")                   # tras la última respuesta
        self.assertEqual(kinds.count("begin"), 1)
        self.assertEqual(kinds.count("open"), 2)

    def test_no_gate_measures_and_goes_on(self):
        self.reply = {"ok": True, "test": True}
        w = _Watch(1000, grew=1)
        r = asyncio.run(post.send(self.store, True, watch=w, gate=False))
        self.assertTrue(r["ok"], r)
        self.assertEqual(w.checks, 2)                       # antes de cada handshake
        self.assertNotIn("aborted", r)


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


if __name__ == "__main__":
    unittest.main()
