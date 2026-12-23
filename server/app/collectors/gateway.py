"""Cliente del ESP32 y último estado conocido.

La tarjeta atiende UNA petición a la vez y responde 503 mientras envía datos:
todo pasa por un candado y se respeta Retry-After (ver docs/API.md).
"""
import asyncio
import copy
import logging
import time

import httpx

log = logging.getLogger("clima.gateway")

ATTEMPTS = 4
CUT_WAIT_S = 3          # conexión cortada sin respuesta: normal durante un envío
MAX_WAIT_S = 15
STALE_S = 900           # mismo criterio que el ESP32: ok = menos de 15 min
CHANNELS_EVERY_S = 3600


class GatewayError(Exception):
    pass


class GatewayClient:
    def __init__(self, http, base_url, sleep=asyncio.sleep):
        self._http = http
        self._base = base_url
        self._sleep = sleep
        self._lock = asyncio.Lock()

    async def get(self, path, **params):
        """JSON de la ruta; reintenta 503 y cortes. GatewayError si no se pudo."""
        async with self._lock:
            error = "sin respuesta"
            for attempt in range(ATTEMPTS):
                wait = CUT_WAIT_S
                try:
                    response = await self._http.get(self._base + path, params=params)
                    if response.status_code == 200:
                        data = response.json()
                        if not isinstance(data, dict):
                            raise ValueError("no es un objeto")
                        return data
                    error = f"HTTP {response.status_code}"
                    if response.status_code != 503:
                        break
                    wait = _retry_after(response)
                except httpx.HTTPError as exc:
                    error = f"{type(exc).__name__}: {exc}".rstrip(": ")
                except ValueError as exc:
                    error = f"JSON inválido: {exc}"
                if attempt < ATTEMPTS - 1:
                    await self._sleep(wait)
            raise GatewayError(f"{path}: {error}")


def _retry_after(response):
    try:
        return min(max(float(response.headers.get("Retry-After", 1)), 1), MAX_WAIT_S)
    except ValueError:
        return 1


class GatewayState:
    """Último /api/latest y /api/channels. Un fallo nunca borra el último dato."""

    def __init__(self, db, clock=time.time):
        self._db = db
        self._clock = clock
        saved = db.get_meta("latest") or {}
        self.latest = saved.get("data")
        self.received_at = saved.get("received_at")
        self.channels = db.get_meta("channels")
        self.channels_at = 0
        self.ok = False
        self.last_poll = None
        self.last_error = None
        self.fails = 0

    def success(self, latest):
        self.latest = latest
        self.received_at = self.last_poll = self._clock()
        self.ok, self.last_error, self.fails = True, None, 0

    def failure(self, error):
        self.last_poll = self._clock()
        self.ok, self.last_error = False, str(error)
        self.fails += 1

    def set_channels(self, channels):
        self.channels_at = self._clock()
        if channels != self.channels:       # solo se escribe si cambió
            self.channels = channels
            self._db.set_meta(channels=channels)

    def snapshot(self):
        """Para guardar junto al historial y tener dato tras un reinicio."""
        return {"data": self.latest, "received_at": self.received_at}

    def age_s(self):
        return None if self.received_at is None else max(0, int(self._clock() - self.received_at))

    def current(self):
        """/api/latest v1 puesto al día: edades sumadas y ok/delta_ext coherentes."""
        if self.latest is None:
            return None
        out, extra = copy.deepcopy(self.latest), self.age_s()
        if out.get("ts") is not None:
            out["ts"] += extra
        if self.ok and out.get("uptime_s") is not None:
            out["uptime_s"] += extra
        for item in out["channels"] + out.get("unassigned", []):
            if item.get("age_s") is not None:
                item["age_s"] += extra
        for channel in out["channels"]:
            if channel.get("age_s") is None or channel["age_s"] >= STALE_S:
                channel["ok"] = False
        fresh = {c["id"] for c in out["channels"] if c["ok"]}
        exterior = (self.channels or {}).get("exterior", "rtd_exterior")
        out["delta_ext"] = {k: v for k, v in out.get("delta_ext", {}).items()
                            if k in fresh and exterior in fresh}
        return out


def check_latest(data):
    """El contrato v1 mínimo que usa el servidor."""
    channels = data.get("channels")
    if data.get("v") != 1 or not isinstance(channels, list) or not all(
            isinstance(c, dict) and {"id", "t", "h", "age_s", "ok"} <= c.keys() for c in channels):
        raise GatewayError("/api/latest: formato distinto de v1")
    return data


async def poll(client, state, history, clock=time.time):
    """Un ciclo: valor actual y, si toca, canales e historial."""
    try:
        state.success(check_latest(await client.get("/api/latest")))
    except GatewayError as error:
        if state.ok or state.fails == 0:    # un aviso por caída, no uno por ciclo
            log.warning("ESP32 sin respuesta: %s", error)
        state.failure(error)
        return
    try:
        if clock() - state.channels_at > CHANNELS_EVERY_S:
            state.set_channels(await client.get("/api/channels"))
        await history.sync()
    except GatewayError as error:
        log.warning("historial o canales: %s", error)


async def run(client, state, history, poll_s):
    while True:
        started = time.monotonic()
        try:
            await poll(client, state, history)
        except Exception:                   # la tarea nunca muere en silencio
            log.exception("fallo inesperado del recolector")
        await asyncio.sleep(max(1, poll_s - (time.monotonic() - started)))
