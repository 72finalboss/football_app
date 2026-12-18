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
    # football-data.org v4 (free token: https://www.football-data.org/client/register; free tier = 10 requests/min)
    football_data_api_token: str = ""
    football_data_base_url: str = "https://api.football-data.org/v4"
    enable_public_scoreboard: bool = True
    # Background sync of today's fixtures: 1 request/min to football-data.org stays far below its free 10/min limit
    enable_live_auto_sync: bool = True
    live_auto_sync_interval_seconds: float = 60.0
    enable_demo_replay: bool = True

    # Optional LLM fallback for open-ended What-If questions
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Prospective ledger: log 0' predictions before kick-off, score them after full time (see prospective_ledger.py)
    enable_prospective_ledger: bool = True
    prospective_ledger_interval_seconds: float = 1800.0
    prospective_ledger_initial_delay_seconds: float = 120.0

    # A database that cannot be reached at start-up (a hosted one may be paused or restarting) is tried again this
    # often until it answers, instead of the app running without it until the next restart
    database_retry_seconds: float = 60.0

    # Render Free stops an instance after 15 minutes without a request, and the live poller and the ledger stop with
    # it. KEEP_AWAKE=true makes the app request its own health check through its public URL (KEEP_AWAKE_URL, else the
    # RENDER_EXTERNAL_URL that Render sets) at this interval (see keep_awake.py).
    keep_awake: bool = False
    keep_awake_url: str = ""
    render_external_url: str = ""
    keep_awake_interval_seconds: float = 300.0

    # Model parameters live in app/engine/calibrated_params.json (fitted by scripts/fit_and_backtest.py)
    score_matrix_size: int = 11  # 0..10 x 0..10 (121 exact score cells)


@lru_cache
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()
