# app.py — Aplicación Clima Casa (MicroPython 1.22). La arranca main.py.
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
from ble.sensors import SensorTable
from core import aggregate, clock, timeutil
from core.lazy import unload
from core.channels import Channels, format_mac
from rtd import manager as rtd
from storage import record
from storage.store import Store
from sync import trigger
from system import bootinfo, console, events, health, led, log, ntp, rtcstate, wifi
from web import api, server
from web import watchdog as web_watchdog

try:
    import secrets
except ImportError:
    secrets = None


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
                 "%.2f" % (s.temp_c100 / 100) if s.temp_c100 is not None else "-",
                 "%.1f" % (s.hum_p100 / 100) if s.hum_p100 is not None else "-",
                 s.battery if s.battery is not None else "-", s.rssi,
                 (now - s.last_rx_ms) // 1000, " (precargado)" if s.seeded else "")


def _open_store(n_ble, n_rtd):
    try:
        st = Store(config.STORE_DIR, n_ble, n_rtd, config.STORE_DAYS, config.STORE_MIN_FREE_KB)
        s = st.stats()
        log.info("store", "%d días, %d registros, %d KB libres, pendientes de envío %d",
                 s["days"], s["records"], s["free_kb"], st.count_after(st.cursor()))
        return st
    except Exception as e:  # noqa: BLE001 — sin flash la página en vivo sigue
        log.error("store", "no arrancó: %r", e)
        return None


def _seed(ble, table, store, rtd_chs, samples):
    """Precarga la tabla BLE con el último registro (evita "sin datos" tras
    reiniciar) y da a cada PT100 su referencia para el detector de saltos."""
    now = timeutil.now_unix()
    rec = store.last() if store is not None and now else None
    if rec is None:
        return
    age = now - record.ts_of(rec) - config.AGG_WINDOW_S   # fin de la ventana
    age = age if age > 0 else 0
    if age <= getattr(config, "JUMP_REF_MAX_S", 1800) and samples:
        t_rtd = record.unpack(rec, len(ble), len(rtd_chs))[3]
        for i, c in enumerate(rtd_chs):
            if t_rtd[i] is not None and c.rtd_index is not None and c.rtd_index < len(samples):
                samples[c.rtd_index].jump_ref = t_rtd[i] - c.t_offset_c100
    if age > config.SENSOR_STALE_S:
        return
    n = aggregate.seed(ble, table, rec, len(rtd_chs), clock.ms() - age * 1000)
    if n:
        log.info("store", "%d sensores BLE precargados del último registro (hace %d s)", n, age)


def _resume(agg):
    """Retoma la ventana que el reinicio de envío dejó en la RTC (clave ag).
    Sin esto el registro de esa ventana perdía las muestras previas al reset y,
    si un sensor no volvía a anunciar a tiempo, quedaba sin dato (corte en la
    gráfica cada hora)."""
    text = rtcstate.read().get("ag")
    if not text:
        return
    rtcstate.update(ag=None)           # una sola vez, aunque falle lo demás
    now = timeutil.now_unix()
    if not now or not agg.load(text):
        log.warn("store", "ventana guardada antes del envío descartada (no coincide)")
        return
    age = now - agg.window
    if age < 0 or age >= 2 * config.AGG_WINDOW_S:
        agg.window = None              # demasiado vieja: se descarta
        agg.samples = 0
        log.warn("store", "ventana guardada antes del envío descartada (hace %d s)", age)
        return
    log.info("store", "ventana %s retomada tras el envío (%d muestras)",
             timeutil.format_hms(agg.window, config.TZ_OFFSET_S), agg.samples)


async def _store_task(ble, rtd_chs, table, samples, store):
    agg = aggregate.Aggregator(len(ble), len(rtd_chs), config.AGG_WINDOW_S)
    try:
        _resume(agg)
    except Exception as e:  # noqa: BLE001 — nunca impide guardar
        log.error("store", "no se pudo retomar la ventana: %r", e)
    fresh_ms = config.AGG_FRESH_S * 1000
    while True:
        await asyncio.sleep(config.AGG_SAMPLE_S)
        ts = timeutil.now_unix()
        if not ts:
            continue    # sin hora válida no se guarda nada
        t_ble, h_ble, t_rtd = aggregate.sample(ble, rtd_chs, table, samples, clock.ms(), fresh_ms)
        rec = agg.add(ts, t_ble, h_ble, t_rtd)
        if rec is None:
            continue
        health.feed()
        try:
            store.append(rec)
        except Exception as e:  # noqa: BLE001 — flash llena o dañada: se sigue en vivo
            log.error("store", "no se pudo guardar: %r", e)
            continue
        finally:
            health.feed()
        trigger.after_record(record.ts_of(rec), agg)


async def main():
    clock.update()
    try:
        gc.threshold(config.GC_THRESHOLD_BYTES)
    except Exception:  # noqa: BLE001
        pass
    health.begin()
    log.info("sys", "%s %s | reinicio: hw=%s app=%s", config.FW_NAME, config.FW_VERSION,
             health.hw, health.app)
    if health.unexpected():
        log.warn("sys", "el reinicio anterior fue ANÓMALO (%s): ver TROUBLESHOOTING", health.app)
    log.info("sys", "arranque #%d: %s/%s(%s), etapa anterior %s, %d arranque(s) seguidos",
             bootinfo.boot_no, bootinfo.cause, bootinfo.idf, bootinfo.raw, bootinfo.prev,
             bootinfo.boots)
    if bootinfo.degraded:
        log.warn("sys", "MODO DEGRADADO %s%s (ver TROUBLESHOOTING → Ciclo de reinicios)",
                 bootinfo.degraded_text(), " — ACTIVADO AHORA" if bootinfo.deg_new else "")
        trigger.paused = True
    trigger.load_last()
    health.stage("arranque")

    health.wdt_start(config.WDT_TIMEOUT_MS)
    log.info("sys", "watchdog activo: %d s", config.WDT_TIMEOUT_MS // 1000)
    # Lo antes posible: deploy.py debe poder pedir el modo seguro aunque el
    # arranque se quede a medias (Ctrl-C está desactivado, ver main.py).
    asyncio.create_task(console.task())

    channels = Channels(config.CHANNELS)
    from core.settings import Settings   # solo para cargar /config.json; luego se descarga

    settings = Settings("/config.json", channels, config.THRESHOLDS,
                        getattr(config, "PLAUSIBLE_C", None))
    applied, err = settings.load()     # antes de precargar: trae MAC y offsets
    Settings = None
    if err:
        log.error("sys", "/config.json ignorado (%s): se usan los valores de config.py", err)
    elif applied:
        log.info("sys", "/config.json aplicado (nombres, MAC, offsets, umbrales)")
    table = SensorTable(config.BLE_MAX_SENSORS,
                        int(round(getattr(config, "JUMP_C", {}).get("ble", 0) * 100)),
                        getattr(config, "JUMP_CONFIRM", 3),
                        int(getattr(config, "JUMP_COHERENT_C", 0.5) * 100))
    table.channels = channels          # rango plausible (t_min/t_max) por MAC
    try:
        bootinfo.stage("rtd")
        samples = rtd.start()
        asyncio.create_task(rtd.task())
    except Exception as e:  # noqa: BLE001 — sin PT100 el resto sigue
        log.error("rtd", "no arrancó: %r", e)
        samples = None
        api.rtd_state = "error"
    ble, rtd_chs = aggregate.layout(channels)
    for c in rtd_chs:                  # rango plausible de cada PT100 (detector de saltos)
        if samples and c.rtd_index is not None and c.rtd_index < len(samples):
            samples[c.rtd_index].chan = c
    store = _open_store(len(ble), len(rtd_chs))
    if store is not None:
        _seed(ble, table, store, rtd_chs, samples)
    api.setup(channels, table, samples, store, settings)
    settings = None
    unload("core.settings")            # ~4 KB: se vuelve a cargar solo al editar
    health.stage("rtd")

    bootinfo.stage("wifi")
    if bootinfo.degraded >= 2:
        log.warn("wifi", "modo degradado 2: WiFi apagado")
    elif secrets is None or not getattr(secrets, "WIFI_SSID", ""):
        log.error("wifi", "falta secrets.py con WIFI_SSID/WIFI_PASS (ver secrets_example.py)")
    else:
        wifi.init(config.WIFI_TXPOWER_DEGRADED if bootinfo.degraded else None)
        asyncio.create_task(wifi.task(secrets.WIFI_SSID, secrets.WIFI_PASS))
        asyncio.create_task(ntp.task())
    health.stage("wifi")

    bootinfo.stage("ble")
    try:
        if bootinfo.degraded:
            raise OSError("modo degradado: BLE apagado")
        health.risk("ble_init")       # un cuelgue aquí se informa como hard@ble_init
        slot = {c.id: i for i, c in enumerate(ble)}

        def mac_slot(mac):
            c = channels.by_mac(mac)
            return slot.get(c.id) if c is not None else None

        scanner.start(table, mac_slot, len(ble))
        asyncio.create_task(scanner.task())
    except Exception as e:  # noqa: BLE001 — sin BLE la web y la hora siguen
        log.error("ble", "no arrancó: %r", e)
    finally:
        health.risk(None)
    health.stage("ble")

    bootinfo.stage("web")
    api.register(server.routes, server.post_routes)
    await server.start()
    asyncio.create_task(web_watchdog.run())    # watchdog lógico del servidor web
    health.stage("web")

    if store is not None:
        asyncio.create_task(_store_task(ble, rtd_chs, table, samples, store))
    if config.SYNC_ENABLED:
        log.info("sync", "modo envío cada %d s (%s)", config.SYNC_EVERY_S,
                 "solo prueba TLS" if config.SYNC_DRY_RUN else "envío real")
    asyncio.create_task(_mem_task())
    asyncio.create_task(led.task())

    bootinfo.stage("app")
    stable = False
    last_status = clock.ms()
    while True:
        if not stable and clock.uptime_s() >= bootinfo.LOOP_WINDOW_S:
            stable = True             # 2 min arriba: el contador de arranques vuelve a 0
            rtcstate.update(bn=None, bt=None)
            events.QUIET = False
            if bootinfo.degraded:     # «no se reinició más» ≠ «se arregló»
                events.add("degraded_ok", "2 min arriba EN modo degradado %s"
                           % bootinfo.degraded_text(), force=True)
                log.warn("sys", "estable 2 min en modo degradado: %s", bootinfo.degraded_text())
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
