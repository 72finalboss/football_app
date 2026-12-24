"""WebSocket broadcaster pushing real-time probability ribbons and 11x11 matrices (push only: no client changes a
match)."""

from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.schemas.match_schema import MatchFullStateResponse
from app.services.live_feed_ingestor import live_match_manager

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/matches/{match_id}")
async def match_live_websocket(websocket: WebSocket, match_id: str) -> None:
    """Stream a match's updates to this viewer. The only message answered is `ping`: playback runs on each device,
    so a `play` / `seek` from an old app changes nothing for anyone."""
    match = live_match_manager.matches.get(match_id)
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

            if isinstance(data, dict) and data.get("action") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        live_match_manager.unsubscribe(match_id, push_state)
