from functools import lru_cache
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    demo_provider: bool = True
    require_opening_hours: bool = True
    map_provider: Literal["google", "geoapify", "goong"] = "geoapify"
    google_maps_api_key: str = ""
    geoapify_api_key: str = ""
    goong_api_key: str = ""
    goong_maptiles_key: str = ""
    goong_use_serp_enrich: bool = False
    serp_provider: Literal["serpapi", "serper"] = "serpapi"
    serpapi_api_key: str = ""
    serper_api_key: str = ""
    brave_search_api_key: str = ""
    viator_api_key: str = ""
    openai_api_key: str = ""
    vision_model: str = "gpt-4.1-mini"
    vision_provider: Literal["openai", "gemini"] = "openai"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    file_vision_provider: Literal["openai", "gemini", "groq"] | None = None
    chat_provider: Literal["gemini", "groq", "rules"] = "gemini"
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    video_connector_url: str = ""
    video_connector_token: str = ""
    foody_enabled: bool = False
    foody_authorized: bool = False
    foody_connector_url: str = ""
    foody_connector_token: str = ""
    admin_secret: str = ""
    accesstrade_pub_id: str = ""
    accesstrade_traveloka_campaign_id: str = ""
    accesstrade_trip_campaign_id: str = ""
    accesstrade_bestprice_campaign_id: str = ""
    accesstrade_haivan_campaign_id: str = ""
    accesstrade_gotadi_campaign_id: str = ""
    klook_affiliate_url: str = ""
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "https://vibe2vn.vercel.app",
        "https://vibe2vn.ggff.net",
        "https://www.vibe2vn.ggff.net",
    ]
    provider_timeout_seconds: float = Field(default=18, ge=1, le=60)
    provider_concurrency: int = Field(default=4, ge=1, le=5)
    top_n: int = Field(default=12, ge=4, le=20)
    max_matrix_elements: int = Field(default=144, ge=1, le=400)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    @property
    def active_vision_model(self) -> str:
        return self.gemini_model if self.vision_provider == "gemini" else self.vision_model

    @property
    def vision_configured(self) -> bool:
        return bool(self.gemini_api_key if self.vision_provider == "gemini" else self.openai_api_key)

    @property
    def frame_provider(self) -> str:
        return self.file_vision_provider or self.vision_provider

    @property
    def maps_configured(self) -> bool:
        if self.map_provider == "geoapify":
            return bool(self.geoapify_api_key)
        if self.map_provider == "goong":
            return bool(self.goong_api_key)
        return bool(self.google_maps_api_key)

    @property
    def serpapi_api_keys(self) -> list[str]:
        return [key.strip() for key in self.serpapi_api_key.split(",") if key.strip()]

    @property
    def serper_api_keys(self) -> list[str]:
        return [key.strip() for key in self.serper_api_key.split(",") if key.strip()]

    @property
    def groq_api_keys(self) -> list[str]:
        return [key.strip() for key in self.groq_api_key.split(",") if key.strip()]

    @property
    def active_serp_keys(self) -> list[str]:
        return self.serper_api_keys if self.serp_provider == "serper" else self.serpapi_api_keys

    @property
    def serp_configured(self) -> bool:
        return bool(self.active_serp_keys)

    @property
    def goong_api_keys(self) -> list[str]:
        return [key.strip() for key in self.goong_api_key.split(",") if key.strip()]

    @property
    def goong_maptiles_keys(self) -> list[str]:
        return [key.strip() for key in self.goong_maptiles_key.split(",") if key.strip()]

    @property
    def gemini_api_keys(self) -> list[str]:
        return [key.strip() for key in self.gemini_api_key.split(",") if key.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
