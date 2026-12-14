"""FastAPI routers for matches, Coach & Broadcast analytics, What-If simulations, and WebSockets."""

from app.api.routes_coach_broadcast import router as coach_broadcast_router
from app.api.routes_match import router as match_router
from app.api.routes_whatif import router as whatif_router
from app.api.ws_live import router as ws_router

__all__ = [
    "coach_broadcast_router",
    "match_router",
    "whatif_router",
    "ws_router",
]
