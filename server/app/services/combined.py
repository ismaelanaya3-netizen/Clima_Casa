"""/api/clima v1: sensores, pronóstico y tableta en un solo JSON.

Contrato: se pueden agregar campos; quitar o renombrar obliga a subir «v».
"""


def build(now, gateway, forecast, battery):
    latest = gateway.current() or {}
    return {
        "v": 1,
        "ts": int(now),
        "gateway": {
            "ok": gateway.ok,
            "age_s": gateway.age_s(),       # desde la última respuesta del ESP32
            "channels": latest.get("channels", []),
            "delta_ext": latest.get("delta_ext", {}),
        },
        "forecast": forecast.current(),     # null si nunca se pudo descargar
        "tablet": {k: battery[k] for k in ("bat_v", "bat_pct", "charging", "plugged")},
    }
