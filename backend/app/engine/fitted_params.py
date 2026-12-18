"""The fitted model parameters: `calibrated_params.json`, written by `scripts/fit_and_backtest.py`, validated once into
`FittedParams`. The committed file is the only source: a missing or invalid file raises, and an unknown or renamed key
fails validation."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FITTED_PARAMS_PATH = Path(__file__).resolve().parent / "calibrated_params.json"


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StoppageRemaining(_Block):
    """Second-half stoppage still to come once `played_min[k]` minutes of it have been played and the match is still
    being played: the mean over the matches whose stoppage lasted longer, made non-increasing in k (weights:
    `matches_still_playing`); past the last grid minute the last value carries on. `p99_min`: the 99th percentile of
    the stoppage, the latest an estimated clock runs to. `source`: which matches (the served table: recent ESPN
    matches; the in-play fit's training matches keep their own, `inplay_fit.training_stoppage`)."""

    played_min: tuple[float, ...]
    expected_remaining_min: tuple[float, ...]
    matches_still_playing: tuple[int, ...]
    p99_min: float
    source: str | None = None
    n_matches: int | None = None

    @model_validator(mode="after")
    def _check(self) -> StoppageRemaining:
        played, remaining = self.played_min, self.expected_remaining_min
        if not played or played[0] != 0 or len(remaining) != len(played) or len(self.matches_still_playing) != len(played):
            raise ValueError("stoppage_2h_remaining: one value per played minute, starting at 0")
        if any(b <= a for a, b in zip(played, played[1:], strict=False)):
            raise ValueError("stoppage_2h_remaining: played minutes must increase")
        if any(r <= 0 for r in remaining) or any(b > a for a, b in zip(remaining, remaining[1:], strict=False)):
            raise ValueError("stoppage_2h_remaining: the time left must be positive and never grow")
        return self


class DatasetSummary(_Block):
    source: str
    competitions: tuple[str, ...]
    total_matches: int
    train_matches: int
    test_matches: int
    total_shots_fitted: int
    total_pitch_events: int
    international_results_matches: int


class InternationalGlmFit(_Block):
    half_life_days: float
    l2_tau: float
    friendly_weight: float
    window_days: int


class InternationalEloFit(_Block):
    home_advantage: float
    # written by fits that choose the K rule and margin power on validation; absent from older fits (defaults apply)
    k_base: float | None = None
    k_importance_power: float | None = None
    margin_power: float | None = None
    k_rule: str | None = None
    k_factors: dict[str, int] | None = None  # report only, written by older fits
    lambda_coefs: tuple[float, ...]
    lambda_link: str


class InternationalPriorFit(_Block):
    source: str
    results_url: str
    statsbomb_competition_ids: tuple[int, ...]
    glm: InternationalGlmFit
    elo: InternationalEloFit
    blend_w_glm: float
    min_matches: int | None = None  # absent from older fits
    selection: dict[str, Any] | None = None  # absent from older fits
    validation_window: tuple[str, str]
    validation_matches: int
    validation_logloss_by_w_glm: dict[str, float]
    fresh_test: dict[str, Any]
    fallback_lambdas: tuple[float, float]


class ClubGlmFit(_Block):
    half_life_days: float
    l2_tau: float
    window_days: int
    country_tau: float | None  # None: no country offsets


class ClubEloFit(_Block):
    k: float
    margin_power: float | None = None  # absent from older fits
    cup_k: float
    home_advantage: float
    lambda_coefs: tuple[float, ...]
    lambda_link: str


class ClubShotsFit(_Block):
    stat: Literal["sot", "shots"] | None  # None: shot-based form not adopted
    half_life_days: float
    l2_tau: float
    link: float
    blend: tuple[float, float, float]
    formula: str


class ClubAdjustmentsFit(_Block):
    coefs: dict[str, tuple[float, float]]  # adopted group -> (own side, opponent side); empty: none adopted
    form_matches: int
    formula: str


class SeasonFallbackFit(_Block):
    global_home_goals: float
    global_away_goals: float
    k_team: float
    k_base: float
    validation_matches: int
    validation_logloss: dict[str, float]


class ClubCupOnlyFit(_Block):
    """Clubs from countries without league data, rated from their European cup results (club_ratings docstring)."""

    adopted: bool  # False: such fixtures keep the fallback prior
    l2_tau: float
    country_tau: float
    formula: str
    coverage: dict[str, Any]
    selection: dict[str, Any]
    fresh_test: dict[str, Any]
    country_offsets: dict[str, float]  # mu + epsilon per country, at the end of the data


class ClubPriorFit(_Block):
    source: str
    divisions: tuple[str, ...]
    history: tuple[str, str]
    glm: ClubGlmFit
    elo: ClubEloFit
    blend_w_glm: float
    min_matches: int | None = None  # absent from older fits
    shots: ClubShotsFit
    adjustments: ClubAdjustmentsFit
    selection: dict[str, Any]
    season_fallback: SeasonFallbackFit
    fallback_lambdas: tuple[float, float]
    fresh_test: dict[str, Any]
    statsbomb_catalog_coverage: dict[str, int]
    aliases_learned: dict[str, int]
    cup_linking: dict[str, Any]
    cup_coverage: dict[str, Any]
    cup_fresh_test: dict[str, Any]
    country_strength_offsets: dict[str, float]
    cross_league_note: str
    cup_only: ClubCupOnlyFit | None = None  # absent from older fits: such clubs are not rated


class MomentumScales(_Block):
    shots_10m: float
    xg_5m_decay: float
    xg_15m_decay: float
    box_shots_15m: float
    field_tilt_15m: float


class MomentumWeights(_Block):
    w_shots_10m: float
    w_xg_5m_decay: float
    w_xg_15m_decay: float
    w_box_shots_15m: float
    w_field_tilt_15m: float


class GameStateParams(_Block):
    lead1_early: float
    lead1_counter_late: float
    trail1_base: float
    trail1_late: float
    lead2plus: float
    trail2plus: float


class TimeBucketTemperatures(_Block):
    t_0_30: float
    t_30_60: float
    t_60_90p: float


class ShotCountXgProxy(_Block):
    per_shot_on_target: float
    per_other_shot: float
    n_team_matches: int
    r2: float


class FirstKickerFit(_Block):
    """Who wins a shoot-out when kicking first, over full-international shoot-outs (martj42's shootouts.csv)."""

    source: str
    n_shootouts: int
    win_rate: float | None
    se: float | None
    n_shootouts_after: int
    win_rate_after: float | None
    se_after: float | None


class ShootoutFit(_Block):
    n_shootouts: int  # StatsBomb shoot-outs (kick conversion, keeper saves)
    kicks: int
    conversion_rate: float
    keeper_save_share: float
    first_kicker_win_rate: float  # reported only: the shoot-out model is symmetric (the coin toss is not known before)
    first_kicker: FirstKickerFit | None = None


class PositionBaseline(_Block):
    player_minutes: float
    players: int
    xg_per90: float
    xg_prior_minutes: float | None  # None: no between-player spread to shrink with
    xa_per90: float
    xa_prior_minutes: float | None
    def_actions_per90: float


class RedCardFit(_Block):
    beta_self: float
    beta_self_se: float
    beta_opp: float
    beta_opp_se: float
    n_matches: int
    n_red_cards: int
    hazard_home_per_min: float
    hazard_away_per_min: float


class FatigueFit(_Block):
    onset_minute: float
    decay_per_35m: float
    floor: float
    max_observed_minutes_on_pitch: float
    pressing_actions: int
    player_minutes: float
    nll_by_onset: dict[str, float]


class ShotXgLogistic(_Block):
    features: tuple[str, ...]
    weights: tuple[float, ...]
    l2_strength: float | None = None  # chosen by 5-fold cross-validation grouped by match
    l2_cross_validation: dict[str, float] = Field(default_factory=dict)  # out-of-fold log-loss per shot by strength
    single_team_seasons: dict[str, Any] = Field(default_factory=dict)  # the fit without them (report only)
    penalty_conversion_rate: float
    out_of_sample_brier: float
    out_of_sample_roc_auc: float
    out_of_sample_pr_auc: float
    out_of_sample_f1_max: float


class PostureFit(_Block):
    attack_mult: float
    defense_mult: float
    sample_minutes: float
    attack_se: float
    defense_se: float


class CheckpointAccuracy(_Block):
    minute: int
    top1_exact_pct: float
    top3_exact_pct: float
    goal_mae: float
    brier: float


class ReliabilityBin(_Block):
    bin_label: str
    predicted_mean: float
    observed_freq: float
    count: int


class BacktestMetrics(_Block):
    multiclass_brier: float
    multiclass_log_loss: float
    rps_overall: float
    rps_inplay: float
    macro_f1_overall: float
    weighted_f1_overall: float
    macro_roc_auc_overall: float
    macro_f1_inplay: float
    macro_roc_auc_inplay: float
    calibration_ece: float
    exact_score_top1_prematch_pct: float
    exact_score_top3_prematch_pct: float
    goal_mae_prematch: float
    exact_score_top1_inplay_pct: float
    exact_score_top3_inplay_pct: float
    goal_mae_inplay: float
    checkpoint_accuracy: tuple[CheckpointAccuracy, ...]
    reliability_bins: tuple[ReliabilityBin, ...]
    prior_comparison: dict[str, Any]
    # report only (`scripts/holdout_report.py`; nothing in them chose a setting): the holdout by the inputs each feed
    # gives the model, its checkpoints after 75' and in stoppage, and the club and ESPN feed-replay holdouts
    by_input_profile: dict[str, Any] = Field(default_factory=dict)
    late_checkpoints: dict[str, Any] = Field(default_factory=dict)
    report_holdouts: dict[str, Any] = Field(default_factory=dict)


class FittedParams(_Block):
    schema_version: str
    dataset_summary: DatasetSummary
    international_prior: InternationalPriorFit
    club_prior: ClubPriorFit
    prior_sources: dict[str, int]
    time_intensity_15min_shares: Annotated[tuple[float, ...], Field(min_length=6, max_length=6)]
    time_intensity_5min_shares: Annotated[tuple[float, ...], Field(min_length=18, max_length=18)]
    stoppage_1h_goal_share: float
    stoppage_2h_goal_share: float
    mean_stoppage_1h_min: float
    mean_stoppage_2h_min: float
    stoppage_2h_weight_per_min: float
    stoppage_2h_remaining: StoppageRemaining
    extra_time_intensity_factor: float
    dixon_coles_rho: float
    bayesian_prior_kappa: float
    possession_pace_coef: float
    momentum_scales: MomentumScales
    inplay_params_at_bound: tuple[int, ...]
    # how the in-play settings were fitted, and the plan 07 item 3 diagnostics (out of fold and on the holdout)
    inplay_fit: dict[str, Any] = Field(default_factory=dict)
    shot_count_xg_proxy: ShotCountXgProxy
    shootout: ShootoutFit
    game_state_params: GameStateParams
    momentum_weights: MomentumWeights
    time_bucket_temperatures: TimeBucketTemperatures
    player_position_baselines: dict[str, PositionBaseline]
    penalty_conversion_prior_strength: float | None  # None: no between-player spread to shrink with
    red_card_beta_self: float
    red_card_beta_opp: float
    red_card_fit: RedCardFit
    fatigue_onset_minute: float
    fatigue_decay_per_35m: float
    fatigue_floor: float
    fatigue_fit: FatigueFit
    shot_xg_logistic: ShotXgLogistic
    formation_postures: dict[str, PostureFit]  # postures with too few minutes to estimate are left out
    backtest_metrics: BacktestMetrics


@lru_cache(maxsize=1)
def get_fitted_params() -> FittedParams:
    """The committed fit, read and validated once."""
    return FittedParams.model_validate(json.loads(FITTED_PARAMS_PATH.read_text(encoding="utf-8")))


def reload_fitted_params() -> FittedParams:
    """Drop the cached fit and read the file again."""
    get_fitted_params.cache_clear()
    return get_fitted_params()


def default_prematch_lambdas() -> tuple[float, float]:
    """Mean home / away goals per match in the fitted club results (used only when nothing about the teams is known)."""
    sf = get_fitted_params().club_prior.season_fallback
    return sf.global_home_goals, sf.global_away_goals


def default_added_time() -> int:
    """Expected second-half stoppage when nothing else is known: the mean of recent matches (ESPN final clocks),
    rounded."""
    return int(round(get_fitted_params().mean_stoppage_2h_min))
