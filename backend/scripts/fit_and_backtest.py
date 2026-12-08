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
    bins_5m = np.zeros(18, dtype=np.float64)
    stop_1h_goals = 0.0
    stop_2h_goals = 0.0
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
    shot_evs: list[tuple[float, str, float, int]] = []  # (t_eff, team, sb_xg, in_box)
    f3_h = np.zeros(105, dtype=np.int16)
    f3_a = np.zeros(105, dtype=np.int16)
    pass_h = np.zeros(105, dtype=np.int16)
    pass_a = np.zeros(105, dtype=np.int16)

    # Player per-90 collection (used primarily when building flagship bundles cleanly)
    flagship_player_deltas: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"mins": 0.0, "xg": 0.0, "xa": 0.0, "def_actions": 0, "pen_att": 0, "pen_scored": 0, "pos": "MF"}
    )
    collect_players = mid in FLAGSHIP_IDS or cid in (43, 55, 16)
    pass_by_id: dict[str, str] = {}
    on_pitch_start: dict[str, float] = {}
    max_p1_min = 45.0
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
        if period == 1:
            max_p1_min = max(max_p1_min, min(55.0, raw_t))
        elif period == 2:
            max_reg_min = max(max_reg_min, min(102.0, raw_t))

        etype = e["type"]["name"]
        tname = e.get("team", {}).get("name", "")
        if period <= 2:
            m_idx = max(0, min(104, int(t_m_90)))
            if etype == "Pass":
                if tname == h_team:
                    pass_h[m_idx] += 1
                elif tname == a_team:
                    pass_a[m_idx] += 1
                end_loc = (e.get("pass") or {}).get("end_location")
                loc = e.get("location")
                x_chk = float(end_loc[0]) if (end_loc and len(end_loc) >= 1) else (float(loc[0]) if (loc and len(loc) >= 1) else 0.0)
                if x_chk >= 80.0:
                    if tname == h_team:
                        f3_h[m_idx] += 1
                    elif tname == a_team:
                        f3_a[m_idx] += 1
            elif etype == "Carry":
                end_loc = (e.get("carry") or {}).get("end_location")
                loc = e.get("location")
                x_chk = float(end_loc[0]) if (end_loc and len(end_loc) >= 1) else (float(loc[0]) if (loc and len(loc) >= 1) else 0.0)
                if x_chk >= 80.0:
                    if tname == h_team:
                        f3_h[m_idx] += 1
                    elif tname == a_team:
                        f3_a[m_idx] += 1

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
            if period == 1 and raw_t >= 45.0:
                stop_1h_goals += 1.0
            elif period == 2 and raw_t >= 90.0:
                stop_2h_goals += 1.0
            else:
                bins_5m[min(17, max(0, int(raw_t // 5.0)))] += 1.0
            reg_total_goals += 1

        if etype == "Shot":
            sh = e["shot"]
            stype = sh.get("type", {}).get("name", "Open Play")
            outcome = sh["outcome"]["name"]
            is_goal = 1 if outcome == "Goal" else 0
            sb_xg = float(sh.get("statsbomb_xg", 0.08))
            loc = e.get("location") or [108.0, 40.0]
            in_box = 1 if (float(loc[0]) >= 102.0 and 18.0 <= float(loc[1]) <= 62.0) else 0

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
                shot_evs.append((t_m_90, tname, sb_xg, in_box))

            if is_goal:
                if period <= 2:
                    if tname == h_team:
                        g_h_90 += 1
                    else:
                        g_a_90 += 1
                    goal_evs.append((t_m_90, tname))
                    b_idx = 2 if (period == 1 and raw_t >= 45.0) else min(5, max(0, int(raw_t // 15)))
                    band_goals[b_idx] += 1.0
                    if period == 1 and raw_t >= 45.0:
                        stop_1h_goals += 1.0
                    elif period == 2 and raw_t >= 90.0:
                        stop_2h_goals += 1.0
                    else:
                        bins_5m[min(17, max(0, int(raw_t // 5.0)))] += 1.0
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

    tot_h_xg = sum(xv for _, tn, xv, _ in shot_evs if tn == h_team)
    tot_a_xg = sum(xv for _, tn, xv, _ in shot_evs if tn == a_team)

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
        "bins_5m": bins_5m,
        "stop_1h_goals": stop_1h_goals,
        "stop_2h_goals": stop_2h_goals,
        "p1_extra": max(0.0, max_p1_min - 45.0),
        "p2_extra": max(0.0, max_reg_min - 90.0),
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
            "f3_h": f3_h,
            "f3_a": f3_a,
            "pass_h": pass_h,
            "pass_a": pass_a,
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
        bins_5m_train = np.zeros(18, dtype=np.float64)
        stop_1h_train = 0.0
        stop_2h_train = 0.0
        p1_extras_train: list[float] = []
        p2_extras_train: list[float] = []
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

                if split == "train_full":
                    bins_5m_train += res["bins_5m"]
                    stop_1h_train += res["stop_1h_goals"]
                    stop_2h_train += res["stop_2h_goals"]
                    p1_extras_train.append(float(res["p1_extra"]))
                    p2_extras_train.append(float(res["p2_extra"]))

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

    # 4b. Compute empirical 18x 5-minute + 45'+/90'+ stoppage curve strictly on train_full (zero test leakage)
    bins_5m_with_1h = bins_5m_train.copy()
    bins_5m_with_1h[8] += stop_1h_train  # Fold 45'+ stoppage into 40'-45' so 0..90 weight == 1.0
    reg_tot_train = max(1.0, float(bins_5m_with_1h.sum()))
    shares_5m_raw = (bins_5m_with_1h / reg_tot_train).tolist()
    shares_5m_rounded = [round(float(x), 5) for x in shares_5m_raw]
    shares_15m_exact = [round(sum(shares_5m_rounded[i * 3 : (i + 1) * 3]), 5) for i in range(6)]
    mean_p1_extra = round(float(np.mean(p1_extras_train)) if p1_extras_train else 1.46, 2)
    mean_p2_extra = round(float(np.mean(p2_extras_train)) if p2_extras_train else 4.01, 2)
    stop_1h_share = round(float(stop_1h_train / max(1.0, reg_tot_train + stop_2h_train)), 4)
    stop_2h_share = round(float(stop_2h_train / max(1.0, reg_tot_train + stop_2h_train)), 4)
    stop_2h_weight_per_min = round(float((stop_2h_train / reg_tot_train) / max(1.0, mean_p2_extra)), 5)

    def _phi_rem_v31(minute: float) -> float:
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

    def _phi_rem_v32(minute: float, added: float = 4.0) -> float:
        if minute >= 90.0 + added:
            return 0.0
        if minute <= 0.0:
            return 1.0
        tot_5m = sum(shares_5m_rounded) or 1.0
        tot_w = 1.0 + stop_2h_weight_per_min * added
        rem = 0.0
        for idx_b, sh_b in enumerate(shares_5m_rounded):
            bs = idx_b * 5.0
            be = (idx_b + 1) * 5.0
            if minute < be:
                rem += (sh_b / tot_5m) * ((be - max(minute, bs)) / 5.0)
        if added > 0.0 and minute < 90.0 + added:
            rem += stop_2h_weight_per_min * (90.0 + added - max(minute, 90.0))
        return max(0.0, min(1.0, rem / tot_w))

    def _interp_temp(minute: float, temps: tuple[float, float, float]) -> float:
        t0, t1, t2 = temps
        if minute <= 15.0:
            return t0
        if minute <= 45.0:
            return t0 + ((minute - 15.0) / 30.0) * (t1 - t0)
        if minute <= 75.0:
            return t1 + ((minute - 45.0) / 30.0) * (t2 - t1)
        return t2

    def _apply_temp_11x11(mat: np.ndarray, temp: float) -> np.ndarray:
        if abs(temp - 1.0) < 1e-4:
            return mat
        mask = mat > 0.0
        if int(mask.sum()) <= 1:
            return mat
        out = np.zeros_like(mat)
        out[mask] = np.power(mat[mask], 1.0 / temp)
        s = float(out.sum())
        if s > 0.0:
            out /= s
        return out

    # 8. Pure NumPy/SciPy 5-Fold GroupKFold(match_id) Fitting strictly on train_full_snaps (ZERO test leakage)
    def _build_ck_rows(snaps_in: list[dict[str, Any]], checkpoints: tuple[int, ...]) -> list[dict[str, Any]]:
        out_rows: list[dict[str, Any]] = []
        for sn in snaps_in:
            lh0, la0 = _match_priors(sn)
            ft_h, ft_a = sn["ft_h"], sn["ft_a"]
            true_cls = 0 if ft_h > ft_a else (1 if ft_h == ft_a else 2)
            ht, at = sn["h_team"], sn["a_team"]
            f3_h, f3_a = sn["f3_h"], sn["f3_a"]
            pass_h, pass_a = sn["pass_h"], sn["pass_a"]
            for ck in checkpoints:
                gh = sum(1 for tm, tn in sn["goals"] if tm <= ck and tn == ht)
                ga = sum(1 for tm, tn in sn["goals"] if tm <= ck and tn == at)
                rh = sum(1 for tm, tn in sn["reds"] if tm <= ck and tn == ht)
                ra = sum(1 for tm, tn in sn["reds"] if tm <= ck and tn == at)
                h_xg = a_xg = h_xg5 = a_xg5 = h_xg15 = a_xg15 = 0.0
                h_sh10 = a_sh10 = h_box15 = a_box15 = 0
                for tm, tn, xv, in_box in sn["shots"]:
                    if tm > ck:
                        continue
                    dt = ck - tm
                    if tn == ht:
                        h_xg += xv
                        if dt < 10.0:
                            h_sh10 += 1
                        if dt <= 18.0:
                            h_xg5 += xv * math.exp(-dt / 5.0)
                        if dt <= 45.0:
                            h_xg15 += xv * math.exp(-dt / 15.0)
                        if dt <= 15.0 and in_box:
                            h_box15 += 1
                    else:
                        a_xg += xv
                        if dt < 10.0:
                            a_sh10 += 1
                        if dt <= 18.0:
                            a_xg5 += xv * math.exp(-dt / 5.0)
                        if dt <= 45.0:
                            a_xg15 += xv * math.exp(-dt / 15.0)
                        if dt <= 15.0 and in_box:
                            a_box15 += 1
                if ck > 0:
                    hi_i = min(104, ck)
                    hp_tot = int(pass_h[: hi_i + 1].sum())
                    ap_tot = int(pass_a[: hi_i + 1].sum())
                    poss_h = (hp_tot / (hp_tot + ap_tot) * 100.0) if (hp_tot + ap_tot) > 0 else 50.0
                    lo_ft = max(0, hi_i - 14)
                    hf3_w = sum(float(f3_h[mi]) * math.exp(-(hi_i - mi) / 12.0) for mi in range(lo_ft, hi_i + 1))
                    af3_w = sum(float(f3_a[mi]) * math.exp(-(hi_i - mi) / 12.0) for mi in range(lo_ft, hi_i + 1))
                    ft_15m = (hf3_w / (hf3_w + af3_w)) if (hf3_w + af3_w) >= 2.5 else 0.5
                else:
                    poss_h = 50.0
                    ft_15m = 0.5
                out_rows.append(
                    {
                        "mid": int(sn["mid"]),
                        "minute": float(ck),
                        "lh0": lh0,
                        "la0": la0,
                        "gh": gh,
                        "ga": ga,
                        "rh": rh,
                        "ra": ra,
                        "ft_h": ft_h,
                        "ft_a": ft_a,
                        "true_cls": true_cls,
                        "h_xg": h_xg,
                        "a_xg": a_xg,
                        "h_sh10": h_sh10,
                        "a_sh10": a_sh10,
                        "h_xg5": h_xg5,
                        "a_xg5": a_xg5,
                        "h_xg15": h_xg15,
                        "a_xg15": a_xg15,
                        "h_box15": h_box15,
                        "a_box15": a_box15,
                        "poss_h": poss_h,
                        "ft_15m": ft_15m,
                    }
                )
        return out_rows

    train_full_sorted = sorted(train_full_snaps, key=lambda s: int(s["mid"]))
    train_rows = _build_ck_rows(train_full_sorted, (0, 15, 30, 45, 60, 75, 85))

    # Deterministic 5-fold GroupKFold split by match_id (pure NumPy, zero sklearn dependency)
    unique_mids = sorted({r["mid"] for r in train_rows})
    mid_to_fold = {mid: idx % 5 for idx, mid in enumerate(unique_mids)}
    fold_ids = np.array([mid_to_fold[r["mid"]] for r in train_rows], dtype=np.int64)

    _k_vec = np.arange(10, dtype=np.float64)
    _log_fact = np.array([math.lgamma(k + 1.0) for k in range(10)], dtype=np.float64)
    _di = _k_vec[:, None]
    _dj = _k_vec[None, :]

    def _vec_dc_ll(
        lh: np.ndarray,
        la: np.ndarray,
        gh: np.ndarray,
        ga: np.ndarray,
        rho_eff: np.ndarray,
        tc: np.ndarray,
    ) -> float:
        lhc = np.maximum(1e-9, lh)[:, None]
        lac = np.maximum(1e-9, la)[:, None]
        pmf_h = np.exp(-lhc + _k_vec[None, :] * np.log(lhc) - _log_fact[None, :])
        pmf_a = np.exp(-lac + _k_vec[None, :] * np.log(lac) - _log_fact[None, :])
        grid = pmf_h[:, :, None] * pmf_a[:, None, :]
        grid[:, 0, 0] *= np.maximum(0.0, 1.0 - lh * la * rho_eff)
        grid[:, 0, 1] *= np.maximum(0.0, 1.0 + lh * rho_eff)
        grid[:, 1, 0] *= np.maximum(0.0, 1.0 + la * rho_eff)
        grid[:, 1, 1] *= np.maximum(0.0, 1.0 - rho_eff)
        grid /= np.maximum(1e-12, grid.sum(axis=(1, 2)))[:, None, None]
        diff_m = (gh - ga)[:, None, None] + (_di - _dj)[None, :, :]
        ph = np.where(diff_m > 0, grid, 0.0).sum(axis=(1, 2))
        pd = np.where(diff_m == 0, grid, 0.0).sum(axis=(1, 2))
        pa = np.where(diff_m < 0, grid, 0.0).sum(axis=(1, 2))
        pr = np.stack([ph, pd, pa], axis=1)
        return float(-np.mean(np.log(np.maximum(1e-6, pr[np.arange(len(tc)), tc]))))

    tr_a: dict[str, np.ndarray] = {}
    for k_f in (
        "minute", "lh0", "la0", "gh", "ga", "rh", "ra", "true_cls",
        "h_xg", "a_xg", "h_sh10", "a_sh10", "h_xg5", "a_xg5", "h_xg15", "a_xg15",
        "h_box15", "a_box15", "poss_h", "ft_15m",
    ):
        tr_a[k_f] = np.array(
            [r[k_f] for r in train_rows],
            dtype=np.int64 if k_f in ("gh", "ga", "rh", "ra", "true_cls") else np.float64,
        )
    tr_a["phi"] = np.array([_phi_rem_v32(float(m), 4.0) for m in tr_a["minute"]], dtype=np.float64)
    tr_a["pe"] = np.maximum(0.05, 1.0 - tr_a["phi"])
    tr_a["gam_h"] = np.exp(-0.38 * tr_a["rh"] + 0.28 * tr_a["ra"])
    tr_a["gam_a"] = np.exp(-0.38 * tr_a["ra"] + 0.28 * tr_a["rh"])
    tr_a["lr"] = np.clip((tr_a["minute"] - 65.0) / 25.0, 0.0, 1.0)
    tr_a["t_sh10"] = np.tanh((tr_a["h_sh10"] - tr_a["a_sh10"]) / 4.0)
    tr_a["t_xg5"] = np.tanh((tr_a["h_xg5"] - tr_a["a_xg5"]) / 0.65)
    tr_a["t_xg15"] = np.tanh((tr_a["h_xg15"] - tr_a["a_xg15"]) / 1.10)
    tr_a["t_box15"] = np.tanh((tr_a["h_box15"] - tr_a["a_box15"]) / 3.0)
    tr_a["t_ft15"] = np.tanh((tr_a["ft_15m"] - 0.5) / 0.25)
    tr_a["poss_e"] = (tr_a["poss_h"] - 50.0) / 100.0

    def _vec_lambdas(idx: np.ndarray, gs_p: np.ndarray, kap: float, mw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        ck = tr_a["minute"][idx]
        phi = tr_a["phi"][idx]
        pe = tr_a["pe"][idx]
        lh0 = tr_a["lh0"][idx]
        la0 = tr_a["la0"][idx]
        pace_h = (tr_a["h_xg"][idx] / pe) * (1.0 + 0.12 * tr_a["poss_e"][idx])
        pace_a = (tr_a["a_xg"][idx] / pe) * (1.0 - 0.12 * tr_a["poss_e"][idx])
        tilt = np.clip(
            mw[0] * tr_a["t_sh10"][idx]
            + mw[1] * tr_a["t_xg5"][idx]
            + mw[2] * tr_a["t_xg15"][idx]
            + mw[3] * tr_a["t_box15"][idx]
            + mw[4] * tr_a["t_ft15"][idx],
            -0.22,
            0.22,
        )
        pace_h = pace_h * (1.0 + tilt)
        pace_a = pace_a * (1.0 - tilt)
        w_l = (kap * pe) / (1.0 + kap * pe)
        w_l = np.where(ck < 15.0, w_l * (ck / 15.0), w_l)
        w_l = np.where(ck < 10.0, 0.0, w_l)
        mult_h = np.clip(((1.0 - w_l) * lh0 + w_l * pace_h) / lh0, 0.65, 1.50)
        mult_a = np.clip(((1.0 - w_l) * la0 + w_l * pace_a) / la0, 0.65, 1.50)
        diff = tr_a["gh"][idx] - tr_a["ga"][idx]
        lr = tr_a["lr"][idx]
        lead1 = np.clip(1.0 + gs_p[0] * (1.0 - lr) + gs_p[1] * lr, 0.80, 1.25)
        trail1 = np.clip(1.0 + gs_p[2] + gs_p[3] * lr, 0.85, 1.32)
        lead2 = np.clip(1.0 + gs_p[4], 0.78, 1.25)
        trail2 = np.clip(1.0 + gs_p[5], 0.85, 1.30)
        psi_h = np.where(diff == 0, 1.0, np.where(diff == 1, lead1, np.where(diff == -1, trail1, np.where(diff >= 2, lead2, trail2))))
        psi_a = np.where(diff == 0, 1.0, np.where(diff == -1, lead1, np.where(diff == 1, trail1, np.where(diff <= -2, lead2, trail2))))
        return lh0 * phi * tr_a["gam_h"][idx] * psi_h * mult_h, la0 * phi * tr_a["gam_a"][idx] * psi_a * mult_a

    fold_xs: list[np.ndarray] = []
    for f_id in range(5):
        tr_idx = np.where((fold_ids != f_id) & (tr_a["minute"] > 0))[0]
        gh_f, ga_f = tr_a["gh"][tr_idx], tr_a["ga"][tr_idx]
        rho_f = fitted_rho * tr_a["phi"][tr_idx]
        tc_f = tr_a["true_cls"][tr_idx]

        def _obj_joint(
            x: np.ndarray,
            _tr_idx: np.ndarray = tr_idx,
            _gh_f: np.ndarray = gh_f,
            _ga_f: np.ndarray = ga_f,
            _rho_f: np.ndarray = rho_f,
            _tc_f: np.ndarray = tc_f,
        ) -> float:
            lh, la = _vec_lambdas(_tr_idx, x[:6], float(x[6]), x[7:12])
            return (
                _vec_dc_ll(lh, la, _gh_f, _ga_f, _rho_f, _tc_f)
                + 0.004 * float(np.sum(x[:6] ** 2))
                + 0.015 * float(np.sum(x[7:12] ** 2))
            )

        res_j = minimize(
            _obj_joint,
            np.array([-0.02, 0.06, 0.05, 0.08, 0.04, 0.04, 0.45, 0.03, 0.03, 0.03, 0.03, 0.04]),
            method="L-BFGS-B",
            bounds=[
                (-0.12, 0.12), (-0.06, 0.18), (-0.04, 0.18), (-0.04, 0.22), (-0.15, 0.18), (-0.10, 0.20),
                (0.20, 1.20),
                (0.0, 0.12), (0.0, 0.14), (0.0, 0.14), (0.0, 0.12), (0.0, 0.15),
            ],
        )
        fold_xs.append(res_j.x)

    mean_x = np.mean(fold_xs, axis=0)
    best_gs = tuple(round(float(v), 4) for v in mean_x[:6])
    best_kappa = round(float(mean_x[6]), 4)
    best_mom_w = tuple(round(float(v), 4) for v in mean_x[7:12])

    # Fit Time-Bucketed Temperature Scaling via 5-fold GroupKFold(match_id) directly on the 11x11 matrix
    all_tr_idx = np.arange(len(train_rows))
    lh_tr_all, la_tr_all = _vec_lambdas(all_tr_idx, np.array(best_gs), best_kappa, np.array(best_mom_w))
    raw_mats_tr = np.zeros((len(train_rows), 11, 11), dtype=np.float64)
    for idx_r, r in enumerate(train_rows):
        raw_mats_tr[idx_r] = poisson_dc_matrix(
            float(lh_tr_all[idx_r]), float(la_tr_all[idx_r]), r["gh"], r["ga"], fitted_rho * float(tr_a["phi"][idx_r])
        )
    nz_mask = raw_mats_tr > 0.0
    log_mats = np.where(nz_mask, np.log(np.maximum(1e-18, raw_mats_tr)), -1e9)
    tri_h = np.tril(np.ones((11, 11), dtype=bool), k=-1)
    tri_d = np.eye(11, dtype=bool)
    tri_a = np.triu(np.ones((11, 11), dtype=bool), k=1)

    temp_fold_xs: list[np.ndarray] = []
    for f_id in range(5):
        tr_idx = np.where(fold_ids != f_id)[0]
        mins_f = tr_a["minute"][tr_idx]
        tc_f = tr_a["true_cls"][tr_idx]
        lm_f = log_mats[tr_idx]
        nz_f = nz_mask[tr_idx]

        def _obj_temp(
            x: np.ndarray,
            _mins_f: np.ndarray = mins_f,
            _tc_f: np.ndarray = tc_f,
            _lm_f: np.ndarray = lm_f,
            _nz_f: np.ndarray = nz_f,
        ) -> float:
            t0, t1, t2 = float(x[0]), float(x[1]), float(x[2])
            t_vec = np.where(
                _mins_f <= 15.0,
                t0,
                np.where(
                    _mins_f <= 45.0,
                    t0 + ((_mins_f - 15.0) / 30.0) * (t1 - t0),
                    np.where(_mins_f <= 75.0, t1 + ((_mins_f - 45.0) / 30.0) * (t2 - t1), t2),
                ),
            )
            sc = np.where(_nz_f, np.exp(_lm_f / t_vec[:, None, None]), 0.0)
            sc /= np.maximum(1e-12, sc.sum(axis=(1, 2)))[:, None, None]
            pr = np.stack([sc[:, tri_h].sum(axis=1), sc[:, tri_d].sum(axis=1), sc[:, tri_a].sum(axis=1)], axis=1)
            return (
                float(-np.mean(np.log(np.maximum(1e-6, pr[np.arange(len(_tc_f)), _tc_f]))))
                + 0.005 * float(np.sum((x - 1.0) ** 2))
            )

        res_t = minimize(_obj_temp, np.array([1.0, 1.0, 1.0]), method="L-BFGS-B", bounds=[(0.82, 1.25)] * 3)
        temp_fold_xs.append(res_t.x)

    best_temps = tuple(round(float(v), 4) for v in np.mean(temp_fold_xs, axis=0))
    print(
        f"4b. 5-Fold GroupKFold(match_id) on {len(train_full_sorted)} matches:\n"
        f"    GS={best_gs} | kappa={best_kappa} | mom={best_mom_w} | temps={best_temps}"
    )

    # 8b. Out-of-Sample Validation across Euro 2024 + Copa America 2024 + AFCON 2023 + UCL Finals (138 unseen matches)
    def _eval_snapshots(
        snaps: list[dict[str, Any]],
        *,
        mode: str = "v32",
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

        rows_eval = _build_ck_rows(snaps, (0, 15, 30, 45, 60, 75))
        pre_by_mid: dict[int, list[float]] = {}

        for r in rows_eval:
            ck_min = int(r["minute"])
            lam_h0, lam_a0 = r["lh0"], r["la0"]
            gh, ga, rh, ra = r["gh"], r["ga"], r["rh"], r["ra"]
            ft_h, ft_a, true_cls = r["ft_h"], r["ft_a"], r["true_cls"]
            actual_1x2 = [1.0 if true_cls == 0 else 0.0, 1.0 if true_cls == 1 else 0.0, 1.0 if true_cls == 2 else 0.0]

            phi = _phi_rem_v32(float(ck_min), 4.0) if mode == "v32" else _phi_rem_v31(float(ck_min))
            phi_el = max(0.05, 1.0 - phi)
            if ck_min >= 10:
                pace_h = (r["h_xg"] / phi_el) * (1.0 + 0.12 * (r["poss_h"] - 50.0) / 100.0)
                pace_a = (r["a_xg"] / phi_el) * (1.0 - 0.12 * (r["poss_h"] - 50.0) / 100.0)
                if mode == "v32":
                    tilt = (
                        best_mom_w[0] * math.tanh(float(r["h_sh10"] - r["a_sh10"]) / 4.0)
                        + best_mom_w[1] * math.tanh((r["h_xg5"] - r["a_xg5"]) / 0.65)
                        + best_mom_w[2] * math.tanh((r["h_xg15"] - r["a_xg15"]) / 1.10)
                        + best_mom_w[3] * math.tanh(float(r["h_box15"] - r["a_box15"]) / 3.0)
                        + best_mom_w[4] * math.tanh((r["ft_15m"] - 0.5) / 0.25)
                    )
                    tilt = max(-0.22, min(0.22, tilt))
                    kap_use = best_kappa
                else:
                    tilt = 0.06 * math.tanh(float(r["h_sh10"] - r["a_sh10"]) / 4.0)
                    kap_use = 0.45
                pace_h *= 1.0 + tilt
                pace_a *= 1.0 - tilt
                w_l = (kap_use * phi_el) / (1.0 + kap_use * phi_el)
                if ck_min < 15:
                    w_l *= ck_min / 15.0
                mult_h = max(0.65, min(1.50, ((1.0 - w_l) * lam_h0 + w_l * pace_h) / lam_h0))
                mult_a = max(0.65, min(1.50, ((1.0 - w_l) * lam_a0 + w_l * pace_a) / lam_a0))
            else:
                mult_h, mult_a = 1.0, 1.0

            gam_h = math.exp(-0.38 * rh + 0.28 * ra)
            gam_a = math.exp(-0.38 * ra + 0.28 * rh)
            diff = gh - ga
            if diff == 0:
                psi_h, psi_a = 1.0, 1.0
            elif mode == "v32":
                lr = max(0.0, min(1.0, (ck_min - 65.0) / 25.0))
                if abs(diff) == 1:
                    lead = max(0.80, min(1.25, 1.0 + best_gs[0] * (1.0 - lr) + best_gs[1] * lr))
                    trail = max(0.85, min(1.32, 1.0 + best_gs[2] + best_gs[3] * lr))
                else:
                    lead = max(0.78, min(1.25, 1.0 + best_gs[4]))
                    trail = max(0.85, min(1.30, 1.0 + best_gs[5]))
                psi_h, psi_a = (lead, trail) if diff > 0 else (trail, lead)
            else:
                prog = ck_min / 94.0
                c = min(2, abs(diff))
                lead = max(0.76, 1.0 - (0.03 + 0.05 * prog) * c)
                trail = min(1.30, 1.0 + (0.06 + 0.08 * prog) * c)
                psi_h, psi_a = (lead, trail) if diff > 0 else (trail, lead)

            lh_rem = lam_h0 * phi * gam_h * psi_h * mult_h
            la_rem = lam_a0 * phi * gam_a * psi_a * mult_a
            mat = poisson_dc_matrix(lh_rem, la_rem, gh, ga, fitted_rho * phi)
            if mode == "v32":
                mat = _apply_temp_11x11(mat, _interp_temp(float(ck_min), best_temps))

            preds = [
                float(np.tril(mat, k=-1).sum()),
                float(np.trace(mat)),
                float(np.triu(mat, k=1).sum()),
            ]
            if ck_min == 0:
                pre_by_mid[r["mid"]] = preds
            ll = -math.log(max(1e-6, preds[true_cls]))
            logloss_list.append(ll)

            bs = sum((preds[k] - actual_1x2[k]) ** 2 for k in range(3))
            rps = 0.5 * ((preds[0] - actual_1x2[0]) ** 2 + ((preds[0] + preds[1]) - (actual_1x2[0] + actual_1x2[1])) ** 2)
            brier_list.append(bs)
            rps_all.append(rps)
            y_true_all.append(true_cls)
            probs_all.append(preds)
            mids_all.append(r["mid"])
            prematch_repeated_probs.append(pre_by_mid.get(r["mid"], preds))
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
                mids_in.append(r["mid"])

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

    test_snaps = [s for s in match_snapshots if s["split"] == "test_full"]
    test_eval_v32 = _eval_snapshots(test_snaps, mode="v32", return_cluster_arrays=True)
    test_eval_v31 = _eval_snapshots(test_snaps, mode="v31", return_cluster_arrays=True)
    cl_v32 = test_eval_v32.pop("_cluster")
    cl_v31 = test_eval_v31.pop("_cluster")

    inplay_vs_pre_se = clustered_logloss_diff(
        cl_v32["mids_all"], cl_v32["y_true_all"], cl_v32["probs_all"], cl_v32["probs_pre"]
    )
    v32_vs_v31_se = clustered_logloss_diff(
        cl_v32["mids_all"], cl_v32["y_true_all"], cl_v32["probs_all"], cl_v31["probs_all"]
    )
    test_eval = test_eval_v32
    print(
        f"5. Out-of-Sample Holdout Validation ({len(test_snaps)} unseen matches, v3.2.0 kappa={best_kappa}):\n"
        f"   Pre-Match Top-1={test_eval['exact_score_top1_prematch_pct']}%, Top-3={test_eval['exact_score_top3_prematch_pct']}%, MAE={test_eval['goal_mae_prematch']}\n"
        f"   In-Play   Top-1={test_eval['exact_score_top1_inplay_pct']}%, Top-3={test_eval['exact_score_top3_inplay_pct']}%, MAE={test_eval['goal_mae_inplay']}\n"
        f"   Overall Macro F1={test_eval['macro_f1_overall']}, ROC-AUC={test_eval['macro_roc_auc_overall']} | In-Play Macro F1={test_eval['macro_f1_inplay']}, ROC-AUC={test_eval['macro_roc_auc_inplay']}\n"
        f"   Brier={test_eval['multiclass_brier']}, Log-Loss={test_eval['multiclass_log_loss']}, RPS={test_eval['rps_overall']}, ECE={test_eval['calibration_ece']}\n"
        f"   Cluster-SE (In-Play vs Pre-Match, N={inplay_vs_pre_se['n_matches']} matches): diff={inplay_vs_pre_se['diff']:+.4f} +/- {inplay_vs_pre_se['se_cluster']:.4f} (n_sd={inplay_vs_pre_se['n_sd']:+.2f})\n"
        f"   Cluster-SE (v3.2.0 Upgrades vs v3.1.0 Baseline, N={v32_vs_v31_se['n_matches']} matches): diff={v32_vs_v31_se['diff']:+.4f} +/- {v32_vs_v31_se['se_cluster']:.4f} (n_sd={v32_vs_v31_se['n_sd']:+.2f})"
    )

    calibrated_payload = {
        "schema_version": "3.2.0",
        "dataset_summary": {
            "source": "Hudl / StatsBomb Open Data (Official Event & Lineup Streams)",
            "competitions": [c[2] for c in CORPUS_SEASONS],
            "total_matches": len(match_snapshots),
            "train_matches": train_match_count,
            "test_matches": test_match_count,
            "total_shots_fitted": len(shot_rows_train) + len(shot_rows_test),
            "total_pitch_events": total_events_count,
        },
        "time_intensity_15min_shares": shares_15m_exact,
        "time_intensity_5min_shares": shares_5m_rounded,
        "stoppage_1h_goal_share": stop_1h_share,
        "stoppage_2h_goal_share": stop_2h_share,
        "mean_stoppage_1h_min": mean_p1_extra,
        "mean_stoppage_2h_min": mean_p2_extra,
        "stoppage_2h_weight_per_min": stop_2h_weight_per_min,
        "extra_time_intensity_factor": et_intensity_factor,
        "dixon_coles_rho": fitted_rho,
        "bayesian_prior_kappa": best_kappa,
        "game_state_params": {
            "lead1_early": best_gs[0],
            "lead1_counter_late": best_gs[1],
            "trail1_base": best_gs[2],
            "trail1_late": best_gs[3],
            "lead2plus": best_gs[4],
            "trail2plus": best_gs[5],
        },
        "momentum_weights": {
            "w_shots_10m": best_mom_w[0],
            "w_xg_5m_decay": best_mom_w[1],
            "w_xg_15m_decay": best_mom_w[2],
            "w_box_shots_15m": best_mom_w[3],
            "w_field_tilt_15m": best_mom_w[4],
        },
        "time_bucket_temperatures": {
            "t_0_30": best_temps[0],
            "t_30_60": best_temps[1],
            "t_60_90p": best_temps[2],
        },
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
