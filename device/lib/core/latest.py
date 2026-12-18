# latest.py — Vista "último valor por canal" para /api/latest (lógica pura).
#
# Formato v1 (estable: lo consume el canal Roku "Clima TV"). Se pueden AGREGAR
# campos; quitar o renombrar exige subir "v".
#
# {
#   "v": 1,
#   "ts": 1765684800,            # epoch Unix UTC; null si aún no hay hora
#   "uptime_s": 1234,
#   "channels": [                # siempre las 8 claves; dato faltante = null
#     {"id": "hab_principal", "name": "Habitación principal (cuna)", "t": 27.84, "h": 61.2,
#      "bat": 92, "rssi": -71, "age_s": 45, "ok": true}, …
#   ],
#   "delta_ext": {"hab_principal": 3.74},   # canal − exterior, solo canales ok
#   "unassigned": [{"mac": "A4:C1:38:12:34:56", "t": 25.31, "h": 57.9,
#                   "bat": 100, "rssi": -62, "age_s": 3}]
# }
from core.channels import format_mac

FORMAT_VERSION = 1


class RtdSample:
    """Lectura de una PT100 (la produce rtd/ en la fase M2)."""

    def __init__(self, valid=False, temp_c100=0, last_ms=0):
        self.valid = valid
        self.temp_c100 = temp_c100
        self.last_ms = last_ms
        self.suspect = False    # la última lectura fue un salto brusco (core/jump.py)


def _t(c100):
    return None if c100 is None else round(c100 / 100, 2)


def _h(p100):
    return None if p100 is None else round(p100 / 100, 1)


def _clamp_h(p100):
    if p100 is None:
        return None
    return 0 if p100 < 0 else (10000 if p100 > 10000 else p100)


def _channel(c, table, rtd, now_ms, stale_s):
    o = {"id": c.id, "name": c.name, "t": None, "h": None, "bat": None,
         "rssi": None, "age_s": None, "ok": False}
    if c.kind == "ble":
        s = table.get(c.mac) if c.mac is not None else None
        if s is not None:
            o["rssi"] = s.rssi
            o["bat"] = s.battery
            if s.temp_c100 is not None:
                o["t"] = _t(s.temp_c100 + c.t_offset_c100)
            if s.hum_p100 is not None:
                o["h"] = _h(_clamp_h(s.hum_p100 + c.h_offset_p100))
            if s.temp_c100 is not None or s.hum_p100 is not None:
                o["age_s"] = (now_ms - s.last_value_ms) // 1000
    elif rtd is not None and c.rtd_index is not None and c.rtd_index < len(rtd):
        r = rtd[c.rtd_index]
        if r.valid:
            o["t"] = _t(r.temp_c100 + c.t_offset_c100)
            o["age_s"] = (now_ms - r.last_ms) // 1000
    o["ok"] = o["t"] is not None and o["age_s"] is not None and o["age_s"] <= stale_s
    src = (table.get(c.mac) if c.mac is not None else None) if c.kind == "ble" else (
        rtd[c.rtd_index] if rtd is not None and c.rtd_index is not None
        and c.rtd_index < len(rtd) else None)
    if src is not None and getattr(src, "suspect", False):
        o["suspect"] = True     # campo agregado (v1 estable): solo aparece si es True
    elif src is not None and (getattr(src, "confirming", False)
                              or getattr(src, "health", None) == "confirming"):
        o["confirming"] = True  # 0.6.1: sin referencia, esperando lecturas coherentes
    return o


def build_latest(channels, table, rtd, now_ms, ts_unix, uptime_s, stale_s, exterior_id):
    """Arma el dict de /api/latest. rtd: lista de RtdSample o None."""
    chans = [_channel(c, table, rtd, now_ms, stale_s) for c in channels.items]

    deltas = {}
    ext = None
    for o in chans:
        if o["id"] == exterior_id:
            ext = o
    if ext is not None and ext["ok"]:
        for o in chans:
            if o is not ext and o["ok"]:
                deltas[o["id"]] = round(o["t"] - ext["t"], 2)

    unassigned = []
    for s in table.values():
        if channels.by_mac(s.mac) is not None:
            continue
        unassigned.append({
            "mac": format_mac(s.mac),
            "t": _t(s.temp_c100),
            "h": _h(s.hum_p100),
            "bat": s.battery,
            "rssi": s.rssi,
            "age_s": (now_ms - s.last_rx_ms) // 1000,
        })

    return {
        "v": FORMAT_VERSION,
        "ts": ts_unix if ts_unix else None,
        "uptime_s": uptime_s,
        "channels": chans,
        "delta_ext": deltas,
        "unassigned": unassigned,
    }
