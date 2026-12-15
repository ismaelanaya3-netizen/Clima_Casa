# app.py — Aplicación Clima Casa (MicroPython 1.22). La arranca main.py.
#
# Tareas asyncio: PT100, WiFi, NTP, escaneo BLE, servidor web, memoria y LED. El lazo
# principal alimenta el watchdog cada segundo e imprime una línea de estado
# cada config.STATUS_LOG_S.
#
# ⚠ Cualquier llamada bloqueante (ntptime, y en la fase 5 requests con
# DNS + TLS + redirección 302) CONGELA todo el lazo mientras dura: no se
# atiende la web ni se vacía la cola BLE. Por eso el WDT es de
# config.WDT_TIMEOUT_MS (≥ 60 s) y se alimenta antes y después de cada una.
import asyncio
import gc

import config
from ble import scanner
from ble.sensors import SensorTable
from core import clock, timeutil
from core.channels import Channels, format_mac
from rtd import manager as rtd
from system import led, log, mem, ntp, reset, wdt, wifi
from web import api, server

try:
    import secrets
except ImportError:
    secrets = None


async def _mem_task():
    while True:
        await asyncio.sleep(config.MEM_CHECK_S)
        mem.check()


def _led_pattern():
    if not wifi.connected():
        return led.NOWIFI
    if not ntp.valid():
        return led.NOTIME
    return led.OK


def _status_line(channels, table):
    m = mem.snapshot()
    ts = timeutil.now_unix()
    log.info("estado", "up %ds | gc vivo %d, montón ~%d | idf %d, bloque %d (mín %d) | wifi %s | %s",
             clock.uptime_s(), m["gc_alloc"], m["gc_heap_est"], m["idf_free"],
             m["idf_largest"], m["idf_min_free"], wifi.state,
             timeutil.format_iso(ts, config.TZ_OFFSET_S) if ts else "sin hora")
    log.info("estado", scanner.summary())
    now = clock.ms()
    for s in table.values():
        c = channels.by_mac(s.mac)
        log.info("estado", "  %s %-16s T %s H %s bat %s RSSI %d hace %ds",
                 format_mac(s.mac), c.id if c is not None else "(sin asignar)",
                 "%.2f" % (s.temp_c100 / 100) if s.temp_c100 is not None else "-",
                 "%.1f" % (s.hum_p100 / 100) if s.hum_p100 is not None else "-",
                 s.battery if s.battery is not None else "-", s.rssi,
                 (now - s.last_rx_ms) // 1000)


async def main():
    clock.update()
    try:
        gc.threshold(config.GC_THRESHOLD_BYTES)
    except Exception:  # noqa: BLE001
        pass
    reset.begin()
    log.info("sys", "%s %s | reinicio: hw=%s app=%s", config.FW_NAME, config.FW_VERSION,
             reset.hw, reset.app)
    mem.stage("arranque")

    wdt.start(config.WDT_TIMEOUT_MS)
    log.info("sys", "watchdog activo: %d s", config.WDT_TIMEOUT_MS // 1000)

    channels = Channels(config.CHANNELS)
    table = SensorTable(config.BLE_MAX_SENSORS)
    try:
        samples = rtd.start()
        asyncio.create_task(rtd.task())
    except Exception as e:  # noqa: BLE001 — sin PT100 el resto sigue
        log.error("rtd", "no arrancó: %r", e)
        samples = None
        api.rtd_state = "error"
    api.setup(channels, table, samples)
    mem.stage("rtd")

    if secrets is None or not getattr(secrets, "WIFI_SSID", ""):
        log.error("wifi", "falta secrets.py con WIFI_SSID/WIFI_PASS (ver secrets_example.py)")
    else:
        wifi.init()
        asyncio.create_task(wifi.task(secrets.WIFI_SSID, secrets.WIFI_PASS))
        asyncio.create_task(ntp.task())
    mem.stage("wifi")

    try:
        scanner.start(table)
        asyncio.create_task(scanner.task())
    except Exception as e:  # noqa: BLE001 — sin BLE la web y la hora siguen
        log.error("ble", "no arrancó: %r", e)
    mem.stage("ble")

    api.register(server.routes)
    await server.start()
    mem.stage("web")

    if config.TLS_PROBE_ENABLED:
        from system import tlsprobe  # solo se carga (y ocupa RAM) si está activada

        asyncio.create_task(tlsprobe.task())
        log.warn("tls", "sonda TLS ACTIVADA: bloquea el lazo varios segundos cada %d s",
                 config.TLS_PROBE_EVERY_S)
    asyncio.create_task(_mem_task())
    asyncio.create_task(led.task())

    last_status = clock.ms()
    while True:
        clock.update()
        wdt.feed()
        led.pattern = _led_pattern()
        if clock.ms() - last_status >= config.STATUS_LOG_S * 1000:
            last_status = clock.ms()
            _status_line(channels, table)
            gc.collect()
        await asyncio.sleep(1)


def run():
    asyncio.run(main())
