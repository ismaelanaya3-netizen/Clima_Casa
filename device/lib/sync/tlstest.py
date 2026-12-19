# tlstest.py — Prueba de TLS EN VIVO, sin reiniciar (decide el commit C: envío
# sin el reinicio horario). Con la app completa corriendo (WiFi, BLE, web y, a
# propósito, el dashboard abierto pidiendo datos) hace N conexiones HTTPS
# (HEAD /) con asyncio.open_connection(ssl=SSLContext): el handshake no bloquea
# el bucle. sync/memwatch.py muestrea ESP-IDF cada 20 ms y el montón de Python
# VIVO cada ~100 ms (recolectando): el peor momento es el caso real.
#
# Cada intento corre como el envío en vivo (sync/quiet.py: web en 503, BLE en
# pausa, gc.collect() antes) y se mide por fases, recolectando entre fases:
# contexto + CA, conexión + handshake, respuesta.
# Criterio (0.7.3): N/N sin OSError(12); en el peor momento ESP-IDF libre ≥
# TLS_IDF_MIN y bloque mayor ≥ TLS_BIG_MIN; margen VIVO de Python
# (gc_headroom_min = capacidad − pico vivo) ≥ TLS_HEADROOM_MIN; y el montón sin
# crecer (health.growths igual). gc_free_min (la métrica de 0.7.1–0.7.2, que
# contaba basura) se sigue informando solo para comparar.
# Se lanza con `tools/deploy.py tlstest` (orden por la UART).
# Resultado: serial ([tlstest] …, al final "[tlstest] FIN {json}"),
# /api/status → "tlstest" y /tlstest.json (se reescribe tras cada intento: si
# la tarjeta se cae a mitad, queda hasta dónde llegó; risk=tlstest:<i> en la RTC).
# Al terminar el módulo (y sync.tlsctx, sync.memwatch) se descarga: /api/status
# lee el archivo.
import asyncio
import gc
import json
import time

import config
from sync import tlsctx
from system import health, log, wifi

PATH = "/tlstest.json"
N = 20
TLS_IDF_MIN = 16384
TLS_BIG_MIN = 6144      # el registro TLS más grande del handshake
TLS_HEADROOM_MIN = 8192  # margen VIVO del montón de Python (0.7.3)
PORT = 443
running = False
state = None


async def _one(host, ctx, w):
    r = s = None
    try:
        w.phase(1)                       # conexión + handshake
        r, s = await asyncio.open_connection(host, PORT, ssl=ctx or True, server_hostname=host)
        s.write(b"HEAD / HTTP/1.0\r\nHost: " + host.encode() + b"\r\nConnection: close\r\n\r\n")
        await s.drain()                  # aquí corre el handshake (no bloquea)
        w.phase(2)                       # respuesta
        line = await r.readline()
        return line.split(b"\r\n", 1)[0].decode()[:40]
    finally:
        if s is not None:
            try:
                s.close()
                await s.wait_closed()
            except Exception:  # noqa: BLE001
                pass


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
    if err.startswith("OSError(12,") or err.startswith("OSError(12)"):
        return "ENOMEM"                  # sin memoria de ESP-IDF: el dato que decide
    if err.startswith("OSError("):
        return err[:16]                  # con errno (p. ej. 113 sin ruta, 104 reset)
    return err.split("(")[0][:24]


def _merge(st, m):
    """Acumula en el estado los mínimos/máximos de un intento (memwatch.result())."""
    for k in ("idf_free_min", "idf_largest_min", "gc_free_min", "gc_headroom_min"):
        st[k] = min(st[k], m[k])
    for k in ("gc_alloc_max", "gc_live_max"):
        st[k] = max(st[k], m[k])
    st["gc_cap"] = m["gc_cap"]
    for k in ("phase_gc", "phase_idf"):
        st[k + "_max"] = [max(a, b) for a, b in zip(st[k + "_max"], m[k])]


async def run(n=N):
    global running, state
    if running:
        return
    from sync import memwatch, quiet, trigger
    from web import server

    if trigger.live_busy:
        log.warn("tls", "tlstest: hay un envío en vivo en curso; se omite")
        return
    running = True
    paused = trigger.paused
    trigger.paused = True                # que el envío horario no corra a mitad
    hosts = config.SYNC_TEST_HOSTS
    verify = config.SYNC_TLS_VERIFY
    gc.collect()
    f0, b0, _ = health.idf()
    cap0 = memwatch.cap()
    big = 1 << 30
    state = {"running": True, "n": n, "done": 0, "ok": 0, "errors": {}, "verify": verify,
             "idf_free_before": f0, "idf_largest_before": b0, "gc_free_before": gc.mem_free(),
             "gc_cap": cap0, "gc_live_before": gc.mem_alloc(),
             "idf_free_min": f0, "idf_largest_min": b0, "gc_free_min": big,
             "gc_alloc_max": 0, "gc_live_max": 0, "gc_headroom_min": big,
             "phase_gc_max": [0, 0, 0], "phase_idf_max": [0, 0, 0],
             "phases": list(memwatch.PHASES),
             "ms_max": 0, "ms_sum": 0, "http_served": 0, "http_held": 0, "growths": 0,
             "quiet": {"web_503": config.TLS_WEB_HOLD, "ble_pause": config.TLS_PAUSE_BLE},
             "try": []}
    served0, held0, grow0 = server.served, server.held, health.growths
    log.info("tls", "tlstest: %d conexiones (verify=%s), ESP-IDF libre %d B, bloque %d B,"
             " montón %d B", n, verify, f0, b0, cap0)
    try:
        if not wifi.connected():
            state["abort"] = "sin WiFi"
            return
        for i in range(n):
            host, ca = hosts[i % len(hosts)]
            health.risk("tlstest:%d" % i)
            t = time.ticks_ms()
            err = None
            line = ""
            if verify:
                tlsctx.ca(ca)            # fuera de la medición: el PEM ya está en RAM
            await quiet.begin()          # como el envío en vivo
            w = memwatch.Watch()
            w.start()
            try:
                w.phase(0)               # contexto + CA
                ctx = tlsctx.get(ca, verify)
                line = await asyncio.wait_for(_one(host, ctx, w), config.SYNC_TLS_TIMEOUT_S)
                if not line.startswith("HTTP/"):
                    err = "respuesta: " + line
            except asyncio.TimeoutError:
                err = "timeout"
            except Exception as e:  # noqa: BLE001 — OSError(12) = sin memoria de ESP-IDF
                err = repr(e)[:60]
            finally:
                await w.stop()
                quiet.end()
            ms = time.ticks_diff(time.ticks_ms(), t)
            ctx = None
            tlsctx.drop()                # un contexto por intento, como un envío
            m = w.result()
            w = None
            gc.collect()
            health.watch()
            st = state
            st["done"] = i + 1
            if err is None:
                st["ok"] += 1
            else:
                k = _kind(err)
                st["errors"][k] = st["errors"].get(k, 0) + 1
            st["ms_max"] = max(st["ms_max"], ms)
            st["ms_sum"] += ms
            _merge(st, m)
            st["http_served"] = server.served - served0
            st["http_held"] = server.held - held0
            st["growths"] = health.growths - grow0
            st["try"].append([host[:12], ms, m["idf_free_min"], m["idf_largest_min"],
                              m["gc_headroom_min"], m["phase_gc"], err])
            if len(st["try"]) > 6:         # el detalle completo va por el serial
                st["try"].pop(0)
            pg, pi = m["phase_gc"], m["phase_idf"]
            print("[tlstest] %d/%d %s %s %d ms idf_min=%d big_min=%d | gc cap=%d vivo_max=%d"
                  " margen=%d asign_max=%d (viejo gc_min=%d) | fases gc=%d/%d/%d idf=%d/%d/%d"
                  " web=%d" % (i + 1, n, host, "OK" if err is None else err, ms,
                               m["idf_free_min"], m["idf_largest_min"], m["gc_cap"],
                               m["gc_live_max"], m["gc_headroom_min"], m["gc_alloc_max"],
                               m["gc_free_min"], pg[0], pg[1], pg[2], pi[0], pi[1], pi[2],
                               st["http_served"]))
            _save()
            health.feed()
            await asyncio.sleep(1)
    finally:
        health.risk(None)
        trigger.paused = paused
        st = state
        st["running"] = False
        st["ms_avg"] = st["ms_sum"] // st["done"] if st["done"] else None
        if not st["done"]:
            st["gc_free_min"] = st["gc_headroom_min"] = None
        st["pass"] = (st["done"] == n and st["ok"] == n
                      and st["idf_free_min"] >= TLS_IDF_MIN
                      and st["idf_largest_min"] >= TLS_BIG_MIN
                      and st["gc_headroom_min"] is not None
                      and st["gc_headroom_min"] >= TLS_HEADROOM_MIN and st["growths"] == 0)
        st["criterion"] = ("%d/%d OK, ESP-IDF libre >= %d B, bloque >= %d B, margen vivo de"
                           " Python >= %d B, sin crecer" % (n, n, TLS_IDF_MIN, TLS_BIG_MIN,
                                                             TLS_HEADROOM_MIN))
        _save()
        print("[tlstest] FIN " + json.dumps(st))
        log.info("tls", "tlstest: %d/%d OK, ESP-IDF mín %d B (bloque mín %d B), margen vivo"
                 " %s B, %s", st["ok"], n, st["idf_free_min"], st["idf_largest_min"],
                 st["gc_headroom_min"], "PASA" if st["pass"] else "NO PASA")
        running = False
        state = None                     # el resultado queda en /tlstest.json
        from core.lazy import unload

        tlsctx.drop()
        unload("sync.tlstest")           # ~4 KB de código: solo vive durante la prueba
        unload("sync.tlsctx")
        unload("sync.memwatch")
        unload("sync.quiet")
