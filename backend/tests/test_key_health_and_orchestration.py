from unittest.mock import AsyncMock

import httpx

from app.config import Settings
from app.errors import PlannerError
from app.providers import key_health
from app.providers.http import ProviderHTTP
from app.schemas import ExperienceDNA, Location, Place, VideoActivity
from app.services import gemini_vision, groq_vision, place_tagger, video_understanding


def test_key_health_round_robin_and_cooldown():
    key_health.reset_health()
    keys = ["k1", "k2", "k3"]
    assert key_health.ordered_keys("goong", keys)[0] == "k1"
    assert key_health.ordered_keys("goong", keys)[0] == "k2"
    assert key_health.ordered_keys("goong", keys)[0] == "k3"

    key_health.mark_cooldown("goong", "k1", 60.0)
    assert key_health.is_cooled_down("goong", "k1")
    ordered = key_health.ordered_keys("goong", keys)
    assert ordered[-1] == "k1"

    key_health.mark_healthy("goong", "k1")
    assert not key_health.is_cooled_down("goong", "k1")
    key_health.reset_health()


async def test_partial_youtube_segment_fills_from_groq_and_skips_incomplete_cache(monkeypatch):
    key_health.reset_health()
    uri = "https://www.youtube.com/watch?v=abcdefghijk"
    gemini_vision._YOUTUBE_DNA_CACHE.clear()
    gemini_vision._YOUTUBE_META[uri] = "Tiêu đề: Paris Vlog | 19:00 Đi Disneyland"
    gemini_vision._YOUTUBE_CAPTIONS[uri] = ""
    gemini_vision._YOUTUBE_DURATION_CACHE[uri] = 2400

    seg0_dna = ExperienceDNA(
        scenes=["Paris"], mood=["chill"], activityTags=["food"], aestheticTags=["aesthetic"],
        unknowns=[], confidence=0.8, groups=[],
        activities=[VideoActivity(name="Ăn tối ở Bouillon", startSeconds=800, endSeconds=900, features=["dining.main_meal"], tags=["food"])],
    )
    seg1_groq_dna = ExperienceDNA(
        scenes=["Disneyland"], mood=["excited"], activityTags=["explore"], aestheticTags=["aesthetic"],
        unknowns=["Một phần video được bổ sung từ chương/phụ đề YouTube qua Groq do Gemini quá tải."],
        confidence=0.75, groups=[],
        activities=[VideoActivity(name="Đi Disneyland", startSeconds=10, endSeconds=300, features=["entertainment.amusement"], tags=["explore"])],
    )

    async def fake_segment(u, http, *, duration, start=None, key_offset=0):
        if start == 0:
            return seg0_dna
        raise PlannerError("PROVIDER_UNAVAILABLE", "503", 503, [{"provider": "Gemini", "upstreamStatus": 503}])

    monkeypatch.setattr(gemini_vision, "youtube_duration", AsyncMock(return_value=2400))
    monkeypatch.setattr(gemini_vision, "fetch_youtube_transcript", AsyncMock(return_value=""))
    monkeypatch.setattr(gemini_vision, "analyze_youtube_segment", fake_segment)
    monkeypatch.setattr(groq_vision, "analyze_youtube_segment_text_with_groq", AsyncMock(return_value=seg1_groq_dna))

    http = ProviderHTTP(Settings(demo_provider=False, gemini_api_key="g1", groq_api_key="gr1"))
    try:
        dna, _ = await video_understanding.understand_video(None, http, video_url=uri)
        names = [a.name for a in dna.activities]
        assert "Ăn tối ở Bouillon" in names
        assert "Đi Disneyland" in names
        assert not any(u.startswith("Chưa đọc được ") for u in dna.unknowns)
        assert uri in gemini_vision._YOUTUBE_DNA_CACHE

        # When Groq is missing and 1/2 fails, incomplete DNA must NOT be cached.
        gemini_vision._YOUTUBE_DNA_CACHE.clear()
        http_no_groq = ProviderHTTP(Settings(demo_provider=False, gemini_api_key="g1", groq_api_key=""))
        try:
            incomplete_dna, _ = await video_understanding.understand_video(None, http_no_groq, video_url=uri)
            assert any(u.startswith("Chưa đọc được ") for u in incomplete_dna.unknowns)
            assert uri not in gemini_vision._YOUTUBE_DNA_CACHE
        finally:
            await http_no_groq.close()
    finally:
        await http.close()
        gemini_vision._YOUTUBE_DNA_CACHE.clear()


async def test_place_tagger_prefers_groq_when_chat_provider_is_groq(monkeypatch):
    key_health.reset_health()
    place_tagger._PLACE_TAG_CACHE.clear()
    place = Place(
        canonicalId="goong:wonderland", name="Wonderland Đà Lạt", category="point_of_interest",
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    mock_groq = AsyncMock(return_value='{"items":[{"id":"goong:wonderland","features":["entertainment.amusement.theme_park","mood:wonder"]}]}')
    mock_gemini = AsyncMock()
    monkeypatch.setattr(place_tagger, "request_groq_json", mock_groq)
    monkeypatch.setattr(place_tagger, "request_gemini_json", mock_gemini)

    http = ProviderHTTP(Settings(demo_provider=False, chat_provider="groq", gemini_api_key="g1", groq_api_key="gr1"))
    try:
        await place_tagger.tag_places_with_ai([place], "Đà Lạt", http)
        assert mock_groq.await_count == 1
        assert mock_gemini.await_count == 0
        assert "entertainment.amusement.theme_park" in place.experienceFeatures
    finally:
        await http.close()


async def test_place_tagger_prefers_gemini_when_chat_provider_is_gemini(monkeypatch):
    key_health.reset_health()
    place_tagger._PLACE_TAG_CACHE.clear()
    place = Place(
        canonicalId="goong:wonderland", name="Wonderland Đà Lạt", category="point_of_interest",
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    mock_groq = AsyncMock()
    mock_gemini = AsyncMock(return_value='{"items":[{"id":"goong:wonderland","features":["entertainment.amusement.theme_park","mood:wonder"]}]}')
    monkeypatch.setattr(place_tagger, "request_groq_json", mock_groq)
    monkeypatch.setattr(place_tagger, "request_gemini_json", mock_gemini)

    http = ProviderHTTP(Settings(demo_provider=False, chat_provider="gemini", gemini_api_key="g1", groq_api_key="gr1"))
    try:
        await place_tagger.tag_places_with_ai([place], "Đà Lạt", http)
        assert mock_gemini.await_count == 1
        assert mock_groq.await_count == 0
        assert "entertainment.amusement.theme_park" in place.experienceFeatures
    finally:
        await http.close()
