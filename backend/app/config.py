"""Settings. Every secret is read from the environment / .env and stays server-side."""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "sqlite:///./atlas.db"
    redis_url: str = ""
    atlas_internal_token: str = ""  # shared secret between the web server and this API

    # The SEC requires automated clients to identify themselves with a contact address.
    sec_contact_email: str = ""

    fred_api_key: str = ""
    bls_api_key: str = ""
    finnhub_api_key: str = ""
    fmp_api_key: str = ""
    alphavantage_api_key: str = ""
    massive_api_key: str = ""  # Massive was called Polygon.io until October 2025
    polygon_api_key: str = ""
    coingecko_api_key: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""

    anthropic_api_key: str = ""
    atlas_llm_model: str = "claude-opus-5-6"
    atlas_llm_fast_model: str = "claude-haiku-5-5"

    rss_enabled: bool = True
    background_jobs: bool = True
    screener_sic_companies: int = 1500

    @property
    def massive_key(self) -> str:
        return self.massive_api_key or self.polygon_api_key


@lru_cache
def settings() -> Settings:
    return Settings()
