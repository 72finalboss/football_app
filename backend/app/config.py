"""Application settings and quantitative model hyperparameters."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings for Backend API, Cache, DB, and Quantitative Engine."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Live Match Win-Probability & What-If Simulator API"
    app_version: str = "1.0.0"
    debug: bool = False

    # CORS
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "capacitor://localhost",
            "http://localhost",
            "*",
        ]
    )

    # Infrastructure
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_cache_ttl_seconds: int = 300
    database_url: str = "sqlite+aiosqlite:///./football_prob.db"

    # Optional external integrations
    football_api_key: str = ""
    football_api_base_url: str = "https://v3.football.api-sports.io"
    enable_public_scoreboard: bool = True
    enable_demo_replay: bool = True

    # Optional LLM fallback for open-ended What-If questions
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Quantitative model hyperparameters (calibrated to Premier League / Opta data)
    default_lambda_home: float = 1.55
    default_lambda_away: float = 1.20
    default_dixon_coles_rho: float = -0.10
    red_card_beta_self: float = 0.38
    red_card_beta_opp: float = 0.28
    score_matrix_size: int = 11  # 0..10 x 0..10 (121 exact score cells)


@lru_cache
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()
