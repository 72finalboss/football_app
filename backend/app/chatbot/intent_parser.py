"""Hybrid Bilingual (Vietnamese + English) What-If Intent Parser with optional LLM fallback."""

from __future__ import annotations

import json
import re
from typing import Literal

from app.chatbot.prompts import WHAT_IF_SYSTEM_PROMPT
from app.config import get_settings
from app.schemas.match_schema import MatchStateSnapshot, TeamSide
from app.schemas.whatif_schema import ScenarioIntentType, ScenarioSpec, WhatIfQueryRequest

_NUMBER_WORDS_VI: dict[str, int] = {
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "năm": 5,
    "one": 1,
    "two": 2,
    "three": 3,
    "a": 1,
    "an": 1,
    "another": 1,
}


def _detect_team_in_text(
    text: str,
    home_team: str,
    away_team: str,
    home_short: str = "",
    away_short: str = "",
) -> TeamSide | None:
    """Detect whether a text snippet refers to the Home or Away team."""
    low = text.lower()

    # Check explicit team names first
    if home_team and home_team.lower() in low:
        return "home"
    if away_team and away_team.lower() in low:
        return "away"
    if home_short and re.search(rf"\b{re.escape(home_short.lower())}\b", low):
        return "home"
    if away_short and re.search(rf"\b{re.escape(away_short.lower())}\b", low):
        return "away"

    home_patterns = (
        r"đội\s*chủ\s*nhà",
        r"chủ\s*nhà",
        r"đội\s*nhà",
        r"\bchủ\b",
        r"\bhome\s*team\b",
        r"\bhome\s*side\b",
        r"\bhosts?\b",
        r"\bhome\b",
    )
    away_patterns = (
        r"đội\s*khách",
        r"\bkhách\b",
        r"\baway\s*team\b",
        r"\baway\s*side\b",
        r"\bvisitors?\b",
        r"\bvisiting\b",
        r"\baway\b",
    )

    h_pos = min(
        (m.start() for pat in home_patterns if (m := re.search(pat, low))),
        default=10_000,
    )
    a_pos = min(
        (m.start() for pat in away_patterns if (m := re.search(pat, low))),
        default=10_000,
    )
    if h_pos == 10_000 and a_pos == 10_000:
        return None
    return "home" if h_pos <= a_pos else "away"


def _extract_target_minute(
    text: str,
    current_minute: float,
    total_minutes: int = 90,
    added_time: int = 0,
) -> tuple[float, bool]:
    """Return (target_minute, was_explicit) parsed from Vietnamese or English expressions."""
    low = text.lower()
    max_min = float(total_minutes + max(0, added_time))

    # Relative offset: "thêm 15 phút", "thêm 15'", "another 15 minutes", "15 phút nữa"
    rel_patterns = [
        r"thêm\s*(\d{1,2})\s*(?:phút|'|p\b)",
        r"(\d{1,2})\s*phút\s*nữa",
        r"(?:another|next|more|for)\s*(\d{1,2})\s*(?:minutes?|mins?|')",
        r"(\d{1,2})\s*more\s*(?:minutes?|mins?)",
    ]
    for pat in rel_patterns:
        m = re.search(pat, low)
        if m:
            delta = float(m.group(1))
            return min(max_min, round(current_minute + delta, 1)), True

    # Stoppage syntax: "90+3"
    stop_m = re.search(r"\b90\s*\+\s*(\d{1,2})\b", low)
    if stop_m:
        return min(max_min, 90.0 + float(stop_m.group(1))), True

    # Explicit minute: "phút 65", "phút thứ 65", "minute 65", "at 65'", "65'"
    abs_patterns = [
        r"(?:phút(?:\s*thứ)?|minute|min)\s*(\d{1,3})",
        r"(?:đến|tới|trước|ở|tại|at|until|till|before|by)\s*(\d{1,3})\s*'",
        r"\b(\d{1,3})\s*'",
    ]
    for pat in abs_patterns:
        m = re.search(pat, low)
        if m:
            val = float(m.group(1))
            if 0.0 <= val <= 125.0:
                return min(max_min, val), True

    if "hết hiệp 1" in low or "half time" in low or "halftime" in low:
        return 45.0, True
    if "cuối trận" in low or "end of the match" in low:
        return float(total_minutes), True

    default_m = min(max_min, round(current_minute, 1))
    return default_m, False


def _extract_percentage_threshold(text: str) -> float | None:
    """Extract target win probability threshold like '95%' -> 0.95."""
    m = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", text)
    if m:
        val = float(m.group(1)) / 100.0
        if 0.05 <= val <= 0.999:
            return val
    return None


async def _try_llm_fallback(
    question: str,
    current_minute: float,
    state: MatchStateSnapshot,
    home_team: str,
    away_team: str,
) -> ScenarioSpec | None:
    """Optional Tier-2 LLM structured extraction via Gemini or OpenAI when API key exists."""
    settings = get_settings()
    context_prompt = (
        f"Current state: minute={current_minute}, {home_team} (home) {state.home_goals}-{state.away_goals} "
        f"{away_team} (away), reds={state.home_reds}-{state.away_reds}.\n"
        f"Question: {question}"
    )

    raw_json: str | None = None
    try:
        if settings.gemini_api_key:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=f"{WHAT_IF_SYSTEM_PROMPT}\n\n{context_prompt}",
            )
            raw_json = resp.text
        elif settings.openai_api_key:
            from openai import AsyncOpenAI

            oai = AsyncOpenAI(api_key=settings.openai_api_key)
            chat = await oai.chat.completions.create(
                model=settings.openai_model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": WHAT_IF_SYSTEM_PROMPT},
                    {"role": "user", "content": context_prompt},
                ],
                temperature=0.0,
            )
            raw_json = chat.choices[0].message.content
    except Exception:
        return None

    if not raw_json:
        return None

    try:
        cleaned = raw_json.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(cleaned)
        target_min = float(parsed.get("target_minute", current_minute))
        compare_cur = bool(parsed.get("compare_against_current", False))
        return ScenarioSpec(
            intent_type=parsed.get("intent_type", "score_change"),
            target_minute=target_min,
            baseline_minute=current_minute if compare_cur else target_min,
            compare_against_current=compare_cur,
            target_home_goals=max(state.home_goals, int(parsed.get("target_home_goals", state.home_goals))),
            target_away_goals=max(state.away_goals, int(parsed.get("target_away_goals", state.away_goals))),
            target_home_reds=max(state.home_reds, int(parsed.get("target_home_reds", state.home_reds))),
            target_away_reds=max(state.away_reds, int(parsed.get("target_away_reds", state.away_reds))),
            target_team=parsed.get("target_team"),
            target_win_prob_threshold=parsed.get("target_win_prob_threshold"),
            parser_source="llm_fallback",
            confidence=0.92,
        )
    except Exception:
        return None


async def parse_what_if_intent(
    request: WhatIfQueryRequest,
    current_minute: float,
    current_state: MatchStateSnapshot,
    home_team: str = "Chủ nhà",
    away_team: str = "Đội khách",
    home_short: str = "HOM",
    away_short: str = "AWY",
    total_minutes: int = 90,
    added_time: int = 0,
) -> ScenarioSpec:
    """
    Parse natural-language Vietnamese/English What-If questions or direct UI slider overrides
    into a validated `ScenarioSpec`.
    """
    # 1. Direct Interactive Scenario Sliders override
    if any(
        v is not None
        for v in (
            request.override_minute,
            request.override_home_goals,
            request.override_away_goals,
            request.override_home_reds,
            request.override_away_reds,
        )
    ):
        t_min = float(
            request.override_minute if request.override_minute is not None else current_minute
        )
        t_hg = max(
            current_state.home_goals,
            request.override_home_goals
            if request.override_home_goals is not None
            else current_state.home_goals,
        )
        t_ag = max(
            current_state.away_goals,
            request.override_away_goals
            if request.override_away_goals is not None
            else current_state.away_goals,
        )
        t_hr = max(
            current_state.home_reds,
            request.override_home_reds
            if request.override_home_reds is not None
            else current_state.home_reds,
        )
        t_ar = max(
            current_state.away_reds,
            request.override_away_reds
            if request.override_away_reds is not None
            else current_state.away_reds,
        )
        same_state = (
            t_hg == current_state.home_goals
            and t_ag == current_state.away_goals
            and t_hr == current_state.home_reds
            and t_ar == current_state.away_reds
        )
        compare_cur = same_state and abs(t_min - current_minute) > 0.5
        return ScenarioSpec(
            intent_type="hold_score" if compare_cur else "custom_slider",
            target_minute=t_min,
            baseline_minute=current_minute if compare_cur else t_min,
            compare_against_current=compare_cur,
            target_home_goals=t_hg,
            target_away_goals=t_ag,
            target_home_reds=t_hr,
            target_away_reds=t_ar,
            parser_source="slider",
            confidence=1.0,
            description_vi=f"Giả lập phút {int(round(t_min))}': tỉ số {t_hg}-{t_ag}, thẻ đỏ {t_hr}-{t_ar}",
            description_en=f"Simulated at {int(round(t_min))}': score {t_hg}-{t_ag}, red cards {t_hr}-{t_ar}",
        )

    question = (request.question or "").strip()
    low = question.lower()

    target_min, explicit_min = _extract_target_minute(
        question,
        current_minute=current_minute,
        total_minutes=total_minutes,
        added_time=added_time,
    )
    mentioned_team = _detect_team_in_text(
        question,
        home_team=home_team,
        away_team=away_team,
        home_short=home_short,
        away_short=away_short,
    )
    default_favored_team: TeamSide = (
        mentioned_team
        if mentioned_team is not None
        else ("away" if current_state.away_goals > current_state.home_goals else "home")
    )

    # 2. Inverse Target-Threshold Queries
    threshold = _extract_percentage_threshold(question)
    inverse_goal_keywords = (
        r"mấy\s*bàn",
        r"bao\s*nhiêu\s*bàn",
        r"cần\s*ghi",
        r"how\s*many\s*(?:more\s*)?goals",
        r"goals?\s*(?:needed|required)",
    )
    if any(re.search(pat, low) for pat in inverse_goal_keywords):
        eff_min = target_min if explicit_min else min(float(total_minutes), max(current_minute + 10.0, 75.0))
        eff_thresh = threshold if threshold is not None else 0.90
        return ScenarioSpec(
            intent_type="inverse_goals",
            target_minute=eff_min,
            baseline_minute=current_minute,
            compare_against_current=True,
            target_home_goals=current_state.home_goals,
            target_away_goals=current_state.away_goals,
            target_home_reds=current_state.home_reds,
            target_away_reds=current_state.away_reds,
            target_team=default_favored_team,
            target_win_prob_threshold=eff_thresh,
            parser_source="rule_engine",
            confidence=0.96,
        )

    inverse_min_keywords = (
        r"đến\s*phút\s*(?:mấy|nào|bao\s*nhiêu)",
        r"phút\s*(?:mấy|nào|bao\s*nhiêu)\s*thì",
        r"(?:what|which)\s*minute",
        r"how\s*long\s*must",
    )
    if any(re.search(pat, low) for pat in inverse_min_keywords) and threshold is not None:
        return ScenarioSpec(
            intent_type="inverse_minute",
            target_minute=float(total_minutes),
            baseline_minute=current_minute,
            compare_against_current=True,
            target_home_goals=current_state.home_goals,
            target_away_goals=current_state.away_goals,
            target_home_reds=current_state.home_reds,
            target_away_reds=current_state.away_reds,
            target_team=default_favored_team,
            target_win_prob_threshold=threshold,
            parser_source="rule_engine",
            confidence=0.95,
        )

    # 3. Hold / Park-the-Bus Queries ("giữ nguyên tỉ số ...", "hold the score ...")
    hold_keywords = (
        r"giữ\s*nguyên",
        r"bảo\s*toàn",
        r"tử\s*thủ",
        r"không\s*(?:có\s*thêm\s*bàn|thủng\s*lưới|bàn\s*thắng)",
        r"giữ\s*tỉ\s*số",
        r"giữ\s*tỷ\s*số",
        r"hold\s*(?:the\s*|this\s*)?(?:score|lead)",
        r"keep\s*(?:the\s*|this\s*)?(?:score|lead|clean\s*sheet)",
        r"stays?\s*(\d+\s*[-–]\s*\d+)?",
        r"park\s*the\s*bus",
    )
    is_hold = any(re.search(pat, low) for pat in hold_keywords if "stays" not in pat) or bool(
        re.search(r"\bstays?\s+(?:at\s+|the\s+same|\d+\s*[-–]\s*\d+)", low)
    )
    if is_hold and not re.search(r"thẻ\s*đỏ|red\s*card|sent\s*off|gỡ\s*hòa|equaliz", low):
        eff_min = (
            target_min
            if explicit_min and target_min > current_minute
            else min(float(total_minutes + added_time), current_minute + 15.0)
        )
        return ScenarioSpec(
            intent_type="hold_score",
            target_minute=eff_min,
            baseline_minute=current_minute,
            compare_against_current=True,
            target_home_goals=current_state.home_goals,
            target_away_goals=current_state.away_goals,
            target_home_reds=current_state.home_reds,
            target_away_reds=current_state.away_reds,
            target_team=default_favored_team,
            parser_source="rule_engine",
            confidence=0.98,
        )

    # 4. Clause-by-clause accumulator for single & compound events (Equalizer / Score / Goals / Red Cards)
    t_hg = current_state.home_goals
    t_ag = current_state.away_goals
    t_hr = current_state.home_reds
    t_ar = current_state.away_reds
    matched_intents: list[ScenarioIntentType] = []

    # Split compound clauses on connectors ("vừa ... vừa ...", "và", "đồng thời", "and", "while")
    clauses = [
        c.strip()
        for c in re.split(r"\bvừa\b|\bvà\b|\bđồng thời\b|\bcùng lúc\b|\band\b|\bwhile\b|,|;", low)
        if c.strip()
    ]
    if not clauses:
        clauses = [low]

    active_team: TeamSide | None = mentioned_team

    for clause in clauses:
        clause_team = _detect_team_in_text(
            clause,
            home_team=home_team,
            away_team=away_team,
            home_short=home_short,
            away_short=away_short,
        )
        if clause_team is not None:
            active_team = clause_team

        # Check Red Card in clause
        if re.search(
            r"thẻ\s*đỏ|bị\s*đuổi|mất\s*người|thiếu\s*người|10\s*người|red\s*card|sent\s*off|dismissed|10\s*men",
            clause,
        ):
            rc_team: TeamSide = active_team or "home"
            count_m = re.search(r"(\d)\s*(?:thẻ\s*đỏ|red\s*cards?)", clause)
            rc_delta = int(count_m.group(1)) if count_m else 1
            if rc_team == "home":
                t_hr += rc_delta
            else:
                t_ar += rc_delta
            matched_intents.append("red_card")
            continue

        # Check Equalizer in clause
        if re.search(
            r"gỡ\s*hòa|san\s*bằng|về\s*vạch\s*xuất\s*phát|quân\s*bình|equaliz|equalis|level\s*the\s*score|draw\s*level",
            clause,
        ):
            if t_hg > t_ag:
                t_ag = t_hg
            elif t_ag > t_hg:
                t_hg = t_ag
            else:
                t_hg += 1
                t_ag += 1
            matched_intents.append("equalizer")
            continue

        # Check Explicit Scoreline (e.g., "lên 2-0", "tỉ số 2-1", "make it 2-1")
        score_m = re.search(
            r"(?:tỉ\s*số|tỷ\s*số|lên|xuống|thành|hòa|make\s*it|score(?:\s*is|\s*becomes)?|to)\s*(\d{1,2})\s*[-–:]\s*(\d{1,2})",
            clause,
        )
        if score_m:
            s1, s2 = int(score_m.group(1)), int(score_m.group(2))
            # If away team is subject of "nâng tỉ số lên 2-0" while leading 0-1, orient if needed
            if active_team == "away" and s1 > s2 and current_state.away_goals >= current_state.home_goals and s2 >= current_state.home_goals and s1 >= current_state.away_goals and s1 < current_state.home_goals:
                t_hg, t_ag = max(t_hg, s2), max(t_ag, s1)
            else:
                if s1 >= current_state.home_goals and s2 >= current_state.away_goals:
                    t_hg, t_ag = s1, s2
                elif s2 >= current_state.home_goals and s1 >= current_state.away_goals:
                    t_hg, t_ag = s2, s1
            matched_intents.append("score_change")
            continue

        # Check Conceding / Being Scored Against ("bị dẫn thêm 1 bàn", "thủng lưới", "concedes")
        if re.search(
            r"thủng\s*lưới|nhận\s*(?:thêm\s*)?(?:\d+\s*)?bàn\s*thua|bị\s*(?:ghi|dẫn\s*thêm|thủng)|concede|let\s*in",
            clause,
        ):
            victim: TeamSide = active_team or "home"
            scorer: TeamSide = "away" if victim == "home" else "home"
            num_m = re.search(r"(\d+)\s*(?:bàn|goals?)", clause)
            g_delta = int(num_m.group(1)) if num_m else 1
            if scorer == "home":
                t_hg += g_delta
            else:
                t_ag += g_delta
            matched_intents.append("score_change")
            continue

        # Check Scoring Goals ("ghi thêm 1 bàn", "mở tỉ số", "dẫn trước", "scores a goal")
        if re.search(
            r"ghi\s*(?:thêm\s*)?(?:\w+\s*)?bàn|mở\s*tỉ\s*số|mở\s*tỷ\s*số|vươn\s*lên|dẫn\s*trước|nâng\s*cách\s*biệt|nới\s*rộng|scores?|nets?\s*a|takes?\s*the\s*lead",
            clause,
        ):
            scorer_side: TeamSide = active_team or "home"
            num_m = re.search(r"(\d+)\s*(?:bàn|goals?)", clause)
            g_delta = 1
            if num_m:
                g_delta = int(num_m.group(1))
            else:
                for word, w_val in _NUMBER_WORDS_VI.items():
                    if re.search(rf"\b{re.escape(word)}\s*(?:bàn|goals?)\b", clause):
                        g_delta = w_val
                        break
            if scorer_side == "home":
                t_hg += g_delta
            else:
                t_ag += g_delta
            matched_intents.append("score_change")

    if matched_intents:
        unique_kinds = set(matched_intents)
        final_intent: ScenarioIntentType = (
            "compound" if len(matched_intents) > 1 and len(unique_kinds) > 1 else matched_intents[0]
        )
        if len(matched_intents) > 1:
            final_intent = "compound"
        return ScenarioSpec(
            intent_type=final_intent,
            target_minute=target_min,
            baseline_minute=target_min,
            compare_against_current=False,
            target_home_goals=t_hg,
            target_away_goals=t_ag,
            target_home_reds=t_hr,
            target_away_reds=t_ar,
            target_team=active_team,
            parser_source="rule_engine",
            confidence=0.95,
        )

    # 5. Standalone bare scoreline anywhere in prompt (e.g. "2-1 ở phút 70")
    bare_score = re.search(r"\b(\d{1,2})\s*[-–:]\s*(\d{1,2})\b", low)
    if bare_score:
        s1 = max(current_state.home_goals, int(bare_score.group(1)))
        s2 = max(current_state.away_goals, int(bare_score.group(2)))
        return ScenarioSpec(
            intent_type="score_change",
            target_minute=target_min,
            baseline_minute=target_min,
            compare_against_current=False,
            target_home_goals=s1,
            target_away_goals=s2,
            target_home_reds=current_state.home_reds,
            target_away_reds=current_state.away_reds,
            target_team=mentioned_team,
            parser_source="rule_engine",
            confidence=0.88,
        )

    # 6. Optional Tier-2 LLM Fallback for unconstrained natural language
    llm_spec = await _try_llm_fallback(
        question=question,
        current_minute=current_minute,
        state=current_state,
        home_team=home_team,
        away_team=away_team,
    )
    if llm_spec is not None:
        return llm_spec

    # 7. Graceful time-projection fallback if user only asked about a future minute ("Còn phút 80 thì sao?")
    eff_min = (
        target_min
        if explicit_min
        else min(float(total_minutes + added_time), current_minute + 15.0)
    )
    return ScenarioSpec(
        intent_type="hold_score",
        target_minute=eff_min,
        baseline_minute=current_minute,
        compare_against_current=True,
        target_home_goals=current_state.home_goals,
        target_away_goals=current_state.away_goals,
        target_home_reds=current_state.home_reds,
        target_away_reds=current_state.away_reds,
        target_team=default_favored_team,
        parser_source="rule_engine",
        confidence=0.75,
    )
