import sqlite3

import pytest

from app.db import MIGRATIONS, Database


def test_wal_and_version(db):
    with db.connect() as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert con.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_reopen_keeps_data(db):
    db.add_readings([(300, "sala", 25.0, 60.0, 90, -60, 1)], cursor=300)
    again = Database(db.path)
    assert again.stats()["readings"] == 1
    assert again.get_meta("cursor") == 300


def test_duplicates_ignored(db):
    db.add_readings([(300, "sala", 25.0, None, None, None, 1)])
    db.add_readings([(300, "sala", 99.0, None, None, None, 1),
                     (600, "sala", 26.0, None, None, None, 1)])
    with db.connect() as con:
        assert [r[0] for r in con.execute("SELECT t FROM readings ORDER BY ts")] == [25.0, 26.0]


def test_rows_and_cursor_are_atomic(db):
    with pytest.raises(sqlite3.Error):
        db.add_readings([(300, "sala", 25.0, None, None, None, 1),
                         (600, None, 25.0, None, None, None, 1),
                         (900, "x")], cursor=900)
    assert db.stats()["readings"] == 0
    assert db.get_meta("cursor") is None


def test_forecast_keeps_only_last(db):
    assert db.load_forecast() is None
    db.save_forecast(1, {"a": 1})
    db.save_forecast(2, {"a": "ñ"})
    assert db.load_forecast() == (2, {"a": "ñ"})
