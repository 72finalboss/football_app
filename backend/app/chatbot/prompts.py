"""System prompts and JSON schema definitions for optional Tier-2 LLM What-If fallback."""

WHAT_IF_SYSTEM_PROMPT = """You are a quantitative football match scenario parser.
Given the current match state (minute, home_goals, away_goals, home_reds, away_reds, home_team, away_team)
and a user's What-If question (in Vietnamese or English), extract the exact counterfactual parameters
as strict JSON with keys:
- intent_type: one of ["equalizer", "hold_score", "score_change", "red_card", "compound", "inverse_goals", "inverse_minute"]
- target_minute: float between 0 and 120
- compare_against_current: boolean (true when holding score over time from current minute to target_minute)
- target_home_goals: integer >= current home_goals
- target_away_goals: integer >= current away_goals
- target_home_reds: integer >= current home_reds
- target_away_reds: integer >= current away_reds
- target_team: "home" or "away" or null
- target_win_prob_threshold: float in (0, 1) or null
Return ONLY valid JSON with no markdown fences."""
