"""The Vietnamese reports, `reports/process/<name>.vi.md`, written by step 7 from the results the other steps saved.

They need no raw data: `python scripts/ml_process.py summary` writes them again. The English text is in the step it
belongs to; when it changes, change it here too. `tests/test_ml_process.py` fails when a file here is out of date, or when
its numbers are not those of the English report.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from statistics import fmean
from typing import Any

from matplotlib.figure import Figure

from process import charts, checks, evaluate, features
from process.calibration import RESULTS
from process.common import StepFailed, table, write_markdown

Reports = Mapping[str, dict[str, Any]]  # step name -> what it saved

SOURCES: dict[str, tuple[str, str, str, str]] = {  # source -> name, used for, terms, what the repository contains
    "football_data": (
        "Kết quả các giải quốc nội, football-data.co.uk",
        "Mô hình tiền trận: kết quả, số cú sút và (chỉ để đối chiếu) tỷ lệ cược đóng cửa; xếp hạng CLB của ứng dụng",
        'Không nêu giấy phép. Trang data.php viết "its use is intended for private individuals only, NOT commerical or data training '
        'products using automated bots/scrapers/AI" (chỉ dành cho cá nhân, không dành cho sản phẩm thương mại hay sản phẩm huấn luyện '
        'dữ liệu dùng bot, công cụ cào dữ liệu hoặc AI) và "All data provided by Football-Data are made available for the purposes of '
        'league match prediction only." (dữ liệu chỉ để dự đoán các trận của giải)',
        "Không có file thô; chỉ có tổng số, xếp hạng và điểm số tính từ chúng",
    ),
    "new_matches": (
        "football-data.co.uk, các trận sau khi bộ dữ liệu kết thúc",
        "Xác nhận các mô hình đã hoàn thành trên những trận chưa dùng cho lựa chọn nào (`predict_new_matches.py`)",
        "Như trên",
        "Không có file thô; chỉ có điểm số",
    ),
    "statsbomb": (
        "Hudl / StatsBomb Open Data",
        "Mô hình trong trận: bàn thắng, cú sút kèm vị trí, thẻ và thay người theo phút",
        'StatsBomb Public Data User Agreement: dùng cho phân tích và nghiên cứu. Người dùng không được "edit, distort, distribute, '
        'reproduce, sell or in any way provide the data to any external or third party" (sửa, bóp méo, phân phối, sao chép, bán hay cung '
        "cấp dữ liệu cho bên thứ ba; mục 1.2.1) hoặc khai thác thương mại (1.2.2), và phải ghi nguồn bằng logo StatsBomb khi công bố phân tích (1.4)",
        "Năm trận đã chuyển đổi cho ứng dụng (`app/data/statsbomb_bundled/`) và một file kiểm thử",
    ),
    "international": (
        "Kết quả các trận quốc tế, martj42",
        "Xếp hạng đội tuyển quốc gia của ứng dụng và tỷ lệ thắng của đội sút luân lưu trước",
        "CC0 1.0 (phạm vi công cộng)",
        "Không có file thô",
    ),
    "openfootball_leagues": ("openfootball football.json", "Mô hình trong trận: phút ghi bàn của các trận ở giải", "CC0 1.0 (phạm vi công cộng)", "Không có file thô"),
    "openfootball_cups": (
        "openfootball champions-league",
        "Xếp hạng CLB: kết quả cúp châu Âu, nối các giải quốc nội với nhau",
        "CC0 1.0 (phạm vi công cộng)",
        "Không có file thô",
    ),
    "espn": (
        "Bảng tỷ số theo tháng của ESPN",
        "Mô hình trong trận: bảng bù giờ, nhịp ghi bàn và phát lại dữ liệu trực tiếp",
        "Một địa chỉ công khai, không có tài liệu và không nêu giấy phép. Điều khoản chung của Disney cấm trích xuất tự động và sử dụng "
        "ngoài mục đích cá nhân; chưa xác nhận được chúng có áp dụng cho địa chỉ này không",
        "Không có file thô",
    ),
}

RULES: dict[str, str] = {
    "no_teams": "Một dòng có ngày nhưng không có tên đội ở các cột dự kiến",
    "bad_date": "Một dòng có tên đội nhưng không có ngày hợp lệ",
    "no_score": "Một dòng có hai đội và ngày nhưng không có tỷ số chung cuộc",
    "outside_season": "Ngày của trận nằm ngoài mùa giải của file (tháng Bảy đến tháng Sáu; riêng 2019/20 đến hết tháng Tám)",
    "broken_text": "Tên đội có ký tự không đọc được",
    "impossible_score": "Số bàn chung cuộc âm, không phải số nguyên, hoặc lớn hơn 10",
    "impossible_shots": "Số cú sút âm, không phải số nguyên, hoặc lớn hơn 60",
    "on_target_over_shots": "Sút trúng đích nhiều hơn tổng số cú sút",
    "half_time_over_full_time": "Số bàn hiệp một nhiều hơn số bàn cả trận",
    "result_mismatch": "Cột kết quả của chính file không khớp với tỷ số",
    "duplicate_match": "Cùng hai đội xuất hiện hai lần trong một ngày",
    "team_twice_in_a_day": "Một đội đá hai trận trong một ngày",
    "odds_margin": "Các xác suất suy ra từ tỷ lệ cược đóng cửa cộng lại dưới 98% hoặc trên 125%",
    "shot_count_jump": "Số cú sút hoặc sút trúng đích trung bình của một hạng đấu đổi từ 20% trở lên sau một mùa",
    "season_incomplete": "Một mùa đã kết thúc có ít trận hơn số trận khi mọi đội gặp nhau cả sân nhà lẫn sân khách",
    "statsbomb_score": "Số bàn trong file sự kiện của trận không khớp với tỷ số trong danh sách",
    "statsbomb_team_names": "File sự kiện viết tên đội khác với danh sách trận",
    "statsbomb_line_ups": "File sự kiện không có đủ hai đội hình xuất phát",
    "statsbomb_shot_location": "Một cú sút không có vị trí trên sân",
}

DECISIONS: dict[str, str] = {  # the decisions written in known_issues.json
    "Left out: there is no result to learn from.": "Loại: không có kết quả để học.",
    "Kept: the result is real.": "Giữ: kết quả là thật.",
    "The match is kept; its on-target counts are treated as missing.": "Giữ trận; coi số sút trúng đích của trận là thiếu.",
    "Kept: odds are only a benchmark, never a model input.": "Giữ: tỷ lệ cược chỉ là mốc đối chiếu, không bao giờ là đầu vào của mô hình.",
    "Kept: the season was stopped early.": "Giữ: mùa giải bị dừng sớm.",
    "Kept: one match is missing.": "Giữ: thiếu một trận.",
    "Teams are matched by their id, and take the match list's name.": "Ghép đội theo mã, và dùng tên trong danh sách trận.",
    "Kept as recorded.": "Giữ nguyên như đã ghi.",
}

MISSING: dict[str, str] = {  # when a column has no value, as `features.py` says it
    "": "không bao giờ",
    features.NO_SHOTS: "các trận đó không ghi số cú sút",
    "not in one of the 18 divisions last season": "mùa trước không ở trong 18 hạng đấu",
    "no earlier season of this division": "hạng đấu không có mùa trước đó",
}
COLUMNS: dict[str, str] = {
    "gf5": "bàn thắng mỗi trận, 5 trận giải gần nhất",
    "ga5": "bàn thua mỗi trận, 5 trận gần nhất",
    "pts5": "điểm mỗi trận, 5 trận gần nhất",
    "gf20": "bàn thắng mỗi trận, 20 trận gần nhất",
    "ga20": "bàn thua mỗi trận, 20 trận gần nhất",
    "pts20": "điểm mỗi trận, 20 trận gần nhất",
    "shots20_for": "cú sút mỗi trận, 20 trận gần nhất",
    "shots20_against": "cú sút của đối thủ mỗi trận, 20 trận gần nhất",
    "sot20_for": "sút trúng đích mỗi trận, 20 trận gần nhất",
    "sot20_against": "sút trúng đích của đối thủ mỗi trận, 20 trận gần nhất",
    "venue_gf10": "bàn thắng mỗi trận, 10 trận gần nhất trên cùng loại sân (nhà hoặc khách)",
    "venue_ga10": "bàn thua mỗi trận, 10 trận gần nhất trên cùng loại sân",
    "venue_pts10": "điểm mỗi trận, 10 trận gần nhất trên cùng loại sân",
    "log_matches": "log(1 + số trận giải có trong dữ liệu)",
    "season_matches": "số trận giải đã đá trong mùa này",
    "log_rest_days": "log(1 + số ngày từ trận trước, tính cả cúp)",
    "tier_change": "cấp hạng đấu mùa trước trừ mùa này: 1 = lên hạng, -1 = xuống hạng",
    "elo_diff": "Elo đội nhà trừ Elo đội khách, chia 400",
    "elo_level": "Elo trung bình của hai đội trừ 1500, chia 400",
    "div_prev_home_goals": "số bàn mỗi trận của đội nhà ở hạng đấu, mùa trước",
    "div_prev_away_goals": "số bàn mỗi trận của đội khách ở hạng đấu, mùa trước",
    "div_prev_draw_rate": "tỷ lệ hòa của hạng đấu, mùa trước",
    "app_log_lambda_home": "log số bàn đội nhà mà mô hình của ứng dụng kỳ vọng (chỉ cho 2 mô hình xếp chồng)",
    "app_log_lambda_away": "log số bàn đội khách mà mô hình của ứng dụng kỳ vọng (chỉ cho 2 mô hình xếp chồng)",
}

ROBUSTNESS: dict[str, str] = {
    "reported": "Như đã báo cáo",
    "awarded_not_scored": "Không chấm các trận bị xử thắng thua",
    "stacked_without_awarded": "Không chấm và không huấn luyện trên các trận bị xử thắng thua",
    "stacked_clean_prior": "Bỏ 2010/11 đến 2015/16, các mùa đã dùng để chọn thiết lập của ứng dụng",
    "stacked_division_one_hot": "Thêm hạng đấu (18 cột 0/1)",
}
OUTCOMES = dict(zip(RESULTS, ("Chủ thắng", "Hòa", "Khách thắng"), strict=True))

CHARTS: dict[str, Callable[[Reports], Figure]] = {
    "3_goals_vi": lambda r: charts.goals_against_poisson(r["eda"]["goals_train"], vi=True),
    "3_seasons_vi": lambda r: charts.results_by_season(r["eda"]["seasons"], vi=True),
    "3_divisions_vi": lambda r: charts.draws_by_division(r["eda"]["divisions"], vi=True),
    "3_shots_vi": lambda r: charts.shot_recording(r["eda"]["shots"]["means"], r["eda"]["shots"]["jumps"], vi=True),
    "3_goal_timing_vi": lambda r: charts.goal_timing(r["eda"]["live"], vi=True),
    "3_stoppage_vi": lambda r: charts.stoppage_by_competition(r["eda"]["live"]["stoppage_by_competition"], vi=True),
    "4_missing_vi": lambda r: charts.missing_values(r["features"]["columns"], vi=True),
    "4_histograms_vi": lambda r: charts.feature_histograms(r["features"]["distributions"], vi=True),
    "4_correlation_vi": lambda r: charts.correlation_heatmap(r["features"]["correlation_train"], vi=True),
    "4_elo_vi": lambda r: charts.elo_and_results(r["features"]["elo_tenths_train"], vi=True),
    "6_models_vi": lambda r: charts.model_ranking(r["evaluate"]["models"], vi=True),
    "6_calibration_vi": lambda r: charts.reliability(r["evaluate"]["models"], vi=True),
    "6_ablation_vi": lambda r: charts.ablation(r["evaluate"]["ablation"], vi=True),
}


def translated(words: Mapping[str, str], key: str) -> str:
    if key not in words:
        raise StepFailed(f'no Vietnamese text for "{key}": add it to scripts/process/vietnamese.py')
    return words[key]


def lower_first(text: str) -> str:
    return text[0].lower() + text[1:]


def pm(g: dict[str, float]) -> str:
    return f"{g['gain']:+.5f} ± {g['se']:.5f}"


def sources_page(r: Reports) -> str:
    src = r["sources"]["sources"]
    if unknown := src.keys() - SOURCES.keys():
        raise StepFailed(f"no Vietnamese text for the sources {sorted(unknown)}: add it to scripts/process/vietnamese.py")
    return f"""# Bước 1: nguồn dữ liệu

File này do `scripts/ml_process.py` sinh ra. Cả {r["sources"]["files"]:,} file thô khớp với bản ghi trong `data_manifest.sha256`.

{table(["Nguồn", "Dùng để", "Số file", "MB", "Ngày của file", "Phiên bản"], [
    [SOURCES[k][0], SOURCES[k][1], e["files"], round(e["bytes"] / 1e6), " đến ".join(dict.fromkeys(e["file_dates"])),
     f"`{e['github']}` tại `{e['version']['commit'][:10]}` ({e['version']['commit_date']})" if e.get("version") else "chỉ có mã kiểm tra"]
    for k, e in src.items()])}

- **Ngày của file** là ngày trên máy của dự án. Lúc tải về không ghi lại nhật ký.
- **Phiên bản**: commit mới nhất trên GitHub có đúng các file của nhóm, tìm bằng cách so mã kiểm tra của chính git. Các nguồn
  khác không công bố phiên bản, nên mã kiểm tra của nhóm là bản ghi duy nhất.
- Số địa chỉ trả lời "không tìm thấy": {", ".join(f"{SOURCES[k][0]} {e['addresses_not_found']}" for k, e in src.items() if e["addresses_not_found"])}
  (các mùa hoặc cúp mà nguồn không có).

## Điều khoản sử dụng

Đọc ngày {src["football_data"]["terms_read"]}. Đây là cách nhóm hiểu các trang đó, không phải tư vấn pháp lý.

{table(["Nguồn", "Nguồn viết gì", "Ở đâu", "Repo này có gì"], [
    [SOURCES[k][0], SOURCES[k][2], f"[link]({e['terms_url']})", SOURCES[k][3]] for k, e in src.items()])}
"""


def checks_page(r: Reports) -> str:
    c = r["checks"]
    counts, funnel, espn = c["counts"], c["funnel"], c["espn"]
    known = json.loads(checks.KNOWN.read_text(encoding="utf-8"))
    steps = [
        "Số dòng trong các file mùa 2005/06 đến 2025/26",
        "Dòng trống",
        "Không có tỷ số chung cuộc",
        f"Một đội có dưới {checks.cm.MIN_HISTORY} trận giải trước đó",
        f"Một đội không có trận giải nào trong {c['glm_window_days'] / 365:.0f} năm mà mô hình bàn thắng của ứng dụng nhìn lại",
        "Số trận dùng để huấn luyện và kiểm tra mô hình",
    ]
    by_season = {int(y): n for y, n in c["benchmark_odds"]["source_by_season"].items()}
    behind, last = c["benchmark_odds"]["average_behind_pinnacle"], max(by_season)
    average = {y: n.get("market_average", 0) for y, n in by_season.items()}
    with_odds = {y: sum(n.values()) for y, n in by_season.items()}
    switch = behind["log_loss"] * sum(average.values()) / sum(with_odds.values())
    years = range(checks.FIRST_SEASON, checks.LAST_SEASON + 1)

    def decision(rule: str) -> str:
        return " ".join(translated(DECISIONS, d) for d in dict.fromkeys(e["decision"] for e in known.get(rule, []))) or "Không cần làm gì"

    return f"""# Bước 2: kiểm tra dữ liệu

File này do `scripts/ml_process.py` sinh ra. Các quy tắc ở `scripts/process/checks.py`. Mỗi dòng vi phạm một quy tắc được liệt kê, kèm
cách xử lý, trong `scripts/process/known_issues.json`; một dòng không có trong đó sẽ làm quy trình dừng.

## Từ dòng thô đến dòng của mô hình

{table(["Bước", "Loại", "Số trận"], [[s, f["left_out"] if f["left_out"] is not None else "", f["matches"] if f["matches"] is not None else ""] for s, f in zip(steps, funnel, strict=True)])}

Mọi dòng đều có lý do: {funnel[0]["matches"]:,} dòng trừ các dòng bị loại đúng bằng {funnel[-1]["matches"]:,} dòng của mô hình.

## Các quy tắc

Kiểm tra trên {counts["lines"]:,} dòng kết quả (1997/98 đến nay) và {counts["statsbomb_matches"]:,} trận StatsBomb.

{table(["Quy tắc", "Số trường hợp", "Cách xử lý"], [[translated(RULES, rule), v["cases"], decision(rule)] for rule, v in c["rules"].items()])}

## Bình thường, nhưng nên biết

- **Số bàn nhiều hơn số sút trúng đích:** {counts["more_goals_than_shots_on_target"]} lượt đội trong một trận, trong đó {counts["more_goals_than_shots"]} lượt có số bàn nhiều hơn cả tổng số cú sút. Bàn phản lưới được tính là bàn thắng nhưng không phải cú sút.
- **Các trận đá trong tháng Bảy và tháng Tám 2020:** {counts["played_after_june_2020"]}. Mùa 2019/20 kết thúc muộn vì COVID-19. Phần so
  sánh tính mùa mới từ ngày 1 tháng Bảy, nên các trận này được tính vào 2020/21.
- **Dữ liệu ESPN:** dùng {espn["used"]:,} trận đã kết thúc. {espn["left_out"]["details_do_not_give_the_score"]} trận bị loại vì danh sách bàn thắng không khớp tỷ số,
  và {espn["left_out"]["not_finished_or_no_90_score"]} trận vì không có tỷ số cuối của 90 phút.
- **Tỷ lệ cược làm mốc đổi nguồn ở mùa {last}/{(last + 1) % 100}:** {average[last]:,} trong {with_odds[last]:,} trận có tỷ lệ cược của mùa đó không có số của Pinnacle, nên phải dùng trung bình
  của nhiều nhà cái. Ở chín mùa kiểm tra còn lại cộng lại, việc này xảy ra {sum(average.values()) - average[last]:,} lần. Trên {behind["matches"]:,} trận có cả hai
  loại tỷ lệ cược đóng cửa, log-loss của trung bình cao hơn {behind["log_loss"]:.5f} ± {behind["se"]:.5f}, nên lần đổi này làm mốc của toàn bộ các mùa kiểm tra kém đi khoảng {switch:.5f}.
  Tỷ lệ cược không bao giờ là đầu vào của mô hình.

## Tỷ lệ trận không có số cú sút

{table(["Hạng đấu", *(f"{y % 100:02d}/{(y + 1) % 100:02d}" for y in years)], [
    [d, *(f"{v:.0%}" if (v := by.get(str(y))) is not None else "" for y in years)] for d, by in c["missing_shot_counts"].items()])}

Số cú sút bị thiếu theo giải và theo thời kỳ, không ngẫu nhiên: mười hạng đấu gần như không có trước 2017/18. Mô hình
được thêm một cột đánh dấu "bị thiếu" cho mỗi đặc trưng liên quan, nên phân biệt được giá trị điền vào với giá trị thật.
"""


def eda_page(r: Reports) -> str:
    data = r["eda"]
    g, div, tests, live, shots = data["goals_train"], data["divisions"], data["division_tests"], data["live"], data["shots"]
    low, high = (f(div, key=lambda d: div[d]["HDA_train"][1]) for f in (min, max))
    worst = min(data["seasons"], key=lambda s: data["seasons"][s]["HDA"][0])
    first, last = live["stoppage_by_competition"][0], live["stoppage_by_competition"][-1]
    late = {k: live[k]["share_by_band"][-1] for k in ("espn", "statsbomb")}
    jumps = shots["jumps"]
    return f"""# Bước 3: khám phá các trận thô

File này do `scripts/ml_process.py` sinh ra. {data["matches"]:,} trận của 18 hạng đấu, 2005/06 đến 2025/26: các dòng mà bước 2 chuyển sang.
Các số liệu liên quan đến một lựa chọn thiết kế chỉ dùng {data["train_matches"]:,} trận huấn luyện (2005/06 đến 2013/14).

> Các số liệu này được làm sau phiên bản mô hình đầu tiên. Chúng kiểm tra lại thiết kế; chúng không phải căn cứ để chọn thiết kế.

## Số bàn gần với phân phối Poisson

![Số bàn so với Poisson](img/3_goals_vi.png)

Phương sai cao hơn trung bình {g["home"]["var"] / g["home"]["mean"] - 1:.0%} (đội nhà) và {g["away"]["var"] / g["away"]["mean"] - 1:.0%} (đội khách), trong khi ở phân phối Poisson hai số này bằng nhau. Một phần
độ phân tán đó chỉ phản ánh việc các đội khác nhau; bước 4 kiểm tra lại với số bàn kỳ vọng của từng trận.
**Vì vậy:** mô hình bàn thắng với phân phối Poisson là điểm xuất phát hợp lý.

## Lợi thế sân nhà giảm dần

![Kết quả theo mùa](img/3_seasons_vi.png)

Tỷ lệ chủ nhà thắng giảm từ {data["HDA_train"][0]:.1%} ở tập huấn luyện xuống {data["HDA_test"][0]:.1%} ở các mùa kiểm tra, thấp nhất ở mùa {charts.season_label(int(worst))} ({data["seasons"][worst]["HDA"][0]:.1%}), khi phần lớn
các trận không có khán giả. **Vì vậy:** phải chia dữ liệu theo thời gian, và huấn luyện lại mô hình trước mỗi mùa.

## Các hạng đấu có tỷ lệ hòa khác nhau

![Tỷ lệ hòa theo hạng đấu](img/3_divisions_vi.png)

Từ {div[low]["HDA_train"][1]:.1%} ({charts.DIVISIONS[low]}) đến {div[high]["HDA_train"][1]:.1%} ({charts.DIVISIONS[high]}). Khác biệt là thật (chi bình phương {tests["chi2"]:.0f}, {tests["df"]} bậc tự do, p < 0.001) nhưng
nhỏ (Cramér's V {tests["cramers_v"]:.2f}), và thứ tự khá ổn định từ tập huấn luyện sang tập kiểm tra (tương quan hạng {tests["draw_rank_corr_train_test"]:.2f}).
**Vì vậy:** tỷ lệ hòa mùa trước của chính hạng đấu đó là một đặc trưng.

## Cách đếm cú sút thay đổi

![Số cú sút được ghi](img/3_shots_vi.png)

Từ mùa này sang mùa sau, trung bình của một hạng đấu thường đổi {shots["median_change"]["shots"]:.0%} đến {shots["median_change"]["sot"]:.0%}. Trong {len(jumps)} trên {shots["season_pairs"]} lần so sánh, nó đổi từ 20% trở
lên, trong khi số bàn đổi dưới 10% ở {sum(abs(j["goals_change"]) < 0.1 for j in jumps)} trong {len(jumps)} lần đó. Nhiều khả năng cách đếm cú sút đã thay đổi; nguồn không
ghi chú thay đổi nào. **Vì vậy:** bước 6 thử xem các mô hình có phụ thuộc vào điều này không.

{table(["Hạng đấu", "Mùa", "Loại", "Trước", "Sau", "Thay đổi", "Thay đổi số bàn"], [
    [charts.DIVISIONS[j["division"]], charts.season_label(j["season"]), "trúng đích" if j["stat"] == "sot" else "cú sút", f"{j['before']:.1f}", f"{j['after']:.1f}",
     f"{j['change']:+.0%}", f"{j['goals_change']:+.0%}"] for j in jumps])}

## Mô hình trong trận: bàn thắng đến vào lúc nào

![Nhịp ghi bàn](img/3_goal_timing_vi.png)

Mô hình trong trận học từ các sự kiện của StatsBomb nhưng chạy trên dữ liệu của ESPN, nên hai nguồn phải mô tả cùng một môn bóng đá. Trong 90 phút chính thức
thì đúng như vậy: tỷ lệ bàn thắng trong mỗi khoảng 5 phút lệch nhiều nhất {live["largest_regular_time_difference"] * 100:.1f} điểm phần trăm. Ở phần bù giờ hiệp hai thì không: {late["espn"]:.1%} số bàn
trên ESPN (2024 đến 2026), {late["statsbomb"]:.1%} trong StatsBomb, với phần lớn các trận từ 2015/16, khi thời gian bù giờ ngắn hơn.
**Vì vậy:** mô hình trong trận lấy thời gian bù giờ từ các trận ESPN gần đây, không lấy từ StatsBomb.

## Mô hình trong trận: thời gian bù giờ khác nhau giữa các giải

![Thời gian bù giờ](img/3_stoppage_vi.png)

Trung bình từ {last["mean"]:.1f} phút ({last["name"]}) đến {first["mean"]:.1f} ({first["name"]}). Thêm các bảng theo giải: [`eda.md`](../eda.md) (tiếng Anh).
"""


def features_page(r: Reports) -> str:
    d = r["features"]
    columns, matches, gaps, leaks = d["columns"], d["matches"], d["rows_with_a_gap"], d["leak_check"]
    drifted = sorted((n for n in columns if abs(columns[n]["drift_in_sd"]) >= 0.5), key=lambda n: -abs(columns[n]["drift_in_sd"]))
    by_draw = max(columns, key=lambda n: abs(columns[n]["r_with_draw"]))
    by_result = max(columns, key=lambda n: abs(columns[n]["r_with_home_minus_away_win"]))
    low, high = d["elo_tenths_train"][0], d["elo_tenths_train"][-1]
    spread, away, shot_means = d["goal_dispersion_train"], d["long_gaps"], d["distributions"]["home_sot20_for"]
    extra = len(features.ALL) - len(columns)

    def dictionary(group: dict[str, features.Column]) -> list[list[Any]]:
        rows = []
        for n, c in group.items():
            where = [columns[x]["missing"] for x in (n, f"home_{n}", f"away_{n}") if x in columns]
            share = f"{fmean(w['train'] for w in where):.1%} / {fmean(w['test'] for w in where):.1%}" if c.missing else ""
            rows.append([f"`{n}`", translated(COLUMNS, n), f"{c.low:.3g} đến {c.high:.3g}", translated(MISSING, c.missing), share])
        return rows

    header = ["Cột", "Ý nghĩa", "Giá trị cho phép", "Thiếu khi", "Tỷ lệ thiếu ở tập huấn luyện / kiểm tra"]
    return f"""# Bước 4: đặc trưng

File này do `scripts/ml_process.py` sinh ra. {sum(matches.values()):,} trận x {len(columns)} đặc trưng, cộng {extra} giá trị từ mô hình của ứng dụng cho các mô hình xếp chồng.
Phiên bản đặc trưng `{d["feature_key"]}`: mã này đổi khi file thô, bảng tên CLB, thiết lập của ứng dụng hoặc code tạo đặc trưng thay đổi.

| Tập | Mùa | Số trận | Có ít nhất một giá trị thiếu |
|---|---|---|---|
| Huấn luyện | 2005/06 đến 2013/14 | {matches["train"]:,} | {gaps["train"]:.0%} |
| Validation | 2014/15 và 2015/16 | {matches["validation"]:,} | {gaps["validation"]:.0%} |
| Kiểm tra | 2016/17 đến 2025/26 | {matches["test"]:,} | {gaps["test"]:.0%} |

## Không dòng nào thấy trước kết quả xảy ra sau

Với {len(leaks)} ngày có nhiều trận, mọi thứ sau ngày đó bị xóa, tỷ số và số cú sút của chính ngày đó bị thay bằng số vô nghĩa (trận nào cũng
9-0), rồi các dòng của ngày đó được tạo lại.

{table(["Ngày", "Số trận", "Thay đổi lớn nhất, 39 đặc trưng", "Thay đổi lớn nhất, log số bàn kỳ vọng của ứng dụng"], [
    [x["day"], x["matches"], f"{x['features']:.0f}" if x["features"] == 0 else f"{x['features']:.2g}", f"{x['app_lambda']:.0e}"] for x in leaks])}

Các đặc trưng giống hệt đến từng bit. Số bàn kỳ vọng của ứng dụng đổi nhiều nhất {max(x["app_lambda"] for x in leaks) * 100:.4f}%, vì thuật toán giải của nó dừng ở một điểm hơi
khác khi danh sách CLB ngắn hơn; mức cho phép là {features.SOLVER:.0e}. `tests/test_ml_features.py` làm cùng phép kiểm tra này trên các trận giả lập và cho thấy
nó thật sự tìm ra rò rỉ khi có rò rỉ.

## Các cột

Mỗi cột sau có hai bản, `home_...` (đội nhà) và `away_...` (đội khách):

{table(header, dictionary(features.PER_TEAM))}

Và các cột chỉ có một cho mỗi trận:

{table(header, dictionary(features.PER_MATCH))}

## Giá trị thiếu

![Giá trị thiếu](img/4_missing_vi.png)

Số cú sút bị thiếu chủ yếu ở tập huấn luyện, vì nhiều giải bắt đầu ghi muộn hơn. **Vì vậy:** mỗi chỗ trống được điền bằng trung vị của tập huấn luyện
**và** được đánh dấu bằng một cột có/không, để mô hình phân biệt giá trị điền vào với giá trị thật (thêm {sum(c["missing"]["train"] > 0 for c in columns.values())} cột). Trung vị, trung bình và độ lệch chuẩn
chỉ tính từ các dòng huấn luyện của từng lần huấn luyện (có kiểm thử trong `tests/test_ml_features.py`). Bước 6 so sánh cách này với các cách khác.

Ví dụ, trận huấn luyện đầu tiên ({d["example"]["day"]}, {charts.DIVISIONS[d["example"]["division"]]}):

{table(["Cột", "Giá trị thô", "Điền bằng trung vị", "Trừ trung bình, chia độ lệch chuẩn", 'Cột "bị thiếu"'], [
    [f"`{e['column']}`", "thiếu" if e["raw"] is None else f"{e['raw']:.2f}", f"{e['median']:.2f}" if e["raw"] is None else "", f"({e['raw'] if e['raw'] is not None else e['median']:.2f} {'-' if e['mean'] >= 0 else '+'} {abs(e['mean']):.2f}) / {e['sd']:.2f} = {e['scaled']:.2f}",
     "" if e["flag"] is None else e["flag"]] for e in d["example"]["values"]])}

## Khoảng nghỉ rất dài giữa hai trận

Trong {sum(away["matches"].values())} trận ({away["matches"]["test"]} trận ở các mùa kiểm tra), một đội đã không thi đấu hơn {away["over_days"]} ngày, dài nhất {away["longest_days"]:,} ngày. Phần lớn là các CLB trở lại từ
một hạng không có trong dữ liệu: họ vẫn thi đấu, nhưng dữ liệu không thể hiện điều đó. Các trận này nằm ở {len(away["divisions"])} trong 18 hạng đấu. **Vì vậy:** các giá trị được giữ nguyên.
Cột này là logarit, nên giá trị lớn đã được kìm lại ({away["longest_days"]:,} ngày thành {math.log1p(away["longest_days"]):.1f}, một tuần bình thường thành {math.log1p(7):.1f}).

## Các giá trị phân bố ra sao

![Histogram](img/4_histograms_vi.png)

Tám trong {len(columns)} cột: sáu cột của đội nhà, hai cột của trận đấu. Phong độ, điểm và chênh lệch Elo có một đỉnh và hầu như không đổi từ tập huấn luyện sang tập kiểm tra. Số sút trúng đích thì có đổi:
{shot_means["train"]["mean"]:.2f} mỗi trận ở tập huấn luyện, {shot_means["test"]["mean"]:.2f} ở các mùa kiểm tra (xem "Thay đổi từ tập huấn luyện sang tập kiểm tra" bên dưới). Số ngày nghỉ có thêm một đỉnh quanh
90 ngày, là kỳ nghỉ hè. **Vì vậy:** không giá trị nào bị cắt hay biến đổi thêm, và các mô hình cần cùng một thang đo nhận các cột đã chuẩn hóa.

## Những cột nói cùng một điều

![Tương quan](img/4_correlation_vi.png)

{len(d["pairs_over_0.8"])} cặp cột nói gần như cùng một điều (|r| > 0.8, có khung): {"; ".join(f"`{a}` và `{b}` ({v:.2f})" for a, b, v in d["pairs_over_0.8"])}.
**Vì vậy:** các mô hình tuyến tính dùng regularization L2. Ở bước 6, bỏ một cột trong mỗi cặp không làm điểm số đổi quá mức ngẫu nhiên.

## Các cột nói gì về kết quả

![Elo và kết quả](img/4_elo_vi.png)

Chênh lệch Elo xếp thứ tự các trận rất tốt: từ {low["HDA"][0]:.0%} chủ nhà thắng ở nhóm thấp nhất (trong 10 nhóm bằng nhau) đến {high["HDA"][0]:.0%} ở nhóm cao nhất. `{by_result}` liên hệ mạnh nhất với
việc thắng (r = {columns[by_result]["r_with_home_minus_away_win"]:+.2f}). Không cột nào tự nó nói được nhiều về kết quả hòa (mạnh nhất: `{by_draw}`, r = {columns[by_draw]["r_with_draw"]:+.2f}), một lý do khiến không mô hình nào dự đoán hòa tốt.

## Thay đổi từ tập huấn luyện sang tập kiểm tra

{table(["Cột", "Trung bình ở tập huấn luyện", "Độ dịch, tính theo độ lệch chuẩn của tập huấn luyện"], [[f"`{n}`", f"{columns[n]['mean_train']:.2f}", f"{columns[n]['drift_in_sd']:+.2f}"] for n in drifted])}

Các cột này dịch từ nửa độ lệch chuẩn trở lên. Số trận trong dữ liệu tăng theo thời gian là điều dự kiến; số sút trúng đích giảm vì cách đếm
(bước 3). **Vì vậy:** mỗi mùa kiểm tra được dự báo bởi một mô hình huấn luyện lại trên mọi mùa trước đó.

## Số bàn quanh mức kỳ vọng của từng trận

Nếu số bàn theo Poisson quanh số bàn kỳ vọng của ứng dụng, độ phân tán sẽ bằng 1. Ở tập huấn luyện, nó là {spread["home"]["dispersion"]:.3f} ± {spread["home"]["se"]:.3f} với bàn đội nhà và {spread["away"]["dispersion"]:.3f} ± {spread["away"]["se"]:.3f}
với bàn đội khách. **Vì vậy:** giả định Poisson đủ đúng.
"""


def train_page(r: Reports) -> str:
    t = r["train"]
    run, n, seconds = t["run"], t["matches"], t["run"]["seconds"]
    plain, stacked = len(r["features"]["columns"]), len(features.ALL)
    return f"""# Bước 5: huấn luyện

File này do `scripts/ml_process.py` sinh ra từ `reports/ml_algorithm_comparison.json`. Phiên bản mô hình `{t["model_key"]}`, trên phiên bản đặc trưng `{t["feature_key"]}`.

## Cách làm

1. **Chọn thiết lập:** huấn luyện mọi thiết lập trên {n["train"]:,} trận huấn luyện (2005/06 đến 2013/14), giữ thiết lập có log-loss thấp nhất trên {n["validation"]:,} trận validation (2014/15 và 2015/16).
2. **Kiểm tra:** dự báo từng mùa từ 2016/17 đến 2025/26 ({n["test"]:,} trận) bằng mô hình huấn luyện lại trên mọi mùa trước đó.

Dữ liệu được chia theo thời gian, không bao giờ ngẫu nhiên: chia ngẫu nhiên sẽ cho mô hình học từ những trận đá sau các trận dùng để kiểm tra nó. Cách chia, seed,
đặc trưng và thiết lập được ghi trong `scripts/process/protocol.json`; bước này dừng nếu code khác với file đó.

## Các thiết lập đã thử

{table(["Mô hình", "Số cột", "Log-loss trên validation của từng thiết lập (in đậm: được chọn)", "Giây"], [
    [charts.MODELS[name][1], plain if m["features"] == "form_elo" else stacked,
     ", ".join(f"**{label}: {ll:.5f}**" if m["chosen"].split(",")[0] == label else f"{label}: {ll:.5f}" for label, ll in m["validation_log_loss"].items()),
     round(m["seconds"])] for name, m in t["models"].items()])}

Các mô hình logistic và mạng nơ-ron chọn mức regularization mạnh nhất được thử, còn rừng ngẫu nhiên chọn lá nhỏ nhất, nên giá trị tốt hơn có thể nằm
ngoài lưới. Lưới không được mở rộng về sau: lúc đó đã biết điểm số kiểm tra.

## Bản ghi của lần chạy

| | |
|---|---|
| Bắt đầu | {run["started"]} |
| Git commit | `{(run["commit"] or "không rõ")[:10]}`{", có code chưa commit: " + ", ".join(run["uncommitted_code"]) if run["uncommitted_code"] else ""} |
| Dữ liệu thô | kết quả `{t["feature_inputs"]["results"]}`, cúp `{t["feature_inputs"]["cups"]}` (các ký tự đầu của mã kiểm tra trong `data_manifest.json`) |
| Python và thư viện | Python {run["python"]}, {", ".join(f"{k} {v}" for k, v in run["libraries"].items())} |
| Máy tính | {run["system"].replace("threads", "luồng")} |
| Seed ngẫu nhiên | {run["seed"]} |
| Thời gian | {seconds["features"] / 60:.0f} phút cho đặc trưng, {seconds["models"] / 60:.0f} phút cho mô hình (mỗi lúc {run["workers"]} mô hình) |
"""


def evaluate_page(r: Reports) -> str:
    e = r["evaluate"]
    models, ablation, robustness, draws, divisions = e["models"], e["ablation"], e["robustness"], e["draws"], e["draws_by_division"]
    best, app, clear_z = evaluate.BEST, "app_prior", evaluate.CLEAR
    gain, hard, goals, later, top = robustness["reported"]["gain_over_app"], models[best]["hard"], e["goals"], e["after_the_data_ends"], draws["alerts_top_10_percent"]
    slopes = {m: [models[m]["by_result"][x]["recalibration"]["slope"] for x in RESULTS] for m in (best, app, "closing_odds")}
    losses = [v["log_loss"] for v in e["mlp_seeds"].values()]
    off = [d for d, v in divisions.items() if abs(v["z"]) > 1.96]
    change = {name: translated(charts.ABLATION_VI, name) for name in ablation}
    clear = [lower_first(change[n]) for n, a in ablation.items() if min(a["validation"]["z"], a["test"]["z"]) < -clear_z]
    better = [lower_first(change[n]) for n, a in ablation.items() if max(a["validation"]["z"], a["test"]["z"]) > clear_z]
    on = {"validation": "validation", "test": "tập kiểm tra"}
    maybe = [
        f"{lower_first(change[n])} (z {a[s]['z']:+.1f} trên {on[s]}, {a[o]['z']:+.1f} trên {on[o]})"
        for n, a in ablation.items()
        for s, o in (("validation", "test"), ("test", "validation"))
        if 1.96 < a[s]["z"] <= clear_z
    ]
    return f"""# Bước 6: đánh giá

File này do `scripts/ml_process.py` sinh ra. {e["n_test"]:,} trận kiểm tra, 2016/17 đến 2025/26; mọi mô hình được huấn luyện lại trước mỗi mùa, chỉ trên các mùa trước đó.
Phiên bản đặc trưng `{e["feature_key"]}`, phiên bản mô hình `{e["model_key"]}`: đã kiểm tra rằng đặc trưng, dự báo và báo cáo đều từ cùng một phiên bản.

> Các thiết lập được chọn trên 2014/15 và 2015/16. Nhưng các mùa kiểm tra này đã được xem nhiều lần trong lúc làm dự án, và
> các phép thử dưới đây được làm sau thiết kế. Hãy đọc chúng như một phần mô tả, không phải lần đầu và duy nhất nhìn vào dữ liệu chưa thấy. Mục cuối
> có các trận đá sau khi dữ liệu kết thúc.

± là một sai số chuẩn, coi các trận cùng ngày là phụ thuộc nhau. Cải thiện nghĩa là log-loss thấp hơn.

"Mô hình của ứng dụng" là mô hình tiền trận đang chạy trong app; README gọi nó là "prior ứng dụng". "λ của ứng dụng" là số bàn kỳ vọng mà nó tính ra.

## Các mô hình

![Các mô hình](img/6_models_vi.png)

{table(["Mô hình", "Log-loss", "Brier", "RPS", "Accuracy", "Macro F1", "Sai số hiệu chuẩn", "Kém mô hình tốt nhất (âm: hơn)"], [
    [charts.MODELS[m][1], f"{(s := models[m]['scores'])['log_loss']:.4f}", f"{s['brier']:.4f}", f"{s['rps']:.4f}", f"{s['accuracy']:.1%}",
     f"{models[m]['hard']['macro']['f1']:.3f}", f"{models[m]['average_ece']:.4f}", "" if m == best else pm(models[m]["behind_best"])]
    for m in sorted(models, key=lambda m: models[m]["scores"]["log_loss"])])}

- Mô hình huấn luyện tốt nhất hơn mô hình của ứng dụng {pm(gain)}: khác biệt thật (z {gain["z"]:.1f}), nhưng nhỏ.
- Tỷ lệ cược đóng cửa của nhà cái tốt hơn mọi mô hình ở đây ít nhất {abs(models["closing_odds"]["behind_best"]["gain"]):.4f}. Nó được chấm trên {models["closing_odds"]["n"]:,} trận
  có tỷ lệ cược và không bao giờ là đặc trưng.
- Naive Bayes kém hơn cả việc đoán theo tỷ lệ nền: giả định các đặc trưng độc lập với nhau khác xa thực tế ở đây.

## Calibration: xác suất có đáng tin không?

![Calibration](img/6_calibration_vi.png)

{table(["Nguồn dự báo", "Độ dốc chủ thắng / hòa / khách thắng", "Sai số hiệu chuẩn", "Brier mất do hiệu chuẩn sai", "Brier được nhờ phân biệt các trận"], [
    [charts.MODELS[m][1], " / ".join(f"{s:.2f}" for s in slopes[m]), f"{models[m]['average_ece']:.4f}", f"{models[m]['brier_parts']['reliability']:.5f}",
     f"{models[m]['brier_parts']['resolution']:.5f}"] for m in slopes])}

Độ dốc bằng 1 là hoàn hảo, dưới 1 là quá tự tin, trên 1 là quá dè dặt. Ứng dụng kỳ vọng {goals["home"]["expected"]:.2f} bàn đội nhà và {goals["away"]["expected"]:.2f} bàn đội khách mỗi trận;
thực tế là {goals["home"]["scored"]:.2f} và {goals["away"]["scored"]:.2f}.

## Lấy kết quả khả dĩ nhất làm dự đoán

{table(["Thực tế (hàng), dự đoán (cột)", *OUTCOMES.values()], [[OUTCOMES[x], *row] for x, row in zip(RESULTS, hard["confusion"], strict=True)])}

{table(["Kết quả", "Precision", "Recall", "Tỷ lệ báo nhầm", "F1", "F2"], [[OUTCOMES[x], *(f"{v:.3f}" for v in hard["by_result"][x].values())] for x in RESULTS])}

Hòa hầu như không bao giờ là kết quả khả dĩ nhất: xác suất hòa dự báo chỉ nằm trong khoảng {draws["range_of_forecasts"][0]:.0%} đến {draws["range_of_forecasts"][1]:.0%}. Vì vậy accuracy và F1 nói được ít về kết quả hòa, và
dự án được đánh giá bằng xác suất. Nếu dùng làm cảnh báo, 10% số trận có xác suất hòa cao nhất kết thúc hòa {top["precision"]:.1%} số lần,
gấp {top["lift"]:.2f} lần trung bình. Ngưỡng có F2 tốt nhất trên validation ({draws["threshold_from_validation"]:.4f}) đánh dấu tới {draws["alerts_at_threshold"]["rate"]:.0%} số trận: F2 thưởng recall nhiều đến mức
không dùng được để chọn cảnh báo ở đây.

Theo hạng đấu, tỷ lệ hòa dự báo và thực tế lệch nhau quá mức ngẫu nhiên (|z| > 1.96) ở {len(off)} trong {len(divisions)}{" hạng: " + ", ".join(f"{charts.DIVISIONS[d]} (dự báo {divisions[d]['predicted']:.1%}, thực tế {divisions[d]['observed']:.1%})" for d in off) if off else " hạng"}.
Nếu chỉ do ngẫu nhiên thì khoảng một hạng.

## Từng bước tiền xử lý có đáng giữ không?

![Các bước tiền xử lý](img/6_ablation_vi.png)

Mỗi lần đổi một điều trong hồi quy logistic trên 39 đặc trưng.

{table(["Thay đổi", "Cải thiện trên validation", "z", "Cải thiện trên tập kiểm tra", "z"], [
    [change[n], pm(a["validation"]), f"{a['validation']['z']:+.1f}", pm(a["test"]), f"{a['test']['z']:+.1f}"] for n, a in sorted(ablation.items(), key=lambda x: x[1]["test"]["gain"])])}

- Các thay đổi làm kém đi rõ ràng trên validation hoặc tập kiểm tra (|z| > {clear_z}, ngưỡng đã tính đến việc so sánh {len(ablation)} lần): {"; ".join(clear)}.
- Các thay đổi có ích rõ ràng trên một trong hai: {"; ".join(better) if better else "không có, nên mọi lựa chọn được giữ nguyên"}.
- Các thay đổi trông tốt hơn theo ngưỡng thông thường cho một lần so sánh (z > 1.96) nhưng không theo ngưỡng này: {"; ".join(maybe) if maybe else "không có"}.
  Ngưỡng chặt hơn được đặt ngày 2026-12-28, sau khi đã biết các kết quả này. Theo ngưỡng nào cũng không có thay đổi nào có ích trên cả hai.
- Các lần nhảy số cú sút tìm thấy ở bước 3 không ảnh hưởng: chia cho trung bình của giải làm log-loss kiểm tra đổi {ablation["league_relative_shots"]["test"]["gain"]:+.5f}.
- Các số sút trúng đích vô lý làm thay đổi đặc trưng của {ablation["raw_inconsistent_shots"]["rows_changed"]:,} trận và không làm đổi điểm số nào.

## Kết quả chính có phụ thuộc vào các lựa chọn khác không?

Mức cải thiện của mô hình tốt nhất so với mô hình của ứng dụng:

{table(["Biến thể", "Số trận được chấm", "Cải thiện", "z"], [[translated(ROBUSTNESS, n), v["matches"], pm(v["gain_over_app"]), f"{v['gain_over_app']['z']:+.1f}"] for n, v in robustness.items()])}

- {e["awarded"]} trận kiểm tra không có tỷ lệ cược nào; gần như tất cả là kết quả do ban tổ chức xử, không phải do thi đấu. Chúng được tìm ra nhờ thiếu
  tỷ lệ cược, cách này chỉ dùng được từ 2016/17 trở đi.
- Thiết lập của chính ứng dụng được chọn trên 2010/11 đến 2015/16, cũng là các mùa mô hình tốt nhất dùng để huấn luyện. Bỏ các mùa đó thì mức cải thiện
  nhỏ hơn, một phần vì khi đó mô hình học từ ít trận hơn.
- Mạng nơ-ron với {len(losses)} seed ngẫu nhiên: log-loss {min(losses):.5f} đến {max(losses):.5f}. Seed không làm đổi thứ hạng của nó.

## Các trận đá sau khi dữ liệu kết thúc

`predict_new_matches.py` chấm các mô hình đã hoàn thành trên {later["matches"]:,} trận của cùng các hạng đấu, {later["window"][0]} đến {later["window"][1]}. Không thiết lập nào được chọn trên
các trận này, dù chúng được chấm lại sau mỗi phiên bản mới của mô hình của ứng dụng. Mô hình tốt nhất lại hơn mô hình của ứng dụng, {pm(later["gain_over_app"])} ({later["log_loss"][best]:.4f} so với {later["log_loss"][app]:.4f}). Cùng chiều và cùng độ lớn, nhưng với
ít trận như vậy thì riêng nó chưa phải bằng chứng (z {later["gain_over_app"]["z"]:.1f}).
"""


def summary_page(r: Reports) -> str:
    split, run, models = r["features"]["matches"], r["train"]["run"], r["evaluate"]["models"]
    best = min(r["train"]["models"], key=lambda m: models[m]["scores"]["log_loss"])
    gain = r["evaluate"]["robustness"]["reported"]["gain_over_app"]["gain"]
    rows = [
        ("sources", "1_sources", f"{r['sources']['files']:,} file thô từ {len(r['sources']['sources'])} nguồn khớp với mã kiểm tra đã ghi"),
        ("checks", "2_checks", f"Kiểm tra {r['checks']['counts']['lines']:,} dòng bằng {len(r['checks']['rules'])} quy tắc: {sum(v['cases'] for v in r['checks']['rules'].values())} lỗi đã biết, lỗi nào cũng có "
                               f"quyết định xử lý, và không có lỗi mới. {r['checks']['funnel'][0]['matches']:,} dòng thành {sum(split.values()):,} trận, mọi dòng còn lại đều có lý do bị loại"),
        ("eda", "3_eda", f"Số bàn, kết quả, hạng đấu, số cú sút và nhịp ghi bàn, kèm ý nghĩa của từng phát hiện với thiết kế; {len(r['eda']['shots']['jumps'])} lần nhảy trong cách đếm cú sút"),
        ("features", "4_features", f"{len(r['features']['columns'])} đặc trưng, tất cả trong khoảng cho phép; {len(r['features']['leak_check'])} ngày thi đấu tạo lại chỉ từ quá khứ cho kết quả giống hệt"),
        ("train", "5_train", f"{len(r['train']['models'])} mô hình: chọn thiết lập trên {split['validation']:,} trận, kiểm tra trên {split['test']:,} trận sau đó"),
        ("evaluate", "6_evaluate", f"Tốt nhất: {charts.MODELS[best][1]}, log-loss {models[best]['scores']['log_loss']:.4f}, hơn mô hình của ứng dụng {gain:.4f}; "
                                   f"nhà cái {models['closing_odds']['scores']['log_loss']:.4f}"),
    ]  # fmt: skip
    return f"""# Quy trình dữ liệu và ML: tóm tắt

File này do `scripts/ml_process.py` sinh ra; script chạy mọi bước dưới đây theo thứ tự và dừng ở lỗi đầu tiên. Lý do của từng lựa chọn: [`docs/PROCESS.vi.md`](../../../docs/PROCESS.vi.md).

{table(["", "Bước", "Kết quả"], [(i, f"[{step}]({name}.vi.md)", text) for i, (step, name, text) in enumerate(rows, 1)])}

Các báo cáo đã được đối chiếu với nhau: cùng các trận, cùng phiên bản đặc trưng `{r["features"]["feature_key"]}`, cùng file thô.
Các mô hình được huấn luyện ngày {run["started"][:10]} từ git commit `{(run["commit"] or "không rõ")[:10]}`; [bước 5](5_train.vi.md) có bản ghi đầy đủ của lần chạy.
"""


PAGES: dict[str, Callable[[Reports], str]] = {
    "1_sources": sources_page, "2_checks": checks_page, "3_eda": eda_page, "4_features": features_page,
    "5_train": train_page, "6_evaluate": evaluate_page, "7_summary": summary_page,
}  # fmt: skip


def write_all(r: Reports) -> None:
    for name, draw in CHARTS.items():
        charts.save(draw(r), name)
    for name, page in PAGES.items():
        write_markdown(name, page(r), vi=True)
