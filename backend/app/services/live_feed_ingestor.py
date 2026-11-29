"""Live & Classic Replay Match Manager, Playback Controller, and Custom Match Tracker."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.engine.momentum import build_ribbon_and_markers
from app.engine.odds_solver import solve_lambdas_from_1x2_odds
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import (
    CustomMatchCreateRequest,
    MatchControlRequest,
    MatchEvent,
    MatchEventCreateRequest,
    MatchFullStateResponse,
    MatchMode,
    MatchStateSnapshot,
    MatchStatus,
    MatchSummary,
    TrajectoryQueryResult,
)
from app.services.cache_service import cache_service
from app.services.db_service import db_service
from app.services.external_feed_adapter import fetch_external_live_fixtures

SubscriberCallback = Callable[[MatchFullStateResponse], Awaitable[None]]


def _make_short(name: str) -> str:
    words = [w for w in name.strip().split() if w]
    if len(words) >= 2:
        code = "".join(w[0] for w in words[:3]).upper()
        if len(code) >= 2:
            return code
    letters = "".join(ch for ch in name if ch.isalnum())
    return (letters[:3] or "FC").upper()


@dataclass
class ManagedMatch:
    """In-memory live/replay/custom/external match with full timeline and playback state."""

    match_id: str
    mode: MatchMode
    league_vi: str
    league_en: str
    home_team: str
    away_team: str
    home_short: str
    away_short: str
    lambda_home_pre: float
    lambda_away_pre: float
    current_minute: float
    initial_minute: float
    total_minutes: int = 90
    added_time: int = 4
    status: MatchStatus = "live"
    playback_speed: float = 1.0
    home_color: str = "#10B981"
    away_color: str = "#F97316"
    headline_vi: str = ""
    headline_en: str = ""
    all_scripted_events: list[MatchEvent] = field(default_factory=list)
    manual_state_override: MatchStateSnapshot | None = None

    def active_events(self) -> list[MatchEvent]:
        """Return events that have occurred up to `current_minute`."""
        return [
            ev
            for ev in sorted(self.all_scripted_events, key=lambda e: e.minute + e.added_minute)
            if (ev.minute + ev.added_minute) <= self.current_minute + 1e-9
        ]

    def build_engine(self, include_future_scripted: bool = False) -> TrajectoryEngine:
        evs = self.all_scripted_events if include_future_scripted else self.active_events()
        return TrajectoryEngine(
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            total_minutes=self.total_minutes,
            events=evs,
        )

    def current_state_snapshot(self) -> MatchStateSnapshot:
        eng = self.build_engine(include_future_scripted=False)
        inferred = eng.infer_state_at_minute(self.current_minute, inclusive=True)
        if self.manual_state_override is not None and not self.all_scripted_events:
            return self.manual_state_override
        if self.manual_state_override is not None:
            return MatchStateSnapshot(
                home_goals=max(inferred.home_goals, self.manual_state_override.home_goals),
                away_goals=max(inferred.away_goals, self.manual_state_override.away_goals),
                home_reds=max(inferred.home_reds, self.manual_state_override.home_reds),
                away_reds=max(inferred.away_reds, self.manual_state_override.away_reds),
            )
        return inferred

    def to_summary(self) -> MatchSummary:
        eng = self.build_engine(include_future_scripted=False)
        st = self.current_state_snapshot()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        return MatchSummary(
            match_id=self.match_id,
            mode=self.mode,
            league_vi=self.league_vi,
            league_en=self.league_en,
            home_team=self.home_team,
            away_team=self.away_team,
            home_short=self.home_short,
            away_short=self.away_short,
            home_color=self.home_color,
            away_color=self.away_color,
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            current_minute=round(self.current_minute, 1),
            total_minutes=self.total_minutes,
            added_time=self.added_time,
            status=self.status,
            playback_speed=self.playback_speed,
            state=st,
            probabilities=q.probabilities,
            headline_vi=self.headline_vi,
            headline_en=self.headline_en,
        )

    def to_full_state(self) -> MatchFullStateResponse:
        eng = self.build_engine(include_future_scripted=False)
        st = self.current_state_snapshot()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        ribbon, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not self.active_events() else None,
        )
        summary = MatchSummary(
            match_id=self.match_id,
            mode=self.mode,
            league_vi=self.league_vi,
            league_en=self.league_en,
            home_team=self.home_team,
            away_team=self.away_team,
            home_short=self.home_short,
            away_short=self.away_short,
            home_color=self.home_color,
            away_color=self.away_color,
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            current_minute=round(self.current_minute, 1),
            total_minutes=self.total_minutes,
            added_time=self.added_time,
            status=self.status,
            playback_speed=self.playback_speed,
            state=st,
            probabilities=q.probabilities,
            headline_vi=self.headline_vi,
            headline_en=self.headline_en,
        )
        return MatchFullStateResponse(
            match=summary,
            events=self.active_events(),
            markers=markers,
            ribbon=ribbon,
            current_query=q,
        )


def _seed_curated_matches() -> list[ManagedMatch]:
    """Create 4 curated live & classic replay matches covering key tactical archetypes."""
    return [
        ManagedMatch(
            match_id="live-epl-clash",
            mode="live",
            league_vi="Ngoại Hạng Anh · Trực Tiếp",
            league_en="Premier League · Live",
            home_team="Arsenal",
            away_team="Liverpool",
            home_short="ARS",
            away_short="LIV",
            lambda_home_pre=1.62,
            lambda_away_pre=1.38,
            current_minute=60.0,
            initial_minute=60.0,
            added_time=4,
            status="live",
            playback_speed=1.0,
            headline_vi="Arsenal đang dẫn 1–0 ở phút 60' — Thử hỏi nếu Liverpool gỡ hòa phút 65'!",
            headline_en="Arsenal lead 1–0 at 60' — Ask What-If Liverpool equalize at 65'!",
            all_scripted_events=[
                MatchEvent(id="epl-1", minute=28, type="goal", team="home", player="Bukayo Saka"),
                MatchEvent(id="epl-2", minute=68, type="goal", team="away", player="Mohamed Salah"),
                MatchEvent(id="epl-3", minute=79, type="red_card", team="away", player="Ibrahima Konaté"),
                MatchEvent(id="epl-4", minute=87, type="goal", team="home", player="Martin Ødegaard"),
            ],
        ),
        ManagedMatch(
            match_id="replay-redcard-siege",
            mode="replay",
            league_vi="Champions League · Kịch Bản Thẻ Đỏ",
            league_en="Champions League · Red Card Turning Point",
            home_team="Barcelona",
            away_team="Paris Saint-Germain",
            home_short="BAR",
            away_short="PSG",
            lambda_home_pre=1.72,
            lambda_away_pre=1.46,
            current_minute=60.0,
            initial_minute=60.0,
            added_time=5,
            status="paused",
            playback_speed=5.0,
            headline_vi="Dẫn 1–0 nhưng vừa nhận thẻ đỏ phút 59' — Bấm Play 5x xem bước ngoặt!",
            headline_en="Leading 1–0 right after a 59' red card — Hit Play 5x to watch the swing!",
            all_scripted_events=[
                MatchEvent(id="bar-1", minute=18, type="goal", team="home", player="Raphinha"),
                MatchEvent(id="bar-2", minute=59, type="red_card", team="home", player="Ronald Araújo"),
                MatchEvent(id="bar-3", minute=67, type="goal", team="away", player="Ousmane Dembélé"),
                MatchEvent(id="bar-4", minute=76, type="goal", team="away", player="Vitinha"),
                MatchEvent(id="bar-5", minute=89, type="goal", team="away", player="Kylian Mbappé"),
            ],
        ),
        ManagedMatch(
            match_id="replay-asean-finale",
            mode="replay",
            league_vi="ASEAN Cup · Bảo Toàn Tỉ Số",
            league_en="ASEAN Cup · Late Lead Defense",
            home_team="Việt Nam",
            away_team="Thái Lan",
            home_short="VIE",
            away_short="THA",
            lambda_home_pre=1.52,
            lambda_away_pre=1.24,
            current_minute=66.0,
            initial_minute=66.0,
            added_time=5,
            status="paused",
            playback_speed=5.0,
            headline_vi="Việt Nam dẫn 2–1 phút 66' — Hỏi Chatbot nếu tử thủ đến phút 80'!",
            headline_en="Vietnam lead 2–1 at 66' — Test holding the score through 80'!",
            all_scripted_events=[
                MatchEvent(id="vn-1", minute=29, type="goal", team="home", player="Nguyễn Xuân Son"),
                MatchEvent(id="vn-2", minute=58, type="goal", team="home", player="Nguyễn Xuân Son"),
                MatchEvent(id="vn-3", minute=64, type="goal", team="away", player="Suphanat Mueanta"),
                MatchEvent(id="vn-4", minute=79, type="red_card", team="away", player="Weerathep Pomphan"),
                MatchEvent(
                    id="vn-5",
                    minute=90,
                    added_minute=4,
                    type="goal",
                    team="home",
                    player="Nguyễn Hai Long",
                ),
            ],
        ),
        ManagedMatch(
            match_id="replay-istanbul-comeback",
            mode="replay",
            league_vi="Kinh Điển C1 · Lội Ngược Dòng 6 Phút",
            league_en="UCL Classic · 6-Minute Miracle Comeback",
            home_team="AC Milan",
            away_team="Liverpool",
            home_short="MIL",
            away_short="LIV",
            lambda_home_pre=1.56,
            lambda_away_pre=1.22,
            current_minute=52.0,
            initial_minute=52.0,
            added_time=3,
            status="paused",
            playback_speed=5.0,
            headline_vi="Milan dẫn 3–0 ở phút 52' (xác suất thắng >98%) trước 6 phút điên rồ!",
            headline_en="Milan lead 3–0 at 52' (>98% win prob) right before the 6-minute comeback!",
            all_scripted_events=[
                MatchEvent(id="ist-1", minute=1, type="goal", team="home", player="Paolo Maldini"),
                MatchEvent(id="ist-2", minute=39, type="goal", team="home", player="Hernán Crespo"),
                MatchEvent(id="ist-3", minute=44, type="goal", team="home", player="Hernán Crespo"),
                MatchEvent(id="ist-4", minute=54, type="goal", team="away", player="Steven Gerrard"),
                MatchEvent(id="ist-5", minute=56, type="goal", team="away", player="Vladimír Šmicer"),
                MatchEvent(id="ist-6", minute=60, type="goal", team="away", player="Xabi Alonso"),
            ],
        ),
    ]


class LiveMatchManager:
    """Central orchestrator for live match ticking, replay controls, custom matches, and WebSockets."""

    def __init__(self) -> None:
        self._matches: dict[str, ManagedMatch] = {m.match_id: m for m in _seed_curated_matches()}
        self._subscribers: dict[str, set[SubscriberCallback]] = {}
        self._ticker_task: asyncio.Task[None] | None = None
        self._running: bool = False

    async def start(self) -> None:
        await self.restore_custom_matches_from_db()
        if self._ticker_task is None or self._ticker_task.done():
            self._running = True
            self._ticker_task = asyncio.create_task(self._tick_loop())

    async def stop(self) -> None:
        self._running = False
        if self._ticker_task is not None:
            self._ticker_task.cancel()
            try:
                await self._ticker_task
            except asyncio.CancelledError:
                pass
            self._ticker_task = None

    async def restore_custom_matches_from_db(self) -> None:
        records = await db_service.load_custom_matches()
        for rec in records:
            if rec.match_id in self._matches:
                continue
            try:
                raw_evs = json.loads(rec.events_json or "[]")
                evs = [MatchEvent(**item) for item in raw_evs]
            except Exception:
                evs = []
            self._matches[rec.match_id] = ManagedMatch(
                match_id=rec.match_id,
                mode="custom",
                league_vi=rec.league_vi,
                league_en=rec.league_en,
                home_team=rec.home_team,
                away_team=rec.away_team,
                home_short=rec.home_short,
                away_short=rec.away_short,
                lambda_home_pre=rec.lambda_home_pre,
                lambda_away_pre=rec.lambda_away_pre,
                current_minute=rec.current_minute,
                initial_minute=rec.current_minute,
                added_time=rec.added_time,
                status="paused",
                playback_speed=1.0,
                headline_vi="Trận đấu tự tạo — Ghi nhận bàn thắng/thẻ đỏ trực tiếp!",
                headline_en="Custom tracked match — Log goals & red cards in real time!",
                all_scripted_events=evs,
                manual_state_override=MatchStateSnapshot(
                    home_goals=rec.home_goals,
                    away_goals=rec.away_goals,
                    home_reds=rec.home_reds,
                    away_reds=rec.away_reds,
                ),
            )

    def list_summaries(self) -> list[MatchSummary]:
        return [m.to_summary() for m in self._matches.values()]

    def get_match(self, match_id: str) -> ManagedMatch | None:
        return self._matches.get(match_id)

    async def get_full_state_cached(self, match_id: str) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        cache_key = f"match_state:{match_id}:{match.current_minute:.2f}:{len(match.active_events())}"
        cached = await cache_service.get(cache_key)
        if cached:
            try:
                return MatchFullStateResponse.model_validate_json(cached)
            except Exception:
                pass
        full = match.to_full_state()
        await cache_service.set(cache_key, full.model_dump_json(), ttl_seconds=60)
        return full

    async def query_match_minute(
        self,
        match_id: str,
        minute: float,
        home_goals: int | None = None,
        away_goals: int | None = None,
        home_reds: int | None = None,
        away_reds: int | None = None,
        added_time: int | None = None,
    ) -> TrajectoryQueryResult | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        eff_added = added_time if added_time is not None else match.added_time
        cache_key = (
            f"tr_q:{match_id}:{minute:.2f}:{home_goals}:{away_goals}:"
            f"{home_reds}:{away_reds}:{eff_added}:{len(match.active_events())}"
        )
        cached = await cache_service.get(cache_key)
        if cached:
            try:
                return TrajectoryQueryResult.model_validate_json(cached)
            except Exception:
                pass

        eng = match.build_engine(include_future_scripted=False)
        # If no explicit goals passed and match has manual initial state without events
        if (
            home_goals is None
            and away_goals is None
            and match.manual_state_override is not None
            and not match.active_events()
        ):
            ov = match.manual_state_override
            res = eng.query(
                minute=minute,
                home_goals=ov.home_goals,
                away_goals=ov.away_goals,
                home_reds=ov.home_reds if home_reds is None else home_reds,
                away_reds=ov.away_reds if away_reds is None else away_reds,
                added_time=eff_added,
            )
        else:
            res = eng.query(
                minute=minute,
                home_goals=home_goals,
                away_goals=away_goals,
                home_reds=home_reds,
                away_reds=away_reds,
                added_time=eff_added,
            )
        await cache_service.set(cache_key, res.model_dump_json(), ttl_seconds=120)
        return res

    async def create_custom_match(self, req: CustomMatchCreateRequest) -> MatchFullStateResponse:
        if req.odds_home is not None and req.odds_draw is not None and req.odds_away is not None:
            solved = solve_lambdas_from_1x2_odds(
                odds_home=req.odds_home,
                odds_draw=req.odds_draw,
                odds_away=req.odds_away,
            )
            lam_h = solved.lambda_home_pre
            lam_a = solved.lambda_away_pre
        else:
            lam_h = req.lambda_home_pre or 1.55
            lam_a = req.lambda_away_pre or 1.20

        match_id = f"custom-{uuid.uuid4().hex[:8]}"
        h_short = _make_short(req.home_team)
        a_short = _make_short(req.away_team)

        seed_events: list[MatchEvent] = []
        # Synthesize clean initial markers if user starts match mid-game with goals/reds
        if req.initial_minute > 0 and (
            req.home_goals > 0 or req.away_goals > 0 or req.home_reds > 0 or req.away_reds > 0
        ):
            total_items = req.home_goals + req.away_goals + req.home_reds + req.away_reds
            spacing = max(1.0, req.initial_minute / (total_items + 1))
            cursor = spacing
            for k in range(req.home_goals):
                seed_events.append(
                    MatchEvent(
                        id=f"{match_id}-hg-{k}",
                        minute=round(min(req.initial_minute, cursor), 1),
                        type="goal",
                        team="home",
                        player=req.home_team,
                    )
                )
                cursor += spacing
            for k in range(req.away_goals):
                seed_events.append(
                    MatchEvent(
                        id=f"{match_id}-ag-{k}",
                        minute=round(min(req.initial_minute, cursor), 1),
                        type="goal",
                        team="away",
                        player=req.away_team,
                    )
                )
                cursor += spacing
            for k in range(req.home_reds):
                seed_events.append(
                    MatchEvent(
                        id=f"{match_id}-hr-{k}",
                        minute=round(min(req.initial_minute, cursor), 1),
                        type="red_card",
                        team="home",
                        player=req.home_team,
                    )
                )
                cursor += spacing
            for k in range(req.away_reds):
                seed_events.append(
                    MatchEvent(
                        id=f"{match_id}-ar-{k}",
                        minute=round(min(req.initial_minute, cursor), 1),
                        type="red_card",
                        team="away",
                        player=req.away_team,
                    )
                )
                cursor += spacing

        managed = ManagedMatch(
            match_id=match_id,
            mode="custom",
            league_vi=req.league_vi,
            league_en=req.league_en,
            home_team=req.home_team.strip(),
            away_team=req.away_team.strip(),
            home_short=h_short,
            away_short=a_short,
            lambda_home_pre=lam_h,
            lambda_away_pre=lam_a,
            current_minute=req.initial_minute,
            initial_minute=req.initial_minute,
            added_time=req.added_time,
            status="live" if req.auto_tick else "paused",
            playback_speed=1.0,
            headline_vi=f"xG đầu trận: {lam_h:.2f} vs {lam_a:.2f} · Theo dõi trực tiếp & giả lập What-If",
            headline_en=f"Pre-match xG: {lam_h:.2f} vs {lam_a:.2f} · Live tracker & What-If simulator",
            all_scripted_events=seed_events,
            manual_state_override=MatchStateSnapshot(
                home_goals=req.home_goals,
                away_goals=req.away_goals,
                home_reds=req.home_reds,
                away_reds=req.away_reds,
            ),
        )
        self._matches[match_id] = managed
        st = managed.current_state_snapshot()
        await db_service.upsert_custom_match(
            match_id=match_id,
            home_team=managed.home_team,
            away_team=managed.away_team,
            home_short=h_short,
            away_short=a_short,
            league_vi=managed.league_vi,
            league_en=managed.league_en,
            lambda_home_pre=lam_h,
            lambda_away_pre=lam_a,
            current_minute=managed.current_minute,
            added_time=managed.added_time,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            events=managed.all_scripted_events,
        )
        return managed.to_full_state()

    async def add_live_event(
        self,
        match_id: str,
        req: MatchEventCreateRequest,
    ) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        ev_min = req.minute if req.minute is not None else match.current_minute
        if ev_min > match.current_minute:
            match.current_minute = ev_min

        ev = MatchEvent(
            id=f"ev-{uuid.uuid4().hex[:6]}",
            minute=round(min(float(match.total_minutes), ev_min), 1),
            added_minute=max(0, int(round(ev_min - match.total_minutes))) if ev_min > match.total_minutes else 0,
            type=req.type,
            team=req.team,
            player=req.player.strip() or (match.home_team if req.team == "home" else match.away_team),
        )
        # Keep only active events if user injects a custom event into a replay/live match
        match.all_scripted_events = match.active_events() + [ev]
        match.manual_state_override = None

        await cache_service.delete_prefix(f"match_state:{match_id}")
        await cache_service.delete_prefix(f"tr_q:{match_id}")

        full = match.to_full_state()
        if match.mode == "custom":
            st = full.match.state
            await db_service.upsert_custom_match(
                match_id=match.match_id,
                home_team=match.home_team,
                away_team=match.away_team,
                home_short=match.home_short,
                away_short=match.away_short,
                league_vi=match.league_vi,
                league_en=match.league_en,
                lambda_home_pre=match.lambda_home_pre,
                lambda_away_pre=match.lambda_away_pre,
                current_minute=match.current_minute,
                added_time=match.added_time,
                home_goals=st.home_goals,
                away_goals=st.away_goals,
                home_reds=st.home_reds,
                away_reds=st.away_reds,
                events=match.all_scripted_events,
            )
        await self._broadcast(match_id, full)
        return full

    async def control_match(
        self,
        match_id: str,
        req: MatchControlRequest,
    ) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        full_end = float(match.total_minutes + match.added_time)

        if req.action == "play":
            if match.current_minute >= full_end:
                match.current_minute = 0.0
            match.status = "live"
            if req.speed is not None:
                match.playback_speed = req.speed
        elif req.action == "pause":
            match.status = "paused"
        elif req.action == "reset":
            match.current_minute = match.initial_minute if req.minute is None else req.minute
            match.status = "paused"
        elif req.action == "seek" and req.minute is not None:
            match.current_minute = max(0.0, min(full_end, float(req.minute)))
            if match.current_minute >= full_end:
                match.status = "ft"
        elif req.action == "speed" and req.speed is not None:
            match.playback_speed = req.speed

        await cache_service.delete_prefix(f"match_state:{match_id}")
        full = match.to_full_state()
        await self._broadcast(match_id, full)
        return full

    async def sync_external_matches(self) -> list[MatchSummary]:
        ext_list = await fetch_external_live_fixtures()
        for ext in ext_list:
            self._matches[ext.match_id] = ManagedMatch(
                match_id=ext.match_id,
                mode="external",
                league_vi=ext.league_vi,
                league_en=ext.league_en,
                home_team=ext.home_team,
                away_team=ext.away_team,
                home_short=ext.home_short,
                away_short=ext.away_short,
                lambda_home_pre=ext.lambda_home_pre,
                lambda_away_pre=ext.lambda_away_pre,
                current_minute=ext.current_minute,
                initial_minute=ext.current_minute,
                added_time=ext.added_time,
                status=ext.status,
                playback_speed=1.0,
                headline_vi="Đồng bộ từ bảng tỉ số trực tiếp",
                headline_en="Synced from external live scoreboard",
                all_scripted_events=ext.events,
                manual_state_override=ext.state if not ext.events else None,
            )
        return self.list_summaries()

    def subscribe(self, match_id: str, callback: SubscriberCallback) -> None:
        self._subscribers.setdefault(match_id, set()).add(callback)

    def unsubscribe(self, match_id: str, callback: SubscriberCallback) -> None:
        subs = self._subscribers.get(match_id)
        if subs:
            subs.discard(callback)

    async def _broadcast(self, match_id: str, payload: MatchFullStateResponse) -> None:
        subs = list(self._subscribers.get(match_id, set()))
        for cb in subs:
            try:
                await cb(payload)
            except Exception:
                self.unsubscribe(match_id, cb)

    async def _tick_loop(self) -> None:
        """Advance live/playing matches every 1.0s scaled by playback_speed."""
        while self._running:
            await asyncio.sleep(1.0)
            for match_id, match in list(self._matches.items()):
                if match.status != "live":
                    continue
                subs = self._subscribers.get(match_id)
                # Advance if someone is watching via WebSocket OR if it's a replay/custom set to live
                if not subs and match.mode == "live":
                    # Gentle live loop between 60' and 94' for lobby realism
                    step = 0.25
                else:
                    # 1x = 0.5 match-min/sec, 5x = 2.0 match-min/sec, 10x = 4.0 match-min/sec
                    step = 0.4 * match.playback_speed

                full_end = float(match.total_minutes + match.added_time)
                next_min = match.current_minute + step
                if next_min >= full_end:
                    if match.mode == "live" and not subs:
                        match.current_minute = match.initial_minute
                    else:
                        match.current_minute = full_end
                        match.status = "ft"
                else:
                    match.current_minute = round(next_min, 2)

                if subs:
                    await self._broadcast(match_id, match.to_full_state())


live_match_manager = LiveMatchManager()
