"""Pronóstico de Open-Meteo (sin API key), normalizado y con textos en español."""
import asyncio
import logging
import time

import httpx

log = logging.getLogger("clima.forecast")

URL = "https://api.open-meteo.com/v1/forecast"
CURRENT = {"temperature_2m": "t", "apparent_temperature": "feels", "relative_humidity_2m": "h",
           "precipitation": "rain_mm", "wind_speed_10m": "wind_kmh", "weather_code": "code",
           "is_day": "is_day"}
HOURLY = {"temperature_2m": "t", "relative_humidity_2m": "h", "precipitation_probability": "rain_pct",
          "precipitation": "rain_mm", "weather_code": "code"}
DAILY = {"temperature_2m_max": "t_max", "temperature_2m_min": "t_min",
         "precipitation_probability_max": "rain_pct", "precipitation_sum": "rain_mm",
         "weather_code": "code", "sunrise": "sunrise", "sunset": "sunset"}
# Códigos WMO que usa Open-Meteo.
TEXTS = {0: "Despejado", 1: "Mayormente despejado", 2: "Parcialmente nublado", 3: "Nublado",
         45: "Niebla", 48: "Niebla con escarcha", 51: "Llovizna ligera", 53: "Llovizna",
         55: "Llovizna fuerte", 56: "Llovizna helada", 57: "Llovizna helada fuerte",
         61: "Lluvia ligera", 63: "Lluvia", 65: "Lluvia fuerte", 66: "Lluvia helada",
         67: "Lluvia helada fuerte", 71: "Nieve ligera", 73: "Nieve", 75: "Nieve fuerte",
         77: "Granos de nieve", 80: "Aguaceros ligeros", 81: "Aguaceros", 82: "Aguaceros fuertes",
         85: "Aguaceros de nieve", 86: "Aguaceros de nieve fuertes", 95: "Tormenta eléctrica",
         96: "Tormenta con granizo", 99: "Tormenta con granizo fuerte"}
RETRY_S = 60            # tras un fallo; se duplica hasta el intervalo normal


def _with_text(item):
    item["text"] = TEXTS.get(item.get("code"))
    return item


def _table(block, fields):
    """Columnas paralelas de Open-Meteo → lista de objetos; lo que falte, null."""
    out = []
    for i, ts in enumerate(block["time"]):
        item = {"ts": ts}
        for source, name in fields.items():
            column = block.get(source) or []
            item[name] = column[i] if i < len(column) else None
        out.append(_with_text(item))
    return out


def normalize(raw):
    current = raw["current"]
    now = {"ts": current["time"], **{n: current.get(s) for s, n in CURRENT.items()}}
    now["is_day"] = None if now["is_day"] is None else bool(now["is_day"])
    return {"now": _with_text(now), "hourly": _table(raw["hourly"], HOURLY),
            "daily": _table(raw["daily"], DAILY)}


class ForecastCollector:
    def __init__(self, http, db, settings, clock=time.time):
        self._http, self._db, self._settings, self._clock = http, db, settings, clock
        saved = db.load_forecast()
        self.fetched_at, self.data = saved if saved else (None, None)
        self.ok = None
        self.last_error = None

    async def fetch(self):
        """True si se actualizó. Un fallo conserva el último pronóstico."""
        s = self._settings
        try:
            response = await self._http.get(URL, params={
                "latitude": s.latitude, "longitude": s.longitude, "timezone": s.timezone,
                "timeformat": "unixtime", "forecast_hours": 48, "forecast_days": 7,
                "current": ",".join(CURRENT), "hourly": ",".join(HOURLY), "daily": ",".join(DAILY)})
            response.raise_for_status()
            data = normalize(response.json())
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            if self.ok is not False:
                log.warning("pronóstico: %s: %s", type(error).__name__, error)
            self.ok, self.last_error = False, f"{type(error).__name__}: {error}"
            return False
        self.data, self.fetched_at = data, int(self._clock())
        self.ok, self.last_error = True, None
        self._db.save_forecast(self.fetched_at, data)
        return True

    def current(self):
        """Pronóstico sin las horas ni los días ya pasados; None si nunca hubo."""
        if self.data is None:
            return None
        now = self._clock()
        return {"fetched_at": self.fetched_at, "age_s": max(0, int(now - self.fetched_at)),
                "now": self.data["now"],
                "hourly": [h for h in self.data["hourly"] if h["ts"] > now - 3600],
                "daily": [d for d in self.data["daily"] if d["ts"] > now - 86400]}


async def run(collector, refresh_s):
    # Reiniciar el servicio no obliga a descargar un pronóstico todavía fresco.
    if collector.fetched_at is not None:
        await asyncio.sleep(max(0, min(refresh_s, collector.fetched_at + refresh_s - time.time())))
    wait = RETRY_S
    while True:
        try:
            ok = await collector.fetch()
        except Exception:
            log.exception("fallo inesperado del pronóstico")
            ok = False
        await asyncio.sleep(refresh_s if ok else wait)
        wait = RETRY_S if ok else min(wait * 2, refresh_s)
