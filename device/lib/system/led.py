# led.py — LED de estado (GPIO15), patrones sin bloquear (tarea asyncio).
#   BOOT    parpadeo rápido            NOWIFI  parpadeo lento
#   NOTIME  doble destello cada 2 s    OK      destello corto cada 3 s
import asyncio

import machine

import config

BOOT, NOWIFI, NOTIME, OK = 0, 1, 2, 3
_PATTERNS = (
    (100, 100),            # encendido, apagado, …
    (500, 500),
    (80, 150, 80, 1690),
    (40, 2960),
)
pattern = BOOT
_pin = None


def _set(on):
    _pin.value(1 if on == config.LED_ACTIVE_HIGH else 0)


async def task():
    global _pin
    _pin = machine.Pin(config.PIN_LED, machine.Pin.OUT)
    while True:
        steps = _PATTERNS[pattern]
        for i, ms in enumerate(steps):
            _set(i % 2 == 0)
            await asyncio.sleep_ms(ms)
