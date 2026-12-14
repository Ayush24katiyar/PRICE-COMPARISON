from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration; environment variable names match field names."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    default_lat: float = 28.6139
    default_lng: float = 77.2090
    cache_ttl: int = 120
    provider_timeout: float = 25.0
    # Persistent contexts make warm platform calls ~5-8s; 20s is headroom,
    # not the mechanism that makes them fit.
    search_deadline: float = 20.0
    breaker_threshold: int = 3
    breaker_cooldown: float = 120.0
    # Re-warm platform sessions periodically so WAF tokens stay fresh.
    warmup_interval: float = 600.0
    headless: bool = True
    browser_channel: str = "chrome"
    profile_dir: str = ".browser"
    proxy_url: str | None = None
    frontend_origins: str = "http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
