# events.py — Bitácora PERSISTENTE (flash, /events.txt) de eventos que importan
# después de un reinicio o de una caída: entradas y salidas del modo seguro,
# KeyboardInterrupt, ruido en la UART del REPL, órdenes de tools/deploy.py.
# Pocas escrituras (una por evento, unas pocas por arranque como mucho); se
# conservan las últimas KEEP líneas. /api/status → "boot_events".
#
# Línea: "<epoch unix o 0> <segundos desde el arranque> <tipo> <detalle>".
# Epoch 0 = la tarjeta no tenía hora (tras un encendido la RTC empieza en 2000;
# sí la conserva tras machine.reset() y el WDT).
import time

PATH = "/events.txt"
KEEP = 30
_OFF = 946684800 if time.gmtime(0)[0] == 2000 else 0


def _read(path):
    try:
        with open(path) as f:
            return [ln for ln in f.read().split("\n") if ln.strip()]
    except (OSError, ValueError):
        return []


def add(kind, detail="", path=PATH, keep=KEEP, force=False):
    """Anota una línea. En un ciclo de reinicios (bootstate.quiet) solo lo forzado.
    Quien lo usa de vez en cuando lo importa y lo descarga después (core.lazy)."""
    from system import bootstate

    if bootstate.quiet and not force:
        return
    t = int(time.time()) + _OFF
    if t < 1600000000:
        t = 0
    try:
        up = time.ticks_ms() // 1000
    except AttributeError:  # CPython (pruebas)
        up = 0
    line = "%d %d %s %s" % (t, up, kind, str(detail).replace("\n", " ")[:90])
    lines = _read(path)[-(keep - 1):]
    lines.append(line)
    try:
        with open(path, "w") as f:
            f.write("\n".join(lines))
            f.write("\n")
    except OSError:
        pass


def recent(path=PATH):
    out = []
    for ln in _read(path):
        p = ln.split(" ", 3)
        try:
            out.append({"ts": int(p[0]) or None, "up": int(p[1]), "kind": p[2],
                        "detail": p[3] if len(p) > 3 else ""})
        except (ValueError, IndexError):
            pass                                  # línea cortada por un corte de energía
    return out
