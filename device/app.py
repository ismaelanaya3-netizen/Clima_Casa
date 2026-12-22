# app.py — Aplicación Clima Casa (MicroPython 1.23). La arranca main.py; el
# arranque en sí está en appboot.py, que se descarga al terminar.
#
# Tareas asyncio: PT100, WiFi, NTP, escaneo BLE, servidor web, registro de
# 5 min en flash, memoria y LED. Cada hora (si config.SYNC_ENABLED) se reinicia
# en MODO ENVÍO (sync/): un arranque aparte sin BLE ni web. El lazo
# principal alimenta el watchdog cada segundo e imprime una línea de estado
# cada config.STATUS_LOG_S.
#
# ⚠ Cualquier llamada bloqueante (ntptime: DNS + UDP) CONGELA todo el lazo
# mientras dura: no se atiende la web ni se vacía la cola BLE. Por eso el WDT
# es de config.WDT_TIMEOUT_MS (≥ 60 s) y se alimenta antes y después de cada
# una. Los envíos HTTPS ya no corren aquí: van en el modo envío.
import asyncio
import gc

import config
from ble import scanner
from core import aggregate, clock, timeutil
from core.channels import format_mac
from core.lazy import event, unload
from storage import record
from sync import trigger
from system import bootstate, health, led, log, ntp, rtcstate, wifi


async def _mem_task():
    while True:
        await asyncio.sleep(config.MEM_CHECK_S)
        health.check()


def _led_pattern():
    if not wifi.connected():
        return led.NOWIFI
    if not ntp.valid():
        return led.NOTIME
    return led.OK


def _status_line(channels, table):
    m = health.snapshot()
    ts = timeutil.now_unix()
    log.info("estado", "up %ds | gc vivo %d, montón ~%d | idf %d, bloque %d (mín %d) | wifi %s | %s",
             clock.uptime_s(), m["gc_alloc"], m["gc_heap_est"], m["idf_free"],
             m["idf_largest"], m["idf_min_free"], wifi.state,
             timeutil.format_iso(ts, config.TZ_OFFSET_S) if ts else "sin hora")
    log.info("estado", scanner.summary())
    r = scanner.per_min.last_row() if scanner.per_min is not None else None
    if r is not None:
        names = [c.id for c in channels.items if c.kind == "ble"] + ["otros"]
        txt = ", ".join("%s %d (hueco %ds)" % (names[i], n, g)
                        for i, (n, g) in enumerate(r[4]) if n)
        log.info("estado", "BLE min %s: %s | todos %d | idf mín %s", scanner.minute_label(r[0]),
                 txt or "ningún BTHome", r[1], r[3])
    now = clock.ms()
    for s in table.values():
        c = channels.by_mac(s.mac)
        log.info("estado", "  %s %-16s T %s H %s bat %s RSSI %s hace %ds%s",
                 format_mac(s.mac), c.id if c is not None else "(sin asignar)",
                 "%.2f" % (s.temp_c100 / 100) if s.temp_c100 is not None else (
                     "conf %d/%d" % (s.jump_n, config.JUMP_CONFIRM) if s.confirming else "-"),
                 "%.1f" % (s.hum_p100 / 100) if s.hum_p100 is not None else "-",
                 s.battery if s.battery is not None else "-", s.rssi,
                 (now - s.last_rx_ms) // 1000, " (precargado)" if s.seeded else "")


def _index(chs, cid):
    for i, c in enumerate(chs):
        if c.id == cid:
            return i
    return None


_hot = 1   # 0 = la cuna está bajo alert_t_on y no hay nada en curso: no se carga el evaluador


def _alert(ts, t, c, ext, agg):
    """Fase 5: la muestra de la cuna al evaluador (alerts.engine). 0.8.1: el
    evaluador NO queda residente (su estado vive en la RTC): se carga solo si la
    cuna está ≥ alert_t_on o hay una alerta/cuenta en curso, y se descarga."""
    global _hot
    from web import api

    th = api.th
    if t is not None and c.t_min is not None and not c.t_min * 100 <= t <= c.t_max * 100:
        t = None                       # fuera de rango: no dispara alertas
    if not _hot and (t is None or t < th["alert_t_on"] * 100):
        return
    try:
        from alerts import engine

        engine.feed(ts, t, th, ext, agg)
        _hot = 1 if engine.E.on or engine.E.since else 0
    except Exception as e:  # noqa: BLE001 — una alerta nunca tumba el registro
        log.error("alerts", "evaluador: %r", e)
    finally:
        for m in ("alerts.engine", "alerts"):
            unload(m)


def sens(ble, table):
    """Último estado de cada sensor BLE asignado, para el resumen que se arma en
    el modo envío (sin BLE): JSON {id: [batería % | null, ts del último dato | null]}.
    También lo usa tlstest --summary."""
    import json

    now_ms, now = clock.ms(), timeutil.now_unix()
    d = {}
    for c in ble:
        s = table.get(c.mac) if c.mac is not None else None
        if s is not None:
            d[c.id] = [s.battery, now - (now_ms - s.last_value_ms) // 1000
                       if s.last_value_ms and now else None]
    return json.dumps({"s": d})


def _summary(end_ts, ble, table):
    """A las SUMMARY_AT_H locales en punto: SOLO la marca del resumen (0.8.2), con
    el estado de los sensores; el texto se arma en el modo envío (alerts/render)."""
    cv = timeutil.civil(end_ts, config.TZ_OFFSET_S)
    if not config.TG_ENABLED or cv[4] or cv[3] not in config.SUMMARY_AT_H:
        return
    try:
        trigger.tg_put("%d_r" % end_ts, sens(ble, table))
        log.info("alerts", "resumen de las %02d:00 pendiente (se arma en el modo envío)", cv[3])
    except Exception as e:  # noqa: BLE001
        log.error("alerts", "resumen: %r", e)


async def _store_task(ble, rtd_chs, table, samples, store, agg):
    fresh_ms = config.AGG_FRESH_S * 1000
    bi = _index(ble, config.BABY_ID)
    ei = _index(rtd_chs, config.EXTERIOR_ID)
    while True:
        await asyncio.sleep(config.AGG_SAMPLE_S)
        ts = timeutil.now_unix()
        if not ts:
            continue    # sin hora válida no se guarda nada
        t_ble, h_ble, t_rtd = aggregate.sample(ble, rtd_chs, table, samples, clock.ms(), fresh_ms)
        rec = agg.add(ts, t_ble, h_ble, t_rtd)
        if rec is not None:
            health.feed()
            try:
                store.append(rec)
            except Exception as e:  # noqa: BLE001 — flash llena o dañada: se sigue en vivo
                log.error("store", "no se pudo guardar: %r", e)
                rec = None
            finally:
                health.feed()
        if rec is not None:
            _summary(record.ts_of(rec) + config.AGG_WINDOW_S, ble, table)
        # después de guardar: un envío urgente por reinicio no pierde el registro
        if bi is not None:
            _alert(ts, t_ble[bi], ble[bi], t_rtd[ei] if ei is not None else None, agg)
        if rec is not None:
            trigger.after_record(record.ts_of(rec), agg)


def _mac_slot(channels, ble):
    """Closure MAC → posición BLE para el escáner. Vive aquí, no en appboot:
    una función viva retiene el módulo que la definió."""
    slot = {c.id: i for i, c in enumerate(ble)}

    def mac_slot(mac):
        c = channels.by_mac(mac)
        return slot.get(c.id) if c is not None else None

    return mac_slot


def _stable():
    """2 min arriba: el contador de arranques vuelve a 0 y events anota todo."""
    rtcstate.update(bn=None, bt=None)
    bootstate.quiet = False
    if bootstate.degraded:            # «no se reinició más» ≠ «se arregló»
        from system import bootview

        txt = bootview.degraded_text()
        unload("system.bootview")
        event("degraded_ok", "2 min arriba EN modo degradado %s" % txt, force=True)
        log.warn("sys", "estable 2 min en modo degradado: %s", txt)


def _retry_at():
    """Uptime (s) del reintento del WiFi en nivel 2; None si no toca."""
    if bootstate.degraded < 2:
        return None
    from system import degraded

    s = degraded.retry_after_s()
    unload("system.degraded")
    return max(s, bootstate.LOOP_WINDOW_S)


async def _wifi_retry():
    from system import degraded

    try:
        await degraded.retry()
    except Exception as e:  # noqa: BLE001 — sin WiFi la placa sigue midiendo
        log.error("wifi", "reintento en nivel 2: %r", e)
    finally:
        unload("system.degraded")
        gc.collect()


async def main():
    clock.update()
    try:
        gc.threshold(config.GC_THRESHOLD_BYTES)
    except Exception:  # noqa: BLE001
        pass
    import appboot

    channels, table, ble, rtd_chs, samples, store, agg = await appboot.start(_mac_slot)
    appboot = None
    unload("appboot")                  # el arranque (~3 KB de código) no se vuelve a usar
    gc.collect()

    if store is not None:
        asyncio.create_task(_store_task(ble, rtd_chs, table, samples, store, agg))
    asyncio.create_task(_mem_task())
    asyncio.create_task(led.task())

    bootstate.stage("app")
    stable = False
    retry_at = _retry_at()
    last_status = clock.ms()
    while True:
        if not stable and clock.uptime_s() >= bootstate.LOOP_WINDOW_S:
            stable = True
            _stable()
        if retry_at is not None and clock.uptime_s() >= retry_at:
            retry_at = None
            asyncio.create_task(_wifi_retry())
        clock.update()
        health.feed()
        led.pattern = _led_pattern()
        if clock.ms() - last_status >= config.STATUS_LOG_S * 1000:
            last_status = clock.ms()
            _status_line(channels, table)
            gc.collect()
        await asyncio.sleep(1)


def run():
    asyncio.run(main())
