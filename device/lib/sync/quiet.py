# quiet.py — La tarjeta «en silencio» durante un envío TLS en vivo (0.7.1):
# la web responde 503 + Retry-After: 5 (web.server.hold), el escaneo BLE se
# pausa (más tiempo de aire para el WiFi, menos basura en el montón) y se
# recolecta antes del handshake, para que el montón de Python no crezca a
# mitad (crecer le quitaría ~56 KB a ESP-IDF justo cuando TLS los necesita).
# Lo usan tlstest y, en el commit C, el envío en vivo. ~5 s por envío.
import asyncio
import gc

import config

WAIT_BUSY_MS = 3000     # respuesta web en curso: se la deja terminar hasta esto


async def begin():
    from web import server

    if config.TLS_WEB_HOLD:
        server.hold = True
        t = 0
        while server.busy and t < WAIT_BUSY_MS:
            await asyncio.sleep_ms(50)
            t += 50
    if config.TLS_PAUSE_BLE:
        from ble import scanner

        scanner.pause()
    gc.collect()


def end():
    from ble import scanner
    from web import server

    server.hold = False
    scanner.resume()
