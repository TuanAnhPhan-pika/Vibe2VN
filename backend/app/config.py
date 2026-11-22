from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    demo_provider: bool = True
    google_maps_api_key: str = ""
    openai_api_key: str = ""
    vision_model: str = "gpt-4.1-mini"
    foody_enabled: bool = False
    foody_authorized: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    provider_timeout_seconds: float = Field(default=18, ge=1, le=60)
    provider_concurrency: int = Field(default=4, ge=1, le=5)
    top_n: int = Field(default=12, ge=4, le=20)
    max_matrix_elements: int = Field(default=144, ge=1, le=400)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"


@lru_cache
def get_settings() -> Settings:
    return Settings()
