# record.py — Registro binario de 5 min (lógica pura, igual en CPython).
#
# Little-endian, sin relleno. Con 7 canales BLE y 2 PT100 mide 29 B:
#   uint32  ts      inicio de la ventana, epoch Unix UTC
#   por cada canal BLE (orden de config.CHANNELS):
#     int16  T      centésimas de °C          (-32768 = sin dato)
#     uint8  H      humedad en pasos de 0,5 % (0..200; 0xFF = sin dato)
#   por cada PT100 (orden de config.CHANNELS):
#     int16  T      centésimas de °C          (-32768 = sin dato)
# Los valores ya llevan la calibración (offsets) aplicada, igual que /api/latest.
import struct

T_NONE = -32768
H_NONE = 0xFF


def size(n_ble, n_rtd):
    return 4 + 3 * n_ble + 2 * n_rtd


def _fmt(n_ble, n_rtd):
    return "<I" + "hB" * n_ble + "h" * n_rtd


def _t(v):
    if v is None:
        return T_NONE
    return -32767 if v < -32767 else (32767 if v > 32767 else int(v))


def _h(p100):
    """Centésimas de % → pasos de 0,5 % (redondeo al más cercano)."""
    if p100 is None:
        return H_NONE
    v = (int(p100) + 25) // 50
    return 0 if v < 0 else (200 if v > 200 else v)


def pack(ts, t_ble, h_ble, t_rtd):
    vals = [ts]
    for i in range(len(t_ble)):
        vals.append(_t(t_ble[i]))
        vals.append(_h(h_ble[i]))
    for v in t_rtd:
        vals.append(_t(v))
    return struct.pack(_fmt(len(t_ble), len(t_rtd)), *vals)


def unpack(buf, n_ble, n_rtd):
    """→ (ts, [T c100 | None], [H p100 | None], [T c100 | None])."""
    v = struct.unpack(_fmt(n_ble, n_rtd), buf)
    t_ble, h_ble = [], []
    for i in range(n_ble):
        t = v[1 + 2 * i]
        h = v[2 + 2 * i]
        t_ble.append(None if t == T_NONE else t)
        h_ble.append(None if h == H_NONE else h * 50)
    t_rtd = [None if t == T_NONE else t for t in v[1 + 2 * n_ble:]]
    return v[0], t_ble, h_ble, t_rtd


def ts_of(buf):
    return struct.unpack_from("<I", buf, 0)[0]
