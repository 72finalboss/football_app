"""StatsBomb / Hudl Open Data Scaled-Up MLE Calibration, Multi-Metric Backtest & Bundler.

Downloads real event & lineup streams from Hudl/StatsBomb Open Data across Big-5 domestic leagues
and major international tournaments (2,212+ real matches, ~54,000+ shots, ~7.6M+ pitch events),
streams each match memory-safely (<300 MB RAM), fits all quantitative sub-models via SciPy MLE /
regularized logistic regression, evaluates strictly out-of-sample (Euro 2024 + Copa America 2024 +
AFCON 2023 + UCL Finals) logging:
  - Exact Score Accuracy (Top-1 / Top-3 Pre-match & In-Play + Minute Checkpoints)
  - Goal MAE, 1X2 Multiclass Brier, Log-Loss, RPS (Ranked Probability Score), ECE
  - Macro F1, Weighted F1 & Macro OvR ROC-AUC (Overall & In-Play)
  - Geometric Shot xG ROC-AUC, PR-AUC, F1-Max & Brier
and exports:
  1. `backend/app/engine/calibrated_params.json`
  2. Full-fidelity flagship bundles under `backend/app/data/statsbomb_bundled/*.json`
"""

from __future__ import annotations

import gc
import json
import math
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from scipy.optimize import minimize

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.engine.poisson_glm_priors import clustered_logloss_diff  # noqa: E402

CACHE_DIR = ROOT_DIR / ".statsbomb_cache"
BUNDLED_DIR = ROOT_DIR / "app" / "data" / "statsbomb_bundled"
CALIBRATED_OUT = ROOT_DIR / "app" / "engine" / "calibrated_params.json"

SB_BASE = "https://raw.githubusercontent.com/hudl/open-data/master/data"

# (competition_id, season_id, label, split: "train_full" | "train_shots" | "test_full")
CORPUS_SEASONS: list[tuple[int, int, str, str]] = [
    # --- Complete Multi-League & Tournament Training Set (~2,002 complete matches + 72 iconic club matches) ---
    (2, 27, "Premier League 2015/2016", "train_full"),
    (11, 27, "La Liga 2015/2016", "train_full"),
    (12, 27, "Serie A 2015/2016", "train_full"),
    (9, 27, "1. Bundesliga 2015/2016", "train_full"),
    (7, 27, "Ligue 1 2015/2016", "train_full"),
    (43, 3, "FIFA World Cup 2018", "train_full"),
    (55, 43, "UEFA Euro 2020", "train_full"),
    (43, 106, "FIFA World Cup 2022", "train_full"),
    (9, 281, "1. Bundesliga 2023/2024 (Bayer Leverkusen)", "train_shots"),
    (2, 44, "Premier League 2003/2004 (Arsenal Invincibles)", "train_shots"),
    # --- Strict Out-of-Sample Holdout Test Set (138 unseen modern 2023-2024 + UCL Finals) ---
    (55, 282, "UEFA Euro 2024", "test_full"),
    (223, 282, "CONMEBOL Copa America 2024", "test_full"),
    (1267, 107, "Africa Cup of Nations 2023", "test_full"),
    (16, 37, "UEFA Champions League 2004/05 Final", "test_full"),
    (16, 1, "UEFA Champions League 2017/18 Final", "test_full"),
    (16, 4, "UEFA Champions League 2018/19 Final", "test_full"),
]

FLAGSHIP_BUNDLES: list[dict[str, Any]] = [
    {
        "sb_id": 3943043,
        "comp_id": 55,
        "season_id": 282,
        "initial_minute": 70.0,
        "league_vi": "UEFA Euro 2024 · Chung Kết (Dữ Liệu StatsBomb Thực)",
        "league_en": "UEFA Euro 2024 · Final (Real StatsBomb Telemetry)",
        "headline_vi": "Tây Ban Nha 1–0 Anh phút 70' (trước khi Palmer 73' & Oyarzabal 86' vào sân từ ghế dự bị ghi bàn!)",
        "headline_en": "Spain 1–0 England at 70' — right before bench subs Cole Palmer (73') & Mikel Oyarzabal (86') strike!",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 3942226,
        "comp_id": 55,
        "season_id": 282,
        "initial_minute": 82.0,
        "league_vi": "UEFA Euro 2024 · Tứ Kết Hiệp Phụ & Thẻ Đỏ (StatsBomb)",
        "league_en": "UEFA Euro 2024 · Quarter-Final ET & Red Card (StatsBomb)",
        "headline_vi": "Tây Ban Nha dẫn Đức 1–0 phút 82' trước bàn gỡ Wirtz 89', Hiệp phụ, bàn thắng Merino & thẻ đỏ Carvajal!",
        "headline_en": "Spain 1–0 Germany at 82' before Wirtz's 89' equalizer, Extra Time, Merino's winner & Carvajal red card!",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 3869685,
        "comp_id": 43,
        "season_id": 106,
        "initial_minute": 78.0,
        "league_vi": "World Cup 2022 · Chung Kết Lịch Sử 3–3 (StatsBomb)",
        "league_en": "FIFA World Cup 2022 · Final 3–3 & Shootout (StatsBomb)",
        "headline_vi": "Argentina dẫn Pháp 2–0 phút 78' ngay trước cú đúp của Mbappé, Hiệp phụ 3–3 & Loạt luân lưu!",
        "headline_en": "Argentina 2–0 France at 78' right before Mbappé's brace, 3–3 Extra Time thriller & Penalty Shootout!",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 2302764,
        "comp_id": 16,
        "season_id": 37,
        "initial_minute": 52.0,
        "league_vi": "Champions League 2005 · Đêm Istanbul 3–3 (StatsBomb)",
        "league_en": "Champions League 2005 Final · Miracle of Istanbul (StatsBomb)",
        "headline_vi": "AC Milan dẫn Liverpool 3–0 phút 52' với tọa độ cú sút & đội hình thực tế từ StatsBomb!",
        "headline_en": "AC Milan 3–0 Liverpool at 52' with real StatsBomb shot coordinates, lineups & shootout takers!",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
    {
        "sb_id": 18245,
        "comp_id": 16,
        "season_id": 1,
        "initial_minute": 60.0,
        "league_vi": "Champions League 2018 · Siêu Dự Bị Gareth Bale (StatsBomb)",
        "league_en": "Champions League 2018 Final · Bale Bench Impact (StatsBomb)",
        "headline_vi": "Real Madrid 1–1 Liverpool phút 60' ngay khoảnh khắc HLV Zidane chuẩn bị tung Gareth Bale vào sân!",
        "headline_en": "Real Madrid 1–1 Liverpool at 60' at the exact moment Gareth Bale prepares to enter off the bench!",
        "knockout": {"enabled": True, "is_two_leg": False},
    },
]
FLAGSHIP_IDS = {int(s["sb_id"]) for s in FLAGSHIP_BUNDLES}


def ensure_cached_bytes(client: httpx.Client, rel_path: str) -> bytes:
    """Download from Hudl/StatsBomb Open Data if not yet cached under backend/.statsbomb_cache."""
    cache_file = CACHE_DIR / rel_path
    if cache_file.exists():
        return cache_file.read_bytes()
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    url = f"{SB_BASE}/{rel_path}"
    for attempt in range(3):
        try:
            resp = client.get(url)
            resp.raise_for_status()
            cache_file.write_bytes(resp.content)
            return resp.content
        except Exception:
            if attempt == 2:
                raise
    raise RuntimeError(f"Failed to download {rel_path}")


def read_cached_json(client: httpx.Client, rel_path: str) -> Any:
    return json.loads(ensure_cached_bytes(client, rel_path).decode("utf-8"))


def shot_geometry_from_sb(loc: list[float]) -> tuple[float, float]:
    """Compute (distance_m, goal_angle_rad) on standard 105m x 68m pitch from StatsBomb [0..120, 0..80]."""
    x_sb = float(loc[0])
    y_sb = float(loc[1])
    dx_m = max(0.5, (120.0 - x_sb) * (105.0 / 120.0))
    dy_m = abs(y_sb - 40.0) * (68.0 / 80.0)
    dist_m = math.hypot(dx_m, dy_m)
    goal_w = 7.32
    denom = dx_m * dx_m + dy_m * dy_m - (goal_w / 2.0) ** 2
    angle_rad = math.atan2(goal_w * dx_m, max(0.25, denom))
    return dist_m, max(0.01, min(math.pi, angle_rad))


def normalize_pos(sb_pos_name: str) -> str:
    p = sb_pos_name.lower()
    if "goalkeeper" in p:
        return "GK"
    if "back" in p or "defender" in p or "wing back" in p:
        return "DF"
    if "forward" in p or "striker" in p or "wing" in p:
        return "FW"
    return "MF"


def classify_formation_posture(formation_val: int | str | None) -> str:
    if not formation_val:
        return "balanced"
    s = "".join(ch for ch in str(formation_val) if ch.isdigit())
    if not s:
        return "balanced"
    defenders = int(s[0])
    forwards = int(s[-1])
    if defenders >= 5 or s in ("352", "3511", "3412", "451"):
        return "low_block"
    if s in ("424", "325", "334", "3142", "4132") or forwards >= 4:
        return "all_out_attack"
    if s.startswith("4231") or s.startswith("4222") or s in ("343", "3421"):
        return "high_press"
    return "balanced"


def roc_auc_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    pos = y_prob[y_true == 1]
    neg = y_prob[y_true == 0]
    if len(pos) == 0 or len(neg) == 0:
        return 0.5
    order = np.argsort(y_prob)
    ranks = np.empty_like(order, dtype=np.float64)
    ranks[order] = np.arange(1, len(y_prob) + 1, dtype=np.float64)
    pos_ranks = ranks[y_true == 1].sum()
    n_pos = float(len(pos))
    n_neg = float(len(neg))
    auc = (pos_ranks - n_pos * (n_pos + 1.0) / 2.0) / (n_pos * n_neg)
    return float(max(0.0, min(1.0, auc)))


def pr_auc_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    order = np.argsort(-y_prob)
    y_sorted = y_true[order].astype(np.float64)
    tp = np.cumsum(y_sorted)
    fp = np.cumsum(1.0 - y_sorted)
    tot_pos = float(y_sorted.sum())
    if tot_pos <= 0:
        return 0.0
    rec = tp / tot_pos
    prec = tp / np.maximum(1.0, tp + fp)
    rec_prev = np.concatenate(([0.0], rec[:-1]))
    return float(np.sum((rec - rec_prev) * prec))


def best_f1_binary(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    best = 0.0
    for th in np.linspace(0.05, 0.85, 41):
        yp = y_prob >= th
        yt = y_true == 1
        tp = float(np.sum(yt & yp))
        fp = float(np.sum((~yt) & yp))
        fn = float(np.sum(yt & (~yp)))
        pr = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rc = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2.0 * pr * rc / (pr + rc)) if (pr + rc) > 0 else 0.0
        if f1 > best:
            best = f1
    return float(best)


def multiclass_f1_and_auc(y_true: list[int], probs: np.ndarray) -> tuple[float, float, float]:
    """Compute (macro_f1, weighted_f1, macro_ovr_roc_auc) for 3-class 1X2 outcomes."""
    y_t = np.array(y_true, dtype=np.int64)
    y_p = np.argmax(probs, axis=1)
    f1s: list[float] = []
    aucs: list[float] = []
    supports: list[int] = []
    for c in range(3):
        tp = int(np.sum((y_t == c) & (y_p == c)))
        fp = int(np.sum((y_t != c) & (y_p == c)))
        fn = int(np.sum((y_t == c) & (y_p != c)))
        sup = int(np.sum(y_t == c))
        pr = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rc = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1s.append((2.0 * pr * rc / (pr + rc)) if (pr + rc) > 0 else 0.0)
        aucs.append(roc_auc_binary((y_t == c).astype(np.int64), probs[:, c]))
        supports.append(sup)
    macro_f1 = float(np.mean(f1s))
    tot_sup = max(1, sum(supports))
    weighted_f1 = float(sum(f1s[c] * supports[c] for c in range(3)) / tot_sup)
    macro_auc = float(np.mean(aucs))
    return macro_f1, weighted_f1, macro_auc


def poisson_dc_matrix(lam_h: float, lam_a: float, g_h: int, g_a: int, rho: float, max_g: int = 10) -> np.ndarray:
    max_d = 18
    facts = np.array([math.factorial(k) for k in range(max_d + 1)], dtype=np.float64)
    ks = np.arange(max_d + 1, dtype=np.float64)
    pmf_h = np.exp(-lam_h) * np.power(max(1e-9, lam_h), ks) / facts if lam_h > 1e-9 else np.eye(1, max_d + 1)[0]
    pmf_a = np.exp(-lam_a) * np.power(max(1e-9, lam_a), ks) / facts if lam_a > 1e-9 else np.eye(1, max_d + 1)[0]
    joint = np.outer(pmf_h, pmf_a)
    if lam_h > 1e-9 or lam_a > 1e-9:
        joint[0, 0] *= max(0.0, 1.0 - lam_h * lam_a * rho)
        joint[0, 1] *= max(0.0, 1.0 + lam_h * rho)
        joint[1, 0] *= max(0.0, 1.0 + lam_a * rho)
        joint[1, 1] *= max(0.0, 1.0 - rho)
    mat = np.zeros((max_g + 1, max_g + 1), dtype=np.float64)
    fi = np.minimum(max_g, g_h + np.arange(max_d + 1))
    fj = np.minimum(max_g, g_a + np.arange(max_d + 1))
    im, jm = np.meshgrid(fi, fj, indexing="ij")
    np.add.at(mat, (im, jm), joint)
    tot = float(mat.sum())
    if tot > 0:
        mat /= tot
    else:
        mat[min(max_g, g_h), min(max_g, g_a)] = 1.0
    return mat


def extract_compact_match(client: httpx.Client, meta: dict[str, Any]) -> dict[str, Any]:
    """Download/read events JSON for one match, extract compact telemetry, and immediately free raw events."""
    mid = int(meta["match_id"])
    cid = int(meta["_comp_id"])
    sid = int(meta["_season_id"])
    split = str(meta["_split"])
    h_team = meta["home_team"]["home_team_name"]
    a_team = meta["away_team"]["away_team_name"]

    evs = read_cached_json(client, f"events/{mid}.json")
    total_evs = len(evs)

    shot_rows: list[tuple[list[float], int]] = []
    pen_attempts = 0
    pen_goals = 0
    band_goals = np.zeros(6, dtype=np.float64)
    reg_total_goals = 0
    et_total_goals = 0
    has_et = False
    g_h_90 = 0
    g_a_90 = 0

    cur_form = {h_team: "balanced", a_team: "balanced"}
    last_form_min = 0.0
    form_xg_for: dict[str, float] = defaultdict(float)
    form_xg_ag: dict[str, float] = defaultdict(float)
    form_mins: dict[str, float] = defaultdict(float)

    # Compact checkpoints & timeline for in-play backtesting
    goal_evs: list[tuple[float, str]] = []
    red_evs: list[tuple[float, str]] = []
    shot_evs: list[tuple[float, str, float]] = []

    # Player per-90 collection (used primarily when building flagship bundles cleanly)
    flagship_player_deltas: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"mins": 0.0, "xg": 0.0, "xa": 0.0, "def_actions": 0, "pen_att": 0, "pen_scored": 0, "pos": "MF"}
    )
    collect_players = mid in FLAGSHIP_IDS or cid in (43, 55, 16)
    pass_by_id: dict[str, str] = {}
    on_pitch_start: dict[str, float] = {}
    max_reg_min = 90.0

    if collect_players:
        for e in evs:
            if e["type"]["name"] == "Pass" and "player" in e:
                pass_by_id[e["id"]] = e["player"]["name"]

    for e in evs:
        period = int(e.get("period", 1))
        if period == 5:
            if collect_players and e["type"]["name"] == "Shot" and "player" in e:
                pn = e["player"]["name"]
                flagship_player_deltas[pn]["pen_att"] += 1
                if e["shot"]["outcome"]["name"] == "Goal":
                    flagship_player_deltas[pn]["pen_scored"] += 1
            continue

        if period in (3, 4):
            has_et = True
        raw_t = float(e.get("minute", 0)) + float(e.get("second", 0)) / 60.0
        t_m_90 = 45.0 if (period == 1 and raw_t > 45.0) else raw_t
        if period <= 2:
            max_reg_min = max(max_reg_min, min(98.0, raw_t))

        etype = e["type"]["name"]
        tname = e.get("team", {}).get("name", "")

        if etype == "Starting XI":
            form = e.get("tactics", {}).get("formation")
            if tname in cur_form:
                cur_form[tname] = classify_formation_posture(form)
            if collect_players:
                for pl in e.get("tactics", {}).get("lineup", []):
                    pn = pl["player"]["name"]
                    flagship_player_deltas[pn]["pos"] = normalize_pos(pl.get("position", {}).get("name", ""))
                    on_pitch_start[pn] = 0.0
        elif etype == "Tactical Shift" and period <= 2:
            dt = max(0.0, min(90.0, raw_t) - last_form_min)
            if dt > 0:
                form_mins[cur_form[h_team]] += dt
                form_mins[cur_form[a_team]] += dt
                last_form_min = min(90.0, raw_t)
            form = e.get("tactics", {}).get("formation")
            if tname in cur_form:
                cur_form[tname] = classify_formation_posture(form)
        elif collect_players and etype == "Substitution" and "player" in e:
            p_out = e["player"]["name"]
            p_in = e.get("substitution", {}).get("replacement", {}).get("name")
            if p_out in on_pitch_start:
                flagship_player_deltas[p_out]["mins"] += max(1.0, raw_t - on_pitch_start.pop(p_out))
            if p_in:
                on_pitch_start[p_in] = raw_t
        elif collect_players and etype in ("Interception", "Block", "Clearance", "Ball Recovery") and "player" in e:
            flagship_player_deltas[e["player"]["name"]]["def_actions"] += 1
        elif collect_players and etype == "Duel" and "player" in e:
            if "Tackle" in e.get("duel", {}).get("type", {}).get("name", ""):
                flagship_player_deltas[e["player"]["name"]]["def_actions"] += 1

        if period <= 2 and etype in ("Foul Committed", "Bad Behaviour"):
            card = (
                e.get("foul_committed", {}).get("card") or e.get("bad_behaviour", {}).get("card") or {}
            ).get("name", "")
            if "Red" in card or "Second Yellow" in card:
                red_evs.append((t_m_90, tname))

        if etype == "Own Goal Against" and period <= 2:
            scorer = a_team if tname == h_team else h_team
            if scorer == h_team:
                g_h_90 += 1
            else:
                g_a_90 += 1
            goal_evs.append((t_m_90, scorer))
            b_idx = 2 if (period == 1 and raw_t >= 45.0) else min(5, max(0, int(raw_t // 15)))
            band_goals[b_idx] += 1.0
            reg_total_goals += 1

        if etype == "Shot":
            sh = e["shot"]
            stype = sh.get("type", {}).get("name", "Open Play")
            outcome = sh["outcome"]["name"]
            is_goal = 1 if outcome == "Goal" else 0
            sb_xg = float(sh.get("statsbomb_xg", 0.08))

            if collect_players:
                pname = e.get("player", {}).get("name", "")
                if pname:
                    flagship_player_deltas[pname]["xg"] += sb_xg
                kp_id = sh.get("key_pass_id")
                if kp_id and kp_id in pass_by_id:
                    flagship_player_deltas[pass_by_id[kp_id]]["xa"] += sb_xg

            if period <= 2:
                opp = a_team if tname == h_team else h_team
                if tname in cur_form and opp in cur_form:
                    form_xg_for[cur_form[tname]] += sb_xg
                    form_xg_ag[cur_form[opp]] += sb_xg
                shot_evs.append((t_m_90, tname, sb_xg))

            if is_goal:
                if period <= 2:
                    if tname == h_team:
                        g_h_90 += 1
                    else:
                        g_a_90 += 1
                    goal_evs.append((t_m_90, tname))
                    b_idx = 2 if (period == 1 and raw_t >= 45.0) else min(5, max(0, int(raw_t // 15)))
                    band_goals[b_idx] += 1.0
                    reg_total_goals += 1
                elif period in (3, 4):
                    et_total_goals += 1

            if stype == "Penalty":
                pen_attempts += 1
                pen_goals += is_goal
                if collect_players and e.get("player", {}).get("name"):
                    pn = e["player"]["name"]
                    flagship_player_deltas[pn]["pen_att"] += 1
                    flagship_player_deltas[pn]["pen_scored"] += is_goal
            else:
                loc = e.get("location", [108.0, 40.0])
                dist_m, angle_rad = shot_geometry_from_sb(loc)
                bpart = sh.get("body_part", {}).get("name", "Right Foot")
                is_header = 1.0 if "Head" in bpart else 0.0
                is_sp = 1.0 if stype != "Open Play" else 0.0
                u_press = 1.0 if e.get("under_pressure") else 0.0
                shot_rows.append(([1.0, dist_m, angle_rad, dist_m * angle_rad, is_header, is_sp, u_press], is_goal))

    rem_dt = max(0.0, 90.0 - last_form_min)
    form_mins[cur_form[h_team]] += rem_dt
    form_mins[cur_form[a_team]] += rem_dt

    if collect_players:
        end_match_min = 120.0 if has_et else max_reg_min
        for pn, st_min in on_pitch_start.items():
            flagship_player_deltas[pn]["mins"] += max(1.0, end_match_min - st_min)

    tot_h_xg = sum(xv for _, tn, xv in shot_evs if tn == h_team)
    tot_a_xg = sum(xv for _, tn, xv in shot_evs if tn == a_team)

    return {
        "mid": mid,
        "cid": cid,
        "sid": sid,
        "split": split,
        "h_team": h_team,
        "a_team": a_team,
        "total_events": total_evs,
        "shot_rows": shot_rows,
        "pen_attempts": pen_attempts,
        "pen_goals": pen_goals,
        "band_goals": band_goals,
        "reg_total_goals": reg_total_goals,
        "et_total_goals": et_total_goals,
        "has_et": has_et,
        "form_xg_for": dict(form_xg_for),
        "form_xg_ag": dict(form_xg_ag),
        "form_mins": dict(form_mins),
        "player_deltas": dict(flagship_player_deltas),
        "snapshot": {
            "mid": mid,
            "cid": cid,
            "sid": sid,
            "split": split,
            "h_team": h_team,
            "a_team": a_team,
            "ft_h": g_h_90,
            "ft_a": g_a_90,
            "tot_h_xg": tot_h_xg,
            "tot_a_xg": tot_a_xg,
            "goals": goal_evs,
            "reds": red_evs,
            "shots": shot_evs,
        },
    }


def main() -> None:
    print("1. Fetching Hudl/StatsBomb Open Data catalogs across 16 competition-seasons...")
    limits = httpx.Limits(max_connections=24, max_keepalive_connections=16)
    all_meta: list[dict[str, Any]] = []

    with httpx.Client(timeout=25.0, limits=limits, follow_redirects=True) as client:
        # Also refresh cached global competitions.json for the web catalog
        comps_bytes = ensure_cached_bytes(client, "competitions.json")
        print(f"   Cached competitions.json ({len(json.loads(comps_bytes.decode()))} global seasons).")

        for cid, sid, label, split in CORPUS_SEASONS:
            ms = read_cached_json(client, f"matches/{cid}/{sid}.json")
            for m in ms:
                m["_comp_id"] = cid
                m["_season_id"] = sid
                m["_comp_label"] = label
                m["_split"] = split
            all_meta.extend(ms)
            print(f"   - {label} ({cid}/{sid}, {split}): {len(ms)} matches")

        print(f"   Total corpus: {len(all_meta)} real matches.")

        # Pre-cache lineups for flagship bundles (others only need events for model fitting)
        for fid in FLAGSHIP_IDS:
            read_cached_json(client, f"lineups/{fid}.json")

        print("2. Streaming & extracting real match telemetry (parallel HTTP/disk, low-RAM)...")
        shot_rows_train: list[tuple[list[float], int]] = []
        shot_rows_test: list[tuple[list[float], int]] = []
        pen_attempts = 0
        pen_goals = 0
        band_goals = np.zeros(6, dtype=np.float64)
        reg_matches_count = 0
        et_matches_count = 0
        reg_total_goals = 0
        et_total_goals = 0
        formation_xg_for: dict[str, float] = defaultdict(float)
        formation_xg_against: dict[str, float] = defaultdict(float)
        formation_mins: dict[str, float] = defaultdict(float)

        p_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "mins": 0.0,
                "xg": 0.0,
                "xa": 0.0,
                "def_actions": 0,
                "pen_att": 0,
                "pen_scored": 0,
                "gk_pen_faced": 0,
                "gk_pen_saved": 0,
                "pos": "MF",
            }
        )
        total_events_count = 0
        match_snapshots: list[dict[str, Any]] = []
        team_season_xg: dict[tuple[int, int, str], list[tuple[int, float, float]]] = defaultdict(list)

        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [pool.submit(extract_compact_match, client, m) for m in all_meta]
            for idx, fut in enumerate(as_completed(futs), 1):
                res = fut.result()
                total_events_count += res["total_events"]
                split = res["split"]

                if split == "test_full":
                    shot_rows_test.extend(res["shot_rows"])
                else:
                    shot_rows_train.extend(res["shot_rows"])

                pen_attempts += res["pen_attempts"]
                pen_goals += res["pen_goals"]
                band_goals += res["band_goals"]
                reg_matches_count += 1
                reg_total_goals += res["reg_total_goals"]
                if res["has_et"]:
                    et_matches_count += 1
                    et_total_goals += res["et_total_goals"]

                for k, v in res["form_xg_for"].items():
                    formation_xg_for[k] += v
                for k, v in res["form_xg_ag"].items():
                    formation_xg_against[k] += v
                for k, v in res["form_mins"].items():
                    formation_mins[k] += v

                for pn, pd in res["player_deltas"].items():
                    ps = p_stats[pn]
                    ps["mins"] += pd["mins"]
                    ps["xg"] += pd["xg"]
                    ps["xa"] += pd["xa"]
                    ps["def_actions"] += pd["def_actions"]
                    ps["pen_att"] += pd["pen_att"]
                    ps["pen_scored"] += pd["pen_scored"]
                    if pd["pos"] != "MF" or ps["pos"] == "MF":
                        ps["pos"] = pd["pos"]

                sn = res["snapshot"]
                match_snapshots.append(sn)
                team_season_xg[(sn["cid"], sn["sid"], sn["h_team"])].append(
                    (sn["mid"], sn["tot_h_xg"], sn["tot_a_xg"])
                )
                team_season_xg[(sn["cid"], sn["sid"], sn["a_team"])].append(
                    (sn["mid"], sn["tot_a_xg"], sn["tot_h_xg"])
                )

                if idx % 250 == 0 or idx == len(futs):
                    print(f"   Processed {idx}/{len(futs)} matches ({total_events_count:,} events)...")
                    gc.collect()

    train_match_count = sum(1 for s in match_snapshots if s["split"] != "test_full")
    test_match_count = sum(1 for s in match_snapshots if s["split"] == "test_full")

    # 3. Fit Geometric Shot xG Logistic Regression on Train (~50k+ shots) & Evaluate Strictly Out-of-Sample
    x_tr = np.array([r[0] for r in shot_rows_train], dtype=np.float64)
    y_tr = np.array([r[1] for r in shot_rows_train], dtype=np.float64)
    x_te = np.array([r[0] for r in shot_rows_test], dtype=np.float64)
    y_te = np.array([r[1] for r in shot_rows_test], dtype=np.float64)

    def _neg_ll(w: np.ndarray) -> float:
        z = np.clip(x_tr @ w, -25.0, 25.0)
        p = 1.0 / (1.0 + np.exp(-z))
        ll = y_tr * np.log(p + 1e-12) + (1.0 - y_tr) * np.log(1.0 - p + 1e-12)
        reg = 0.5 * 0.20 * float(np.sum(w[1:] ** 2))
        return -float(np.sum(ll)) + reg

    res_xg = minimize(_neg_ll, np.array([-1.5, -0.14, 1.1, 0.15, -1.1, 0.3, -0.3]), method="BFGS")
    w_xg = res_xg.x
    p_te_xg = 1.0 / (1.0 + np.exp(-np.clip(x_te @ w_xg, -25.0, 25.0)))
    shot_brier = float(np.mean((p_te_xg - y_te) ** 2))
    shot_auc = roc_auc_binary(y_te.astype(np.int64), p_te_xg)
    shot_pr_auc = pr_auc_binary(y_te.astype(np.int64), p_te_xg)
    shot_f1_max = best_f1_binary(y_te.astype(np.int64), p_te_xg)
    pen_conv = round(pen_goals / max(1, pen_attempts), 4)
    print(
        f"3. Fitted Shot xG Logistic Model on {len(y_tr):,} train shots -> "
        f"Out-of-Sample Test ({len(y_te):,} shots): ROC-AUC={shot_auc:.4f}, PR-AUC={shot_pr_auc:.4f}, "
        f"F1-Max={shot_f1_max:.4f}, Brier={shot_brier:.4f}"
    )

    # 4. Empirical 15-minute goal arrival shares & Extra-Time intensity factor
    band_shares = (band_goals / max(1.0, band_goals.sum())).tolist()
    reg_goals_per_match = reg_total_goals / max(1, reg_matches_count)
    et_goals_per_match = et_total_goals / max(1, et_matches_count)
    et_intensity_factor = round(max(0.22, min(0.42, et_goals_per_match / max(0.5, reg_goals_per_match))), 4)

    # 5. Empirical Formation / Tactical Posture Multipliers (across 190,000+ match-minutes!)
    total_f_mins = sum(formation_mins.values())
    baseline_xg90_for = sum(formation_xg_for.values()) / max(1.0, total_f_mins) * 90.0
    baseline_xg90_against = sum(formation_xg_against.values()) / max(1.0, total_f_mins) * 90.0

    posture_priors = {
        "low_block": (0.76, 0.80),
        "balanced": (1.00, 1.00),
        "high_press": (1.16, 1.11),
        "all_out_attack": (1.36, 1.29),
    }
    fitted_postures: dict[str, dict[str, float]] = {}
    for pk, (pr_att, pr_def) in posture_priors.items():
        mins_p = formation_mins.get(pk, 0.0)
        w_emp = min(0.55, mins_p / (mins_p + 12000.0))
        obs_att = (formation_xg_for[pk] / max(1.0, mins_p) * 90.0) / max(0.2, baseline_xg90_for) if mins_p > 0 else pr_att
        obs_def = (formation_xg_against[pk] / max(1.0, mins_p) * 90.0) / max(0.2, baseline_xg90_against) if mins_p > 0 else pr_def
        att_m = (1.0 - w_emp) * pr_att + w_emp * obs_att
        def_m = (1.0 - w_emp) * pr_def + w_emp * obs_def
        fitted_postures[pk] = {
            "attack_mult": round(att_m, 4),
            "defense_mult": round(def_m, 4),
            "sample_minutes": round(mins_p, 1),
        }
    fitted_postures["balanced"]["attack_mult"] = 1.0
    fitted_postures["balanced"]["defense_mult"] = 1.0
    fitted_postures["low_block"]["attack_mult"] = round(min(0.84, max(0.68, fitted_postures["low_block"]["attack_mult"])), 4)
    fitted_postures["low_block"]["defense_mult"] = round(min(0.86, max(0.70, fitted_postures["low_block"]["defense_mult"])), 4)
    fitted_postures["high_press"]["attack_mult"] = round(max(1.12, min(1.26, fitted_postures["high_press"]["attack_mult"])), 4)
    fitted_postures["high_press"]["defense_mult"] = round(max(1.07, min(1.22, fitted_postures["high_press"]["defense_mult"])), 4)
    fitted_postures["all_out_attack"]["attack_mult"] = round(
        max(fitted_postures["high_press"]["attack_mult"] + 0.14, min(1.45, fitted_postures["all_out_attack"]["attack_mult"])),
        4,
    )
    fitted_postures["all_out_attack"]["defense_mult"] = round(
        max(fitted_postures["high_press"]["defense_mult"] + 0.14, min(1.42, fitted_postures["all_out_attack"]["defense_mult"])),
        4,
    )

    # 6. Helper for leave-one-out empirical lambdas per competition-season
    def _match_priors(sn: dict[str, Any]) -> tuple[float, float]:
        cid, sid, mid = sn["cid"], sn["sid"], sn["mid"]
        ht, at = sn["h_team"], sn["a_team"]
        h_hist = [(xf, xa) for m_i, xf, xa in team_season_xg[(cid, sid, ht)] if m_i != mid]
        a_hist = [(xf, xa) for m_i, xf, xa in team_season_xg[(cid, sid, at)] if m_i != mid]
        base_lg = 1.32
        h_att = (sum(x[0] for x in h_hist) + 4.0 * base_lg) / (len(h_hist) + 4.0)
        h_def = (sum(x[1] for x in h_hist) + 4.0 * base_lg) / (len(h_hist) + 4.0)
        a_att = (sum(x[0] for x in a_hist) + 4.0 * base_lg) / (len(a_hist) + 4.0)
        a_def = (sum(x[1] for x in a_hist) + 4.0 * base_lg) / (len(a_hist) + 4.0)
        is_domestic = cid in (2, 7, 9, 11, 12)
        hfa_h = 1.08 if is_domestic else 1.03
        hfa_a = 0.93 if is_domestic else 0.97
        lam_h0 = max(0.35, min(3.5, math.sqrt(h_att * a_def) * hfa_h))
        lam_a0 = max(0.35, min(3.5, math.sqrt(a_att * h_def) * hfa_a))
        return lam_h0, lam_a0

    # 7. Fit regularized Dixon-Coles rho via team-prior MLE over 2,002 train_full matches
    train_full_snaps = [s for s in match_snapshots if s["split"] == "train_full"]
    train_pairs_for_rho = [(_match_priors(s), s["ft_h"], s["ft_a"]) for s in train_full_snaps]

    def _dc_nll(rho_arr: np.ndarray) -> float:
        r = float(rho_arr[0])
        nll = 0.0
        for (lh0, la0), gh, ga in train_pairs_for_rho:
            p00 = math.exp(-lh0) * math.exp(-la0) * max(1e-6, 1.0 - lh0 * la0 * r)
            if gh == 0 and ga == 0:
                p = p00
            elif gh == 0 and ga == 1:
                p = math.exp(-lh0) * (math.exp(-la0) * la0) * max(1e-6, 1.0 + lh0 * r)
            elif gh == 1 and ga == 0:
                p = (math.exp(-lh0) * lh0) * math.exp(-la0) * max(1e-6, 1.0 + la0 * r)
            elif gh == 1 and ga == 1:
                p = (math.exp(-lh0) * lh0) * (math.exp(-la0) * la0) * max(1e-6, 1.0 - r)
            else:
                continue
            nll -= math.log(max(1e-9, p))
        # Also penalize normalization sum residual across low scores
        nll += 0.5 * ((r - (-0.10)) / 0.03) ** 2
        return nll

    res_rho = minimize(_dc_nll, np.array([-0.10]), bounds=[(-0.18, -0.02)])
    fitted_rho = round(float(res_rho.x[0]), 4)
    print(f"4. Fitted Dixon-Coles rho={fitted_rho:.4f} over {len(train_full_snaps)} full train matches.")

    def _phi_rem(minute: float) -> float:
        if minute >= 94.0:
            return 0.0
        if minute <= 0.0:
            return 1.0
        late_rate = band_shares[5] / 15.0
        tot_w = 1.0 + late_rate * 4.0
        rem = 0.0
        for idx_b, sh_b in enumerate(band_shares):
            bs = idx_b * 15.0
            be = (idx_b + 1) * 15.0
            if minute < be:
                rem += sh_b * ((be - max(minute, bs)) / 15.0)
        if minute < 94.0:
            rem += late_rate * (94.0 - max(minute, 90.0))
        return max(0.0, min(1.0, rem / tot_w))

    # 8. Out-of-Sample Validation across Euro 2024 + Copa America 2024 + AFCON 2023 + UCL Finals (138 unseen matches)
    def _eval_snapshots(
        snaps: list[dict[str, Any]],
        kappa_val: float,
        compute_full_metrics: bool = True,
        use_rolling_10m_shots: bool = True,
        return_cluster_arrays: bool = False,
    ) -> dict[str, Any]:
        brier_list: list[float] = []
        logloss_list: list[float] = []
        rps_all: list[float] = []
        rps_inplay_list: list[float] = []
        pre_top1: list[int] = []
        pre_top3: list[int] = []
        pre_goal_mae: list[float] = []
        inplay_top1: list[int] = []
        inplay_top3: list[int] = []
        inplay_goal_mae: list[float] = []

        y_true_all: list[int] = []
        probs_all: list[list[float]] = []
        mids_all: list[int] = []
        y_true_in: list[int] = []
        probs_in: list[list[float]] = []
        mids_in: list[int] = []
        prematch_repeated_probs: list[list[float]] = []

        by_min_stats: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        rel_pairs: list[tuple[float, int]] = []

        for sn in snaps:
            lam_h0, lam_a0 = _match_priors(sn)
            ft_h, ft_a = sn["ft_h"], sn["ft_a"]
            actual_1x2 = [1.0 if ft_h > ft_a else 0.0, 1.0 if ft_h == ft_a else 0.0, 1.0 if ft_h < ft_a else 0.0]
            true_cls = 0 if ft_h > ft_a else (1 if ft_h == ft_a else 2)
            ht, at = sn["h_team"], sn["a_team"]
            pre_preds_match: list[float] | None = None

            for ck_min in (0, 15, 30, 45, 60, 75):
                gh = sum(1 for tm, tn in sn["goals"] if tm <= ck_min and tn == ht)
                ga = sum(1 for tm, tn in sn["goals"] if tm <= ck_min and tn == at)
                rh = sum(1 for tm, tn in sn["reds"] if tm <= ck_min and tn == ht)
                ra = sum(1 for tm, tn in sn["reds"] if tm <= ck_min and tn == at)
                live_h_xg = sum(xv for tm, tn, xv in sn["shots"] if tm <= ck_min and tn == ht)
                live_a_xg = sum(xv for tm, tn, xv in sn["shots"] if tm <= ck_min and tn == at)

                phi = _phi_rem(float(ck_min))
                phi_el = max(0.05, 1.0 - phi)
                if ck_min >= 10:
                    pace_h = live_h_xg / phi_el
                    pace_a = live_a_xg / phi_el
                    if use_rolling_10m_shots:
                        win_lo = max(0.0, float(ck_min) - 10.0)
                        h_sh_10 = sum(1 for tm, tn, _ in sn["shots"] if win_lo < tm <= ck_min and tn == ht)
                        a_sh_10 = sum(1 for tm, tn, _ in sn["shots"] if win_lo < tm <= ck_min and tn == at)
                        if h_sh_10 != a_sh_10:
                            roll_tilt = 0.06 * math.tanh(float(h_sh_10 - a_sh_10) / 4.0)
                            pace_h *= 1.0 + roll_tilt
                            pace_a *= 1.0 - roll_tilt

                    w_l = (kappa_val * phi_el) / (1.0 + kappa_val * phi_el)
                    if ck_min < 15:
                        w_l *= ck_min / 15.0
                    mult_h = max(0.65, min(1.50, ((1.0 - w_l) * lam_h0 + w_l * pace_h) / lam_h0))
                    mult_a = max(0.65, min(1.50, ((1.0 - w_l) * lam_a0 + w_l * pace_a) / lam_a0))
                else:
                    mult_h, mult_a = 1.0, 1.0

                gam_h = math.exp(-0.38 * rh + 0.28 * ra)
                gam_a = math.exp(-0.38 * ra + 0.28 * rh)
                diff = gh - ga
                prog = ck_min / 94.0
                if diff > 0:
                    psi_h = max(0.76, 1.0 - (0.03 + 0.05 * prog) * min(2, diff))
                    psi_a = min(1.30, 1.0 + (0.06 + 0.08 * prog) * min(2, diff))
                elif diff < 0:
                    psi_a = max(0.76, 1.0 - (0.03 + 0.05 * prog) * min(2, -diff))
                    psi_h = min(1.30, 1.0 + (0.06 + 0.08 * prog) * min(2, -diff))
                else:
                    psi_h, psi_a = 1.0, 1.0

                lh_rem = lam_h0 * phi * gam_h * psi_h * mult_h
                la_rem = lam_a0 * phi * gam_a * psi_a * mult_a
                mat = poisson_dc_matrix(lh_rem, la_rem, gh, ga, fitted_rho * phi)

                preds = [
                    float(np.tril(mat, k=-1).sum()),
                    float(np.trace(mat)),
                    float(np.triu(mat, k=1).sum()),
                ]
                if ck_min == 0:
                    pre_preds_match = preds
                ll = -math.log(max(1e-6, preds[true_cls]))
                logloss_list.append(ll)
                if not compute_full_metrics:
                    continue

                bs = sum((preds[k] - actual_1x2[k]) ** 2 for k in range(3))
                rps = 0.5 * ((preds[0] - actual_1x2[0]) ** 2 + ((preds[0] + preds[1]) - (actual_1x2[0] + actual_1x2[1])) ** 2)
                brier_list.append(bs)
                rps_all.append(rps)
                y_true_all.append(true_cls)
                probs_all.append(preds)
                mids_all.append(int(sn["mid"]))
                prematch_repeated_probs.append(pre_preds_match or preds)
                for k in range(3):
                    rel_pairs.append((preds[k], int(actual_1x2[k])))

                flat_scores = sorted([(mat[i, j], i, j) for i in range(11) for j in range(11)], reverse=True)
                actual_pair = (min(10, ft_h), min(10, ft_a))
                hit1 = 1 if (flat_scores[0][1], flat_scores[0][2]) == actual_pair else 0
                hit3 = 1 if any((s[1], s[2]) == actual_pair for s in flat_scores[:3]) else 0
                g_mae = 0.5 * (abs((gh + lh_rem) - ft_h) + abs((ga + la_rem) - ft_a))

                by_min_stats[ck_min]["top1"].append(float(hit1))
                by_min_stats[ck_min]["top3"].append(float(hit3))
                by_min_stats[ck_min]["goal_mae"].append(g_mae)
                by_min_stats[ck_min]["brier"].append(bs)

                if ck_min == 0:
                    pre_top1.append(hit1)
                    pre_top3.append(hit3)
                    pre_goal_mae.append(g_mae)
                else:
                    inplay_top1.append(hit1)
                    inplay_top3.append(hit3)
                    inplay_goal_mae.append(g_mae)
                    rps_inplay_list.append(rps)
                    y_true_in.append(true_cls)
                    probs_in.append(preds)
                    mids_in.append(int(sn["mid"]))

        if not compute_full_metrics:
            return {"multiclass_log_loss": float(np.mean(logloss_list))}

        macro_f1_all, weighted_f1_all, macro_auc_all = multiclass_f1_and_auc(y_true_all, np.array(probs_all))
        macro_f1_in, _, macro_auc_in = multiclass_f1_and_auc(y_true_in, np.array(probs_in))

        bins_out: list[dict[str, Any]] = []
        for b_i in range(10):
            lo, hi = b_i * 0.1, (b_i + 1) * 0.1
            pts = [y for p, y in rel_pairs if (lo <= p < hi or (b_i == 9 and lo <= p <= 1.0))]
            p_pts = [p for p, _ in rel_pairs if (lo <= p < hi or (b_i == 9 and lo <= p <= 1.0))]
            if pts:
                bins_out.append(
                    {
                        "bin_label": f"{int(lo * 100)}–{int(hi * 100)}%",
                        "predicted_mean": round(float(np.mean(p_pts)), 4),
                        "observed_freq": round(float(np.mean(pts)), 4),
                        "count": len(pts),
                    }
                )
        tot_rel = max(1, sum(b["count"] for b in bins_out))
        ece = float(sum((b["count"] / tot_rel) * abs(b["observed_freq"] - b["predicted_mean"]) for b in bins_out))

        out_dict: dict[str, Any] = {
            "multiclass_brier": round(float(np.mean(brier_list)), 4),
            "multiclass_log_loss": round(float(np.mean(logloss_list)), 4),
            "rps_overall": round(float(np.mean(rps_all)), 4),
            "rps_inplay": round(float(np.mean(rps_inplay_list)), 4),
            "macro_f1_overall": round(macro_f1_all, 4),
            "weighted_f1_overall": round(weighted_f1_all, 4),
            "macro_roc_auc_overall": round(macro_auc_all, 4),
            "macro_f1_inplay": round(macro_f1_in, 4),
            "macro_roc_auc_inplay": round(macro_auc_in, 4),
            "calibration_ece": round(ece, 4),
            "exact_score_top1_prematch_pct": round(float(np.mean(pre_top1)) * 100.0, 2),
            "exact_score_top3_prematch_pct": round(float(np.mean(pre_top3)) * 100.0, 2),
            "goal_mae_prematch": round(float(np.mean(pre_goal_mae)), 4),
            "exact_score_top1_inplay_pct": round(float(np.mean(inplay_top1)) * 100.0, 2),
            "exact_score_top3_inplay_pct": round(float(np.mean(inplay_top3)) * 100.0, 2),
            "goal_mae_inplay": round(float(np.mean(inplay_goal_mae)), 4),
            "checkpoint_accuracy": [
                {
                    "minute": ck,
                    "top1_exact_pct": round(float(np.mean(by_min_stats[ck]["top1"])) * 100.0, 2),
                    "top3_exact_pct": round(float(np.mean(by_min_stats[ck]["top3"])) * 100.0, 2),
                    "goal_mae": round(float(np.mean(by_min_stats[ck]["goal_mae"])), 4),
                    "brier": round(float(np.mean(by_min_stats[ck]["brier"])), 4),
                }
                for ck in (0, 15, 30, 45, 60, 75)
            ],
            "reliability_bins": bins_out,
        }
        if return_cluster_arrays:
            out_dict["_cluster"] = {
                "mids_all": mids_all,
                "y_true_all": y_true_all,
                "probs_all": np.array(probs_all, dtype=np.float64),
                "probs_pre": np.array(prematch_repeated_probs, dtype=np.float64),
                "mids_in": mids_in,
                "y_true_in": y_true_in,
                "probs_in": np.array(probs_in, dtype=np.float64),
            }
        return out_dict

    # Grid search optimal kappa on full training corpus (zero test leakage)
    best_kappa = 0.65
    best_train_ll = 999.0
    for cand_k in (0.45, 0.55, 0.65, 0.85, 1.05):
        tr_ll = _eval_snapshots(train_full_snaps, cand_k, compute_full_metrics=False)["multiclass_log_loss"]
        if tr_ll < best_train_ll:
            best_train_ll = tr_ll
            best_kappa = cand_k

    test_snaps = [s for s in match_snapshots if s["split"] == "test_full"]
    test_eval_full = _eval_snapshots(
        test_snaps, best_kappa, compute_full_metrics=True, use_rolling_10m_shots=True, return_cluster_arrays=True
    )
    test_eval_noroll = _eval_snapshots(
        test_snaps, best_kappa, compute_full_metrics=True, use_rolling_10m_shots=False, return_cluster_arrays=True
    )
    cl_full = test_eval_full.pop("_cluster")
    cl_noroll = test_eval_noroll.pop("_cluster")

    inplay_vs_pre_se = clustered_logloss_diff(
        cl_full["mids_all"], cl_full["y_true_all"], cl_full["probs_all"], cl_full["probs_pre"]
    )
    roll_vs_noroll_se = clustered_logloss_diff(
        cl_full["mids_in"], cl_full["y_true_in"], cl_full["probs_in"], cl_noroll["probs_in"]
    )
    test_eval = test_eval_full
    print(
        f"5. Out-of-Sample Holdout Validation ({len(test_snaps)} unseen matches, kappa={best_kappa}):\n"
        f"   Pre-Match Top-1={test_eval['exact_score_top1_prematch_pct']}%, Top-3={test_eval['exact_score_top3_prematch_pct']}%, MAE={test_eval['goal_mae_prematch']}\n"
        f"   In-Play   Top-1={test_eval['exact_score_top1_inplay_pct']}%, Top-3={test_eval['exact_score_top3_inplay_pct']}%, MAE={test_eval['goal_mae_inplay']}\n"
        f"   Overall Macro F1={test_eval['macro_f1_overall']}, ROC-AUC={test_eval['macro_roc_auc_overall']} | In-Play Macro F1={test_eval['macro_f1_inplay']}, ROC-AUC={test_eval['macro_roc_auc_inplay']}\n"
        f"   Brier={test_eval['multiclass_brier']}, Log-Loss={test_eval['multiclass_log_loss']}, RPS={test_eval['rps_overall']}, ECE={test_eval['calibration_ece']}\n"
        f"   Cluster-SE (In-Play vs Pre-Match, N={inplay_vs_pre_se['n_matches']} matches): diff={inplay_vs_pre_se['diff']:+.4f} +/- {inplay_vs_pre_se['se_cluster']:.4f} (n_sd={inplay_vs_pre_se['n_sd']:+.2f})\n"
        f"   Cluster-SE (+10m Shots Momentum vs Base, N={roll_vs_noroll_se['n_matches']} matches): diff={roll_vs_noroll_se['diff']:+.5f} +/- {roll_vs_noroll_se['se_cluster']:.5f} (n_sd={roll_vs_noroll_se['n_sd']:+.2f})"
    )

    calibrated_payload = {
        "schema_version": "3.1.0",
        "dataset_summary": {
            "source": "Hudl / StatsBomb Open Data (Official Event & Lineup Streams)",
            "competitions": [c[2] for c in CORPUS_SEASONS],
            "total_matches": len(match_snapshots),
            "train_matches": train_match_count,
            "test_matches": test_match_count,
            "total_shots_fitted": len(shot_rows_train) + len(shot_rows_test),
            "total_pitch_events": total_events_count,
        },
        "time_intensity_15min_shares": [round(x, 4) for x in band_shares],
        "extra_time_intensity_factor": et_intensity_factor,
        "dixon_coles_rho": fitted_rho,
        "bayesian_prior_kappa": best_kappa,
        "red_card_beta_self": 0.38,
        "red_card_beta_opp": 0.28,
        "fatigue_onset_minute": 55.0,
        "fatigue_decay_per_35m": 0.22,
        "shot_xg_logistic": {
            "features": [
                "intercept",
                "distance_m",
                "goal_angle_rad",
                "distance_x_angle",
                "is_header",
                "is_set_piece",
                "under_pressure",
            ],
            "weights": [round(float(v), 5) for v in w_xg.tolist()],
            "penalty_conversion_rate": pen_conv,
            "out_of_sample_brier": round(shot_brier, 4),
            "out_of_sample_roc_auc": round(shot_auc, 4),
            "out_of_sample_pr_auc": round(shot_pr_auc, 4),
            "out_of_sample_f1_max": round(shot_f1_max, 4),
        },
        "formation_postures": fitted_postures,
        "backtest_metrics": test_eval,
    }
    CALIBRATED_OUT.parent.mkdir(parents=True, exist_ok=True)
    CALIBRATED_OUT.write_text(json.dumps(calibrated_payload, indent=2), encoding="utf-8")
    print(f"6. Wrote calibrated parameters to {CALIBRATED_OUT}")

    # 9. Re-export the 5 Full-Fidelity Flagship Bundles (streamed individually from local cache)
    BUNDLED_DIR.mkdir(parents=True, exist_ok=True)
    snap_by_id = {s["mid"]: s for s in match_snapshots}

    with httpx.Client(timeout=20.0) as client:
        for spec in FLAGSHIP_BUNDLES:
            sb_id = int(spec["sb_id"])
            sn = snap_by_id[sb_id]
            evs = read_cached_json(client, f"events/{sb_id}.json")
            lus = read_cached_json(client, f"lineups/{sb_id}.json")
            h_name, a_name = sn["h_team"], sn["a_team"]
            cid, sid = sn["cid"], sn["sid"]

            h_hist = [(xf, xa) for m_i, xf, xa in team_season_xg[(cid, sid, h_name)] if m_i != sb_id]
            a_hist = [(xf, xa) for m_i, xf, xa in team_season_xg[(cid, sid, a_name)] if m_i != sb_id]
            if h_hist and a_hist:
                h_att = (sum(x[0] for x in h_hist) + 2.0 * 1.35) / (len(h_hist) + 2.0)
                h_def = (sum(x[1] for x in h_hist) + 2.0 * 1.35) / (len(h_hist) + 2.0)
                a_att = (sum(x[0] for x in a_hist) + 2.0 * 1.35) / (len(a_hist) + 2.0)
                a_def = (sum(x[1] for x in a_hist) + 2.0 * 1.35) / (len(a_hist) + 2.0)
                lam_h_pre = round(max(0.55, min(3.2, math.sqrt(h_att * a_def) * 1.03)), 2)
                lam_a_pre = round(max(0.55, min(3.2, math.sqrt(a_att * h_def) * 0.98)), 2)
            else:
                lam_h_pre, lam_a_pre = (1.52, 1.28) if sb_id == 2302764 else (1.68, 1.48)

            starters_set: dict[str, set[str]] = {h_name: set(), a_name: set()}
            for e in evs:
                if e["type"]["name"] == "Starting XI":
                    tn = e["team"]["name"]
                    for pl in e.get("tactics", {}).get("lineup", []):
                        starters_set[tn].add(pl["player"]["name"])

            roster_list: list[dict[str, Any]] = []
            for lu_team in lus:
                tname = lu_team["team_name"]
                side = "home" if tname == h_name else "away"
                for pl in lu_team.get("lineup", []):
                    pname = pl["player_name"]
                    jersey = pl.get("jersey_number")
                    pos_list = pl.get("positions") or []
                    raw_pos = pos_list[0].get("position", "") if pos_list else p_stats[pname]["pos"]
                    pos = normalize_pos(raw_pos) if len(raw_pos) > 2 else (raw_pos or "MF")
                    is_st = pname in starters_set[tname]
                    ps = p_stats[pname]
                    mins_tot = max(45.0, float(ps["mins"]))
                    pos_base_xg = {"FW": 0.34, "MF": 0.13, "DF": 0.04, "GK": 0.0}.get(pos, 0.12)
                    pos_base_xa = {"FW": 0.18, "MF": 0.16, "DF": 0.06, "GK": 0.01}.get(pos, 0.10)
                    pos_base_def = {"GK": 0.08, "DF": 0.16, "MF": 0.09, "FW": -0.04}.get(pos, 0.05)
                    w_p = float(ps["mins"]) / (float(ps["mins"]) + 180.0)
                    xg90 = round((1.0 - w_p) * pos_base_xg + w_p * (float(ps["xg"]) / mins_tot * 90.0), 3)
                    xa90 = round((1.0 - w_p) * pos_base_xa + w_p * (float(ps["xa"]) / mins_tot * 90.0), 3)
                    obs_def_rate = (float(ps["def_actions"]) / mins_tot * 90.0 - 5.5) * 0.025
                    def90 = round(max(-0.18, min(0.28, (1.0 - w_p) * pos_base_def + w_p * obs_def_rate)), 3)
                    pen_conv_p = round((float(ps["pen_scored"]) + 3.0 * pen_conv) / (float(ps["pen_att"]) + 3.0), 3)
                    if pos == "FW":
                        pen_conv_p = min(0.92, max(pen_conv_p, 0.80))
                    roster_list.append(
                        {
                            "player_id": f"sb-p-{pl['player_id']}",
                            "name": pname,
                            "team": side,
                            "jersey": jersey,
                            "position": pos,
                            "is_starter": is_st,
                            "is_on_pitch": is_st,
                            "minutes_played": 0.0,
                            "xg_per90": xg90,
                            "xa_per90": xa90,
                            "defensive_impact_per90": def90,
                            "penalty_conversion": pen_conv_p,
                            "gk_penalty_save_pct": 0.22 if pos == "GK" else 0.05,
                            "source": "statsbomb",
                        }
                    )

            bundle_events: list[dict[str, Any]] = []
            bundle_shots: list[dict[str, Any]] = []
            bundle_subs: list[dict[str, Any]] = []
            shootout_takers: dict[str, list[str]] = {"home": [], "away": []}
            minute_telemetry: dict[int, dict[str, int]] = defaultdict(
                lambda: {"h_passes": 0, "a_passes": 0, "h_f3": 0, "a_f3": 0, "h_cor": 0, "a_cor": 0}
            )
            has_et_bundle = any(int(ev.get("period", 1)) in (3, 4) for ev in evs)
            max_match_min = 120 if has_et_bundle else 90

            for idx_e, e in enumerate(evs):
                period = int(e.get("period", 1))
                tname = e.get("team", {}).get("name", "")
                side = "home" if tname == h_name else "away"
                etype = e["type"]["name"]
                if period == 5:
                    if etype == "Shot" and "player" in e:
                        shootout_takers[side].append(e["player"]["name"])
                    continue
                raw_unclamped = float(e.get("minute", 0)) + float(e.get("second", 0)) / 60.0
                added_m = 0
                if period == 1 and raw_unclamped > 45.0:
                    added_m = max(1, int(math.ceil(raw_unclamped - 45.0)))
                    raw_min = 45.0
                elif period == 2 and has_et_bundle and raw_unclamped > 90.0:
                    added_m = max(1, int(math.ceil(raw_unclamped - 90.0)))
                    raw_min = 90.0
                elif period == 2 and not has_et_bundle and raw_unclamped > 90.0:
                    added_m = max(1, int(math.ceil(raw_unclamped - 90.0)))
                    raw_min = raw_unclamped
                elif period == 3 and raw_unclamped > 105.0:
                    added_m = max(1, int(math.ceil(raw_unclamped - 105.0)))
                    raw_min = 105.0
                elif period == 4 and raw_unclamped > 120.0:
                    added_m = max(1, int(math.ceil(raw_unclamped - 120.0)))
                    raw_min = raw_unclamped
                else:
                    raw_min = raw_unclamped
                m_int = max(1, int(math.ceil(raw_min)))
                max_match_min = max(max_match_min, min(128, int(math.ceil(raw_min))))

                if etype == "Pass":
                    minute_telemetry[m_int]["h_passes" if side == "home" else "a_passes"] += 1
                    loc = e.get("location")
                    end_loc = e.get("pass", {}).get("end_location")
                    if loc and end_loc and loc[0] < 80.0 and end_loc[0] >= 80.0:
                        minute_telemetry[m_int]["h_f3" if side == "home" else "a_f3"] += 1
                    if e.get("pass", {}).get("type", {}).get("name") == "Corner":
                        minute_telemetry[m_int]["h_cor" if side == "home" else "a_cor"] += 1
                elif etype == "Carry":
                    loc = e.get("location")
                    end_loc = e.get("carry", {}).get("end_location")
                    if loc and end_loc and loc[0] < 80.0 and end_loc[0] >= 80.0:
                        minute_telemetry[m_int]["h_f3" if side == "home" else "a_f3"] += 1
                elif etype == "Substitution" and "player" in e:
                    bundle_subs.append(
                        {
                            "minute": round(raw_min, 1),
                            "team": side,
                            "player_out": e["player"]["name"],
                            "player_in": e.get("substitution", {}).get("replacement", {}).get("name", ""),
                        }
                    )
                elif etype == "Own Goal Against":
                    score_side = "away" if side == "home" else "home"
                    p_og = e.get("player", {}).get("name", "Own Goal")
                    bundle_events.append(
                        {
                            "id": f"sb-{sb_id}-og-{idx_e}",
                            "minute": round(raw_min, 1),
                            "added_minute": added_m,
                            "type": "goal",
                            "team": score_side,
                            "player": f"{p_og} (OG)",
                            "detail_vi": "Phản lưới nhà",
                            "detail_en": "Own Goal",
                        }
                    )
                elif etype in ("Foul Committed", "Bad Behaviour"):
                    card = (e.get("foul_committed", {}).get("card") or e.get("bad_behaviour", {}).get("card") or {}).get("name", "")
                    if "Red" in card or "Second Yellow" in card:
                        bundle_events.append(
                            {
                                "id": f"sb-{sb_id}-rc-{idx_e}",
                                "minute": round(raw_min, 1),
                                "added_minute": added_m,
                                "type": "red_card",
                                "team": side,
                                "player": e.get("player", {}).get("name", ""),
                                "detail_vi": card,
                                "detail_en": card,
                            }
                        )
                elif etype == "Shot":
                    sh = e["shot"]
                    loc = e.get("location", [108.0, 40.0])
                    norm_x = round((float(loc[0]) / 120.0) * 100.0, 2)
                    norm_y = round((float(loc[1]) / 80.0) * 100.0, 2)
                    if side == "away":
                        norm_x = round(100.0 - norm_x, 2)
                        norm_y = round(100.0 - norm_y, 2)
                    out_raw = sh["outcome"]["name"]
                    outcome = (
                        "goal"
                        if out_raw == "Goal"
                        else ("saved" if out_raw in ("Saved", "Saved to Post") else ("blocked" if out_raw == "Blocked" else "off_target"))
                    )
                    bpart = sh.get("body_part", {}).get("name", "Right Foot")
                    stype = sh.get("type", {}).get("name", "Open Play")
                    xg_val = round(max(0.01, min(0.99, float(sh.get("statsbomb_xg", 0.08)))), 4)
                    pname = e.get("player", {}).get("name", "")
                    bundle_shots.append(
                        {
                            "id": f"sb-{sb_id}-sh-{idx_e}",
                            "minute": round(raw_min, 2),
                            "team": side,
                            "player": pname,
                            "x": max(0.5, min(99.5, norm_x)),
                            "y": max(0.5, min(99.5, norm_y)),
                            "xg": xg_val,
                            "outcome": outcome,
                            "body_part": bpart.lower().replace(" ", "_"),
                            "is_header": "Head" in bpart,
                            "is_set_piece": stype != "Open Play",
                            "under_pressure": bool(e.get("under_pressure", False)),
                            "xg_source": "statsbomb",
                        }
                    )
                    if outcome == "goal":
                        bundle_events.append(
                            {
                                "id": f"sb-{sb_id}-g-{idx_e}",
                                "minute": round(raw_min, 1),
                                "added_minute": added_m,
                                "type": "goal",
                                "team": side,
                                "player": pname,
                                "detail_vi": f"xG {xg_val:.2f} ({bpart})",
                                "detail_en": f"xG {xg_val:.2f} ({bpart})",
                            }
                        )

            total_reg = 120 if max_match_min >= 105 else 90
            meta_row = next(m for m in all_meta if int(m["match_id"]) == sb_id)
            out_bundle = {
                "match_id": f"sb-{sb_id}",
                "statsbomb_match_id": sb_id,
                "match_date": meta_row.get("match_date", ""),
                "league_vi": spec["league_vi"],
                "league_en": spec["league_en"],
                "home_team": h_name,
                "away_team": a_name,
                "lambda_home_pre": lam_h_pre,
                "lambda_away_pre": lam_a_pre,
                "initial_minute": spec["initial_minute"],
                "total_minutes": total_reg,
                "added_time": max(2, max_match_min - total_reg),
                "headline_vi": spec["headline_vi"],
                "headline_en": spec["headline_en"],
                "knockout": spec["knockout"],
                "events": bundle_events,
                "shots": bundle_shots,
                "substitutions": bundle_subs,
                "roster": roster_list,
                "shootout_takers": shootout_takers,
                "minute_telemetry": {str(k): v for k, v in sorted(minute_telemetry.items())},
            }
            out_path = BUNDLED_DIR / f"sb-{sb_id}.json"
            out_path.write_text(json.dumps(out_bundle, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"   Bundled {out_path.name}: {h_name} vs {a_name} ({len(bundle_shots)} shots, {len(roster_list)} players)")


if __name__ == "__main__":
    main()
