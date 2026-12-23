import asyncio

import httpx
import pytest
from fakes import CHANNELS, LATEST, NOW, FakeEsp32, Rig

from app.collectors.gateway import GatewayError, poll


def run_poll(rig):
    asyncio.run(poll(rig.client, rig.state, rig.history, lambda: rig.now))


def test_poll_ok_and_same_as_esp32(db):
    rig = Rig(db)
    run_poll(rig)
    assert rig.state.ok
    assert rig.state.current() == LATEST        # sin tiempo de por medio: idéntico
    assert db.get_meta("channels") == CHANNELS


def test_retry_after_503_and_cut(db):
    rig = Rig(db)
    rig.esp.queue = [httpx.Response(503, headers={"Retry-After": "10", "X-Clima-Sync": "1"}),
                     httpx.RemoteProtocolError("cortada")]
    assert asyncio.run(rig.client.get("/api/latest"))["v"] == 1
    assert rig.slept == [10, 3]


@pytest.mark.parametrize("bad", [
    httpx.Response(200, text="<html>"), httpx.Response(200, json=[1]), httpx.ConnectError("x")])
def test_gives_up(db, bad):
    rig = Rig(db)
    rig.esp.queue = [bad] * 4
    with pytest.raises(GatewayError):
        asyncio.run(rig.client.get("/api/latest"))


def test_one_request_at_a_time(db):
    rig = Rig(db)

    async def many():
        await asyncio.gather(*(rig.client.get("/api/latest") for _ in range(5)))
    asyncio.run(many())
    assert rig.esp.max_active == 1


def test_failure_keeps_last_value_then_goes_stale(db):
    rig = Rig(db)
    run_poll(rig)
    rig.now += 120
    rig.esp.queue = [httpx.ConnectTimeout("apagado")] * 4
    run_poll(rig)
    now = rig.state.current()
    assert not rig.state.ok and rig.state.fails == 1
    assert now["channels"][0]["age_s"] == 139 and now["channels"][0]["ok"]
    assert now["ts"] == NOW + 120
    rig.now = NOW + 900
    now = rig.state.current()
    assert not any(c["ok"] for c in now["channels"])
    assert now["delta_ext"] == {} and now["channels"][0]["t"] == 29.73


def test_wrong_version_is_a_failure(db):
    rig = Rig(db)
    rig.esp.latest["v"] = 2
    run_poll(rig)
    assert not rig.state.ok and rig.state.current() is None


def test_last_value_survives_restart(db):
    run_poll(Rig(db))
    rig = Rig(db, FakeEsp32(), now=NOW + 300)
    assert not rig.state.ok
    assert rig.state.current()["channels"][0]["age_s"] == 319
    assert rig.state.channels == CHANNELS
