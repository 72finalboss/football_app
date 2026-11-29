"""WebSocket broadcaster pushing real-time probability ribbons and 11x11 matrices."""

from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.schemas.match_schema import MatchControlRequest, MatchFullStateResponse
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/matches/{match_id}")
async def match_live_websocket(websocket: WebSocket, match_id: str) -> None:
    """Stream real-time match probability updates and handle interactive playback commands."""
    match = live_match_manager.get_match(match_id)
    if match is None:
        await websocket.close(code=4404)
        return

    await websocket.accept()
    await websocket.send_text(match.to_full_state().model_dump_json())

    async def push_state(payload: MatchFullStateResponse) -> None:
        await websocket.send_text(payload.model_dump_json())

    live_match_manager.subscribe(match_id, push_state)
    try:
        while True:
            raw_msg = await websocket.receive_text()
            try:
                data = json.loads(raw_msg)
            except json.JSONDecodeError:
                continue

            action = data.get("action")
            if action == "ping":
                await websocket.send_json({"type": "pong"})
            elif action in ("play", "pause", "reset", "seek", "speed"):
                ctrl = MatchControlRequest(
                    action=action,
                    minute=data.get("minute"),
                    speed=data.get("speed"),
                )
                await live_match_manager.control_match(match_id, ctrl)
    except WebSocketDisconnect:
        pass
    finally:
        live_match_manager.unsubscribe(match_id, push_state)
