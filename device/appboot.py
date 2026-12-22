# appboot.py — El arranque de la aplicación: lo que app.main() hace UNA vez
# (registro de arranque, /config.json, PT100, almacenamiento, precarga, WiFi,
# BLE y web). app.py lo importa, lo ejecuta y lo descarga (core.lazy): su
# código (~3 KB en RAM) no queda ocupando el montón de Python.
#
# ⚠ Nada que siga vivo después (tareas, closures, callbacks) puede definirse
# aquí: retendría el módulo entero. El closure mac_slot lo arma app.py.
import asyncio

import config
from core import aggregate, clock, timeutil
from core.channels import Channels
from storage import record
from sync import trigger
from system import bootstate as bs
from system import health, log, rtcstate


def _banner():
    log.info("sys", "%s %s | reinicio: hw=%s app=%s", config.FW_NAME, config.FW_VERSION,
             health.hw, health.app)
    if health.unexpected():
        log.warn("sys", "el reinicio anterior fue ANÓMALO (%s): ver TROUBLESHOOTING", health.app)
    log.info("sys", "arranque #%d: %s/%s(%s), etapa anterior %s, %d arranque(s) seguidos",
             bs.boot_no, bs.cause, bs.idf, bs.raw, bs.prev, bs.boots)
    if bs.degraded:
        from core.lazy import unload
        from system import bootview

        log.warn("sys", "MODO DEGRADADO %s%s (ver TROUBLESHOOTING → Ciclo de reinicios)",
                 bootview.degraded_text(), " — ACTIVADO AHORA" if bs.deg_new else "")
        unload("system.bootview")
        trigger.paused = True


def _settings(channels):
    from core.settings import Settings

    settings = Settings("/config.json", channels, config.THRESHOLDS,
                        getattr(config, "PLAUSIBLE_C", None))
    applied, err = settings.load()     # antes de precargar: trae MAC y offsets
    if err:
        log.error("sys", "/config.json ignorado (%s): se usan los valores de config.py", err)
    elif applied:
        log.info("sys", "/config.json aplicado (nombres, MAC, offsets, umbrales)")
    return settings


def _table(channels):
    from ble.sensors import SensorTable

    table = SensorTable(config.BLE_MAX_SENSORS,
                        int(round(getattr(config, "JUMP_C", {}).get("ble", 0) * 100)),
                        getattr(config, "JUMP_CONFIRM", 3),
                        int(getattr(config, "JUMP_COHERENT_C", 0.5) * 100))
    table.channels = channels          # rango plausible (t_min/t_max) por MAC
    return table


async def _rtd(api):
    from core.lazy import unload
    from rtd import manager

    try:
        bs.stage("rtd")
        from rtd import setup

        samples = await setup.start()
        asyncio.create_task(manager.task())
        return samples
    except Exception as e:  # noqa: BLE001 — sin PT100 el resto sigue
        log.error("rtd", "no arrancó: %r", e)
        api.rtd_state = "error"
        return None
    finally:
        setup = None
        unload("rtd.setup")            # ~1.5 KB: solo sirve al arrancar


def _open_store(n_ble, n_rtd):
    from storage.store import Store

    try:
        st = Store(config.STORE_DIR, n_ble, n_rtd, config.STORE_DAYS, config.STORE_MIN_FREE_KB)
        s = st.stats()
        log.info("store", "%d días, %d registros, %d KB libres de %d (piso %d), pendientes %d",
                 s["days"], s["records"], s["free_kb"], s["vfs_kb"], s["min_free_kb"],
                 st.count_after(st.cursor()))
        return st
    except Exception as e:  # noqa: BLE001 — sin flash la página en vivo sigue
        log.error("store", "no arrancó: %r", e)
        return None


def _seed_rtc(ble, table, now):
    """0.8.3: el último valor aceptado de cada BLE que trigger._go dejó en la RTC
    (clave bt) antes de un reinicio planeado. Gana sobre el registro: es más
    nuevo y no depende de que la última ventana de 5 min tuviera dato."""
    text = rtcstate.read().get("bt")
    if not text:
        return 0
    rtcstate.update(bt=None)           # una sola vez
    n = 0
    now_ms = clock.ms()
    for c, v in zip(ble, trigger.ble_parse(text, now, config.SENSOR_STALE_S)):
        if v is not None and c.mac is not None and table.seed(c.mac, v[0], v[1],
                                                              now_ms - v[2] * 1000):
            n += 1
    if n:
        log.info("store", "%d sensores BLE precargados del reinicio planeado", n)
    return n


def _seed(ble, table, store, rtd_chs, samples):
    """Precarga la tabla BLE con el último registro (evita "sin datos" tras
    reiniciar) y da a cada PT100 su referencia para el detector de saltos."""
    now = timeutil.now_unix()
    rec = store.last() if store is not None and now else None
    if rec is None:
        _seed_rtc(ble, table, now)
        return
    age = now - record.ts_of(rec) - config.AGG_WINDOW_S   # fin de la ventana
    age = age if age > 0 else 0
    if age <= getattr(config, "JUMP_REF_MAX_S", 1800) and samples:
        t_rtd = record.unpack(rec, len(ble), len(rtd_chs))[3]
        for i, c in enumerate(rtd_chs):
            if t_rtd[i] is not None and c.rtd_index is not None and c.rtd_index < len(samples):
                samples[c.rtd_index].jump_ref = t_rtd[i] - c.t_offset_c100
    if age <= config.SENSOR_STALE_S:
        n = aggregate.seed(ble, table, rec, len(rtd_chs), clock.ms() - age * 1000)
        if n:
            log.info("store", "%d sensores BLE precargados del último registro (hace %d s)",
                     n, age)
    _seed_rtc(ble, table, now)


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


def _aggregator(n_ble, n_rtd):
    agg = aggregate.Aggregator(n_ble, n_rtd, config.AGG_WINDOW_S)
    try:
        _resume(agg)
    except Exception as e:  # noqa: BLE001 — nunca impide guardar
        log.error("store", "no se pudo retomar la ventana: %r", e)
    return agg


def _wifi():
    from system import ntp, wifi

    try:
        import secrets
    except ImportError:
        secrets = None
    bs.stage("wifi")
    if bs.degraded >= 2:
        log.warn("wifi", "modo degradado 2: WiFi apagado")
    elif secrets is None or not getattr(secrets, "WIFI_SSID", ""):
        log.error("wifi", "falta secrets.py con WIFI_SSID/WIFI_PASS (ver secrets_example.py)")
    else:
        wifi.init(config.WIFI_TXPOWER_DEGRADED if bs.degraded else None, bs.stage)
        asyncio.create_task(wifi.task(secrets.WIFI_SSID, secrets.WIFI_PASS))
        asyncio.create_task(ntp.task())
    health.stage("wifi")


def _ble(table, mac_slot, n_ble):
    from ble import scanner

    bs.stage("ble")
    try:
        if bs.degraded:
            raise OSError("modo degradado: BLE apagado")
        health.risk("ble_init")       # un cuelgue aquí se informa como hard@ble_init
        scanner.start(table, mac_slot, n_ble)
        asyncio.create_task(scanner.task())
    except Exception as e:  # noqa: BLE001 — sin BLE la web y la hora siguen
        log.error("ble", "no arrancó: %r", e)
    finally:
        health.risk(None)
    health.stage("ble")


async def start(make_mac_slot):
    """→ (channels, table, ble, rtd_chs, samples, store, agg). make_mac_slot
    (de app.py) arma el closure MAC → posición que usa el escáner BLE."""
    from system import console
    from web import api, server
    from web import watchdog as web_watchdog

    health.begin()
    _banner()
    trigger.load_last()
    health.stage("arranque")

    health.wdt_start(config.WDT_TIMEOUT_MS)
    log.info("sys", "watchdog activo: %d s", config.WDT_TIMEOUT_MS // 1000)
    # Lo antes posible: deploy.py debe poder pedir el modo seguro aunque el
    # arranque se quede a medias (Ctrl-C está desactivado, ver main.py).
    asyncio.create_task(console.task())

    channels = Channels(config.CHANNELS)
    settings = _settings(channels)
    table = _table(channels)
    samples = await _rtd(api)
    ble, rtd_chs = aggregate.layout(channels)
    for c in rtd_chs:                  # rango plausible de cada PT100 (detector de saltos)
        if samples and c.rtd_index is not None and c.rtd_index < len(samples):
            samples[c.rtd_index].chan = c
    store = _open_store(len(ble), len(rtd_chs))
    agg = None
    if store is not None:
        _seed(ble, table, store, rtd_chs, samples)
        agg = _aggregator(len(ble), len(rtd_chs))
    api.setup(channels, table, samples, store, settings)
    settings = None
    from core.lazy import unload

    unload("core.settings")            # ~4 KB: se vuelve a cargar solo al editar
    health.stage("rtd")

    _wifi()
    _ble(table, make_mac_slot(channels, ble), len(ble))

    bs.stage("web")
    api.register(server.routes, server.post_routes)
    await server.start()
    asyncio.create_task(web_watchdog.run())    # watchdog lógico del servidor web
    health.stage("web")
    if config.SYNC_ENABLED:
        log.info("sync", "modo envío cada %d s (%s)", config.SYNC_EVERY_S,
                 "solo prueba TLS" if config.SYNC_DRY_RUN else "envío real")
    return channels, table, ble, rtd_chs, samples, store, agg
