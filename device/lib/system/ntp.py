# ntp.py — Hora por NTP con rotación de servidores (tarea asyncio).
#
# ntptime.settime() deja el RTC en UTC. Se prueban los servidores de
# config.NTP_HOSTS en orden, empezando por el último que funcionó, con
# config.NTP_TIMEOUT_S por intento. Tras sincronizar se repite cada
# config.NTP_RESYNC_S (6 h); si fallan todos, se reintenta cada
# config.NTP_RETRY_S. Mientras no haya hora válida no se guardan datos.
#
# settime() es bloqueante (DNS + 1 paquete UDP, hasta ~3 s + DNS por servidor):
# congela el lazo mientras dura; se alimenta el WDT antes y después de cada
# intento y se cede el control entre servidores.
import asyncio

import ntptime

import config
from core import timeutil
from system import health, log, wifi

last_sync = 0     # epoch Unix de la última sincronización
last_host = None  # servidor que respondió la última vez
syncs = 0
failures = 0      # intentos fallidos (por servidor)
_first = 0        # índice del servidor con el que se empieza


def valid():
    return timeutil.now_unix() != 0


def _try(host):
    ntptime.host = host
    if hasattr(ntptime, "timeout"):
        ntptime.timeout = config.NTP_TIMEOUT_S
    health.feed()
    try:
        ntptime.settime()
        return None
    except Exception as e:  # noqa: BLE001 — OSError (ETIMEDOUT, DNS -202…), IndexError
        return e
    finally:
        health.feed()


async def sync_once():
    """Prueba todos los servidores una vez. True si alguno respondió."""
    global last_sync, last_host, syncs, failures, _first
    hosts = config.NTP_HOSTS
    for k in range(len(hosts)):
        i = (_first + k) % len(hosts)
        host = hosts[i]
        err = _try(host)
        if err is None and valid():
            _first = i
            last_host = host
            last_sync = timeutil.now_unix()
            syncs += 1
            log.info("ntp", "hora sincronizada con %s: %s (#%d)", host,
                     timeutil.format_iso(last_sync, config.TZ_OFFSET_S), syncs)
            return True
        failures += 1
        log.warn("ntp", "%s falló: %r", host, err)
        await asyncio.sleep_ms(200)   # deja correr web/BLE entre intentos
        if not wifi.connected():
            break
    return False


async def task():
    while True:
        if not wifi.connected():
            await asyncio.sleep(5)
            continue
        if await sync_once():
            await asyncio.sleep(config.NTP_RESYNC_S)
        else:
            log.warn("ntp", "ningún servidor respondió; reintento en %d s", config.NTP_RETRY_S)
            await asyncio.sleep(config.NTP_RETRY_S)
