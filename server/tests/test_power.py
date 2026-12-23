from app.collectors.power import read_battery


def test_reads_sysfs(tmp_path):
    gauge, charger = tmp_path / "axp288_fuel_gauge", tmp_path / "axp288_charger"
    gauge.mkdir(), charger.mkdir()
    for name, value in {"voltage_now": 4012000, "current_now": -96000, "capacity": 88,
                        "status": "Discharging"}.items():
        (gauge / name).write_text(f"{value}\n")
    (charger / "online").write_text("1\n")
    assert read_battery(tmp_path) == {"bat_v": 4.012, "bat_a": -0.096, "bat_pct": 88,
                                      "status": "Discharging", "charging": False, "plugged": True}


def test_missing_is_null(tmp_path):
    assert set(read_battery(tmp_path).values()) == {None}
