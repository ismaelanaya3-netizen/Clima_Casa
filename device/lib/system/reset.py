# reset.py — Motivo del último reinicio y reinicio controlado.
#
# machine.reset_cause() da el motivo de hardware. El motivo propio de la
# aplicación (memoria baja, despliegue…) se guarda en la memoria RTC, que
# sobrevive a machine.reset() pero no a un corte de energía.
import machine

_CAUSES = {}
for _name in ("PWRON_RESET", "HARD_RESET", "WDT_RESET", "DEEPSLEEP_RESET", "SOFT_RESET"):
    _v = getattr(machine, _name, None)
    if _v is not None:
        _CAUSES[_v] = _name.lower().replace("_reset", "")

_PREFIX = b"cc:"
hw = "unknown"
app = "none"


def begin():
    """Leer y limpiar el motivo. Llamar al inicio de app.run()."""
    global hw, app
    hw = _CAUSES.get(machine.reset_cause(), "unknown(%d)" % machine.reset_cause())
    try:
        rtc = machine.RTC()
        mem = rtc.memory()
        if mem.startswith(_PREFIX):
            app = mem[len(_PREFIX):].decode()
        rtc.memory(b"")
    except Exception:  # noqa: BLE001 — la memoria RTC es opcional
        pass


def unexpected():
    """True si el reinicio anterior fue anómalo (para avisar por Telegram)."""
    return hw == "wdt" or app in ("mem_low", "crash")


def restart(why):
    """Guarda el motivo y reinicia con machine.reset() (no retorna)."""
    try:
        machine.RTC().memory(_PREFIX + why.encode())
    except Exception:  # noqa: BLE001
        pass
    from system import log

    log.warn("sys", "reinicio controlado: %s", why)
    import time

    time.sleep_ms(200)
    machine.reset()
