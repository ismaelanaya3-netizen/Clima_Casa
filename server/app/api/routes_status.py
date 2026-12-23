"""Estado del servidor y monitoreo."""
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from ..collectors.power import read_battery

router = APIRouter()


def _rss_mb():
    """RAM del proceso (solo Linux)."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


@router.get("/health", response_class=PlainTextResponse)
def health():
    return "ok"


@router.get("/api/status")
def status(request: Request):
    s = request.app.state
    g, f = s.gateway, s.forecast
    return {
        "v": 1,
        "ts": int(time.time()),
        "version": s.version,
        "uptime_s": int(time.monotonic() - s.started),
        "rss_mb": _rss_mb(),
        "gateway": {"ok": g.ok, "url": s.settings.gateway_url, "age_s": g.age_s(),
                    "last_poll": None if g.last_poll is None else int(g.last_poll),
                    "fails": g.fails, "last_error": g.last_error,
                    "history_cursor": s.history.cursor},
        "forecast": {"ok": f.ok, "fetched_at": f.fetched_at, "last_error": f.last_error},
        "db": s.db.stats(),
        "battery": read_battery(),
    }
