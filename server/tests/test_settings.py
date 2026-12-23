from pathlib import Path

import pytest

from app import settings

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.toml"


def test_example_is_valid():
    cfg = settings.load(EXAMPLE)
    assert cfg.gateway_url == "http://192.168.1.6"
    assert cfg.port == 8000
    assert cfg.db_path == EXAMPLE.parent / "data" / "clima.db"


def test_env_path(monkeypatch, tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[gateway]\nurl = "http://x/"\n', encoding="utf-8")
    monkeypatch.setenv("CLIMA_CONFIG", str(path))
    assert settings.load().gateway_url == "http://x"


@pytest.mark.parametrize("raw", [
    {},
    {"gateway": {"url": "192.168.1.6"}},
    {"gateway": {"url": "http://x", "poll_s": 1}},
    {"gateway": {"url": "http://x"}, "server": {"port": "8000"}},
    {"gateway": {"url": "http://x"}, "forecast": {"latitude": 91}},
])
def test_invalid(raw, tmp_path):
    with pytest.raises(settings.SettingsError):
        settings.parse(raw, tmp_path)


def test_missing_or_broken_file(tmp_path):
    with pytest.raises(settings.SettingsError, match="config.example"):
        settings.load(tmp_path / "no.toml")
    (tmp_path / "bad.toml").write_text("a = ", encoding="utf-8")
    with pytest.raises(settings.SettingsError):
        settings.load(tmp_path / "bad.toml")
