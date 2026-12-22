# render.py — MODO ENVÍO (0.8.2): convierte los registros mínimos de la cola de
# Telegram en el texto de cada mensaje, justo antes de mandarlos.
#
# El modo normal (con BLE y web: poca memoria) solo deja en /tg_out/ un JSON
# corto (trigger.tg_put): el resumen de las 7:00/21:00 o de prueba con la
# batería y el último dato de cada sensor ({"s": {id: [bat, ts]}}), la alerta
# ({"t", "since", "ext"}) o el «ya bajó» ({"t", "since", "peak", "pts"}). Aquí,
# sin BLE ni web (~56 KB libres), se cargan los nombres, rangos plausibles y
# umbrales de /config.json, se lee la flash y se reemplaza cada registro por su
# texto (cadena JSON). Un registro que falla se deja: se reintenta en el envío
# siguiente (y la cola descarta lo que pasa de 2 días).
import json

import config
from alerts import outbox

CFG = "/config.json"


def _setup(cfg_path):
    """→ (canales BLE, canales RTD, umbrales, error de /config.json o None)."""
    from core.aggregate import layout
    from core.channels import Channels
    from core.settings import Settings

    ch = Channels(config.CHANNELS)
    s = Settings(cfg_path, ch, config.THRESHOLDS, config.PLAUSIBLE_C)
    _ok, err = s.load()
    ble, rtd = layout(ch)
    return ble, rtd, s.th, err


def one(name, spec, store, ble, rtd, th):
    """El texto de un registro de la cola."""
    from alerts import summary

    off = config.TZ_OFFSET_S
    ts, k = int(name.split("_")[0]), name[-1]
    if k in ("r", "p"):
        return summary.text(store, ble, rtd, th, ts, k == "p", spec.get("s"))
    if k == "a":
        return summary.alert_text(spec["t"], spec["since"], ts, spec.get("ext"), th, off)
    if k == "b":
        return summary.down_text(spec["t"], spec["peak"], spec["pts"], spec["since"], th, off)
    raise ValueError("tipo %s" % k)


def run(store, cfg_path=CFG, now=None):
    """Arma todo lo pendiente. → (n.º armados, último error o None)."""
    if now:
        outbox.prune(now)
    names = [n for n in outbox.pending() if outbox.is_spec(n)]
    if not names:
        return 0, None
    ble, rtd, th, err = _setup(cfg_path)
    if err:
        err = "config.json: %s" % err[:40]   # se arma igual con los valores de config.py
    n = 0
    for name in names:
        try:
            with open(outbox.path(name)) as f:
                spec = json.load(f)
            outbox.replace(name, one(name, spec, store, ble, rtd, th))
            n += 1
        except Exception as e:  # noqa: BLE001 — se reintenta en el envío siguiente
            err = "%s: %r" % (name, e)
            err = err[:80]
    return n, err
