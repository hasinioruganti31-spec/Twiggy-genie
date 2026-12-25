"""Application configuration loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    database_url: str = f"sqlite+aiosqlite:///{(PROJECT_ROOT / 'twiggy.db').as_posix()}"

    # Security
    token_salt: str = "dev-twiggy-genie-salt-change-in-prod"
    cors_origins: str = "*"

    # Delivery & guardrails
    km_travel_minutes: float = 3.0
    enforce_open_hours: bool = False
    confirmation_ttl_seconds: int = 600  # 10 minutes
    high_value_threshold: int = 2000  # ₹2,000 requires second explicit confirmation

    # Order lifecycle simulator (seconds in real time when simulator_speed=1.0)
    simulator_speed: float = 6.0

    # Agent LLM configuration
    llm_provider: str = "gemini"  # "gemini" | "groq"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Dataset & startup
    data_dir: str = str(PROJECT_ROOT / "data" / "twiggy_genie_v1")
    auto_seed: bool = True

    @property
    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path

    @property
    def async_database_url(self) -> str:
        """Normalize Neon/Supabase Postgres URLs for async SQLAlchemy + asyncpg."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://") and "+asyncpg" not in url:
            url = "postgresql+asyncpg://" + url[len("postgresql://"):]
        # asyncpg uses `ssl=require` instead of libpq's `sslmode=require`
        if "asyncpg" in url and "sslmode=" in url:
            url = url.replace("sslmode=require", "ssl=require")
            url = url.replace("sslmode=verify-full", "ssl=require")
            url = url.replace("sslmode=disable", "ssl=disable")
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def active_llm_api_key(self) -> str:
        provider = self.llm_provider.lower().strip()
        if provider == "groq":
            return self.groq_api_key
        return self.gemini_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
