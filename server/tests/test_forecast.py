import asyncio

import httpx

from app.collectors.forecast import ForecastCollector
from app.settings import Settings

NOW = 1798066650
HOUR = 1798063200
RAW = {
    "current": {"time": 1798065900, "temperature_2m": 24.8, "relative_humidity_2m": 67,
                "apparent_temperature": 26.9, "precipitation": 0.0, "weather_code": 1,
                "is_day": 1, "wind_speed_10m": 6.1},
    "hourly": {"time": [HOUR + 3600 * i for i in range(48)], "temperature_2m": [20.0] * 48,
               "relative_humidity_2m": [80] * 48, "precipitation_probability": [None] * 48,
               "precipitation": [0.1] * 48, "weather_code": [61] * 48},
    "daily": {"time": [1798002000 + 86400 * i for i in range(7)], "weather_code": [95] * 7,
              "temperature_2m_max": [28.0] * 7, "temperature_2m_min": [18.0] * 7,
              "precipitation_probability_max": [40] * 7, "precipitation_sum": [2.0] * 7,
              "sunrise": [1798023900] * 7, "sunset": [1798066700] * 7},
}


def make(db, tmp_path, handler, now=NOW):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ForecastCollector(http, db, Settings("http://x", tmp_path), lambda: now)


def test_fetch_and_normalize(db, tmp_path):
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json=RAW)
    collector = make(db, tmp_path, handler)
    assert asyncio.run(collector.fetch())
    data = collector.current()
    assert seen["latitude"] == "6.2442" and seen["forecast_hours"] == "48"
    assert data["now"]["t"] == 24.8 and data["now"]["is_day"] is True
    assert data["now"]["text"] == "Mayormente despejado"
    assert len(data["hourly"]) == 48 and data["hourly"][0]["rain_pct"] is None
    assert len(data["daily"]) == 7 and data["daily"][0]["text"] == "Tormenta eléctrica"


def test_failure_keeps_last_and_restart_loads_it(db, tmp_path):
    asyncio.run(make(db, tmp_path, lambda r: httpx.Response(200, json=RAW)).fetch())
    for bad in (httpx.Response(500), httpx.Response(200, json={}), httpx.Response(200, text="x")):
        collector = make(db, tmp_path, lambda r, bad=bad: bad, now=NOW + 7200)
        assert not asyncio.run(collector.fetch())
        data = collector.current()
        assert collector.ok is False and data["age_s"] == 7200
        assert data["hourly"][0]["ts"] == HOUR + 7200    # sin horas pasadas


def test_never_fetched(db, tmp_path):
    assert make(db, tmp_path, lambda r: httpx.Response(500)).current() is None
