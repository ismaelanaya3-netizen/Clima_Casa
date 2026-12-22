# runner.py — MODO ENVÍO: un arranque aparte, sin BLE ni web, para HTTPS.
#
# Lo llama main.py cuando la RTC trae sync=1 (y ya la borró: pase lo que pase,
# el siguiente arranque es normal). Código síncrono y con lo mínimo importado
# (WiFi, almacenamiento de lectura, ssl) para que el montón de Python se quede
# en sus 56 KB iniciales y ESP-IDF tenga sitio para TLS.
#
# Garantías:
#   - WDT de config.SYNC_MAX_S que NUNCA se alimenta: es el tope total. Si se
#     excede, la tarjeta se reinicia en modo normal y los datos siguen en la
#     cola de flash (registros con ts > cursor) para el ciclo siguiente.
#   - Antes de cada paso riesgoso se escribe risk=<paso> en la RTC: si hay un
#     cuelgue, el arranque normal lo informa como "hard@sync:tls:<host>".
#   - Termina SIEMPRE con machine.reset() y why=sync_ok/sync_fail/sync_err.
#
# Fase 3 (config.SYNC_DRY_RUN = True): no envía datos. Conecta por TLS a cada
# host de config.SYNC_TEST_HOSTS (HEAD /), mide la memoria antes de cada
# handshake y cuenta los registros pendientes. El resultado queda en
# /sync_last.json y el arranque normal lo resume por serial y en /api/status.
# Con SYNC_DRY_RUN = False (0.7.3) manda un lote a Apps Script con sync/post.py
# (el mismo protocolo que el envío en vivo) y mueve el cursor; es también el
# respaldo del envío en vivo (sr=live_fallback).
# Telegram (0.8.0; desde 0.8.1 SOLO aquí, nunca en vivo): la cola de
# alerts/outbox sale tras Apps Script con el mismo contexto, o sola con
# SYNC_DRY_RUN, en el envío urgente (sr=urgent) y en el resumen de prueba de
# tlstest --summary (sr=tgtest), solo si quedan config.TG_MIN_LEFT_S del tope.
import gc
import time

import machine

import config
from core import timeutil
from system import rtcstate

try:
    import esp32
except ImportError:
    esp32 = None

_t0 = time.ticks_ms()
_dns_down = False


def _elapsed():
    return time.ticks_diff(time.ticks_ms(), _t0)


def _say(fmt, *args):
    print("[sync] " + (fmt % args if args else fmt))


def _mem():
    gc.collect()
    free = big = low = 0
    if esp32 is not None:
        for _t, f, b, m in esp32.idf_heap_info(esp32.HEAP_DATA):
            free += f
            low += m
            if b > big:
                big = b
    return {"idf_free": free, "idf_largest": big, "idf_min_free": low,
            "gc_alloc": gc.mem_alloc()}


def _wifi():
    import network

    import secrets

    w = network.WLAN(network.STA_IF)
    w.active(True)
    if not w.isconnected():
        w.connect(secrets.WIFI_SSID, secrets.WIFI_PASS)
    t = time.ticks_ms()
    while not w.isconnected():
        if time.ticks_diff(time.ticks_ms(), t) > config.SYNC_WIFI_TIMEOUT_S * 1000:
            raise OSError("WiFi sin conexión tras %d s" % config.SYNC_WIFI_TIMEOUT_S)
        time.sleep_ms(100)
    return w


def _net(w):
    """IP, puerta de enlace y servidor DNS que dio el DHCP (al resultado y al serial)."""
    try:
        ip, _mask, gw, dns = w.ifconfig()
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:40]}
    if dns in ("0.0.0.0", "", None):
        _say("⚠ el DHCP no dio servidor DNS (%s)", dns)
    return {"ip": ip, "gw": gw, "dns": dns}


def resolve(host):
    """getaddrinfo con reintentos. OSError(-202) = EAI_FAIL de lwIP: falló el DNS
    (servidor que no responde, sin DNS en el DHCP, tiempo agotado). → (addr, intentos)."""
    import socket

    global _dns_down
    # Si un host ya agotó los reintentos, los demás prueban una vez: cada intento
    # fallido puede tardar varios s y el WDT del modo envío (SYNC_MAX_S) no espera.
    n = 1 if _dns_down else config.SYNC_DNS_TRIES
    for i in range(n):
        try:
            return socket.getaddrinfo(host, 443, 0, socket.SOCK_STREAM)[0][-1], i + 1
        except OSError as e:
            _say("DNS %s intento %d/%d: %r", host, i + 1, n, e)
            if i + 1 == n:
                _dns_down = True
                raise OSError("dns: %r tras %d intentos" % (e, n)) from None
            time.sleep_ms(config.SYNC_DNS_RETRY_MS)


def _ensure_time():
    """Con hora válida no hace nada (la RTC la conserva tras machine.reset())."""
    if timeutil.now_unix():
        return True
    import ntptime

    ntptime.timeout = config.NTP_TIMEOUT_S
    for host in config.NTP_HOSTS:
        ntptime.host = host
        try:
            ntptime.settime()
            if timeutil.now_unix():
                return True
        except Exception:  # noqa: BLE001
            pass
    return False


def tls_head(host, ca, verify):
    """HEAD / por HTTPS. → dict con resultado y memoria antes del handshake."""
    import socket

    from sync import tlsctx

    r = {"host": host, "verify": verify}
    s = None
    try:
        addr, r["dns_tries"] = resolve(host)
        r.update(_mem())             # memoria justo antes del handshake
        t = time.ticks_ms()
        s = socket.socket()
        s.settimeout(config.SYNC_TLS_TIMEOUT_S)
        s.connect(addr)
        s = tlsctx.wrap(s, host, ca, verify)
        s.write(b"HEAD / HTTP/1.0\r\nHost: " + host.encode() + b"\r\nConnection: close\r\n\r\n")
        line = (s.read(48) or b"").split(b"\r\n", 1)[0].decode()
        r["ms"] = time.ticks_diff(time.ticks_ms(), t)
        r["ok"] = line.startswith("HTTP/")
        r["detail"] = line
    except Exception as e:  # noqa: BLE001 — OSError(12) sin memoria, ValueError de verificación…
        r["ok"] = False
        r["detail"] = repr(e)[:100]
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
    r["idf_min_after"] = _mem()["idf_min_free"]
    return r


def _store():
    from storage.store import Store

    n_ble = sum(1 for c in config.CHANNELS if c[2] == "ble")
    return Store(config.STORE_DIR, n_ble, len(config.CHANNELS) - n_ble, config.STORE_DAYS,
                 config.STORE_MIN_FREE_KB)


def _pending():
    st = _store()
    cur = st.cursor()
    return cur, st.count_after(cur)


def _tg_until():
    """ticks_ms límite para EMPEZAR un mensaje de Telegram."""
    return time.ticks_add(_t0, (config.SYNC_MAX_S - config.TG_MIN_LEFT_S) * 1000)


def post_batch(budget_ms, tg_only=False, tg=True):
    """Envío real (SYNC_DRY_RUN = False): un lote a Apps Script con sync/post.py,
    y la cola de Telegram detrás. tg_only: solo Telegram (urgente o en seco)."""
    import asyncio

    from sync import post

    r = {"host": "telegram" if tg_only else "apps_script"}
    left = (budget_ms - _elapsed()) // 1000
    if left < 5:
        r.update(ok=False, detail="sin tiempo")
        return r
    r.update(_mem())
    try:
        p = asyncio.run(asyncio.wait_for(post.send(_store(), False, tg=tg, tg_only=tg_only,
                                                   tg_until=_tg_until()), left))
    except Exception as e:  # noqa: BLE001 — timeout
        p = {"ok": False, "error": repr(e)[:80]}
    r["ok"] = bool(p.get("ok"))
    r["ms"] = p.get("ms")
    t = p.get("tg") or {}
    r["detail"] = p.get("error") or ("%s filas, %s B" % (p.get("rows"), p.get("bytes")) + (
        "; Telegram %s enviados, %s en cola%s" % (t.get("sent"), t.get("left"),
                                                  " (%s)" % t["error"] if t.get("error") else "")
        if t else ""))
    r["post"] = p
    r["idf_min_after"] = _mem()["idf_min_free"]
    return r


def _render():
    """0.8.2: arma aquí (sin BLE ni web) el texto de lo que el modo normal dejó en
    la cola como registro mínimo: resúmenes, alertas, prueba (alerts/render.py)."""
    t = time.ticks_ms()
    try:
        from alerts import render

        n, err = render.run(_store(), now=timeutil.now_unix() or None)
    except Exception as e:  # noqa: BLE001
        n, err = 0, repr(e)[:80]
    finally:
        from core.lazy import unload

        for m in ("alerts.render", "alerts.summary", "alerts.engine", "core.settings",
                  "core.channels", "core.aggregate"):
            unload(m)
        gc.collect()
    r = {"n": n, "ms": time.ticks_diff(time.ticks_ms(), t), "error": err}
    _say("Telegram: %d mensajes armados en %d ms%s", n, r["ms"], (" — " + err) if err else "")
    return r


def _save(res):
    try:
        import json

        with open("/sync_last.json", "w") as f:
            json.dump(res, f)
    except Exception as e:  # noqa: BLE001
        _say("no se pudo guardar el resultado: %r", e)


def run():
    machine.WDT(timeout=config.SYNC_MAX_S * 1000)    # tope total: no se alimenta
    st = rtcstate.read()
    res = {"reason": st.get("sr", "?"), "dry": config.SYNC_DRY_RUN,
           "verify": config.SYNC_TLS_VERIFY, "steps": [], "mem": {}}
    why = "sync_err"
    _say("modo envío (%s): tope %d s, sin BLE ni web", res["reason"], config.SYNC_MAX_S)
    try:
        res["mem"]["boot"] = _mem()
        rtcstate.update(risk="sync:wifi")
        res["net"] = _net(_wifi())
        res["mem"]["wifi"] = _mem()
        _say("WiFi en %d ms (%s, DNS %s) | idf %d, bloque %d", _elapsed(),
             res["net"].get("ip"), res["net"].get("dns"), res["mem"]["wifi"]["idf_free"],
             res["mem"]["wifi"]["idf_largest"])
        rtcstate.update(risk="sync:ntp")
        res["time_ok"] = _ensure_time()
        res["ts"] = timeutil.now_unix() or None
        rtcstate.update(risk="sync:flash")
        res["cursor"], res["pending"] = _pending()
        _say("pendientes: %d registros", res["pending"])
        budget = (config.SYNC_MAX_S - config.SYNC_TLS_TIMEOUT_S - 5) * 1000
        test = res["reason"] == "tgtest"         # resumen de prueba (tlstest --summary)
        urgent = test or res["reason"] == "urgent"
        from sync import tg

        tg_any = tg.wanted(("p",), True) if test else tg.wanted(("a", "b", "r"))
        tg = None
        if tg_any:
            rtcstate.update(risk="sync:render")
            res["render"] = _render()
        hosts = config.SYNC_TEST_HOSTS if config.SYNC_DRY_RUN and not urgent else ()
        if urgent or config.SYNC_DRY_RUN:
            if tg_any:
                hosts = ()                 # en seco: Telegram en vez de las pruebas HEAD
                rtcstate.update(risk="sync:tg")
                r = post_batch((config.SYNC_MAX_S - 5) * 1000, tg_only=True,
                               tg="test" if test else True)
                res["steps"].append(r)
                _say("Telegram %s | %s", "OK" if r["ok"] else "FALLÓ", r["detail"][:60])
            elif urgent:
                _say("Telegram: nada en la cola")
        elif not config.SYNC_DRY_RUN:
            rtcstate.update(risk="sync:post")
            r = post_batch((config.SYNC_MAX_S - 5) * 1000)
            res["steps"].append(r)
            _say("Apps Script %s en %s ms | %s", "OK" if r["ok"] else "FALLÓ", r.get("ms"),
                 r["detail"][:60])
        for host, ca in hosts:
            if _elapsed() > budget:
                res["steps"].append({"host": host, "ok": False, "detail": "sin tiempo"})
                continue
            if config.SYNC_TLS_VERIFY and not res["time_ok"]:
                # sin hora no se puede validar la vigencia del certificado: no
                # se desactiva la verificación en silencio
                res["steps"].append({"host": host, "ok": False, "detail": "sin hora válida"})
                continue
            rtcstate.update(risk="sync:tls:" + host)
            r = tls_head(host, ca, config.SYNC_TLS_VERIFY)
            res["steps"].append(r)
            _say("%s %s en %s ms | idf %s, bloque %s, mín después %s | %s", host,
                 "OK" if r["ok"] else "FALLÓ", r.get("ms"), r.get("idf_free"),
                 r.get("idf_largest"), r.get("idf_min_after"), r["detail"][:48])
        why = "sync_ok" if all(s.get("ok") for s in res["steps"]) else "sync_fail"
    except Exception as e:  # noqa: BLE001
        res["error"] = repr(e)[:100]
        _say("error: %s", res["error"])
    res["elapsed_ms"] = _elapsed()
    _save(res)
    _say("fin (%s) en %d ms; reinicio en modo normal", why, res["elapsed_ms"])
    rtcstate.update(why=why, risk=None, sr=None)
    time.sleep_ms(100)
    machine.reset()
