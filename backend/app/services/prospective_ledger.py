"""Prospective evaluation ledger: pre-match predictions are logged BEFORE kick-off and scored after full time.

A backtest can only ever approximate "the model did not see the future": the future already exists on disk and can
leak in through a cache, a tuned hyperparameter or a mis-dated row. Here it cannot: a prediction is stored only
while `now < kickoff` (checked again by the database layer and once more when scoring), rows are append-only, and a
result is attached the first time the fixture is seen finished. The scorecard therefore measures genuine
forward-in-time accuracy of exactly what the app shows at 0'.

Sweep: every `prospective_ledger_interval_seconds`, read the ESPN scoreboards of every supported competition for
yesterday / today / tomorrow (UTC); log a prediction for each fixture not yet kicked off (deduplicated: a new row
only when the prediction changes) and the 90' result of each finished one.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.config import get_settings
from app.engine.competitions import ESPN_SYNC_COMPETITIONS
from app.engine.fitted_params import get_fitted_params
from app.engine.trajectory import TrajectoryEngine
from app.schemas.match_schema import TeamSeasonStatsInput
from app.services.db_service import db_service
from app.services.live_feed.espn import ESPN_SITE_PATH, espn_get, fetch_league_standings_priors
from app.services.prematch_prior import PreMatchPrior, PriorEstimate, TeamRef, fallback_lambdas, prematch_prior

# ESPN soccer status names of a finished match. After extra time / penalties the reported score includes extra
# time, so the 90' score is only usable when per-period linescores are present.
FINAL_REGULATION_STATUSES = frozenset({"STATUS_FULL_TIME", "STATUS_FINAL"})
FINAL_AFTER_EXTRA_TIME_STATUSES = frozenset({"STATUS_FINAL_AET", "STATUS_FINAL_PEN"})
SWEEP_DAY_OFFSETS = (-1, 0, 1)
_MAX_CONCURRENT_REQUESTS = 4


@dataclass(frozen=True)
class ScoreboardFixture:
    event_id: str
    league_slug: str
    kickoff_utc: datetime
    state: str  # ESPN 'pre' / 'in' / 'post'
    status_name: str
    neutral_site: bool | None
    home_id: str
    away_id: str
    home_name: str
    away_name: str
    home_alt_name: str | None
    away_alt_name: str | None
    home_score: int | None
    away_score: int | None
    home_linescores: tuple[int, ...]
    away_linescores: tuple[int, ...]


def parse_espn_kickoff(raw: Any) -> datetime | None:
    """ESPN ISO timestamp ('2024-06-14T19:00Z') -> aware UTC datetime, or None."""
    txt = str(raw or "").strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(UTC) if dt.tzinfo is not None else None


def _int_or_none(raw: Any) -> int | None:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _linescores(competitor: dict[str, Any]) -> tuple[int, ...]:
    out: list[int] = []
    for ls in competitor.get("linescores") or []:
        v = _int_or_none((ls or {}).get("value") if isinstance(ls, dict) else ls)
        if v is None:
            return ()
        out.append(v)
    return tuple(out)


def parse_scoreboard_events(league_slug: str, payload: dict[str, Any]) -> list[ScoreboardFixture]:
    """Every fixture on an ESPN scoreboard payload with a parseable kick-off time and two competitors."""
    out: list[ScoreboardFixture] = []
    for event in payload.get("events") or []:
        eid = str(event.get("id") or "")
        comp = (event.get("competitions") or [{}])[0]
        competitors = comp.get("competitors") or []
        kickoff = parse_espn_kickoff(comp.get("date") or event.get("date"))
        if not eid or kickoff is None or len(competitors) < 2:
            continue
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])
        h_tm, a_tm = home.get("team") or {}, away.get("team") or {}
        status_type = (comp.get("status") or event.get("status") or {}).get("type") or {}
        neutral = comp.get("neutralSite")
        out.append(
            ScoreboardFixture(
                event_id=eid,
                league_slug=league_slug,
                kickoff_utc=kickoff,
                state=str(status_type.get("state") or "pre").lower(),
                status_name=str(status_type.get("name") or ""),
                neutral_site=neutral if isinstance(neutral, bool) else None,
                home_id=str(h_tm.get("id") or ""),
                away_id=str(a_tm.get("id") or ""),
                home_name=str(h_tm.get("shortDisplayName") or h_tm.get("displayName") or ""),
                away_name=str(a_tm.get("shortDisplayName") or a_tm.get("displayName") or ""),
                home_alt_name=h_tm.get("displayName"),
                away_alt_name=a_tm.get("displayName"),
                home_score=_int_or_none(home.get("score")),
                away_score=_int_or_none(away.get("score")),
                home_linescores=_linescores(home),
                away_linescores=_linescores(away),
            )
        )
    return out


def regulation_result(fx: ScoreboardFixture) -> tuple[int, int, int] | None:
    """(home goals, away goals, outcome) after 90' for a finished fixture; None if not final or not determinable.

    outcome: 0 home win, 1 draw, 2 away win. Postponed / abandoned / cancelled fixtures are never final.
    """
    if fx.state != "post":
        return None
    if fx.status_name in FINAL_REGULATION_STATUSES:
        hg, ag = fx.home_score, fx.away_score
    elif fx.status_name in FINAL_AFTER_EXTRA_TIME_STATUSES:
        # the score includes extra time; two-legged ties go to extra time on aggregate, so a draw cannot be assumed
        if len(fx.home_linescores) < 2 or len(fx.away_linescores) < 2:
            return None
        hg, ag = sum(fx.home_linescores[:2]), sum(fx.away_linescores[:2])
    else:
        return None
    if hg is None or ag is None:
        return None
    return hg, ag, (0 if hg > ag else (1 if hg == ag else 2))


def prematch_probabilities(lambda_home: float, lambda_away: float) -> tuple[float, float, float]:
    """The 0' (home, draw, away) probabilities the app shows for these pre-match goal rates."""
    q = TrajectoryEngine(lambda_home_pre=lambda_home, lambda_away_pre=lambda_away).query(
        minute=0.0, home_goals=0, away_goals=0, home_reds=0, away_reds=0, use_live_stats=False
    )
    pr = q.probabilities
    return float(pr.home_win), float(pr.draw), float(pr.away_win)


async def resolve_fixture_prior(
    prior: PreMatchPrior, fx: ScoreboardFixture, standings: dict[str, TeamSeasonStatsInput] | None = None
) -> PriorEstimate:
    """The pre-match prior of a scheduled scoreboard fixture."""
    return await prior.resolve(
        fx.league_slug,
        TeamRef(fx.home_name, fx.home_alt_name, fx.home_id),
        TeamRef(fx.away_name, fx.away_alt_name, fx.away_id),
        fx.kickoff_utc.date().isoformat(),
        neutral=fx.neutral_site,
        standings=standings,
    )


def build_prediction_row(fx: ScoreboardFixture, now: datetime, prior: PriorEstimate) -> dict[str, Any] | None:
    """The ledger row for a fixture that has NOT kicked off yet at `now`; None otherwise."""
    if fx.state != "pre" or now >= fx.kickoff_utc:
        return None
    lam_h, lam_a, source = prior.lambda_home, prior.lambda_away, prior.source
    p_h, p_d, p_a = prematch_probabilities(lam_h, lam_a)
    b_h, b_d, b_a = prematch_probabilities(*fallback_lambdas(fx.league_slug))
    return {
        "event_id": fx.event_id,
        "league_slug": fx.league_slug,
        "home_team": fx.home_name[:80],
        "away_team": fx.away_name[:80],
        "kickoff_utc": fx.kickoff_utc,
        "predicted_at": now,
        "lambda_home": float(lam_h),
        "lambda_away": float(lam_a),
        "p_home": round(p_h, 6),
        "p_draw": round(p_d, 6),
        "p_away": round(p_a, 6),
        "base_p_home": round(b_h, 6),
        "base_p_draw": round(b_d, 6),
        "base_p_away": round(b_a, 6),
        "prior_source": source,
        "model_version": get_fitted_params().schema_version[:16],
    }


def build_result_row(fx: ScoreboardFixture, now: datetime) -> dict[str, Any] | None:
    res = regulation_result(fx)
    if res is None:
        return None
    hg, ag, outcome = res
    return {
        "event_id": fx.event_id,
        "kickoff_utc": fx.kickoff_utc,
        "recorded_at": now,
        "status_name": fx.status_name[:32],
        "home_goals_90": hg,
        "away_goals_90": ag,
        "outcome": outcome,
    }


# --------------------------------------------------------------------------------------------------- scoring


def _brier(p: tuple[float, float, float], o: int) -> float:
    return sum((p[k] - (1.0 if k == o else 0.0)) ** 2 for k in range(3))


def _log_loss(p: tuple[float, float, float], o: int) -> float:
    return -math.log(max(p[o], 1e-12))


def _rps(p: tuple[float, float, float], o: int) -> float:
    y = [1.0 if k == o else 0.0 for k in range(3)]
    return 0.5 * ((p[0] - y[0]) ** 2 + (p[0] + p[1] - y[0] - y[1]) ** 2)


def _mean_se(xs: list[float]) -> tuple[float, float]:
    n = len(xs)
    m = sum(xs) / n
    if n < 2:
        return m, float("nan")
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m, math.sqrt(var / n)


def score_prospective_pairs(pairs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """1X2 Brier / log-loss / RPS of the logged predictions vs the league-average baseline logged with them."""
    rows = [p for p in pairs if p["predicted_at"] < p["kickoff_utc"]]  # defence in depth
    if not rows:
        return {"n_matches": 0}

    def _metrics(sub: list[dict[str, Any]]) -> dict[str, Any]:
        b_m = [_brier(r["probs"], r["outcome"]) for r in sub]
        b_b = [_brier(r["base_probs"], r["outcome"]) for r in sub]
        gain_mean, gain_se = _mean_se([bb - bm for bb, bm in zip(b_b, b_m, strict=True)])
        return {
            "n_matches": len(sub),
            "brier": round(sum(b_m) / len(sub), 4),
            "log_loss": round(sum(_log_loss(r["probs"], r["outcome"]) for r in sub) / len(sub), 4),
            "rps": round(sum(_rps(r["probs"], r["outcome"]) for r in sub) / len(sub), 4),
            "baseline_brier": round(sum(b_b) / len(sub), 4),
            "baseline_log_loss": round(sum(_log_loss(r["base_probs"], r["outcome"]) for r in sub) / len(sub), 4),
            "brier_gain_vs_baseline": round(gain_mean, 4),
            "brier_gain_se": round(gain_se, 4) if math.isfinite(gain_se) else None,
        }

    out = _metrics(rows)
    by_source: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_source.setdefault(str(r["prior_source"]), []).append(r)
    out["by_prior_source"] = {k: _metrics(v) for k, v in sorted(by_source.items())}
    out["first_kickoff_utc"] = min(r["kickoff_utc"] for r in rows).isoformat()
    out["last_kickoff_utc"] = max(r["kickoff_utc"] for r in rows).isoformat()
    out["model_versions"] = sorted({str(r["model_version"]) for r in rows})
    return out


# --------------------------------------------------------------------------------------------------- sweep


class ProspectiveLedger:
    """Background sweeper that keeps the ledger filled; safe to run with the network or database unavailable."""

    def __init__(self, prior: PreMatchPrior | None = None) -> None:
        self.prior = prior  # None = the process-wide prior
        self._task: asyncio.Task[None] | None = None
        self.last_sweep_utc: datetime | None = None
        self.last_sweep_counts: dict[str, int] = {}

    async def _fetch_scoreboard(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore, slug: str, day: str
    ) -> list[ScoreboardFixture]:
        async with sem:
            try:
                resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard", params={"dates": day})
                if resp.status_code != 200:
                    return []
                return parse_scoreboard_events(slug, resp.json())
            except Exception:
                return []

    async def sweep_once(
        self,
        client: httpx.AsyncClient | None = None,
        now: datetime | None = None,
        slugs: list[str] | None = None,
    ) -> dict[str, int]:
        slugs = slugs or [c.slug for c in ESPN_SYNC_COMPETITIONS]
        own_client = client is None
        client = client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
        counts = {"fixtures": 0, "predictions_added": 0, "results_added": 0}
        try:
            prior = self.prior or prematch_prior()
            await prior.warm(slugs)
            ref = now or datetime.now(UTC)
            days = [(ref + timedelta(days=k)).strftime("%Y%m%d") for k in SWEEP_DAY_OFFSETS]
            sem = asyncio.Semaphore(_MAX_CONCURRENT_REQUESTS)
            batches = await asyncio.gather(*(self._fetch_scoreboard(client, sem, s, d) for s in slugs for d in days))
            fixtures = {fx.event_id: fx for batch in batches for fx in batch}
            counts["fixtures"] = len(fixtures)
            standings_by_slug: dict[str, dict[str, TeamSeasonStatsInput]] = {}
            for fx in fixtures.values():
                t_now = now or datetime.now(UTC)  # re-read the clock per fixture: the kick-off check must be current
                if fx.state == "pre" and t_now < fx.kickoff_utc:
                    if fx.league_slug not in standings_by_slug:
                        standings_by_slug[fx.league_slug] = await fetch_league_standings_priors(client, fx.league_slug)
                    estimate = await resolve_fixture_prior(prior, fx, standings_by_slug[fx.league_slug])
                    t_now = now or datetime.now(UTC)
                    row = build_prediction_row(fx, t_now, estimate)
                    if row is not None and await db_service.add_prospective_prediction(row):
                        counts["predictions_added"] += 1
                else:
                    res_row = build_result_row(fx, t_now)
                    if res_row is not None and await db_service.record_prospective_result(res_row):
                        counts["results_added"] += 1
        finally:
            if own_client:
                await client.aclose()
        self.last_sweep_utc = now or datetime.now(UTC)
        self.last_sweep_counts = counts
        return counts

    async def _loop(self) -> None:
        settings = get_settings()
        await asyncio.sleep(settings.prospective_ledger_initial_delay_seconds)
        while True:
            try:
                await self.sweep_once()
            except Exception:
                pass
            await asyncio.sleep(settings.prospective_ledger_interval_seconds)

    def start(self) -> None:
        if get_settings().enable_prospective_ledger and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


prospective_ledger = ProspectiveLedger()
