"""Carga y valida config.toml: el único lugar con configuración del servidor."""
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config.toml"


class SettingsError(ValueError):
    """config.toml falta o trae un valor inválido."""


@dataclass(frozen=True)
class Settings:
    gateway_url: str
    data_dir: Path
    host: str = "0.0.0.0"
    port: int = 8000
    poll_s: int = 60
    timeout_s: float = 10
    latitude: float = 6.2442
    longitude: float = -75.5812
    timezone: str = "America/Bogota"
    refresh_s: int = 900

    @property
    def db_path(self):
        return self.data_dir / "clima.db"


def _number(section, name, low, high, default, kind=float):
    value = section.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise SettingsError(f"{name} = {value!r}: debe ser un número entre {low} y {high}")
    return kind(value)


def parse(raw, base):
    server, gateway, forecast = (raw.get(k, {}) for k in ("server", "gateway", "forecast"))
    url = gateway.get("url")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise SettingsError("gateway.url es obligatoria y empieza por http://")
    return Settings(
        gateway_url=url.rstrip("/"),
        data_dir=(Path(base) / server.get("data_dir", "data")).resolve(),
        host=str(server.get("host", "0.0.0.0")),
        port=_number(server, "port", 1, 65535, 8000, int),
        # El ESP32 atiende una petición a la vez: nunca más seguido que cada 15 s.
        poll_s=_number(gateway, "poll_s", 15, 3600, 60, int),
        timeout_s=_number(gateway, "timeout_s", 1, 60, 10),
        latitude=_number(forecast, "latitude", -90, 90, 6.2442),
        longitude=_number(forecast, "longitude", -180, 180, -75.5812),
        timezone=str(forecast.get("timezone", "America/Bogota")),
        refresh_s=_number(forecast, "refresh_s", 300, 86400, 900, int),
    )


def load(path=None):
    path = Path(path or os.environ.get("CLIMA_CONFIG") or DEFAULT_PATH)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SettingsError(f"No existe {path}: copia config.example.toml") from None
    except tomllib.TOMLDecodeError as error:
        raise SettingsError(f"{path}: {error}") from None
    return parse(raw, path.resolve().parent)
