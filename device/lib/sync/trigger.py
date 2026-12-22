# trigger.py — Envío por reinicio, lado del MODO NORMAL.
#
# Los envíos HTTPS no caben en la RAM con BLE encendido (sonda TLS: OSError 12
# en todos los intentos) y apagar/encender BLE cuelga la tarjeta. Por eso cada
# envío es un ARRANQUE APARTE: se escribe sync=1 en la memoria RTC y se llama a
# machine.reset(); main.py ve la marca, la borra y corre sync/runner.py (sin
# BLE ni web), que al terminar reinicia en modo normal.
#
# Cuándo:
#   - cada config.SYNC_EVERY_S, justo DESPUÉS de guardar el registro que cierra
#     la hora (así el reinicio no corta una ventana a medias);
#   - urgente (alertas, fase 5): request_urgent(), como mucho uno cada
#     config.SYNC_URGENT_MIN_S, y solo manda la cola de Telegram. La histéresis
#     del umbral va en alerts/engine.py, para que un valor que oscila no dispare
#     otra petición.
#
# 0.7.3: config.SYNC_MODE = "live" manda lo mismo SIN reiniciar (sync/live.py),
# con respaldo por reinicio tras config.SYNC_LIVE_FAILS_MAX fallos seguidos.
# "reboot" (por defecto) se comporta como hasta 0.7.2.
import config
from system import health, log, rtcstate, wifi

LAST_FILE = "/sync_last.json"
last = None        # resultado del último modo envío (dict de /sync_last.json)


def load_last():
    """Lee y resume por serial el resultado del último modo envío."""
    global last
    try:
        import json

        with open(LAST_FILE) as f:
            last = json.load(f)
    except (OSError, ValueError):
        last = None
        return
    steps = last.get("steps") or []
    ok = sum(1 for s in steps if s.get("ok"))
    log.info("sync", "último modo envío (%s): %d/%d conexiones OK en %d ms%s", last.get("reason"),
             ok, len(steps), last.get("elapsed_ms") or 0,
             (" — " + last["error"]) if last.get("error") else "")
    for s in steps:
        log.info("sync", "  %s %s %s ms | idf %s, bloque %s | %s", s.get("host"),
                 "OK" if s.get("ok") else "FALLÓ", s.get("ms"), s.get("idf_free"),
                 s.get("idf_largest"), (s.get("detail") or "")[:48])


paused = False      # modo degradado (ciclo de reinicios) o tlstest: sin envíos
live_busy = False   # envío en vivo en curso
live_fails = 0      # envíos en vivo fallidos seguidos (RAM: el reinicio lo pone en 0)
live_last = None    # resultado del último envío en vivo de este arranque


def ble_dump():
    """0.8.3: último valor ACEPTADO de cada canal BLE (orden de aggregate.layout),
    para la RTC (clave bt): "t,h,ts/t,h,ts/…" (vacío = sin valor). Al volver del
    reinicio appboot lo precarga y el sensor no queda «confirmando» 1–2 min."""
    try:
        from core import aggregate, clock, timeutil
        from web import api

        now = timeutil.now_unix()
        if not now or api.table is None or api.channels is None:
            return None
        now_ms = clock.ms()
        out = []
        for c in aggregate.layout(api.channels)[0]:
            s = api.table.get(c.mac) if c.mac is not None else None
            if s is None or s.temp_c100 is None or not s.last_value_ms:
                out.append("")
            else:
                out.append("%d,%s,%d" % (s.temp_c100, "" if s.hum_p100 is None else s.hum_p100,
                                         now - (now_ms - s.last_value_ms) // 1000))
        return "/".join(out) if any(out) else None
    except Exception:  # noqa: BLE001 — nunca impide el reinicio
        return None


def ble_parse(text, now, max_age_s):
    """Lo inverso de ble_dump: → [(t c100, h p100 | None, edad s) | None, …] por
    posición BLE; None si vacío, ilegible, del futuro o más viejo que max_age_s."""
    out = []
    for part in (text or "").split("/"):
        try:
            t, h, ts = part.split(",")
            age = now - int(ts)
            v = (int(t), int(h) if h else None, age)
        except ValueError:
            v = None
        out.append(v if v is not None and now and 0 <= v[2] <= max_age_s else None)
    return out


def _go(reason, **extra):
    extra = {k: v for k, v in extra.items() if v is not None}
    extra["bt"] = ble_dump()
    log.warn("sync", "reinicio en modo envío (%s)", reason)
    health.restart("sync_req", sync=1, sr=reason, **extra)


TG_DIR = "/tg_out"


def tg_put(name, body):
    """0.8.2: deja en la cola de Telegram un registro mínimo (JSON, «{…}») que
    alerts/render.py convierte en texto en el modo envío. Sin cargar módulos:
    solo os. El nombre "<ts>_<tipo>" es la clave (si ya existe, no hace nada)."""
    import os

    try:
        os.mkdir(TG_DIR)
    except OSError:
        pass
    p = TG_DIR + "/" + name
    try:
        os.stat(p)
        return False
    except OSError:
        pass
    with open(p + ".tmp", "w") as f:
        f.write(body)
    os.rename(p + ".tmp", p)
    return True


def tg_queued():
    """¿Hay mensajes de Telegram en la cola (alerts/outbox, sin las pruebas)?
    Solo os.listdir: no carga alerts.outbox ni sync.tg en el modo normal."""
    import os

    try:
        return any(n[-2:] in ("_a", "_b", "_r") for n in os.listdir(TG_DIR))
    except OSError:
        return False


def _send(reason, agg=None, **extra):
    """Envía según config.SYNC_MODE: en vivo (tarea asyncio) o por reinicio.
    0.8.1: Telegram sale SOLO por reinicio (~56 KB libres): con mensajes en la
    cola, o si es urgente, el envío va por reinicio aunque SYNC_MODE sea "live"
    (Apps Script + Telegram en la misma sesión TLS)."""
    if config.SYNC_MODE == "live" and reason != "urgent" and not tg_queued():
        if live_busy:
            log.info("sync", "envío %s omitido: ya hay uno en vivo en curso", reason)
            return False
        import asyncio

        from sync import live

        if extra:
            rtcstate.update(**extra)
        asyncio.create_task(live.run(reason, agg))
        return True
    if config.SYNC_MODE == "live":
        log.info("sync", "envío %s por reinicio: Telegram en cola", reason)
    _go(reason, ag=agg.dump() if agg is not None else None, **extra)
    return True


def after_record(rec_ts, agg=None):
    """Llamar tras guardar cada registro. Reinicia en modo envío si toca.

    agg: el agregador. Su ventana en curso (las muestras tomadas desde el
    cierre del registro) se guarda en la RTC (clave ag) y app.py la retoma al
    volver: el reinicio no deja ese registro con menos muestras ni sin dato."""
    if paused or not config.SYNC_ENABLED or not wifi.connected():
        return False
    if (rec_ts + config.AGG_WINDOW_S) % config.SYNC_EVERY_S:
        return False
    return _send("hourly", agg)


def request_urgent(now_ts, agg=None):
    """Envío inmediato (alertas, fase 5): solo la cola de Telegram, siempre por
    reinicio. False si el límite de frecuencia lo impide (el mensaje sale en el
    envío horario)."""
    if paused or not config.SYNC_ENABLED:
        return False
    try:
        lu = int(rtcstate.read().get("lu") or 0)
    except ValueError:
        lu = 0
    if lu and now_ts - lu < config.SYNC_URGENT_MIN_S:
        log.info("sync", "envío urgente omitido: el anterior fue hace %d s", now_ts - lu)
        return False
    return _send("urgent", agg, lu=now_ts)


def request_manual():
    """Orden de tools/deploy.py sync: en vivo o por reinicio, según SYNC_MODE."""
    return _send("manual")
