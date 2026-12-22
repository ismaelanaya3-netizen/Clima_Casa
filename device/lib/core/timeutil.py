# timeutil.py — Tiempo en UTC (epoch Unix) y formato local. Lógica pura:
# corre igual en MicroPython v1.22.1 y en CPython (pruebas).
#
# ⚠ En MicroPython para ESP32 (v1.22) time.time() cuenta desde 2000-01-01,
# no desde 1970. Todo lo que se guarda o se publica usa epoch Unix: se suma
# EPOCH_OFFSET. El desfase se detecta, no se supone.
import time

EPOCH_OFFSET = 946684800 if time.gmtime(0)[0] == 2000 else 0

# Cualquier hora anterior se considera "sin hora válida" (NTP no sincronizó).
VALID_AFTER = 1735689600  # 2025-01-01T00:00:00Z


def is_valid(unix):
    return unix >= VALID_AFTER


def now_unix():
    """Epoch Unix UTC, o 0 si el reloj aún no tiene hora válida."""
    t = int(time.time()) + EPOCH_OFFSET
    return t if is_valid(t) else 0


def window_start(unix, window_s):
    if window_s <= 0:
        return unix
    return unix - unix % window_s


def civil(unix, offset_s=0):
    """(año, mes, día, hora, min, seg) de unix + offset_s."""
    return time.gmtime(unix + offset_s - EPOCH_OFFSET)[:6]


def weekday(unix, offset_s=0):
    """0 = lunes … 6 = domingo (igual en MicroPython y CPython)."""
    return time.gmtime(unix + offset_s - EPOCH_OFFSET)[6]


def yyyymmdd(unix, offset_s=0):
    y, m, d = civil(unix, offset_s)[:3]
    return y * 10000 + m * 100 + d


def format_iso(unix, offset_s=0):
    """'2026-12-15T08:05:00-05:00' (o con 'Z' si offset_s == 0)."""
    y, mo, d, h, mi, s = civil(unix, offset_s)
    base = "%04d-%02d-%02dT%02d:%02d:%02d" % (y, mo, d, h, mi, s)
    if offset_s == 0:
        return base + "Z"
    sign = "-" if offset_s < 0 else "+"
    a = -offset_s if offset_s < 0 else offset_s
    return base + "%s%02d:%02d" % (sign, a // 3600, (a % 3600) // 60)


def format_hms(unix, offset_s=0):
    h, mi, s = civil(unix, offset_s)[3:6]
    return "%02d:%02d:%02d" % (h, mi, s)
