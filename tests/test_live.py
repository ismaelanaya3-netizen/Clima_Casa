# Pruebas del envío en vivo (0.7.3, sync/live.py + trigger): SYNC_MODE elige el
# camino, resultado con bytes/ms/idf_min/gc_headroom_min, y respaldo por reinicio
# tras SYNC_LIVE_FAILS_MAX fallos SEGUIDOS (un éxito pone el contador en 0).
import asyncio
import gc
import importlib
import sys
import time
import types
import unittest

import _path  # noqa: F401
import tests_stubs

tests_stubs.install()
for _n, _v in (("ticks_ms", lambda: 0), ("ticks_diff", lambda a, b: a - b),
               ("sleep_ms", lambda ms: None)):
    if not hasattr(time, _n):
        setattr(time, _n, _v)
if not hasattr(asyncio, "sleep_ms"):
    asyncio.sleep_ms = lambda ms: asyncio.sleep(ms / 1000)
for _n in ("mem_free", "mem_alloc"):
    if not hasattr(gc, _n):
        setattr(gc, _n, lambda: 30000)
if "bluetooth" not in sys.modules:          # radio: solo para importar ble.scanner
    _bt = types.ModuleType("bluetooth")
    _bt.__getattr__ = lambda attr: 0
    sys.modules["bluetooth"] = _bt
import machine  # noqa: E402

if not hasattr(machine, "RTC"):
    machine.RTC = lambda: types.SimpleNamespace(memory=lambda *a: b"")
sys.modules.setdefault("esp32", None)
import config  # noqa: E402
import system  # noqa: E402

# system.wifi falso solo mientras se importa trigger (otras pruebas ponen el suyo)
_had_wifi = "system.wifi" in sys.modules
if not _had_wifi:
    _w = types.ModuleType("system.wifi")
    _w.connected = lambda: True
    sys.modules["system.wifi"] = _w
    system.wifi = _w
from sync import trigger  # noqa: E402
from sync import tlstest  # noqa: E402

if not _had_wifi:
    sys.modules.pop("system.wifi", None)
    del system.wifi


class TestLive(unittest.TestCase):
    def setUp(self):
        self.saved = (config.SYNC_MODE, trigger.live_fails, trigger.live_busy,
                      trigger.live_last, trigger._go, config.SYNC_ENABLED)
        tq = trigger.tg_queued
        self.addCleanup(setattr, trigger, "tg_queued", tq)
        trigger.tg_queued = lambda: False
        self.went = []
        trigger._go = lambda reason, **kw: self.went.append((reason, kw))
        trigger.live_fails, trigger.live_busy, trigger.live_last = 0, False, None
        self.results = []
        self.calls = []
        self.tg_calls = []
        p = sys.modules.get("sync.post")      # otro test puede tener este módulo
        if p is not None:
            self.addCleanup(setattr, p, "send", p.send)

    def tearDown(self):
        (config.SYNC_MODE, trigger.live_fails, trigger.live_busy, trigger.live_last,
         trigger._go, config.SYNC_ENABLED) = self.saved

    def run_live(self, ok, reason="hourly", agg=None, aborted=None):
        from sync import post
        res = {"ok": ok, "rows": 3, "bytes": 1234, "hops": [["script.google.c", 302, 900]]}
        if not ok:
            res["error"] = "OSError(12)"
        if aborted:
            res.pop("error", None)
            res["aborted"] = aborted

        async def fake_send(store, dry, quiet=None, watch=None, gate=False, route=None, **kw):
            self.calls.append((store, dry, quiet is not None, watch is not None, gate))
            self.tg_calls.append(kw)
            return dict(res)
        post.send = fake_send
        live = importlib.import_module("sync.live")
        live._save = self.results.append
        asyncio.run(live.run(reason, agg, store="S"))
        return trigger.live_last

    def test_live_never_telegram(self):
        self.run_live(True)                                 # 0.8.1: Telegram solo por reinicio
        self.assertEqual(self.tg_calls, [{}])

    def test_telegram_goes_by_reboot(self):
        config.SYNC_MODE, config.SYNC_ENABLED = "live", True
        started = []
        orig = asyncio.create_task
        asyncio.create_task = lambda c: (started.append(c), c.close())
        try:
            trigger.tg_queued = lambda: True                # mensajes en la cola
            trigger.request_manual()
            self.assertEqual(self.went, [("manual", {"ag": None})])
            trigger.tg_queued = lambda: False
            self.assertTrue(trigger.request_urgent(1765065600))
            self.assertEqual(self.went[-1][0], "urgent")    # urgente: siempre por reinicio
            self.assertEqual(started, [])
        finally:
            asyncio.create_task = orig

    def test_ble_dump_parse(self):
        import types
        from core import aggregate, clock, timeutil
        from core.channels import Channels
        ch = Channels(config.CHANNELS)
        ble = aggregate.layout(ch)[0]
        macs = [c.mac for c in ble if c.mac is not None]
        self.assertTrue(macs)
        now, now_ms = 1797904500, clock.ms()
        table = {macs[0]: types.SimpleNamespace(temp_c100=2948, hum_p100=5860,
                                                last_value_ms=now_ms - 20000)}
        api = types.SimpleNamespace(table=table, channels=ch)
        web = importlib.import_module("web")
        saved = sys.modules.get("web.api"), timeutil.now_unix, getattr(web, "api", None)
        sys.modules["web.api"] = api
        web.api = api
        timeutil.now_unix = lambda: now
        try:
            text = trigger.ble_dump()
        finally:
            if saved[0] is not None:
                sys.modules["web.api"] = saved[0]
            else:
                del sys.modules["web.api"]
            if saved[2] is not None:
                web.api = saved[2]
            else:
                del web.api
            timeutil.now_unix = saved[1]
        self.assertNotIn(";", text)
        self.assertNotIn("=", text)                      # cabe en rtcstate
        got = trigger.ble_parse(text, now + 10, 900)
        i = [c.mac for c in ble].index(macs[0])
        self.assertEqual(got[i][:2], (2948, 5860))
        self.assertAlmostEqual(got[i][2], 30, delta=1)
        self.assertEqual(sum(v is not None for v in got), 1)
        self.assertEqual(trigger.ble_parse(text, now + 2000, 900)[i], None)   # viejo
        self.assertEqual(trigger.ble_parse("2900,,%d/x" % now, now, 900),
                         [(2900, None, 0), None])

    def test_tg_put_once(self):
        import tempfile
        d = tempfile.mkdtemp()
        saved = trigger.TG_DIR
        trigger.TG_DIR = d + "/tg_out"
        try:
            self.assertTrue(trigger.tg_put("1_a", '{"t": 3012}'))
            self.assertFalse(trigger.tg_put("1_a", '{"t": 1}'))   # la clave es el nombre
            with open(trigger.TG_DIR + "/1_a") as f:
                self.assertEqual(f.read(), '{"t": 3012}')
        finally:
            trigger.TG_DIR = saved

    def test_ok_result_fields(self):
        r = self.run_live(True)
        self.assertTrue(r["ok"])
        for k in ("bytes", "ms", "idf_min", "idf_pre_hs", "gc_headroom_min", "gc_cap",
                  "gc_live_max", "gc_grew", "growths", "fails", "phase_gc"):
            self.assertIn(k, r)
        self.assertEqual(r["bytes"], 1234)
        self.assertEqual(self.calls, [("S", config.SYNC_DRY_RUN, True, True, True)])
        self.assertEqual(trigger.live_fails, 0)
        self.assertFalse(trigger.live_busy)
        self.assertNotIn("sync.live", sys.modules)           # se descarga al terminar
        self.assertNotIn("sync.post", sys.modules)

    def test_fallback_after_two_failures_in_a_row(self):
        agg = types.SimpleNamespace(dump=lambda: "AG")
        self.run_live(False, agg=agg)
        self.assertEqual((trigger.live_fails, self.went), (1, []))
        self.run_live(True)                                 # un éxito reinicia la cuenta
        self.assertEqual(trigger.live_fails, 0)
        self.run_live(False, agg=agg)
        r = self.run_live(False, agg=agg)
        self.assertEqual(trigger.live_fails, 2)
        self.assertTrue(r["fallback"])
        self.assertEqual(self.went, [("live_fallback", {"ag": "AG"})])

    def test_gate_goes_to_reboot_without_error(self):
        agg = types.SimpleNamespace(dump=lambda: "AG")
        self.run_live(False)                                # un fallo real antes
        r = self.run_live(False, aborted="idf_pre_hs 20000 < 36864", agg=agg)
        self.assertEqual(trigger.live_fails, 1)             # el gate no suma fallos
        self.assertTrue(r["gated"] and r["fallback"])
        self.assertEqual(self.went, [("live_gate", {"ag": "AG"})])   # ventana a la RTC

    def test_mode_routes_trigger(self):
        config.SYNC_MODE = "reboot"
        trigger.request_manual()
        self.assertEqual(self.went, [("manual", {"ag": None})])
        config.SYNC_MODE = "live"
        started = []

        async def go():
            orig = asyncio.create_task
            asyncio.create_task = lambda c: (started.append(c), c.close())
            try:
                self.assertTrue(trigger.request_manual())
                trigger.live_busy = True
                self.assertFalse(trigger.request_manual())  # uno a la vez
            finally:
                asyncio.create_task = orig
        asyncio.run(go())
        self.assertEqual(len(started), 1)
        self.assertEqual(len(self.went), 1)                 # en vivo: sin reinicio


class TestTlstestSummary(unittest.TestCase):
    """0.7.6: gate, reintentos y dónde falló, por corrida."""

    def st(self, gate):
        return {"done": 0, "ok": 0, "gate": gate, "gated": 0, "retries": 0, "retried": 0,
                "fail_at": {}, "last_fail": None, "gc_headroom_min": 7000, "gc_grew": 0,
                "growths": 0}

    def test_note_and_pass(self):
        # criterio 0.7.7: OK + gate = N, 0 fallos reales, margen vivo ≥ 5 KB; crecer
        # ya no decide solo (antes del handshake lo ataja el gate)
        f = {"step": "wrap", "host": "api.telegram.org", "hop": 3}
        st = self.st(True)
        for r in ({"ok": True}, {"ok": True, "retries": [["a", "wrap", 12, 9000]]},
                  {"ok": False, "aborted": "el montón de Python creció (1)"}):
            tlstest._note(st, r)
            st["ok"] += 1 if r["ok"] else 0
        st["done"], st["gc_grew"] = 3, 1
        self.assertEqual((st["gated"], st["retries"], st["retried"]), (1, 1, 1))
        self.assertTrue(tlstest._pass(st, 3))
        st["gc_headroom_min"] = tlstest.TLS_HEADROOM_MIN - 1
        self.assertFalse(tlstest._pass(st, 3))
        st["gc_headroom_min"] = 5120
        self.assertEqual(tlstest.TLS_HEADROOM_MIN, 5120)
        tlstest._note(st, {"ok": False, "error": "OSError(12)", "fail": f})
        self.assertEqual(st["fail_at"], {"wrap@api.telegram.org": 1})
        self.assertIs(st["last_fail"], f)
        st["done"] = 4
        self.assertFalse(tlstest._pass(st, 4))               # un fallo real: no pasa
        st = self.st(False)
        st["done"] = st["ok"] = 2
        self.assertTrue(tlstest._pass(st, 2))                # sin gate: N/N
        st["done"] = 1
        self.assertFalse(tlstest._pass(st, 2))               # cortada a mitad: no pasa

    def test_config_errors_stop_early(self):
        for err, cfg in (("ValueError('apps: token')", "apps: token"),
                         ("ValueError('HTTP 404')", "HTTP 404"),
                         ("OSError('dns: OSError(-202) tras 3 intentos')", "dns: OSError(-202) tras 3 intentos"),
                         ("ValueError('telegram: HTTP 401')", "telegram: HTTP 401"),
                         ("OSError(12)", None), ("mem: OSError(12)", None),
                         ("ValueError('HTTP 502')", None), ("timeout 45 s", None), (None, None)):
            self.assertEqual(tlstest._cfg_err(err), cfg, err)

    def test_preflight(self):
        from sync import post
        saved = (post._url, post._tg_token, tlstest.wifi.connected)
        try:
            tlstest.wifi.connected = lambda: True
            post._tg_token = lambda: None
            post._url = lambda: (None, None)
            route, why, note = tlstest._preflight("apps")
            self.assertIn("APPS_SCRIPT_URL", why)            # aborta antes de empezar
            route, why, note = tlstest._preflight(None)
            self.assertEqual((route, why), ("head", None))
            self.assertIn("falta APPS_SCRIPT_URL", note)
            post._url = lambda: ("https://script.google.com/macros/s/A/exec", "t")
            self.assertEqual(tlstest._preflight(None)[:2], ("apps", None))
            route, why, note = tlstest._preflight("all")
            self.assertIsNone(why)
            self.assertIn("TELEGRAM_BOT_TOKEN", note)
            tlstest.wifi.connected = lambda: False
            self.assertEqual(tlstest._preflight("tg")[1], "sin WiFi")
        finally:
            post._url, post._tg_token, tlstest.wifi.connected = saved


class TestMemwatch(unittest.TestCase):
    def test_phases_and_headroom(self):
        from sync import memwatch
        vals = {"a": 20000}
        orig = gc.mem_alloc, gc.mem_free
        gc.mem_alloc = lambda: vals["a"]
        gc.mem_free = lambda: 36000
        try:
            w = memwatch.Watch()
            self.assertEqual(w.cap, 56000)
            w.phase(0)
            vals["a"] = 21000                   # contexto + CA retenido
            w.phase(1)
            vals["a"] = 27000                   # pico vivo en el handshake
            w.sample(True)
            vals["a"] = 23000
            w.phase(2)
            w.phase(-1)
            r = w.result()
        finally:
            gc.mem_alloc, gc.mem_free = orig
        self.assertEqual(r["phase_gc"], [1000, 6000, 0])
        self.assertEqual(r["gc_grew"], 0)
        self.assertEqual(r["idf_pre_hs_min"], None)
        self.assertEqual(r["gc_live_max"], 27000)
        self.assertEqual(r["gc_headroom_min"], 56000 - 27000)

    def test_growth_detected(self):
        from sync import memwatch
        vals = {"a": 20000}
        orig = gc.mem_alloc, gc.mem_free
        gc.mem_alloc = lambda: vals["a"]
        gc.mem_free = lambda: 56000 - vals["a"]
        try:
            w = memwatch.Watch()
            vals["a"] = 56500                   # asignado > capacidad: creció
            w.sample()
            w.sample()                          # sigue crecido: no cuenta otra vez
            vals["a"] = 30000
            w.sample()
            self.assertEqual(w.pre_handshake(), (0, 0))   # CPython: sin ESP-IDF
        finally:
            gc.mem_alloc, gc.mem_free = orig
        r = w.result()
        self.assertEqual(r["gc_grew"], 1)
        self.assertEqual(w.grown(), 1)
        self.assertEqual(r["idf_pre_hs_min"], 0)


    def test_estimate_noise_is_not_growth(self):
        """0.7.4 contaba 35 «crecimientos» con 1 real: el ruido de una muestra
        aislada (bloque de ESP-IDF leído en otro momento) ya no cuenta."""
        from sync import memwatch
        vals = {"a": 20000, "f": 36000}
        orig = gc.mem_alloc, gc.mem_free
        gc.mem_alloc = lambda: vals["a"]
        gc.mem_free = lambda: vals["f"]
        try:
            w = memwatch.Watch()
            for k in range(10):                 # saltos aislados de +20 KB
                vals["f"] = 56000 if k % 2 else 36000
                w.sample(True)
            self.assertEqual(w.grown(), 0)
            vals["f"] = 60000                   # +24 KB sostenido: zona nueva
            w.sample(True)
            w.sample(True)
            self.assertEqual(w.grown(), 1)
        finally:
            gc.mem_alloc, gc.mem_free = orig


if __name__ == "__main__":
    unittest.main()
