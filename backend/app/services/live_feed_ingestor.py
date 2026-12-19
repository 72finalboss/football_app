"""In-memory match manager: StatsBomb replays and external live fixtures (20 s poller), read-only to every client.

The shared list (`GET /matches`) holds the bundled replays and the feed matches the shared sync finds. A feed match a
device imports, or finds with its own sync filter, is kept off that list for the devices that follow it (`listed`
False, until `private_until`; at most `PRIVATE_FOLLOWS_KEPT`). A StatsBomb match a device imports is built for it
(`statsbomb_seed`) and never added here."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import math
import time
import uuid
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cached_property
from typing import Any

from app.config import get_settings
from app.engine.bayesian_live_stats import (
    build_attack_momentum_wave,
    summarize_bayesian_adjustment,
)
from app.engine.broadcast_caster import build_caster_desk
from app.engine.competitions import DEFAULT_SYNC_SLUGS
from app.engine.fitted_params import default_added_time, default_prematch_lambdas
from app.engine.knockout_engine import evaluate_knockout_qualification
from app.engine.match_timeline import MatchTimeline, effective_minute, expected_stoppage, on_clock
from app.engine.momentum import build_ribbon_and_markers
from app.engine.player_profiles import default_profile_fields
from app.engine.tactical_coach import (
    compute_goal_timing_threat,
    compute_player_fatigue_factor,
    compute_zone_and_finishing_diagnostics,
    evaluate_coach_decision_lab,
    simulate_single_player_swap,
)
from app.engine.trajectory import TrajectoryEngine
from app.engine.wpa_analytics import compute_player_wpa_leaderboard
from app.schemas.analytics_schema import (
    BroadcastCasterDeskResponse,
    CoachDecisionLabResponse,
    MatchAnalyticsResponse,
    MatchSeed,
    MinuteCounts,
    PlayerSwapRecommendation,
    ShotEvent,
    StatsHistoryPoint,
    Substitution,
    SwapSimulateRequest,
)
from app.schemas.match_schema import (
    EventTimelineMarker,
    ExternalSyncRequest,
    KnockoutConfig,
    LiveTacticalStats,
    MatchEvent,
    MatchFullStateResponse,
    MatchMode,
    MatchRadarSummary,
    MatchStateSnapshot,
    MatchStatus,
    MatchSummary,
    PlayerProfile,
    PreMatchPriorInfo,
    RibbonPoint,
    TeamSide,
    TrajectoryQueryResult,
)
from app.services.cache_service import cache_service
from app.services.live_feed import ExternalFixtureData, LiveFeed
from app.services.live_feed.feed import same_match_keys
from app.services.live_feed.provider import ProviderCapabilities
from app.services.live_feed_status import live_feed_status
from app.services.statsbomb_ingestor import (
    fetch_or_build_statsbomb_bundle,
    load_bundled_statsbomb_dicts,
)

logger = logging.getLogger(__name__)
# per-process part of the full-state cache key: match versions restart at 0 with the process
_BOOT_ID = uuid.uuid4().hex[:8]

SubscriberCallback = Callable[[MatchFullStateResponse], Awaitable[None]]
ESPN_LIVE_POLL_INTERVAL_SECONDS: float = 20.0
# a live feed match its feed has not answered for this long is shown as not updated, and a sync may update it (until
# then the poller owns the matches it follows)
FEED_STALE_AFTER_SECONDS: float = 3 * ESPN_LIVE_POLL_INTERVAL_SECONDS
POLLER_OWNS_LIVE_MATCH_SECONDS: float = FEED_STALE_AFTER_SECONDS
# the poller also refreshes a fixture still listed as not started this long after its kick-off time (so it goes live
# at the next poll, not the next sync; a postponed match stops being asked after that)
KICKOFF_PICKUP_WINDOW = timedelta(hours=3)
_STATUS_ORDER: dict[str, int] = {"pre_match": 0, "paused": 1, "live": 1, "ft": 2}
# a feed match a device follows privately is kept until 4 h after its kick-off or 6 h after a device last asked for
# it, whichever is later (a match someone is watching is never dropped); at most this many are kept, the least
# recently asked for dropped first
PRIVATE_FOLLOW_AFTER_KICKOFF = timedelta(hours=4)
PRIVATE_FOLLOW_AFTER_REQUEST = timedelta(hours=6)
PRIVATE_FOLLOWS_KEPT = 40
# StatsBomb matches built for devices: one at a time (a request waits this long for its turn, then is told to come
# back), and the last few kept as JSON (~40 KB each)
STATSBOMB_BUILD_WAIT_SECONDS = 30.0
STATSBOMB_SEEDS_KEPT = 16


class StatsBombBusyError(Exception):
    """Another StatsBomb match was being built for longer than `STATSBOMB_BUILD_WAIT_SECONDS`."""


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
    team,name,position,is_starter[,xg_per90,xa_per90,penalty_conversion]
    Missing numbers are the calibrated position baselines / penalty rates (`app.engine.player_profiles`).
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

    def _f(r_vals: list[str], col_i: int, default: float, lo: float, hi: float) -> float:
        if len(r_vals) <= col_i or not r_vals[col_i].strip():
            return default
        try:
            val = float(r_vals[col_i].strip())
        except ValueError:
            return default
        return val if lo <= val <= hi else default  # out-of-range input is ignored, not clipped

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
        base = default_profile_fields(pos)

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
                xg_per90=_f(row, 4, base["xg_per90"], 0.0, 3.5),
                xa_per90=_f(row, 5, base["xa_per90"], 0.0, 3.5),
                penalty_conversion=_f(row, 6, base["penalty_conversion"], 0.0, 1.0),
                gk_penalty_save_pct=base["gk_penalty_save_pct"],
                source="csv_custom",
            )
        )
    return out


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
    league_slug: str = ""  # feed matches: the competition's ESPN slug (the prospective ledger's key with the event id)
    provider: str = ""
    provider_match_id: str = ""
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
    var_rollback_count: int = 0
    last_var_notice_vi: str = ""
    last_var_notice_en: str = ""
    prior: PreMatchPriorInfo | None = None  # where lambda_*_pre came from (feeds and StatsBomb imports)
    # feed matches: the minute the pre-match rates were upgraded from the league-average fallback after kick-off
    # (`_pre_match_rates`; the headline says so), None when they never were
    prior_upgraded_at: float | None = None
    # feed matches: the team keys and kick-off it is recognised by across feeds (`live_feed.feed.same_match_keys`),
    # whether play is over with a shoot-out under way, and when a feed last updated it (time.monotonic())
    identity: frozenset[tuple[str, str]] = frozenset()
    kickoff: datetime | None = None
    shootout: bool = False
    fed_at: float = 0.0
    # feed matches: (minute, the feed's running statistics) at each poll that carried them, in clock order; an earlier
    # minute uses the last one at or before it (`live_stats_at`)
    stats_history: list[tuple[float, LiveTacticalStats]] = field(default_factory=list)
    # feed matches: what the feed does not give or what is going on, shown with the match (`MatchSummary.feed_note_*`)
    feed_note_vi: str = ""
    feed_note_en: str = ""
    # feed matches: on the shared list, or followed privately by the devices that imported it until `private_until`
    # (`set_listing`; not a change to the match)
    listed: bool = True
    private_until: datetime | None = None
    # bumped by every change to the match (see __setattr__ / touch); the evaluated snapshot is cached per version
    version: int = field(default=0, init=False, repr=False, compare=False)
    _snapshot: EvaluatedSnapshot | None = field(default=None, init=False, repr=False, compare=False)

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        if name not in ("version", "_snapshot"):
            object.__setattr__(self, "version", getattr(self, "version", 0) + 1)

    def touch(self) -> None:
        """Mark an in-place change (a list or model mutated without reassigning the attribute)."""
        self.version += 1

    def set_listing(self, listed: bool, private_until: datetime | None) -> None:
        """Put the match on the shared list, or keep it private until `private_until`: who sees it, not a change to
        the match, so its version stays."""
        object.__setattr__(self, "listed", listed)
        object.__setattr__(self, "private_until", None if listed else private_until)

    def mark_fed(self) -> None:
        """Its feed answered now (with nothing newer): not a change to the match, so its version stays."""
        object.__setattr__(self, "fed_at", time.monotonic())

    def feed_stale_seconds(self) -> int | None:
        """Seconds since the feed last answered for this live feed match, once longer than three polls."""
        if self.mode != "external" or self.status != "live" or self.fed_at <= 0.0:
            return None
        age = time.monotonic() - self.fed_at
        return int(age) if age > FEED_STALE_AFTER_SECONDS else None

    def snapshot(self) -> EvaluatedSnapshot:
        """The match evaluated at its current minute, built once per (minute, version)."""
        snap = self._snapshot
        if snap is None or snap.minute != self.current_minute or snap.version != self.version:
            snap = EvaluatedSnapshot(self)
            self._snapshot = snap
        return snap

    def active_events(self) -> list[MatchEvent]:
        """Return events that have occurred up to `current_minute`."""
        return self.active_events_monotonic()

    def _event_effective_minute(self, ev: MatchEvent) -> float:
        return effective_minute(ev.minute, ev.added_minute, self.total_minutes)

    def active_events_monotonic(self) -> list[MatchEvent]:
        """Events up to `current_minute`, in match-clock order (see `match_timeline.effective_minute`)."""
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
            return []  # no line-up from the source: no player-level features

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

    def timeline(self) -> MatchTimeline:
        """The whole scripted / logged match on one clock (events, shots, per-minute counts)."""
        return MatchTimeline.from_feed(
            self.all_scripted_events, self.all_scripted_shots, self.minute_telemetry, self.total_minutes
        )

    def live_stats_at(self, minute: float, timeline: MatchTimeline | None = None) -> LiveTacticalStats | None:
        """Live statistics as known at `minute`. From the current minute on: `current_live_stats()`. Before it:
        computed from the shots and per-minute counts up to `minute`, as in the fit; for a feed match, the
        statistics of its last poll at or before `minute` (`stats_history`: what was known then, so a chart point
        is drawn the same way when it is current and afterwards); None (no live update) when there is none of
        these, as a manual match's stats are the stats NOW and say nothing about an earlier minute."""
        if minute >= self.current_minute - 1e-9:
            return self.current_live_stats()
        if self.all_scripted_shots or self.minute_telemetry:
            return (timeline or self.timeline()).live_stats_at(minute)
        if self.stats_history:
            i = bisect_right([t for t, _ in self.stats_history], float(minute) + 1e-9) - 1
            return self.stats_history[i][1] if i >= 0 else None
        return None

    def current_live_stats(self) -> LiveTacticalStats:
        """The live statistics now: the manual / feed stats when set, otherwise computed from the shots and
        per-minute counts up to the current minute."""
        if self.manual_stats_override is not None:
            return self.manual_stats_override
        return self.timeline().live_stats_at(self.current_minute)

    def clock_at(self, minute: float) -> tuple[int, int]:
        """(match length, stoppage) as known at `minute`: what the model may use there. A minute after the current
        one knows only what is known now. While the match is still being played, the stoppage is the one rule of
        `match_timeline.expected_stoppage`, which always ends after the minute: only a final whistle settles it.
        - A replay's `total_minutes` and `added_time` describe the whole match (120 says it went to extra time; the
          stoppage is what was played), so until they are known the model uses regulation (extra time once the clock
          is past 90') and the expected stoppage, and the real stoppage once the final whistle has gone.
        - A feed match at its current minute: the feed's length now; its stoppage figure is a lower bound, unless
          the feed says the match is finished or play is over for a shoot-out (then the feed's figures are the
          final whistle's). Its earlier minutes use regulation or extra time as a replay's do, and always the
          expected stoppage: the feed's figure was not the final one then (football-data.org's estimated clock runs
          past 90 + its figure).
        - A custom match's figures are the user's."""
        t = float(minute)
        if self.mode == "custom":
            return self.total_minutes, self.added_time
        known = min(t, self.current_minute)
        if self.mode == "external" and t >= self.current_minute - 1e-9:
            if self.status == "ft" or self.shootout:
                return self.total_minutes, self.added_time
            return self.total_minutes, expected_stoppage(known, self.total_minutes, at_least=self.added_time)
        total = self.total_minutes if (self.total_minutes > 90 and known > 90.0) else 90
        if self.mode != "external" and known >= self.total_minutes + self.added_time - 1e-9:
            return total, self.added_time
        return total, expected_stoppage(known, total)

    def view_at(self, minute: float, timeline: MatchTimeline | None = None) -> dict[str, Any]:
        """The `TrajectoryEngine.query` arguments known at `minute`: match length, stoppage, live statistics."""
        total, added = self.clock_at(minute)
        stats = self.live_stats_at(minute, timeline)
        return {
            "total_minutes": total,
            "added_time": added,
            "live_stats_override": stats,
            "use_live_stats": stats is not None,
        }

    def build_engine(
        self,
        include_future_scripted: bool = False,
        include_live_stats: bool = True,
        stats_minute: float | None = None,
        live_stats: LiveTacticalStats | None = None,
        events: list[MatchEvent] | None = None,
        clock_minute: float | None = None,
    ) -> TrajectoryEngine:
        """The match's engine; its live statistics are `live_stats` when given, else those at `stats_minute`
        (default: the current minute); its events are `events` when given (the active ones, in clock order),
        placed on the match's own clock; its length is the one known at `clock_minute` (default: the current
        minute, see `clock_at`)."""
        if events is not None:
            raw_evs = events
        else:
            raw_evs = self.all_scripted_events if include_future_scripted else self.active_events_monotonic()
        # placed with the real length first, so re-placing them with the model's (never longer) keeps them there
        evs = on_clock(raw_evs, self.total_minutes)
        t_stats = self.current_minute if stats_minute is None else stats_minute
        stats = live_stats if live_stats is not None else (self.live_stats_at(t_stats) if include_live_stats else None)
        model_total, _ = self.clock_at(self.current_minute if clock_minute is None else clock_minute)
        return TrajectoryEngine(
            lambda_home_pre=self.lambda_home_pre * self.manual_rate_mult_home,
            lambda_away_pre=self.lambda_away_pre * self.manual_rate_mult_away,
            total_minutes=model_total,
            events=evs,
            live_stats=stats,
        )

    def state_at(self, minute: float, engine: TrajectoryEngine | None = None) -> MatchStateSnapshot:
        """Score and red cards at `minute` — the one place that decides between logged events and a manual / feed
        state: the logged events up to `minute`; a manual / feed state is the state NOW, so from the current minute
        on it wins wherever it is ahead of the events, and it is all there is for a match without logged events."""
        ov = self.manual_state_override
        if ov is not None and not self.all_scripted_events:
            return ov
        eng = engine or self.build_engine(include_live_stats=False)
        inferred = eng.infer_state_at_minute(minute, inclusive=True)
        if ov is None or minute < self.current_minute:
            return inferred
        return MatchStateSnapshot(
            home_goals=max(inferred.home_goals, ov.home_goals),
            away_goals=max(inferred.away_goals, ov.away_goals),
            home_reds=max(inferred.home_reds, ov.home_reds),
            away_reds=max(inferred.away_reds, ov.away_reds),
        )

    def current_state_snapshot(self) -> MatchStateSnapshot:
        return self.snapshot().state

    def _compute_radar(self, snap: EvaluatedSnapshot, ko_enabled: bool) -> MatchRadarSummary:
        eng, cur_q = snap.engine, snap.query
        pre_total, pre_added = self.clock_at(0.0)
        pre_q = eng.query(0.0, 0, 0, 0, 0, added_time=pre_added, use_live_stats=False, total_minutes=pre_total)
        fav_is_home = pre_q.probabilities.home_win >= pre_q.probabilities.away_win
        pre_p = pre_q.probabilities
        cur_p = cur_q.probabilities
        fav_pre = pre_p.home_win if fav_is_home else pre_p.away_win
        fav_now = cur_p.home_win if fav_is_home else cur_p.away_win
        dog_now = cur_p.away_win if fav_is_home else cur_p.home_win
        # % of the pre-match favourite's win probability lost so far
        upset_score = round(100.0 * max(0.0, fav_pre - fav_now) / fav_pre, 1) if fav_pre > 0 else 0.0

        goal_threat = compute_goal_timing_threat(eng, cur_q)
        tension_10m = goal_threat.next_10m
        # an average 10 minutes of this match at kick-off (pre-match goals spread over the whole match length)
        match_len = float(snap.total_minutes + snap.added_time)
        avg_10m = 1.0 - math.exp(-(eng.lambda_home_pre + eng.lambda_away_pre) * 10.0 / match_len)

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
        if dog_now > fav_now:
            tags.append("upset_alert")  # the pre-match underdog is now more likely to win
        if tension_10m > avg_10m and self.current_minute < snap.total_minutes + snap.added_time:
            tags.append("goal_tension")  # a goal in the next 10' is likelier than in an average 10'
        if surge_mult > 1.0 and (surge_team == self.home_short) != fav_is_home:
            tags.append("tactical_surge")  # live play has raised the pre-match underdog's scoring rate
        if cur_q.state.home_reds > 0 or cur_q.state.away_reds > 0:
            tags.append("red_card_chaos")

        return MatchRadarSummary(
            upset_score=upset_score,
            late_goal_tension_10m=round(tension_10m, 4),
            tactical_surge_mult=surge_mult,
            tactical_surge_team=surge_team,
            tags=tags,
        )

    def _build_summary(self, snap: EvaluatedSnapshot) -> MatchSummary:
        st, q = snap.state, snap.query
        radar = self._compute_radar(snap, self.knockout_config.enabled)
        sp = q.scoreline_prediction
        auto_poll = int(ESPN_LIVE_POLL_INTERVAL_SECONDS) if (self.mode == "external" and self.status == "live") else None
        stale = self.feed_stale_seconds()
        note_vi, note_en = self.feed_note_vi, self.feed_note_en
        if stale is not None:
            mins = max(1, round(stale / 60))
            note_vi = " · ".join(x for x in (f"chưa cập nhật {mins} phút", note_vi) if x)
            note_en = " · ".join(x for x in (f"not updated for {mins} min", note_en) if x)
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
            # as known now (`clock_at`): a replay's real length and stoppage would give its end away
            total_minutes=snap.total_minutes,
            added_time=snap.added_time,
            status=self.status,
            playback_speed=self.playback_speed,
            state=st,
            probabilities=q.probabilities,
            most_likely_score=sp.most_likely_score if sp else None,
            projected_final_goals=sp.projected_final_goals if sp else None,
            telemetry_source=self.telemetry_source,
            auto_polling_seconds=auto_poll,
            feed_stale_seconds=stale,
            feed_note_vi=note_vi or None,
            feed_note_en=note_en or None,
            headline_vi=self.headline_vi,
            headline_en=self.headline_en,
            live_stats=snap.live_stats,
            knockout=self.knockout_config,
            radar=radar,
            var_rollback_depth=0,  # VAR undo is a change made on the device, to its own copy
            var_rollback_count=self.var_rollback_count,
            last_var_notice_vi=self.last_var_notice_vi,
            last_var_notice_en=self.last_var_notice_en,
            prior=self.prior,
        )

    def to_summary(self) -> MatchSummary:
        return self._build_summary(self.snapshot())

    def to_full_state(self) -> MatchFullStateResponse:
        snap = self.snapshot()
        ribbon, markers = snap.ribbon_and_markers
        return MatchFullStateResponse(
            match=self._build_summary(snap),
            events=snap.events,
            markers=markers,
            ribbon=ribbon,
            current_query=snap.query,
        )

    def to_seed(self) -> MatchSeed:
        """The match's own data, for a device to evaluate, play and change its own copy (`GET /matches/{id}/seed`).
        The summary carries the feed's notes without "not updated for N min": a copy is not waiting for the feed."""
        summary = self.to_summary().model_copy(
            update={
                "feed_stale_seconds": None,
                "feed_note_vi": self.feed_note_vi or None,
                "feed_note_en": self.feed_note_en or None,
            }
        )
        return MatchSeed(
            summary=summary,
            lambda_home_pre=self.lambda_home_pre,
            lambda_away_pre=self.lambda_away_pre,
            current_minute=self.current_minute,
            total_minutes=self.total_minutes,
            added_time=self.added_time,
            all_events=self.all_scripted_events,
            shots=self.all_scripted_shots,
            manual_state_override=self.manual_state_override,
            manual_stats_override=self.manual_stats_override,
            minute_telemetry={str(k): MinuteCounts(**v) for k, v in self.minute_telemetry.items()},
            stats_history=[StatsHistoryPoint(minute=t, stats=st) for t, st in self.stats_history],
            roster=self.base_roster,
            substitutions=[Substitution(**sb) for sb in self.substitutions],
            shootout_takers={k: list(v) for k, v in self.shootout_takers.items()},
            rate_mult_home=self.manual_rate_mult_home,
            rate_mult_away=self.manual_rate_mult_away,
            shootout=self.shootout,
        )

    def to_analytics(self) -> MatchAnalyticsResponse:
        return self.snapshot().analytics

    def to_coach_lab(self, focus_side: TeamSide = "home") -> CoachDecisionLabResponse:
        return self.snapshot().coach_lab(focus_side)

    def to_broadcast_desk(self) -> BroadcastCasterDeskResponse:
        snap = self.snapshot()
        analytics = snap.analytics
        return build_caster_desk(
            match_id=self.match_id,
            home_team=self.home_team,
            away_team=self.away_team,
            home_short=self.home_short,
            away_short=self.away_short,
            engine=snap.engine,
            query_result=snap.query,
            live_stats=snap.live_stats,
            bayesian=analytics.bayesian,
            markers=snap.ribbon_and_markers[1],
            pitch_zones=analytics.pitch_zones,
            home_finishing=analytics.home_finishing,
            away_finishing=analytics.away_finishing,
            mvp=analytics.mvp,
            knockout=analytics.knockout,
            knockout_config=self.knockout_config,
            goal_threat=analytics.goal_threat,
            coach_lab=snap.coach_lab("home"),
        )


class EvaluatedSnapshot:
    """One evaluation of a match at one minute: its engine, state, live statistics and current query, built once;
    the views derived from them (ribbon and markers, analytics, coach lab) are built on first use. `ManagedMatch.
    snapshot()` keeps one per (minute, version), so every response at that minute agrees and reuses the work."""

    def __init__(self, match: ManagedMatch) -> None:
        self.match = match
        self.minute = match.current_minute
        self.version = match.version
        self.events = match.active_events_monotonic()
        self.live_stats = match.current_live_stats()
        # match length and stoppage as known at this minute (`ManagedMatch.clock_at`)
        self.total_minutes, self.added_time = match.clock_at(self.minute)
        self.engine = match.build_engine(live_stats=self.live_stats, events=self.events, clock_minute=self.minute)
        self.state = match.state_at(self.minute, self.engine)
        st = self.state
        self.query = self.engine.query(
            minute=self.minute,
            home_goals=st.home_goals,
            away_goals=st.away_goals,
            home_reds=st.home_reds,
            away_reds=st.away_reds,
            added_time=self.added_time,
        )
        self._coach: dict[str, CoachDecisionLabResponse] = {}

    @cached_property
    def _timeline(self) -> MatchTimeline:
        return self.match.timeline()

    def view_at(self, minute: float) -> dict[str, Any]:
        """The `engine.query` arguments known at `minute` (`ManagedMatch.view_at`); at this snapshot's own minute,
        exactly its engine's (the ribbon samples it rounded to 0.01')."""
        if abs(minute - self.minute) < 0.005 + 1e-9:
            return {"total_minutes": self.total_minutes, "added_time": self.added_time}
        return self.match.view_at(minute, self._timeline)

    @cached_property
    def ribbon_and_markers(self) -> tuple[list[RibbonPoint], list[EventTimelineMarker]]:
        m = self.match
        return build_ribbon_and_markers(
            engine=self.engine,
            current_minute=self.minute,
            home_team=m.home_team,
            away_team=m.away_team,
            added_time=self.added_time,
            current_override=self.state if not self.events else None,
            view_at=self.view_at,
        )

    @cached_property
    def roster(self) -> list[PlayerProfile]:
        return self.match.active_roster_at_minute()

    @cached_property
    def analytics(self) -> MatchAnalyticsResponse:
        m, eng, st, q, stats = self.match, self.engine, self.state, self.query, self.live_stats
        markers = self.ribbon_and_markers[1]
        shots = [s.model_copy() for s in m.active_shots()]
        lam_h_pre = m.lambda_home_pre * m.manual_rate_mult_home
        lam_a_pre = m.lambda_away_pre * m.manual_rate_mult_away
        bayes = summarize_bayesian_adjustment(
            lambda_home_pre=lam_h_pre,
            lambda_away_pre=lam_a_pre,
            minute=self.minute,
            live_stats=stats,
            home_team=m.home_team,
            away_team=m.away_team,
            total_minutes=self.total_minutes,
            added_time=self.added_time,
        )
        goal_threat = compute_goal_timing_threat(eng, q)
        zones, home_fin, away_fin = compute_zone_and_finishing_diagnostics(shots, stats, st)
        wave = build_attack_momentum_wave(
            current_minute=self.minute,
            shots=shots,
            events=self.events,
            live_stats=stats,
            minute_telemetry=m.minute_telemetry,
        )
        board, mvp = compute_player_wpa_leaderboard(
            markers=markers,
            shots=shots,
            regular_minutes=self.total_minutes,
            engine=eng,
            added_time=self.added_time,
            view_at=self.view_at,
        )
        # the real shoot-out takers only once the shoot-out is reached (the final whistle has gone)
        shootout_reached = self.minute >= m.total_minutes + m.added_time - 1e-9
        ko = evaluate_knockout_qualification(
            q,
            lam_h_pre,
            lam_a_pre,
            m.knockout_config,
            roster=self.roster,
            shootout_takers_override=(m.shootout_takers or None) if shootout_reached else None,
            total_minutes=self.total_minutes,
        )
        return MatchAnalyticsResponse(
            match_id=m.match_id,
            minute=round(self.minute, 1),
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
            roster=self.roster,
        )

    def coach_lab(self, focus_side: TeamSide = "home") -> CoachDecisionLabResponse:
        hit = self._coach.get(focus_side)
        if hit is None:
            m = self.match
            hit = evaluate_coach_decision_lab(
                match_id=m.match_id,
                engine=self.engine,
                query_result=self.query,
                home_team=m.home_team,
                away_team=m.away_team,
                focus_side=focus_side,
                knockout_config=m.knockout_config,
                roster=self.roster,
            )
            self._coach[focus_side] = hit
        return hit


def _managed_from_statsbomb_bundle(bundle: dict[str, Any]) -> ManagedMatch:
    """Convert a StatsBomb bundle dictionary into a full-fidelity `ManagedMatch`."""
    h_name = str(bundle["home_team"])
    a_name = str(bundle["away_team"])
    init_m = float(bundle.get("initial_minute", 65.0))
    ko_raw = bundle.get("knockout") or {}
    return ManagedMatch(
        match_id=str(bundle["match_id"]),
        mode="replay",
        league_vi=str(bundle.get("league_vi") or "StatsBomb Open Data"),
        league_en=str(bundle.get("league_en") or "StatsBomb Open Data"),
        home_team=h_name,
        away_team=a_name,
        home_short=_make_short(h_name),
        away_short=_make_short(a_name),
        lambda_home_pre=float(bundle.get("lambda_home_pre") or default_prematch_lambdas()[0]),
        lambda_away_pre=float(bundle.get("lambda_away_pre") or default_prematch_lambdas()[1]),
        current_minute=init_m,
        initial_minute=init_m,
        total_minutes=int(bundle.get("total_minutes", 90)),
        added_time=int(bundle["added_time"]) if bundle.get("added_time") is not None else default_added_time(),
        status="paused",
        playback_speed=5.0,
        headline_vi=str(bundle.get("headline_vi") or ""),
        headline_en=str(bundle.get("headline_en") or ""),
        telemetry_source="statsbomb",
        prior=PreMatchPriorInfo.model_validate(bundle["prior"]) if bundle.get("prior") else None,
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
    # Historical matches are replays: only real feed fixtures are ever shown as live
    return [_managed_from_statsbomb_bundle(b) for b in load_bundled_statsbomb_dicts()]


POLL_EVENT_PREFIX = "poll-"  # the id of an event made from a feed's score (`events_from_polls`)


def events_from_polls(existing: ManagedMatch | None, state: MatchStateSnapshot, minute: float) -> list[MatchEvent]:
    """The events of a match whose feed sends none (`events_known` False): the previous version's events, plus a goal
    or red card for each one `state` shows more of, at this poll's minute (the first the app knew of it, floored to
    the ribbon's 0.01'); when `state` shows fewer (a reversal), the latest events made this way go. So the chart and
    the scrubber read every earlier minute with the score known then, and no earlier point changes later."""
    events = list(existing.all_scripted_events) if existing is not None else []
    at = math.floor(float(minute) * 100.0) / 100.0
    for kind, side, have in (
        ("goal", "home", state.home_goals),
        ("goal", "away", state.away_goals),
        ("red_card", "home", state.home_reds),
        ("red_card", "away", state.away_reds),
    ):
        mine = [e for e in events if e.type == kind and e.team == side]
        if have > len(mine):
            events.extend(
                MatchEvent(id=f"{POLL_EVENT_PREFIX}{kind}-{side}-{n + 1}", minute=at, type=kind, team=side)  # type: ignore[arg-type]
                for n in range(len(mine), have)
            )
        elif have < len(mine):
            made = [e for e in mine if e.id.startswith(POLL_EVENT_PREFIX)]
            gone = {id(e) for e in made[len(made) - min(len(made), len(mine) - have) :]}
            events = [e for e in events if id(e) not in gone]
    return events


def _with_stats(
    history: list[tuple[float, LiveTacticalStats]], minute: float, stats: LiveTacticalStats | None
) -> list[tuple[float, LiveTacticalStats]]:
    """`history` with this poll's statistics at `minute` (none: unchanged); an entry at or after `minute` (a feed that
    took over with an earlier clock) is dropped, so the history stays in clock order."""
    if stats is None:
        return list(history)
    return [(t, st) for t, st in history if t < minute - 1e-9] + [(float(minute), stats)]


def _pre_match_rates(
    ext: ExternalFixtureData, existing: ManagedMatch | None, keep: ManagedMatch | None, minute: float
) -> tuple[float, float, PreMatchPriorInfo | None, float | None]:
    """(lambda_H0, lambda_A0, their source, the minute they were upgraded from the fallback) for this poll.

    Before kick-off each poll's own rates. Once the match has kicked off (or for a feed without events, which keeps
    what `existing` knows), the rates stay as they were: a poll would otherwise move them, and redraw the whole chart,
    with no match event (plan 07, item 12) when the ratings index finishes loading after a cold start, when the
    standings cache refreshes, or when a finished match may no longer use standings. The one change allowed is an
    upgrade from the league-average fallback to a real prior, which the headline reports."""
    if existing is None or (keep is None and existing.status == "pre_match"):
        return ext.lambda_home_pre, ext.lambda_away_pre, ext.prior, None
    upgrade = (
        existing.prior is not None
        and existing.prior.source == "fallback"
        and ext.prior is not None
        and ext.prior.source != "fallback"
    )
    if upgrade:
        at = None if existing.status == "pre_match" else float(minute)
        return ext.lambda_home_pre, ext.lambda_away_pre, ext.prior, at
    return existing.lambda_home_pre, existing.lambda_away_pre, existing.prior, existing.prior_upgraded_at


def managed_from_external(
    ext: ExternalFixtureData, caps: ProviderCapabilities, existing: ManagedMatch | None = None
) -> ManagedMatch:
    """The managed match a feed fixture becomes (VAR notices carried over from `existing`, its previous version);
    not registered anywhere: the lobby registers it, the prospective ledger only evaluates it.

    A fixture without the match's events (`events_known` False: a score-only feed, or ESPN's scoreboard entry when
    its summary failed) updates only the score, clock and status of what `existing` knows: its events, red cards,
    roster, names and pre-match rates stay, and a change in the score becomes an event at this minute
    (`events_from_polls`). Each poll's statistics join the match's history (`ManagedMatch.stats_history`). A
    suspended match's clock stands still. A VAR notice is raised only for a real reversal: the same feed, at the
    same minute or later, reporting fewer goals or (with events) fewer reds."""
    src = caps.label
    ko_cfg = existing.knockout_config if existing else KnockoutConfig(enabled=ext.knockout_enabled)
    var_count = existing.var_rollback_count if existing else 0
    var_vi = existing.last_var_notice_vi if existing else ""
    var_en = existing.last_var_notice_en if existing else ""
    keep = existing if (existing is not None and not ext.events_known) else None
    minute = existing.current_minute if (existing is not None and ext.suspended) else ext.current_minute

    state = ext.state
    if keep is not None:
        prev = keep.state_at(keep.current_minute)
        state = MatchStateSnapshot(
            home_goals=ext.state.home_goals,
            away_goals=ext.state.away_goals,
            home_reds=max(ext.state.home_reds, prev.home_reds),
            away_reds=max(ext.state.away_reds, prev.away_reds),
        )

    if existing is not None and existing.provider == ext.provider and minute >= existing.current_minute - 1e-9:
        prev_st = existing.state_at(existing.current_minute)
        goal_reverted = state.home_goals < prev_st.home_goals or state.away_goals < prev_st.away_goals
        red_reverted = ext.events_known and (state.home_reds < prev_st.home_reds or state.away_reds < prev_st.away_reds)
        if goal_reverted or red_reverted:
            var_count += 1
            kind_vi = "bàn thắng" if goal_reverted else "thẻ đỏ"
            kind_en = "goal" if goal_reverted else "red card"
            var_vi = (
                f"VAR đồng bộ {src} ({minute:.0f}'): hủy {kind_vi} — "
                f"khôi phục trạng thái {state.home_goals}–{state.away_goals}."
            )
            var_en = (
                f"Live {src} VAR Overturn ({minute:.0f}'): disallowed {kind_en} — "
                f"restored {state.home_goals}–{state.away_goals} cleanly."
            )

    has_stats = bool(
        ext.live_stats.home_shots
        or ext.live_stats.away_shots
        or ext.live_stats.home_corners
        or ext.live_stats.away_corners
    )
    stats = ext.live_stats if has_stats else (keep.manual_stats_override if keep is not None else None)
    history = _with_stats(existing.stats_history if existing is not None else [], minute, ext.live_stats if has_stats else None)
    lam_h, lam_a, prior, upgraded_at = _pre_match_rates(ext, existing, keep, minute)
    names = (
        (keep.home_team, keep.away_team, keep.home_short, keep.away_short)
        if keep is not None
        else (ext.home_team, ext.away_team, ext.home_short, ext.away_short)
    )
    lam_txt = f"λ₀=({lam_h:.2f}, {lam_a:.2f})"
    lam_vi = lam_txt + (f", cập nhật phút {upgraded_at:.0f}' (trước đó: trung bình giải)" if upgraded_at is not None else "")
    lam_en = lam_txt + (f", updated at {upgraded_at:.0f}' (was the league average)" if upgraded_at is not None else "")
    scope_vi = "" if caps.full_detail else " · chỉ tỉ số & thời gian, không có thẻ đỏ"
    scope_en = "" if caps.full_detail else " · score & clock only, no red cards"
    est_vi = " · phút ước tính từ giờ bóng lăn" if ext.minute_estimated else ""
    est_en = " · minute estimated from kick-off time" if ext.minute_estimated else ""
    est_vi += " · trận đấu tạm dừng" if ext.suspended else (" · đá luân lưu" if ext.shootout else "")
    est_en += " · play suspended" if ext.suspended else (" · penalty shoot-out" if ext.shootout else "")
    note_vi = (scope_vi + est_vi).removeprefix(" · ")
    note_en = (scope_en + est_en).removeprefix(" · ")
    hl_vi = (
        f"Trực tiếp {src} (tự động cập nhật {int(ESPN_LIVE_POLL_INTERVAL_SECONDS)}s){scope_vi}{est_vi} · {lam_vi}"
        if ext.status == "live"
        else f"Dữ liệu thực tế {src}{scope_vi} · {lam_vi}"
    )
    hl_en = (
        f"Live {src} (auto-refresh {int(ESPN_LIVE_POLL_INTERVAL_SECONDS)}s){scope_en}{est_en} · {lam_en}"
        if ext.status == "live"
        else f"Real {src} match data{scope_en} · {lam_en}"
    )
    managed = ManagedMatch(
        match_id=ext.match_id,
        mode="external",
        espn_event_id=ext.espn_event_id or (existing.espn_event_id if existing else None),
        league_slug=ext.league_slug or (existing.league_slug if existing else ""),
        provider=ext.provider,
        provider_match_id=ext.provider_match_id,
        telemetry_source=f"{ext.provider}_live" if ext.status == "live" else ext.provider,
        league_vi=ext.league_vi,
        league_en=ext.league_en,
        home_team=names[0],
        away_team=names[1],
        home_short=names[2],
        away_short=names[3],
        lambda_home_pre=lam_h,
        lambda_away_pre=lam_a,
        prior=prior,
        prior_upgraded_at=upgraded_at,
        current_minute=minute,
        initial_minute=minute,
        total_minutes=ext.total_minutes,
        added_time=ext.added_time,
        status=ext.status,
        playback_speed=1.0,
        headline_vi=hl_vi,
        headline_en=hl_en,
        all_scripted_events=ext.events if ext.events_known else events_from_polls(existing, state, minute),
        base_roster=ext.roster if ext.roster else (existing.base_roster if existing else []),
        substitutions=ext.substitutions if ext.substitutions else (existing.substitutions if existing else []),
        manual_state_override=state,
        manual_stats_override=stats,
        knockout_config=ko_cfg,
        var_rollback_count=var_count,
        last_var_notice_vi=var_vi,
        last_var_notice_en=var_en,
        identity=ext.identity or (existing.identity if existing else frozenset()),
        kickoff=ext.kickoff or (existing.kickoff if existing else None),
        shootout=ext.shootout,
        fed_at=time.monotonic(),
        stats_history=history,
        feed_note_vi=f"{src}: {note_vi}" if note_vi else "",
        feed_note_en=f"{src}: {note_en}" if note_en else "",
    )
    return managed


class LiveMatchManager:
    """Central orchestrator for real StatsBomb telemetry, the 20 s live-feed poller, Roster Swaps & Alerts."""

    def __init__(self, feed: LiveFeed | None = None) -> None:
        self.feed = feed or LiveFeed()
        self._matches: dict[str, ManagedMatch] = {m.match_id: m for m in _seed_real_statsbomb_matches()}
        self._subscribers: dict[str, set[SubscriberCallback]] = {}
        # (provider, provider match id) -> the match id it updates: a match that switched feeds keeps its id
        self._feed_aliases: dict[tuple[str, str], str] = {}
        self.poll_interval: float = ESPN_LIVE_POLL_INTERVAL_SECONDS
        self._espn_poll_task: asyncio.Task[None] | None = None
        self._auto_sync_task: asyncio.Task[None] | None = None
        self._running: bool = False
        self._sb_build = asyncio.Semaphore(1)
        self._sb_seeds: OrderedDict[int, bytes] = OrderedDict()

    async def start(self) -> None:
        # Nothing here changes a match on anyone's behalf: replays, custom matches and sandboxes play on each device
        self._running = True
        self._sb_build = asyncio.Semaphore(1)  # this event loop's
        if self._espn_poll_task is None or self._espn_poll_task.done():
            self._espn_poll_task = asyncio.create_task(self._espn_live_poll_loop())
        if get_settings().enable_live_auto_sync and (self._auto_sync_task is None or self._auto_sync_task.done()):
            self._auto_sync_task = asyncio.create_task(self._auto_sync_loop())

    async def stop(self) -> None:
        self._running = False
        for task_attr in ("_espn_poll_task", "_auto_sync_task"):
            t_obj: asyncio.Task[None] | None = getattr(self, task_attr)
            if t_obj is not None:
                t_obj.cancel()
                try:
                    await t_obj
                except asyncio.CancelledError:
                    pass
                setattr(self, task_attr, None)

    def list_summaries(self, follow: Iterable[str] = ()) -> list[MatchSummary]:
        """The shared list, plus the private matches in `follow` still kept (each kept longer: a device asked)."""
        wanted = set(follow)
        now = datetime.now(UTC)
        out: list[MatchSummary] = []
        for m in list(self._matches.values()):
            if not m.listed:
                if m.match_id not in wanted:
                    continue
                self._keep_private(m, now)
            out.append(m.to_summary())
        return out

    def _keep_private(self, m: ManagedMatch, now: datetime) -> None:
        until = now + PRIVATE_FOLLOW_AFTER_REQUEST
        if m.kickoff is not None:
            until = max(until, m.kickoff + PRIVATE_FOLLOW_AFTER_KICKOFF)
        m.set_listing(False, until)

    def drop_private_follows(self, now: datetime | None = None) -> list[str]:
        """Forget the private matches past their time, then the least recently asked for beyond
        `PRIVATE_FOLLOWS_KEPT`; a match someone is watching stays. Returns the ids dropped."""
        now = now or datetime.now(UTC)
        private = sorted(
            (m for m in self._matches.values() if not m.listed),
            key=lambda m: m.private_until or now,
        )
        excess = len(private) - PRIVATE_FOLLOWS_KEPT
        dropped: list[str] = []
        for m in private:
            if self._subscribers.get(m.match_id):
                continue
            if (m.private_until is not None and m.private_until < now) or len(dropped) < excess:
                dropped.append(m.match_id)
        for match_id in dropped:
            self._matches.pop(match_id, None)
            for alias in [k for k, v in self._feed_aliases.items() if v == match_id]:
                del self._feed_aliases[alias]
        return dropped

    def get_match(self, match_id: str) -> ManagedMatch | None:
        return self._matches.get(match_id)

    async def get_full_state_cached(self, match_id: str) -> MatchFullStateResponse | None:
        match = self._matches.get(match_id)
        if match is None:
            return None
        # Do not cache live external matches so 20s polling updates reflect immediately
        if match.mode == "external" and match.status == "live":
            return match.to_full_state()

        cache_key = f"match_state_v3:{match_id}:{_BOOT_ID}:{match.version}"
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
        # the match length and stoppage known at `minute`, not the replay's real ones
        eff_added = added_time if added_time is not None else match.clock_at(float(minute))[1]
        eng = match.build_engine(stats_minute=min(float(minute), match.current_minute), clock_minute=float(minute))
        st = match.state_at(float(minute), eng)
        return eng.query(
            minute=minute,
            home_goals=st.home_goals if home_goals is None else home_goals,
            away_goals=st.away_goals if away_goals is None else away_goals,
            home_reds=st.home_reds if home_reds is None else home_reds,
            away_reds=st.away_reds if away_reds is None else away_reds,
            added_time=eff_added,
        )

    async def simulate_swap(
        self,
        match_id: str,
        req: SwapSimulateRequest,
    ) -> PlayerSwapRecommendation | None:
        """Preview a Starter Out -> Bench Sub In swap; applying one is done on the device, in a copy of the match."""
        match = self._matches.get(match_id)
        if match is None:
            return None
        snap = match.snapshot()
        roster_now = snap.roster
        st_out = next((p for p in roster_now if p.player_id == req.player_out_id), None)
        sb_in = next((p for p in roster_now if p.player_id == req.player_in_id), None)
        if st_out is None or sb_in is None:
            return None

        rec = simulate_single_player_swap(
            engine=snap.engine,
            base_q=snap.query,
            focus_side=req.side,
            starter_out=st_out,
            sub_in=sb_in,
            knockout_config=match.knockout_config,
            full_roster=roster_now,
        )
        return rec

    def _tracked_match(self, ext: ExternalFixtureData) -> tuple[ManagedMatch | None, bool]:
        """(the tracked match `ext` is a version of, whether `ext` may update it), pointing `ext.match_id` at it.
        A fixture of a match already followed from another feed (`same_match_keys`) updates it only when its feed is
        more detailed (ESPN coming back for a match followed from a score-only feed): the match then switches feed
        and keeps its id, so subscribers and its ribbon carry over. A less detailed feed takes a match over only
        while it is live and its own feed has stopped updating it."""
        alias = self._feed_aliases.get((ext.provider, ext.provider_match_id))
        if alias is not None and alias in self._matches:
            ext.match_id = alias
        existing = self._matches.get(ext.match_id)
        if existing is not None and existing.mode == "external" and existing.provider != ext.provider:
            richer = self.feed.capabilities(ext.provider).full_detail >= self.feed.capabilities(existing.provider).full_detail
            stale = existing.status == "live" and time.monotonic() - existing.fed_at >= POLLER_OWNS_LIVE_MATCH_SECONDS
            return existing, richer or stale
        if existing is not None or not ext.identity:
            return existing, True
        twin = next(
            (
                m
                for m in self._matches.values()
                if m.mode == "external" and same_match_keys(m.identity, m.kickoff, ext.identity, ext.kickoff)
            ),
            None,
        )
        if twin is None:
            return None, True
        if self.feed.capabilities(ext.provider).full_detail and not self.feed.capabilities(twin.provider).full_detail:
            self._feed_aliases[(ext.provider, ext.provider_match_id)] = twin.match_id
            ext.match_id = twin.match_id
            return twin, True
        return twin, False

    def _upsert_external_fixture(
        self, ext: ExternalFixtureData, from_sync: bool = False, new_listed: bool = True
    ) -> ManagedMatch:
        """Track `ext`'s match, or update it from `ext`; returns the match (unchanged when `ext` is ignored).
        From one feed, a match never goes back: an earlier status, or an earlier minute of the same status and
        length, is an older answer and is ignored (it only moves back when extra time starts, as the clock is
        re-read for 120 minutes). A sync leaves a live match its feed's poller has just updated alone. A fixture
        from another feed is decided by `_tracked_match`. A match keeps its listing; a new one is listed when
        `new_listed`, else followed privately."""
        existing, may_update = self._tracked_match(ext)
        if existing is not None and not may_update:
            return existing
        if existing is not None and existing.mode == "external" and existing.provider == ext.provider:
            if (
                from_sync
                and existing.status == "live"
                and ext.status == "live"
                and time.monotonic() - existing.fed_at < POLLER_OWNS_LIVE_MATCH_SECONDS
            ):
                return existing
            before, after = _STATUS_ORDER.get(existing.status, 0), _STATUS_ORDER.get(ext.status, 0)
            if after < before or (
                after == before
                and ext.total_minutes == existing.total_minutes
                and ext.current_minute < existing.current_minute - 1e-9
            ):
                existing.mark_fed()  # its feed answers (halftime "HT" reads as 0'): not stale
                return existing
        managed = managed_from_external(ext, self.feed.capabilities(ext.provider), existing)
        if existing is not None:
            managed.set_listing(existing.listed, existing.private_until)
        elif not new_listed:
            self._keep_private(managed, datetime.now(UTC))
        self._matches[ext.match_id] = managed
        return managed

    async def sync_external_matches(self, req: ExternalSyncRequest | None = None) -> list[MatchSummary]:
        """Sync fixtures. With no filter this is the shared sync (the auto-sync's): every match it finds is listed,
        and the answer is the shared list. With competitions or a date it is one device's: the matches it finds that
        are not listed already are followed privately, and the answer is the matches it found."""
        shared = req is None or (not req.leagues and not req.date)
        ext_list = await self.feed.sync(req.leagues if req else None, req.date if req else None)
        now = datetime.now(UTC)
        found: dict[str, ManagedMatch] = {}
        for ext in ext_list:
            m = self._upsert_external_fixture(ext, from_sync=True, new_listed=shared)
            if shared:
                m.set_listing(True, None)
            elif not m.listed:
                self._keep_private(m, now)
            found[m.match_id] = m
        self.drop_private_follows(now)
        if shared:
            return self.list_summaries()
        return [m.to_summary() for m in found.values() if m.match_id in self._matches]

    async def import_espn_match(self, event_id_or_url: str) -> MatchFullStateResponse | None:
        """Follow any ESPN match by its event id or URL: privately for the device that asked, unless the shared
        list has it already."""
        ext = await self.feed.import_espn(event_id_or_url)
        if ext is None:
            return None
        managed = self._upsert_external_fixture(ext, new_listed=False)
        if not managed.listed:
            self._keep_private(managed, datetime.now(UTC))
        self.drop_private_follows()
        await cache_service.delete_prefix(f"match_state_v3:{managed.match_id}")
        full = managed.to_full_state()
        await self._broadcast(managed.match_id, full)
        return full

    async def statsbomb_seed(self, statsbomb_match_id: int, competition_id: int, season_id: int) -> bytes:
        """The JSON `MatchSeed` of any StatsBomb Open Data match, for a device to play: never added to the server's
        matches. One match is built at a time, its files parsed in a worker thread (`fetch_or_build_statsbomb_bundle`);
        a request that waited `STATSBOMB_BUILD_WAIT_SECONDS` for its turn gets `StatsBombBusyError`. The last
        `STATSBOMB_SEEDS_KEPT` built are kept."""
        key = int(statsbomb_match_id)
        hit = self._sb_seeds.get(key)
        if hit is not None:
            self._sb_seeds.move_to_end(key)
            return hit
        try:
            async with asyncio.timeout(STATSBOMB_BUILD_WAIT_SECONDS):
                await self._sb_build.acquire()
        except TimeoutError:
            raise StatsBombBusyError from None
        try:
            hit = self._sb_seeds.get(key)  # built while this request waited
            if hit is not None:
                return hit
            bundle = await fetch_or_build_statsbomb_bundle(key, competition_id, season_id)
            body = await asyncio.to_thread(
                lambda: _managed_from_statsbomb_bundle(bundle).to_seed().model_dump_json().encode("utf-8")
            )
            self._sb_seeds[key] = body
            while len(self._sb_seeds) > STATSBOMB_SEEDS_KEPT:
                self._sb_seeds.popitem(last=False)
            return body
        finally:
            self._sb_build.release()

    def _due_for_poll(self, now: datetime) -> list[ManagedMatch]:
        """The feed matches a poll refreshes: the live ones, and those still listed as not started whose kick-off
        time has passed (within `KICKOFF_PICKUP_WINDOW`)."""
        return [
            m
            for m in list(self._matches.values())
            if m.mode == "external"
            and (
                m.status == "live"
                or (m.status == "pre_match" and m.kickoff is not None and m.kickoff <= now <= m.kickoff + KICKOFF_PICKUP_WINDOW)
            )
        ]

    async def poll_live_external_matches_once(self) -> int:
        """One refresh pass over every live feed match and every kick-off due (one batch per provider, the
        providers at the same time), recalculating the predictions and broadcasting the updates over WebSocket. A
        match its feed has not answered for is broadcast too while it is stale (unchanged, but its page shows how
        long it has not been updated)."""
        live = self._due_for_poll(datetime.now(UTC))
        updated = await self.feed.refresh(
            (m.provider, m.provider_match_id or (m.espn_event_id if m.provider == "espn" else "") or "") for m in live
        )
        answered: set[str] = set()
        for fresh in updated:
            refreshed = self._upsert_external_fixture(fresh)
            answered.add(refreshed.match_id)
            await cache_service.delete_prefix(f"match_state_v3:{refreshed.match_id}")
            if self._subscribers.get(refreshed.match_id):
                await self._broadcast(refreshed.match_id, refreshed.to_full_state())
        for m in live:
            current = self._matches.get(m.match_id)
            if (
                current is not None
                and current.match_id not in answered
                and self._subscribers.get(current.match_id)
                and current.feed_stale_seconds() is not None
            ):
                await self._broadcast(current.match_id, current.to_full_state())
        from app.services.prospective_ledger import prospective_ledger  # import cycle

        try:
            # the scorecard's matches are the shared list's: a device's private follows never join it
            await prospective_ledger.log_polled(
                self._matches[i] for i in answered if i in self._matches and self._matches[i].listed
            )
        except Exception:
            logger.exception("prospective ledger: logging the polled matches failed")
        return len(updated)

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
        """Refresh live feed matches every `poll_interval` seconds, counted from the start of each poll: a poll that
        overruns is followed at once, not after another full interval. Each poll's duration is recorded."""
        next_at = time.monotonic() + self.poll_interval
        while self._running:
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))
            started = time.monotonic()
            try:
                self.drop_private_follows()
                await self.poll_live_external_matches_once()
            except Exception:
                logger.exception("live poll failed")
            live_feed_status.record_poll(time.monotonic() - started, self.poll_interval)
            next_at = started + self.poll_interval

    async def _auto_sync_loop(self) -> None:
        """Load the rating indexes once (so the first sync is not slow), then pull today's fixtures periodically so
        live matches appear without a manual sync."""
        settings = get_settings()
        try:
            await self.feed.prior.warm(DEFAULT_SYNC_SLUGS)
        except Exception:
            logger.exception("prior index warm-up failed")
        while self._running:
            try:
                await self.sync_external_matches(None)
            except Exception:
                logger.exception("live auto-sync failed")
            await asyncio.sleep(settings.live_auto_sync_interval_seconds)

    def live_match_count(self) -> int:
        return sum(1 for m in self._matches.values() if m.mode == "external" and m.status == "live")

live_match_manager = LiveMatchManager()
