# main.py — Arranque con MODO SEGURO.
#
# Esta tarjeta no tiene download mode: el REPL (mpremote/Thonny) es la ÚNICA
# vía para cambiar el código. Por eso la aplicación (y el watchdog, que en
# ESP32 no se puede detener) solo arrancan si:
#   - NO existe el archivo /safemode   (lo crea/borra tools/deploy.py),
#   - el botón BOOT (GPIO0) NO está presionado (≥ 1 s seguido) al terminar la
#     ventana de 2 s, y
#   - tools/deploy.py no envió la orden de modo seguro (system/console.py).
#
# Ctrl-C DESACTIVADO (micropython.kbd_intr(-1)) desde la primera línea: sin
# USB, RX0 flota y el ruido traía 0x03 que detenían la app o, en la ventana de
# arranque, dejaban la tarjeta en el REPL sin app ni WDT para siempre. Ningún
# byte de la UART detiene nada; solo la orden exacta de deploy.py (17 bytes).
#
# El modo seguro vuelve solo al modo normal a los 10 min si nadie se conecta
# (system/safemode.py). Cada entrada queda en /events.txt (→ /api/status).
#
# MODO ENVÍO: si la memoria RTC trae sync=1, se BORRA la marca (y se deja
# risk=sync) antes de intentar nada y se corre sync/runner.py en vez de la
# aplicación: pase lo que pase (éxito, error, cuelgue o WDT), el siguiente
# arranque es normal.
#
# Si la aplicación termina con un error (o un KeyboardInterrupt, que ya no
# debería ocurrir), se guarda en /lasterror.txt, se anota why=<motivo> en la
# RTC y se reinicia (machine.reset) a los 10 s: main.py nunca termina en el
# REPL salvo en modo seguro.
try:
    import micropython

    micropython.kbd_intr(-1)
except KeyboardInterrupt:      # un 0x03 que llegó justo antes de desactivarlo
    import micropython

    micropython.kbd_intr(-1)

import time

import machine
import os

PIN_BOOT = 0
SAFE_FLAG = "/safemode"
WINDOW_S = 2
BOOT_HOLD_MS = 1000


def _led(v):
    try:
        import config

        machine.Pin(config.PIN_LED, machine.Pin.OUT).value(v if config.LED_ACTIVE_HIGH else 1 - v)
    except Exception:  # noqa: BLE001
        pass


def _event(kind, detail):
    try:
        from system import events

        events.add(kind, detail)
    except Exception:  # noqa: BLE001
        pass


def _window():
    """Ventana de arranque: LED fijo, escucha la orden de deploy.py. → (orden, matcher)."""
    _led(1)
    m = None
    try:
        from system import console

        m = console.Matcher()
        read = console.reader()
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < WINDOW_S * 1000:
            b = read()
            if b < 0:
                time.sleep_ms(20)
            elif m.byte(b) == "safe":
                return "safe", m
    except Exception:  # noqa: BLE001 — sin console: solo la espera
        time.sleep(WINDOW_S)
    return None, m


def _safe_reason(order):
    if order == "safe":
        # También /safemode: si la tarjeta se reinicia otra vez (p. ej. al cerrar
        # el puerto con un adaptador que pulsa EN) sigue en modo seguro.
        try:
            with open(SAFE_FLAG, "w") as f:
                f.write("deploy")
        except OSError:
            pass
        return "orden de tools/deploy.py"
    try:
        os.stat(SAFE_FLAG)
        return "existe " + SAFE_FLAG
    except OSError:
        pass
    # BOOT debe estar presionado de forma SOSTENIDA ≥ BOOT_HOLD_MS: un nivel bajo
    # momentáneo (ruido, fuente que arranca) no deja la tarjeta en modo seguro.
    pin = machine.Pin(PIN_BOOT, machine.Pin.IN, machine.Pin.PULL_UP)
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < BOOT_HOLD_MS:
        if pin.value():
            return None
        time.sleep_ms(20)
    return "botón BOOT presionado ≥ %d s" % (BOOT_HOLD_MS // 1000)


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


def _leave_safe_state():
    """Modo normal/envío: sin plazo de modo seguro pendiente (ver safemode.py)."""
    try:
        if b"sd=" in bytes(machine.RTC().memory()):
            from system import safemode

            safemode.stop()
    except Exception:  # noqa: BLE001
        pass


def _stage(name):
    try:
        from system import rtcstate

        rtcstate.update(sg=name)
    except Exception:  # noqa: BLE001
        pass


def _main():
    print("\n[main] clima-casa: %d s para BOOT (modo seguro)…" % WINDOW_S)
    order, m = _window()
    if m is not None and m.rx:
        print("[main] UART: %d bytes en la ventana (%d Ctrl-C), ignorados" % (m.rx, m.ctrl_c))
        if order is None:
            _event("uart_rx_boot", "%d bytes, %d Ctrl-C (ignorados)" % (m.rx, m.ctrl_c))
    reason = _safe_reason(order)

    if reason:
        _stage("safe")
        try:
            from system import rtcstate

            rtcstate.update(sync=None)    # un envío pendiente no espera al modo seguro
        except Exception:  # noqa: BLE001
            pass
        left = None
        try:
            from system import safemode

            left = safemode.start(reason)
        except Exception as e:  # noqa: BLE001
            print("[main] ⚠ sin vuelta automática: %r" % e)
        print("[main] MODO SEGURO (%s): la aplicación NO arranca. REPL libre." % reason)
        if left is not None:
            print("[main] Vuelve SOLO al modo normal en %d s si nadie se conecta."
                  " Para quedarse: from system import safemode; safemode.hold()" % left)
        print("[main] Para salir ya: tools/deploy.py run (borra %s y reinicia)." % SAFE_FLAG)
        micropython.kbd_intr(3)       # al final: el REPL vuelve a aceptar Ctrl-C (mpremote)
        return

    _led(0)
    _leave_safe_state()
    if _sync_requested():
        _stage("sync")
        try:
            from sync import runner

            runner.run()          # termina con machine.reset()
        except BaseException as e:  # noqa: BLE001
            _fail("sync_crash", e)
    else:
        try:
            import app

            app.run()
        except KeyboardInterrupt as e:
            _event("kbd", "KeyboardInterrupt en la app")
            _fail("kbd", e)
        except BaseException as e:  # noqa: BLE001 — cualquier error de la aplicación
            _fail("crash", e)


try:
    _main()
except BaseException as _e:  # noqa: BLE001 — main.py nunca debe quedar en el REPL sin app
    _fail("main_err", _e)
