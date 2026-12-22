# engine.py — Alerta «cuna muy caliente» (fase 5, 0.8.0). Lógica pura (Engine)
# + el lado del modo normal (feed), que app.py llama con cada muestra.
#
# Reglas (umbrales en config.THRESHOLDS / POST /api/config):
#   - se activa con T del canal config.BABY_ID ≥ alert_t_on sostenida
#     alert_min_s (una muestra sin dato válido no corta la cuenta);
#   - se libera con T < alert_t_off (histéresis) y entonces avisa «ya bajó»;
#   - entre dos avisos de alerta, al menos alert_cooldown_s (una que se activa
#     antes queda activa sin aviso, y su «ya bajó» tampoco se manda);
#   - silencio de QUIET_START_H a QUIET_END_H (hora local): no se manda nada; lo
#     que pasa en ese tramo va a /alerts.json y sale en el resumen de las 7:00.
#     Una alerta que sigue activa a las 06:00 NO se avisa entonces: solo el
#     resumen de las 7:00 la menciona (y desde ahí su «ya bajó» sí se manda).
# Estado en la memoria RTC (clave al): sobrevive al reinicio del envío horario.
# 0.8.1: el módulo no queda residente: app.py lo importa solo cuando la cuna
# está ≥ alert_t_on o hay algo en curso y lo descarga después; cada carga
# relee el estado de la RTC.
import config
from core import timeutil

SIL_FILE = "/alerts.json"
SIL_MAX = 8


def quiet(ts, off=None):
    h = timeutil.civil(ts, config.TZ_OFFSET_S if off is None else off)[3]
    a, b = config.QUIET_START_H, config.QUIET_END_H
    return (h >= a or h < b) if a > b else a <= h < b


class Engine:
    def __init__(self):
        self.on = 0        # alerta activa
        self.told = 0      # el usuario ya lo sabe (aviso o resumen)
        self.since = 0     # desde cuándo está ≥ t_on (0 = por debajo)
        self.last = 0      # último aviso de alerta (cooldown)
        self.peak = 0      # T máx (c100) mientras está activa
        self.peak_ts = 0

    def dump(self):
        return "%d.%d.%d.%d.%d.%d" % (self.on, self.told, self.since, self.last, self.peak,
                                      self.peak_ts)

    def load(self, text):
        try:
            v = [int(x) for x in (text or "").split(".")]
            self.on, self.told, self.since, self.last, self.peak, self.peak_ts = v
        except ValueError:
            pass                        # vacío o de otra versión: estado inicial

    def step(self, ts, t, th, off=None):
        """t: T de la cuna (c100) o None. → lista de (tipo, ts, t_c100, desde):
        "alerta", "bajo" (avisos) o "sil_a", "sil_b" (silenciados)."""
        if t is None:
            return []
        q = quiet(ts, off)
        if self.on:
            if t > self.peak:
                self.peak, self.peak_ts = t, ts
            if t >= int(round(th["alert_t_off"] * 100)):
                return []
            self.on = 0
            since, self.since = self.since, 0
            if not self.told:
                return []
            return [("sil_b" if q else "bajo", ts, t, since)]
        if t < int(round(th["alert_t_on"] * 100)):
            self.since = 0
            return []
        if not self.since:
            self.since = ts
        if ts - self.since < th["alert_min_s"]:
            return []
        self.on, self.peak, self.peak_ts = 1, t, ts
        if q:
            self.told = 0
            return [("sil_a", ts, t, self.since)]
        if self.last and ts - self.last < th["alert_cooldown_s"]:
            self.told = 0
            return []
        self.told, self.last = 1, ts
        return [("alerta", ts, t, self.since)]


# ---------------------------------------------------------------- modo normal

E = None


def _engine():
    global E
    if E is None:
        from system import rtcstate

        E = Engine()
        E.load(rtcstate.read().get("al"))
    return E


def _save(e):
    from system import rtcstate

    rtcstate.update(al=e.dump())


def silenced(clear=False):
    """Lista [[tipo, ts, t_c100], …] de /alerts.json (clear: la vacía)."""
    import json
    import os

    try:
        with open(SIL_FILE) as f:
            out = json.load(f)
    except (OSError, ValueError):
        out = []
    if clear and out:
        try:
            os.remove(SIL_FILE)
        except OSError:
            pass
    return out


def _silence(kind, ts, t):
    import json

    lst = silenced()[-(SIL_MAX - 1):] + [[kind[-1], ts, t]]
    with open(SIL_FILE, "w") as f:
        json.dump(lst, f)


def feed(ts, t, th, ext=None, agg=None):
    """Una muestra del canal de la cuna (c100 ya con offset y dentro del rango
    plausible, o None). Encola avisos y pide el envío urgente si toca."""
    e = _engine()
    before = e.dump()
    evs = e.step(ts, t, th)
    if e.dump() != before:
        _save(e)
    for kind, ets, et, since in evs:
        if kind.startswith("sil_"):
            _silence(kind, ets, et)
            continue
        if not config.TG_ENABLED:
            continue
        from alerts import outbox, summary
        from core.lazy import unload

        if kind == "alerta":
            text = summary.alert_text(et, since, ets, ext, th, config.TZ_OFFSET_S)
        else:
            text = summary.down_text(et, e.peak, e.peak_ts, since, th, config.TZ_OFFSET_S)
        unload("alerts.summary")
        outbox.put(ets, kind[0], text)
        from sync import trigger

        trigger.request_urgent(ets, agg)


def mark_told():
    """El resumen ya mencionó la alerta activa: su «ya bajó» se mandará."""
    e = _engine()
    if e.on and not e.told:
        e.told = 1
        _save(e)


def state():
    e = _engine()
    return {"on": bool(e.on), "told": bool(e.told), "since": e.since or None,
            "peak": e.peak / 100 if e.on else None, "peak_ts": e.peak_ts if e.on else None,
            "last_alert": e.last or None}
