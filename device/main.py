# main.py — Arranque con MODO SEGURO.
#
# Esta tarjeta no tiene download mode: el REPL (mpremote/Thonny) es la ÚNICA
# vía para cambiar el código. Por eso la aplicación (y el watchdog, que en
# ESP32 no se puede detener) solo arrancan si:
#   - NO existe el archivo /safemode   (lo crea/borra tools/deploy.py), y
#   - el botón BOOT (GPIO0) NO está presionado.
# Además hay una ventana de 2 s al inicio para interrumpir con Ctrl-C.
#
# MODO ENVÍO: si la memoria RTC trae sync=1, se BORRA la marca (y se deja
# risk=sync) antes de intentar nada y se corre sync/runner.py en vez de la
# aplicación: pase lo que pase (éxito, error, cuelgue o WDT), el siguiente
# arranque es normal.
#
# Si la aplicación termina con un error, se guarda en /lasterror.txt, se anota
# why=crash en la RTC y se reinicia (machine.reset) a los 10 s.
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


def _sync_requested():
    try:
        from system import rtcstate

        if rtcstate.read().get("sync") != "1":
            return False
        # ANTES de intentar el envío; why (sync_req) se borra para que un cuelgue
        # o el WDT se informen como hard@sync… / wdt@sync…
        rtcstate.update(sync=None, why=None, risk="sync")
        return True
    except Exception:  # noqa: BLE001
        return False


def _fail(why, exc):
    _save_error(exc)
    print("[main] error (%s); reinicio en 10 s" % why)
    try:
        from system import rtcstate

        rtcstate.update(why=why, risk=None)
    except Exception:  # noqa: BLE001
        pass
    time.sleep(10)
    machine.reset()


print("\n[main] clima-casa: %d s para Ctrl-C o BOOT (modo seguro)…" % WINDOW_S)
time.sleep(WINDOW_S)
reason = _safe_reason()

if reason:
    try:
        from system import rtcstate

        rtcstate.update(sync=None)    # un envío pendiente no espera al modo seguro
    except Exception:  # noqa: BLE001
        pass
    print("[main] MODO SEGURO (%s): la aplicación NO arranca. REPL libre." % reason)
    print("[main] Para salir: borrar %s y machine.reset() (o tools/deploy.py run)." % SAFE_FLAG)
elif _sync_requested():
    try:
        from sync import runner

        runner.run()          # termina con machine.reset()
    except Exception as e:  # noqa: BLE001
        _fail("sync_crash", e)
else:
    try:
        import app

        app.run()
    except KeyboardInterrupt:
        print("[main] interrumpido (Ctrl-C). ⚠ El watchdog sigue activo: la tarjeta")
        print("[main] se reiniciará sola. Para trabajar en el REPL: tools/deploy.py safe")
    except Exception as e:  # noqa: BLE001 — cualquier error de la aplicación
        _fail("crash", e)
