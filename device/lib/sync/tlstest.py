# tlstest.py — Prueba de TLS EN VIVO, sin reiniciar (decide el commit C: envío
# sin el reinicio horario). Con la app completa corriendo (WiFi, BLE, web y, a
# propósito, el dashboard abierto pidiendo datos) hace N conexiones HTTPS
# (HEAD /) con asyncio.open_connection(ssl=SSLContext): el handshake no bloquea
# el bucle. Una tarea muestrea cada 20 ms el ESP-IDF libre y el bloque mayor:
# el mínimo durante los handshakes es el peor caso real.
#
# Desde 0.7.1 cada intento corre como el envío en vivo (sync/quiet.py: web en 503,
# BLE en pausa, gc.collect() antes). Criterio: N/N sin OSError(12); en el peor
# momento ESP-IDF libre ≥ TLS_IDF_MIN y bloque mayor ≥ TLS_BIG_MIN; libre REAL del
# montón (gc.mem_free() menos el bloque de ESP-IDF que la 1.23 suma) ≥ TLS_GC_MIN;
# y el montón sin crecer (health.growths igual).
# Se lanza con `tools/deploy.py tlstest` (orden por la UART).
# Resultado: serial ([tlstest] …, al final "[tlstest] FIN {json}"),
# /api/status → "tlstest" y /tlstest.json (se reescribe tras cada intento: si
# la tarjeta se cae a mitad, queda hasta dónde llegó; risk=tlstest:<i> en la RTC).
# Al terminar el módulo (y sync.tlsctx) se descarga: /api/status lee el archivo.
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
TLS_BIG_MIN = 6144      # el registro TLS más grande del handshake (búfer dinámico)
TLS_GC_MIN = 8192
PORT = 443
running = False
state = None


def _low(acc):
    f, big, _ = health.idf()
    if f < acc[0]:
        acc[0] = f
    if big < acc[1]:
        acc[1] = big
    g = gc.mem_free() - big           # libre real: la 1.23 suma el bloque de ESP-IDF
    if g < acc[2]:
        acc[2] = g


async def _sampler(acc, stop):
    while not stop[0]:
        _low(acc)
        await asyncio.sleep_ms(20)


async def _one(host, ctx):
    r = w = None
    try:
        r, w = await asyncio.open_connection(host, PORT, ssl=ctx or True, server_hostname=host)
        w.write(b"HEAD / HTTP/1.0\r\nHost: " + host.encode() + b"\r\nConnection: close\r\n\r\n")
        await w.drain()                  # aquí corre el handshake (no bloquea)
        line = await r.readline()
        return line.split(b"\r\n", 1)[0].decode()[:40]
    finally:
        if w is not None:
            try:
                w.close()
                await w.wait_closed()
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


async def run(n=N):
    global running, state
    if running:
        return
    running = True
    from sync import quiet, trigger
    from web import server

    paused = trigger.paused
    trigger.paused = True                # que el envío horario no reinicie a mitad
    hosts = config.SYNC_TEST_HOSTS
    verify = config.SYNC_TLS_VERIFY
    gc.collect()
    f0, b0, _ = health.idf()
    state = {"running": True, "n": n, "done": 0, "ok": 0, "errors": {}, "verify": verify,
             "idf_free_before": f0, "idf_largest_before": b0, "gc_free_before": gc.mem_free(),
             "idf_free_min": f0, "idf_largest_min": b0, "gc_free_min": gc.mem_free(),
             "ms_max": 0, "ms_sum": 0, "http_served": 0, "http_held": 0, "growths": 0,
             "quiet": {"web_503": config.TLS_WEB_HOLD, "ble_pause": config.TLS_PAUSE_BLE},
             "try": []}
    served0, held0, grow0 = server.served, server.held, health.growths
    log.info("tls", "tlstest: %d conexiones (verify=%s), ESP-IDF libre %d B, bloque %d B",
             n, verify, f0, b0)
    try:
        if not wifi.connected():
            state["abort"] = "sin WiFi"
            return
        for i in range(n):
            host, ca = hosts[i % len(hosts)]
            health.risk("tlstest:%d" % i)
            acc = [1 << 30, 1 << 30, 1 << 30]
            stop = [False]
            t = time.ticks_ms()
            err = None
            line = ""
            if verify:
                tlsctx.ca(ca)            # fuera de la medición: el PEM ya está en RAM
            await quiet.begin()          # como el envío en vivo
            sam = asyncio.create_task(_sampler(acc, stop))
            try:
                ctx = tlsctx.context(ca, verify)
                line = await asyncio.wait_for(_one(host, ctx), config.SYNC_TLS_TIMEOUT_S)
                if not line.startswith("HTTP/"):
                    err = "respuesta: " + line
            except asyncio.TimeoutError:
                err = "timeout"
            except Exception as e:  # noqa: BLE001 — OSError(12) = sin memoria de ESP-IDF
                err = repr(e)[:60]
            finally:
                quiet.end()
            stop[0] = True
            await sam
            ms = time.ticks_diff(time.ticks_ms(), t)
            ctx = None
            gc.collect()
            health.watch()
            st = state
            st["done"] = i + 1
            if err is None:
                st["ok"] += 1
            else:
                # (sin startswith con tupla: no existe en MicroPython < 1.25)
                if err.startswith("OSError(12,") or err.startswith("OSError(12)"):
                    k = "ENOMEM"             # sin memoria de ESP-IDF: el dato que decide
                elif err.startswith("OSError("):
                    k = err[:16]             # con errno (p. ej. 113 sin ruta, 104 reset)
                else:
                    k = err.split("(")[0][:24]
                st["errors"][k] = st["errors"].get(k, 0) + 1
            st["ms_max"] = max(st["ms_max"], ms)
            st["ms_sum"] += ms
            st["idf_free_min"] = min(st["idf_free_min"], acc[0])
            st["idf_largest_min"] = min(st["idf_largest_min"], acc[1])
            st["gc_free_min"] = min(st["gc_free_min"], acc[2])
            st["http_served"] = server.served - served0
            st["http_held"] = server.held - held0
            st["growths"] = health.growths - grow0
            st["try"].append([host[:12], ms, acc[0], acc[1], err])
            if len(st["try"]) > 6:         # el detalle completo va por el serial
                st["try"].pop(0)
            print("[tlstest] %d/%d %s %s %d ms idf_min=%d big_min=%d gc_min=%d web=%d" % (
                i + 1, n, host, "OK" if err is None else err, ms, acc[0], acc[1], acc[2],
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
        st["pass"] = (st["done"] == n and st["ok"] == n
                      and st["idf_free_min"] >= TLS_IDF_MIN
                      and st["idf_largest_min"] >= TLS_BIG_MIN
                      and st["gc_free_min"] >= TLS_GC_MIN and st["growths"] == 0)
        st["criterion"] = ("%d/%d OK, ESP-IDF libre >= %d B, bloque >= %d B, montón real"
                           " >= %d B, sin crecer" % (n, n, TLS_IDF_MIN, TLS_BIG_MIN, TLS_GC_MIN))
        _save()
        print("[tlstest] FIN " + json.dumps(st))
        log.info("tls", "tlstest: %d/%d OK, ESP-IDF mín %d B (bloque mín %d B), %s",
                 st["ok"], n, st["idf_free_min"], st["idf_largest_min"],
                 "PASA" if st["pass"] else "NO PASA")
        running = False
        state = None                     # el resultado queda en /tlstest.json
        from core.lazy import unload

        unload("sync.tlstest")           # ~3 KB de código: solo vive durante la prueba
        unload("sync.tlsctx")
        unload("sync.quiet")
