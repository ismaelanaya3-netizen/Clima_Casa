# ntp.py — Hora por NTP (tarea asyncio).
#
# ntptime.settime() deja el RTC en UTC. Se sincroniza en cuanto hay WiFi,
# luego cada config.NTP_RESYNC_S (6 h); si falla, reintenta cada
# config.NTP_RETRY_S. Mientras no haya hora válida no se guardan datos.
# settime() es bloqueante (DNS + 1 paquete UDP, ~1–2 s): se alimenta el WDT
# antes y después.
import asyncio

import ntptime

import config
from core import timeutil
from system import log, wdt, wifi

last_sync = 0   # epoch Unix de la última sincronización
syncs = 0


def valid():
    return timeutil.now_unix() != 0


async def task():
    global last_sync, syncs
    ntptime.host = config.NTP_HOST
    while True:
        if not wifi.connected():
            await asyncio.sleep(5)
            continue
        wdt.feed()
        try:
            ntptime.settime()
            ok = True
        except Exception as e:  # noqa: BLE001 — OSError, timeouts, DNS
            ok = False
            log.warn("ntp", "falló (%s); reintento en %d s", e, config.NTP_RETRY_S)
        wdt.feed()
        if ok and valid():
            last_sync = timeutil.now_unix()
            syncs += 1
            log.info("ntp", "hora sincronizada: %s (#%d)",
                     timeutil.format_iso(last_sync, config.TZ_OFFSET_S), syncs)
            await asyncio.sleep(config.NTP_RESYNC_S)
        else:
            await asyncio.sleep(config.NTP_RETRY_S)
