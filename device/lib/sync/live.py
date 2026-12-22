# live.py — ENVÍO EN VIVO (commit C, 0.7.3): config.SYNC_MODE = "live".
#
# En vez de reiniciar en modo envío, el envío horario corre como una tarea más
# del bucle, con BLE, web y registro funcionando:
#   - sync/post.py hace el POST a Apps Script por partes y sigue la redirección
#     con un solo SSLContext; la respuesta va a un bytearray fijo (readinto);
#   - sync/quiet.py durante cada handshake (web 503 + Retry-After, BLE en pausa);
#   - sync/memwatch.py mide todo el envío: ESP-IDF mínimo, bloque mínimo y el
#     margen VIVO del montón de Python (gc_headroom_min).
# Respaldo: tras config.SYNC_LIVE_FAILS_MAX fallos SEGUIDOS se reinicia en modo
# envío (trigger._go("live_fallback")): el reinicio limpia la memoria y el
# contador (vive en RAM), así que el envío siguiente vuelve a intentar en vivo.
# Gate (post.py; 0.7.4, 0.7.5): si justo antes de un handshake ESP-IDF libre <
# config.SYNC_LIVE_PRE_HS_MIN, el bloque mayor < SYNC_LIVE_PRE_HS_BIG_MIN o el
# montón de Python ya creció, el envío NO se intenta: la misma ventana sale por
# el modo por reinicio (sr=live_gate), sin contar como fallo ni perder datos.
# Log: "gate: memoria insuficiente → reinicio".
# Diagnóstico (0.7.6, sync/conn.py): un fallo dice en qué paso (dns, socket,
# connect, wrap, handshake, send, response), con ESP-IDF, bloque, sockets web y
# TIME_WAIT estimados (res["fail"]); un salto que falla por memoria antes de
# mandar HTTP se reintenta una vez (res["retries"]) y, si sale, no es un fallo.
# Resultado: /sync_live.json y /api/status → sync.live (también tras reiniciar).
# El módulo (y post, quiet, tlsctx, memwatch) se descarga al terminar cada envío.
import asyncio
import json
import time

import config
from core import timeutil
from system import health, log

PATH = "/sync_live.json"


def _save(res):
    try:
        with open(PATH, "w") as f:
            json.dump(res, f)
    except OSError:
        pass


def load():
    try:
        with open(PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def ca_line(i):
    """Diagnóstico de la carga de la CA (0.7.8, paso ca; = tools/devtests.ca_line)."""
    return ("paso ca: fallo al cargar %s, certificado %s de %s (%s B): %s | archivo %s B, stat %s B,"
            " BEGIN %s, PEM %s | %s s desde el arranque, contexto n.º %s%s, %s handshakes"
            " antes | ESP-IDF %s B, bloque %s B, gc libre %s B" % (
                i["file"], i["cert"], i["certs"], i["cert_len"], i["err"], i["size"],
                i["stat"], i["begin"], "completo" if i["pem_ok"] else "INCOMPLETO",
                i["up_s"], i["ctx_n"], " (el primero)" if i["first"] else "", i["hs_n"],
                i["idf"], i["big"], i["gc_free"]))


async def _send(store, res, gate=True, dry=None, route=None, tg=True, tg_only=False):
    """El camino del envío en vivo, medido. tlstest lo llama igual (gate=False,
    dry=True): misma secuencia de imports, contexto, búfer, quiet y saltos."""
    from sync import memwatch, post, quiet

    w = memwatch.Watch()
    w.start()
    try:
        if store is None:
            raise ValueError("sin almacenamiento")
        res.update(await asyncio.wait_for(
            post.send(store, config.SYNC_DRY_RUN if dry is None else dry, quiet, w, gate=gate,
                      route=route, tg=tg, tg_only=tg_only),
            config.SYNC_LIVE_TIMEOUT_S))
    except asyncio.TimeoutError:
        res["ok"], res["error"] = False, "timeout %d s" % config.SYNC_LIVE_TIMEOUT_S
    except Exception as e:  # noqa: BLE001
        res["ok"], res["error"] = False, repr(e)[:80]
    finally:
        await w.stop()
        quiet.end()                      # por si un timeout cortó a mitad de handshake
        from sync import tlsctx

        tlsctx.drop()                    # el contexto se libera al terminar el envío
    m = w.result()
    res.update(m)
    res["idf_min"] = m["idf_free_min"]
    res["idf_pre_hs"] = m["idf_pre_hs_min"]


async def run(reason, agg=None, store=None):
    """Un envío en vivo. agg: el agregador (su ventana va a la RTC si toca el
    respaldo por reinicio). store: storage.store.Store (None = el de web.api)."""
    from sync import trigger

    if trigger.live_busy:
        return
    trigger.live_busy = True
    t = time.ticks_ms()
    g0 = health.growths
    res = {"reason": reason, "ts": timeutil.now_unix() or None, "dry": config.SYNC_DRY_RUN,
           "ok": False}
    fallback = False
    try:
        if store is None:
            from web import api

            store = api.store
        health.risk("sync:live")
        await _send(store, res, tg_only=reason == "urgent")   # urgente: solo Telegram
    finally:
        health.risk(None)
        from sync import tlsctx

        tlsctx.drop()
        health.watch()
        res["growths"] = health.growths - g0
        res["ms"] = time.ticks_diff(time.ticks_ms(), t)
        gated = bool(res.get("aborted"))
        res["gated"] = gated
        # gate (memoria insuficiente antes del handshake): NO es un fallo; la misma
        # ventana sale por el modo por reinicio y no cuenta para SYNC_LIVE_FAILS_MAX
        if not gated:
            trigger.live_fails = 0 if res.get("ok") else trigger.live_fails + 1
        res["fails"] = trigger.live_fails
        fallback = gated or (not res.get("ok")
                             and trigger.live_fails >= config.SYNC_LIVE_FAILS_MAX)
        res["fallback"] = fallback
        trigger.live_last = res
        trigger.live_busy = False
        _save(res)
        what = "GATE" if gated else ("OK" if res.get("ok") else
                                     ("FALLÓ (memoria)" if res.get("mem") else "FALLÓ"))
        print("[sync] en vivo (%s) %s: %d filas, %d B en %d ms, reintentos %d | idf_pre_hs %s,"
              " idf_min %d, bloque %d, margen vivo %d (cap %d, vivo máx %d), creció %s%s" % (
                  reason, what, res.get("rows") or 0, res.get("bytes") or 0, res["ms"],
                  len(res.get("retries") or ()),
                  res.get("idf_pre_hs"), res.get("idf_min") or 0,
                  res.get("idf_largest_min") or 0, res.get("gc_headroom_min") or 0,
                  res.get("gc_cap") or 0, res.get("gc_live_max") or 0, res.get("gc_grew"),
                  (" — " + (res.get("error") or res.get("aborted")))
                  if res.get("error") or gated else ""))
        ca = res.get("ca_fail")
        if ca:                           # 0.7.8: aunque el reintento haya salido
            log.warn("sync", "en vivo: %s%s", "reintento OK tras " if res.get("ok") else "",
                     ca_line(ca))
        f = res.get("fail")
        if f:
            log.warn("sync", "en vivo: falló en %s de %s (salto %d): %s; ESP-IDF %d B, bloque %d"
                     " B (antes %s B), web abiertos %s, TIME_WAIT ~%s", f["step"], f["host"],
                     f["hop"], f["err"], f["idf"], f["big"], f["big_pre"], f["web_open"],
                     f["web_tw"])
        if gated:
            log.info("sync", "gate: memoria insuficiente → reinicio (%s)", res["aborted"])
        else:
            (log.info if res.get("ok") else log.warn)(
                "sync", "envío en vivo %s (%s): %s filas, %s B, %d ms, margen vivo %s B%s",
                "OK" if res.get("ok") else "falló", reason, res.get("rows"), res.get("bytes"),
                res["ms"], res.get("gc_headroom_min"),
                (" — " + res["error"]) if res.get("error") else "")
        t = res.get("tg")
        if t:
            (log.info if not t.get("error") else log.warn)(
                "sync", "Telegram: %d enviados, %d en cola%s", t.get("sent") or 0,
                t.get("left") or 0, (" — " + t["error"]) if t.get("error") else "")
        from core.lazy import unload

        for m in ("sync.post", "sync.tg", "alerts.outbox", "sync.conn", "sync.payload", "sync.httpresp", "sync.quiet",
                  "sync.tlsctx",
                  "sync.memwatch", "sync.live"):
            unload(m)
    if fallback:
        # la ventana en curso del agregador va a la RTC y el cursor no se movió:
        # el modo por reinicio manda lo mismo, sin perder datos
        if not res.get("gated"):
            log.warn("sync", "%d envíos en vivo fallidos seguidos: respaldo por reinicio",
                     trigger.live_fails)
        trigger._go("live_gate" if res.get("gated") else "live_fallback",
                    ag=agg.dump() if agg is not None else None)
