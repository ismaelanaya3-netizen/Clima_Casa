# boot.py — Se ejecuta antes de main.py (y en CADA soft reset, también el que
# hace mpremote al entrar al raw REPL). Intencionalmente mínimo: cualquier
# error aquí dejaría la tarjeta sin aplicación, y sin download mode el REPL es
# la única vía de acceso. La lógica de arranque está en main.py.
import micropython

# Ctrl-C desactivado desde el arranque (ruido en RX0 sin USB; ver main.py).
# El REPL/raw REPL lo reactiva por su cuenta al ejecutar cada orden.
micropython.kbd_intr(-1)

# Firmware propio (0.7.0): lib/, app y appboot van congelados (.frozen) y /lib
# NO puede reemplazarlos (sys.path = ['', '.frozen', '/lib']). Para un arreglo
# sin reflashear, tools/deploy.py hotfix copia los .mpy a /lib y crea
# /lib/.override: entonces /lib va ANTES que .frozen. Un app.mpy en la raíz ya
# tiene prioridad ('' va primero). Con el firmware genérico no cambia nada.
try:
    import os
    import sys

    os.stat("/lib/.override")
    sys.path.remove("/lib")
    sys.path.insert(sys.path.index(".frozen") if ".frozen" in sys.path else 1, "/lib")
    print("[boot] /lib/.override: /lib antes que el firmware congelado")
except (OSError, ValueError):
    pass

# LO PRIMERO (antes de WiFi/BLE): motivo de este arranque, etapa a la que llegó
# el anterior y contador de arranques → /events.txt (una línea) y RTC.
# Un ciclo de reinicios activa el modo degradado (ver system/bootinfo.py).
try:
    from system import bootinfo

    bootinfo.record()
except Exception as e:  # noqa: BLE001 — nunca impide arrancar
    print("[boot] sin registro de arranque: %r" % e)
# El resultado queda en system/bootstate (~1 KB); bootinfo, bootview y events (~6 KB de
# código) se descargan: el montón que se agranda al arrancar no vuelve a ESP-IDF.
try:
    from core.lazy import unload

    unload("system.bootinfo")
    unload("system.bootview")
    unload("system.events")
except Exception as e:  # noqa: BLE001
    print("[boot] %r" % e)

import gc

gc.collect()
# Recolectar cada 8 KB asignados (antes de importar la app): menos basura
# acumulada y menos fragmentación. El montón de Python (56 KB iniciales) solo
# crece si una asignación falla tras recolectar, y entonces toma +56 KB de
# ESP-IDF que no devuelve. app.py reaplica config.GC_THRESHOLD_BYTES.
try:
    gc.threshold(8192)
except Exception:
    pass

# Modo seguro en curso (plazo sd= en la RTC): un soft reset borró su Timer;
# se recrea con el mismo plazo para que la vuelta automática siga en pie.
try:
    import machine

    if b"sd=" in bytes(machine.RTC().memory()):
        from system import safemode

        safemode.rearm()
except Exception:
    pass
