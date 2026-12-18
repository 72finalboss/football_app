"""Health of each live-score provider, so the app can say WHY live matches are missing instead of hiding it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import get_settings
from app.schemas.match_schema import LiveFeedProviderStatus, LiveFeedStatus

PROVIDERS = ("football-data.org", "api-football", "espn")
FOOTBALL_DATA_REGISTER_URL = "https://www.football-data.org/client/register"


@dataclass
class _ProviderState:
    last_checked: datetime | None = None
    last_ok: datetime | None = None
    last_error: str | None = None
    last_fixture_count: int = 0


class LiveFeedStatusRegistry:
    def __init__(self) -> None:
        self._state: dict[str, _ProviderState] = {p: _ProviderState() for p in PROVIDERS}
        self.last_sync_at: datetime | None = None
        self.last_poll_seconds: float | None = None
        self.polls = 0
        self.late_polls = 0

    def record_ok(self, provider: str, fixtures: int) -> None:
        st = self._state[provider]
        st.last_checked = st.last_ok = datetime.now(UTC)
        st.last_error = None
        st.last_fixture_count = fixtures

    def record_error(self, provider: str, message: str) -> None:
        st = self._state[provider]
        st.last_checked = datetime.now(UTC)
        st.last_error = message

    def last_error(self, provider: str) -> str | None:
        return self._state[provider].last_error

    def record_poll(self, seconds: float, interval: float) -> None:
        """One pass of the live poller that took `seconds`; late when longer than its `interval`."""
        self.last_poll_seconds = round(seconds, 2)
        self.polls += 1
        self.late_polls += int(seconds > interval)

    def mark_synced(self) -> None:
        self.last_sync_at = datetime.now(UTC)

    def reset(self) -> None:
        self.__init__()  # type: ignore[misc]

    def snapshot(self, live_matches: int) -> LiveFeedStatus:
        settings = get_settings()
        configured = {
            "football-data.org": bool(settings.football_data_api_token),
            "api-football": bool(settings.football_api_key),
            "espn": settings.enable_public_scoreboard,
        }
        providers = [
            LiveFeedProviderStatus(
                name=name,
                configured=configured[name],
                last_checked=st.last_checked,
                last_ok=st.last_ok,
                last_error=st.last_error,
                last_fixture_count=st.last_fixture_count,
            )
            for name, st in self._state.items()
        ]
        working = [p for p in providers if p.configured and p.last_ok is not None and p.last_error is None]
        hint_en = hint_vi = None
        first_sync_pending = settings.enable_live_auto_sync and not any(
            p.last_checked for p in providers if p.configured
        )
        if not working and first_sync_pending:
            # the auto-sync loads the rating indexes before its first pass: nothing has failed yet
            hint_en = "Loading today's fixtures: the first sync after the backend starts takes one to several minutes."
            hint_vi = (
                "Đang tải lịch thi đấu hôm nay: lần đồng bộ đầu tiên sau khi backend khởi động mất từ một đến vài phút."
            )
        elif not working:
            espn_err = self._state["espn"].last_error or ""
            reason_en = (
                "ESPN refuses requests from this network (HTTP 403)."
                if "403" in espn_err
                else "No live-score provider has answered yet."
            )
            reason_vi = (
                "ESPN từ chối truy cập từ mạng này (HTTP 403)."
                if "403" in espn_err
                else "Chưa có nguồn tỉ số trực tiếp nào phản hồi."
            )
            if not configured["football-data.org"]:
                hint_en = (
                    f"{reason_en} Get a free API token at {FOOTBALL_DATA_REGISTER_URL}, put "
                    "FOOTBALL_DATA_API_TOKEN=<token> in backend/.env and restart the backend."
                )
                hint_vi = (
                    f"{reason_vi} Đăng ký token miễn phí tại {FOOTBALL_DATA_REGISTER_URL}, thêm "
                    "FOOTBALL_DATA_API_TOKEN=<token> vào backend/.env rồi khởi động lại backend."
                )
            else:
                fd_err = self._state["football-data.org"].last_error
                hint_en = f"{reason_en} football-data.org: {fd_err or 'not checked yet'}."
                hint_vi = f"{reason_vi} football-data.org: {fd_err or 'chưa kiểm tra'}."
        return LiveFeedStatus(
            live_available=bool(working),
            providers=providers,
            last_sync_at=self.last_sync_at,
            live_matches=live_matches,
            hint_en=hint_en,
            hint_vi=hint_vi,
            last_poll_seconds=self.last_poll_seconds,
            polls=self.polls,
            late_polls=self.late_polls,
        )


live_feed_status = LiveFeedStatusRegistry()
