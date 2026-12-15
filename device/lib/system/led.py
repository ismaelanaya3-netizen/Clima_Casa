# led.py — LED de estado (GPIO15). Duraciones en unidades de 20 ms
# (encendido, apagado, …):
#   BOOT rápido · NOWIFI lento · NOTIME doble destello · OK destello cada 3 s
import asyncio

import machine

import config

BOOT, NOWIFI, NOTIME, OK = 0, 1, 2, 3
_P = (b"\x05\x05", b"\x19\x19", b"\x04\x07\x04\x55", b"\x02\x94")
pattern = BOOT


async def task():
    pin = machine.Pin(config.PIN_LED, machine.Pin.OUT)
    on = 1 if config.LED_ACTIVE_HIGH else 0
    while True:
        i = 0
        for d in _P[pattern]:
            pin.value(on ^ (i & 1))
            i += 1
            await asyncio.sleep_ms(d * 20)
