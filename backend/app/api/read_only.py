"""The server's matches are shared by every viewer, so no client changes them: changes run on each device, in its
own copy of a match (`GET /matches/{id}/seed`)."""

from __future__ import annotations

from fastapi import HTTPException

from app.services.live_feed_ingestor import live_match_manager

READ_ONLY_MATCH = (
    "read_only_match: matches on the server are shared by every viewer and cannot be changed. "
    "Open the match in a sandbox to play with it on your own device."
)
CUSTOM_MATCH_ON_DEVICE = (
    "custom_match_on_device: custom matches are now created and kept on your device. Update the app to make one."
)
STATSBOMB_IMPORT_ON_DEVICE = (
    "statsbomb_import_on_device: imported StatsBomb matches are now played and kept on your device "
    "(GET /api/v1/statsbomb/seed). Update the app to import one."
)
ALERTS_ON_DEVICE = "alerts_on_device: alert rules are now kept and checked on your device. Update the app to use them."


def read_only_error(match_id: str) -> HTTPException:
    """403 for a change asked of a match the server has (404 when it has none)."""
    if live_match_manager.matches.get(match_id) is None:
        return HTTPException(status_code=404, detail=f"Match '{match_id}' not found")
    return HTTPException(status_code=403, detail=READ_ONLY_MATCH)

# the OpenAPI responses of a retired change route
READ_ONLY_RESPONSES: dict[int | str, dict[str, str]] = {
    403: {"description": "Every server match is read-only: change a copy of it on the device"},
    404: {"description": "No such match"},
}
