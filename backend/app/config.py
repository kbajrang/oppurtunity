from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="OPPS_", extra="ignore")

    database_url: str = "postgresql+psycopg://opps:opps@localhost:5432/opps"

    # Identity. A real contact makes it easy for site admins to reach you.
    contact: str = ""
    user_agent_name: str = "OpportunityScoutBot/0.1"

    # Politeness / limits
    request_timeout: float = 20.0
    max_retries: int = 2
    max_html_bytes: int = 5_000_000
    default_delay: float = 1.5          # min seconds between request starts per host
    max_robots_delay: float = 10.0      # cap on honoured Crawl-delay
    concurrency: int = 3
    verify_ssl: bool = True

    # Crawl budget (per run; can be overridden per run)
    max_pages: int = 150
    max_depth: int = 5
    max_seconds: int = 900
    pattern_cap: int = 50               # max pages per URL "shape" (calendar/pagination trap guard)
    sitemap_url_limit: int = 2000
    externals_record_cap: int = 500

    # JS rendering
    enable_js_fallback: bool = True
    js_min_text_chars: int = 400
    js_timeout_ms: int = 25_000

    @property
    def user_agent(self) -> str:
        if self.contact:
            return f"{self.user_agent_name} (+contact: {self.contact})"
        return self.user_agent_name


@lru_cache
def get_settings() -> Settings:
    return Settings()
