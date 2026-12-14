"""Bundled replays must not give their result away before it happens: the competition title and the headline say only
what is known at the minute the replay opens (the score then), and the bundled files match the fit's generator."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fit_and_backtest as fb  # noqa: E402

BUNDLE_DIR = Path(__file__).resolve().parents[1] / "app" / "data" / "statsbomb_bundled"
TEXT_KEYS = ("league_vi", "league_en", "headline_vi", "headline_en")
# outcome words in either language (extra time, shoot-out, red card, comeback, late goals, ...)
SPOILER_WORDS = re.compile(
    r"shoot-?out|penalt|extra time|\bET\b|red card|comeback|miracle|thriller|equali[sz]er|winner|brace|strike|"
    r"impact|before|hiệp phụ|luân lưu|thẻ đỏ|lịch sử|ngược dòng|gỡ|ghi bàn|siêu dự bị|trước khi|ngay trước",
    re.IGNORECASE,
)
SCORE = re.compile(r"(\d+)\s*[–-]\s*(\d+)")


def _bundle(sb_id: int) -> dict:
    return json.loads((BUNDLE_DIR / f"sb-{sb_id}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("spec", fb.FLAGSHIP_BUNDLES, ids=lambda s: f"sb-{s['sb_id']}")
def test_bundled_titles_match_the_generator_and_reveal_nothing(spec: dict) -> None:
    bundle = _bundle(spec["sb_id"])
    for key in TEXT_KEYS:
        assert bundle[key] == spec[key], key
        assert not SPOILER_WORDS.search(spec[key]), (key, spec[key])
    for key in ("league_vi", "league_en"):
        assert not SCORE.search(spec[key]), (key, spec[key])


@pytest.mark.parametrize("spec", fb.FLAGSHIP_BUNDLES, ids=lambda s: f"sb-{s['sb_id']}")
def test_headline_score_is_the_score_at_the_opening_minute(spec: dict) -> None:
    bundle = _bundle(spec["sb_id"])
    t0 = float(spec["initial_minute"])
    goals = [e for e in bundle["events"] if e["type"] == "goal" and float(e["minute"]) < t0]
    at_open = (sum(e["team"] == "home" for e in goals), sum(e["team"] == "away" for e in goals))
    for key in ("headline_vi", "headline_en"):
        scores = SCORE.findall(spec[key])
        assert [tuple(map(int, s)) for s in scores] == [at_open], (key, spec[key], at_open)
