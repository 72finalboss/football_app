"""The charts of the process, drawn from the steps' saved results. `vi=True` gives the Vietnamese labels of the notebook."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import MaxNLocator, PercentFormatter  # noqa: E402

from process.common import REPORTS  # noqa: E402

HOME, DRAW, AWAY = "#137A4B", "#C98A1B", "#2566AE"  # one colour per result in every chart (passes the colour-blind check)
INK, MUTED, GRID, ACCENT = "#10201B", "#5F6B66", "#E3E6E4", "#B4530A"

plt.rcParams.update({
    "font.size": 10, "text.color": INK, "axes.labelcolor": MUTED, "axes.edgecolor": GRID, "axes.titlesize": 11,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8, "xtick.color": MUTED,
    "ytick.color": MUTED, "legend.frameon": False, "figure.facecolor": "white", "savefig.dpi": 130,
})  # fmt: skip

DIVISIONS = {
    "E0": "Premier League", "E1": "Championship", "E2": "League One", "SC0": "Scotland 1", "SC1": "Scotland 2", "D1": "Bundesliga",
    "D2": "2. Bundesliga", "I1": "Serie A", "I2": "Serie B", "SP1": "La Liga", "SP2": "La Liga 2", "F1": "Ligue 1", "F2": "Ligue 2",
    "N1": "Eredivisie", "B1": "Belgium 1", "P1": "Portugal 1", "T1": "Turkey 1", "G1": "Greece 1",
}  # fmt: skip


def season_label(year: int) -> str:
    return f"{year % 100:02d}/{(year + 1) % 100:02d}"


def save(fig: Figure, name: str) -> str:
    """Write `reports/process/img/<name>.png`; the return value is its path as the reports link it."""
    path = REPORTS / "img" / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", metadata={"Software": None})
    plt.close(fig)
    return Path("img", path.name).as_posix()


def goals_against_poisson(goals: dict[str, Any], vi: bool = False) -> Figure:
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.4), sharey=True, layout="constrained")
    names = ("Bàn đội nhà", "Bàn đội khách") if vi else ("Home goals", "Away goals")
    for ax, side, name, colour in zip(axes, ("home", "away"), names, (HOME, AWAY), strict=True):
        g = goals[side]
        x = range(len(g["actual"]))
        ax.bar(x, g["actual"], width=0.6, color=colour, label="Thực tế" if vi else "Matches")
        ax.plot(x, g["poisson"], "o", color=INK, ms=6, mec="white", mew=1.2, label="Poisson, cùng trung bình" if vi else "Poisson with the same mean")
        ax.set_title(f"{name}: {'trung bình' if vi else 'mean'} {g['mean']:.2f}, {'phương sai' if vi else 'variance'} {g['var']:.2f}")
        ax.set_xlabel("Số bàn trong một trận" if vi else "Goals in a match")
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.grid(axis="x", visible=False)
        ax.legend()
    return fig


def results_by_season(seasons: dict[str, Any], vi: bool = False) -> Figure:
    years = sorted(int(y) for y in seasons)
    fig, ax = plt.subplots(figsize=(9.5, 3.8), layout="constrained")
    names = ("Chủ thắng", "Hòa", "Khách thắng") if vi else ("Home win", "Draw", "Away win")
    ax.axvspan(2019.75, 2020.5, color="#EFE7D3", lw=0)
    ax.text(2020.12, 0.485, "COVID-19", ha="center", fontsize=8.5, color=MUTED)
    for k, (name, colour) in enumerate(zip(names, (HOME, DRAW, AWAY), strict=True)):
        v = [seasons[str(y)]["HDA"][k] for y in years]
        ax.plot(years, v, color=colour, lw=2)
        ax.text(years[-1] + 0.25, v[-1], f"{name} {v[-1]:.0%}", color=INK, va="center", fontsize=9)
    ax.set(xlim=(years[0] - 0.3, years[-1] + 4.2), ylim=(0.2, 0.5), title="Kết quả theo mùa giải (trục dọc bắt đầu từ 20%)" if vi else "Results by season (vertical axis starts at 20%)")
    ax.set_xticks(years[::3], [season_label(y) for y in years[::3]])
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.grid(axis="x", visible=False)
    return fig


def draws_by_division(divisions: dict[str, Any], vi: bool = False) -> Figure:
    order = sorted(divisions, key=lambda d: -divisions[d]["HDA_train"][1])
    fig, ax = plt.subplots(figsize=(9.5, 5), layout="constrained")
    for i, d in enumerate(order):
        p, n = divisions[d]["HDA_train"][1], divisions[d]["n_train"]
        half = 1.96 * math.sqrt(p * (1 - p) / n)
        ax.plot([p - half, p + half], [i, i], color=DRAW, lw=2)
        ax.plot(p, i, "o", color=DRAW, ms=7, label=("Train 2005–2014 (khoảng tin cậy 95%)" if vi else "Training 2005–2014 (95% interval)") if i == 0 else None)
        ax.plot(divisions[d]["HDA_test"][1], i, "o", mfc="white", mec=INK, mew=1.5, ms=7, label=("Test 2016–2026" if i == 0 else None))
    ax.set_yticks(range(len(order)), [DIVISIONS[d] for d in order])
    ax.set_title("Tỷ lệ hòa theo hạng đấu" if vi else "Share of draws by division")
    ax.xaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper right")
    return fig


def shot_recording(means: dict[str, Any], jumps: list[dict[str, Any]], vi: bool = False, top: int = 8) -> Figure:
    fig, axes = plt.subplots(2, top // 2, figsize=(9.5, 4.8), layout="constrained")
    words = {"shots": "sút" if vi else "shots", "sot": "sút trúng đích" if vi else "on target"}
    for ax, j in zip(axes.flat, jumps[:top], strict=True):
        seasons = {int(y): v[j["stat"]] for y, v in means[j["division"]].items()}
        years = sorted(seasons)
        ax.plot(years, [seasons[y] if seasons[y] else math.nan for y in years], color=INK, lw=1.6)
        ax.axvline(j["season"] - 0.5, color=ACCENT, lw=1)
        ax.set_title(f"{DIVISIONS[j['division']]}\n{words[j['stat']]}, {season_label(j['season'])}: {j['change']:+.0%}", fontsize=9)
        ax.set_xticks([2005, 2015, 2025], ["05/06", "15/16", "25/26"], fontsize=8)
        ax.tick_params(axis="y", labelsize=8)
        ax.grid(axis="x", visible=False)
    fig.suptitle(
        "Số cú sút trung bình mỗi đội mỗi trận: 8 bước nhảy lớn nhất (trục dọc không bắt đầu từ 0)" if vi
        else "Average per team and match: the 8 largest jumps (vertical axes do not start at 0)", fontsize=10, x=0.01, ha="left",
    )  # fmt: skip
    return fig


BANDS = [*range(9), "stoppage_1h", *range(9, 18), "stoppage_2h"]


def goal_timing(live: dict[str, Any], vi: bool = False) -> Figure:
    fig, ax = plt.subplots(figsize=(9.5, 3.8), layout="constrained")
    x = range(len(BANDS))
    n = {k: live[k]["goals"] for k in ("espn", "statsbomb")}
    word = "bàn" if vi else "goals"
    ax.bar(x, live["espn"]["share_by_band"], width=0.7, color="#D8C9A3", label=f"ESPN ({n['espn']:,} {word})")
    ax.plot(x, live["statsbomb"]["share_by_band"], "o", color=INK, ms=6, mec="white", mew=1.2, label=f"StatsBomb ({n['statsbomb']:,} {word})")
    ax.set_xticks(x, [b if isinstance(b, str) else f"{5 * b}'" for b in ("45'+" if b == "stoppage_1h" else "90'+" if b == "stoppage_2h" else b for b in BANDS)], fontsize=8)
    ax.set_title("Bàn thắng rơi vào phút nào: hai nguồn khớp nhau, trừ bù giờ" if vi else "When goals are scored: the two sources agree, except in stoppage time")
    ax.set_xlabel("Đầu mỗi khoảng 5 phút; 45'+ và 90'+ là bù giờ" if vi else "Start of each 5-minute band; 45'+ and 90'+ are stoppage time")
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left")
    return fig


def stoppage_by_competition(rows: list[dict[str, Any]], vi: bool = False) -> Figure:
    fig, ax = plt.subplots(figsize=(9.5, 6.6), layout="constrained")
    rows = sorted(rows, key=lambda r: r["mean"])
    for i, r in enumerate(rows):
        ax.plot([r["mean"] - 1.96 * r["se"], r["mean"] + 1.96 * r["se"]], [i, i], color=AWAY, lw=2)
        ax.plot(r["mean"], i, "o", color=AWAY, ms=6)
    ax.set_yticks(range(len(rows)), [r["name"] for r in rows], fontsize=8)
    ax.set_title("Bù giờ hiệp hai trung bình (phút), khoảng tin cậy 95%" if vi else "Average second-half stoppage time (minutes), 95% interval")
    ax.grid(axis="y", visible=False)
    return fig


BEST, APP, ODDS = "#6D3FA8", "#009688", ACCENT  # one colour per forecaster (passes the colour-blind check)
MODELS = {
    "multinomial_logistic+app_prior": ("Logistic + app's expected goals", "Logistic + λ của ứng dụng"),
    "xgboost+app_prior": ("XGBoost + app's expected goals", "XGBoost + λ của ứng dụng"),
    "app_prior": ("The app's own model", "Mô hình của ứng dụng"),
    "poisson_regression_dc": ("Poisson regression", "Hồi quy Poisson"),
    "ordered_logit": ("Ordered logit", "Logit thứ bậc"),
    "multinomial_logistic": ("Logistic regression", "Hồi quy logistic"),
    "mlp_neural_net": ("Neural network", "Mạng nơ-ron"),
    "xgboost": ("XGBoost", "XGBoost"),
    "random_forest": ("Random forest", "Rừng ngẫu nhiên"),
    "elo_only": ("Logistic on Elo gap only", "Logistic chỉ với chênh lệch Elo"),
    "k_nearest_neighbours": ("k nearest neighbours", "k láng giềng gần nhất"),
    "gaussian_naive_bayes": ("Naive Bayes", "Naive Bayes"),
    "base_rates": ("Always the base rates", "Luôn đoán tỷ lệ nền"),
    "closing_odds": ("Bookmakers' closing odds", "Tỷ lệ cược đóng cửa"),
}


def model_ranking(models: dict[str, Any], vi: bool = False) -> Figure:
    """How far each model's log-loss is behind the best trained model, on the same matches."""
    shown = [m for m in sorted(models, key=lambda m: models[m]["behind_best"]["gain"]) if models[m]["behind_best"]["gain"] < 0.02]
    fig, ax = plt.subplots(figsize=(9.5, 4.4), layout="constrained")
    for i, m in enumerate(shown):
        gap, se = models[m]["behind_best"]["gain"], models[m]["behind_best"]["se"]
        colour = {"multinomial_logistic+app_prior": BEST, "app_prior": APP, "closing_odds": ODDS}.get(m, MUTED)
        ax.plot([gap - 1.96 * se, gap + 1.96 * se], [i, i], color=colour, lw=2)
        ax.plot(gap, i, "o", color=colour, ms=7)
        ax.text(0.0135, i, f"{models[m]['scores']['log_loss']:.4f}", va="center", fontsize=9)
    ax.axvline(0, color=GRID, lw=1.5, zorder=0)
    ax.set_yticks(range(len(shown)), [MODELS[m][vi] for m in shown])
    ax.set_xlim(right=0.0155)
    ax.invert_yaxis()
    ax.set_title("Log-loss trên tập test so với mô hình tốt nhất (bên phải là kém hơn)" if vi else "Test log-loss against the best trained model (right is worse)")
    ax.set_xlabel("Chênh lệch log-loss và khoảng tin cậy 95%; cột số là log-loss" if vi else "Difference in log-loss with 95% interval; the numbers are the log-loss itself")
    ax.grid(axis="y", visible=False)
    return fig


def reliability(models: dict[str, Any], vi: bool = False) -> Figure:
    fig, axes = plt.subplots(1, 3, figsize=(9.5, 3.7), layout="constrained")
    names = ("Chủ thắng", "Hòa", "Khách thắng") if vi else ("Home win", "Draw", "Away win")
    series = (("multinomial_logistic+app_prior", BEST, "o"), ("app_prior", APP, "s"), ("closing_odds", ODDS, "D"))
    for ax, result, title in zip(axes, ("home", "draw", "away"), names, strict=True):
        ends = []
        for m, colour, marker in series:
            groups = models[m]["by_result"][result]["groups"]
            x = [g["predicted"] for g in groups]
            ax.vlines(x, [g["low"] for g in groups], [g["high"] for g in groups], color=colour, lw=1.2)
            ax.plot(x, [g["observed"] for g in groups], marker, color=colour, ms=5, mec="white", mew=0.8, label=MODELS[m][vi])
            ends += [v for g in groups for v in (g["predicted"], g["low"], g["high"])]
        low, high = min(ends) - 0.01, max(ends) + 0.01
        ax.plot([low, high], [low, high], color=MUTED, lw=1, ls="--", zorder=0)
        ax.set(xlim=(low, high), ylim=(low, high), title=title, aspect="equal")
        ax.xaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    axes[0].set_ylabel("Tần suất thực tế" if vi else "How often it happened")
    axes[1].set_xlabel("Xác suất dự đoán (10 nhóm bằng nhau); đường đứt là hoàn hảo" if vi else "Predicted probability (10 equal groups); the dashed line is perfect")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center", ncols=3)
    return fig


ABLATION_VI = {
    "no_shot_features": "Bỏ 8 đặc trưng cú sút", "train_on_complete_rows": "Chỉ học từ trận đủ dữ liệu", "no_missing_flags": "Bỏ cờ báo thiếu",
    "division_one_hot": "Thêm hạng đấu (18 cột 0/1)", "league_relative_shots": "Chia cú sút cho trung bình của giải",
    "drop_6_correlated": "Bỏ 1 cột trong mỗi cặp |r| > 0,8", "division_median_fill": "Điền trung vị theo hạng đấu",
    "mean_fill": "Điền trung bình thay vì trung vị", "no_scaling": "Không chuẩn hóa", "raw_inconsistent_shots": "Giữ 6 dòng cú sút vô lý",
}  # fmt: skip


def ablation(variants: dict[str, Any], vi: bool = False) -> Figure:
    fig, ax = plt.subplots(figsize=(9.5, 4.6), layout="constrained")
    order = sorted(variants, key=lambda v: variants[v]["test"]["gain"])
    for i, v in enumerate(order):
        for split, dy, face, label in (("test", -0.14, INK, "Test 2016–2026"), ("validation", 0.18, "white", "Validation 2014–2016")):
            gain, se = variants[v][split]["gain"], variants[v][split]["se"]
            ax.plot([gain - 1.96 * se, gain + 1.96 * se], [i + dy, i + dy], color=INK if split == "test" else MUTED, lw=1.5)
            ax.plot(gain, i + dy, "o", mfc=face, mec=INK, ms=6, label=label if i == 0 else None)
    ax.axvline(0, color=ACCENT, lw=1, zorder=0)
    ax.set_yticks(range(len(order)), [ABLATION_VI[v] if vi else variants[v]["change"] for v in order])
    ax.invert_yaxis()
    ax.set_title("Thay một bước tiền xử lý: bên trái vạch là kém đi" if vi else "Changing one preprocessing choice: left of the line is worse")
    ax.set_xlabel("Thay đổi log-loss (dương là tốt hơn), khoảng tin cậy 95%" if vi else "Gain in log-loss (positive is better), 95% interval")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower left")
    return fig


def missing_values(columns: dict[str, Any], vi: bool = False) -> Figure:
    """Share of missing values per column and split, home and away columns averaged (they hardly differ)."""
    names = [n.removeprefix("home_") for n in columns if n.startswith("home_") and columns[n]["missing"]["train"] > 0]
    fig, ax = plt.subplots(figsize=(9.5, 2.9), layout="constrained")
    splits = (("train", "Train 2005–2014" if vi else "Training 2005–2014", INK), ("validation", "Validation 2014–2016", MUTED), ("test", "Test 2016–2026", "#D8C9A3"))
    for k, (split, label, colour) in enumerate(splits):
        v = [(columns[f"home_{n}"]["missing"][split] + columns[f"away_{n}"]["missing"][split]) / 2 for n in names]
        x = [i + (k - 1) * 0.27 for i in range(len(names))]
        ax.bar(x, v, width=0.25, color=colour, label=label)
        for xi, value in zip(x, v, strict=True):
            ax.text(xi, value + 0.008, f"{value:.0%}", ha="center", fontsize=8)
    ax.set_xticks(range(len(names)), names)
    ax.set_ylim(top=0.58)
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.set_title("Tỷ lệ giá trị thiếu theo cột" if vi else "Share of missing values by column")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper right", ncols=3, fontsize=9)
    return fig


def elo_and_results(tenths: list[dict[str, Any]], vi: bool = False) -> Figure:
    fig, ax = plt.subplots(figsize=(9.5, 3.8), layout="constrained")
    names = ("Chủ thắng", "Hòa", "Khách thắng") if vi else ("Home win", "Draw", "Away win")
    x = [t["mean_gap"] for t in tenths]
    for k, (name, colour) in enumerate(zip(names, (HOME, DRAW, AWAY), strict=True)):
        v = [t["HDA"][k] for t in tenths]
        ax.plot(x, v, "o-", color=colour, lw=2, ms=6, mec="white", mew=1)
        ax.text(x[-1] + 12, v[-1], name, color=INK, va="center", fontsize=9)
    ax.set_xlim(right=x[-1] + 95)
    ax.set_ylim(bottom=0)
    ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
    ax.set_title("Kết quả theo chênh lệch Elo, tập train (10 nhóm bằng nhau)" if vi else "Results by Elo gap, training matches (10 equal groups)")
    ax.set_xlabel("Elo đội nhà trừ Elo đội khách" if vi else "Home Elo minus away Elo")
    ax.grid(axis="x", visible=False)
    return fig


HISTOGRAMS = {
    "home_gf5": ("Goals scored, last 5", "Bàn ghi, 5 trận"), "home_pts20": ("Points, last 20", "Điểm, 20 trận"),
    "home_shots20_for": ("Shots, last 20", "Cú sút, 20 trận"), "home_sot20_for": ("Shots on target, last 20", "Sút trúng đích, 20 trận"),
    "elo_diff": ("Elo gap, home minus away", "Chênh lệch Elo, nhà trừ khách"), "home_log_rest_days": ("Rest days (log scale)", "Ngày nghỉ (thang log)"),
    "home_season_matches": ("Matches this season", "Số trận đã đá mùa này"), "div_prev_draw_rate": ("Division's draws, last season", "Tỷ lệ hòa của giải, mùa trước"),
}  # fmt: skip
REST_DAYS = (3, 7, 14, 30, 90)


def feature_histograms(distributions: dict[str, Any], vi: bool = False) -> Figure:
    """The home team's columns and the two per match, training against test; each panel has its own vertical scale."""
    fig, axes = plt.subplots(2, 4, figsize=(9.5, 4.9), layout="constrained")
    for ax, (column, names) in zip(axes.flat, HISTOGRAMS.items(), strict=True):
        d = distributions[column]
        edges = d["edges"]
        gap = 0.06 * (edges[1] - edges[0])
        ax.bar(edges[:-1], d["train"]["share"], width=edges[1] - edges[0] - gap, align="edge", color="#D8C9A3", label="Train 2005–2014" if vi else "Training 2005–2014")
        ax.stairs(d["test"]["share"], edges, color=INK, lw=1.4, label="Test 2016–2026")
        means = [d[k]["mean"] for k in ("train", "test")]
        word = "trung bình" if vi else "mean"
        if column == "home_log_rest_days":  # back from the logarithm to days
            word, shown = "trung bình nhân" if vi else "geometric mean", [f"{math.expm1(m):.1f}" for m in means]
        else:
            shown = [f"{m:.1%}" if column == "div_prev_draw_rate" else f"{m:.0f}".replace("-", "−") if column == "elo_diff" else f"{m:.2f}" for m in means]
        ax.set_title(f"{names[vi]}\n{word} {' → '.join(shown)}", fontsize=8.5)
        ax.yaxis.set_major_locator(MaxNLocator(5, steps=[1, 2, 5, 10]))
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.tick_params(labelsize=8)
        ax.grid(axis="x", visible=False)
        if column == "home_log_rest_days":
            ax.set_xticks([math.log1p(n) for n in REST_DAYS], [str(n) for n in REST_DAYS])
        if column == "div_prev_draw_rate":
            ax.xaxis.set_major_formatter(PercentFormatter(1, 0))
    fig.supylabel("Tỷ lệ số trận" if vi else "Share of matches", fontsize=9, color=MUTED)
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles[::-1], labels[::-1], loc="outside lower center", ncols=2)
    return fig


CORRELATION = LinearSegmentedColormap.from_list("correlation", [AWAY, "#F1F1EF", ACCENT])  # blue: opposite, grey: unrelated, orange: together


def correlation_heatmap(correlation: dict[str, Any], vi: bool = False) -> Figure:
    """Each column with those before it (the other half would be the mirror image); pairs above 0.8 are outlined."""
    names, r = correlation["columns"], correlation["r"]
    n = len(names)
    fig, ax = plt.subplots(figsize=(9.5, 8.6), layout="constrained")
    shown = [[r[i][j] if j < i else math.nan for j in range(n)] for i in range(n)]
    image = ax.pcolormesh(shown, cmap=CORRELATION, vmin=-1, vmax=1, edgecolors="white", linewidth=0.8)
    for i in range(n):
        for j in range(i):
            if abs(r[i][j]) > 0.8:
                ax.add_patch(plt.Rectangle((j, i), 1, 1, fill=False, ec=INK, lw=1.4))
    middle = [i + 0.5 for i in range(n)]
    ax.set_yticks(middle[1:], names[1:], fontsize=7)
    ax.set_xticks(middle[:-1], names[:-1], fontsize=7, rotation=90)
    ax.invert_yaxis()
    ax.grid(visible=False)
    ax.tick_params(length=0)
    ax.spines[["left", "bottom"]].set_visible(False)
    bar = fig.colorbar(image, ax=ax, shrink=0.45, aspect=22, pad=0.01, ticks=[-1, -0.5, 0, 0.5, 1])
    bar.outline.set_visible(False)
    bar.ax.tick_params(length=0, labelsize=8)
    ax.set_title("Tương quan giữa các đặc trưng, tập train (khung đen: |r| > 0,8)" if vi else "Correlation between the columns, training matches (outlined: |r| > 0.8)")
    return fig
