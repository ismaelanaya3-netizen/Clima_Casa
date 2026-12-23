"""Servidor Clima Casa: crea la app y arranca los recolectores."""
import asyncio
import logging
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import anyio.to_thread
import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import settings as config
from .api import routes_clima, routes_status
from .collectors import backfill, forecast, gateway
from .db import Database

ROOT = Path(__file__).resolve().parent
THREADS = 4             # de sobra para una casa; cada hilo cuesta RAM


def _version():
    """Commit desplegado: lo escribe deploy/publicar.sh."""
    try:
        return (ROOT.parent / "VERSION").read_text().strip()
    except OSError:
        return "dev"


def create_app(settings, transport=None, collect=True):
    """transport y collect: para las pruebas (sin red, sin tareas de fondo)."""
    db = Database(settings.db_path)
    http = httpx.AsyncClient(timeout=settings.timeout_s, transport=transport)
    client = gateway.GatewayClient(http, settings.gateway_url)
    state = gateway.GatewayState(db)
    history = backfill.HistorySync(client, state, db)
    weather = forecast.ForecastCollector(http, db, settings)

    @asynccontextmanager
    async def lifespan(_app):
        anyio.to_thread.current_default_thread_limiter().total_tokens = THREADS
        tasks = [asyncio.create_task(t) for t in (
            gateway.run(client, state, history, settings.poll_s),
            forecast.run(weather, settings.refresh_s))] if collect else []
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await http.aclose()

    app = FastAPI(title="Clima Casa", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    s = app.state
    s.settings, s.db, s.gateway, s.history, s.forecast = settings, db, state, history, weather
    s.version, s.started = _version(), time.monotonic()
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        # Los archivos se revalidan (ETag) y los datos no se guardan nunca.
        response.headers["Cache-Control"] = (
            "no-store" if request.url.path.startswith("/api/") else "no-cache")
        return response

    app.include_router(routes_clima.router)
    app.include_router(routes_status.router)
    app.mount("/", StaticFiles(directory=ROOT / "web" / "static", html=True), name="web")
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)    # una línea por petición no
    try:
        settings = config.load()
    except config.SettingsError as error:
        sys.exit(f"Configuración: {error}")
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port,
                access_log=False, log_level="warning", timeout_graceful_shutdown=5)


if __name__ == "__main__":
    main()
