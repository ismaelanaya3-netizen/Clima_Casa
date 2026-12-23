"""Datos de clima para la Roku y el dashboard."""
import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..collectors.power import read_battery
from ..services import combined, history

router = APIRouter()


def _unavailable(text):
    return JSONResponse({"error": text}, 503, headers={"Retry-After": "10"})


@router.get("/api/clima")
def clima(request: Request):
    s = request.app.state
    return combined.build(time.time(), s.gateway, s.forecast, read_battery())


@router.get("/api/latest")
def latest(request: Request):
    """Mismo formato v1 que el ESP32, sin consultarlo: sale de la memoria."""
    return request.app.state.gateway.current() or _unavailable("aún no hay datos del ESP32")


@router.get("/api/channels")
def channels(request: Request):
    return request.app.state.gateway.channels or _unavailable("aún no hay datos del ESP32")


@router.get("/api/history")
def get_history(request: Request, ch: str | None = None, channel: str | None = None,
                from_: int | None = Query(None, alias="from", ge=0), to: int | None = Query(None, ge=0),
                step: int | None = Query(None, ge=1)):
    s = request.app.state
    if not s.gateway.channels:
        return _unavailable("aún no hay datos del ESP32")
    only = [i for i in (ch or channel or "").split(",") if i]
    try:
        return history.query(s.db, s.gateway.channels, time.time(), only, from_, to, step)
    except history.QueryError as error:
        return JSONResponse({"error": str(error)}, 400)
