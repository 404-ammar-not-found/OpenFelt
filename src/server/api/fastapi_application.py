from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from server.api.routers.bot_registry_routes import router as bots_router
from server.api.routers.health_status_routes import router as health_router
from server.api.routers.match_management_routes import (
    router as matches_router,
)
from server.api.routers.realtime_websocket_gateway import (
    router as websocket_router,
)
from server.api.routers.tournament_routes import router as tournament_router

DASHBOARD_PATH = (
    Path(__file__).resolve().parents[1] / "static" / "dashboard.html"
)


def create_app() -> FastAPI:
    app = FastAPI(title="Poker Bot Competition API", version="0.1.0")
    app.include_router(health_router)
    app.include_router(bots_router)
    app.include_router(matches_router)
    app.include_router(websocket_router)
    app.include_router(tournament_router)

    @app.get("/", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(DASHBOARD_PATH, media_type="text/html")

    return app


app = create_app()
