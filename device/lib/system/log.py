# log.py — Logs por serial con niveles + anillo con los últimos N eventos
# (visibles en /api/status). Uso: log.info("wifi", "conectado %s", ip)
import config
from core import clock, timeutil

ERROR, WARN, INFO, DEBUG = 0, 1, 2, 3
_NAMES = "EWID"
level = INFO

_ring = [None] * config.LOG_RING
_head = 0
_count = 0
total = 0


def _write(lvl, tag, fmt, args):
    global _head, _count, total
    if lvl > level:
        return
    try:
        msg = fmt % args if args else fmt
    except (TypeError, ValueError):
        msg = fmt
    msg = "[%s] %s" % (tag, msg)
    up = clock.uptime_s()
    ts = timeutil.now_unix()
    if ts:
        print(timeutil.format_hms(ts, config.TZ_OFFSET_S), _NAMES[lvl], msg)
    else:
        print("+%ds" % up, _NAMES[lvl], msg)
    _ring[_head] = (up, ts, lvl, msg[:160])
    _head = (_head + 1) % len(_ring)
    if _count < len(_ring):
        _count += 1
    total += 1


def error(tag, fmt, *args):
    _write(ERROR, tag, fmt, args)


def warn(tag, fmt, *args):
    _write(WARN, tag, fmt, args)


def info(tag, fmt, *args):
    _write(INFO, tag, fmt, args)


def debug(tag, fmt, *args):
    _write(DEBUG, tag, fmt, args)


def events():
    """Lista de (uptime_s, epoch_unix, nivel, mensaje), del más antiguo al más reciente."""
    n = len(_ring)
    first = (_head - _count) % n
    return [_ring[(first + i) % n] for i in range(_count)]


def level_name(lvl):
    return _NAMES[lvl]
