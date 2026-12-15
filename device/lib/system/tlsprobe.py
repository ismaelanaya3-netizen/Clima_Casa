# tlsprobe.py — Sonda TLS: ¿cabe un handshake HTTPS en la RAM que queda?
#
# Diagnóstico para decidir el diseño de la fase 5. Cada config.TLS_PROBE_EVERY_S
# hace, para cada modo de config.TLS_PROBE_MODES:
#   active  BLE escaneando (como hoy)
#   paused  escaneo detenido con gap_scan(None); NimBLE sigue reservado
#   off     BLE apagado con active(False); libera la memoria de NimBLE
# lo siguiente: prepara el modo → gc.collect() → mide ESP-IDF → conecta por
# TLS a config.TLS_PROBE_HOST:443, envía "HEAD / HTTP/1.0" y lee la línea de
# estado → mide de nuevo → restaura BLE.
#
# ⚠ El handshake es BLOQUEANTE: congela el lazo (web, cola BLE) varios
# segundos. Se alimenta el WDT antes y después. Desactivada por defecto
# (config.TLS_PROBE_ENABLED).
#
# No se puede medir DURANTE el handshake; como aproximación se registra el
# mínimo histórico de ESP-IDF (idf_min_free) antes y después: si bajó, el
# nuevo mínimo se alcanzó durante el handshake.
import asyncio
import gc
import time

import config
from ble import scanner
from core import clock, timeutil
from system import log, mem, wdt, wifi

_MAX_RESULTS = 12
results = []          # del más antiguo al más reciente
cycles = 0
_task_started = False


def _tls_head(host, timeout_s):
    """→ (ok, línea_de_estado_o_error, ms). Bloqueante."""
    import socket

    try:
        import ssl
    except ImportError:
        import ussl as ssl  # noqa: F401
    t0 = time.ticks_ms()
    s = None
    try:
        addr = socket.getaddrinfo(host, 443, 0, socket.SOCK_STREAM)[0][-1]
        s = socket.socket()
        s.settimeout(timeout_s)
        s.connect(addr)
        s = ssl.wrap_socket(s, server_hostname=host)
        s.write(b"HEAD / HTTP/1.0\r\nHost: " + host.encode() + b"\r\nConnection: close\r\n\r\n")
        line = s.read(48) or b""
        line = line.split(b"\r\n", 1)[0].decode()
        return line.startswith("HTTP/"), line, time.ticks_diff(time.ticks_ms(), t0)
    except Exception as e:  # noqa: BLE001 — OSError (-17040 = sin memoria en mbedTLS, …)
        return False, repr(e), time.ticks_diff(time.ticks_ms(), t0)
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass


async def _set_mode(mode):
    if mode == "paused":
        scanner.pause()
    elif mode == "off":
        scanner.power_off()
    await asyncio.sleep_ms(500)   # deja que NimBLE libere y el escaneo se detenga


def _restore():
    try:
        scanner.power_on()
    except Exception as e:  # noqa: BLE001
        log.error("tls", "no se pudo reactivar BLE: %r", e)


async def probe(mode):
    await _set_mode(mode)
    before = mem.snapshot()
    wdt.feed()
    ok, detail, ms = _tls_head(config.TLS_PROBE_HOST, config.TLS_PROBE_TIMEOUT_S)
    wdt.feed()
    after = mem.snapshot()
    _restore()
    r = {"ts": timeutil.now_unix() or None, "up_s": clock.uptime_s(), "mode": mode,
         "ok": ok, "detail": detail[:60], "ms": ms,
         "idf_free_before": before["idf_free"], "idf_largest_before": before["idf_largest"],
         "idf_min_before": before["idf_min_free"], "idf_min_after": after["idf_min_free"],
         "idf_free_after": after["idf_free"], "gc_heap_before": before["gc_heap_est"],
         "gc_heap_after": after["gc_heap_est"]}
    results.append(r)
    if len(results) > _MAX_RESULTS:
        results.pop(0)
    (log.info if ok else log.warn)(
        "tls", "%-6s %s en %d ms | idf antes %d, bloque %d | mín %d→%d | montón %d→%d | %s",
        mode, "OK" if ok else "FALLÓ", ms, before["idf_free"], before["idf_largest"],
        before["idf_min_free"], after["idf_min_free"], before["gc_heap_est"],
        after["gc_heap_est"], detail[:40])
    return r


async def task():
    global cycles, _task_started
    _task_started = True
    while not wifi.connected():
        await asyncio.sleep(5)
    log.info("tls", "sonda activa: %s cada %d s (primera en %d s)", config.TLS_PROBE_HOST,
             config.TLS_PROBE_EVERY_S, config.TLS_PROBE_FIRST_S)
    await asyncio.sleep(config.TLS_PROBE_FIRST_S)
    while True:
        if wifi.connected():
            cycles += 1
            for mode in config.TLS_PROBE_MODES:
                try:
                    await probe(mode)
                except Exception as e:  # noqa: BLE001 — la sonda nunca tumba la app
                    _restore()
                    log.error("tls", "%s: error inesperado %r", mode, e)
                gc.collect()
                await asyncio.sleep(5)   # BLE vuelve a escanear entre modos
        await asyncio.sleep(config.TLS_PROBE_EVERY_S)


def status():
    return {"enabled": config.TLS_PROBE_ENABLED, "running": _task_started,
            "host": config.TLS_PROBE_HOST, "cycles": cycles, "results": results}
