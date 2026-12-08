"""Live & Real Telemetry Match Manager v3: StatsBomb Open Data, 20s ESPN Live Poller, Roster Swaps & Shot xG."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    summarize_bayesian_adjustment,
)
from app.engine.broadcast_caster import build_caster_desk
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.momentum import build_ribbon_and_markers
from app.engine.shot_xg_model import compute_shot_geometry_and_xg
from app.engine.strength_model import (
    compute_lambdas_from_season_stats,
    compute_lambdas_from_team_ratings,
)
from app.engine.tactical_coach import (
    build_default_positional_roster,
    compute_goal_timing_threat,
    compute_player_fatigue_factor,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
    simulate_single_player_swap,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import (
    AlertRuleResponse,
    BroadcastCasterDeskResponse,
    CoachDecisionLabResponse,
    MatchAnalyticsResponse,
    PlayerSwapRecommendation,
    RosterUpdateRequest,
    ShotEvent,
    ShotLogCreateRequest,
    SwapSimulateRequest,
)
from app.schemas.match_schema import (
    CustomMatchCreateRequest,
    ExternalSyncRequest,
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
    PlayerProfile,
    StatsBombImportRequest,
    TeamSide,
    TrajectoryQueryResult,
)
from app.services.cache_service import cache_service
from app.services.db_service import _alert_to_schema, db_service
from app.services.external_feed_adapter import (
    ExternalFixtureData,
    fetch_espn_match_by_id_or_url,
    fetch_external_live_fixtures,
)
from app.services.statsbomb_ingestor import (
    fetch_or_build_statsbomb_bundle,
    load_bundled_statsbomb_dicts,
)

SubscriberCallback = Callable[[MatchFullStateResponse], Awaitable[None]]
ESPN_LIVE_POLL_INTERVAL_SECONDS: float = 20.0


def _make_short(name: str) -> str:
    known = {
        "spain": "ESP",
        "england": "ENG",
        "germany": "GER",
        "argentina": "ARG",
        "france": "FRA",
        "ac milan": "MIL",
        "liverpool": "LIV",
        "real madrid": "RMA",
    }
    low = name.strip().lower()
    if low in known:
        return known[low]
    words = [w for w in name.strip().split() if w]
    if len(words) >= 2:
        code = "".join(w[0] for w in words[:3]).upper()
        if len(code) >= 2:
            return code
    letters = "".join(ch for ch in name if ch.isalnum())
    return (letters[:3] or "FC").upper()


def parse_roster_csv(csv_text: str, home_team: str = "Home", away_team: str = "Away") -> list[PlayerProfile]:
    """
    Parse squad CSV lines with columns:
    team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion
    """
    out: list[PlayerProfile] = []
    clean_lines = [ln.strip() for ln in (csv_text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not clean_lines:
        return out
    reader = csv.reader(io.StringIO("\n".join(clean_lines)))
    rows = list(reader)
    start_idx = 0
    if rows and any(h in rows[0][0].lower() for h in ("team", "side")):
        start_idx = 1

    for idx, row in enumerate(rows[start_idx:], 1):
        if len(row) < 2:
            continue
        raw_t = row[0].strip().lower()
        side: TeamSide = (
            "home"
            if raw_t in ("home", "h", "1", home_team.lower())
            else ("away" if raw_t in ("away", "a", "2", away_team.lower()) else "home")
        )
        name = row[1].strip()
        if not name:
            continue
        pos_raw = (row[2].strip().upper() if len(row) > 2 else "MF") or "MF"
        pos = pos_raw if pos_raw in ("GK", "DF", "MF", "FW") else "MF"
        st_raw = (row[3].strip().lower() if len(row) > 3 else "true")
        is_st = st_raw in ("1", "true", "yes", "starter", "xi", "y")

        def _f(r_vals: list[str], col_i: int, default: float) -> float:
            if len(r_vals) <= col_i:
                return default
            try:
                return float(r_vals[col_i].strip())
            except ValueError:
                return default

        default_xg = {"FW": 0.34, "MF": 0.14, "DF": 0.04, "GK": 0.0}.get(pos, 0.12)
        default_xa = {"FW": 0.17, "MF": 0.16, "DF": 0.06, "GK": 0.01}.get(pos, 0.10)
        default_def = {"GK": 0.09, "DF": 0.17, "MF": 0.09, "FW": -0.04}.get(pos, 0.05)

        out.append(
            PlayerProfile(
                player_id=f"csv-{side}-{idx}",
                name=name,
                team=side,
                jersey=idx,
                position=pos,  # type: ignore[arg-type]
                is_starter=is_st,
                is_on_pitch=is_st,
                minutes_played=0.0,
                xg_per90=max(0.0, min(3.0, _f(row, 4, default_xg))),
                xa_per90=max(0.0, min(3.0, _f(row, 5, default_xa))),
                defensive_impact_per90=max(-0.4, min(0.5, _f(row, 6, default_def))),
                penalty_conversion=max(0.30, min(0.96, _f(row, 7, 0.80 if pos == "FW" else 0.76))),
                gk_penalty_save_pct=0.20 if pos == "GK" else 0.05,
                source="csv_custom",
            )
        )
    return out


@dataclass
class VarStateSnapshot:
    """Immutable pre-event checkpoint enabling lossless VAR state rollback (score + xG + shots + momentum)."""

    snapshot_id: str
    minute: float
    action_type: str
    team: TeamSide
    player: str
    label_vi: str
    label_en: str
    prev_minute: float
    events_copy: list[MatchEvent]
    shots_copy: list[ShotEvent]
    manual_state_override: MatchStateSnapshot | None
    manual_stats_override: LiveTacticalStats | None


@dataclass
class ManagedMatch:
    """In-memory live/replay/custom/external match with real telemetry, roster, shots, and knockout state."""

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
    telemetry_source: str = "statsbomb"
    espn_event_id: str | None = None
    base_home_possession: float = 52.0
    all_scripted_events: list[MatchEvent] = field(default_factory=list)
    all_scripted_shots: list[ShotEvent] = field(default_factory=list)
    base_roster: list[PlayerProfile] = field(default_factory=list)
    substitutions: list[dict[str, Any]] = field(default_factory=list)
    shootout_takers: dict[str, list[str]] = field(default_factory=dict)
    minute_telemetry: dict[str, dict[str, Any]] = field(default_factory=dict)
    manual_rate_mult_home: float = 1.0
    manual_rate_mult_away: float = 1.0
    manual_state_override: MatchStateSnapshot | None = None
    manual_stats_override: LiveTacticalStats | None = None
    knockout_config: KnockoutConfig = field(default_factory=KnockoutConfig)
    var_snapshots: list[VarStateSnapshot] = field(default_factory=list)
    var_rollback_count: int = 0
    last_var_notice_vi: str = ""
    last_var_notice_en: str = ""

    def push_var_snapshot(
        self,
        action_type: str,
        team: TeamSide,
        player: str,
        label_vi: str,
        label_en: str,
    ) -> VarStateSnapshot:
        """Capture a lossless pre-event state snapshot before mutating goals, red cards, or shots."""
        snap = VarStateSnapshot(
            snapshot_id=f"var-{uuid.uuid4().hex[:6]}",
            minute=round(self.current_minute, 2),
            action_type=action_type,
            team=team,
            player=player,
            label_vi=label_vi,
            label_en=label_en,
            prev_minute=self.current_minute,
            events_copy=[ev.model_copy(deep=True) for ev in self.all_scripted_events],
            shots_copy=[sh.model_copy(deep=True) for sh in self.all_scripted_shots],
            manual_state_override=(
                self.manual_state_override.model_copy(deep=True)
                if self.manual_state_override is not None
                else None
            ),
            manual_stats_override=(
                self.manual_stats_override.model_copy(deep=True)
                if self.manual_stats_override is not None
                else None
            ),
        )
        self.var_snapshots.append(snap)
        if len(self.var_snapshots) > 20:
            self.var_snapshots = self.var_snapshots[-20:]
        return snap

    def active_events(self) -> list[MatchEvent]:
        """Return events that have occurred up to `current_minute`."""
        return self.active_events_monotonic()

    def _event_effective_minute(self, ev: MatchEvent) -> float:
        """Timeline ordering timestamp keeping 45'+ stoppage inside 1H while allowing 90'+ / 120'+ stoppage."""
        if ev.minute >= self.total_minutes:
            return ev.minute + ev.added_minute
        return ev.minute

    def active_events_monotonic(self) -> list[MatchEvent]:
        """Return events up to `current_minute` respecting period boundaries."""
        return [
            ev
            for ev in sorted(self.all_scripted_events, key=lambda e: (self._event_effective_minute(e), e.added_minute))
            if self._event_effective_minute(ev) <= self.current_minute + 1e-9
        ]

    def active_shots(self) -> list[ShotEvent]:
        """Return pitch shots that have occurred up to `current_minute`."""
        return [
            sh
            for sh in sorted(self.all_scripted_shots, key=lambda s: s.minute)
            if sh.minute <= self.current_minute + 1e-9
        ]

    def active_roster_at_minute(self) -> list[PlayerProfile]:
        """Compute live on-pitch status, minutes played, and fatigue factor for every squad player at `current_minute`."""
        if not self.base_roster:
            return build_default_positional_roster(
                home_team=self.home_team,
                away_team=self.away_team,
                lambda_home_pre=self.lambda_home_pre,
                lambda_away_pre=self.lambda_away_pre,
                current_minute=self.current_minute,
            )

        t_now = max(0.0, float(self.current_minute))
        sub_in_time: dict[tuple[str, str], float] = {}
        sub_out_time: dict[tuple[str, str], float] = {}
        for sb in sorted(self.substitutions, key=lambda x: float(x.get("minute", 0.0))):
            sm = float(sb.get("minute", 0.0))
            if sm <= t_now + 1e-9:
                side_s = str(sb.get("team", "home"))
                p_out = str(sb.get("player_out", "")).strip().lower()
                p_in = str(sb.get("player_in", "")).strip().lower()
                if p_out:
                    sub_out_time[(side_s, p_out)] = sm
                if p_in:
                    sub_in_time[(side_s, p_in)] = sm

        # Also mark dismissed (red card) players off-pitch
        sent_off: set[tuple[str, str]] = {
            (ev.team, ev.player.strip().lower())
            for ev in self.active_events_monotonic()
            if ev.type == "red_card" and ev.player.strip()
        }

        computed: list[PlayerProfile] = []
        for pl in self.base_roster:
            key = (pl.team, pl.name.strip().lower())
            if pl.is_starter:
                if key in sub_out_time:
                    on_p = False
                    mins_p = max(0.0, sub_out_time[key])
                else:
                    on_p = True
                    mins_p = t_now
            else:
                if key in sub_in_time:
                    t_in = sub_in_time[key]
                    if key in sub_out_time and sub_out_time[key] >= t_in:
                        on_p = False
                        mins_p = max(0.0, sub_out_time[key] - t_in)
                    else:
                        on_p = True
                        mins_p = max(0.0, t_now - t_in)
                else:
                    on_p = False
                    mins_p = 0.0

            if key in sent_off:
                on_p = False

            fat = compute_player_fatigue_factor(mins_p) if on_p else 1.0
            computed.append(
                pl.model_copy(
                    update={
                        "is_on_pitch": on_p,
                        "minutes_played": round(mins_p, 1),
                        "fatigue_factor": fat,
                    }
                )
            )
        return computed

    def current_live_stats(self) -> LiveTacticalStats:
        """Compute live tactical telemetry strictly from real shots & minute telemetry (or manual/feed stats)."""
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

        if self.minute_telemetry:
            max_m = max(1, int(round(self.current_minute)))
            h_p = 0
            a_p = 0
            h_da = 0
            a_da = 0
            h_cor = 0
            a_cor = 0
            for m_i in range(1, max_m + 1):
                mt = self.minute_telemetry.get(str(m_i))
                if mt:
                    h_p += int(mt.get("h_passes", 0))
                    a_p += int(mt.get("a_passes", 0))
                    h_da += int(mt.get("h_f3", 0))
                    a_da += int(mt.get("a_f3", 0))
                    h_cor += int(mt.get("h_cor", 0))
                    a_cor += int(mt.get("a_cor", 0))
            tot_p = h_p + a_p
            h_poss = round(max(10.0, min(90.0, (h_p / tot_p) * 100.0)), 1) if tot_p > 0 else 50.0
            a_poss = round(100.0 - h_poss, 1)
        else:
            h_poss = round(self.base_home_possession, 1)
            a_poss = round(100.0 - h_poss, 1)
            h_da = len(h_shots_list) * 3
            a_da = len(a_shots_list) * 3
            h_cor = sum(1 for s in h_shots_list if s.is_set_piece)
            a_cor = sum(1 for s in a_shots_list if s.is_set_piece)

        t_now = float(self.current_minute)
        win_lo_10 = max(0.0, t_now - 10.0)
        win_lo_15 = max(0.0, t_now - 15.0)
        h_shots_10m = sum(1 for s in h_shots_list if s.minute > win_lo_10 - 1e-9)
        a_shots_10m = sum(1 for s in a_shots_list if s.minute > win_lo_10 - 1e-9)

        # Exponentially decayed 5m and 15m Shot xG momentum windows
        h_xg_5m = sum(
            s.xg * math.exp(-max(0.0, t_now - s.minute) / 5.0)
            for s in h_shots_list
            if t_now - s.minute <= 18.0
        )
        a_xg_5m = sum(
            s.xg * math.exp(-max(0.0, t_now - s.minute) / 5.0)
            for s in a_shots_list
            if t_now - s.minute <= 18.0
        )
        h_xg_15m = sum(
            s.xg * math.exp(-max(0.0, t_now - s.minute) / 15.0)
            for s in h_shots_list
            if t_now - s.minute <= 45.0
        )
        a_xg_15m = sum(
            s.xg * math.exp(-max(0.0, t_now - s.minute) / 15.0)
            for s in a_shots_list
            if t_now - s.minute <= 45.0
        )

        # Shots inside the 16.5m penalty box over the last 15 minutes (normalized 0..100 pitch)
        h_box_15m = sum(
            1
            for s in h_shots_list
            if s.minute > win_lo_15 - 1e-9 and s.x >= 84.3 and 20.6 <= s.y <= 79.4
        )
        a_box_15m = sum(
            1
            for s in a_shots_list
            if s.minute > win_lo_15 - 1e-9 and s.x <= 15.7 and 20.6 <= s.y <= 79.4
        )

        # Rolling 15-minute Field Tilt (final-third share), None if telemetry absent/sparse
        h_field_tilt_15m: float | None = None
        if self.minute_telemetry:
            max_m_ft = max(1, int(round(t_now)))
            min_m_ft = max(1, max_m_ft - 14)
            h_f3_w = 0.0
            a_f3_w = 0.0
            for m_i in range(min_m_ft, max_m_ft + 1):
                mt = self.minute_telemetry.get(str(m_i))
                if mt:
                    dec_w = math.exp(-max(0.0, max_m_ft - m_i) / 12.0)
                    h_f3_w += float(mt.get("h_f3", 0)) * dec_w
                    a_f3_w += float(mt.get("a_f3", 0)) * dec_w
            if h_f3_w + a_f3_w >= 2.5:
                h_field_tilt_15m = round(max(0.05, min(0.95, h_f3_w / (h_f3_w + a_f3_w))), 4)

        return LiveTacticalStats(
            home_xg=h_xg,
            away_xg=a_xg,
            home_shots=len(h_shots_list),
            away_shots=len(a_shots_list),
            home_sot=h_sot,
            away_sot=a_sot,
            home_big_chances=h_bc,
            away_big_chances=a_bc,
            home_possession=h_poss,
            away_possession=a_poss,
            home_dangerous_attacks=h_da,
            away_dangerous_attacks=a_da,
            home_corners=h_cor,
            away_corners=a_cor,
            home_shots_10m=min(30, h_shots_10m),
            away_shots_10m=min(30, a_shots_10m),
            home_xg_5m_decay=round(min(10.0, h_xg_5m), 4),
            away_xg_5m_decay=round(min(10.0, a_xg_5m), 4),
            home_xg_15m_decay=round(min(12.0, h_xg_15m), 4),
            away_xg_15m_decay=round(min(12.0, a_xg_15m), 4),
            home_box_shots_15m=min(30, h_box_15m),
            away_box_shots_15m=min(30, a_box_15m),
            home_field_tilt_15m=h_field_tilt_15m,
        )

    def _normalized_events_for_engine(self, evs: list[MatchEvent]) -> list[MatchEvent]:
        """Ensure TrajectoryEngine sees 1st-half stoppage events at <= 45.0 rather than 45 + added_minute."""
        out: list[MatchEvent] = []
        for ev in evs:
            if ev.minute < self.total_minutes and ev.added_minute > 0:
                out.append(ev.model_copy(update={"added_minute": 0}))
            else:
                out.append(ev)
        return out

    def build_engine(
        self,
        include_future_scripted: bool = False,
        include_live_stats: bool = True,
    ) -> TrajectoryEngine:
        raw_evs = self.all_scripted_events if include_future_scripted else self.active_events_monotonic()
        evs = self._normalized_events_for_engine(raw_evs)
        stats = self.current_live_stats() if include_live_stats else None
        return TrajectoryEngine(
            lambda_home_pre=self.lambda_home_pre * self.manual_rate_mult_home,
            lambda_away_pre=self.lambda_away_pre * self.manual_rate_mult_away,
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

    def _build_summary_from_query(
        self,
        eng: TrajectoryEngine,
        st: MatchStateSnapshot,
        q: TrajectoryQueryResult,
    ) -> MatchSummary:
        radar = self._compute_radar(eng, q, self.knockout_config.enabled)
        sp = q.scoreline_prediction
        auto_poll = int(ESPN_LIVE_POLL_INTERVAL_SECONDS) if (self.mode == "external" and self.status == "live") else None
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
            lambda_home_pre=round(self.lambda_home_pre * self.manual_rate_mult_home, 3),
            lambda_away_pre=round(self.lambda_away_pre * self.manual_rate_mult_away, 3),
            current_minute=round(self.current_minute, 1),
            total_minutes=self.total_minutes,
            added_time=self.added_time,
            status=self.status,
            playback_speed=self.playback_speed,
            state=st,
            probabilities=q.probabilities,
            most_likely_score=sp.most_likely_score if sp else None,
            projected_final_goals=sp.projected_final_goals if sp else None,
            telemetry_source=self.telemetry_source,
            auto_polling_seconds=auto_poll,
            headline_vi=self.headline_vi,
            headline_en=self.headline_en,
            live_stats=self.current_live_stats(),
            knockout=self.knockout_config,
            radar=radar,
            var_rollback_depth=len(self.var_snapshots),
            var_rollback_count=self.var_rollback_count,
            last_var_notice_vi=self.last_var_notice_vi,
            last_var_notice_en=self.last_var_notice_en,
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
        return self._build_summary_from_query(eng, st, q)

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
        active_evs = self.active_events_monotonic()
        ribbon, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not active_evs else None,
        )
        summary = self._build_summary_from_query(eng, st, q)
        return MatchFullStateResponse(
            match=summary,
            events=active_evs,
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
        active_evs = self.active_events_monotonic()
        _, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not active_evs else None,
        )
        shots = [s.model_copy() for s in self.active_shots()]
        roster_now = self.active_roster_at_minute()
        bayes = summarize_bayesian_adjustment(
            lambda_home_pre=self.lambda_home_pre * self.manual_rate_mult_home,
            lambda_away_pre=self.lambda_away_pre * self.manual_rate_mult_away,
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
            events=active_evs,
            live_stats=stats,
            minute_telemetry=self.minute_telemetry,
        )
        board, mvp = compute_player_wpa_leaderboard(
            markers=markers,
            shots=shots,
            regular_minutes=self.total_minutes,
            engine=eng,
            added_time=self.added_time,
        )
        ko = evaluate_knockout_qualification(
            q,
            self.lambda_home_pre * self.manual_rate_mult_home,
            self.lambda_away_pre * self.manual_rate_mult_away,
            self.knockout_config,
            roster=roster_now,
            shootout_takers_override=self.shootout_takers or None,
        )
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
            roster=roster_now,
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
        roster_now = self.active_roster_at_minute()
        return evaluate_coach_decision_lab(
            match_id=self.match_id,
            engine=eng,
            query_result=q,
            home_team=self.home_team,
            away_team=self.away_team,
            focus_side=focus_side,
            knockout_config=self.knockout_config,
            roster=roster_now,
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
        active_evs = self.active_events_monotonic()
        _, markers = build_ribbon_and_markers(
            engine=eng,
            current_minute=self.current_minute,
            home_team=self.home_team,
            away_team=self.away_team,
            added_time=self.added_time,
            current_override=st if not active_evs else None,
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


def _managed_from_statsbomb_bundle(bundle: dict[str, Any], as_live: bool = False) -> ManagedMatch:
    """Convert a StatsBomb bundle dictionary into a full-fidelity `ManagedMatch`."""
    h_name = str(bundle["home_team"])
    a_name = str(bundle["away_team"])
    init_m = float(bundle.get("initial_minute", 65.0))
    ko_raw = bundle.get("knockout") or {}
    return ManagedMatch(
        match_id=str(bundle["match_id"]),
        mode="live" if as_live else "replay",
        league_vi=str(bundle.get("league_vi") or "StatsBomb Open Data"),
        league_en=str(bundle.get("league_en") or "StatsBomb Open Data"),
        home_team=h_name,
        away_team=a_name,
        home_short=_make_short(h_name),
        away_short=_make_short(a_name),
        lambda_home_pre=float(bundle.get("lambda_home_pre", 1.45)),
        lambda_away_pre=float(bundle.get("lambda_away_pre", 1.25)),
        current_minute=init_m,
        initial_minute=init_m,
        total_minutes=int(bundle.get("total_minutes", 90)),
        added_time=int(bundle.get("added_time", 4)),
        status="live" if as_live else "paused",
        playback_speed=1.0 if as_live else 5.0,
        headline_vi=str(bundle.get("headline_vi") or ""),
        headline_en=str(bundle.get("headline_en") or ""),
        telemetry_source="statsbomb",
        all_scripted_events=[MatchEvent(**ev) for ev in (bundle.get("events") or [])],
        all_scripted_shots=[ShotEvent(**sh) for sh in (bundle.get("shots") or [])],
        base_roster=[PlayerProfile(**pl) for pl in (bundle.get("roster") or [])],
        substitutions=list(bundle.get("substitutions") or []),
        shootout_takers=dict(bundle.get("shootout_takers") or {}),
        minute_telemetry=dict(bundle.get("minute_telemetry") or {}),
        knockout_config=KnockoutConfig(
            enabled=bool(ko_raw.get("enabled", False)),
            is_two_leg=bool(ko_raw.get("is_two_leg", False)),
            first_leg_home_goals=int(ko_raw.get("first_leg_home_goals", 0)),
            first_leg_away_goals=int(ko_raw.get("first_leg_away_goals", 0)),
        ),
    )


def _seed_real_statsbomb_matches() -> list[ManagedMatch]:
    """Seed the 5 real StatsBomb Open Data matches (Euro 2024 Final/QF, WC 2022 Final, UCL 2005 & 2018 Finals)."""
    bundles = load_bundled_statsbomb_dicts()
    seeded: list[ManagedMatch] = []
    for idx, b in enumerate(bundles):
        # First flagship match (Euro 2024 Final Spain vs England at 70') runs in live-replay simulation mode
        seeded.append(_managed_from_statsbomb_bundle(b, as_live=(idx == 0)))
    return seeded


class LiveMatchManager:
    """Central orchestrator for real StatsBomb telemetry, 20s Live ESPN Auto-Poller, Roster Swaps & Alerts."""

    def __init__(self) -> None:
        self._matches: dict[str, ManagedMatch] = {m.match_id: m for m in _seed_real_statsbomb_matches()}
        self._subscribers: dict[str, set[SubscriberCallback]] = {}
        self._ticker_task: asyncio.Task[None] | None = None
        self._espn_poll_task: asyncio.Task[None] | None = None
        self._running: bool = False

    async def start(self) -> None:
        await self.restore_custom_matches_from_db()
        self._running = True
        if self._ticker_task is None or self._ticker_task.done():
            self._ticker_task = asyncio.create_task(self._tick_loop())
        if self._espn_poll_task is None or self._espn_poll_task.done():
            self._espn_poll_task = asyncio.create_task(self._espn_live_poll_loop())

    async def stop(self) -> None:
        self._running = False
        for task_attr in ("_ticker_task", "_espn_poll_task"):
            t_obj: asyncio.Task[None] | None = getattr(self, task_attr)
            if t_obj is not None:
                t_obj.cancel()
                try:
                    await t_obj
                except asyncio.CancelledError:
                    pass
                setattr(self, task_attr, None)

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
                telemetry_source="custom",
                headline_vi="Trận đấu tự tạo — Chạm lên sân để ghi nhận cú sút xG & thay người thực tế!",
                headline_en="Custom tracked match — Tap pitch to log geometric xG shots & squad swaps!",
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
        # Do not cache live external matches so 20s polling updates reflect immediately
        if match.mode == "external" and match.status == "live":
            return match.to_full_state()

        stats_sig = hash(match.manual_stats_override.model_dump_json()) if match.manual_stats_override else 0
        ko_sig = hash(match.knockout_config.model_dump_json())
        cache_key = (
            f"match_state_v3:{match_id}:{match.current_minute:.2f}:"
            f"{len(match.active_events_monotonic())}:{len(match.active_shots())}:{stats_sig}:{ko_sig}:"
            f"{match.manual_rate_mult_home:.3f}:{match.manual_rate_mult_away:.3f}"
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
            and not match.active_events_monotonic()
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
        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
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
        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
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
        if req.home_season_stats is not None and req.away_season_stats is not None:
            solved_s = compute_lambdas_from_season_stats(
                home_stats=req.home_season_stats,
                away_stats=req.away_season_stats,
                league_avg_goals=req.league_avg_goals,
            )
            lam_h = solved_s.lambda_home_pre
            lam_a = solved_s.lambda_away_pre
            src_tag = "season_stats"
        elif (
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
            src_tag = "team_ratings"
        else:
            lam_h = req.lambda_home_pre or 1.48
            lam_a = req.lambda_away_pre or 1.22
            src_tag = "custom_xg"

        match_id = f"custom-{uuid.uuid4().hex[:8]}"
        h_short = _make_short(req.home_team)
        a_short = _make_short(req.away_team)

        custom_roster: list[PlayerProfile] = []
        if req.roster:
            custom_roster = list(req.roster)
        elif req.roster_csv:
            custom_roster = parse_roster_csv(req.roster_csv, req.home_team, req.away_team)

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
                geo = compute_shot_geometry_and_xg(89.5, 48.0 + (k * 4) % 8, "home")
                seed_events.append(
                    MatchEvent(id=f"{match_id}-hg-{k}", minute=ev_m, type="goal", team="home", player=req.home_team)
                )
                seed_shots.append(
                    ShotEvent(
                        id=f"{match_id}-hs-{k}",
                        minute=ev_m,
                        team="home",
                        player=req.home_team,
                        x=89.5,
                        y=48.0 + (k * 4) % 8,
                        xg=geo.xg,
                        outcome="goal",
                        distance_m=geo.distance_m,
                        goal_angle_deg=geo.goal_angle_deg,
                        xg_source="geometric_logistic",
                    )
                )
                cursor += spacing
            for k in range(req.away_goals):
                ev_m = round(min(req.initial_minute, cursor), 1)
                geo = compute_shot_geometry_and_xg(10.5, 48.0 + (k * 4) % 8, "away")
                seed_events.append(
                    MatchEvent(id=f"{match_id}-ag-{k}", minute=ev_m, type="goal", team="away", player=req.away_team)
                )
                seed_shots.append(
                    ShotEvent(
                        id=f"{match_id}-as-{k}",
                        minute=ev_m,
                        team="away",
                        player=req.away_team,
                        x=10.5,
                        y=48.0 + (k * 4) % 8,
                        xg=geo.xg,
                        outcome="goal",
                        distance_m=geo.distance_m,
                        goal_angle_deg=geo.goal_angle_deg,
                        xg_source="geometric_logistic",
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
            telemetry_source=src_tag,
            headline_vi=f"λ₀ = ({lam_h:.2f}, {lam_a:.2f}) · Dự báo tỉ số chính xác & ghi nhận cú sút trên sân!",
            headline_en=f"λ₀ = ({lam_h:.2f}, {lam_a:.2f}) · Live Exact Scoreline forecast & tap-on-pitch shot logger!",
            all_scripted_events=seed_events,
            all_scripted_shots=seed_shots,
            base_roster=custom_roster,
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
        team_label = match.home_short if req.team == "home" else match.away_short
        player_name = req.player.strip() or (match.home_team if req.team == "home" else match.away_team)
        lbl_vi = f"{'Bàn thắng' if req.type == 'goal' else 'Thẻ đỏ'} {team_label} ({ev_min:.0f}')"
        lbl_en = f"{'Goal' if req.type == 'goal' else 'Red card'} {team_label} ({ev_min:.0f}')"
        match.push_var_snapshot(
            action_type=req.type,
            team=req.team,
            player=player_name,
            label_vi=lbl_vi,
            label_en=lbl_en,
        )
        if ev_min > match.current_minute:
            match.current_minute = ev_min

        ev_id = f"ev-{uuid.uuid4().hex[:6]}"
        ev = MatchEvent(
            id=ev_id,
            minute=round(min(float(match.total_minutes), ev_min), 1),
            added_minute=max(0, int(round(ev_min - match.total_minutes))) if ev_min > match.total_minutes else 0,
            type=req.type,
            team=req.team,
            player=player_name,
        )
        match.all_scripted_events = match.active_events_monotonic() + [ev]
        if req.type == "goal":
            sx = 89.5 if req.team == "home" else 10.5
            geo = compute_shot_geometry_and_xg(sx, 50.0, req.team)
            match.all_scripted_shots = match.active_shots() + [
                ShotEvent(
                    id=f"sh-{ev_id}",
                    minute=round(ev_min, 1),
                    team=req.team,
                    player=player_name,
                    x=sx,
                    y=50.0,
                    xg=geo.xg,
                    outcome="goal",
                    distance_m=geo.distance_m,
                    goal_angle_deg=geo.goal_angle_deg,
                    xg_source="geometric_logistic",
                )
            ]
        match.manual_state_override = None

        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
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

    async def add_pitch_shot(
        self,
        match_id: str,
        req: ShotLogCreateRequest,
    ) -> MatchFullStateResponse | None:
        """Log a real Tap-on-Pitch shot using the calibrated Geometric Logistic Shot xG model."""
        match = self._matches.get(match_id)
        if match is None:
            return None
        sh_min = req.minute if req.minute is not None else match.current_minute
        team_label = match.home_short if req.team == "home" else match.away_short
        player_name = req.player.strip() or (match.home_team if req.team == "home" else match.away_team)
        lbl_vi = f"{'Bàn thắng (Sút)' if req.outcome == 'goal' else 'Cú sút'} {team_label} ({sh_min:.0f}')"
        lbl_en = f"{'Goal (Shot)' if req.outcome == 'goal' else 'Shot'} {team_label} ({sh_min:.0f}')"
        match.push_var_snapshot(
            action_type="goal" if req.outcome == "goal" else "shot",
            team=req.team,
            player=player_name,
            label_vi=lbl_vi,
            label_en=lbl_en,
        )
        if sh_min > match.current_minute:
            match.current_minute = sh_min

        geo = compute_shot_geometry_and_xg(
            x_norm=req.x,
            y_norm=req.y,
            team=req.team,
            is_header=req.is_header,
            is_set_piece=req.is_set_piece,
            is_penalty=req.is_penalty,
            under_pressure=req.under_pressure,
        )
        sh_id = f"sh-{uuid.uuid4().hex[:6]}"
        shot = ShotEvent(
            id=sh_id,
            minute=round(sh_min, 2),
            team=req.team,
            player=player_name,
            x=round(req.x, 2),
            y=round(req.y, 2),
            xg=geo.xg,
            outcome=req.outcome,
            body_part="head" if req.is_header else "right_foot",
            distance_m=geo.distance_m,
            goal_angle_deg=geo.goal_angle_deg,
            is_header=req.is_header,
            is_set_piece=req.is_set_piece,
            is_penalty=req.is_penalty,
            under_pressure=req.under_pressure,
            xg_source="geometric_logistic",
        )
        match.all_scripted_shots = match.active_shots() + [shot]
        match.manual_stats_override = None

        if req.outcome == "goal":
            ev = MatchEvent(
                id=f"ev-{sh_id}",
                minute=round(min(float(match.total_minutes), sh_min), 1),
                added_minute=max(0, int(round(sh_min - match.total_minutes))) if sh_min > match.total_minutes else 0,
                type="goal",
                team=req.team,
                player=player_name,
                detail_vi=f"xG {geo.xg:.2f} ({geo.distance_m:.1f}m)",
                detail_en=f"xG {geo.xg:.2f} ({geo.distance_m:.1f}m)",
            )
            match.all_scripted_events = match.active_events_monotonic() + [ev]
            match.manual_state_override = None

        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
        full = match.to_full_state()
        await self._broadcast(match_id, full)
        return full

    async def rollback_var_event(
        self,
        match_id: str,
        reason: str = "VAR Disallowed / Overturned",
        snapshot_id: str | None = None,
    ) -> MatchFullStateResponse | None:
        """
        Restore lossless pre-event state (score, events, shots, xG counter, momentum wave)
        when VAR overturns a major event (goal, red card, or shot).
        """
        match = self._matches.get(match_id)
        if match is None or not match.var_snapshots:
            return None

        if snapshot_id:
            idx = next((i for i, s in enumerate(match.var_snapshots) if s.snapshot_id == snapshot_id), None)
            if idx is None:
                return None
            snap = match.var_snapshots[idx]
            match.var_snapshots = match.var_snapshots[:idx]
        else:
            snap = match.var_snapshots.pop()

        match.all_scripted_events = [ev.model_copy(deep=True) for ev in snap.events_copy]
        match.all_scripted_shots = [sh.model_copy(deep=True) for sh in snap.shots_copy]
        match.manual_state_override = (
            snap.manual_state_override.model_copy(deep=True)
            if snap.manual_state_override is not None
            else None
        )
        match.manual_stats_override = (
            snap.manual_stats_override.model_copy(deep=True)
            if snap.manual_stats_override is not None
            else None
        )
        match.var_rollback_count += 1
        match.last_var_notice_vi = (
            f"VAR hoàn tác: hủy {snap.label_vi} — đã khôi phục chính xác tỉ số, bộ đếm xG & ma trận xác suất."
        )
        match.last_var_notice_en = (
            f"VAR Rollback ({reason}): overturned {snap.label_en} — restored exact score, xG counter & matrix."
        )

        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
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

    async def update_match_roster(
        self,
        match_id: str,
        req: RosterUpdateRequest,
    ) -> CoachDecisionLabResponse | None:
        """Replace or update a match's squad player profiles via JSON list or CSV text."""
        match = self._matches.get(match_id)
        if match is None:
            return None
        if req.roster:
            match.base_roster = list(req.roster)
        elif req.csv_text:
            parsed = parse_roster_csv(req.csv_text, match.home_team, match.away_team)
            if parsed:
                match.base_roster = parsed
        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
        return match.to_coach_lab(focus_side="home")

    async def simulate_swap(
        self,
        match_id: str,
        req: SwapSimulateRequest,
    ) -> PlayerSwapRecommendation | None:
        """Simulate (and optionally commit) a specific Starter Out -> Bench Sub In swap."""
        match = self._matches.get(match_id)
        if match is None:
            return None
        roster_now = match.active_roster_at_minute()
        st_out = next((p for p in roster_now if p.player_id == req.player_out_id), None)
        sb_in = next((p for p in roster_now if p.player_id == req.player_in_id), None)
        if st_out is None or sb_in is None:
            return None

        eng = match.build_engine(include_future_scripted=False, include_live_stats=True)
        st = match.current_state_snapshot()
        q = eng.query(
            minute=match.current_minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=match.added_time,
        )
        rec = simulate_single_player_swap(
            engine=eng,
            base_q=q,
            focus_side=req.side,
            starter_out=st_out,
            sub_in=sb_in,
            knockout_config=match.knockout_config,
            full_roster=roster_now,
        )
        if req.apply_to_match:
            if not match.base_roster:
                match.base_roster = roster_now
            match.substitutions.append(
                {
                    "minute": round(match.current_minute, 1),
                    "team": req.side,
                    "player_out": st_out.name,
                    "player_in": sb_in.name,
                }
            )
            if req.side == "home":
                match.manual_rate_mult_home = round(match.manual_rate_mult_home * rec.attack_mult, 4)
                match.manual_rate_mult_away = round(match.manual_rate_mult_away * rec.defense_mult, 4)
            else:
                match.manual_rate_mult_away = round(match.manual_rate_mult_away * rec.attack_mult, 4)
                match.manual_rate_mult_home = round(match.manual_rate_mult_home * rec.defense_mult, 4)
            await cache_service.delete_prefix(f"match_state_v3:{match_id}")
            await self._broadcast(match_id, match.to_full_state())
        return rec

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
            match.manual_rate_mult_home = 1.0
            match.manual_rate_mult_away = 1.0
            match.var_snapshots.clear()
            match.last_var_notice_vi = ""
            match.last_var_notice_en = ""
        elif req.action == "seek" and req.minute is not None:
            match.current_minute = max(0.0, min(full_end, float(req.minute)))
            if match.current_minute >= full_end:
                match.status = "ft"
        elif req.action == "speed" and req.speed is not None:
            match.playback_speed = req.speed

        await cache_service.delete_prefix(f"match_state_v3:{match_id}")
        full = match.to_full_state()
        await self._broadcast(match_id, full)
        return full

    def _upsert_external_fixture(self, ext: ExternalFixtureData) -> ManagedMatch:
        existing = self._matches.get(ext.match_id)
        ko_cfg = existing.knockout_config if existing else KnockoutConfig(enabled=ext.knockout_enabled)
        var_count = existing.var_rollback_count if existing else 0
        var_vi = existing.last_var_notice_vi if existing else ""
        var_en = existing.last_var_notice_en if existing else ""

        if existing is not None:
            prev_st = existing.current_state_snapshot(use_stats=False)
            goal_reverted = (
                ext.state.home_goals < prev_st.home_goals or ext.state.away_goals < prev_st.away_goals
            )
            red_reverted = (
                ext.state.home_reds < prev_st.home_reds or ext.state.away_reds < prev_st.away_reds
            )
            if goal_reverted or red_reverted:
                var_count += 1
                kind_vi = "bàn thắng" if goal_reverted else "thẻ đỏ"
                kind_en = "goal" if goal_reverted else "red card"
                var_vi = (
                    f"VAR đồng bộ ESPN ({ext.current_minute:.0f}'): hủy {kind_vi} — "
                    f"khôi phục trạng thái {ext.state.home_goals}–{ext.state.away_goals}."
                )
                var_en = (
                    f"Live ESPN VAR Overturn ({ext.current_minute:.0f}'): disallowed {kind_en} — "
                    f"restored {ext.state.home_goals}–{ext.state.away_goals} cleanly."
                )

        has_stats = bool(
            ext.live_stats.home_shots
            or ext.live_stats.away_shots
            or ext.live_stats.home_corners
            or ext.live_stats.away_corners
        )
        hl_vi = (
            f"Đồng bộ trực tiếp ESPN (Tự động cập nhật 20s) · λ₀=({ext.lambda_home_pre:.2f}, {ext.lambda_away_pre:.2f})"
            if ext.status == "live"
            else f"Dữ liệu ESPN thực tế · λ₀=({ext.lambda_home_pre:.2f}, {ext.lambda_away_pre:.2f})"
        )
        hl_en = (
            f"Live ESPN Auto-Sync (20s real-time poller) · λ₀=({ext.lambda_home_pre:.2f}, {ext.lambda_away_pre:.2f})"
            if ext.status == "live"
            else f"Real ESPN match data · λ₀=({ext.lambda_home_pre:.2f}, {ext.lambda_away_pre:.2f})"
        )
        effective_added = ext.added_time if ext.added_time > 0 else (4 if ext.status == "live" else 0)
        managed = ManagedMatch(
            match_id=ext.match_id,
            mode="external",
            espn_event_id=ext.espn_event_id,
            telemetry_source="espn_live" if ext.status == "live" else "espn",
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
            total_minutes=ext.total_minutes,
            added_time=effective_added,
            status=ext.status,
            playback_speed=1.0,
            headline_vi=hl_vi,
            headline_en=hl_en,
            all_scripted_events=ext.events,
            base_roster=ext.roster if ext.roster else (existing.base_roster if existing else []),
            substitutions=ext.substitutions if ext.substitutions else (existing.substitutions if existing else []),
            manual_state_override=ext.state,
            manual_stats_override=ext.live_stats if has_stats else None,
            knockout_config=ko_cfg,
            var_rollback_count=var_count,
            last_var_notice_vi=var_vi,
            last_var_notice_en=var_en,
        )
        self._matches[ext.match_id] = managed
        return managed

    async def sync_external_matches(self, req: ExternalSyncRequest | None = None) -> list[MatchSummary]:
        ext_list = await fetch_external_live_fixtures(
            leagues=req.leagues if req else None,
            date_yyyymmdd=req.date if req else None,
        )
        for ext in ext_list:
            self._upsert_external_fixture(ext)
        return self.list_summaries()

    async def import_espn_match(self, event_id_or_url: str) -> MatchFullStateResponse | None:
        """Import any match globally via ESPN Event ID or ESPN Match URL."""
        ext = await fetch_espn_match_by_id_or_url(event_id_or_url, force_fresh=False)
        if ext is None:
            return None
        managed = self._upsert_external_fixture(ext)
        await cache_service.delete_prefix(f"match_state_v3:{managed.match_id}")
        full = managed.to_full_state()
        await self._broadcast(managed.match_id, full)
        return full

    async def import_statsbomb_match(self, req: StatsBombImportRequest) -> MatchFullStateResponse:
        """Import any real StatsBomb Open Data match into the active workspace."""
        bundle = await fetch_or_build_statsbomb_bundle(
            statsbomb_match_id=req.statsbomb_match_id,
            competition_id=req.competition_id,
            season_id=req.season_id,
            initial_minute=req.initial_minute,
        )
        managed = _managed_from_statsbomb_bundle(bundle, as_live=False)
        self._matches[managed.match_id] = managed
        await cache_service.delete_prefix(f"match_state_v3:{managed.match_id}")
        return managed.to_full_state()

    async def poll_live_external_matches_once(self) -> int:
        """
        Execute a single real-time refresh pass across all active LIVE ESPN matches (`force_fresh=True`),
        recalculating Exact Scoreline Predictions and broadcasting updates over WebSocket.
        """
        updated_count = 0
        live_externals = [
            m for m in list(self._matches.values())
            if m.mode == "external" and m.status == "live" and m.espn_event_id
        ]
        for match in live_externals:
            assert match.espn_event_id is not None
            fresh = await fetch_espn_match_by_id_or_url(match.espn_event_id, force_fresh=True)
            if fresh is None:
                continue
            refreshed = self._upsert_external_fixture(fresh)
            await cache_service.delete_prefix(f"match_state_v3:{refreshed.match_id}")
            updated_count += 1
            if self._subscribers.get(refreshed.match_id):
                await self._broadcast(refreshed.match_id, refreshed.to_full_state())
        return updated_count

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

    async def _espn_live_poll_loop(self) -> None:
        """Automatically poll live ESPN matches every 20.0 seconds for real-time score, card & scoreline updates."""
        while self._running:
            await asyncio.sleep(ESPN_LIVE_POLL_INTERVAL_SECONDS)
            try:
                await self.poll_live_external_matches_once()
            except Exception:
                pass

    async def _tick_loop(self) -> None:
        """Advance simulated/replay matches every 1.0s (external live matches use the 20s real ESPN poller)."""
        while self._running:
            await asyncio.sleep(1.0)
            for match_id, match in list(self._matches.items()):
                if match.status != "live" or match.mode == "external":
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
