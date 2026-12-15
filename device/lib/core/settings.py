# settings.py — Ajustes editables en caliente: /config.json (lógica pura).
#
# Se editan con POST /api/config (con token) y pisan los valores por defecto
# de config.py al arrancar:
#   canales:  nombre, MAC (solo BLE), offsets de calibración (T y, en BLE, H)
#             y rango plausible de T (t_min/t_max, °C; config.PLAUSIBLE_C)
#   umbrales: config.THRESHOLDS (colores del dashboard, "¿Ventilar?", alertas)
# Los canales (id, tipo, orden) no se agregan ni se quitan por aquí: definen
# el formato del registro de 5 min (storage.record).
#
# Un cambio se valida COMPLETO antes de aplicar nada: o entra todo o nada.
# El archivo se escribe en uno temporal y se renombra (un corte de energía
# deja el anterior o el nuevo, nunca uno a medias).
import json
import os

from core.channels import SENSOR_RANGE, format_mac, parse_mac

# Límites de cada umbral (mínimo, máximo).
RANGES = {
    "baby_amber": (10, 40), "baby_red": (10, 45), "adult_amber": (10, 40),
    "adult_red": (10, 45), "vent_margin": (0, 10),
    "alert_t_on": (10, 50), "alert_t_off": (10, 50), "alert_min_s": (0, 86400),
    "alert_cooldown_s": (0, 86400), "stale_alert_s": (60, 86400), "bat_low": (0, 100),
}
T_OFF_MAX = 10.0      # °C
H_OFF_MAX = 20.0      # %
NAME_MAX = 32
PLAUS_MIN_SPAN = 1


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("%s: debe ser un número" % what)
    if v < lo or v > hi:
        raise ValueError("%s: fuera de rango (%s a %s)" % (what, lo, hi))
    return v


class Settings:
    def __init__(self, path, channels, defaults, plausible=None):
        self.path = path
        self.channels = channels
        self.th = dict(defaults)
        self.saves = 0
        if plausible is None:
            return                     # se reconstruye en caliente: no tocar los canales
        for c in channels.items:
            lo, hi = plausible.get(c.id) or plausible.get(c.kind) or SENSOR_RANGE[c.kind]
            s_lo, s_hi = SENSOR_RANGE[c.kind]
            c.t_min = max(lo, s_lo)
            c.t_max = min(hi, s_hi)

    # ------------------------------------------------------------ validación

    def _check(self, d):
        """Valida un cambio. → lista de (acción, …) lista para aplicar."""
        if not isinstance(d, dict):
            raise ValueError("se espera un objeto JSON")
        ops = []
        th = dict(self.th)
        for k, v in (d.get("thresholds") or {}).items():
            if k not in RANGES:
                raise ValueError("umbral desconocido: %s" % k)
            lo, hi = RANGES[k]
            th[k] = _num(v, lo, hi, k)
        if th["baby_red"] <= th["baby_amber"]:
            raise ValueError("baby_red debe ser mayor que baby_amber")
        if "adult_red" in th and "adult_amber" in th and th["adult_red"] <= th["adult_amber"]:
            raise ValueError("adult_red debe ser mayor que adult_amber")
        if th["alert_t_off"] >= th["alert_t_on"]:
            raise ValueError("alert_t_off debe ser menor que alert_t_on (histéresis)")
        ops.append(("th", th))
        macs = {}
        for c in self.channels.items:
            if c.mac is not None:
                macs[c.mac] = c.id
        for cid, ch in (d.get("channels") or {}).items():
            i = self.channels.index_of(cid)
            if i < 0:
                raise ValueError("canal desconocido: %s" % cid)
            if not isinstance(ch, dict):
                raise ValueError("%s: se espera un objeto" % cid)
            c = self.channels.items[i]
            if "name" in ch:
                n = ch["name"]
                if not isinstance(n, str) or not n.strip() or len(n) > NAME_MAX:
                    raise ValueError("%s.name: texto de 1 a %d caracteres" % (cid, NAME_MAX))
                ops.append(("name", c, n.strip()))
            if "mac" in ch:
                if c.kind != "ble":
                    raise ValueError("%s: solo los canales BLE tienen MAC" % cid)
                m = ch["mac"]
                mac = None
                if m:
                    mac = parse_mac(m) if isinstance(m, str) else None
                    if mac is None:
                        raise ValueError("%s.mac: formato A4:C1:38:12:34:56" % cid)
                    other = macs.get(mac)
                    if other is not None and other != cid:
                        raise ValueError("%s.mac: ya está asignada a %s" % (cid, other))
                if c.mac is not None and macs.get(c.mac) == cid:
                    del macs[c.mac]
                if mac is not None:
                    macs[mac] = cid
                ops.append(("mac", c, mac))
            if "t_off" in ch:
                v = _num(ch["t_off"], -T_OFF_MAX, T_OFF_MAX, cid + ".t_off")
                ops.append(("t_off", c, int(round(v * 100))))
            if "h_off" in ch:
                if c.kind != "ble":
                    raise ValueError("%s: las PT100 no miden humedad" % cid)
                v = _num(ch["h_off"], -H_OFF_MAX, H_OFF_MAX, cid + ".h_off")
                ops.append(("h_off", c, int(round(v * 100))))
            if "t_min" in ch or "t_max" in ch:
                s_lo, s_hi = SENSOR_RANGE[c.kind]
                lo = _num(ch.get("t_min", c.t_min), s_lo, s_hi, cid + ".t_min")
                hi = _num(ch.get("t_max", c.t_max), s_lo, s_hi, cid + ".t_max")
                if hi - lo < PLAUS_MIN_SPAN:
                    raise ValueError("%s: t_max debe superar a t_min en al menos %d °C"
                                     % (cid, PLAUS_MIN_SPAN))
                ops.append(("plaus", c, lo, hi))
        return ops

    def _apply(self, ops):
        for op in ops:
            k = op[0]
            if k == "th":
                self.th = op[1]
            elif k == "name":
                op[1].name = op[2]
            elif k == "mac":
                self.channels.set_mac(op[1].id, op[2])
            elif k == "t_off":
                op[1].t_offset_c100 = op[2]
            elif k == "h_off":
                op[1].h_offset_p100 = op[2]
            elif k == "plaus":
                op[1].t_min, op[1].t_max = op[2], op[3]

    def update(self, d, save=True):
        """Valida y aplica un cambio parcial. Lanza ValueError si no es válido."""
        self._apply(self._check(d))
        if save:
            self.save()

    # ------------------------------------------------------------ archivo

    def as_dict(self):
        chans = {}
        for c in self.channels.items:
            o = {"name": c.name, "t_off": c.t_offset_c100 / 100}
            if c.t_min is not None:
                o["t_min"] = c.t_min
                o["t_max"] = c.t_max
            if c.kind == "ble":
                o["mac"] = format_mac(c.mac) if c.mac is not None else ""
                o["h_off"] = c.h_offset_p100 / 100
            chans[c.id] = o
        return {"v": 1, "channels": chans, "thresholds": self.th}

    def load(self):
        """Carga /config.json. → (aplicado, error). Un archivo inválido se ignora
        entero (quedan los valores de config.py) y se informa el error."""
        try:
            with open(self.path) as f:
                d = json.load(f)
        except OSError:
            return False, None          # no existe: valores por defecto
        except ValueError as e:
            return False, "JSON inválido: %s" % e
        # Canales o umbrales que ya no existen en config.py se ignoran.
        chans = d.get("channels") or {}
        d["channels"] = {k: v for k, v in chans.items() if self.channels.index_of(k) >= 0}
        th = d.get("thresholds") or {}
        d["thresholds"] = {k: v for k, v in th.items() if k in RANGES}
        try:
            self.update(d, save=False)
        except ValueError as e:
            return False, str(e)
        return True, None

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.as_dict(), f)
        try:
            os.remove(self.path)
        except OSError:
            pass
        os.rename(tmp, self.path)
        self.saves += 1
