"""Report-only holdouts of the shipped in-play model (plan 07, items 4a and 5). Nothing here chooses a setting.

Everything is scored on the 1X2 at 90' (stoppage included), as log-loss with a standard error clustered by match (a
match gives several correlated checkpoints) and multiclass Brier:

1. `by_input_profile`: the fit's StatsBomb holdout at the README's checkpoints (0'-75') with what each feed gives the
   model: full StatsBomb data; the same without the five momentum inputs; ESPN-like (the fields the ESPN path fills:
   shots, shots on target, corners, possession); score, clock and red cards only (football-data.org, API-Football).
2. `late_checkpoints`: the same holdout at 80', 85', 88' and 90'+1 .. 90'+5 (each only for the matches still being
   played then), with the stoppage known at that moment (`match_timeline.expected_stoppage`), never the one played.
3. `report_holdouts.club_statsbomb`: StatsBomb club matches no setting was fitted or tuned on: Indian Super League
   2021/22 (the full season), La Liga 2016/17-2020/21 (Barcelona's matches), Ligue 1 2021/22-2022/23 (PSG's) and
   MLS 2023. Not a representative sample: broken down by competition.
4. `report_holdouts.feed_replay`: finished matches from August 2024 to June 2026 of the competitions the app follows,
   from ESPN's monthly scoreboards (goal and red-card minutes, stoppage included), replayed with score, clock and red
   cards only (the score-only path) and the prior the app serves (`PreMatchPrior.resolve`: results before kick-off
   only). Against the same model with league-average rates, the prospective ledger's baseline.

Run from backend/:
    .venv/Scripts/python scripts/holdout_report.py --collect   # ESPN scoreboards into .espn_replay_cache/ (once)
    .venv/Scripts/python scripts/holdout_report.py [--write]   # --write: into calibrated_params.json + its copy
The fit (`fit_and_backtest.py`) calls `run(write=True)` once it has written its parameters. Without the ESPN cache
the feed replay is left out.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import shutil
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import fit_and_backtest as fb  # noqa: E402

from app.engine import inplay_model as im  # noqa: E402
from app.engine.bayesian_live_stats import live_evidence  # noqa: E402
from app.engine.club_ratings import SeasonFallbackConfig  # noqa: E402
from app.engine.competitions import ESPN_SYNC_COMPETITIONS, is_national_team_competition  # noqa: E402
from app.engine.fitted_params import FittedParams, reload_fitted_params  # noqa: E402
from app.engine.international_ratings import (  # noqa: E402
    InternationalPriorConfig,
    InternationalRatingsIndex,
    parse_international_results_csv,
)
from app.engine.match_timeline import MatchTimeline, expected_stoppage, parse_statsbomb_events  # noqa: E402
from app.schemas.match_schema import LiveTacticalStats, MatchEvent  # noqa: E402
from app.services.live_feed.espn import ESPN_SITE_PATH, _event_clock, espn_get  # noqa: E402
from app.services.prematch_prior import (  # noqa: E402
    PreMatchPrior,
    TeamRef,
    build_club_ratings_index,
    build_international_ratings_index,
    fallback_lambdas,
)
from app.services.prospective_ledger import parse_scoreboard_events, regulation_result  # noqa: E402

HEADLINE_CHECKPOINTS: tuple[float, ...] = (0, 15, 30, 45, 60, 75)
LATE_CHECKPOINTS: tuple[float, ...] = (80, 85, 88)
STOPPAGE_PLAYED: tuple[int, ...] = (1, 2, 3, 4, 5)
STOPPAGE_CHECKPOINTS: tuple[float, ...] = tuple(90.0 + k for k in STOPPAGE_PLAYED)
REPLAY_CHECKPOINTS: tuple[float, ...] = (*HEADLINE_CHECKPOINTS, *LATE_CHECKPOINTS, 90)

PROFILES: dict[str, str] = {
    "full": "Full StatsBomb data (what the README's headline uses)",
    "full_no_momentum": "Full StatsBomb data without the five momentum inputs",
    "counts": "ESPN-like: shots, shots on target, corners and possession",
    "score_only": "Score, clock and red cards only (football-data.org, API-Football)",
}
APP_PATHS = {"statsbomb replays": "full", "espn": "counts", "football-data.org / api-football": "score_only"}
# what the ESPN path fills (`espn.py`, summary and scoreboard): the rest stays as ESPN leaves it
FEED_STAT_FIELDS = (
    "home_shots", "away_shots", "home_sot", "away_sot",
    "home_possession", "away_possession", "home_corners", "away_corners",
)

CLUB_HOLDOUT: tuple[tuple[int, int, str], ...] = (
    (1238, 108, "Indian Super League 2021/22"),
    (11, 2, "La Liga 2016/17 (Barcelona)"),
    (11, 1, "La Liga 2017/18 (Barcelona)"),
    (11, 4, "La Liga 2018/19 (Barcelona)"),
    (11, 42, "La Liga 2019/20 (Barcelona)"),
    (11, 90, "La Liga 2020/21 (Barcelona)"),
    (7, 108, "Ligue 1 2021/22 (PSG)"),
    (7, 235, "Ligue 1 2022/23 (PSG)"),
    (44, 107, "MLS 2023"),
)
CLUB_HOLDOUT_SPLIT = "report_club"

REPLAY_CACHE = BACKEND / ".espn_replay_cache"
REPLAY_FIRST_MONTH = (2024, 8)
REPLAY_LAST_MONTH = (2026, 6)
FRONTEND_PARAMS = BACKEND.parent / "frontend" / "src" / "lib" / "offline" / "calibrated_params.json"
_CHUNK = 20_000


# ----------------------------------------------------------------------------------------------- matches and rows


@dataclass(frozen=True)
class ReplayMatch:
    """A finished match to replay: its prior, the 90' result, its events on the match clock and, when known, how
    much second-half stoppage was played (a 90' + k checkpoint exists only for a match still being played then)."""

    key: str
    group: str
    prior: tuple[float, float]
    prior_source: str
    result: tuple[int, int]
    timeline: MatchTimeline
    stoppage_played: float | None = None
    baseline_prior: tuple[float, float] | None = None


def checkpoint_label(minute: float) -> str:
    return f"90+{round(minute - 90)}" if minute > 90.0 else f"{minute:g}"


def checkpoints_for(m: ReplayMatch, minutes: Sequence[float]) -> list[float]:
    """The `minutes` at which `m` was still being played: regulation time always, 90' + k only when more than k
    minutes of second-half stoppage were played (the app knows then that the match is still going; how long it
    will go on it does not)."""
    return [
        float(c)
        for c in minutes
        if c <= 90.0 or (m.stoppage_played is not None and m.stoppage_played > c - 90.0)
    ]


def feed_stats(stats: LiveTacticalStats) -> LiveTacticalStats:
    """`stats` as the ESPN path would have them: only the counts and possession it fills."""
    return LiveTacticalStats(**{f: getattr(stats, f) for f in FEED_STAT_FIELDS})


def outcome_of(result: tuple[int, int]) -> int:
    return 0 if result[0] > result[1] else (1 if result[0] == result[1] else 2)


def build_rows(matches: Iterable[ReplayMatch], minutes: Sequence[float], *, counts: bool = True) -> dict[str, np.ndarray]:
    """One row per (match, checkpoint): the state and every profile's inputs, as the app computes them
    (`fit_and_backtest.checkpoint_row`, `live_evidence`), and the stoppage known at that minute."""
    recs: list[dict[str, Any]] = []
    for m in matches:
        tc = outcome_of(m.result)
        for c in checkpoints_for(m, minutes):
            r = fb.checkpoint_row(m.timeline, c)
            rec = {
                **r,
                "key": m.key,
                "group": m.group,
                "lh0": m.prior[0],
                "la0": m.prior[1],
                "bh0": (m.baseline_prior or m.prior)[0],
                "ba0": (m.baseline_prior or m.prior)[1],
                "tc": tc,
                "added": float(expected_stoppage(c, 90)),
            }
            if counts:
                ev = live_evidence(feed_stats(m.timeline.live_stats_at(c)))
                rec.update(
                    c_live=ev is not None,
                    c_xg_h=ev.xg_home if ev is not None else 0.0,
                    c_xg_a=ev.xg_away if ev is not None else 0.0,
                    c_poss=ev.possession_home if ev is not None else 50.0,
                    c_mom=list(ev.momentum_diffs) if ev is not None else [0.0] * len(r["mom_d"]),
                )
            recs.append(rec)
    if not recs:
        return {}
    ints = {"gh", "ga", "rh", "ra", "tc"}
    bools = {"live", "c_live"}
    objs = {"key", "group"}
    out: dict[str, np.ndarray] = {}
    for k in recs[0]:
        dt: Any = np.int64 if k in ints else (bool if k in bools else (object if k in objs else np.float64))
        out[k] = np.array([rec[k] for rec in recs], dtype=dt)
    return out


def _evidence(rows: dict[str, np.ndarray], profile: str, sl: slice) -> im.LiveEvidence | None:
    if profile == "score_only":
        return None
    if profile == "counts":
        return im.LiveEvidence(
            rows["c_xg_h"][sl], rows["c_xg_a"][sl], rows["c_poss"][sl], rows["c_mom"][sl], rows["c_live"][sl]
        )
    mom = rows["mom_d"][sl] if profile == "full" else np.zeros_like(rows["mom_d"][sl])
    return im.LiveEvidence(rows["h_xg"][sl], rows["a_xg"][sl], rows["poss_h"][sl], mom, rows["live"][sl])


def outcome_probs(
    p: im.InPlayParams, rows: dict[str, np.ndarray], profile: str, *, baseline_prior: bool = False
) -> np.ndarray:
    """(rows, 3) home / draw / away at 90' from the served in-play model with `profile`'s inputs."""
    n = len(rows["minute"])
    out = np.empty((n, 3), dtype=np.float64)
    lh, la = (rows["bh0"], rows["ba0"]) if baseline_prior else (rows["lh0"], rows["la0"])
    for start in range(0, n, _CHUNK):
        sl = slice(start, min(n, start + _CHUNK))
        _, mats = im.batch(
            p, lh[sl], la[sl], rows["minute"][sl], rows["gh"][sl], rows["ga"][sl], rows["rh"][sl], rows["ra"][sl],
            added_time=rows["added"][sl], live=_evidence(rows, profile, sl),
        )
        out[sl] = im.outcome_probs(mats)
    return out


# ----------------------------------------------------------------------------------------------- metrics


def log_losses(probs: np.ndarray, tc: np.ndarray) -> np.ndarray:
    return -np.log(np.maximum(1e-6, probs[np.arange(len(tc)), tc]))


def briers(probs: np.ndarray, tc: np.ndarray) -> np.ndarray:
    return ((probs - np.eye(3)[tc]) ** 2).sum(axis=1)


def clustered_mean(values: np.ndarray, keys: np.ndarray) -> tuple[float, float]:
    """Mean of `values` and its standard error clustered by `keys` (CR1: G / (G - 1) on the cluster sums)."""
    n = len(values)
    mean = float(np.mean(values))
    sums: dict[Any, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for v, k in zip(values, keys, strict=True):
        sums[k][0] += float(v)
        sums[k][1] += 1.0
    g = len(sums)
    if g < 2:
        return mean, float("nan")
    resid = np.array([s - mean * c for s, c in sums.values()])
    return mean, float(math.sqrt(g / (g - 1) * float(np.sum(resid**2))) / n)


def _r(x: float, nd: int = 4) -> float | None:
    return round(x, nd) if math.isfinite(x) else None


CONFIDENT = 0.99  # a prediction this sure of one outcome shows the result as all but settled


def summary(
    rows: dict[str, np.ndarray], probs: np.ndarray, sel: np.ndarray, *, confident: bool = False
) -> dict[str, Any]:
    """Log-loss (clustered SE) and Brier of the selected predictions; with `confident`, also how many gave one
    outcome at least 99% and how many of those were wrong (item 1: a result shown as settled too early)."""
    ll = log_losses(probs[sel], rows["tc"][sel])
    mean, se = clustered_mean(ll, rows["key"][sel])
    out = {
        "n_matches": len(set(rows["key"][sel].tolist())),
        "n_predictions": int(sel.sum()),
        "log_loss": _r(mean),
        "log_loss_se": _r(se),
        "brier": _r(float(np.mean(briers(probs[sel], rows["tc"][sel])))),
    }
    if confident:
        sure = probs[sel].max(axis=1) >= CONFIDENT
        wrong = probs[sel].argmax(axis=1) != rows["tc"][sel]
        out["n_at_least_99pct"] = int(sure.sum())
        out["n_at_least_99pct_wrong"] = int((sure & wrong).sum())
    return out


def paired(rows: dict[str, np.ndarray], probs_a: np.ndarray, probs_b: np.ndarray, sel: np.ndarray) -> dict[str, Any]:
    """Log-loss of a minus log-loss of b on the same predictions (positive: a is worse), clustered by match."""
    d = log_losses(probs_a[sel], rows["tc"][sel]) - log_losses(probs_b[sel], rows["tc"][sel])
    mean, se = clustered_mean(d, rows["key"][sel])
    return {"diff": _r(mean), "se": _r(se)}


def _at(rows: dict[str, np.ndarray], minutes: Sequence[float]) -> np.ndarray:
    return np.isin(rows["minute"], np.asarray(minutes, dtype=np.float64))


# ----------------------------------------------------------------------------------------------- StatsBomb holdouts


def _extract(meta: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        res = fb.extract_compact_match(client, meta)
        sn = res["snapshot"]
        if sn["timeline"].regulation_minutes != 90:
            # extra time was played, so the timeline is on the 120-minute clock (second-half stoppage folded into
            # 90', extra time after it). During that stoppage the app knows nothing of extra time: rebuild regulation
            # time on the 90-minute clock, as the app has it then (minutes before 90' are the same either way)
            evs = [e for e in fb.read_cached_json(client, f"events/{meta['match_id']}.json") if int(e.get("period", 1)) in (1, 2)]
            sn["timeline"] = parse_statsbomb_events(evs, sn["h_team"], sn["a_team"], f"sb-{meta['match_id']}").timeline()
    sn.setdefault("p2_extra", res["p2_extra"])
    sn["label"] = meta["_comp_label"]
    return sn


def statsbomb_snapshots(seasons: Sequence[tuple[int, int, str, str]], workers: int = 6) -> list[dict[str, Any]]:
    """The fit's match snapshots of `seasons` (cid, sid, label, split), from the local StatsBomb cache (missing event
    files are downloaded, as the fit does)."""
    metas: list[dict[str, Any]] = []
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for cid, sid, label, split in seasons:
            for m in fb.read_cached_json(client, f"matches/{cid}/{sid}.json"):
                m["_comp_id"], m["_season_id"], m["_comp_label"], m["_split"] = cid, sid, label, split
                metas.append(m)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_extract, metas, chunksize=4))


def statsbomb_matches(snaps: list[dict[str, Any]], fp: FittedParams) -> list[ReplayMatch]:
    """Replay matches with the fit's leak-free priors (`fit_and_backtest.snapshot_prior`)."""
    intl_index = InternationalRatingsIndex(
        parse_international_results_csv(fb.INTL_RESULTS_CACHE.read_text(encoding="utf-8")),
        config=InternationalPriorConfig.from_fitted(fp.international_prior),
    )
    sb_club_priors = json.loads(fb.SB_CLUB_PRIORS_OUT.read_text(encoding="utf-8"))["priors"]
    fb_cfg = SeasonFallbackConfig.from_fitted(fp.club_prior.season_fallback)
    by_comp: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for sn in snaps:
        by_comp[(sn["cid"], sn["sid"])].append(sn)
    out: list[ReplayMatch] = []
    for sn in snaps:
        pr, src = fb.snapshot_prior(
            sn,
            intl_index=intl_index,
            sb_club_priors=sb_club_priors,
            season_snaps=by_comp[(sn["cid"], sn["sid"])],
            fb_cfg=fb_cfg,
        )
        out.append(
            ReplayMatch(
                key=f"sb-{sn['mid']}",
                group=str(sn.get("label") or f"{sn['cid']}/{sn['sid']}"),
                prior=(float(pr[0]), float(pr[1])),
                prior_source=src,
                result=(int(sn["ft_h"]), int(sn["ft_a"])),
                timeline=sn["timeline"],
                stoppage_played=float(sn["p2_extra"]),
            )
        )
    return out


def holdout_blocks(p: im.InPlayParams, matches: list[ReplayMatch]) -> dict[str, Any]:
    """`by_input_profile` (0'-75') and `late_checkpoints` of the fit's holdout."""
    rows = build_rows(matches, (*HEADLINE_CHECKPOINTS, *LATE_CHECKPOINTS, *STOPPAGE_CHECKPOINTS))
    probs = {pr: outcome_probs(p, rows, pr) for pr in PROFILES}
    head = _at(rows, HEADLINE_CHECKPOINTS)
    by_profile: dict[str, Any] = {}
    for pr, label in PROFILES.items():
        by_profile[pr] = {"label": label, **summary(rows, probs[pr], head)}
        if pr != "full":
            by_profile[pr]["vs_full"] = paired(rows, probs[pr], probs["full"], head)
    late = []
    for c in (*LATE_CHECKPOINTS, *STOPPAGE_CHECKPOINTS):
        sel = _at(rows, (c,))
        if not sel.any():
            continue
        late.append(
            {
                "minute": checkpoint_label(c),
                **{pr: summary(rows, probs[pr], sel, confident=True) for pr in ("full", "counts", "score_only")},
            }
        )
    return {
        "by_input_profile": {
            "about": "fit's StatsBomb holdout, checkpoints 0'-75' (the headline's), each feed's inputs; report only",
            "checkpoints": list(HEADLINE_CHECKPOINTS),
            "app_paths": APP_PATHS,
            "profiles": by_profile,
        },
        "late_checkpoints": {
            "about": (
                "fit's StatsBomb holdout after 75': 90'+k only for matches still being played then, with the "
                "stoppage known at that moment (expected_stoppage); report only"
            ),
            "by_minute": late,
        },
    }


def club_block(p: im.InPlayParams, matches: list[ReplayMatch]) -> dict[str, Any]:
    rows = build_rows(matches, (*HEADLINE_CHECKPOINTS, *LATE_CHECKPOINTS, *STOPPAGE_CHECKPOINTS))
    probs = {pr: outcome_probs(p, rows, pr) for pr in ("full", "counts", "score_only")}
    head = _at(rows, HEADLINE_CHECKPOINTS)
    late = _at(rows, (*LATE_CHECKPOINTS, *STOPPAGE_CHECKPOINTS))
    by_comp = {}
    for g in dict.fromkeys(rows["group"].tolist()):
        sel = head & (rows["group"] == g)
        by_comp[g] = summary(rows, probs["full"], sel)
    return {
        "about": (
            "StatsBomb club matches no setting was fitted or tuned on (ISL 2021/22, Barcelona 2016-21, PSG 2021-23, "
            "MLS 2023); not representative; report only"
        ),
        "prior_sources": dict(Counter(m.prior_source for m in matches)),
        "checkpoints_0_75": {
            pr: {**summary(rows, probs[pr], head), **({"vs_full": paired(rows, probs[pr], probs["full"], head)} if pr != "full" else {})}
            for pr in probs
        },
        "checkpoints_80_on": {pr: summary(rows, probs[pr], late) for pr in probs},
        "by_competition_0_75_full": by_comp,
    }


# ----------------------------------------------------------------------------------------------- ESPN feed replay


def replay_months(first: tuple[int, int] = REPLAY_FIRST_MONTH, last: tuple[int, int] = REPLAY_LAST_MONTH) -> list[str]:
    out, (y, m) = [], first
    while (y, m) <= last:
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


async def collect(slugs: Sequence[str], months: Sequence[str], cache: Path = REPLAY_CACHE) -> Counter[str]:
    """Download each competition's ESPN scoreboard of each month (one request returns the whole month) into
    `cache`; files already there are kept."""
    sem = asyncio.Semaphore(4)

    async def one(client: httpx.AsyncClient, slug: str, ym: str) -> str:
        path = cache / slug / f"{ym}.json"
        if path.exists():
            return "cached"
        async with sem:
            try:
                resp = await espn_get(client, f"{ESPN_SITE_PATH}/{slug}/scoreboard", params={"dates": ym, "limit": 500})
            except httpx.HTTPError:
                return "unreachable"
        if resp.status_code != 200:
            return f"http_{resp.status_code}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.text, encoding="utf-8")
        return "downloaded"

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        return Counter(await asyncio.gather(*(one(client, s, ym) for s in slugs for ym in months)))


def regulation_events(event: dict[str, Any], home_id: str, away_id: str) -> list[MatchEvent] | None:
    """The goals and red cards of regulation time (stoppage included) in an ESPN scoreboard event's `details`,
    classified and timed as the app does for key events (`espn._event_clock`; own goals are listed under the team
    credited with them). None when the event has no `details`."""
    comp = (event.get("competitions") or [{}])[0]
    if "details" not in comp:
        return None
    out: list[MatchEvent] = []
    for i, d in enumerate(comp.get("details") or []):
        if d.get("shootout"):
            continue
        clock = str((d.get("clock") or {}).get("displayValue") or "")
        minute, added = _event_clock(clock)
        if not clock or minute > 90.0:
            continue  # extra time or a shoot-out: after the 90' result
        tid = str((d.get("team") or {}).get("id") or "")
        side = "home" if tid == home_id else ("away" if tid == away_id else None)
        if side is None:
            continue
        text = str((d.get("type") or {}).get("text") or "").lower()
        if bool(d.get("scoringPlay")) or (
            ("goal" in text or "penalty - scored" in text) and "miss" not in text and "saved" not in text
        ):
            kind = "goal"
        elif bool(d.get("redCard")) or "red card" in text or "second yellow" in text:
            kind = "red_card"
        else:
            continue
        out.append(MatchEvent(id=f"r{i}", minute=minute, added_minute=added, type=kind, team=side))  # type: ignore[arg-type]
    return out


@dataclass(frozen=True)
class ReplayFixture:
    event_id: str
    slug: str
    kickoff: date
    neutral: bool | None
    home: TeamRef
    away: TeamRef
    result: tuple[int, int]
    events: tuple[MatchEvent, ...]


def parse_replay_month(slug: str, payload: dict[str, Any]) -> tuple[list[ReplayFixture], Counter[str]]:
    """The finished matches of one month's scoreboard whose events give their 90' score exactly, and why the others
    were left out."""
    fixtures: list[ReplayFixture] = []
    skipped: Counter[str] = Counter()
    for event in payload.get("events") or []:
        parsed = parse_scoreboard_events(slug, {"events": [event]})
        if not parsed:
            skipped["unparsed"] += 1
            continue
        fx = parsed[0]
        res = regulation_result(fx)
        if res is None:
            skipped["not_finished_or_no_90_score"] += 1
            continue
        evs = regulation_events(event, fx.home_id, fx.away_id)
        if evs is None:
            skipped["no_details"] += 1
            continue
        goals = (
            sum(1 for e in evs if e.type == "goal" and e.team == "home"),
            sum(1 for e in evs if e.type == "goal" and e.team == "away"),
        )
        if goals != (res[0], res[1]):
            skipped["details_do_not_give_the_score"] += 1
            continue
        fixtures.append(
            ReplayFixture(
                event_id=fx.event_id,
                slug=slug,
                kickoff=fx.kickoff_utc.date(),
                neutral=fx.neutral_site,
                home=TeamRef(fx.home_name, fx.home_alt_name, fx.home_id),
                away=TeamRef(fx.away_name, fx.away_alt_name, fx.away_id),
                result=(res[0], res[1]),
                events=tuple(evs),
            )
        )
    return fixtures, skipped


def load_replay_fixtures(cache: Path = REPLAY_CACHE) -> tuple[list[ReplayFixture], Counter[str]]:
    fixtures: dict[str, ReplayFixture] = {}
    skipped: Counter[str] = Counter()
    months = set(replay_months())
    for path in sorted(cache.glob("*/*.json")):
        if path.stem not in months:
            continue
        got, why = parse_replay_month(path.parent.name, json.loads(path.read_text(encoding="utf-8")))
        skipped.update(why)
        for f in got:
            fixtures.setdefault(f.event_id, f)  # a fixture listed in two months (or competitions) counts once
    return sorted(fixtures.values(), key=lambda f: (f.kickoff, f.event_id)), skipped


def served_prior() -> PreMatchPrior:
    """The app's prior with the fit's cached results: club league and cup results, full internationals."""
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        results = fb.ensure_cached_football_data(client)
        cups = fb.ensure_openfootball_cups(client)
    club = build_club_ratings_index(results, cups)
    intl = build_international_ratings_index(fb.INTL_RESULTS_CACHE.read_text(encoding="utf-8"))
    return PreMatchPrior.with_indexes(club=club, intl=intl)


def replay_group(slug: str) -> str:
    if is_national_team_competition(slug):
        return "national teams"
    return "club cups" if slug.split(".")[0] in ("uefa", "conmebol", "afc", "concacaf", "fifa") else "club leagues"


async def replay_matches(fixtures: Sequence[ReplayFixture], prior: PreMatchPrior) -> list[ReplayMatch]:
    out = []
    for f in fixtures:
        est = await prior.resolve(f.slug, f.home, f.away, f.kickoff, neutral=f.neutral, completed=True)
        out.append(
            ReplayMatch(
                key=f"espn-{f.event_id}",
                group=replay_group(f.slug),
                prior=(float(est.lambdas[0]), float(est.lambdas[1])),
                prior_source=est.source,
                result=f.result,
                timeline=MatchTimeline.from_feed(list(f.events), regulation_minutes=90),
                baseline_prior=fallback_lambdas(f.slug),
            )
        )
    return out


def feed_replay_block(
    p: im.InPlayParams, matches: list[ReplayMatch], skipped: Counter[str], competitions: Counter[str]
) -> dict[str, Any]:
    rows = build_rows(matches, REPLAY_CHECKPOINTS, counts=False)
    model = outcome_probs(p, rows, "score_only")
    base = outcome_probs(p, rows, "score_only", baseline_prior=True)
    head = _at(rows, HEADLINE_CHECKPOINTS)

    def block(sel: np.ndarray, confident: bool = False) -> dict[str, Any]:
        return {
            **summary(rows, model, sel, confident=confident),
            "vs_league_average_prior": paired(rows, model, base, sel),
        }

    source = np.array([m.prior_source for m in matches for _ in checkpoints_for(m, REPLAY_CHECKPOINTS)], dtype=object)

    return {
        "about": (
            f"finished ESPN matches {REPLAY_FIRST_MONTH[0]}-{REPLAY_FIRST_MONTH[1]:02d} .. "
            f"{REPLAY_LAST_MONTH[0]}-{REPLAY_LAST_MONTH[1]:02d} of the followed competitions, replayed with score, "
            "clock and red cards only and the served prior (results before kick-off); vs_league_average_prior < 0: "
            "the prior helps; report only"
        ),
        "matches_by_competition": dict(sorted(competitions.items())),
        "skipped": dict(skipped),
        "prior_sources": dict(Counter(m.prior_source for m in matches)),
        "checkpoints_0_75": block(head),
        "by_minute": [{"minute": checkpoint_label(c), **block(_at(rows, (c,)), True)} for c in REPLAY_CHECKPOINTS],
        "by_group_0_75": {g: block(head & (rows["group"] == g)) for g in dict.fromkeys(rows["group"].tolist())},
        "by_prior_source_0_75": {s: block(head & (source == s)) for s in dict.fromkeys(source.tolist())},
    }


# ----------------------------------------------------------------------------------------------- run


def run(*, write: bool = False, workers: int = 6, replay: bool = True) -> dict[str, Any]:
    """Every block above for the parameters in `calibrated_params.json`; with `write`, stored in its
    `backtest_metrics` (and the frontend's copy)."""
    fp = reload_fitted_params()
    p = im.InPlayParams.from_fitted(fp)
    test_seasons = [s for s in fb.CORPUS_SEASONS if s[3] == "test_full"]
    print(f"Holdout report: {len(test_seasons)} holdout competitions, {len(CLUB_HOLDOUT)} club holdout seasons", flush=True)
    holdout = statsbomb_matches(statsbomb_snapshots(test_seasons, workers), fp)
    blocks = holdout_blocks(p, holdout)
    club_seasons = [(cid, sid, label, CLUB_HOLDOUT_SPLIT) for cid, sid, label in CLUB_HOLDOUT]
    club = statsbomb_matches(statsbomb_snapshots(club_seasons, workers), fp)
    report: dict[str, Any] = {"club_statsbomb": club_block(p, club)}
    if replay:
        fixtures, skipped = load_replay_fixtures()
        if fixtures:
            print(f"Feed replay: {len(fixtures)} matches; building the served prior...", flush=True)
            matches = asyncio.run(replay_matches(fixtures, served_prior()))
            report["feed_replay"] = feed_replay_block(p, matches, skipped, Counter(f.slug for f in fixtures))
        else:
            print(f"Feed replay: no ESPN scoreboards in {REPLAY_CACHE} (run with --collect): left out", flush=True)
    blocks["report_holdouts"] = report
    print(markdown(blocks))
    if write:
        store(blocks)
    return blocks


def store(blocks: dict[str, Any]) -> None:
    data = json.loads(fb.CALIBRATED_OUT.read_text(encoding="utf-8"))
    data["backtest_metrics"].update(blocks)
    FittedParams.model_validate(data)
    fb.CALIBRATED_OUT.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if FRONTEND_PARAMS.parent.exists():
        shutil.copyfile(fb.CALIBRATED_OUT, FRONTEND_PARAMS)
    reload_fitted_params()
    print(f"Wrote the report blocks to {fb.CALIBRATED_OUT.name} (and the offline engine's copy).")


def _ll(s: dict[str, Any]) -> str:
    se = s.get("log_loss_se")
    return f"{s['log_loss']:.4f} ± {se:.4f}" if se is not None else f"{s['log_loss']:.4f}"


def _diff(d: dict[str, Any]) -> str:
    return f"{d['diff']:+.4f} ± {d['se']:.4f}" if d.get("se") is not None else f"{d['diff']:+.4f}"


def markdown(blocks: dict[str, Any]) -> str:
    """The README's tables."""
    lines = ["", "Holdout log-loss by input level, checkpoints 0'-75':", "", "| Inputs | Log-loss | vs full data |", "|---|---|---|"]
    for s in blocks["by_input_profile"]["profiles"].values():
        lines.append(f"| {s['label']} | {_ll(s)} | {_diff(s['vs_full']) if 'vs_full' in s else '—'} |")
    lines += [
        "", "Late checkpoints (holdout):", "",
        "| Minute | Matches | Full data | ESPN-like | Score only | ≥ 99% (wrong), full data |", "|---|---|---|---|---|---|",
    ]
    for row in blocks["late_checkpoints"]["by_minute"]:
        lines.append(
            f"| {row['minute']}' | {row['full']['n_matches']} | {_ll(row['full'])} | {_ll(row['counts'])} | "
            f"{_ll(row['score_only'])} | {row['full']['n_at_least_99pct']} ({row['full']['n_at_least_99pct_wrong']}) |"
        )
    rep = blocks.get("report_holdouts", {})
    if "club_statsbomb" in rep:
        c = rep["club_statsbomb"]
        lines += ["", "Club holdout (report only), checkpoints 0'-75':", "", "| Competition | Matches | Log-loss |", "|---|---|---|"]
        for g, s in c["by_competition_0_75_full"].items():
            lines.append(f"| {g} | {s['n_matches']} | {_ll(s)} |")
        for pr, s in c["checkpoints_0_75"].items():
            lines.append(f"| All, {PROFILES[pr]} | {s['n_matches']} | {_ll(s)} |")
    if "feed_replay" in rep:
        f = rep["feed_replay"]
        lines += ["", "ESPN feed replay (score, clock and red cards only):", "", "| Minute | Matches | Log-loss | vs league-average prior |", "|---|---|---|---|"]
        for row in f["by_minute"]:
            lines.append(f"| {row['minute']}' | {row['n_matches']} | {_ll(row)} | {_diff(row['vs_league_average_prior'])} |")
        h = f["checkpoints_0_75"]
        lines.append(f"| 0'-75' | {h['n_matches']} | {_ll(h)} | {_diff(h['vs_league_average_prior'])} |")
        for g, s in (*f["by_group_0_75"].items(), *f["by_prior_source_0_75"].items()):
            lines.append(f"| {g}, 0'-75' | {s['n_matches']} | {_ll(s)} | {_diff(s['vs_league_average_prior'])} |")
        lines += ["", f"Skipped: {f['skipped']}; priors: {f['prior_sources']}"]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--collect", action="store_true", help="download the ESPN monthly scoreboards first")
    ap.add_argument("--write", action="store_true", help="store the blocks in calibrated_params.json")
    ap.add_argument("--no-replay", action="store_true", help="leave the ESPN feed replay out")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    if args.collect:
        got = asyncio.run(collect([c.slug for c in ESPN_SYNC_COMPETITIONS], replay_months()))
        print(f"ESPN scoreboards: {dict(got)}", flush=True)
    run(write=args.write, workers=args.workers, replay=not args.no_replay)


if __name__ == "__main__":
    main()
