# tlstest.py — Prueba de TLS EN VIVO, sin reiniciar: decide si se puede usar
# config.SYNC_MODE = "live". Con la app completa corriendo (WiFi, BLE, web y, a
# propósito, el dashboard abierto pidiendo datos) repite N veces EL MISMO CAMINO
# que el envío en vivo (0.7.4): sync/live._send → sync/post.send, con los mismos
# imports, el mismo contexto TLS único (sin PEM retenido), el búfer de respuesta
# reservado tras el primer handshake, quiet en cada handshake y la medición de
# sync/memwatch.py. Diferencias: sin datos (dry=True) y, salvo --gate, sin gate
# (mide aunque no alcance, para saber por cuánto). Cada intento es:
#   - con APPS_SCRIPT_URL en secrets.py: POST de prueba {"token", "test": true} y
#     la redirección (2 handshakes; Code.gs no escribe nada);
#   - sin ella: HEAD / a los hosts de config.SYNC_TEST_HOSTS (3 handshakes).
# Camino (route, 0.7.6; deploy.py tlstest --path): apps (Apps Script, 2 saltos),
# tg (Telegram, 1 salto, CA godaddy: el de las alertas), all (los dos, 3 saltos
# con cambio de CA) o head; sin elegir, como arriba. Cada camino se informa aparte
# (una corrida por camino). Con --gate (gate=True) el gate actúa como en el envío
# en vivo: cuenta cuántos envíos se habrían ido al modo por reinicio ("gated").
# Diagnóstico (0.7.6, sync/conn.py): cada fallo dice en qué paso (dns, socket,
# connect, wrap, handshake, send, response) y host, con ESP-IDF libre y bloque en
# ese momento, sockets web abiertos y PCB web estimados en TIME_WAIT; un salto que
# falla por memoria se reintenta una vez ("retried": reintentos que salieron).
# Criterio final (0.7.7, para el camino real con --gate): OK + gated = N, 0 fallos
# reales y margen VIVO de Python (gc_headroom_min) ≥ TLS_HEADROOM_MIN (5 KB). Los
# "gated" no son fallos (esa ventana iría por reinicio, sin perder datos); el %
# en vivo se informa. Un crecimiento del montón ya no decide solo: antes de un
# handshake lo ataja el gate y durante él acabaría en un fallo real. gc_grew
# (memwatch) es el dato de crecimientos; health.growths no ve los transitorios
# (la 1.23 suelta la zona nueva en cuanto queda vacía) y queda como "persistentes".
# Antes de empezar (0.7.7) se valida la configuración (_preflight) y la prueba se
# corta si el mismo error de configuración se repite CFG_REPEAT veces seguidas.
# Aparte, idf_ok: ESP-IDF mínimo ≥ TLS_IDF_MIN, bloque ≥ TLS_BIG_MIN y antes de
# cada handshake ≥ config.SYNC_LIVE_PRE_HS_MIN (para calibrar el gate).
# Fallos TLS con el montón crecido o ESP-IDF < SYNC_MEM_FAIL_IDF: "MEM".
# gc_free_min (la métrica de 0.7.1–0.7.2) se informa solo para comparar.
# Se lanza con `tools/deploy.py tlstest` (orden por la UART).
# Resultado: serial ([tlstest] …, al final "[tlstest] FIN {json}"),
# /api/status → "tlstest" y /tlstest.json (se reescribe tras cada intento: si
# la tarjeta se cae a mitad, queda hasta dónde llegó; risk=tlstest:<i> en la RTC).
# Al terminar se descargan este módulo y los del envío: /api/status lee el archivo.
import asyncio
import gc
import json

import config
from system import health, log, wifi

PATH = "/tlstest.json"
N = 20
TLS_IDF_MIN = 16384
TLS_BIG_MIN = 6144       # el registro TLS más grande del handshake
TLS_HEADROOM_MIN = 5120  # margen VIVO del montón de Python (criterio final, 0.7.7)
CFG_REPEAT = 2           # mismo error de configuración seguido → se corta la prueba
running = False
state = None


def _save():
    try:
        with open(PATH, "w") as f:
            json.dump(state, f)
    except OSError:
        pass


def last():
    """Estado en RAM o, tras un reinicio, el último /tlstest.json."""
    if state is not None:
        return state
    try:
        with open(PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _kind(err):
    # (sin startswith con tupla: no existe en MicroPython < 1.25)
    if err.startswith("mem:"):
        return "MEM"                     # fallo TLS con el montón crecido o ESP-IDF agotado
    if err.startswith("OSError(12,") or err.startswith("OSError(12)"):
        return "ENOMEM"                  # sin memoria de ESP-IDF
    if err.startswith("OSError(-"):
        return err.split(",")[-1].strip(" ')")[:32] or err[:16]   # p. ej. MBEDTLS_ERR_…
    if err.startswith("OSError("):
        return err[:16]                  # con errno (p. ej. 113 sin ruta, 104 reset)
    return err.split("(")[0].split(":")[0][:24]


_MIN = ("idf_free_min", "idf_largest_min", "gc_free_min", "gc_headroom_min", "idf_pre_hs_min",
        "idf_pre_hs_big_min")


def _merge(st, m):
    """Acumula en el estado los mínimos/máximos de un intento (memwatch.result())."""
    for k in _MIN:
        if m.get(k) is not None:
            st[k] = m[k] if st[k] is None else min(st[k], m[k])
    for k in ("gc_alloc_max", "gc_live_max"):
        st[k] = max(st[k], m[k])
    st["gc_grew"] += m.get("gc_grew") or 0
    st["gc_cap"] = m["gc_cap"]
    for k in ("phase_gc", "phase_idf"):
        st[k + "_max"] = [max(a, b) for a, b in zip(st[k + "_max"], m[k])]


def _ge(st, k, lim):
    return st[k] is not None and st[k] >= lim


def _pass(st, n):
    """Criterio final (0.7.7): OK + gated = N (0 fallos reales) y margen vivo ≥
    TLS_HEADROOM_MIN. Sin gate no hay gated: N/N. ESP-IDF va aparte (idf_ok)."""
    return (st["done"] == n and st["ok"] + st["gated"] == n
            and _ge(st, "gc_headroom_min", TLS_HEADROOM_MIN))


def _cfg_err(err):
    """El error es de CONFIGURACIÓN (repetirlo no sirve)? → texto corto o None."""
    if not err:
        return None
    msg = err.split("'")[1] if err.count("'") >= 2 else err
    for k in ("apps:", "HTTP 4", "telegram: HTTP 4", "dns:", "sin hora", "falta ", "ruta ",
              "redirección"):
        if msg.startswith(k):
            return msg[:60]
    return None


def _preflight(route):
    """Valida la configuración ANTES del primer intento (0.7.7). → (camino, motivo de
    abortar o None, aviso o None)."""
    from core import timeutil
    from sync import post

    url, _tok = post._url()
    note = None
    if route is None:
        route = "apps" if url else "head"
        note = ("sin --path: apps (hay APPS_SCRIPT_URL)" if url else
                "sin --path: head (falta APPS_SCRIPT_URL / APPS_SCRIPT_TOKEN en secrets.py)")
    if route in ("apps", "all") and url is None:
        return route, ("--path %s necesita APPS_SCRIPT_URL (…/exec, sin XXXX) y"
                       " APPS_SCRIPT_TOKEN en secrets.py; súbelo con deploy.py" % route), None
    if route in ("tg", "all") and post._tg_token() is None:
        note = ("sin TELEGRAM_BOT_TOKEN válido en secrets.py: Telegram con HEAD /"
                " (prueba TLS, no valida el token)")
    if route == "ca":
        return route, None, note         # sin red ni hora: solo carga las CA (0.7.8)
    if config.SYNC_TLS_VERIFY and not timeutil.now_unix():
        return route, "sin hora válida (NTP): no se puede verificar certificados", note
    if not wifi.connected():
        return route, "sin WiFi", note
    return route, None, note


def _summary(route):
    """--summary (0.8.0): deja en la cola un resumen [PRUEBA] de las últimas 15 h;
    el primer envío de la prueba lo manda (aunque TG_ENABLED sea False).
    → motivo para no empezar, o None."""
    if route not in ("tg", "all"):
        return "--summary necesita --path tg o all"
    from core.lazy import unload
    from sync import tg

    if tg.creds() is None:
        return "--summary necesita TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en secrets.py"
    from alerts import summary
    from core import timeutil
    from core.aggregate import layout
    from web import api

    try:
        ble, rtd = layout(api.channels)
        state["summary"] = summary.queue(api.store, ble, rtd, api.table, api.th,
                                         timeutil.now_unix(), test=True) or "ya en cola"
        print("[tlstest] resumen de prueba en la cola: %s" % state["summary"])
    except Exception as e:  # noqa: BLE001
        return "no se pudo armar el resumen: %r" % e
    finally:
        unload("alerts.summary")
    return None


def _idf_ok(st):
    return (_ge(st, "idf_free_min", TLS_IDF_MIN) and _ge(st, "idf_largest_min", TLS_BIG_MIN)
            and _ge(st, "idf_pre_hs_min", config.SYNC_LIVE_PRE_HS_MIN)
            and _ge(st, "idf_pre_hs_big_min", config.SYNC_LIVE_PRE_HS_BIG_MIN))


def _note(st, r):
    """Gate, reintentos y dónde falló (0.7.6)."""
    if r.get("aborted"):
        st["gated"] += 1                 # con gate: iría por reinicio, sin error
    rt = r.get("retries") or ()
    st["retries"] += len(rt)
    if rt and r.get("ok"):
        st["retried"] += 1               # salió gracias al reintento
    ca = r.get("ca_fail")
    if ca:                               # 0.7.8: carga de la CA (salió o no al reintentar)
        st["ca_fails"] += 1
        st["ca_fail"] = ca
        if st["ca_first"] is None:
            st["ca_first"] = st["done"]
    f = r.get("fail")
    if f:
        k = "%s@%s" % (f["step"], f["host"])
        st["fail_at"][k] = st["fail_at"].get(k, 0) + 1
        st["last_fail"] = f


async def run(n=N, route=None, gate=False, summary=False):
    global running, state
    if running:
        return
    from sync import live, memwatch, trigger
    from web import api, server

    if trigger.live_busy:
        log.warn("tls", "tlstest: hay un envío en vivo en curso; se omite")
        return
    running = True
    paused = trigger.paused
    trigger.paused = True                # que el envío horario no corra a mitad
    trigger.live_busy = True             # ni una orden sync en vivo
    gc.collect()
    f0, b0, _ = health.idf()
    cap0 = memwatch.cap()
    state = {"running": True, "n": n, "done": 0, "ok": 0, "errors": {},
             "verify": config.SYNC_TLS_VERIFY, "path": "live", "mode": None,
             "route": route, "gate": gate, "gated": 0, "retries": 0, "retried": 0,
             "fail_at": {}, "last_fail": None, "ca_fails": 0, "ca_fail": None, "ca_first": None, "idf_pre_hs_big_min": None,
             "gate_big": config.SYNC_LIVE_PRE_HS_BIG_MIN,
             "idf_free_before": f0, "idf_largest_before": b0, "gc_free_before": gc.mem_free(),
             "gc_cap": cap0, "gc_live_before": gc.mem_alloc(),
             "idf_free_min": None, "idf_largest_min": None, "gc_free_min": None,
             "idf_pre_hs_min": None, "gc_alloc_max": 0, "gc_live_max": 0,
             "gc_headroom_min": None, "gc_grew": 0,
             "phase_gc_max": [0, 0, 0], "phase_idf_max": [0, 0, 0],
             "phases": list(memwatch.PHASES), "hs": 0, "bytes": 0,
             "ms_max": 0, "ms_sum": 0, "http_served": 0, "http_held": 0, "growths": 0,
             "http_dropped": 0, "http_lost": 0, "abort": None, "note": None,
             "quiet": {"web_503": config.TLS_WEB_HOLD, "ble_pause": config.TLS_PAUSE_BLE},
             "try": [], "summary": None, "tg": None}
    served0, held0, grow0 = server.served, server.held, health.growths
    drop0, lost0 = server.dropped, server.hold_lost
    route, why, state["note"] = _preflight(route)
    state["route"] = route
    if summary and not why:
        why = _summary(route)
    log.info("tls", "tlstest: %d envíos en vivo de prueba (%s%s), ESP-IDF libre %d B,"
             " bloque %d B, montón %d B", n, route or "auto", ", gate" if gate else "", f0, b0,
             cap0)
    try:
        if state["note"]:
            print("[tlstest] aviso: " + state["note"])
        if why:
            state["abort"] = why
            print("[tlstest] NO SE EMPIEZA: " + why)
            return
        last_cfg, rep = None, 0
        for i in range(n):
            health.risk("tlstest:%d" % i)
            r = {}
            await live._send(api.store, r, gate=gate, dry=True, route=route,  # = en vivo
                             tg="test" if summary else False)
            if r.get("tg"):
                state["tg"] = r["tg"]    # el resumen de prueba (sale en el primero)
            gc.collect()
            health.watch()
            st = state
            st["done"] = i + 1
            st["mode"] = r.get("mode")
            err = r.get("error")
            _note(st, r)
            if r.get("ok"):
                st["ok"] += 1
            elif not r.get("aborted"):
                k = _kind(err or "?")
                st["errors"][k] = st["errors"].get(k, 0) + 1
            ms = r.get("ms") or 0
            st["ms_max"] = max(st["ms_max"], ms)
            st["ms_sum"] += ms
            st["hs"] += len(r.get("hops") or ())
            st["bytes"] += r.get("bytes") or 0
            _merge(st, r)
            st["http_served"] = server.served - served0
            st["http_held"] = server.held - held0
            st["growths"] = health.growths - grow0
            st["http_dropped"] = server.dropped - drop0
            st["http_lost"] = server.hold_lost - lost0
            st["try"].append([ms, r.get("idf_pre_hs_min"), r["idf_free_min"],
                              r["idf_largest_min"], r["gc_headroom_min"], r["phase_gc"],
                              r.get("gc_grew"), err])
            if len(st["try"]) > 6:         # el detalle completo va por el serial
                st["try"].pop(0)
            pg, pi = r["phase_gc"], r["phase_idf"]
            f = r.get("fail")
            print("[tlstest] %d/%d %s %s %d ms saltos=%s bloques=%s reint=%d | idf_pre_hs=%s"
                  " idf_min=%d"
                  " big_min=%d | gc cap=%d vivo_max=%d margen=%d asign_max=%d creció=%s"
                  " (viejo gc_min=%d) | fases gc=%d/%d/%d idf=%d/%d/%d web=%d" % (
                      i + 1, n, r.get("mode"), "OK" if r.get("ok") else (
                          "GATE " + r["aborted"] if r.get("aborted") else err), ms,
                      [h[1] for h in r.get("hops") or ()], [h[3] for h in r.get("hops") or ()],
                      len(r.get("retries") or ()), r.get("idf_pre_hs_min"),
                      r["idf_free_min"], r["idf_largest_min"], r["gc_cap"], r["gc_live_max"],
                      r["gc_headroom_min"], r["gc_alloc_max"], r.get("gc_grew"),
                      r["gc_free_min"], pg[0], pg[1], pg[2], pi[0], pi[1], pi[2],
                      st["http_served"]))
            ca = r.get("ca_fail")
            if ca:
                print("[tlstest]   %s %s" % ("CA (salió al reintentar):" if r.get("ok") else
                                             "CA:", live.ca_line(ca)))
            if f:
                print("[tlstest]   falló en %s de %s (salto %d): %s | ESP-IDF %d B, bloque %d B"
                      " (antes del handshake %s B) | web abiertos %s, en TIME_WAIT ~%s" % (
                          f["step"], f["host"], f["hop"], f["err"], f["idf"], f["big"],
                          f["big_pre"], f["web_open"], f["web_tw"]))
            cfg = None if r.get("ok") else _cfg_err(err)
            rep = rep + 1 if cfg is not None and cfg == last_cfg else (1 if cfg else 0)
            last_cfg = cfg
            r = None
            _save()
            health.feed()
            if rep >= CFG_REPEAT:
                st["abort"] = "error de configuración repetido %d veces: %s" % (rep, cfg)
                print("[tlstest] SE CORTA: " + st["abort"])
                break
            await asyncio.sleep(1)
    finally:
        health.risk(None)
        trigger.paused = paused
        trigger.live_busy = False
        st = state
        st["running"] = False
        st["ms_avg"] = st["ms_sum"] // st["done"] if st["done"] else None
        st["pass"] = _pass(st, n)
        if summary:                      # 0.8.0: y el resumen de prueba llegó (HTTP 200)
            t = st["tg"] or {}
            st["summary_ok"] = bool(t.get("sent")) and not t.get("error")
            st["pass"] = st["pass"] and st["summary_ok"]
            print("[tlstest] resumen de prueba: %s" % (
                "ENVIADO" if st["summary_ok"] else "NO SALIÓ (%s)" % (t.get("error") or "-")))
        st["idf_ok"] = _idf_ok(st)
        st["live_pct"] = st["ok"] * 100 // st["done"] if st["done"] else None
        st["criterion"] = ("%s, margen vivo de Python >= %d B"
                           " (aparte, idf_ok: ESP-IDF >= %d B, bloque >= %d B, antes del"
                           " handshake >= %d B y bloque >= %d B)" % (
                               "OK + gate = %d, 0 fallos reales" % n if gate else
                               "%d/%d OK" % (n, n),
                               TLS_HEADROOM_MIN, TLS_IDF_MIN, TLS_BIG_MIN,
                               config.SYNC_LIVE_PRE_HS_MIN, config.SYNC_LIVE_PRE_HS_BIG_MIN))
        _save()
        print("[tlstest] FIN " + json.dumps(st))
        log.info("tls", "tlstest %s%s: %d/%d OK, gate %d, reintentos OK %d, fallos en %s, antes"
                 " del handshake %s B (bloque %s B), margen vivo %s B, creció %d, %s%s",
                 st["mode"] or route, " gate" if gate else "", st["ok"], n, st["gated"],
                 st["retried"], st["fail_at"] or "-", st["idf_pre_hs_min"],
                 st["idf_pre_hs_big_min"], st["gc_headroom_min"], st["gc_grew"],
                 "PASA" if st["pass"] else "NO PASA",
                 (" — " + st["abort"]) if st["abort"] else "")
        running = False
        state = None                     # el resultado queda en /tlstest.json
        from core.lazy import unload

        for m in ("sync.tlstest", "sync.live", "sync.post", "sync.tg", "alerts.outbox",
                  "sync.conn", "sync.payload",
                  "sync.httpresp",
                  "sync.tlsctx", "sync.memwatch", "sync.quiet"):
            unload(m)
