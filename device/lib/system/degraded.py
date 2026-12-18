# degraded.py — El nivel 2 (sin WiFi) no es para siempre.
#
# Tras WIFI_RETRY_AFTER_S estable en nivel 2, app.py enciende el WiFi UNA vez
# (potencia de TX baja, como el nivel 1). La RTC lleva el intento (wr=) y la
# etapa "wifi.retry.*": si la placa se reinicia en el intento, bootinfo anota
# "wifi_retry_fail" y el arranque siguiente sigue en nivel 2 (dg=2 no se tocó),
# con la espera duplicada (WIFI_RETRY_AFTER_S·2^wr, hasta WIFI_RETRY_MAX_S).
# Si aguanta WIFI_RETRY_OK_S con la radio encendida → nivel 1 (dg=1, wr borrado):
# BLE sigue apagado; el nivel 1 solo se deja con un despliegue o un corte real.
# Se importa solo en nivel 2 y se descarga al terminar.
import asyncio

import config
from core import clock
from core.lazy import event
from system import bootstate as bs
from system import log, rtcstate


def tries():
    try:
        return int(rtcstate.read().get("wr") or 0)
    except ValueError:
        return 0


def retry_after_s(n=None):
    """Segundos de uptime a partir de los que se reintenta (n = intentos fallidos)."""
    n = tries() if n is None else n
    return min(config.WIFI_RETRY_AFTER_S << min(n, 16), config.WIFI_RETRY_MAX_S)


def _stage(step):
    bs.stage("wifi.retry." + step.rpartition(".")[2])     # wifi.act → wifi.retry.act


async def retry():
    """Enciende el WiFi; True si aguantó WIFI_RETRY_OK_S (→ nivel 1)."""
    try:
        import secrets
    except ImportError:
        secrets = None
    if secrets is None or not getattr(secrets, "WIFI_SSID", ""):
        return False
    from system import ntp, wifi

    n = tries() + 1
    rtcstate.update(wr=n)
    bs.stage("wifi.retry")
    event("wifi_retry", "intento %d tras %d s en nivel 2 (TX %s dBm)" % (
        n, clock.uptime_s(), config.WIFI_TXPOWER_DEGRADED), force=True)
    log.warn("wifi", "nivel 2: reintento %d del WiFi", n)
    wifi.init(config.WIFI_TXPOWER_DEGRADED, _stage)
    _stage("conn")
    asyncio.create_task(wifi.task(secrets.WIFI_SSID, secrets.WIFI_PASS))
    asyncio.create_task(ntp.task())
    await asyncio.sleep(config.WIFI_RETRY_OK_S)
    rtcstate.update(dg=1, wr=None)
    bs.degraded = 1
    bs.stage("app")
    ok = wifi.connected()
    event("wifi_retry_ok", "nivel 2 → 1 (intento %d, %d s con la radio encendida, %s)" % (
        n, config.WIFI_RETRY_OK_S, "conectado " + str(wifi.ip()) if ok else "aún sin conectar"),
        force=True)
    log.warn("wifi", "reintento %d OK: nivel 2 → 1", n)
    return True
