#!/usr/bin/env python3
"""Batería AXP288 de la tableta (solo lectura). Ejecutable suelto: imprime JSON.

Un dato que falta sale como null, nunca como 0. El driver guarda sus lecturas
en caché un rato: consultar más seguido puede devolver los mismos valores.
"""
import json
import sys
from pathlib import Path

BASE = Path("/sys/class/power_supply")


def _text(path):
    try:
        return path.read_text().strip() or None
    except OSError:
        return None


def _number(path, scale=1):
    try:
        return round(int(_text(path)) / scale, 3)
    except (TypeError, ValueError):
        return None


def read_battery(base=BASE):
    gauge = Path(base) / "axp288_fuel_gauge"
    online = _text(Path(base) / "axp288_charger" / "online")
    status = _text(gauge / "status")
    capacity = _number(gauge / "capacity")
    return {
        "bat_v": _number(gauge / "voltage_now", 1e6),
        "bat_a": _number(gauge / "current_now", 1e6),  # negativo: descargando
        "bat_pct": None if capacity is None else int(capacity),
        "status": status,
        "charging": None if status is None else status == "Charging",
        "plugged": None if online is None else online == "1",
    }


if __name__ == "__main__":
    data = read_battery()
    print(json.dumps(data))
    sys.exit(0 if data["status"] is not None else 1)
