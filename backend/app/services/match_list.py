"""Every match the server knows (`MatchList`), and how a feed's fixture becomes, and updates, one of them.

Words used here (GLOSSARY.md): the shared list is the part of the match list everyone sees; a follow is a match kept
only for the devices that ask for it."""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import datetime

from app.schemas.match_schema import (
    CalledOff,
    KnockoutConfig,
    LiveTacticalStats,
    MatchEvent,
    MatchStateSnapshot,
    PreMatchPriorInfo,
    TeamSide,
)
from app.services.live_feed import ExternalFixtureData
from app.services.live_feed.feed import same_match_keys
from app.services.live_feed.fixture import events_add_up
from app.services.live_feed.provider import ProviderCapabilities
from app.services.managed_match import ESPN_LIVE_POLL_INTERVAL_SECONDS, FEED_STALE_AFTER_SECONDS, ManagedMatch
from app.services.packed_match import PackedMatch

_STATUS_ORDER: dict[str, int] = {"pre_match": 0, "paused": 1, "live": 1, "ft": 2}
# until a live match's feed has been quiet this long, its poller owns it: a sync leaves it alone
POLLER_OWNS_LIVE_MATCH_SECONDS: float = FEED_STALE_AFTER_SECONDS
# at most this many follows are kept: past it, the one asked for longest ago goes first (never one someone is watching)
FOLLOWS_KEPT = 40

# (vi, en) of `ExternalFixtureData.called_off`
_CALLED_OFF: dict[CalledOff, tuple[str, str]] = {
    "abandoned": ("trận đấu bị dừng giữa chừng", "match abandoned"),
    "postponed": ("trận đấu bị hoãn", "match postponed"),
    "cancelled": ("trận đấu bị hủy", "match cancelled"),
}

POLL_EVENT_PREFIX = "poll-"  # the id of an event made from a feed's score (`events_from_polls`)


def events_from_polls(
    existing: ManagedMatch | None, state: MatchStateSnapshot, minute: float, final: bool = False
) -> list[MatchEvent]:
    """The events of a match whose feed sends none (`events_known` False): the previous version's events, plus a goal
    or red card for each one `state` shows more of, at this poll's minute (the first the app knew of it, floored to
    the ribbon's 0.01'); when `state` shows fewer (a reversal), the latest events made this way go. So the chart and
    the scrubber read every earlier minute with the score known then, and no earlier point changes later. With `final`
    (the match is over, so `state` is its result) the feed's own latest events go too: the events add up to it."""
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
            if final:
                made = [e for e in mine if not e.id.startswith(POLL_EVENT_PREFIX)] + made
            gone = {id(e) for e in made[len(made) - min(len(made), len(mine) - have) :]}
            events = [e for e in events if id(e) not in gone]
    return events


def _stopped(ext: ExternalFixtureData, match: ManagedMatch) -> ExternalFixtureData:
    """`ext`, which says `match` was called off while it was played, as the match was last known: paused, not live."""
    return replace(
        ext, status="paused", events_known=False, state=match.state_at(match.current_minute),
        current_minute=match.current_minute, total_minutes=match.total_minutes, added_time=match.added_time,
    )


def _final_events(
    match: ManagedMatch | None, state: MatchStateSnapshot, minute: float, listed: list[MatchEvent]
) -> list[MatchEvent]:
    """The events of a finished match whose feed sent `listed` (`ExternalFixtureData.events` without `events_known`):
    those known (`events_from_polls`), unless one of them was made from a score, at the minute of a poll, and `listed`
    adds up to the result: then `listed`, which has the real minutes."""
    events = events_from_polls(match, state, minute, final=True)
    made = any(e.id.startswith(POLL_EVENT_PREFIX) for e in events)
    return list(listed) if made and events_add_up(listed, state) else events


def _with_result(
    match: ManagedMatch,
    result: MatchStateSnapshot,
    listed: list[MatchEvent] | None = None,
    shootout_winner: TeamSide | None = None,
) -> ManagedMatch:
    """The finished `match` with this result, all else as it was: its clock too, which a feed's list of fixtures ends
    earlier (90') than the match's own summary (its last event, 97')."""
    known = match.state_at(match.current_minute)
    state = MatchStateSnapshot(
        home_goals=result.home_goals, away_goals=result.away_goals,
        home_reds=max(result.home_reds, known.home_reds), away_reds=max(result.away_reds, known.away_reds),
    )
    return replace(
        match, manual_state_override=state, shootout_winner=shootout_winner or match.shootout_winner,
        all_scripted_events=_final_events(match, state, match.current_minute, listed or []),
    )


def _with_stats(
    history: list[tuple[float, LiveTacticalStats]], minute: float, stats: LiveTacticalStats | None
) -> list[tuple[float, LiveTacticalStats]]:
    """`history` with this poll's statistics at `minute` (none: unchanged); an entry at or after `minute` (a feed that
    took over with an earlier clock) is dropped, so the history stays in clock order. Statistics equal to the last
    ones add nothing (a minute reads the last entry before it), and most polls bring no new ones."""
    if stats is None:
        return list(history)
    before = [(t, st) for t, st in history if t < minute - 1e-9]
    return before if before and before[-1][1] == stats else [*before, (float(minute), stats)]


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
    not added anywhere: the match list adds it, the prospective ledger only evaluates it.

    A fixture without the match's events (`events_known` False: a score-only feed, or ESPN's scoreboard entry when
    its summary failed) updates only the score, clock and status of what `existing` knows: its events, red cards,
    roster, names and pre-match rates stay, and a change in the score becomes an event at this minute
    (`events_from_polls`). Each poll's statistics join the match's history (`ManagedMatch.stats_history`). A
    suspended match's clock stands still. A match is a knockout, or the second leg of a tie, from the first answer
    that says so: a later one may not be able to tell. A VAR notice is raised only for a real reversal: the same feed,
    at the same minute or later, reporting fewer goals or (with events) fewer reds."""
    src = caps.label
    ko_cfg = existing.knockout_config if existing else KnockoutConfig()
    if ext.knockout_enabled:
        ko_cfg = ko_cfg.model_copy(update={"enabled": True})
        if ext.first_leg is not None:
            first_h, first_a = (min(15, goals) for goals in ext.first_leg)
            ko_cfg = ko_cfg.model_copy(
                update={"is_two_leg": True, "first_leg_home_goals": first_h, "first_leg_away_goals": first_a}
            )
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
    if ext.called_off:
        est_vi, est_en = (f" · {why}" for why in _CALLED_OFF[ext.called_off])
    else:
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
        all_scripted_events=(
            ext.events
            if ext.events_known
            else _final_events(existing, state, minute, ext.events)
            if ext.status == "ft"
            else events_from_polls(existing, state, minute)
        ),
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
        shootout_winner=ext.shootout_winner or (existing.shootout_winner if existing else None),
        called_off=ext.called_off,
        fed_at=time.monotonic(),
        stats_history=history,
        feed_note_vi=f"{src}: {note_vi}" if note_vi else "",
        feed_note_en=f"{src}: {note_en}" if note_en else "",
    )
    return managed


class MatchList:
    """Every match the server knows: the shared list (the bundled replays and what the shared sync finds) and the
    follows. A fixture comes in by how it was got (`found` by a sync, `imported` by a device, `polled`), and the list
    decides which match it is, whether it is news, and who sees it. No match leaves because it is old: the shared list
    only grows, its finished matches come back after a restart (`restored`, from `saved_matches`), and a follow leaves
    only when there are more than `FOLLOWS_KEPT`."""

    def __init__(
        self,
        capabilities: Callable[[str], ProviderCapabilities],
        is_watched: Callable[[str], bool] = lambda _match_id: False,
    ) -> None:
        self._capabilities = capabilities
        self._is_watched = is_watched
        self._matches: dict[str, ManagedMatch] = {}
        # the restored matches nobody has opened and no feed has updated since the restart; all on the shared list
        self._packed: dict[str, PackedMatch] = {}
        # the ids of the follows, the one asked for longest ago first; a match not here is on the shared list
        self._follows: OrderedDict[str, None] = OrderedDict()
        # (provider, provider match id) -> the match id it updates: a match that switched feeds keeps its id
        self._aliases: dict[tuple[str, str], str] = {}

    def __iter__(self) -> Iterator[ManagedMatch]:
        """Every match, follows included, except the restored ones still packed: finished, and as they were saved."""
        return iter(list(self._matches.values()))

    def get(self, match_id: str) -> ManagedMatch | None:
        """The match, for a device that opened it (which counts as asking for a follow)."""
        self._asked_for(match_id)
        return self._opened(match_id)

    def is_shared(self, match_id: str) -> bool:
        return match_id in self._packed or (match_id in self._matches and match_id not in self._follows)

    def shown(self, follow: Iterable[str] = (), since: datetime | None = None) -> list[ManagedMatch | PackedMatch]:
        """What one device sees: the shared list, plus the follows it asks for. With `since`, the shared list goes back
        only to matches kicked off at or after it; a match in play, one without a kick-off (a replay) and the follows
        asked for are always there."""
        wanted = set(follow)
        for match_id in wanted:
            self._asked_for(match_id)
        return [
            m
            for m in (*self._matches.values(), *self._packed.values())
            if m.match_id in wanted
            or (
                m.match_id not in self._follows
                and (since is None or m.kickoff is None or m.status == "live" or m.kickoff >= since)
            )
        ]

    def add(self, match: ManagedMatch) -> None:
        """Put a match that needs no feed (a bundled replay) on the shared list."""
        self._matches[match.match_id] = match

    def restored(self, match: PackedMatch) -> None:
        """Put a finished match saved before a restart, or by another server, back on the shared list. When it is
        listed as finished already, the one that followed the match for longer stays (the longer statistics history;
        it also knows the rates from before kick-off), with the score listed now: the feed may have corrected it since
        the match was saved. Left out when the feed lists it as not finished, or when the list knows it by another id."""
        listed = self._matches.get(match.match_id)
        if listed is not None and listed.status != "ft":
            return
        if listed is None and self._same_match(match.identity, match.kickoff) is not None:
            return
        self._follows.pop(match.match_id, None)
        # a match that switched feeds before the restart still answers to the feed it switched to
        self._aliases[(match.provider, match.provider_match_id)] = match.match_id
        if listed is not None:
            saved = match.open()
            if len(saved.stats_history) < len(listed.stats_history):
                return
            now, then = listed.state_at(listed.current_minute), match.summary.state
            if (now.home_goals, now.away_goals) != (then.home_goals, then.away_goals):
                self._matches[match.match_id] = _with_result(saved, now)
                return
            del self._matches[match.match_id]
        self._packed[match.match_id] = match

    def found(self, ext: ExternalFixtureData, *, shared: bool) -> ManagedMatch:
        """A sync found `ext`: the shared sync puts it on the shared list; a device's own sync follows it, unless it
        is on the shared list already. A live match its poller has just updated is left alone."""
        match = self._take(ext, from_sync=True, follow=not shared)
        if shared:
            self._follows.pop(match.match_id, None)
        else:
            self._asked_for(match.match_id)
        return match

    def imported(self, ext: ExternalFixtureData) -> ManagedMatch:
        """A device asked for `ext` by its id: followed, unless it is on the shared list already."""
        match = self._take(ext, follow=True)
        self._asked_for(match.match_id)
        return match

    def polled(self, ext: ExternalFixtureData) -> ManagedMatch | None:
        """The feed answered a poll with `ext`: updates its match. None when the list has none: a follow dropped while
        the feed was being asked does not come back (it would come back on the shared list)."""
        return self._take(ext) if self._tracked(ext)[0] is not None else None

    def _opened(self, match_id: str) -> ManagedMatch | None:
        """The match in full; a packed one stays unpacked from here on."""
        packed = self._packed.get(match_id)
        if packed is not None:
            self._matches[match_id] = packed.open()
            del self._packed[match_id]
        return self._matches.get(match_id)

    def _same_match(self, identity: frozenset[tuple[str, str]], kickoff: datetime | None) -> str | None:
        """The id of the feed match these team keys and this kick-off belong to (`same_match_keys`)."""
        if not identity:
            return None
        known = (*self._matches.values(), *self._packed.values())
        return next((m.match_id for m in known if same_match_keys(m.identity, m.kickoff, identity, kickoff)), None)

    def _asked_for(self, match_id: str) -> None:
        if match_id in self._follows:
            self._follows.move_to_end(match_id)

    def _add_follow(self, match_id: str) -> None:
        self._follows[match_id] = None
        unwatched = [i for i in self._follows if i != match_id and not self._is_watched(i)]
        for dropped in unwatched[: max(0, len(self._follows) - FOLLOWS_KEPT)]:
            del self._matches[dropped], self._follows[dropped]
            self._aliases = {k: v for k, v in self._aliases.items() if v != dropped}

    def _tracked(self, ext: ExternalFixtureData) -> tuple[ManagedMatch | None, bool]:
        """(the match `ext` is a version of, whether `ext` may update it), pointing `ext.match_id` at it.
        A fixture of a match already known from another feed (`same_match_keys`) updates it only when its feed is
        more detailed (ESPN coming back for a match known from a score-only feed): the match then switches feed
        and keeps its id, so subscribers and its ribbon carry over. A less detailed feed takes a match over only
        while it is live and its own feed has stopped updating it."""
        alias = self._aliases.get((ext.provider, ext.provider_match_id))
        if alias is not None and (alias in self._matches or alias in self._packed):
            ext.match_id = alias
        existing = self._opened(ext.match_id)
        if existing is not None and existing.mode == "external" and existing.provider != ext.provider:
            richer = self._capabilities(ext.provider).full_detail >= self._capabilities(existing.provider).full_detail
            stale = existing.status == "live" and time.monotonic() - existing.fed_at >= POLLER_OWNS_LIVE_MATCH_SECONDS
            return existing, richer or stale
        if existing is not None or not ext.identity:
            return existing, True
        twin_id = self._same_match(ext.identity, ext.kickoff)
        twin = self._opened(twin_id) if twin_id is not None else None
        if twin is None:
            return None, True
        if self._capabilities(ext.provider).full_detail and not self._capabilities(twin.provider).full_detail:
            self._aliases[(ext.provider, ext.provider_match_id)] = twin.match_id
            ext.match_id = twin.match_id
            return twin, True
        return twin, False

    def _take(self, ext: ExternalFixtureData, from_sync: bool = False, follow: bool = False) -> ManagedMatch:
        """Add `ext`'s match (as a follow when `follow`), or update it from `ext`; returns the match (unchanged when
        `ext` is ignored). From one feed, a match never goes back: an earlier status, or an earlier minute of the same
        status and length, is an older answer and is ignored (it only moves back when extra time starts, as the clock
        is re-read for 120 minutes). But a finished match takes a result whatever the minute (another score, a shoot-out's
        winner, the real minutes of goals): a correction, from an answer whose clock ends earlier. And a match called off while it was played is paused (`_stopped`): it goes on
        when the feed has it in play again, or starts over when the feed has it at an earlier minute or still to play.
        A fixture from another feed is decided by `_tracked`."""
        existing, may_update = self._tracked(ext)
        if existing is not None and not may_update:
            return existing
        if ext.called_off and existing is not None and existing.status in ("live", "paused"):
            ext = _stopped(ext, existing)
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
                if existing.status == "paused":  # called off, and now played again from the start
                    again = replace(ext, identity=ext.identity or existing.identity)
                    self._matches[ext.match_id] = managed_from_external(again, self._capabilities(ext.provider))
                    return self._matches[ext.match_id]
                existing.mark_fed()  # its feed answers (halftime "HT" reads as 0'): not stale
                if ext.status != "ft":
                    return existing
                if not ext.events_known:
                    corrected = _with_result(existing, ext.state, ext.events, ext.shootout_winner)
                    if corrected != existing:
                        self._matches[ext.match_id] = corrected
                    return self._matches[ext.match_id]
                now = existing.state_at(existing.current_minute)
                if (ext.state.home_goals, ext.state.away_goals) == (now.home_goals, now.away_goals):
                    return existing
        match = managed_from_external(ext, self._capabilities(ext.provider), existing)
        if match == existing:  # nothing new (a finished match at every sync): keep what was computed for it
            existing.mark_fed()
            return existing
        self._matches[ext.match_id] = match
        if existing is None and follow:
            self._add_follow(match.match_id)
        return match
