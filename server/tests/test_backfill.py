import asyncio
import copy

import httpx
import pytest
from fakes import NOW, FakeEsp32, Rig

from app.collectors.gateway import GatewayError


def sync(rig):
    rig.state.success(copy.deepcopy(rig.esp.latest))
    return asyncio.run(rig.history.sync())


def rows(db, where="1"):
    with db.connect() as con:
        return con.execute(f"SELECT * FROM readings WHERE {where} ORDER BY ts, channel_id").fetchall()


def test_first_import_brings_everything(db):
    rig = Rig(db)
    sync(rig)
    assert len(rows(db)) == 2 * len(rig.esp.rows)       # el canal sin sensor no ocupa
    assert rig.history.cursor == 1798066200
    # Batería y RSSI solo en lo reciente
    assert rows(db, "channel_id='hab_principal'")[-1] == (1798066200, "hab_principal", 29.5, 53.0, 100, -80, 1)
    assert rows(db, "channel_id='hab_principal'")[0][4:6] == (None, None)


def test_nothing_new_means_no_request(db):
    rig = Rig(db)
    sync(rig)
    rig.esp.calls.clear()
    assert sync(rig) == 0 and rig.esp.calls == []


def test_gap_after_tablet_was_off(db):
    sync(Rig(db, FakeEsp32(last=NOW // 300 * 300 - 7200), now=NOW - 7000))
    rig = Rig(db)
    assert len(rows(db)) < 2 * len(rig.esp.rows)
    sync(rig)
    assert len(rows(db)) == 2 * len(rig.esp.rows) and rig.history.cursor == 1798066200


def test_long_esp32_outage_is_skipped(db):
    esp = FakeEsp32()
    esp.rows = [r for r in esp.rows if not NOW - 40 * 3600 < r[0] < NOW - 3 * 3600]
    rig = Rig(db, esp)
    sync(rig)
    assert rig.history.cursor == 1798066200 and len(rows(db)) == 2 * len(esp.rows)


def test_missing_last_window_is_asked_again(db):
    rig = Rig(db, FakeEsp32(last=1798065900))
    sync(rig)
    assert rig.history.cursor == 1798065900
    rig.esp.rows.append([1798066200, 30.0, 50.0, None, None, 28.0])
    assert sync(rig) == 2


def test_tablet_clock_ahead_does_not_skip_data(db):
    rig = Rig(db, now=NOW + 365 * 86400)
    sync(rig)
    assert rig.history.cursor == 1798066200


def test_esp32_without_time(db):
    rig = Rig(db)
    rig.esp.latest["ts"] = None
    assert sync(rig) == 0 and rig.history.cursor is None


def test_failure_keeps_cursor(db):
    rig = Rig(db)
    rig.esp.queue = [httpx.Response(200, json={"storage": {"first_day": 20261222}}),
                     httpx.Response(200, json={"error": "x"})]
    with pytest.raises(GatewayError):
        sync(rig)
    assert rows(db) == []
    sync(rig)
    assert len(rows(db)) == 2 * len(rig.esp.rows)
