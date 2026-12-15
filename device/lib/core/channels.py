# channels.py — Puntos de medición (lógica pura).
#
# Se cargan desde config.CHANNELS. Cada canal BLE tiene una MAC (6 bytes, en
# orden de lectura: A4:C1:38:… → b'\xa4\xc1\x38…'); cada canal RTD, el índice
# de su MAX31865. Los offsets de calibración llegan en la fase 4
# (config.json); por ahora valen 0.


# Rango del SENSOR (°C): el rango plausible de cada canal (core.settings) debe caber aquí.
SENSOR_RANGE = {"ble": (0, 60), "rtd": (-40, 125)}


def parse_mac(text):
    """'A4:C1:38:12:34:56' o 'a4-c1-…' → bytes de 6; None si es inválida o vacía."""
    if not text:
        return None
    parts = text.replace("-", ":").split(":")
    if len(parts) != 6:
        return None
    out = bytearray(6)
    try:
        for i, p in enumerate(parts):
            if len(p) != 2:
                return None
            out[i] = int(p, 16)
    except ValueError:
        return None
    return bytes(out)


def format_mac(mac):
    return ":".join("%02X" % b for b in mac)


class Channel:
    def __init__(self, cid, name, kind, source):
        self.id = cid
        self.name = name
        self.kind = kind            # "ble" | "rtd"
        self.mac = parse_mac(source) if kind == "ble" else None
        self.rtd_index = source if kind == "rtd" else None
        self.t_offset_c100 = 0      # calibración (fase 4)
        self.h_offset_p100 = 0
        self.t_min = None           # rango plausible (°C); lo fija core.settings
        self.t_max = None


class Channels:
    def __init__(self, defs):
        self.items = [Channel(*d) for d in defs]
        self._by_mac = {}
        for c in self.items:
            if c.mac is not None:
                self._by_mac[c.mac] = c

    def __len__(self):
        return len(self.items)

    def index_of(self, cid):
        for i, c in enumerate(self.items):
            if c.id == cid:
                return i
        return -1

    def by_mac(self, mac):
        return self._by_mac.get(mac)

    def set_mac(self, cid, mac):
        """Asigna (o quita con None) la MAC de un canal BLE."""
        i = self.index_of(cid)
        if i < 0 or self.items[i].kind != "ble":
            return False
        c = self.items[i]
        if c.mac is not None:
            self._by_mac.pop(c.mac, None)
        c.mac = mac
        if mac is not None:
            self._by_mac[mac] = c
        return True
