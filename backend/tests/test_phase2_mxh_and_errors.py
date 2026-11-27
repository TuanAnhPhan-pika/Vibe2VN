from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import PlannerError
from app.main import app
from app.providers.video_source import parse_video_url, video_platform
from app.services import video_understanding


def test_planner_error_includes_retryable_and_action_hint(monkeypatch):
    async def boom(*args, **kwargs):
        raise PlannerError("PROVIDER_UNAVAILABLE", "Dịch vụ bản đồ tạm bận.", 503)

    monkeypatch.setattr("app.main.settings.demo_provider", False)
    monkeypatch.setattr("app.domain.geo_filter.GeoFilter.resolve_trip", boom)
    client = TestClient(app)
    res = client.post("/api/trips/distance", json={"origin": "TP.HCM", "region": "Đà Lạt", "travelMode": "DRIVE"})
    assert res.status_code == 503
    err = res.json()["error"]
    assert err["code"] == "PROVIDER_UNAVAILABLE"
    assert err["retryable"] is True
    assert err["actionHint"]


def test_platform_detection_multi_social():
    cases = {
        "https://www.youtube.com/shorts/abc123": "YouTube",
        "https://youtu.be/abc123": "YouTube",
        "https://vt.tiktok.com/ZS12345/": "TikTok",
        "https://www.tiktok.com/@user/video/12345": "TikTok",
        "https://www.instagram.com/reel/abc/": "Instagram",
        "https://instagr.am/p/abc/": "Instagram",
        "https://www.facebook.com/reel/12345": "Facebook",
        "https://fb.watch/abc123/": "Facebook",
        "https://cdn.example.com/clip.mp4": None,
    }
    for raw_url, expected in cases.items():
        assert video_platform(parse_video_url(raw_url)) == expected


@pytest.mark.asyncio
async def test_tiktok_oembed_fallback_returns_transparent_social_oembed(monkeypatch):
    async def fake_oembed(url, platform, settings):
        assert platform == "TikTok"
        return {"title": "Cà phê săn mây Đà Lạt chill sáng sớm", "author": "DalatVibe", "thumbnailUrl": None}

    monkeypatch.setattr(video_understanding, "fetch_social_oembed", fake_oembed)
    settings = Settings(demo_provider=False, map_provider="goong", goong_api_key="x", vision_provider="gemini", gemini_api_key="y")
    http = SimpleNamespace(settings=settings)

    dna, source = await video_understanding.understand_video(
        None,
        http,
        video_url="https://www.tiktok.com/@dalatvibe/video/123456",
        wishes="",
        region="Đà Lạt",
    )
    assert source.kind == "social_oembed"
    assert source.status == "live"
    assert "TikTok" in (source.provider or "")
    assert any("oEmbed" in item for item in dna.unknowns)


@pytest.mark.asyncio
async def test_instagram_without_connector_raises_helpful_action_hint(monkeypatch):
    async def fake_oembed(url, platform, settings):
        return None

    monkeypatch.setattr(video_understanding, "fetch_social_oembed", fake_oembed)
    settings = Settings(demo_provider=False, map_provider="goong", goong_api_key="x", vision_provider="gemini", gemini_api_key="y")
    http = SimpleNamespace(settings=settings)

    with pytest.raises(PlannerError) as exc_info:
        await video_understanding.understand_video(
            None,
            http,
            video_url="https://www.instagram.com/reel/abc123/",
            wishes="",
            region="Đà Lạt",
        )
    assert exc_info.value.code == "VIDEO_CONNECTOR_REQUIRED"
    assert exc_info.value.retryable is False
    assert "MP4" in (exc_info.value.action_hint or "")
