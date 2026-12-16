"""Runtime settings for the SiteScribe FastAPI backend."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


_BACKEND_ENV = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    app_name: str = "SiteScribe"
    app_env: str = "development"
    seed_demo_data: bool = False
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./data/sitescribe.db"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    llm_provider: str = "mock"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 25.0

    model_config = SettingsConfigDict(
        env_file=(_BACKEND_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def resolved_database_url(self) -> str:
        if self.database_url.startswith("sqlite:///./"):
            rel_path = self.database_url.removeprefix("sqlite:///./")
            base_dir = Path(__file__).resolve().parent.parent
            abs_path = (base_dir / rel_path).resolve()
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{abs_path.as_posix()}"
        if self.database_url.startswith("sqlite:////"):
            abs_path = Path("/" + self.database_url.removeprefix("sqlite:////"))
            abs_path.parent.mkdir(parents=True, exist_ok=True)
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
