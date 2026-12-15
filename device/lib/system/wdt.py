# wdt.py — Watchdog de hardware.
#
# ⚠ En ESP32 (MicroPython 1.22) el WDT NO se puede detener y sobrevive al
# soft reboot (Ctrl-D). Solo se inicia desde app.run(), es decir, después del
# punto de modo seguro de main.py. Timeout ≥ 60 s porque requests (fase 5) es
# bloqueante; además feed() se llama antes y después de cada llamada
# bloqueante.
import machine

_wdt = None


def start(timeout_ms):
    global _wdt
    if _wdt is None:
        _wdt = machine.WDT(timeout=timeout_ms)


def feed():
    if _wdt is not None:
        _wdt.feed()


def active():
    return _wdt is not None
