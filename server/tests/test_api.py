import asyncio
import copy
import time

import httpx
import pytest
from fakes import CHANNELS, COLS, LATEST
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings

T0 = 1798070400         # medianoche UTC


@pytest.fixture
def app(tmp_path):
    return create_app(Settings("http://esp32", tmp_path), collect=False)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def feed(app):
    latest = copy.deepcopy(LATEST)
    latest["ts"] = int(time.time())
    app.state.gateway.success(latest)
    app.state.gateway.set_channels(CHANNELS)
    return latest


def fill(app, count=24):
    app.state.db.add_readings([row for i in range(count) for row in (
        (T0 + 300 * i, "hab_principal", 25.0 + i, 60.0, 90, -60, 1),
        (T0 + 300 * i, "rtd_exterior", 20.0, None, None, None, 1))])


def test_without_data(client):
    assert client.get("/health").text == "ok"
    for path in ("/api/latest", "/api/channels", "/api/history"):
        response = client.get(path)
        assert response.status_code == 503 and response.headers["Retry-After"] == "10"
    clima = client.get("/api/clima").json()
    assert clima["gateway"] == {"ok": False, "age_s": None, "channels": [], "delta_ext": {}}
    assert clima["forecast"] is None
    assert client.get("/api/status").json()["db"]["readings"] == 0


def test_latest_equals_esp32(app, client):
    sent, got = feed(app), client.get("/api/latest").json()
    assert got.keys() == sent.keys() and got["channels"][0].keys() == sent["channels"][0].keys()
    assert got["channels"][0]["t"] == 29.73 and got["delta_ext"] == sent["delta_ext"]


def test_clima_with_esp32_down(app, client):
    feed(app)
    app.state.gateway.failure("apagado")
    clima = client.get("/api/clima").json()
    assert clima["v"] == 1 and clima["gateway"]["ok"] is False
    assert clima["gateway"]["channels"][0]["t"] == 29.73
    assert clima["tablet"].keys() == {"bat_v", "bat_pct", "charging", "plugged"}


def test_history_format(app, client):
    feed(app), fill(app)
    data = client.get("/api/history", params={"from": T0, "to": T0 + 7199}).json()
    assert data["cols"] == COLS and data["step"] == 300 and len(data["rows"]) == 24
    assert data["rows"][0] == [T0, 25.0, 60.0, None, None, 20.0]


def test_history_aggregates_and_filters(app, client):
    feed(app), fill(app)
    for name in ("ch", "channel"):
        data = client.get("/api/history", params={
            name: "hab_principal", "from": T0, "to": T0 + 7199, "step": 3500}).json()
        assert data["step"] == 3600 and data["cols"] == ["hab_principal.t", "hab_principal.h"]
        assert data["rows"] == [[T0, 30.5, 60.0], [T0 + 3600, 42.5, 60.0]]


def test_history_limits_and_errors(app, client):
    feed(app)
    data = client.get("/api/history", params={"from": 0, "to": T0}).json()
    assert data["from"] == T0 - 10000 * 300
    assert client.get("/api/history", params={"ch": "nada"}).status_code == 400
    assert client.get("/api/history", params={"from": 10, "to": 5}).status_code == 400
    assert client.get("/api/history", params={"from": "x"}).status_code == 422


def test_cors_only_get(client):
    origin = {"Origin": "http://roku"}
    assert client.get("/api/clima", headers=origin).headers["access-control-allow-origin"] == "*"
    preflight = client.options("/api/clima", headers={**origin, "Access-Control-Request-Method": "POST"})
    assert preflight.status_code == 400
    assert client.post("/api/clima").status_code == 405


def test_dashboard_and_cache(client):
    page = client.get("/")
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-cache"
    assert client.get("/api/clima").headers["Cache-Control"] == "no-store"


def test_starts_and_stops_with_everything_down(tmp_path):
    async def down(request):
        await asyncio.sleep(0)
        raise httpx.ConnectError("sin red")
    app = create_app(Settings("http://esp32", tmp_path), httpx.MockTransport(down))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/clima").json()["gateway"]["ok"] is False
