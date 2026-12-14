from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration; environment variable names match field names."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    default_lat: float = 28.5506021
    default_lng: float = 77.3505128
    cache_ttl: int = 120
    # Per-provider timeout must fire before the overall search deadline, or a
    # slow platform surfaces as "search deadline exceeded" and the breaker
    # never records a real timeout. Warm runs measured 1.6-11.6s, so 17s is
    # headroom below the 20s deadline rather than the mechanism that makes
    # them fit.
    provider_timeout: float = 17.0
    # A platform that has never completed a search since boot gets a short budget so one blocked platform cannot dominate the response; once it succeeds it uses provider_timeout.
    cold_provider_timeout: float = 6.0
    # Wraps the whole provider gather; must stay above provider_timeout.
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
    search_rate_limit: int = 10
    search_rate_window: float = 60.0
    # X-Forwarded-For is spoofable and must stay off unless a trusted proxy sets it.
    trust_forwarded_for: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
