"""Copia el historial del ESP32 (/api/history) a SQLite.

El ESP32 ya promedia cada 5 min y guarda en flash: pedirle las filas desde el
cursor importa lo antiguo y rellena los huecos si la tableta estuvo apagada.
"""
import asyncio
import calendar
import time

from .gateway import GatewayError

STEP_S = 300
SETTLE_S = 60           # la ventana aparece ≤ 30 s después de cerrarse
CHUNK_S = 86400         # un día por petición: 288 filas
MAX_CHUNKS = 10         # por ciclo, para no atrasar /api/latest
LATE_S = 1800           # sin filas: hasta aquí se sigue preguntando
DEFAULT_DAYS = 7


class HistorySync:
    def __init__(self, client, state, db, clock=time.time, sleep=asyncio.sleep):
        self._client, self._state, self._db = client, state, db
        self._clock, self._sleep = clock, sleep
        self.cursor = db.get_meta("history_cursor")     # ts de la última fila copiada

    async def sync(self):
        """Pide lo que falte. Devuelve cuántas lecturas llegaron."""
        now = self._now()
        if now is None:
            return 0
        # Inicio de la última ventana ya cerrada.
        last = (now - SETTLE_S) // STEP_S * STEP_S - STEP_S
        if self.cursor is None:
            self.cursor = await self._first_ts(now) - STEP_S
        total = 0
        for number in range(MAX_CHUNKS):
            if self.cursor >= last:
                break
            if number:
                await self._sleep(1)                    # deja respirar a la tarjeta
            start = self.cursor + STEP_S
            end = min(start + CHUNK_S - STEP_S, last)
            total += self._store(await self._client.get(
                "/api/history", **{"from": start, "to": end, "step": STEP_S}), start, end, now)
            if self.cursor < end:
                break                                   # aún no hay fila: próximo ciclo
        return total

    def _now(self):
        """Hora prudente: la menor entre la tableta y el ESP32 (None si él no tiene).

        Si la tableta arranca con el reloj adelantado, el cursor no debe saltar
        al futuro: se perdería lo que hay en medio.
        """
        ts = (self._state.latest or {}).get("ts")
        return None if ts is None else int(min(self._clock(), ts))

    async def _first_ts(self, now):
        """Primer día guardado en la tarjeta, según /api/status (AAAAMMDD)."""
        storage = (await self._client.get("/api/status")).get("storage") or {}
        try:
            day = time.strptime(str(storage["first_day"]), "%Y%m%d")
            return calendar.timegm(day) - 86400         # margen por la zona horaria
        except (KeyError, ValueError):
            return now // STEP_S * STEP_S - DEFAULT_DAYS * 86400

    def _store(self, data, start, end, now):
        cols, rows = data.get("cols"), data.get("rows")
        if not isinstance(cols, list) or not isinstance(rows, list):
            raise GatewayError("/api/history: formato inesperado")
        rows = [r for r in rows if len(r) == len(cols) + 1 and start <= r[0] <= end]
        # Batería y RSSI no están en el historial: solo se conocen para «ahora».
        recent = now - 3 * STEP_S
        live = {c["id"]: c for c in (self._state.latest or {}).get("channels", [])}
        out = []
        for ts, *values in rows:
            by_channel = {}
            for col, value in zip(cols, values):
                channel, _, field = col.rpartition(".")
                by_channel.setdefault(channel, {})[field] = value
            for channel, v in by_channel.items():
                if v.get("t") is None and v.get("h") is None:
                    continue                            # canal sin sensor: no ocupa disco
                extra = live.get(channel, {}) if ts >= recent else {}
                out.append((ts, channel, v.get("t"), v.get("h"), extra.get("bat"),
                            extra.get("rssi"), int(v.get("t") is not None)))
        done = max([r[0] for r in rows], default=start - STEP_S)
        # Un tramo viejo sin filas (tarjeta apagada) no se vuelve a pedir.
        done = max(done, min(end, (now - LATE_S) // STEP_S * STEP_S))
        if done > self.cursor:
            self._db.add_readings(out, history_cursor=done, latest=self._state.snapshot())
            self.cursor = done
        return len(out)
