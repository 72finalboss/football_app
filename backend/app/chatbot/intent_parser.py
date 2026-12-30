"""Hybrid Bilingual (Vietnamese + English) What-If Intent Parser with optional LLM fallback."""

from __future__ import annotations

import json
import re

from app.chatbot.prompts import WHAT_IF_SYSTEM_PROMPT
from app.config import get_settings
from app.engine.momentum import format_minute_label
from app.schemas.match_schema import MatchStateSnapshot, TeamSide
from app.schemas.whatif_schema import ScenarioIntentType, ScenarioSpec, WhatIfQueryRequest

_NUMBER_WORDS: dict[str, int] = {
    word: n
    for words in ("một hai ba bốn năm sáu bảy tám chín mười", "one two three four five six seven eight nine ten")
    for n, word in enumerate(words.split(), start=1)
}

# What can happen in a clause
_RED_CARD = (
    r"thẻ\s*đỏ|bị\s*đuổi|(?:mất|thiếu)\s*(?:\w+\s+)?người|10\s*người|red\s*card|sent\s*off|dismissed|(?:10|ten)\s*men"
    r"|los(?:e|es|ing|t)\s+(?:\w+\s+)?(?:man|men|players?)\b|(?:a|one)\s+(?:man|player)\s+(?:down|less|short|light)\b"
)
_EQUALIZER = (
    r"gỡ\s*h(?:òa|oà)|san\s*bằng|cân\s*bằng\s*t[ỉỷ]\s*số|về\s*vạch\s*xuất\s*phát|quân\s*bình"
    r"|equaliz|equalis|level\s*the\s*score|draw\s*level"
)
_FALLS_BEHIND = r"(?:falls?|goe?s?)\s*behind"
_CONCEDES = (
    r"thủng\s*lưới|nhận\s+(?:\w+\s+){0,2}bàn\s*thua|bị\s*(?:ghi|dẫn\s*thêm|dẫn\s*trước|thủng)|phản\s*lưới"
    rf"|concede|let\s*in|own\s*goal|{_FALLS_BEHIND}"
)
_TAKES_LEAD = r"vươn\s*lên|dẫn\s*trước|takes?\s*the\s*lead|goe?s?\s*ahead"
_SCORES = (
    r"ghi\s+(?:\w+\s+){0,3}bàn|lập\s*công|mở\s*t[ỉỷ]\s*số|nâng\s*cách\s*biệt|nới\s*rộng|rút\s*ngắn"
    rf"|scores?|nets?\s*a|pulls?\s*one\s*back|(?:double|extend|increase)s?\s+(?:the|their)\s+lead|{_TAKES_LEAD}"
)
_EVENT = rf"{_RED_CARD}|{_EQUALIZER}|{_CONCEDES}|{_SCORES}"
_HOLDS = (
    r"giữ\s*nguyên|giữ\s*sạch\s*lưới|bảo\s*toàn|tử\s*thủ|giữ\s*t[ỉỷ]\s*số|không\s*(?:thay\s*)?đổi"
    r"|hold\s*(?:the\s*|this\s*)?(?:score|lead)|keep\s*(?:the\s*|this\s*|a\s*)?(?:score|lead|clean\s*sheet)|park\s*the\s*bus"
    r"|(?:score(?:line)?\s*)?(?:is\s+(?:the\s+same|unchanged)|(?:doesn't|does\s+not|won't)\s+change)|score(?:line)?\s*(?:holds?|stays?|remains?)"
    r"|nothing\s+(?:changes|happens)|(?:stays?|remains?)\s+(?:the\s+same(?:\s+score)?|at\s+|(?=\d+\s*[-–]\s*\d))"
)

# What a question asks about ("what are France's chances if ...", "... thì France có gỡ hòa được không"), not what it supposes
_ASKED_FIRST = r"^.*?\b(?:if|nếu)\b"
_ASKED_ABOUT = (
    rf"{_ASKED_FIRST}|\bthì(?!\w)(?:(?!(?:nếu|khi)\b).)*"
    r"|,\s*(?:then\s+)?(?:can|could|will|would|what|who|how|is|are|do|does)(?!\w).*"
)
# Taken out before the rest is read: a formation ("4-3-3") is no score, and what does not happen ("France don't score",
# "không bị thẻ đỏ") is no event. Up to four words may stand between the "not" and what it is about.
_NOT = (
    r"\b(?:no|not|never|nobody|no-one|neither|nor|without|cannot|\w+n't|(?:do|does|did|wo|ca)nt|miss(?:es|ed)?"
    r"|(?:fail(?:s|ed)?|unable)\s+to|không|chưa|chẳng|bỏ\s*lỡ)"
    r"(?:\s+(?!(?:but|and|if|when|still|only|mà|nhưng|và|nếu|khi|thì|vẫn|chỉ)\b)(?:\w|['-])+){0,4}?\s+"
)
_FORMATION = r"\d+(?:\s*[-–:]\s*\d+){2,}"
_NO_EVENT = (
    rf"{_FORMATION}|(?:goal|score)less|\bscores?\s+(?:no|nothing)\b"
    rf"|{_NOT}(?:{_HOLDS}|{_EVENT})"
)
# ... but nobody scoring, or a team not conceding, leaves the score as it is
_NOBODY_SCORES = (
    r"\b(?:nobody|no[\s-]*one|neither|no\s+(?:team|side))\s+(?:\w+\s+){0,3}score"
    r"|(?:\bno|\bwithout|(?:is|are)n't)\s+(?:\w+\s+){0,2}goals?\b"
    r"|(?:goal|score)less|(?:không|chưa|chẳng)\s+(?:có\s+|còn\s+)?(?:ai|đội\s*nào|bên\s*nào)\s+ghi"
    r"|hai\s*đội\s+(?:đều\s+|cùng\s+)?(?:không|chưa|chẳng)\s+ghi|không\s*bàn\s*thắng"
    r"|(?:không|chưa|chẳng)\s*(?:(?:có|còn|thêm)\s*)+bàn"
)
_CLEAN_SHEET = r"(?:không|chưa|chẳng)\s*(?:bị\s*|để\s*)?thủng\s*lưới|(?:n't|not|never)\s+concede"

# A question with one of these is about more than its minute, even when the rules above could not read it
_MORE_THAN_A_MINUTE = (
    rf"{_FORMATION}|{_EVENT}|\blos\w*\s+(?:\w+\s+)?lead\b|\bleads?\s+by\b|\bgoals?\b|\bcards?\b|\bmen\b"
    r"|penalt|injur(?!y\s*time)|substitut|\bsubs?\b|\bbrings?\s+on\b|vào\s*sân|formation|tactic|attack|\bvar\b|\bbàn\b|gỡ|thẻ|phạt"
    r"|chấn\s*thương|thay\s*(?:\w+\s+)?người|sơ\s*đồ|đội\s*hình|chiến\s*thuật|tấn\s*công"
)

# "France win 5-0" / "Pháp thua 0-2" give the larger number to the winner; "win probability if it is 2-1" does not
_LOSES = rf"\bthua\b|bị\s*dẫn|\blos(?:e|es|ing)\b|\blost\b|\bbeaten\b|\btrail(?:s|ing)?\b|{_FALLS_BEHIND}"
_WINS = r"\bthắng\b|\bdẫn\b|\blật\s*ngược\b|\bwins?\b|\bwon\b|\bwinning\b|\bbeats?\b|\bleads?\b|\bleading\b|\bahead\b"
_UP_TO_SCORE = (
    r"(?:(?:\s+(?!khi\b|nếu\b|ở\b)\w+)?(?:\s+với)?\s+t[ỉỷ]\s*số)?"  # "thắng (đậm) với tỉ số 2-1"
    r"(?:(?!nếu|khi\s|if\s|when\s|prob|chance|odds|t[ỉỷ]\s*số)[^\d,;])*$"
)
# "France go 2-0 up", "2-0 to France"
_UP_AFTER_SCORE = r"^\s*(?:up(?!\w|\s+(?:to|until|till)\b)|ahead\b)"
_DOWN_AFTER_SCORE = r"^\s*(?:down|behind)\b"
_SCORE_FOR = r"^\s*(?:to|for|cho|nghiêng\s*về)\s+(\S+(?:\s+\S+){0,2})"
# not the "10-15" of "10-15 phút nữa"
_SCORE = r"\b(\d{1,2})\s*[-–:]\s*(\d{1,2})(?!\d|\s*(?:(?:phút|minutes?|mins?)(?!\s*\d)|'|%))"

# What a side is called besides its name, and the words that only count when there is nothing better
_SIDES: dict[TeamSide, tuple[str, str]] = {
    "home": (r"đội\s*(?:chủ\s*)?nhà|chủ\s*nhà|\bhome\s*(?:team|side)\b|\bhosts?\b", r"\bchủ\b|\bhome\b"),
    "away": (r"đội\s*khách|\baway\s*(?:team|side)\b|\bvisit(?:ors?|ing)\b", r"\bkhách\b|\baway\b"),
}
# Team codes that are also words of a question count only in capitals: "can" is no Canada, "a man sent off" no Man United
_CODES_AND_WORDS = "and ban can con den for hai la man may min mot new nor per was".split()
# What stands before an event in a clause that names no team, when the event is still about the team named earlier: "(France
# score and) then get a red card", "they score"; not "Mbappé scores", "someone scores", "there is a red card"
_SAME_TEAM = (
    r"(?:.*\b(?:they|he|she|we|họ)(?!\w).*"
    r"|(?:(?:then|also|again|even|still|just|later|to|sau\s*đó|lại|còn|cũng|rồi|vẫn|chỉ)(?!\w)\s*)*"
    r"(?:(?:gets?|have|has|are|go|goes|sees?|receives?|picks?|manages?|plays?|loses?|reduced|down|bị|nhận|phải|được|để|chơi|đá|mất)"
    r"(?!\w).*)?)"
)
_BOTH_TEAMS = r"\bboth\b|cả\s*hai|\bđều\b"


class ScenarioNotUnderstoodError(ValueError):
    """The question names no scenario this match can still reach: better said than answered with something else."""

    def __init__(self, message_vi: str, message_en: str) -> None:
        super().__init__(message_en)
        self.message_vi = message_vi
        self.message_en = message_en


def _not_understood(home_team: str, away_team: str) -> ScenarioNotUnderstoodError:
    return ScenarioNotUnderstoodError(
        f"Tôi chưa hiểu câu hỏi này. Hãy nêu một biến cố kèm tên đội ({home_team} hoặc {away_team}), một tỉ số hoặc một "
        f"phút, ví dụ: “{away_team} ghi bàn thì sao?”",
        f"I didn't understand that. Name an event and its team ({home_team} or {away_team}), a score or a minute, for "
        f"example “What if {away_team} score?”",
    )


def _how_many(clause: str, what: str) -> int:
    """How many goals or cards: "2 more goals", "hai thẻ đỏ", "scores twice"; 1 when the clause does not say."""
    kind = r"(?:(?:more|own|late|quick|early|extra|further|straight|unanswered)\s*)?"
    number = rf"(\d+|{'|'.join(_NUMBER_WORDS)})"
    m = re.search(rf"\b{number}\s*{kind}(?:{what})", clause) or re.search(
        rf"\bscore[sd]?\s+{number}(?!\w|\s*(?:[-–:']|min|phút))", clause
    )
    if m is not None:
        return _NUMBER_WORDS.get(m.group(1)) or int(m.group(1))
    if re.search(r"hat[\s-]*trick", clause):
        return 3
    return 2 if re.search(r"\b(?:twice|brace|couple)\b", clause) else 1


def _clauses(text: str) -> list[str]:
    """`text` cut at its connectors ("vừa ... vừa ...", "và", "đồng thời", "and", "while", "if", "khi")."""
    cut = r"\bvừa\b|\bvà\b|\bđồng thời\b|\bcùng lúc\b|\bnếu\b|\bkhi\b|\band\b|\bwhile\b|\bif\b|\bwhen\b|,|;"
    return [c.strip() for c in re.split(cut, text) if c.strip()]


def _target_score(
    text: str, subject: TeamSide | None, state: MatchStateSnapshot, teams: tuple[str, str]
) -> tuple[int, int] | None:
    """The (home, away) score `text` names for `subject`'s team, None when it names none."""
    m = re.search(_SCORE, text)
    if m is None:
        return None
    s1, s2 = int(m.group(1)), int(m.group(2))
    before, after = text[: m.start()], text[m.end() :]
    score_for = re.search(_SCORE_FOR, after)
    winner = _detect_team_in_text(score_for.group(1), *teams) if score_for else None
    loses = winner is None and bool(
        re.search(rf"(?:{_LOSES}){_UP_TO_SCORE}", before) or re.search(_DOWN_AFTER_SCORE, after)
    )
    wins = winner is not None or (
        not loses and bool(re.search(rf"(?:{_WINS}){_UP_TO_SCORE}", before) or re.search(_UP_AFTER_SCORE, after))
    )
    team = winner or subject
    options = [(s1, s2), (s2, s1)]
    if wins or loses:
        if team is not None:
            home_wins = (team == "home") == wins
            options = [(max(s1, s2), min(s1, s2)) if home_wins else (min(s1, s2), max(s1, s2))]
        elif (state.home_goals, state.away_goals) not in options:
            raise _not_understood(*teams)  # someone wins 2-0, but the question does not say who
    for h, a in options:
        if h >= state.home_goals and a >= state.away_goals:
            return h, a
    now, asked = f"{state.home_goals}–{state.away_goals}", f"{options[0][0]}–{options[0][1]}"
    raise ScenarioNotUnderstoodError(
        f"Đang là {now} nên tỉ số không thể thành {asked}.",
        f"It is {now}, so the score cannot become {asked}.",
    )


def _detect_team_in_text(text: str, home_team: str, away_team: str) -> TeamSide | None:
    """The team a text snippet is about: the one it names first ("France beat Argentina", "the hosts beat France")."""
    low = re.sub(r"(?:\bagainst\b|vào\s*lưới).*", "", text.lower())
    home, away = home_team.lower(), away_team.lower()
    found: list[tuple[bool, float, TeamSide]] = []
    for side, name, other in (("home", home, away), ("away", away, home)):
        called, short_word = _SIDES[side]
        # "Bayern" for Bayern Munich: a word of one name that the other name does not have
        own = [rf"\b{w}\b" for w in re.findall(r"\w{4,}", name) if w not in re.findall(r"\w{4,}", other)]
        for pattern in (re.escape(name), called, short_word, *own):
            if pattern and (m := re.search(pattern, low)):
                # of two names at one place the longer one is meant: "Nigeria" also starts with "Niger"
                found.append((pattern == short_word, m.start() - len(m.group()) / 1000, side))
    return min(found, key=lambda f: f[:2])[2] if found else None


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
        r"(\d{1,2})\s*phút\s*(?:nữa|tới)",
        r"(?:another|next|more|for)\s*(\d{1,2})\s*(?:minutes?|mins?|')",
        r"(\d{1,2})\s*more\s*(?:minutes?|mins?)",
        r"\b(?:with)?in\s+(\d{1,2})\s*(?:minutes?|mins?)",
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

    # Explicit minute: "phút 65", "phút thứ 65", "minute 65", "65th minute", "at 65'", "65'", "at 65"
    abs_patterns = [
        r"(?:phút(?:\s*thứ)?|minute|min)\s*(\d{1,3})",
        r"\b(\d{1,3})(?:st|nd|rd|th)\s*min",
        r"(?:đến|tới|trước|ở|tại|at|until|till|before|by)\s*(\d{1,3})\s*'",
        r"\b(\d{1,3})\s*'",
        r"\b(?:đến|tới|lúc|at|until|till)\s+(\d{2,3})(?!\w|\s*(?:[-–:]\s*\d|%|men\b|players\b|người))",
    ]
    minutes = [int(n) for pat in abs_patterns for n in re.findall(pat, low)]
    if minutes:
        val = max(minutes)  # "score at 70' and equalize at 80'": both have happened at 80'
        if val > max(max_min, current_minute):
            end = format_minute_label(max_min, total_minutes)
            raise ScenarioNotUnderstoodError(
                f"Trận này dự kiến kết thúc ở phút {end}, nên không có phút {val}.",
                f"This match is expected to end at {end}, so there is no minute {val}.",
            )
        return float(val), True

    if re.search(r"(?:hết|kết\s*thúc)\s*hiệp\s*(?:1|một|đầu)|half[\s-]*time", low):
        return 45.0, True
    default_m = min(max_min, round(current_minute, 1))
    # "trong 10 phút cuối" (from their first minute), "with 10 minutes to go", "còn 10 phút"
    last = re.search(
        r"(\d{1,2})\s*phút\s*cuối|\blast\s+(\d{1,2})\s*min|(\d{1,2})\s*min\w*\s*(?:left|to\s*(?:go|play)|remain)"
        r"|còn\s*(\d{1,2})\s*phút",
        low,
    )
    if last:
        return max(default_m, float(total_minutes - int(next(filter(None, last.groups()))))), True
    if re.search(
        r"(?:cuối|hết|kết\s*thúc)\s*trận|phút\s*(?:cuối|chót)|(?:bù|hết)\s*giờ|end\s*of\s*the\s*(?:match|game)|full[\s-]*time"
        r"|final\s*whistle|last[\s-]*minute|(?:stoppage|injury)\s*time",
        low,
    ):
        return max(default_m, float(total_minutes)), True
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
    into a validated `ScenarioSpec`. Raises `ScenarioNotUnderstoodError` for a question that names no scenario, or one this
    match cannot reach.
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
        t_min = float(request.override_minute if request.override_minute is not None else current_minute)
        t_hg = max(
            current_state.home_goals,
            request.override_home_goals if request.override_home_goals is not None else current_state.home_goals,
        )
        t_ag = max(
            current_state.away_goals,
            request.override_away_goals if request.override_away_goals is not None else current_state.away_goals,
        )
        t_hr = max(
            current_state.home_reds,
            request.override_home_reds if request.override_home_reds is not None else current_state.home_reds,
        )
        t_ar = max(
            current_state.away_reds,
            request.override_away_reds if request.override_away_reds is not None else current_state.away_reds,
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
            description_vi=f"Giả lập phút {int(round(t_min))}': tỉ số {t_hg}-{t_ag}, thẻ đỏ {t_hr}-{t_ar}",
            description_en=f"Simulated at {int(round(t_min))}': score {t_hg}-{t_ag}, red cards {t_hr}-{t_ar}",
        )

    question = (request.question or "").strip().replace("’", "'")  # a phone types 80’ and don’t
    teams = (home_team, away_team)
    for name, code in zip(teams, (home_short, away_short), strict=True):
        if code:
            any_case = re.IGNORECASE if code.lower() not in _CODES_AND_WORDS else 0
            question = re.sub(rf"\b{re.escape(code)}\b", lambda _, name=name: name, question, flags=any_case)
    low = question.lower()
    for name in teams:  # one name, not two clauses: "beat Bosnia and Herzegovina 2-0"
        low = low.replace(name.lower(), name.lower().replace(" and ", " & "))
    supposed = re.sub(_ASKED_ABOUT, " ", low)
    happens = re.sub(_NO_EVENT, " ", supposed)
    not_understood = _not_understood(*teams)

    target_min, explicit_min = _extract_target_minute(
        question,
        current_minute=current_minute,
        total_minutes=total_minutes,
        added_time=added_time,
    )
    mentioned_team = _detect_team_in_text(question, *teams)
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
        )

    # 3. Hold / Park-the-Bus Queries ("giữ nguyên tỉ số ...", "hold the score ...")
    no_goal = re.search(_CLEAN_SHEET, supposed) or any(
        re.search(_NOBODY_SCORES, c) and _detect_team_in_text(c, *teams) is None for c in _clauses(supposed)
    )
    events = re.sub(_HOLDS, " ", happens)
    is_hold = (no_goal or re.search(_HOLDS, happens)) and not re.search(_EVENT, events)
    no_other_score = (None, (current_state.home_goals, current_state.away_goals))
    # not "it stays 2-0" at 1-0: a goal comes first
    if is_hold and _target_score(events, mentioned_team, current_state, teams) in no_other_score:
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
        )

    # 4. Clause-by-clause accumulator for single & compound events (Equalizer / Score / Goals / Red Cards)
    t_hg = current_state.home_goals
    t_ag = current_state.away_goals
    t_hr = current_state.home_reds
    t_ar = current_state.away_reds
    matched_intents: list[ScenarioIntentType] = []

    # "What are France's chances if they score?": France; "If they score, can France equalize?": it does not say
    asked_first = re.search(_ASKED_FIRST, low)
    active_team: TeamSide | None = _detect_team_in_text(asked_first.group(), *teams) if asked_first else None

    def whose(event: str, clause: str) -> TeamSide:
        """The team named right before an event ("Argentina bị France ghi bàn"), or else the one the clause is about."""
        before = re.split(event, clause, maxsplit=1)[0].strip()
        team = _detect_team_in_text(" ".join(before.split()[-2:]), *teams) or active_team
        someone_else = _detect_team_in_text(clause, *teams) is None and not re.fullmatch(_SAME_TEAM, before)
        if team is None or someone_else or re.search(_BOTH_TEAMS, clause):
            raise not_understood
        return team

    for clause in _clauses(events):
        active_team = _detect_team_in_text(clause, *teams) or active_team

        # Check Red Card in clause
        if re.search(_RED_CARD, clause):
            cards = _how_many(clause, r"thẻ\s*đỏ|red\s*cards?|players|men\b|cầu\s*thủ|người")
            cards = 1 if cards == 10 else cards  # "10 người", "ten men" are the ones left
            if whose(_RED_CARD, clause) == "home":
                t_hr += cards
            else:
                t_ar += cards
            matched_intents.append("red_card")
            continue

        # Check Equalizer in clause
        if re.search(_EQUALIZER, clause):
            if t_hg > t_ag:
                t_ag = t_hg
            elif t_ag > t_hg:
                t_hg = t_ag
            elif (t_hg, t_ag) == (current_state.home_goals, current_state.away_goals):  # not "France score and equalize"
                t_hg += 1
                t_ag += 1
            matched_intents.append("equalizer")
            continue

        # Check Explicit Scoreline (e.g., "lên 2-0", "tỉ số 2-1", "France win 3-2", "2-1 ở phút 70")
        score = _target_score(clause, active_team, current_state, teams)
        if score is not None:
            t_hg, t_ag = score
            matched_intents.append("score_change")
            continue

        # Check Goals: for the team named ("ghi thêm 1 bàn", "scores a goal") or against it ("thủng lưới", "concedes")
        conceded = re.search(_CONCEDES, clause) is not None
        if conceded or re.search(_SCORES, clause):
            to_home = (whose(_CONCEDES if conceded else _SCORES, clause) == "home") != conceded
            goals = _how_many(clause, r"bàn|goals?")
            if goals == 1 and re.search(r"\bgoals\b", clause):  # "a few goals"
                raise not_understood
            if re.search(rf"{_TAKES_LEAD}|{_FALLS_BEHIND}", clause):  # as many as it takes to be in front
                goals = max(1, goals + (t_ag - t_hg if to_home else t_hg - t_ag))
            if to_home:
                t_hg += goals
            else:
                t_ag += goals
            matched_intents.append("score_change")

    if max(t_hg, t_ag) > 15 or max(t_hr, t_ar) > 5:
        raise not_understood
    if matched_intents:
        return ScenarioSpec(
            intent_type="compound" if len(matched_intents) > 1 else matched_intents[0],
            target_minute=target_min,
            baseline_minute=target_min,
            compare_against_current=False,
            target_home_goals=t_hg,
            target_away_goals=t_ag,
            target_home_reds=t_hr,
            target_away_reds=t_ar,
            target_team=active_team,
            parser_source="rule_engine",
        )

    # 5. Optional Tier-2 LLM Fallback for unconstrained natural language
    llm_spec = await _try_llm_fallback(
        question=question,
        current_minute=current_minute,
        state=current_state,
        home_team=home_team,
        away_team=away_team,
    )
    if llm_spec is not None:
        return llm_spec

    # 6. Only a minute asked about ("Còn phút 80 thì sao?"): the score as it is until then
    if (
        not explicit_min
        or re.search(_MORE_THAN_A_MINUTE, low)
        or _target_score(low, mentioned_team, current_state, teams) not in no_other_score
    ):
        raise not_understood
    return ScenarioSpec(
        intent_type="hold_score",
        target_minute=target_min,
        baseline_minute=current_minute,
        compare_against_current=True,
        target_home_goals=current_state.home_goals,
        target_away_goals=current_state.away_goals,
        target_home_reds=current_state.home_reds,
        target_away_reds=current_state.away_reds,
        target_team=default_favored_team,
        parser_source="rule_engine",
    )
