"""Live & Classic Replay Match Manager v2: Bayesian Stats, Shot-Maps, Knockout 2-Leg, Radar & Alerts."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    summarize_bayesian_adjustment,
)
from app.engine.broadcast_caster import build_caster_desk
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.momentum import build_ribbon_and_markers
from app.engine.strength_model import compute_lambdas_from_team_ratings
from app.engine.tactical_coach import (
    compute_goal_timing_threat,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import (
    AlertRuleResponse,
    BroadcastCasterDeskResponse,
    CoachDecisionLabResponse,
    MatchAnalyticsResponse,
    ShotEvent,
)
from app.schemas.match_schema import (
    CustomMatchCreateRequest,
    KnockoutConfig,
    LiveTacticalStats,
    MatchControlRequest,
    MatchEvent,
    MatchEventCreateRequest,
    MatchFullStateResponse,
    MatchMode,
    MatchRadarSummary,
    MatchStateSnapshot,
    MatchStatus,
    MatchSummary,
    TeamSide,
    TrajectoryQueryResult,
)
from app.services.cache_service import cache_service
from app.services.db_service import _alert_to_schema, db_service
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
    """In-memory live/replay/custom/external match with tactical telemetry, shots, and knockout state."""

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
    base_home_possession: float = 52.0
    all_scripted_events: list[MatchEvent] = field(default_factory=list)
    all_scripted_shots: list[ShotEvent] = field(default_factory=list)
    manual_state_override: MatchStateSnapshot | None = None
    manual_stats_override: LiveTacticalStats | None = None
    knockout_config: KnockoutConfig = field(default_factory=KnockoutConfig)

    def active_events(self) -> list[MatchEvent]:
        """Return events that have occurred up to `current_minute`."""
        return [
            ev
            for ev in sorted(self.all_scripted_events, key=lambda e: e.minute + e.added_minute)
            if (ev.minute + ev.added_minute) <= self.current_minute + 1e-9
        ]

    def active_shots(self) -> list[ShotEvent]:
        """Return pitch shots that have occurred up to `current_minute`."""
        return [
            sh
            for sh in sorted(self.all_scripted_shots, key=lambda s: s.minute)
            if sh.minute <= self.current_minute + 1e-9
        ]

    def current_live_stats(self) -> LiveTacticalStats:
        """Compute live tactical telemetry from active shots or user override."""
        if self.manual_stats_override is not None:
            return self.manual_stats_override

        shots = self.active_shots()
        h_shots_list = [s for s in shots if s.team == "home"]
        a_shots_list = [s for s in shots if s.team == "away"]

        h_xg = round(sum(s.xg for s in h_shots_list), 2)
        a_xg = round(sum(s.xg for s in a_shots_list), 2)
        h_sot = sum(1 for s in h_shots_list if s.outcome in ("goal", "saved"))
        a_sot = sum(1 for s in a_shots_list if s.outcome in ("goal", "saved"))
        h_bc = sum(1 for s in h_shots_list if s.xg >= 0.30)
        a_bc = sum(1 for s in a_shots_list if s.xg >= 0.30)

        # Red cards shift possession organically
        st = self.current_state_snapshot(use_stats=False)
        h_poss = max(22.0, min(78.0, self.base_home_possession - 8.5 * st.home_reds + 8.5 * st.away_reds))
        a_poss = round(100.0 - h_poss, 1)
        prog = min(1.0, max(0.0, self.current_minute / float(max(1, self.total_minutes))))

        h_da = int(round((34 + 30 * (h_poss / 100.0)) * prog + len(h_shots_list) * 2.4))
        a_da = int(round((34 + 30 * (a_poss / 100.0)) * prog + len(a_shots_list) * 2.4))
        h_cor = int(round(max(0, len(h_shots_list) * 0.45 + 2.5 * prog * (h_poss / 50.0))))
        a_cor = int(round(max(0, len(a_shots_list) * 0.45 + 2.5 * prog * (a_poss / 50.0))))

        return LiveTacticalStats(
            home_xg=h_xg,
            away_xg=a_xg,
            home_shots=len(h_shots_list),
            away_shots=len(a_shots_list),
            home_sot=h_sot,
            away_sot=a_sot,
            home_big_chances=h_bc,
            away_big_chances=a_bc,
            home_possession=round(h_poss, 1),
            away_possession=a_poss,
            home_dangerous_attacks=h_da,
            away_dangerous_attacks=a_da,
            home_corners=h_cor,
            away_corners=a_cor,
        )

    def build_engine(
        self,
        include_future_scripted: bool = False,
        include_live_stats: bool = True,
    ) -> TrajectoryEngine:
        evs = self.all_scripted_events if include_future_scripted else self.active_events()
        stats = self.current_live_stats() if include_live_stats else None
        return TrajectoryEngine(
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            total_minutes=self.total_minutes,
            events=evs,
            live_stats=stats,
        )

    def current_state_snapshot(self, use_stats: bool = True) -> MatchStateSnapshot:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=use_stats)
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

    def _compute_radar(
        self,
        eng: TrajectoryEngine,
        cur_q: TrajectoryQueryResult,
        ko_enabled: bool,
    ) -> MatchRadarSummary:
        # Compare kickoff favorite win prob vs current win prob to detect upsets
        pre_q = eng.query(0.0, 0, 0, 0, 0, added_time=self.added_time, use_live_stats=False)
        fav_is_home = pre_q.probabilities.home_win >= pre_q.probabilities.away_win
        fav_drop = (
            pre_q.probabilities.home_win - cur_q.probabilities.home_win
            if fav_is_home
            else pre_q.probabilities.away_win - cur_q.probabilities.away_win
        )
        upset_score = round(max(0.0, min(100.0, fav_drop * 165.0)), 1)

        goal_threat = compute_goal_timing_threat(eng, cur_q)
        tension_10m = goal_threat.next_10m

        mh = cur_q.bayesian_multiplier_home
        ma = cur_q.bayesian_multiplier_away
        if mh >= ma:
            surge_mult = round(mh, 2)
            surge_team = self.home_short
        else:
            surge_mult = round(ma, 2)
            surge_team = self.away_short

        tags: list[str] = []
        if ko_enabled:
            tags.append("knockout_2leg" if self.knockout_config.is_two_leg else "knockout")
        if upset_score >= 22.0:
            tags.append("upset_alert")
        if tension_10m >= 0.28 and self.current_minute < self.total_minutes + self.added_time:
            tags.append("goal_tension")
        if surge_mult >= 1.15:
            tags.append("tactical_surge")
        if cur_q.state.home_reds > 0 or cur_q.state.away_reds > 0:
            tags.append("red_card_chaos")

        return MatchRadarSummary(
            upset_score=upset_score,
            late_goal_tension_10m=round(tension_10m, 4),
            tactical_surge_mult=surge_mult,
            tactical_surge_team=surge_team,
            tags=tags,
        )

    def to_summary(self) -> MatchSummary:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=True)
        st = self.current_state_snapshot()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        radar = self._compute_radar(eng, q, self.knockout_config.enabled)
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
            live_stats=self.current_live_stats(),
            knockout=self.knockout_config,
            radar=radar,
        )

    def to_full_state(self) -> MatchFullStateResponse:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=True)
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
        radar = self._compute_radar(eng, q, self.knockout_config.enabled)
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
            live_stats=self.current_live_stats(),
            knockout=self.knockout_config,
            radar=radar,
        )
        return MatchFullStateResponse(
            match=summary,
            events=self.active_events(),
            markers=markers,
            ribbon=ribbon,
            current_query=q,
        )

    def to_analytics(self) -> MatchAnalyticsResponse:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=True)
        st = self.current_state_snapshot()
        stats = self.current_live_stats()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        _, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not self.active_events() else None,
        )
        shots = self.active_shots()
        bayes = summarize_bayesian_adjustment(
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            minute=self.current_minute,
            live_stats=stats,
            home_team=self.home_team,
            away_team=self.away_team,
            total_minutes=self.total_minutes,
            added_time=self.added_time,
        )
        goal_threat = compute_goal_timing_threat(eng, q)
        zones, home_fin, away_fin = compute_zone_and_finishing_diagnostics(shots, stats, st)
        wave = build_attack_momentum_wave(
            current_minute=self.current_minute,
            shots=shots,
            events=self.active_events(),
            live_stats=stats,
            home_team_seed=self.home_team,
        )
        board, mvp = compute_player_wpa_leaderboard(
            markers=markers,
            shots=shots,
            regular_minutes=self.total_minutes,
        )
        ko = evaluate_knockout_qualification(q, self.lambda_home_pre, self.lambda_away_pre, self.knockout_config)
        return MatchAnalyticsResponse(
            match_id=self.match_id,
            minute=round(self.current_minute, 1),
            live_stats=stats,
            bayesian=bayes,
            goal_threat=goal_threat,
            momentum_wave=wave,
            shots=shots,
            pitch_zones=zones,
            home_finishing=home_fin,
            away_finishing=away_fin,
            wpa_leaderboard=board,
            mvp=mvp,
            knockout=ko,
        )

    def to_coach_lab(self, focus_side: TeamSide = "home") -> CoachDecisionLabResponse:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=True)
        st = self.current_state_snapshot()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        return evaluate_coach_decision_lab(
            match_id=self.match_id,
            engine=eng,
            query_result=q,
            home_team=self.home_team,
            away_team=self.away_team,
            focus_side=focus_side,
            knockout_config=self.knockout_config,
        )

    def to_broadcast_desk(self) -> BroadcastCasterDeskResponse:
        eng = self.build_engine(include_future_scripted=False, include_live_stats=True)
        st = self.current_state_snapshot()
        stats = self.current_live_stats()
        q = eng.query(
            minute=self.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        _, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not self.active_events() else None,
        )
        analytics = self.to_analytics()
        coach_lab = self.to_coach_lab(focus_side="home")
        return build_caster_desk(
            match_id=self.match_id,
            home_team=self.home_team,
            away_team=self.away_team,
            home_short=self.home_short,
            away_short=self.away_short,
            engine=eng,
            query_result=q,
            live_stats=stats,
            bayesian=analytics.bayesian,
            markers=markers,
            pitch_zones=analytics.pitch_zones,
            home_finishing=analytics.home_finishing,
            away_finishing=analytics.away_finishing,
            mvp=analytics.mvp,
            knockout=analytics.knockout,
            knockout_config=self.knockout_config,
            goal_threat=analytics.goal_threat,
            coach_lab=coach_lab,
        )


def _seed_curated_matches() -> list[ManagedMatch]:
    """Create 5 flagship live, 2-leg knockout, and classic replay matches with realistic shot-maps."""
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
            base_home_possession=54.5,
            headline_vi="Arsenal đang dẫn 1–0 phút 60' · xG ép sân — Thử Phòng Chiến Thuật HLV & What-If!",
            headline_en="Arsenal lead 1–0 at 60' with high xG pressure — Explore Coach's Tactical Lab & What-If!",
            all_scripted_events=[
                MatchEvent(id="epl-1", minute=28, type="goal", team="home", player="Bukayo Saka"),
                MatchEvent(id="epl-2", minute=68, type="goal", team="away", player="Mohamed Salah"),
                MatchEvent(id="epl-3", minute=79, type="red_card", team="away", player="Ibrahima Konaté"),
                MatchEvent(id="epl-4", minute=87, type="goal", team="home", player="Martin Ødegaard"),
            ],
            all_scripted_shots=[
                ShotEvent(id="es1", minute=9, team="home", player="Kai Havertz", x=88, y=54, xg=0.19, outcome="saved"),
                ShotEvent(
                    id="es2", minute=17, team="away", player="Luis Díaz", x=16, y=38, xg=0.14, outcome="off_target"
                ),
                ShotEvent(id="es3", minute=28, team="home", player="Bukayo Saka", x=91, y=62, xg=0.36, outcome="goal"),
                ShotEvent(
                    id="es4", minute=36, team="home", player="Martin Ødegaard", x=82, y=46, xg=0.12, outcome="blocked"
                ),
                ShotEvent(
                    id="es5", minute=43, team="away", player="Mohamed Salah", x=14, y=65, xg=0.27, outcome="saved"
                ),
                ShotEvent(id="es6", minute=51, team="home", player="Declan Rice", x=80, y=50, xg=0.15, outcome="saved"),
                ShotEvent(
                    id="es7", minute=56, team="home", player="Gabriel Martinelli", x=89, y=34, xg=0.33, outcome="saved"
                ),
                ShotEvent(
                    id="es8", minute=68, team="away", player="Mohamed Salah", x=11, y=58, xg=0.42, outcome="goal"
                ),
                ShotEvent(
                    id="es9", minute=74, team="away", player="Darwin Núñez", x=15, y=45, xg=0.22, outcome="off_target"
                ),
                ShotEvent(
                    id="es10", minute=87, team="home", player="Martin Ødegaard", x=87, y=48, xg=0.39, outcome="goal"
                ),
            ],
        ),
        ManagedMatch(
            match_id="replay-ucl-knockout-2leg",
            mode="replay",
            league_vi="Champions League · Tứ Kết Lượt Về (Tổng 4–4)",
            league_en="Champions League · QF 2nd Leg (Agg 4–4)",
            home_team="Manchester City",
            away_team="Real Madrid",
            home_short="MCI",
            away_short="RMA",
            lambda_home_pre=1.74,
            lambda_away_pre=1.28,
            current_minute=72.0,
            initial_minute=72.0,
            added_time=5,
            status="paused",
            playback_speed=5.0,
            base_home_possession=64.0,
            headline_vi="Tổng tỉ số 4–4 ở phút 72'! Man City ép sân 2.2 xG — Xem xác suất Hiệp phụ & Luân lưu!",
            headline_en="Aggregate tied 4–4 at 72'! City surging on 2.2 xG — Live Extra Time & Penalties forecast!",
            knockout_config=KnockoutConfig(
                enabled=True,
                is_two_leg=True,
                first_leg_home_goals=3,
                first_leg_away_goals=3,
                home_penalty_skill=0.505,
            ),
            all_scripted_events=[
                MatchEvent(id="ko-1", minute=12, type="goal", team="away", player="Rodrygo"),
                MatchEvent(id="ko-2", minute=68, type="goal", team="home", player="Kevin De Bruyne"),
                MatchEvent(id="ko-3", minute=84, type="goal", team="home", player="Erling Haaland"),
            ],
            all_scripted_shots=[
                ShotEvent(id="ks1", minute=12, team="away", player="Rodrygo", x=9, y=54, xg=0.46, outcome="goal"),
                ShotEvent(
                    id="ks2", minute=19, team="home", player="Erling Haaland", x=93, y=49, xg=0.41, outcome="off_target"
                ),
                ShotEvent(
                    id="ks3", minute=27, team="home", player="Kevin De Bruyne", x=79, y=55, xg=0.14, outcome="saved"
                ),
                ShotEvent(
                    id="ks4", minute=35, team="home", player="Bernardo Silva", x=86, y=61, xg=0.22, outcome="blocked"
                ),
                ShotEvent(
                    id="ks5", minute=44, team="away", player="Vinícius Júnior", x=18, y=34, xg=0.16, outcome="saved"
                ),
                ShotEvent(id="ks6", minute=53, team="home", player="Phil Foden", x=84, y=42, xg=0.19, outcome="saved"),
                ShotEvent(
                    id="ks7", minute=61, team="home", player="Jack Grealish", x=88, y=31, xg=0.25, outcome="saved"
                ),
                ShotEvent(
                    id="ks8", minute=68, team="home", player="Kevin De Bruyne", x=91, y=46, xg=0.44, outcome="goal"
                ),
                ShotEvent(
                    id="ks9",
                    minute=71,
                    team="home",
                    player="Kevin De Bruyne",
                    x=89,
                    y=52,
                    xg=0.35,
                    outcome="off_target",
                ),
                ShotEvent(
                    id="ks10", minute=84, team="home", player="Erling Haaland", x=94, y=50, xg=0.52, outcome="goal"
                ),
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
            base_home_possession=52.0,
            headline_vi="Dẫn 1–0 nhưng vừa nhận thẻ đỏ phút 59' — Bấm Play 5x xem bước ngoặt & WPA!",
            headline_en="Leading 1–0 right after a 59' red card — Hit Play 5x to watch the WPA swing!",
            all_scripted_events=[
                MatchEvent(id="bar-1", minute=18, type="goal", team="home", player="Raphinha"),
                MatchEvent(id="bar-2", minute=59, type="red_card", team="home", player="Ronald Araújo"),
                MatchEvent(id="bar-3", minute=67, type="goal", team="away", player="Ousmane Dembélé"),
                MatchEvent(id="bar-4", minute=76, type="goal", team="away", player="Vitinha"),
                MatchEvent(id="bar-5", minute=89, type="goal", team="away", player="Kylian Mbappé"),
            ],
            all_scripted_shots=[
                ShotEvent(id="bs1", minute=18, team="home", player="Raphinha", x=92, y=55, xg=0.45, outcome="goal"),
                ShotEvent(
                    id="bs2",
                    minute=26,
                    team="home",
                    player="Robert Lewandowski",
                    x=87,
                    y=47,
                    xg=0.24,
                    outcome="off_target",
                ),
                ShotEvent(
                    id="bs3", minute=38, team="away", player="Kylian Mbappé", x=14, y=40, xg=0.28, outcome="saved"
                ),
                ShotEvent(
                    id="bs4", minute=52, team="away", player="Bradley Barcola", x=16, y=35, xg=0.21, outcome="blocked"
                ),
                ShotEvent(
                    id="bs5", minute=67, team="away", player="Ousmane Dembélé", x=11, y=62, xg=0.39, outcome="goal"
                ),
                ShotEvent(id="bs6", minute=76, team="away", player="Vitinha", x=22, y=50, xg=0.13, outcome="goal"),
                ShotEvent(
                    id="bs7", minute=89, team="away", player="Kylian Mbappé", x=10, y=48, xg=0.58, outcome="goal"
                ),
            ],
        ),
        ManagedMatch(
            match_id="replay-asean-finale",
            mode="replay",
            league_vi="ASEAN Cup · Chung Kết Bảo Toàn Tỉ Số",
            league_en="ASEAN Cup Final · Late Lead Defense",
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
            base_home_possession=48.5,
            headline_vi="Việt Nam dẫn 2–1 phút 66' — Xem chuỗi What-If & đặt Cảnh báo xác suất!",
            headline_en="Vietnam lead 2–1 at 66' — Test chained What-Ifs & live threshold alerts!",
            all_scripted_events=[
                MatchEvent(id="vn-1", minute=29, type="goal", team="home", player="Nguyễn Xuân Son"),
                MatchEvent(id="vn-2", minute=58, type="goal", team="home", player="Nguyễn Xuân Son"),
                MatchEvent(id="vn-3", minute=64, type="goal", team="away", player="Suphanat Mueanta"),
                MatchEvent(id="vn-4", minute=79, type="red_card", team="away", player="Weerathep Pomphan"),
                MatchEvent(id="vn-5", minute=90, added_minute=4, type="goal", team="home", player="Nguyễn Hai Long"),
            ],
            all_scripted_shots=[
                ShotEvent(
                    id="vs1", minute=14, team="home", player="Nguyễn Quang Hải", x=81, y=56, xg=0.11, outcome="saved"
                ),
                ShotEvent(
                    id="vs2", minute=29, team="home", player="Nguyễn Xuân Son", x=91, y=48, xg=0.41, outcome="goal"
                ),
                ShotEvent(
                    id="vs3", minute=41, team="away", player="Patrik Gustavsson", x=15, y=47, xg=0.25, outcome="saved"
                ),
                ShotEvent(
                    id="vs4", minute=58, team="home", player="Nguyễn Xuân Son", x=89, y=54, xg=0.37, outcome="goal"
                ),
                ShotEvent(
                    id="vs5", minute=64, team="away", player="Suphanat Mueanta", x=14, y=60, xg=0.31, outcome="goal"
                ),
                ShotEvent(
                    id="vs6", minute=94, team="home", player="Nguyễn Hai Long", x=74, y=50, xg=0.48, outcome="goal"
                ),
            ],
        ),
        ManagedMatch(
            match_id="replay-istanbul-comeback",
            mode="replay",
            league_vi="Kinh Điển C1 · Lội Ngược Dòng 6 Phút",
            league_en="UCL Final Classic · 6-Minute Miracle",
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
            base_home_possession=55.0,
            headline_vi="Milan dẫn 3–0 phút 52' (>98% vô địch) ngay trước 6 phút điên rồ lịch sử!",
            headline_en="Milan lead 3–0 at 52' (>98% to lift trophy) right before the 6-minute miracle!",
            knockout_config=KnockoutConfig(enabled=True, is_two_leg=False, home_penalty_skill=0.48),
            all_scripted_events=[
                MatchEvent(id="ist-1", minute=1, type="goal", team="home", player="Paolo Maldini"),
                MatchEvent(id="ist-2", minute=39, type="goal", team="home", player="Hernán Crespo"),
                MatchEvent(id="ist-3", minute=44, type="goal", team="home", player="Hernán Crespo"),
                MatchEvent(id="ist-4", minute=54, type="goal", team="away", player="Steven Gerrard"),
                MatchEvent(id="ist-5", minute=56, type="goal", team="away", player="Vladimír Šmicer"),
                MatchEvent(id="ist-6", minute=60, type="goal", team="away", player="Xabi Alonso"),
            ],
            all_scripted_shots=[
                ShotEvent(id="is1", minute=1, team="home", player="Paolo Maldini", x=89, y=47, xg=0.22, outcome="goal"),
                ShotEvent(
                    id="is2", minute=39, team="home", player="Hernán Crespo", x=94, y=51, xg=0.61, outcome="goal"
                ),
                ShotEvent(
                    id="is3", minute=44, team="home", player="Hernán Crespo", x=90, y=45, xg=0.44, outcome="goal"
                ),
                ShotEvent(
                    id="is4", minute=54, team="away", player="Steven Gerrard", x=14, y=52, xg=0.21, outcome="goal"
                ),
                ShotEvent(
                    id="is5", minute=56, team="away", player="Vladimír Šmicer", x=24, y=57, xg=0.09, outcome="goal"
                ),
                ShotEvent(id="is6", minute=60, team="away", player="Xabi Alonso", x=10, y=50, xg=0.76, outcome="goal"),
            ],
        ),
    ]


class LiveMatchManager:
    """Central orchestrator for live ticking, replay controls, Bayesian stats, markets, and alerts."""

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
                headline_vi="Trận đấu tự tạo — Ghi nhận bàn thắng, thẻ đỏ & chỉ số xG trực tiếp!",
                headline_en="Custom tracked match — Log goals, red cards & live Bayesian stats!",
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
        stats_sig = hash(match.manual_stats_override.model_dump_json()) if match.manual_stats_override else 0
        ko_sig = hash(match.knockout_config.model_dump_json())
        cache_key = (
            f"match_state_v2:{match_id}:{match.current_minute:.2f}:{len(match.active_events())}:{stats_sig}:{ko_sig}"
        )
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
        eng = match.build_engine(include_future_scripted=False, include_live_stats=True)
        if (
            home_goals is None
            and away_goals is None
            and match.manual_state_override is not None
            and not match.active_events()
        ):
            ov = match.manual_state_override
            return eng.query(
                minute=minute,
                home_goals=ov.home_goals,
                away_goals=ov.away_goals,
                home_reds=ov.home_reds if home_reds is None else home_reds,
                away_reds=ov.away_reds if away_reds is None else away_reds,
                added_time=eff_added,
            )
        return eng.query(
            minute=minute,
            home_goals=home_goals,
            away_goals=away_goals,
            home_reds=home_reds,
            away_reds=away_reds,
            added_time=eff_added,
        )

    async def update_live_stats(
        self,
        match_id: str,
        stats: LiveTacticalStats,
    ) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        match.manual_stats_override = stats
        await cache_service.delete_prefix(f"match_state_v2:{match_id}")
        full = match.to_full_state()
        await self._broadcast(match_id, full)
        return full

    async def update_knockout_config(
        self,
        match_id: str,
        knockout: KnockoutConfig,
    ) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        match.knockout_config = knockout
        await cache_service.delete_prefix(f"match_state_v2:{match_id}")
        full = match.to_full_state()
        await self._broadcast(match_id, full)
        return full

    async def evaluate_alerts(self, match_id: str | None = None) -> list[AlertRuleResponse]:
        """Evaluate all persisted Coach/Caster alert rules against live match metrics."""
        records = await db_service.list_alert_rules(match_id=match_id)
        responses: list[AlertRuleResponse] = []
        for rec in records:
            match = self._matches.get(rec.match_id)
            cur_val: float | None = None
            if match is not None:
                analytics = match.to_analytics()
                probs = match.to_summary().probabilities
                metric_map: dict[str, float] = {
                    "home_win_prob": probs.home_win,
                    "draw_prob": probs.draw,
                    "away_win_prob": probs.away_win,
                    "goal_next_10m": analytics.goal_threat.next_10m,
                    "home_concede_10m": analytics.goal_threat.home_concede_10m,
                    "away_concede_10m": analytics.goal_threat.away_concede_10m,
                    "extra_time_prob": analytics.knockout.extra_time_prob,
                }
                cur_val = round(metric_map.get(rec.metric, 0.0), 4)
                hit = (cur_val <= rec.threshold) if rec.operator == "lt" else (cur_val >= rec.threshold)
                if hit and not rec.triggered:
                    await db_service.mark_alert_triggered(rec.id, match.current_minute)
                    rec.triggered = True
                    rec.triggered_minute = round(match.current_minute, 1)
            responses.append(_alert_to_schema(rec, current_value=cur_val))
        return responses

    async def create_custom_match(self, req: CustomMatchCreateRequest) -> MatchFullStateResponse:
        if (
            req.home_attack is not None
            and req.home_defense is not None
            and req.away_attack is not None
            and req.away_defense is not None
        ):
            solved = compute_lambdas_from_team_ratings(
                home_attack=req.home_attack,
                home_defense=req.home_defense,
                away_attack=req.away_attack,
                away_defense=req.away_defense,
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
        seed_shots: list[ShotEvent] = []
        if req.initial_minute > 0 and (
            req.home_goals > 0 or req.away_goals > 0 or req.home_reds > 0 or req.away_reds > 0
        ):
            total_items = req.home_goals + req.away_goals + req.home_reds + req.away_reds
            spacing = max(1.0, req.initial_minute / (total_items + 1))
            cursor = spacing
            for k in range(req.home_goals):
                ev_m = round(min(req.initial_minute, cursor), 1)
                seed_events.append(
                    MatchEvent(id=f"{match_id}-hg-{k}", minute=ev_m, type="goal", team="home", player=req.home_team)
                )
                seed_shots.append(
                    ShotEvent(
                        id=f"{match_id}-hs-{k}",
                        minute=ev_m,
                        team="home",
                        player=req.home_team,
                        x=90.0,
                        y=46.0 + (k * 6) % 14,
                        xg=0.38,
                        outcome="goal",
                    )
                )
                cursor += spacing
            for k in range(req.away_goals):
                ev_m = round(min(req.initial_minute, cursor), 1)
                seed_events.append(
                    MatchEvent(id=f"{match_id}-ag-{k}", minute=ev_m, type="goal", team="away", player=req.away_team)
                )
                seed_shots.append(
                    ShotEvent(
                        id=f"{match_id}-as-{k}",
                        minute=ev_m,
                        team="away",
                        player=req.away_team,
                        x=10.0,
                        y=46.0 + (k * 6) % 14,
                        xg=0.35,
                        outcome="goal",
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
            headline_vi=f"xG đầu trận: {lam_h:.2f} vs {lam_a:.2f} · Theo dõi trực tiếp & cập nhật Bayesian!",
            headline_en=f"Pre-match xG: {lam_h:.2f} vs {lam_a:.2f} · Live tracker & Bayesian updater!",
            all_scripted_events=seed_events,
            all_scripted_shots=seed_shots,
            manual_state_override=MatchStateSnapshot(
                home_goals=req.home_goals,
                away_goals=req.away_goals,
                home_reds=req.home_reds,
                away_reds=req.away_reds,
            ),
            knockout_config=req.knockout or KnockoutConfig(),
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

        ev_id = f"ev-{uuid.uuid4().hex[:6]}"
        player_name = req.player.strip() or (match.home_team if req.team == "home" else match.away_team)
        ev = MatchEvent(
            id=ev_id,
            minute=round(min(float(match.total_minutes), ev_min), 1),
            added_minute=max(0, int(round(ev_min - match.total_minutes))) if ev_min > match.total_minutes else 0,
            type=req.type,
            team=req.team,
            player=player_name,
        )
        match.all_scripted_events = match.active_events() + [ev]
        if req.type == "goal":
            match.all_scripted_shots = match.active_shots() + [
                ShotEvent(
                    id=f"sh-{ev_id}",
                    minute=round(ev_min, 1),
                    team=req.team,
                    player=player_name,
                    x=91.0 if req.team == "home" else 9.0,
                    y=50.0,
                    xg=0.40,
                    outcome="goal",
                )
            ]
        match.manual_state_override = None

        await cache_service.delete_prefix(f"match_state_v2:{match_id}")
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
            match.manual_stats_override = None
        elif req.action == "seek" and req.minute is not None:
            match.current_minute = max(0.0, min(full_end, float(req.minute)))
            if match.current_minute >= full_end:
                match.status = "ft"
        elif req.action == "speed" and req.speed is not None:
            match.playback_speed = req.speed

        await cache_service.delete_prefix(f"match_state_v2:{match_id}")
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
                headline_vi="Đồng bộ trực tiếp từ bảng tỉ số giải đấu",
                headline_en="Live synced from external league scoreboard",
                all_scripted_events=ext.events,
                manual_state_override=ext.state if not ext.events else None,
                manual_stats_override=ext.live_stats
                if ext.live_stats.home_shots or ext.live_stats.away_shots
                else None,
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
                if not subs and match.mode == "live":
                    step = 0.25
                else:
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
