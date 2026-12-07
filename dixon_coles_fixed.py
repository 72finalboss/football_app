"""
Hệ thống Phân tích & Dự báo Xác suất Trận đấu Bóng đá (Dixon-Coles & In-Play Analytics).

Lưu ý định hướng sử dụng:
  Mô hình này được thiết kế thuần túy cho mục đích phân tích chuyên môn thể thao,
  thống kê học thuật và theo dõi xác suất thắng/hòa/thua trực tiếp (Sports Analytics),
  KHÔNG phục vụ cho mục đích cá cược.

Khác với code gốc:
  1. Không còn hoán đổi attack/defense của đội khách (mỗi đội = 1 tham số attack + 1 defense).
  2. Fit Poisson GLM có hồi quy L2 (shrinkage) + trọng số giảm dần theo thời gian.
  3. Fit riêng từng giải (Div), không trộn trung bình bàn thắng giữa các giải.
  4. Hệ số điều chỉnh tau của Dixon-Coles đúng công thức gốc (1998), có chặn dưới tránh xác suất âm.
  5. Ma trận tỉ số 11x11 thay vì 6x6, refit mỗi 7 ngày thay vì mỗi ngày.
  6. Hỗ trợ đánh giá độ hiệu chỉnh (Calibration) và kiểm định sai số chuẩn gom cụm theo trận (Clustered SE).

Dùng:
    from dixon_coles_fixed import walk_forward, calibration_report
    res = walk_forward(df_audit, start='2019-08-01')
    calibration_report(res, prob_cols=('P_A', 'P_D', 'P_H'), labels=('A', 'D', 'H'))
"""
import sys
import warnings
import difflib
import json
from datetime import datetime
import numpy as np, pandas as pd, scipy.sparse as sp
import matplotlib.pyplot as plt
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor
from sklearn.metrics import log_loss

if hasattr(sys.stdout, "reconfigure") and getattr(sys.stdout, "encoding", "").lower() not in ("utf-8", "utf8"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# Từ điển ánh xạ tên đội bóng mặc định (chuẩn hóa giữa Kaggle/Opta/API và dữ liệu huấn luyện)
DEFAULT_TEAM_MAP = {
    # Premier League (E0)
    "Manchester United": "Man United",
    "Man Utd": "Man United",
    "Manchester Utd": "Man United",
    "Manchester City": "Man City",
    "Nottingham Forest": "Nott'm Forest",
    "Nottm Forest": "Nott'm Forest",
    "Tottenham Hotspur": "Tottenham",
    "Spurs": "Tottenham",
    "Wolverhampton Wanderers": "Wolves",
    "Wolverhampton": "Wolves",
    "Newcastle United": "Newcastle",
    "West Ham United": "West Ham",
    "West Bromwich Albion": "West Brom",
    "Brighton & Hove Albion": "Brighton",
    "Brighton and Hove Albion": "Brighton",
    "Leicester City": "Leicester",
    "Leeds United": "Leeds",
    "Norwich City": "Norwich",
    "Cardiff City": "Cardiff",
    "Swansea City": "Swansea",
    "Stoke City": "Stoke",
    "Hull City": "Hull",
    "Huddersfield Town": "Huddersfield",
    "Ipswich Town": "Ipswich",
    "Luton Town": "Luton",
    "Coventry City": "Coventry",
    "Sheffield Utd": "Sheffield United",
    "AFC Bournemouth": "Bournemouth",
    # Bundesliga (D1)
    "FC Bayern Munich": "Bayern Munich",
    "Bayern Munchen": "Bayern Munich",
    "FC Bayern Munchen": "Bayern Munich",
    "Borussia Dortmund": "Dortmund",
    "Bayer Leverkusen": "Leverkusen",
    "Bayer 04 Leverkusen": "Leverkusen",
    "Borussia Monchengladbach": "M'gladbach",
    "Borussia M'gladbach": "M'gladbach",
    "Monchengladbach": "M'gladbach",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "1. FC Koln": "FC Koln",
    "1. FC Köln": "FC Koln",
    "FC Köln": "FC Koln",
    "Cologne": "FC Koln",
    "Mainz 05": "Mainz",
    "1. FSV Mainz 05": "Mainz",
    "TSG Hoffenheim": "Hoffenheim",
    "TSG 1899 Hoffenheim": "Hoffenheim",
    "VfB Stuttgart": "Stuttgart",
    "VfL Wolfsburg": "Wolfsburg",
    "VfL Bochum": "Bochum",
    "SC Freiburg": "Freiburg",
    "FC Augsburg": "Augsburg",
    "Hertha BSC": "Hertha",
    "Hertha Berlin": "Hertha",
    "Arminia Bielefeld": "Bielefeld",
    "SV Darmstadt 98": "Darmstadt",
    "1. FC Heidenheim": "Heidenheim",
    "1. FC Union Berlin": "Union Berlin",
    "FC St. Pauli": "St Pauli",
    "Hamburger SV": "Hamburg",
    "Hannover 96": "Hannover",
    "1. FC Nurnberg": "Nurnberg",
    "1. FC Nürnberg": "Nurnberg",
    "SC Paderborn 07": "Paderborn",
    "SpVgg Greuther Furth": "Greuther Furth",
    "FC Ingolstadt 04": "Ingolstadt",
    "SV Werder Bremen": "Werder Bremen",
    "FC Schalke 04": "Schalke 04",
    "Schalke": "Schalke 04",
    "RB Leipzig": "RB Leipzig",
    "RasenBallsport Leipzig": "RB Leipzig",
    "SV Elversberg": "Elversberg",
    # Ligue 1 (F1)
    "Paris Saint-Germain": "Paris SG",
    "Paris Saint Germain": "Paris SG",
    "PSG": "Paris SG",
    "Olympique Lyonnais": "Lyon",
    "Olympique Marseille": "Marseille",
    "Olympique de Marseille": "Marseille",
    "AS Monaco": "Monaco",
    "AS Saint-Etienne": "St Etienne",
    "Saint-Etienne": "St Etienne",
    "Saint-Étienne": "St Etienne",
    "Stade Rennais": "Rennes",
    "Stade de Reims": "Reims",
    "Stade Brestois 29": "Brest",
    "RC Lens": "Lens",
    "LOSC Lille": "Lille",
    "OGC Nice": "Nice",
    "FC Nantes": "Nantes",
    "Montpellier HSC": "Montpellier",
    "RC Strasbourg": "Strasbourg",
    "Strasbourg Alsace": "Strasbourg",
    "Toulouse FC": "Toulouse",
    "FC Lorient": "Lorient",
    "FC Metz": "Metz",
    "Clermont Foot": "Clermont",
    "AJ Auxerre": "Auxerre",
    "Angers SCO": "Angers",
    "Le Havre AC": "Le Havre",
    "Girondins de Bordeaux": "Bordeaux",
    "SM Caen": "Caen",
    "EA Guingamp": "Guingamp",
    "SC Bastia": "Bastia",
    "GFC Ajaccio": "Ajaccio GFCO",
    "AC Ajaccio": "Ajaccio",
    "Nimes Olympique": "Nimes",
    "Dijon FCO": "Dijon",
    "Amiens SC": "Amiens",
    "ESTAC Troyes": "Troyes",
    "AS Nancy": "Nancy",
    "AS Nancy Lorraine": "Nancy",
    # Serie A (I1)
    "Internazionale": "Inter",
    "Inter Milan": "Inter",
    "FC Internazionale": "Inter",
    "AC Milan": "Milan",
    "AS Roma": "Roma",
    "SSC Napoli": "Napoli",
    "SS Lazio": "Lazio",
    "Atalanta BC": "Atalanta",
    "ACF Fiorentina": "Fiorentina",
    "Hellas Verona": "Verona",
    "Parma Calcio 1913": "Parma",
    "US Salernitana 1919": "Salernitana",
    "US Sassuolo": "Sassuolo",
    "Udinese Calcio": "Udinese",
    "Torino FC": "Torino",
    "Genoa CFC": "Genoa",
    "Cagliari Calcio": "Cagliari",
    "Empoli FC": "Empoli",
    "US Lecce": "Lecce",
    "AC Monza": "Monza",
    "Frosinone Calcio": "Frosinone",
    "Spezia Calcio": "Spezia",
    "UC Sampdoria": "Sampdoria",
    "Benevento Calcio": "Benevento",
    "FC Crotone": "Crotone",
    "SPAL": "Spal",
    "SPAL 2013": "Spal",
    "Chievo Verona": "Chievo",
    "ChievoVerona": "Chievo",
    "US Cremonese": "Cremonese",
    "Venezia FC": "Venezia",
    "Como 1907": "Como",
    "Pisa SC": "Pisa",
    "Bologna FC": "Bologna",
    # La Liga (SP1)
    "Atletico Madrid": "Ath Madrid",
    "Atlético Madrid": "Ath Madrid",
    "Club Atletico de Madrid": "Ath Madrid",
    "Athletic Bilbao": "Ath Bilbao",
    "Athletic Club": "Ath Bilbao",
    "FC Barcelona": "Barcelona",
    "Real Betis": "Betis",
    "Real Sociedad": "Sociedad",
    "RC Celta": "Celta",
    "Celta Vigo": "Celta",
    "RCD Espanyol": "Espanol",
    "Espanyol": "Espanol",
    "Rayo Vallecano": "Vallecano",
    "Deportivo Alaves": "Alaves",
    "Alavés": "Alaves",
    "Sporting Gijon": "Sp Gijon",
    "Sporting de Gijon": "Sp Gijon",
    "Deportivo La Coruna": "La Coruna",
    "Deportivo de La Coruna": "La Coruna",
    "RC Deportivo": "La Coruna",
    "Real Valladolid": "Valladolid",
    "Real Mallorca": "Mallorca",
    "RCD Mallorca": "Mallorca",
    "Real Oviedo": "Oviedo",
    "Racing Santander": "Santander",
    "UD Las Palmas": "Las Palmas",
    "UD Almeria": "Almeria",
    "CD Leganes": "Leganes",
    "SD Eibar": "Eibar",
    "SD Huesca": "Huesca",
    "CA Osasuna": "Osasuna",
    "Villarreal CF": "Villarreal",
    "Valencia CF": "Valencia",
    "Sevilla FC": "Sevilla",
    "Getafe CF": "Getafe",
    "Girona FC": "Girona",
    "Granada CF": "Granada",
    "Cadiz CF": "Cadiz",
    "Cádiz CF": "Cadiz",
    "Elche CF": "Elche",
    "Levante UD": "Levante",
    "Malaga CF": "Malaga",
}


def fit_team_model(train, ref_date, half_life_days=540, alpha=0.03, y_home='FTHG', y_away='FTAG'):
    """lambda_home = exp(b + att[home] + def[away] + ha);  lambda_away = exp(b + att[away] + def[home])
    def cao = thủng lưới nhiều (hoặc bị bắn nhiều cú sút, tùy y_home/y_away). alpha là độ mạnh L2 (mặc định 0.03, đồng bộ với train_final).
    y_home, y_away: tên cột đếm dùng để fit — mặc định bàn thắng (FTHG/FTAG), có thể đổi sang cú sút
    trúng đích (HST/AST) để dùng chung một hàm cho cả hai loại mô hình."""
    teams = sorted(set(train.HomeTeam) | set(train.AwayTeam))
    idx = {t: i for i, t in enumerate(teams)}
    n, N = len(teams), len(train)
    hi = train.HomeTeam.map(idx).values
    ai = train.AwayTeam.map(idx).values
    r = np.arange(N)
    rows = np.concatenate([r, r, r, N + r, N + r])
    cols = np.concatenate([hi, n + ai, np.full(N, 2 * n), ai, n + hi])
    X = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(2 * N, 2 * n + 1))
    y = np.concatenate([train[y_home].values, train[y_away].values])
    age = (ref_date - train.Date).dt.days.values
    w = np.tile(0.5 ** (age / half_life_days), 2)
    m = PoissonRegressor(alpha=alpha, max_iter=500).fit(X, y, sample_weight=w)
    c = m.coef_
    return dict(idx=idx, att=c[:n], dfn=c[n:2 * n], ha=c[2 * n], b=m.intercept_)


def lambdas(mod, home, away, unknown_prior=(0.0, 0.0), warn_unknown=False, strict=False):
    """Tính kỳ vọng bàn thắng (lam_home, lam_away) từ mô hình Dixon-Coles.
    unknown_prior: tuple (att_default, dfn_default) cho đội chưa có trong dữ liệu (mặc định (0.0, 0.0),
    có thể đặt (-0.08, 0.08) nếu muốn áp prior yếu hơn trung bình giải cho đội mới lên hạng).
    warn_unknown: nếu True, phát cảnh báo kèm gợi ý tên gần đúng khi không tìm thấy đội.
    strict: nếu True, ném KeyError ngay khi tên đội không tồn tại trong mod['idx']."""
    i, j = mod['idx'].get(home), mod['idx'].get(away)
    for team_name, idx_val in [(home, i), (away, j)]:
        if idx_val is None:
            suggestions = difflib.get_close_matches(team_name, list(mod['idx'].keys()), n=3, cutoff=0.5)
            hint = f" Có phải bạn muốn nhập: {suggestions}?" if suggestions else ""
            msg = f"Đội '{team_name}' không có trong danh sách giải đấu.{hint}"
            if strict:
                raise KeyError(msg)
            if warn_unknown:
                warnings.warn(msg + f" Đang tạm gán chỉ số mặc định {unknown_prior}.", UserWarning, stacklevel=2)
    a_h, d_h = (mod['att'][i], mod['dfn'][i]) if i is not None else unknown_prior
    a_a, d_a = (mod['att'][j], mod['dfn'][j]) if j is not None else unknown_prior
    return np.exp(mod['b'] + a_h + d_a + mod['ha']), np.exp(mod['b'] + a_a + d_h)


def score_matrix(lam, mu, rho=-0.08, G=11):
    """M[x, y]: x = bàn chủ nhà, y = bàn khách. tau theo Dixon-Coles 1998.
    Chặn dưới tại 0.0 để đảm bảo không sinh xác suất âm khi lam hoặc mu quá lớn."""
    g = np.arange(G)
    M = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
    M[0, 0] *= max(0.0, 1 - lam * mu * rho)
    M[0, 1] *= max(0.0, 1 + lam * rho)     # chủ nhà 0 - khách 1 -> lambda chủ nhà
    M[1, 0] *= max(0.0, 1 + mu * rho)      # chủ nhà 1 - khách 0 -> mu khách
    M[1, 1] *= max(0.0, 1 - rho)
    M = np.maximum(M, 0.0)
    return M / M.sum()


def _walk_forward_core(df, start, step_days, keep, fit_fn, predict_fn):
    """Vòng lặp walk-forward dùng chung: fit_fn(train, t0) -> model; predict_fn(model, home, away) -> (lam, mu)."""
    out = []
    for div, g in df.groupby('Div'):
        g = g.sort_values('Date')
        for t0 in pd.date_range(start, g.Date.max(), freq=f'{step_days}D'):
            tr = g[g.Date < t0]
            te = g[(g.Date >= t0) & (g.Date < t0 + pd.Timedelta(days=step_days))]
            if len(tr) < 300 or te.empty:
                continue
            mod = fit_fn(tr, t0)
            for _, r in te.iterrows():
                lam, mu = predict_fn(mod, r.HomeTeam, r.AwayTeam)
                M = score_matrix(lam, mu)
                tot = np.add.outer(np.arange(M.shape[0]), np.arange(M.shape[1]))
                row = dict(Div=div, Date=r.Date, HomeTeam=r.HomeTeam, AwayTeam=r.AwayTeam,
                           Lam_H=lam, Lam_A=mu, P_over=M[tot > 2].sum(),
                           P_H=np.tril(M, -1).sum(), P_D=np.trace(M), P_A=np.triu(M, 1).sum(),
                           Over=int(r.FTHG + r.FTAG > 2.5), FTR=r.FTR)
                row.update({c: r[c] for c in keep if c in r})
                out.append(row)
    return pd.DataFrame(out)


def walk_forward(df, start='2019-08-01', step_days=7, keep=(), **fit_kw):
    """df cần: Div, Date, HomeTeam, AwayTeam, FTHG, FTAG, FTR (+ các cột trong `keep`)."""
    return _walk_forward_core(df, start, step_days, keep,
                              fit_fn=lambda tr, t0: fit_team_model(tr, t0, **fit_kw),
                              predict_fn=lambdas)


# ----------------------------------------------------------------------
# MÔ HÌNH CÚ SÚT TRỘN VỚI DC
#   lambda_cuối = (1-w)*lambda_bàn_thắng + w*lambda_cú_sút*hệ_số_quy_đổi
#   Fit 2 mô hình Poisson độc lập (bàn thắng và HST/AST), quy đổi cú sút sang
#   "đơn vị bàn thắng" bằng tỉ lệ chuyển đổi trung bình có trọng số thời gian
#   trên chính tập train của cửa sổ đó (tránh rò rỉ thông tin tương lai).
# ----------------------------------------------------------------------

def fit_blended_model(train, ref_date, w=0.3, shots_col=('HST', 'AST'), min_shots_rows=50,
                      goal_kw=None, shots_kw=None):
    """w=0 tương đương chạy DC gốc. shots_kw mặc định dùng chung tham số với goal_kw
    (thường nên đặt alpha cho cú sút lớn hơn: số cú sút biến động nhiều hơn số bàn thắng)."""
    goal_kw = dict(goal_kw or {})
    shots_kw = dict(shots_kw) if shots_kw is not None else dict(goal_kw)
    goal_mod = fit_team_model(train, ref_date, **goal_kw)
    sh, sa = shots_col
    if sh not in train.columns or sa not in train.columns:
        return dict(goal=goal_mod, shots=None, w=0.0, conv_h=None, conv_a=None)
    ds = train.dropna(subset=[sh, sa])
    if len(ds) < min_shots_rows or w == 0:
        return dict(goal=goal_mod, shots=None, w=0.0, conv_h=None, conv_a=None)
    shots_mod = fit_team_model(ds, ref_date, y_home=sh, y_away=sa, **shots_kw)
    half_life = shots_kw.get('half_life_days', goal_kw.get('half_life_days', 540))
    age = (ref_date - ds.Date).dt.days.values
    w_decay = 0.5 ** (age / half_life)
    sh_weighted = np.sum(ds[sh].values * w_decay)
    sa_weighted = np.sum(ds[sa].values * w_decay)
    if sh_weighted <= 0 or sa_weighted <= 0:
        return dict(goal=goal_mod, shots=None, w=0.0, conv_h=None, conv_a=None)
    conv_h = float(np.sum(ds['FTHG'].values * w_decay) / sh_weighted)
    conv_a = float(np.sum(ds['FTAG'].values * w_decay) / sa_weighted)
    return dict(goal=goal_mod, shots=shots_mod, w=w, conv_h=conv_h, conv_a=conv_a)


def blended_lambdas(bmod, home, away):
    lam_g, mu_g = lambdas(bmod['goal'], home, away)
    if bmod['shots'] is None or bmod['w'] == 0:
        return lam_g, mu_g
    lam_s, mu_s = lambdas(bmod['shots'], home, away)
    lam = (1 - bmod['w']) * lam_g + bmod['w'] * lam_s * bmod['conv_h']
    mu = (1 - bmod['w']) * mu_g + bmod['w'] * lam_s * bmod['conv_a']
    return lam, mu


def walk_forward_blended(df, start='2019-08-01', step_days=7, keep=(), w=0.3,
                         shots_col=('HST', 'AST'), goal_kw=None, shots_kw=None):
    """df cần thêm 2 cột trong shots_col (mặc định HST, AST) so với walk_forward.
    Mùa/giải thiếu cột này sẽ tự rơi về DC gốc cho đúng cửa sổ đó (xem fit_blended_model)."""
    return _walk_forward_core(df, start, step_days, keep,
        fit_fn=lambda tr, t0: fit_blended_model(tr, t0, w=w, shots_col=shots_col,
                                                goal_kw=goal_kw, shots_kw=shots_kw),
        predict_fn=blended_lambdas)


def calibration_report(res, prob_cols, actual_cols=None, labels=None, outcome_col='FTR',
                       n_bins=10, market_cols=None, market_norm_cols=None, sig_threshold=2.0, plot=True):
    """Đánh giá hiệu chỉnh xác suất (Reliability / Calibration) — dùng cho 1X2 (nhiều lớp) hoặc Trên/Dưới 2.5 bàn (nhị phân).

    Cách 1 — nhiều lớp (1X2): calibration_report(res, prob_cols=('P_A','P_D','P_H'),
                                                 labels=('A','D','H'), outcome_col='FTR')
    Cách 2 — nhị phân (>2.5 bàn): calibration_report(res, prob_cols=('P_over',),
                                                     actual_cols=('Over',), labels=('Trên 2.5 bàn',))

    sig_threshold: bin có |lệch|/SE > ngưỡng này được đánh dấu ⚠ (khả năng lệch thật, không phải nhiễu).
    Trả về: dict {label: DataFrame bảng bin}.
    """
    if labels is None:
        labels = [f'class{i}' for i in range(len(prob_cols))]
    if actual_cols is None:
        actual_cols = [None] * len(prob_cols)
    tables = {}
    eces_model, eces_mkt, mces_model = [], [], []
    if market_cols:
        norm_cols = market_norm_cols if market_norm_cols is not None else market_cols.values()
        io = sum(1 / res[c] for c in norm_cols)
    for p_col, a_col, lab in zip(prob_cols, actual_cols, labels):
        d = res.dropna(subset=[p_col]).copy()
        d['Actual'] = d[a_col].astype(int) if a_col is not None else (d[outcome_col] == lab).astype(int)
        if market_cols:
            d['P_mkt'] = (1 / d[market_cols[lab]]) / io.loc[d.index]
        d['bin'] = pd.qcut(d[p_col], n_bins, duplicates='drop')
        agg = dict(du_doan=(p_col, 'mean'), thuc_te=('Actual', 'mean'), so_tran=('Actual', 'size'))
        if market_cols:
            agg['tham_chieu'] = ('P_mkt', 'mean')
        g = d.groupby('bin', observed=True).agg(**agg)
        # Dùng phương sai kết hợp với xác suất dự đoán (H0) để tránh SE=0 khi thuc_te=0 hoặc 1
        p_null = g.du_doan.clip(1e-4, 1 - 1e-4)
        se = np.sqrt(p_null * (1 - p_null) / g.so_tran).clip(lower=1e-6)
        g['sig'] = np.where(np.abs(g.du_doan - g.thuc_te) / se > sig_threshold, '⚠', '')
        ece = np.average(np.abs(g.du_doan - g.thuc_te), weights=g.so_tran)
        mce = np.abs(g.du_doan - g.thuc_te).max()
        g = g.round(4)
        tables[lab] = g
        eces_model.append(ece); mces_model.append(mce)
        line = f"--- {lab} (n={len(d)}) --- ECE={ece:.4f} | MCE={mce:.4f}"
        if market_cols:
            valid_m = g.dropna(subset=['tham_chieu'])
            if not valid_m.empty:
                ece_m = np.average(np.abs(valid_m.tham_chieu - valid_m.thuc_te), weights=valid_m.so_tran)
                eces_mkt.append(ece_m)
                line += f" | ECE tham chiếu={ece_m:.4f}"
        print(line)
        print(g.to_string())
    print(f"\nECE TB: mô hình={np.mean(eces_model):.4f}, MCE max={max(mces_model):.4f}"
          + (f" | tham chiếu={np.mean(eces_mkt):.4f}" if eces_mkt else ""))
    print("Quy ước đọc: ECE<0.02-0.03 ~ tốt, <0.05 ~ chấp nhận được. Bin có '⚠' lệch >"
          f"{sig_threshold:.0f} SE, khả năng là lệch thật chứ không phải nhiễu.")
    if plot:
        fig, ax = plt.subplots(figsize=(6, 6))
        ax.plot([0, 1], [0, 1], 'k:', label='Hiệu chỉnh hoàn hảo')
        for lab, g in tables.items():
            ax.plot(g.du_doan, g.thuc_te, 'o-', label=str(lab))
        ax.set_xlabel('Xác suất dự đoán'); ax.set_ylabel('Tỉ lệ thực tế')
        ax.set_title('Reliability diagram (bin theo số mẫu bằng nhau)')
        ax.legend(); ax.grid(alpha=0.3)
        plt.tight_layout()
    return tables


def fit_calibration(val, prob_cols, labels, actual_cols=None, outcome_col='FTR',
                    method='isotonic', clip=0.02):
    """Fit hiệu chỉnh hậu kỳ TRÊN VALIDATION (không fit trên test).
    method='isotonic': dùng y_min/y_max của chính IsotonicRegression để chặn biên
    -> tránh lỗi p=0/1 tuyệt đối (khác với clip thủ công sau khi fit).
    method='platt': hồi quy logistic trên log-odds, mượt hơn, ít khả năng cực đoan hơn isotonic."""
    from sklearn.isotonic import IsotonicRegression
    from sklearn.linear_model import LogisticRegression
    if actual_cols is None:
        actual_cols = [None] * len(prob_cols)
    cal = {}
    for p_col, a_col, lab in zip(prob_cols, actual_cols, labels):
        y = val[a_col].astype(int) if a_col is not None else (val[outcome_col] == lab).astype(int)
        if method == 'isotonic':
            m = IsotonicRegression(out_of_bounds='clip', y_min=clip, y_max=1 - clip).fit(val[p_col], y)
        elif method == 'platt':
            x = np.log(val[p_col].clip(1e-6, 1 - 1e-6) / (1 - val[p_col].clip(1e-6, 1 - 1e-6))).values.reshape(-1, 1)
            m = LogisticRegression().fit(x, y)
        else:
            raise ValueError("method phải là 'isotonic' hoặc 'platt'")
        cal[lab] = (method, m, clip)  # lưu cả clip để apply_calibration dùng đúng giá trị này cho Platt
    return dict(cal=cal, prob_cols=prob_cols, labels=labels)


def _platt_predict_proba_1d(m, x_1d):
    """Tính xác suất Platt scaling từ đối tượng LogisticRegression hoặc dict JSON {'coef':.., 'intercept':..}."""
    if isinstance(m, dict):
        z = float(m['coef']) * x_1d + float(m['intercept'])
        return 1.0 / (1.0 + np.exp(-np.clip(z, -50.0, 50.0)))
    return m.predict_proba(x_1d.reshape(-1, 1))[:, 1]


def apply_calibration(df, calibration):
    """Áp mô hình hiệu chỉnh từ fit_calibration lên df mới (ví dụ tập test), tự chuẩn hoá lại tổng=1.
    Hỗ trợ tương thích ngược với cả tuple 2 phần tử (method, m) ở bản v4 lẫn 3 phần tử (method, m, clip) ở bản v5,
    đồng thời hỗ trợ cả model dạng dict JSON (không phụ thuộc scikit-learn)."""
    cal, prob_cols, labels = calibration['cal'], calibration['prob_cols'], calibration['labels']
    out = df.copy()
    cols_cal = []
    for p_col, lab in zip(prob_cols, labels):
        entry = cal[lab]
        method, m = entry[0], entry[1]
        clip = entry[2] if len(entry) > 2 else 0.02
        if method == 'isotonic':
            out[p_col + '_cal'] = m.predict(out[p_col])
        else:
            p_clipped = out[p_col].clip(1e-6, 1 - 1e-6).values
            x = np.log(p_clipped / (1.0 - p_clipped))
            out[p_col + '_cal'] = np.clip(_platt_predict_proba_1d(m, x), clip, 1.0 - clip)
        cols_cal.append(p_col + '_cal')
    if len(cols_cal) > 1:   # nhiều lớp -> chuẩn hoá tổng = 1; nhị phân (1 cột) thì giữ nguyên
        s = out[cols_cal].sum(axis=1)
        for c in cols_cal:
            out[c] = out[c] / s
    return out, cols_cal


def compare_ou(res, over_col=None, under_col=None):
    """Đánh giá log loss dự báo tổng bàn thắng Trên/Dưới 2.5 bàn của mô hình so với baseline tần suất chung
    (và cột tham chiếu nếu được cung cấp)."""
    if over_col is not None and under_col is not None and over_col in res.columns and under_col in res.columns:
        d = res.dropna(subset=[over_col, under_col, 'P_over', 'Over']).copy()
        io, iu = 1 / d[over_col], 1 / d[under_col]
        d['P_ref'] = io / (io + iu)
        has_ref = True
    else:
        d = res.dropna(subset=['P_over', 'Over']).copy()
        has_ref = False
    print(f"n = {len(d)}")
    print(f"Log loss baseline (tỉ lệ >2.5 bàn chung) : {log_loss(d.Over, np.full(len(d), d.Over.mean())):.4f}")
    print(f"Log loss mô hình DC                      : {log_loss(d.Over, d.P_over):.4f}")
    if has_ref:
        print(f"Log loss tham chiếu                      : {log_loss(d.Over, d.P_ref):.4f}")
    d['bin'] = pd.qcut(d.P_over, 10, duplicates='drop')
    agg = dict(du_doan=('P_over', 'mean'), thuc_te=('Over', 'mean'), so_tran=('Over', 'size'))
    if has_ref:
        agg['tham_chieu'] = ('P_ref', 'mean')
    print(d.groupby('bin', observed=True).agg(**agg).round(3))
    return d


# ======================================================================
# LƯU / NẠP / DỰ ĐOÁN
#   models = train_final(df_audit, team_map=DEFAULT_TEAM_MAP)
#   save_model(models, 'dc_models_2026_09.json')
#   models = load_model('dc_models_2026_09.json')
#   predict_match(models, 'E0', 'Man United', 'Arsenal')
# ======================================================================

def _apply_map(series, team_map):
    return series.replace(team_map) if team_map else series


def train_final(df, ref_date=None, rho=-0.08, alpha=0.03, half_life_days=540,
                min_matches=300, team_map=None):
    """Fit 1 model cho mỗi giải (Div) trên toàn bộ dữ liệu TRƯỚC ref_date (mặc định: sau trận cuối).
    team_map được áp dụng lên tên đội trước khi fit và được lưu cùng model (mặc định dùng DEFAULT_TEAM_MAP)."""
    merged_map = dict(DEFAULT_TEAM_MAP)
    if team_map:
        merged_map.update(team_map)
    d = df[df['Div'].notna()].copy()
    d['HomeTeam'] = _apply_map(d['HomeTeam'], merged_map)
    d['AwayTeam'] = _apply_map(d['AwayTeam'], merged_map)
    ref = pd.Timestamp(ref_date) if ref_date is not None else d.Date.max() + pd.Timedelta(days=1)
    leagues = {}
    for div, g in d[d.Date < ref].groupby('Div'):
        if len(g) < min_matches:
            print(f"Bỏ qua {div}: chỉ có {len(g)} trận")
            continue
        m = fit_team_model(g, ref, half_life_days=half_life_days, alpha=alpha)
        m.update(rho=rho, n_matches=int(len(g)),
                 date_min=str(g.Date.min().date()), date_max=str(g.Date.max().date()))
        leagues[div] = m
    meta = dict(version=1, saved_at=datetime.now().isoformat(timespec='seconds'), ref_date=str(ref.date()),
                alpha=alpha, half_life_days=half_life_days, rho=rho)
    return dict(meta=meta, team_map=merged_map, leagues=leagues)


def save_model(models, path):
    """Lưu ra JSON (đọc được bằng mắt, không thực thi code khi nạp như pickle)."""
    out = dict(meta=models['meta'], team_map=models.get('team_map', DEFAULT_TEAM_MAP), leagues={})
    for div, m in models['leagues'].items():
        out['leagues'][div] = dict(
            idx={k: int(v) for k, v in m['idx'].items()},
            att=[float(x) for x in m['att']], dfn=[float(x) for x in m['dfn']],
            ha=float(m['ha']), b=float(m['b']), rho=float(m['rho']),
            n_matches=m['n_matches'], date_min=m['date_min'], date_max=m['date_max'])
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"Đã lưu {len(out['leagues'])} giải vào {path}")


def load_model(path):
    with open(path, encoding='utf-8') as f:
        o = json.load(f)
    if not o.get('team_map'):
        o['team_map'] = dict(DEFAULT_TEAM_MAP)
    else:
        merged = dict(DEFAULT_TEAM_MAP)
        merged.update(o['team_map'])
        o['team_map'] = merged
    for m in o['leagues'].values():
        m['att'] = np.array(m['att']); m['dfn'] = np.array(m['dfn'])
    return o


def _resolve_team_name(name, tm, idx_dict):
    """Chuẩn hóa tên đội qua team_map và khớp không phân biệt hoa thường nếu cần."""
    mapped = tm.get(name, DEFAULT_TEAM_MAP.get(name, name))
    if mapped in idx_dict:
        return mapped
    lower_map = {k.lower(): k for k in idx_dict}
    if mapped.lower() in lower_map:
        return lower_map[mapped.lower()]
    if name.lower() in lower_map:
        return lower_map[name.lower()]
    return mapped


def predict_match(models, div, home, away, max_goals=11, unknown_prior=(0.0, 0.0),
                  warn_unknown=True, strict=False):
    """Trả về λ, xác suất Trên/Dưới 2.5 bàn và 1X2.
    Tự động ánh xạ tên đội qua team_map + DEFAULT_TEAM_MAP.
    Đội chưa có trong model -> phát cảnh báo (nếu warn_unknown=True) hoặc báo lỗi (nếu strict=True)."""
    tm = models.get('team_map') or DEFAULT_TEAM_MAP
    if div not in models['leagues']:
        raise KeyError(f"Chưa có model cho giải '{div}'. Có: {list(models['leagues'])}")
    mod = models['leagues'][div]
    home = _resolve_team_name(home, tm, mod['idx'])
    away = _resolve_team_name(away, tm, mod['idx'])
    unknown = [t for t in (home, away) if t not in mod['idx']]
    lam, mu = lambdas(mod, home, away, unknown_prior=unknown_prior,
                      warn_unknown=warn_unknown, strict=strict)
    M = score_matrix(lam, mu, rho=mod['rho'], G=max_goals)
    tot = np.add.outer(np.arange(M.shape[0]), np.arange(M.shape[1]))
    over = M[tot > 2].sum()
    return dict(home=home, away=away, lam_home=float(lam), lam_away=float(mu),
                P_over25=float(over), P_under25=float(1 - over),
                P_H=float(np.tril(M, -1).sum()), P_D=float(np.trace(M)), P_A=float(np.triu(M, 1).sum()),
                unknown_teams=unknown, trained_until=models['meta']['ref_date'])


def add_h2h_feature(df, half_life_days=1095, min_meetings=2):
    """Thêm cột H2H_HomeAdv: trung bình điểm tương đối của đội chủ nhà hiện tại
    trong các lần CHÍNH 2 ĐỘI NÀY gặp nhau TRƯỚC ngày trận đó, có trọng số giảm dần theo thời gian.
    An toàn walk-forward: lọc nghiêm ngặt h[0] < r.Date (không dùng trận diễn ra cùng ngày).
    Trả về df có thêm cột 'H2H_HomeAdv' và 'H2H_N' (số lần gặp nhau trước đó)."""
    df = df.copy()
    df['Date'] = pd.to_datetime(df['Date'])
    df = df.sort_values('Date').reset_index(drop=True)
    pair_hist = {}  # (đội_A, đội_B) -> list (ngày, điểm_của_HomeTeam_trận_đó, HomeTeam_trận_đó)
    h2h_adv, h2h_n = [], []
    for _, r in df.iterrows():
        key = tuple(sorted([r.HomeTeam, r.AwayTeam]))
        hist = [h for h in pair_hist.get(key, []) if h[0] < r.Date]
        if len(hist) >= min_meetings:
            w = 0.5 ** ((r.Date - np.array([h[0] for h in hist])).astype('timedelta64[D]').astype(float) / half_life_days)
            vals = np.array([h[1] if h[2] == r.HomeTeam else -h[1] for h in hist])
            h2h_adv.append(float(np.average(vals, weights=w)))
        else:
            h2h_adv.append(0.0)
        h2h_n.append(len(hist))
        pts = 1.0 if r.FTR == 'H' else (-1.0 if r.FTR == 'A' else 0.0)
        pair_hist[key] = pair_hist.get(key, []) + [(r.Date, pts, r.HomeTeam)]
    df['H2H_HomeAdv'] = h2h_adv
    df['H2H_N'] = h2h_n
    return df


# ======================================================================
# IN-PLAY: dựng trạng thái trận đấu tại từng mốc phút (Kaggle Football Events)
#   events: id_odsp, time, event_type, event_type2, side, is_goal, ...
#   ginf:   id_odsp, date, league, season, ht, at, fthg, ftag, ...
# ======================================================================

def build_match_timeline(events, ginf, checkpoints=None):
    """Trả về bảng dài: mỗi dòng = (id_odsp, minute, score_diff, red_diff, ...)
    -> dùng để huấn luyện P(kết quả cuối | trạng thái tại phút `minute`).

    - Phản lưới nhà (event_type2==15): ĐÃ KIỂM CHỨNG bằng cột `text` trên dữ liệu thật rằng
      `side`/`event_team` trong dataset này luôn ghi đúng đội HƯỞNG LỢI (đối thủ của cầu thủ đá
      phản lưới), không phải đội có cầu thủ đá phản lưới -> KHÔNG cần đảo side.
    - Thẻ đỏ = event_type in {5 (2 vàng), 6 (đỏ thẳng)}.
    - Gộp tổng sự kiện trong cùng (id_odsp, minute) trước khi cumsum để tránh lỗi quicksort
      không ổn định làm mất bàn thắng/thẻ đỏ khi có nhiều sự kiện ở cùng 1 phút.
    - Không bắt buộc ginf phải có các cột tỷ lệ cược (odd_h, odd_d, odd_a).
    """
    if checkpoints is None:
        checkpoints = list(range(0, 91, 5))

    valid_ids = set(events['id_odsp']) & set(ginf['id_odsp'])
    ev = events[events['id_odsp'].isin(valid_ids)].copy()

    # --- Bàn thắng: dùng thẳng side, không đảo ---
    g = ev[ev['is_goal'] == 1].copy()
    g['h_goal'] = (g['side'] == 1).astype(int)
    g['a_goal'] = (g['side'] == 2).astype(int)

    # --- Thẻ đỏ (gồm 2 vàng) ---
    r = ev[ev['event_type'].isin([5, 6])].copy()
    r['h_red'] = (r['side'] == 1).astype(int)
    r['a_red'] = (r['side'] == 2).astype(int)

    # --- Gộp sự kiện theo (id_odsp, minute) trước khi cumsum để mỗi phút chỉ có 1 dòng duy nhất ---
    raw_ev = pd.concat([
        g[['id_odsp', 'time']].assign(h_goal=g['h_goal'], a_goal=g['a_goal'], h_red=0, a_red=0),
        r[['id_odsp', 'time']].assign(h_goal=0, a_goal=0, h_red=r['h_red'], a_red=r['a_red']),
    ], ignore_index=True).rename(columns={'time': 'minute'})

    if not raw_ev.empty:
        raw_ev['minute'] = raw_ev['minute'].astype(float)
        cum = (raw_ev.groupby(['id_odsp', 'minute'], as_index=False)[['h_goal', 'a_goal', 'h_red', 'a_red']]
               .sum()
               .sort_values(['id_odsp', 'minute']))
        for c in ['h_goal', 'a_goal', 'h_red', 'a_red']:
            cum[c] = cum.groupby('id_odsp')[c].cumsum()
    else:
        cum = pd.DataFrame(columns=['id_odsp', 'minute', 'h_goal', 'a_goal', 'h_red', 'a_red'])
        cum['minute'] = cum['minute'].astype(float)

    # --- Lưới mốc phút x trận, rồi merge_asof lấy trạng thái GẦN NHẤT trước đó ---
    match_ids = sorted(valid_ids)
    orig_checkpoint_dtype = np.asarray(checkpoints).dtype
    grid = pd.DataFrame({
        '_orig_order': np.arange(len(match_ids) * len(checkpoints)),
        'id_odsp': np.repeat(match_ids, len(checkpoints)),
        'minute': np.tile(np.asarray(checkpoints, dtype=float), len(match_ids))
    })
    grid_sorted = grid.sort_values('minute', kind='mergesort')
    cum_sorted = cum.sort_values('minute', kind='mergesort')
    state = pd.merge_asof(grid_sorted, cum_sorted, on='minute', by='id_odsp', direction='backward')
    state = state.sort_values('_orig_order').drop(columns=['_orig_order']).reset_index(drop=True)
    if np.issubdtype(orig_checkpoint_dtype, np.integer):
        state['minute'] = state['minute'].round().astype(int)

    for c in ['h_goal', 'a_goal', 'h_red', 'a_red']:
        state[c] = state[c].fillna(0).astype(int)
    state['score_diff'] = state['h_goal'] - state['a_goal']
    state['red_diff'] = state['h_red'] - state['a_red']

    # --- Gắn thông tin trận (các cột odd_h, odd_d, odd_a là tùy chọn, không bắt buộc) ---
    base_meta_cols = ['id_odsp', 'date', 'league', 'season', 'ht', 'at', 'fthg', 'ftag']
    opt_cols = [c for c in ['odd_h', 'odd_d', 'odd_a'] if c in ginf.columns]
    meta = ginf[ginf['id_odsp'].isin(valid_ids)][base_meta_cols + opt_cols].copy()
    meta['date'] = pd.to_datetime(meta['date'])
    meta['FTR'] = np.where(meta.fthg > meta.ftag, 'H', np.where(meta.fthg < meta.ftag, 'A', 'D'))
    out = state.merge(meta, on='id_odsp', how='left').sort_values(['id_odsp', 'minute']).reset_index(drop=True)
    return out


def validate_timeline(events, ginf):
    """Đối chiếu tỉ số tái tạo từ TOÀN BỘ events (không giới hạn phút) với fthg/ftag trong ginf.
    Trả về DataFrame các trận lệch (nên gần như trống nếu dữ liệu sạch)."""
    full = build_match_timeline(events, ginf, checkpoints=[999])  # 999 = không giới hạn thời gian
    full = full[full.minute == 999]
    mismatch = full[(full.h_goal != full.fthg) | (full.a_goal != full.ftag)]
    print(f"Tổng {len(full)} trận | Lệch tỉ số: {len(mismatch)} ({len(mismatch)/len(full):.2%})")
    if len(mismatch):
        print(mismatch[['id_odsp', 'ht', 'at', 'h_goal', 'fthg', 'a_goal', 'ftag', 'date']].head(15).to_string())
    return mismatch


def build_prematch_prior(ginf, start, step_days=7, **fit_kw):
    """Chạy Dixon-Coles walk-forward NGAY TRÊN ginf để lấy xác suất 1X2 TRƯỚC TRẬN
    cho từng trận — dùng làm feature 'prior sức mạnh đội' thuần thống kê cho mô hình in-play.
    ginf cần: id_odsp, date, league, ht, at, fthg, ftag. Trả về bảng có P_H_pre/P_D_pre/P_A_pre theo từng trận."""
    g = ginf.rename(columns={'date': 'Date', 'league': 'Div', 'ht': 'HomeTeam',
                             'at': 'AwayTeam', 'fthg': 'FTHG', 'ftag': 'FTAG'}).copy()
    g['Date'] = pd.to_datetime(g['Date'])
    g['FTR'] = np.where(g.FTHG > g.FTAG, 'H', np.where(g.FTHG < g.FTAG, 'A', 'D'))
    keep_id = ('id_odsp',) if 'id_odsp' in g.columns else ()
    res = walk_forward(g, start=start, step_days=step_days, keep=keep_id, **fit_kw)
    res = res.rename(columns={'P_H': 'P_H_pre', 'P_D': 'P_D_pre', 'P_A': 'P_A_pre',
                              'Lam_H': 'Lam_H_pre', 'Lam_A': 'Lam_A_pre'})
    if 'id_odsp' in res.columns:
        out = ginf[['id_odsp']].merge(
            res[['id_odsp', 'P_H_pre', 'P_D_pre', 'P_A_pre', 'Lam_H_pre', 'Lam_A_pre']].drop_duplicates('id_odsp'),
            on='id_odsp', how='left')
        return out[['id_odsp', 'P_H_pre', 'P_D_pre', 'P_A_pre', 'Lam_H_pre', 'Lam_A_pre']]
    out = ginf.copy()
    out['Date'] = pd.to_datetime(out['date'])
    out = out.merge(res[['Date', 'HomeTeam', 'AwayTeam', 'P_H_pre', 'P_D_pre', 'P_A_pre',
                         'Lam_H_pre', 'Lam_A_pre']],
                    left_on=['Date', 'ht', 'at'], right_on=['Date', 'HomeTeam', 'AwayTeam'], how='left')
    return out[['id_odsp', 'P_H_pre', 'P_D_pre', 'P_A_pre', 'Lam_H_pre', 'Lam_A_pre']]


def market_prior(odd_h, odd_d, odd_a):
    """Hàm tiện ích quy đổi bộ tỷ lệ tham chiếu (odd_h, odd_d, odd_a) sang xác suất chuẩn hóa tổng = 1.
    Lưu ý: Với mô hình phi cá cược (Sports Analytics), khuyến nghị sử dụng trực tiếp prior từ
    mô hình thống kê Dixon-Coles (predict_match / dc_models) thay vì tỷ lệ thị trường."""
    io = 1 / odd_h + 1 / odd_d + 1 / odd_a
    return {'P_H': (1 / odd_h) / io, 'P_D': (1 / odd_d) / io, 'P_A': (1 / odd_a) / io}


# Bộ đặc trưng V6 chuẩn mực cho mô hình phi cá cược (Pure Statistical Dixon-Coles + Time Decay)
FEATURES_V6_PURE_DC = [
    'minute',
    'score_diff',
    'score_x_time',
    'red_diff',
    'red_x_time_remain',
    'prior_H_decay',
    'prior_A_decay',
]

# Bộ đặc trưng V6 mở rộng thêm biến động cú sút trong 10 phút gần nhất
FEATURES_V6_PURE_DC_SHOTS = FEATURES_V6_PURE_DC + ['shots_roll_diff']

# Bộ đặc trưng V6 kết hợp hai nguồn prior (đã khử đa cộng tuyến qua biến hiệu số delta)
FEATURES_V6_DUAL = [
    'minute',
    'score_diff',
    'score_x_time',
    'red_diff',
    'red_x_time_remain',
    'prior_H_decay',
    'prior_A_decay',
    'delta_H_prior',
    'delta_A_prior',
]


def build_v6_features(df, use_market=False, include_shots=False):
    """Tạo bộ đặc trưng V6 khắc phục triệt để 3 vấn đề của V5:
    1. Loại bỏ đa cộng tuyến (Multicollinearity) gây đảo dấu hệ số P_A_pre.
    2. Triệt tiêu dần ảnh hưởng của Prior trước trận khi thời gian trôi về phút 90 (tránh Cliff Jumps).
    3. Bổ sung tương tác thời gian còn lại cho thẻ đỏ (`red_x_time_remain`), tùy chọn thêm `shots_roll_diff`.

    Mặc định `use_market=False` (dành cho mục đích phân tích thể thao phi cá cược, chỉ dùng P_H_pre và P_A_pre
    từ mô hình Dixon-Coles). Trả về (df_new, feature_names)."""
    out = df.copy()
    time_elapsed_frac = out['minute'].clip(0, 90) / 90.0
    time_remaining_frac = (90.0 - out['minute'].clip(0, 90)) / 90.0

    out['time_elapsed_frac'] = time_elapsed_frac
    out['time_remaining_frac'] = time_remaining_frac
    out['score_x_time'] = out['score_diff'] * time_elapsed_frac
    out['red_x_time_remain'] = out['red_diff'] * time_remaining_frac

    if use_market and 'P_H_pre_mkt' in out.columns and 'P_A_pre_mkt' in out.columns:
        out['delta_H_prior'] = out['P_H_pre'] - out['P_H_pre_mkt']
        out['delta_A_prior'] = out['P_A_pre'] - out['P_A_pre_mkt']
        out['prior_H_decay'] = out['P_H_pre_mkt'] * time_remaining_frac
        out['prior_A_decay'] = out['P_A_pre_mkt'] * time_remaining_frac
        feats = list(FEATURES_V6_DUAL)
    else:
        out['prior_H_decay'] = out['P_H_pre'] * time_remaining_frac
        out['prior_A_decay'] = out['P_A_pre'] * time_remaining_frac
        if 'P_H_pre_mkt' in out.columns and 'P_A_pre_mkt' in out.columns:
            out['delta_H_prior'] = out['P_H_pre'] - out['P_H_pre_mkt']
            out['delta_A_prior'] = out['P_A_pre'] - out['P_A_pre_mkt']
        else:
            out['delta_H_prior'] = 0.0
            out['delta_A_prior'] = 0.0
        feats = list(FEATURES_V6_PURE_DC)

    if include_shots and 'shots_roll_diff' in out.columns:
        feats.append('shots_roll_diff')
    return out, feats


def _predict_proba_from_clf_scaler(clf, scaler, X_2d):
    """Hỗ trợ suy luận với cả đối tượng scikit-learn hoặc dict JSON thuần NumPy."""
    if isinstance(scaler, dict):
        mean = np.asarray(scaler['mean'], dtype=float)
        scale = np.asarray(scaler['scale'], dtype=float)
        X_scaled = (np.asarray(X_2d, dtype=float) - mean) / scale
    else:
        X_scaled = scaler.transform(X_2d)

    if isinstance(clf, dict):
        classes = list(clf['classes'])
        coef = np.asarray(clf['coef'], dtype=float)
        intercept = np.asarray(clf['intercept'], dtype=float)
        logits = X_scaled @ coef.T + intercept
        logits = logits - np.max(logits, axis=1, keepdims=True)
        exp_logits = np.exp(logits)
        proba = exp_logits / np.sum(exp_logits, axis=1, keepdims=True)
        return classes, proba[0]

    proba = clf.predict_proba(X_scaled)[0]
    return [str(c) for c in clf.classes_], proba


def predict_live(clf, scaler, features, dc_models, div, home, away,
                 minute, score_diff, red_diff, extra_feature_fn=None, prior_override=None,
                 shots_roll_diff=0):
    """Suy luận tức thời cho MỘT trạng thái trận đấu đang diễn ra.
    Tương thích đồng thời với:
      - Mô hình Pure Dixon-Coles 6 đặc trưng (phi cá cược, khuyến nghị)
      - Mô hình V5 8 đặc trưng (inplay_v5.pkl)
      - Mô hình V6 (có suy giảm prior theo thời gian & tương tác thẻ đỏ theo thời gian còn lại)
      - Mô hình V6 mở rộng kèm `shots_roll_diff`
      - Mô hình nạp từ JSON thuần NumPy (không cần scikit-learn/joblib).
    """
    # 1. Lấy Dixon-Coles prior (thuần thống kê chuyên môn)
    dc_pre = predict_match(dc_models, div, home, away) if dc_models is not None else None

    # 2. Lấy prior ghi đè nếu có truyền vào, mặc định dùng chính Dixon-Coles prior
    mkt_pre = prior_override if prior_override is not None else dc_pre
    if dc_pre is None and mkt_pre is None:
        raise ValueError("Cần cung cấp dc_models (mô hình Dixon-Coles) hoặc prior_override.")

    p_h_dc = dc_pre['P_H'] if dc_pre is not None else mkt_pre['P_H']
    p_a_dc = dc_pre['P_A'] if dc_pre is not None else mkt_pre['P_A']
    p_d_dc = dc_pre.get('P_D', 1.0 - p_h_dc - p_a_dc) if dc_pre is not None else mkt_pre.get('P_D', 1.0 - p_h_dc - p_a_dc)
    p_h_mkt = mkt_pre['P_H']
    p_a_mkt = mkt_pre['P_A']

    time_elapsed_frac = minute / 90.0
    time_remaining_frac = max(0.0, min(90.0, 90.0 - minute)) / 90.0

    row_data = {
        'minute': minute,
        'score_diff': score_diff,
        'red_diff': red_diff,
        'shots_roll_diff': shots_roll_diff,
        'time_elapsed_frac': time_elapsed_frac,
        'time_remaining_frac': time_remaining_frac,
        'score_x_time': score_diff * time_elapsed_frac,
        'red_x_time_remain': red_diff * time_remaining_frac,
        'P_H_pre_mkt': p_h_mkt,
        'P_A_pre_mkt': p_a_mkt,
        'P_H_pre': p_h_dc,
        'P_D_pre': p_d_dc,
        'P_A_pre': p_a_dc,
        'delta_H_prior': p_h_dc - p_h_mkt,
        'delta_A_prior': p_a_dc - p_a_mkt,
        'prior_H_decay': (p_h_mkt if prior_override is not None else p_h_dc) * time_remaining_frac,
        'prior_A_decay': (p_a_mkt if prior_override is not None else p_a_dc) * time_remaining_frac,
    }

    if extra_feature_fn is not None:
        row_data.update(extra_feature_fn(row_data))

    row = pd.DataFrame([row_data])[list(features)]
    classes, proba = _predict_proba_from_clf_scaler(clf, scaler, row)
    return dict(zip(classes, [float(x) for x in proba])), (dc_pre or mkt_pre)


def clustered_logloss_diff(df, model_cols, baseline_cols, cluster_col='id_odsp',
                           outcome_col='FTR', labels=('A', 'D', 'H')):
    """Kiểm định chênh lệch Log Loss có gom cụm theo trận đấu (Cluster-Robust SE theo `id_odsp`).
    Khắc phục lỗi Pseudo-Replication (Mục 2.4): mỗi trận có 19 mốc phút tương quan chặt với nhau,
    nên phải tính trung bình chênh lệch log loss trên từng trận trước rồi mới chia cho sqrt(N_matches)."""
    idx_map = {l: i for i, l in enumerate(labels)}
    d = df.dropna(subset=list(model_cols) + list(baseline_cols) + [outcome_col]).copy()
    yi = d[outcome_col].map(idx_map).values
    p_mod = d[list(model_cols)].values
    p_base = d[list(baseline_cols)].values
    d['_ll_mod'] = -np.log(p_mod[np.arange(len(yi)), yi].clip(1e-12, 1.0))
    d['_ll_base'] = -np.log(p_base[np.arange(len(yi)), yi].clip(1e-12, 1.0))
    d['_diff'] = d['_ll_base'] - d['_ll_mod']  # dương = model_cols tốt hơn baseline_cols

    n_rows = len(d)
    se_naive = float(d['_diff'].std(ddof=1) / np.sqrt(n_rows)) if n_rows > 1 else np.nan

    if cluster_col is not None and cluster_col in d.columns:
        by_match = d.groupby(cluster_col)['_diff'].mean()
        n_clusters = len(by_match)
        mean_diff = float(by_match.mean())
        se_cluster = float(by_match.std(ddof=1) / np.sqrt(n_clusters)) if n_clusters > 1 else np.nan
    else:
        n_clusters = n_rows
        mean_diff = float(d['_diff'].mean())
        se_cluster = se_naive

    t_stat = mean_diff / se_cluster if (se_cluster and se_cluster > 0) else np.nan
    return dict(
        n_rows=n_rows,
        n_matches=n_clusters,
        ll_model=float(d['_ll_mod'].mean()),
        ll_baseline=float(d['_ll_base'].mean()),
        diff=mean_diff,
        se_cluster=se_cluster,
        se_naive=se_naive,
        n_sd=t_stat,
    )


def inplay_significance_by_minute(df, model_cols, market_cols, minute_col='minute',
                                  outcome_col='FTR', labels=('A', 'D', 'H'), min_n=50):
    """So log loss giữa 2 mô hình (model_cols vs market_cols/baseline_cols) tại TỪNG MỐC PHÚT,
    có kiểm định ý nghĩa thống kê (paired SE, gom cụm theo id_odsp nếu có nhiều dòng cùng trận ở 1 mốc phút).
    Trả về DataFrame: minute, n, ll_model, ll_mkt, diff (dương = mô hình 1 tốt hơn), se, n_sd, sig."""
    idx_map = {l: i for i, l in enumerate(labels)}
    rows = []
    for m, g in df.groupby(minute_col):
        if len(g) < min_n:
            continue
        yi = g[outcome_col].map(idx_map).values
        p_model = g[list(model_cols)].values
        p_mkt = g[list(market_cols)].values
        ll_model = -np.log(p_model[np.arange(len(yi)), yi].clip(1e-12, 1))
        ll_mkt = -np.log(p_mkt[np.arange(len(yi)), yi].clip(1e-12, 1))
        diff = ll_mkt - ll_model  # dương = model_cols tốt hơn
        if 'id_odsp' in g.columns and g['id_odsp'].nunique() < len(g):
            cluster_diff = pd.Series(diff).groupby(g['id_odsp'].values).mean()
            se = float(cluster_diff.std(ddof=1) / np.sqrt(len(cluster_diff)))
            n_eff = int(len(cluster_diff))
        else:
            se = float(diff.std(ddof=1) / np.sqrt(len(diff)))
            n_eff = int(len(g))
        rows.append(dict(minute=m, n=n_eff, ll_model=float(ll_model.mean()), ll_mkt=float(ll_mkt.mean()),
                         diff=float(diff.mean()), se=se))
    out = pd.DataFrame(rows).sort_values('minute').reset_index(drop=True)
    out['n_sd'] = out['diff'] / out['se'].replace(0, np.nan)
    out['sig'] = np.where(out['n_sd'] > 2, '+ mô hình tốt hơn',
                  np.where(out['n_sd'] < -2, '- baseline tốt hơn', ''))
    return out


def calibrate_proba(proba, calibration):
    """Áp một calibration (từ fit_calibration) lên MỘT dict xác suất thô {'A':..,'D':..,'H':..}.
    Trả về dict đã hiệu chỉnh, tổng vẫn =1."""
    labels, prob_cols = calibration['labels'], calibration['prob_cols']
    row = pd.DataFrame([{pc: proba[lab] for pc, lab in zip(prob_cols, labels)}])
    row_cal, cols_cal = apply_calibration(row, calibration)
    return dict(zip(labels, [float(x) for x in row_cal[cols_cal].values[0]]))


def _select_calibration(calib_by_minute, minute):
    """Chọn đúng bộ hiệu chỉnh cho `minute`.
    Khắc phục lỗi lỗ hổng số thực (ví dụ minute=15.5, 45.5), phút âm (minute <= 0),
    hoặc khoảng trống giữa các cửa sổ thời gian (không bao giờ rơi nhầm về cửa sổ cuối cùng)."""
    keys = list(calib_by_minute.keys())
    if not keys:
        raise ValueError("calib_by_minute trống!")

    # Nếu key là Tuple (cửa sổ khoảng thời gian)
    if isinstance(keys[0], tuple):
        sorted_windows = sorted(keys, key=lambda x: x[0])

        # Nếu phút nhỏ hơn hoặc bằng mốc đầu tiên (ví dụ minute <= 0)
        if minute <= sorted_windows[0][0]:
            return calib_by_minute[sorted_windows[0]]

        for (start, end) in sorted_windows:
            # Dùng khoảng nửa mở/đóng liên tục tránh lỗ hổng số thực (ví dụ 15.5)
            if start <= minute <= end or (start <= minute < end + 1.0):
                return calib_by_minute[(start, end)]

        # Nếu có khoảng trống lớn hơn 1 phút giữa các cửa sổ, chọn cửa sổ có biên gần nhất
        nearest_win = min(
            sorted_windows,
            key=lambda w: 0.0 if w[0] <= minute <= w[1] else min(abs(minute - w[0]), abs(minute - w[1]))
        )
        return calib_by_minute[nearest_win]

    # Định dạng cũ (số nguyên đơn)
    nearest = min(keys, key=lambda k: abs(k - minute))
    return calib_by_minute[nearest]


def calibrate_proba_smooth(proba_raw, calib_by_minute, minute):
    """Hiệu chỉnh xác suất có nội suy tuyến tính mượt (Smooth Linear Interpolation) giữa tâm các cửa sổ.
    Giải quyết triệt để hiện tượng 'Đứt gãy bậc thang' (Cliff Jumps +21% ở phút 75 -> 76) khi vẽ biểu đồ live."""
    keys = list(calib_by_minute.keys())
    if not keys:
        raise ValueError("calib_by_minute trống!")
    if len(keys) == 1:
        return calibrate_proba(proba_raw, calib_by_minute[keys[0]])

    if isinstance(keys[0], tuple):
        sorted_keys = sorted(keys, key=lambda x: x[0])
        anchors = [0.5 * (k[0] + k[1]) for k in sorted_keys]
    else:
        sorted_keys = sorted(keys)
        anchors = [float(k) for k in sorted_keys]

    if minute <= anchors[0]:
        return calibrate_proba(proba_raw, calib_by_minute[sorted_keys[0]])
    if minute >= anchors[-1]:
        return calibrate_proba(proba_raw, calib_by_minute[sorted_keys[-1]])

    for idx in range(len(anchors) - 1):
        t0, t1 = anchors[idx], anchors[idx + 1]
        if t0 <= minute <= t1:
            w = (minute - t0) / (t1 - t0) if t1 > t0 else 0.0
            p0 = calibrate_proba(proba_raw, calib_by_minute[sorted_keys[idx]])
            p1 = calibrate_proba(proba_raw, calib_by_minute[sorted_keys[idx + 1]])
            blended = {lab: (1.0 - w) * p0[lab] + w * p1[lab] for lab in p0}
            s = sum(blended.values())
            return {lab: float(v / s) for lab, v in blended.items()}

    return calibrate_proba(proba_raw, _select_calibration(calib_by_minute, minute))


def predict_live_calibrated(clf, scaler, features, dc_models, div, home, away,
                            minute, score_diff, red_diff, calib_by_minute,
                            extra_feature_fn=None, prior_override=None, smooth=False,
                            shots_roll_diff=0):
    """Như predict_live, nhưng ÁP LUÔN hiệu chỉnh (theo cửa sổ phút) lên xác suất đầu ra.
    smooth: nếu True, dùng nội suy tuyến tính mượt giữa các cửa sổ thời gian (calibrate_proba_smooth)
    để loại bỏ hoàn toàn bước nhảy bậc thang tại ranh giới phút 15->16 và 75->76."""
    proba_raw, pre = predict_live(clf, scaler, features, dc_models, div, home, away,
                                  minute, score_diff, red_diff, extra_feature_fn=extra_feature_fn,
                                  prior_override=prior_override, shots_roll_diff=shots_roll_diff)
    if smooth:
        proba_cal = calibrate_proba_smooth(proba_raw, calib_by_minute, minute)
    else:
        cal_selected = _select_calibration(calib_by_minute, minute)
        proba_cal = calibrate_proba(proba_raw, cal_selected)
    return proba_cal, proba_raw, pre


# ======================================================================
# XUẤT / NẠP MÔ HÌNH IN-PLAY DẠNG JSON (KHÔNG PHỤ THUỘC JOBLIB / SKLEARN)
# ======================================================================

def save_inplay_json(inplay_state, path):
    """Xuất toàn bộ trọng số mô hình in-play (clf, scaler, features, calib_by_minute) ra file JSON.
    Giải quyết triệt để rủi ro phụ thuộc phiên bản nhị phân joblib/scikit-learn khi triển khai."""
    clf = inplay_state['clf']
    scaler = inplay_state['scaler']
    calib_by_minute = inplay_state['calib_by_minute']

    clf_dict = clf if isinstance(clf, dict) else {
        'classes': [str(c) for c in clf.classes_],
        'coef': [[float(v) for v in row] for row in clf.coef_],
        'intercept': [float(v) for v in clf.intercept_],
    }
    scaler_dict = scaler if isinstance(scaler, dict) else {
        'mean': [float(v) for v in scaler.mean_],
        'scale': [float(v) for v in scaler.scale_],
    }

    calib_out = {}
    for k, cal_obj in calib_by_minute.items():
        key_str = f"{k[0]}-{k[1]}" if isinstance(k, tuple) else str(k)
        cal_entries = {}
        for lab, entry in cal_obj['cal'].items():
            method, m = entry[0], entry[1]
            clip = float(entry[2]) if len(entry) > 2 else 0.02
            if isinstance(m, dict):
                m_dict = {'coef': float(m['coef']), 'intercept': float(m['intercept'])}
            else:
                m_dict = {'coef': float(m.coef_[0][0]), 'intercept': float(m.intercept_[0])}
            cal_entries[lab] = [method, m_dict, clip]
        calib_out[key_str] = {
            'prob_cols': list(cal_obj['prob_cols']),
            'labels': list(cal_obj['labels']),
            'cal': cal_entries,
        }

    out = {
        'version': inplay_state.get('version', 'inplay_json_v1'),
        'meta': inplay_state.get('meta', {}),
        'features': list(inplay_state['features']),
        'clf': clf_dict,
        'scaler': scaler_dict,
        'calib_by_minute': calib_out,
    }
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"Đã xuất mô hình in-play sang JSON tại: {path}")


def load_inplay_json(path):
    """Nạp mô hình in-play từ file JSON (không cần joblib hay scikit-learn).
    Trả về dict có cấu trúc tương thích 100% với MatchTracker và predict_live_calibrated."""
    with open(path, encoding='utf-8') as f:
        data = json.load(f)

    calib_by_minute = {}
    for k_str, cal_obj in data['calib_by_minute'].items():
        if '-' in k_str:
            parts = k_str.split('-')
            key = (int(parts[0]), int(parts[1]))
        else:
            key = int(k_str)
        cal_entries = {}
        for lab, entry in cal_obj['cal'].items():
            cal_entries[lab] = (entry[0], entry[1], float(entry[2]))
        calib_by_minute[key] = {
            'prob_cols': cal_obj['prob_cols'],
            'labels': cal_obj['labels'],
            'cal': cal_entries,
        }

    data['calib_by_minute'] = calib_by_minute
    return data


class MatchTracker:
    """Theo dõi diễn biến xác suất trận đấu trực tiếp (Live Match Probability Tracker)
    phục vụ phân tích chuyên môn thể thao (không phục vụ mục đích cá cược).

    Ví dụ (dùng prior thống kê từ Dixon-Coles, mặc định):
        tr = MatchTracker(dc_models, inplay_state, div='E0', home='Man City', away='Sunderland')
        tr.add_goal('home', 9)
        tr.add_goal('away', 12)
        tr.query(50)                  # hỏi xác suất tại một phút bất kỳ, không cần có sự kiện mới
        tr.add_red('away', 66)
        print(tr.history())           # toàn bộ nhật ký xác suất qua từng sự kiện
    """

    def __init__(self, dc_models, inplay_state, div, home, away, odds=None,
                 smooth=False, extra_feature_fn=None, rolling_window=10):
        self.dc_models, self.div, self.home, self.away = dc_models, div, home, away
        self.clf = inplay_state['clf']; self.scaler = inplay_state['scaler']
        self.features = inplay_state['features']; self.calib_by_minute = inplay_state['calib_by_minute']
        self.prior_override = market_prior(*odds) if odds is not None else None
        self.smooth = smooth
        self.extra_feature_fn = extra_feature_fn
        self.rolling_window = rolling_window
        self.goals_home = self.goals_away = self.reds_home = self.reds_away = 0
        self.shots_home, self.shots_away = [], []
        self.log = []
        self._record(0, 'Trước trận')

    def _shots_roll_diff(self, minute):
        lo = minute - self.rolling_window
        sh = sum(1 for m in self.shots_home if lo < m <= minute)
        sa = sum(1 for m in self.shots_away if lo < m <= minute)
        return sh - sa

    def _state(self):
        return self.goals_home - self.goals_away, self.reds_home - self.reds_away

    def _validate_minute(self, minute):
        if minute < 0:
            raise ValueError(f"Số phút không hợp lệ ({minute}). Phút trận đấu phải >= 0.")
        if self.log and minute < self.log[-1]['minute']:
            warnings.warn(
                f"Phút mới nhập ({minute}) nhỏ hơn mốc sự kiện trước đó ({self.log[-1]['minute']}).",
                UserWarning, stacklevel=3
            )

    def _record(self, minute, event_label):
        self._validate_minute(minute)
        sd, rd = self._state()
        shots_diff = self._shots_roll_diff(minute)
        proba_cal, proba_raw, pre = predict_live_calibrated(
            self.clf, self.scaler, self.features, self.dc_models, self.div, self.home, self.away,
            minute, sd, rd, self.calib_by_minute,
            extra_feature_fn=self.extra_feature_fn,
            prior_override=self.prior_override,
            smooth=self.smooth,
            shots_roll_diff=shots_diff)
        row = dict(minute=minute, su_kien=event_label, ty_so=f"{self.goals_home}-{self.goals_away}",
                   score_diff=sd, red_diff=rd,
                   P_home=round(proba_cal['H'], 4), P_hoa=round(proba_cal['D'], 4),
                   P_away=round(proba_cal['A'], 4))
        self.log.append(row)
        return row

    def add_shot(self, side, minute, is_goal=False):
        """Ghi nhận một cú sút (tùy chọn kèm bàn thắng) để cập nhật `shots_roll_diff`."""
        if side not in ('home', 'away'):
            raise ValueError("side phải là 'home' hoặc 'away'")
        if side == 'home':
            self.shots_home.append(minute)
            if is_goal:
                self.goals_home += 1
        else:
            self.shots_away.append(minute)
            if is_goal:
                self.goals_away += 1
        label = f"BÀN THẮNG ({self.home if side=='home' else self.away})" if is_goal else f"CÚ SÚT ({self.home if side=='home' else self.away})"
        return self._record(minute, label)

    def add_goal(self, side, minute):
        if side not in ('home', 'away'):
            raise ValueError("side phải là 'home' hoặc 'away'")
        if side == 'home':
            self.goals_home += 1
        else:
            self.goals_away += 1
        return self._record(minute, f"BÀN THẮNG ({self.home if side=='home' else self.away})")

    def add_red(self, side, minute):
        if side not in ('home', 'away'):
            raise ValueError("side phải là 'home' hoặc 'away'")
        if side == 'home':
            self.reds_home += 1
        else:
            self.reds_away += 1
        return self._record(minute, f"THẺ ĐỎ ({self.home if side=='home' else self.away})")

    def query(self, minute):
        """Xem xác suất tại một thời điểm bất kỳ, KHÔNG có sự kiện mới xảy ra."""
        return self._record(minute, '(hỏi, không có sự kiện mới)')

    def history(self):
        return pd.DataFrame(self.log)


# Mã vị trí cho event_type==8 (đá phạt được hưởng) — ĐÃ KIỂM CHỨNG bằng text thật, KHÁC HẲN
# bộ mã dùng cho cú sút (event_type==1). Dữ liệu thật chỉ có {1,2,4,5,19}, trùng 4 mã đầu của
# dictionary.txt gốc (1=Attacking half, 2=Defensive half, 4=Left wing, 5=Right wing, 19=Not recorded).
NEAR_BOX_LOCATIONS = {1}  # 1 = Attacking half (phần sân đối phương)


def build_match_timeline_v2(events, ginf, checkpoints=None, rolling_window=10, max_subs=3):
    """Mở rộng build_match_timeline: thêm thay người còn lại, thẻ vàng, cú sút & đá phạt nguy
    hiểm trong `rolling_window` phút gần nhất.
    Đã sửa triệt để:
      1. Lỗi xáo trộn thứ tự dòng (Row Scrambling) trong `_asof_at_fixed` bằng `_orig_order`.
      2. Lỗi mất sự kiện xảy ra cùng phút trong cùng một trận đấu (gộp sum theo ['id_odsp', 'minute'] trước khi cumsum).
      3. Lỗi cắt biên tại phút 0 (`past_minutes = now_minutes - rolling_window` không chặn dưới tại 0).
    """
    if checkpoints is None:
        checkpoints = list(range(0, 91, 5))
    base = build_match_timeline(events, ginf, checkpoints=checkpoints)

    valid_ids = set(base['id_odsp'])
    ev = events[events['id_odsp'].isin(valid_ids)].copy()

    def _cum_by_side(sub_ev, col_h, col_a):
        if sub_ev.empty:
            empty_df = pd.DataFrame(columns=['id_odsp', 'minute', col_h, col_a])
            empty_df['minute'] = empty_df['minute'].astype(float)
            return empty_df
        c = sub_ev[['id_odsp', 'time']].copy()
        c[col_h] = (sub_ev['side'] == 1).astype(int)
        c[col_a] = (sub_ev['side'] == 2).astype(int)
        c = c.rename(columns={'time': 'minute'})
        c['minute'] = c['minute'].astype(float)
        # Gộp tổng theo (id_odsp, minute) trước khi cumsum để tránh lỗi trùng phút khi merge_asof
        c = (c.groupby(['id_odsp', 'minute'], as_index=False)[[col_h, col_a]]
             .sum()
             .sort_values(['id_odsp', 'minute']))
        for col in [col_h, col_a]:
            c[col] = c.groupby('id_odsp')[col].cumsum()
        return c

    def _asof_at_fixed(cum_df, at_minutes, cols, base_df):
        """Khắc phục lỗi xáo trộn index bằng cách lưu index gốc trước khi merge."""
        if cum_df.empty:
            return pd.DataFrame({c: np.zeros(len(base_df), dtype=int) for c in cols})
        g = pd.DataFrame({
            '_orig_order': np.arange(len(base_df)),
            'id_odsp': base_df['id_odsp'].values,
            'minute': np.asarray(at_minutes, dtype=float)
        })
        g_sorted = g.sort_values('minute', kind='mergesort')
        cum_sorted = cum_df.sort_values('minute', kind='mergesort')
        m = pd.merge_asof(g_sorted, cum_sorted, on='minute', by='id_odsp', direction='backward')
        # Sắp xếp trả lại đúng vị trí ban đầu của base_df
        m_restored = m.sort_values('_orig_order').reset_index(drop=True)
        for c in cols:
            m_restored[c] = m_restored[c].fillna(0).astype(int)
        return m_restored[cols]

    # Thay người
    sub_ev = ev[ev['event_type'] == 7]
    cum_subs = _cum_by_side(sub_ev, 'subs_h', 'subs_a')
    subs_now = _asof_at_fixed(cum_subs, base['minute'].values, ['subs_h', 'subs_a'], base)
    base['subs_left_h'] = (max_subs - subs_now['subs_h']).clip(lower=0).values
    base['subs_left_a'] = (max_subs - subs_now['subs_a']).clip(lower=0).values
    base['subs_left_diff'] = base['subs_left_h'] - base['subs_left_a']

    # Thẻ vàng
    yel_ev = ev[ev['event_type'] == 4]
    cum_yel = _cum_by_side(yel_ev, 'yel_h', 'yel_a')
    yel_now = _asof_at_fixed(cum_yel, base['minute'].values, ['yel_h', 'yel_a'], base)
    base['yellow_diff'] = (yel_now['yel_h'] - yel_now['yel_a']).values

    now_minutes = base['minute'].values.astype(float)
    past_minutes = now_minutes - float(rolling_window)

    def _add_rolling_diff(sub_ev, prefix):
        cum_df = _cum_by_side(sub_ev, f'{prefix}_h', f'{prefix}_a')
        now_df = _asof_at_fixed(cum_df, now_minutes, [f'{prefix}_h', f'{prefix}_a'], base)
        past_df = _asof_at_fixed(cum_df, past_minutes, [f'{prefix}_h', f'{prefix}_a'], base)
        base[f'{prefix}_roll_h'] = (now_df[f'{prefix}_h'] - past_df[f'{prefix}_h']).values
        base[f'{prefix}_roll_a'] = (now_df[f'{prefix}_a'] - past_df[f'{prefix}_a']).values
        base[f'{prefix}_roll_diff'] = base[f'{prefix}_roll_h'] - base[f'{prefix}_roll_a']

    # Cú sút, Sút trúng đích, Phạt góc & Đá phạt nguy hiểm trong rolling_window
    _add_rolling_diff(ev[ev['event_type'] == 1], 'shots')
    if 'shot_outcome' in ev.columns:
        _add_rolling_diff(ev[(ev['event_type'] == 1) & (ev['shot_outcome'] == 1)], 'sot')
    else:
        base['sot_roll_h'] = base['sot_roll_a'] = base['sot_roll_diff'] = 0
    _add_rolling_diff(ev[ev['event_type'] == 2], 'corners')
    _add_rolling_diff(ev[(ev['event_type'] == 8) & (ev['location'].isin(NEAR_BOX_LOCATIONS))], 'fk_near')

    # Phạt đền tích lũy (event_type == 11)
    cum_pens = _cum_by_side(ev[ev['event_type'] == 11], 'pen_h', 'pen_a')
    pens_now = _asof_at_fixed(cum_pens, now_minutes, ['pen_h', 'pen_a'], base)
    base['pens_diff'] = (pens_now['pen_h'] - pens_now['pen_a']).values

    return base
