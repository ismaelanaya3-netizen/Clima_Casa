# clock.py — Reloj monotónico en ms que NO se desborda.
#
# time.ticks_ms() de MicroPython da la vuelta (~12,4 días en ESP32). Este
# módulo acumula ticks_diff en un entero de Python (sin límite), así el resto
# del código resta milisegundos directamente. update() debe llamarse al menos
# una vez cada pocos días; app.py lo llama cada segundo.
import time

try:
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
except AttributeError:  # CPython (pruebas)
    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b

_last = _ticks_ms()
_ms = 0


def update():
    global _last, _ms
    now = _ticks_ms()
    _ms += _ticks_diff(now, _last)
    _last = now
    return _ms


def ms():
    """Milisegundos desde el arranque (monotónico)."""
    return update()


def uptime_s():
    return update() // 1000
