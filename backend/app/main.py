"""FastAPI application entrypoint."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import coach_broadcast_router, match_router, whatif_router, ws_router
from app.config import get_settings
from app.engine.fitted_params import get_fitted_params
from app.engine.trajectory import TrajectoryEngine
from app.services.cache_service import cache_service
from app.services.db_service import db_service
from app.services.keep_awake import keep_awake
from app.services.live_feed_ingestor import live_match_manager
from app.services.prospective_ledger import prospective_ledger
from app.services.saved_matches import saved_matches


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate the fitted parameters, then initialize Redis cache, async SQLAlchemy DB, and live ticker + 20s ESPN
    poller on startup; keep the instance awake where configured (keep_awake.py)."""
    get_fitted_params()
    await cache_service.connect()
    await db_service.init()
    db_service.start_retrying()  # nothing to do when it answered
    saved_matches.start()
    await live_match_manager.start()
    prospective_ledger.start()
    keep_awake.start()
    try:
        yield
    finally:
        await keep_awake.stop()
        await prospective_ledger.stop()
        await live_match_manager.stop()
        await saved_matches.stop()
        await db_service.close()
        await cache_service.close()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="3.0.0",
        description=(
            "StatsBomb-Calibrated Live Football Exact Scoreline & Tactical Analytics for Coaches & Broadcasters: "
            "Exact Scoreline Probability Distribution, Real Player-for-Player Roster Swaps, Geometric Shot xG, "
            "5-Taker Markov Shootouts, Universal ESPN/StatsBomb Importer, 20s Real-Time Poller, and Chained What-If."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Errors are JSON like every other answer, so the app can tell this backend's errors from a proxy with no backend
    # behind it (frontend apiClient: a reply without JSON = no backend). Starlette still logs the exception.
    @application.exception_handler(Exception)
    async def json_internal_error(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)

    application.include_router(match_router)
    application.include_router(coach_broadcast_router)
    application.include_router(whatif_router)
    application.include_router(ws_router)

    health_engine = TrajectoryEngine()

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        """What someone opening the hosted URL in a browser sees, instead of a bare 404."""
        return {"service": settings.app_name, "docs": "/docs", "health": "/api/v1/health"}

    @application.get("/api/v1/health", tags=["system"])
    async def health_check() -> dict[str, Any]:
        t0 = time.perf_counter()
        sample = health_engine.query(minute=65.0, home_goals=1, away_goals=0)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "status": "ok",
            "version": "3.0.0",
            "engine_query_latency_ms": latency_ms,
            "sample_home_win": sample.probabilities.home_win,
            "sample_most_likely_score": sample.scoreline_prediction.most_likely_score.score
            if sample.scoreline_prediction
            else "1-0",
            "cache": cache_service.health_status(),
            "database": db_service.health_status(),
            "keep_awake": keep_awake.status(),
            "active_matches": len(live_match_manager.matches.shown()),
        }

    return application


app = create_app()
