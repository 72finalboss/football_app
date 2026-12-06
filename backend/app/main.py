"""FastAPI application entrypoint for LiveProb Pro — Coach & Broadcast Football Analytics Suite."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import coach_broadcast_router, match_router, whatif_router, ws_router
from app.config import get_settings
from app.engine.trajectory import TrajectoryEngine
from app.services.cache_service import cache_service
from app.services.db_service import db_service
from app.services.live_feed_ingestor import live_match_manager


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize Redis cache, async SQLAlchemy DB, and live match ticker on startup."""
    await cache_service.connect()
    await db_service.init()
    await live_match_manager.start()
    try:
        yield
    finally:
        await live_match_manager.stop()
        await db_service.close()
        await cache_service.close()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="2.1.0",
        description=(
            "Quantitative Live Football Analytics for Coaches & Broadcasters: "
            "Win-Probability Ribbon, Bayesian Live-Stats Engine, 11x11 Exact Score Matrix, "
            "Coach's Tactical Decision Lab, Broadcast Caster Desk, 2-Leg Knockout/ET/Pens, "
            "and Bilingual (VI/EN) Chained What-If Simulator API."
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

    application.include_router(match_router)
    application.include_router(coach_broadcast_router)
    application.include_router(whatif_router)
    application.include_router(ws_router)

    @application.get("/api/v1/health", tags=["system"])
    async def health_check() -> dict[str, Any]:
        t0 = time.perf_counter()
        sample = TrajectoryEngine().query(minute=65.0, home_goals=1, away_goals=0)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "status": "ok",
            "version": "2.1.0",
            "engine_query_latency_ms": latency_ms,
            "sample_home_win": sample.probabilities.home_win,
            "cache": cache_service.health_status(),
            "database": db_service.health_status(),
            "active_matches": len(live_match_manager.list_summaries()),
        }

    return application


app = create_app()
