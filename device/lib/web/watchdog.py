# watchdog.py — Watchdog lógico del servidor web (ver web/server.py).
#
# Corre como tarea asyncio aparte. Cada WD_EVERY_S:
#   - una respuesta en curso hace más de HTTP_BUSY_MAX_S → se cancela (una vez);
#     si sigue trabada al doble de ese tiempo → se reinicia el servidor;
#   - hubo clientes rechazados (503 o cerrados) y nada servido en HTTP_STALL_S
#     → se reinicia el servidor; si después sigue igual otro HTTP_STALL_S →
#     reinicio controlado de la tarjeta con why=web_hung (/api/status → reset.app).
# Un cuelgue DENTRO de una llamada que no vuelve (el lazo entero detenido) no
# lo ve esta tarea: lo atrapa el WDT de hardware.
import asyncio

import config
from system import health, log
from web import server

WD_EVERY_S = 5


async def restart_server():
    s = server
    s.restarts += 1
    s._gen += 1                      # las tareas viejas ya no tocan los contadores
    if s._task is not None:
        s._task.cancel()
    s._task = None
    s.active = s.busy = 0
    try:
        s._srv.close()
        await s._srv.wait_closed()
    except Exception as e:  # noqa: BLE001
        log.error("web", "no se pudo cerrar el servidor: %r", e)
    await s.start()


async def run():
    s = server
    stalled = 0                      # reinicios del servidor sin recuperarse
    served_mark = s.served
    cancelled = None                 # última tarea cancelada (se cancela una sola vez)
    while True:
        await asyncio.sleep(WD_EVERY_S)
        if s.served != served_mark:  # sirvió algo desde el último reinicio: recuperado
            stalled = 0
            served_mark = s.served
        busy_ms = s._age(s._busy_ms)
        if s.busy and s._task is not None and busy_ms > config.HTTP_BUSY_MAX_S * 1000:
            if s._task is not cancelled:
                cancelled = s._task
                s.wd_cancels += 1
                log.warn("web", "watchdog: respuesta en curso hace %d s; se cancela",
                         busy_ms // 1000)
                s._task.cancel()
            elif busy_ms > 2 * config.HTTP_BUSY_MAX_S * 1000:
                log.warn("web", "watchdog: la respuesta cancelada no terminó; "
                         "se reinicia el servidor")
                await restart_server()
                s._last_served_ms = s._now()
            continue
        waiting = s.rejected + s.refused - s._waiting_mark
        if waiting <= 0 or s._age(s._last_served_ms) < config.HTTP_STALL_S * 1000:
            continue
        if stalled >= 1:
            log.error("web", "watchdog: el servidor no se recuperó; reinicio controlado")
            health.restart("web_hung")
        stalled += 1
        log.warn("web", "watchdog: %d clientes rechazados y nada servido en %d s; "
                 "se reinicia el servidor", waiting, s._age(s._last_served_ms) // 1000)
        await restart_server()
        s._last_served_ms = s._now()
        s._waiting_mark = s.rejected + s.refused
        served_mark = s.served
