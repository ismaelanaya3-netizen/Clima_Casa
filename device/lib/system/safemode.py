# safemode.py — Modo seguro con vuelta automática al modo normal.
#
# Se entra SOLO por: botón BOOT (GPIO0) al arrancar, el archivo /safemode
# (tools/deploy.py) o la orden TOKEN_SAFE de deploy.py (system/console.py).
# Nunca por bytes cualesquiera de la UART (Ctrl-C está desactivado).
#
# En modo seguro no corre la app ni el WDT; para no quedar ahí para siempre si
# nadie se conecta, un machine.Timer vuelve al modo normal al vencer el plazo
# (DEFAULT_S = 10 min): borra /safemode y hace machine.reset(). deploy.py llama
# a hold() al conectarse, que alarga el plazo (HOLD_S = 30 min).
#
# El plazo se guarda en la RTC (sd=<epoch>), no en el temporizador: un soft
# reset (Ctrl-D, o mpremote, que hace uno al entrar al raw REPL) borra los
# Timer, y boot.py llama a rearm() para recrearlo con el MISMO plazo. Así el
# ruido de la UART no puede alargar el modo seguro indefinidamente.
#
# LED: triple destello cada 2 s (lo da el mismo Timer, cada 100 ms; supone
# config.LED_ACTIVE_HIGH = True).
import time

import machine

from system import rtcstate

DEFAULT_S = 600
HOLD_S = 1800
FLAG = "/safemode"
_PAT = b"\x01\x00\x01\x00\x01" + b"\x00" * 15     # pasos de 100 ms
_tim = None
_led = None
_step = 0


def _now():
    return int(time.time())


def deadline():
    try:
        return int(rtcstate.read().get("sd", ""))
    except ValueError:
        return None


def _expire():
    from system import events

    events.add("safe_timeout", "nadie se conectó: vuelta al modo normal")
    try:
        import os

        os.remove(FLAG)
    except OSError:
        pass
    rtcstate.update(sd=None, why="safe_timeout", risk=None)
    time.sleep_ms(100)
    machine.reset()


def _tick(_t):
    global _step
    if _led is not None:
        _led.value(_PAT[_step % len(_PAT)])
    _step += 1
    if _step % 10 == 0:
        d = deadline()
        if d is None:          # se salió del modo seguro sin pasar por stop()
            stop()
        elif _now() >= d:
            _expire()


def _arm():
    global _tim, _led
    if _led is None:
        try:
            import config

            _led = machine.Pin(config.PIN_LED, machine.Pin.OUT)
        except Exception:  # noqa: BLE001 — sin config.py: sin LED, el plazo sigue
            pass
    if _tim is None:
        _tim = machine.Timer(0)
        _tim.init(period=100, mode=machine.Timer.PERIODIC, callback=_tick)


def start(reason):
    """Entrada al modo seguro (main.py). Respeta un plazo ya en curso."""
    from system import events

    d = deadline()
    if d is None or not 0 < d - _now() <= HOLD_S:
        d = _now() + DEFAULT_S
        rtcstate.update(sd=d)
        events.add("safe", reason, force=True)
    _arm()
    return d - _now()


def rearm():
    """boot.py, tras un soft reset: recrea el Timer con el plazo de la RTC."""
    if deadline() is not None:
        _arm()


def hold(seconds=HOLD_S):
    """Alguien está conectado (deploy.py / REPL): plazo = ahora + seconds."""
    rtcstate.update(sd=_now() + seconds)
    _arm()
    return seconds


def remaining():
    d = deadline()
    return None if d is None else d - _now()


def stop():
    """Modo normal: sin plazo ni Timer."""
    global _tim
    if _tim is not None:
        _tim.deinit()
        _tim = None
    if "sd" in rtcstate.read():
        rtcstate.update(sd=None)
