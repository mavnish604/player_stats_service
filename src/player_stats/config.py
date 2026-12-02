from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="PLAYER_STATS_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "Football Player Match Stats API"
    app_version: str = "1.0.0"
    environment: str = "production"
    log_level: str = "INFO"

    # Security settings (comma-separated values in env vars)
    api_keys: str = ""
    allowed_origins: str = "*"

    @property
    def api_keys_list(self) -> list[str]:
        return [k.strip() for k in self.api_keys.split(",") if k.strip()]

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()] or ["*"]

    # HTTP & Retry settings
    http_timeout_seconds: float = 12.0
    http_max_retries: int = 2
    http_retry_backoff_base: float = 0.5

    # Circuit Breaker settings
    cb_failure_threshold: int = 3
    cb_recovery_timeout_seconds: float = 120.0

    # Cache settings
    cache_db_path: str = "player_stats_cache.db"
    cache_ttl_finished_seconds: int = 86400 * 7  # 7 days for completed matches
    cache_ttl_live_seconds: int = 60  # 1 minute for live/recent matches
    cache_memory_max_items: int = 512

    # Optional API keys for paid/registered backup providers
    api_football_key: str | None = None
    football_data_api_key: str | None = None

    # External Rankings PostgreSQL Database URL
    ranking_database_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("RANKING_DATABASE_URL", "PLAYER_STATS_RANKING_DATABASE_URL"),
    )
    sync_cache_db_path: str = "season_sync_cache.db"

    # Rate limits (requests per minute per upstream)
    fotmob_rpm: int = 30
    sofascore_rpm: int = 30
    fbref_rpm: int = 12
    understat_rpm: int = 20
    api_football_rpm: int = 30


settings = Settings()
