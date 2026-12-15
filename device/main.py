# main.py — Arranque con MODO SEGURO.
#
# Esta tarjeta no tiene download mode: el REPL (mpremote/Thonny) es la ÚNICA
# vía para cambiar el código. Por eso la aplicación (y el watchdog, que en
# ESP32 no se puede detener) solo arrancan si:
#   - NO existe el archivo /safemode   (lo crea/borra tools/deploy.py), y
#   - el botón BOOT (GPIO0) NO está presionado.
# Además hay una ventana de 2 s al inicio para interrumpir con Ctrl-C.
#
# Si la aplicación termina con un error, se guarda en /lasterror.txt y se
# reinicia (machine.reset) a los 10 s.
import time

import machine
import os

PIN_BOOT = 0
SAFE_FLAG = "/safemode"
WINDOW_S = 2


def _safe_reason():
    try:
        os.stat(SAFE_FLAG)
        return "existe " + SAFE_FLAG
    except OSError:
        pass
    if machine.Pin(PIN_BOOT, machine.Pin.IN, machine.Pin.PULL_UP).value() == 0:
        return "botón BOOT presionado"
    return None


def _save_error(exc):
    import sys

    try:
        with open("/lasterror.txt", "w") as f:
            f.write("%d\n" % time.time())
            sys.print_exception(exc, f)
    except Exception:
        pass
    sys.print_exception(exc)


print("\n[main] clima-casa: %d s para Ctrl-C o BOOT (modo seguro)…" % WINDOW_S)
time.sleep(WINDOW_S)
reason = _safe_reason()

if reason:
    print("[main] MODO SEGURO (%s): la aplicación NO arranca. REPL libre." % reason)
    print("[main] Para salir: borrar %s y machine.reset() (o tools/deploy.py run)." % SAFE_FLAG)
else:
    try:
        import app

        app.run()
    except KeyboardInterrupt:
        print("[main] interrumpido (Ctrl-C). ⚠ El watchdog sigue activo: la tarjeta")
        print("[main] se reiniciará sola. Para trabajar en el REPL: tools/deploy.py safe")
    except Exception as e:  # noqa: BLE001 — cualquier error de la aplicación
        _save_error(e)
        print("[main] error en la aplicación; reinicio en 10 s")
        try:
            machine.RTC().memory(b"cc:crash")  # lo lee system/reset.py
        except Exception:
            pass
        time.sleep(10)
        machine.reset()
