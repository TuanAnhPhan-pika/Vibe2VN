import asyncio
from datetime import datetime, time, timedelta
import httpx
from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.domain.planner import _brand_stem, _is_meal_stop_for_warning
from app.errors import PlannerError
import app.main as main_mod
from app.providers.cache import BoundedTTLCache
from app.providers.key_health import is_cooled_down, reset_health
from app.providers.serper_places import MAPS_API, SerperPlaces
from app.schemas import Location, OpenWindow, Place, Preferences
from app.timezones import VN


def test_bounded_ttl_cache_eviction_and_expiry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("app.providers.cache.time.monotonic", lambda: now[0])
    cache = BoundedTTLCache(maxsize=2, ttl_seconds=10.0)
    cache["a"] = 1
    cache["b"] = 2
    assert cache.get("a") == 1  # touches "a" so "b" is LRU
    cache["c"] = 3
    assert "b" not in cache
    assert cache["a"] == 1
    assert cache["c"] == 3

    now[0] += 11.0
    assert cache.get("a") is None
    assert len(cache) == 0


def test_serper_400_does_not_cooldown_and_retries_without_ll():
    reset_health()
    calls: list[dict] = []

    class FakeHTTP:
        settings = Settings(demo_provider=False, serper_api_key="serper_test_key")

        async def request(self, method, url, **kwargs):
            calls.append(kwargs["json"])
            if "ll" in kwargs["json"]:
                raise PlannerError(
                    "PROVIDER_ERROR",
                    "Serper từ chối yêu cầu (HTTP 400).",
                    502,
                    [{"provider": "Serper", "upstreamStatus": 400}],
                )
            return {"places": [{"placeId": "p1", "title": "Bún bò Huế"}]}

    serper = SerperPlaces(FakeHTTP())
    res = asyncio.run(serper._post(MAPS_API, {"q": "bún bò Huế", "gl": "vn", "hl": "vi", "ll": "@16.4,107.5,13z"}))
    assert res == {"places": [{"placeId": "p1", "title": "Bún bò Huế"}]}
    assert len(calls) == 2
    assert "ll" in calls[0]
    assert "ll" not in calls[1]
    assert serper.unavailable is False
    assert not is_cooled_down("serper", "serper_test_key")


def test_serper_400_not_enough_credits_rotates_to_next_key():
    reset_health()
    used_keys: list[str] = []

    class FakeHTTP:
        settings = Settings(demo_provider=False, serper_api_key="serper_k1,serper_k2")

        async def request(self, method, url, **kwargs):
            key = kwargs["headers"]["X-API-KEY"]
            used_keys.append(key)
            if key == "serper_k1":
                raise PlannerError(
                    "PROVIDER_ERROR",
                    "Serper từ chối yêu cầu (HTTP 400).",
                    502,
                    [{"provider": "Serper", "upstreamStatus": 400, "upstreamMessage": "Not enough credits"}],
                )
            return {"places": [{"placeId": "p2", "title": "Quán Ngon"}]}

    serper = SerperPlaces(FakeHTTP())
    res = asyncio.run(serper._post(MAPS_API, {"q": "quán ăn Đà Lạt", "gl": "vn", "hl": "vi"}))
    assert res == {"places": [{"placeId": "p2", "title": "Quán Ngon"}]}
    assert used_keys == ["serper_k1", "serper_k2"]
    assert serper.unavailable is False
    assert serper.key_index == 1


def test_goong_style_network_error_returns_502(monkeypatch):
    main_mod._GOONG_STYLE_CACHE.clear()
    monkeypatch.setattr(main_mod, "settings", main_mod.settings.model_copy(update={"goong_maptiles_key": "tile_key"}))

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(httpx, "AsyncClient", FailingClient)
    client = TestClient(main_mod.app)
    res = client.get("/api/map/goong-style")
    assert res.status_code == 502
    assert res.json()["error"]["code"] == "MAP_STYLE_UNAVAILABLE"


def test_video_analyze_empty_returns_422():
    client = TestClient(main_mod.app)
    res = client.post("/api/video/analyze", data={})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VIDEO_REQUIRED"


def test_pipeline_slot_timeout_returns_503():
    async def _run():
        sem = main_mod._get_pipeline_slots()
        await sem.acquire()
        await sem.acquire()
        await sem.acquire()
        try:
            with pytest.raises(PlannerError) as exc:
                async with main_mod._acquire_pipeline_slot(timeout=0.05):
                    pass
            assert exc.value.status == 503
            assert exc.value.code == "SERVER_BUSY"
        finally:
            sem.release()
            sem.release()
            sem.release()

    asyncio.run(_run())


def test_vegetarian_cafe_meal_recognition_and_brand_stem():
    place = Place(
        canonicalId="goong:veg1",
        name="LIKE COFFEE - Vegetarian Food CatBa",
        category="cafe",
        location=Location(lat=20.72, lng=107.04),
        tags=["cafe"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="CURRENT_NEXT_7_DAYS",
        openWindows=[
            OpenWindow(
                start=datetime(2026, 12, 3, 7, 0, tzinfo=VN),
                end=datetime(2026, 12, 3, 22, 0, tzinfo=VN),
            )
        ],
        sources=[],
        dataStatus="live",
    )
    assert _is_meal_stop_for_warning(place, is_veg_trip=True) is True
    assert _is_meal_stop_for_warning(place, is_veg_trip=False) is False
    assert _brand_stem("BÁNH GÁNH 2 - Cơm Niêu & Đặc Sản Huế", "Huế") == "banh ganh"
    assert _brand_stem("Nhà hàng Bánh Gánh Huế", "Huế") == "banh ganh"


def test_semantic_match_demotes_low_relevance_instead_of_hard_dropping(monkeypatch):
    import json
    from unittest.mock import AsyncMock
    from app.providers.http import ProviderHTTP
    from app.schemas import ExperienceDNA
    from app.services import ai_matching

    places = [
        Place(
            canonicalId=f"goong:p{i}",
            name=f"Điểm {i}",
            category="tourism.attraction",
            location=Location(lat=16.0 + i * 0.002, lng=108.2),
            tags=["explore"],
            businessStatus="OPERATIONAL",
            openingHoursQuality="CURRENT_NEXT_7_DAYS",
            openWindows=[
                OpenWindow(
                    start=datetime(2026, 12, 6, 7, 0, tzinfo=VN),
                    end=datetime(2026, 12, 6, 22, 0, tzinfo=VN),
                )
            ],
            score=80.0 - i,
            scoreBreakdown={"vibe": 0.8, "price": 0.5, "reviews": 0.5, "proximity": 0.5},
            sources=[],
            dataStatus="live",
        )
        for i in range(8)
    ]
    payload = {
        "items": [
            {
                "id": p.canonicalId,
                "vibeScore": 80,
                "dietaryOk": True,
                "accessibilityOk": True,
                "preferredTimeSlot": "any",
                "activityWeight": 1,
                "visitDurationMinutes": 60,
                "venueKind": "attraction",
                "mealRole": "none",
                "touristRelevant": (i != 7),
                "reason": "ok",
            }
            for i, p in enumerate(places)
        ]
    }
    monkeypatch.setattr(ai_matching, "request_gemini_json", AsyncMock(return_value=json.dumps(payload)))
    prefs = Preferences(origin="Hà Nội", region="Đà Nẵng", startAt=datetime(2026, 12, 6, 8, 0, tzinfo=VN), days=3)
    dna = ExperienceDNA(scenes=[], mood=[], activityTags=[], aestheticTags=[], unknowns=[], confidence=0.8)
    http = ProviderHTTP(Settings(demo_provider=False, gemini_api_key="g1"))

    async def _run():
        try:
            return await ai_matching.semantic_match_places(places, dna, prefs, http, set())
        finally:
            await http.close()

    matched = asyncio.run(_run())
    ids = {p.canonicalId for p in matched}
    assert "goong:p7" in ids
    p7 = next(p for p in matched if p.canonicalId == "goong:p7")
    assert p7.score < matched[0].score


def test_schedule_scales_trip_beach_cap_with_days():
    from app.domain.planner import schedule
    from app.schemas import RouteLeg

    start = datetime(2026, 12, 6, 8, 0, tzinfo=VN)
    prefs = Preferences(origin="Đà Nẵng", region="Đà Nẵng", startAt=start, days=3, pace="relaxed")

    def _win(day_offset: int) -> OpenWindow:
        d = start + timedelta(days=day_offset)
        return OpenWindow(start=d.replace(hour=6, minute=0), end=d.replace(hour=18, minute=0))

    beaches = [
        Place(
            canonicalId=f"goong:b{i}",
            name=f"Bãi biển số {i}",
            category="beach",
            location=Location(lat=16.05 + i * 0.02, lng=108.24),
            tags=["beach", "sea", "nature"],
            businessStatus="OPERATIONAL",
            openingHoursQuality="PUBLIC_ACCESS",
            openWindows=[_win(0), _win(1), _win(2)],
            visitDurationMinutes=60,
            score=90.0 - i,
            sources=[],
            dataStatus="live",
        )
        for i in range(1, 4)
    ]
    all_ids = ["goong:origin", *(b.canonicalId for b in beaches)]
    matrix = {}
    for a in all_ids:
        for b in all_ids:
            if a != b:
                matrix[(a, b)] = RouteLeg(
                    fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=start,
                    distanceMeters=2000, durationSeconds=300, routeStatus="OK", source="goong_routes",
                )

    class FakeRoutes:
        async def quote(self, origin_id, target_id, mode, departure):
            return matrix[(origin_id, target_id)]

    days, _, _, _ = asyncio.run(schedule(beaches, prefs, set(), "goong:origin", FakeRoutes(), matrix))
    scheduled_beaches = [s.place.canonicalId for d in days for s in d.stops if "beach" in s.place.tags]
    assert len(scheduled_beaches) == 3


def test_canonical_slug_dedupes_vi_en_beach_and_dinner_priority():
    from app.domain.planner import _canonical_place_slug, schedule
    from app.schemas import RouteLeg

    assert _canonical_place_slug("Biển mỹ khê") == _canonical_place_slug("My Khe Beach") == "my khe"

    start = datetime(2026, 12, 6, 17, 0, tzinfo=VN)
    prefs = Preferences(origin="Đà Nẵng", region="Đà Nẵng", startAt=start, days=1, dayEndHour=22)

    def _win() -> OpenWindow:
        return OpenWindow(start=start.replace(hour=7, minute=0), end=start.replace(hour=22, minute=0))

    beach = Place(
        canonicalId="goong:beach1",
        name="Biển Mỹ Khê",
        category="beach",
        location=Location(lat=16.05, lng=108.24),
        tags=["beach", "sea"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="PUBLIC_ACCESS",
        openWindows=[_win()],
        visitDurationMinutes=60,
        score=95.0,
        sources=[],
        dataStatus="live",
    )
    dinner = Place(
        canonicalId="goong:food1",
        name="Nhà Hàng Hải Sản Ơ Kìa",
        category="catering.restaurant.seafood",
        location=Location(lat=16.06, lng=108.23),
        tags=["food", "restaurant", "seafood"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="CURRENT_NEXT_7_DAYS",
        openWindows=[_win()],
        visitDurationMinutes=60,
        score=60.0,
        mealRole="all_meals",
        sources=[],
        dataStatus="live",
    )
    all_ids = ["goong:origin", beach.canonicalId, dinner.canonicalId]
    matrix = {
        (a, b): RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=start,
            distanceMeters=1500, durationSeconds=300, routeStatus="OK", source="goong_routes",
        )
        for a in all_ids for b in all_ids if a != b
    }

    class FakeRoutes:
        async def quote(self, origin_id, target_id, mode, departure):
            return matrix[(origin_id, target_id)]

    days, _, _, _ = asyncio.run(schedule([beach, dinner], prefs, set(), "goong:origin", FakeRoutes(), matrix))
    assert days[0].stops[0].place.canonicalId == "goong:food1"

    from app.domain.experience import dish_family
    mis_tagged = Place(
        canonicalId="goong:bcc1",
        name="Bún chả cá 109",
        category="catering.cafe",
        location=Location(lat=16.06, lng=108.22),
        tags=["cafe"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="CURRENT_NEXT_7_DAYS",
        openWindows=[_win()],
        sources=[],
        dataStatus="live",
    )
    assert dish_family(mis_tagged) == "bun_cha_ca"


def test_early_morning_activity_starts_day2_at_0530():
    from app.domain.planner import schedule
    from app.schemas import RouteLeg

    start = datetime(2026, 12, 5, 8, 0, tzinfo=VN)
    prefs = Preferences(
        origin="TP.HCM",
        region="Cần Thơ",
        startAt=start,
        days=2,
        tripEnd="destination",
        wishes="Chợ nổi Cái Răng sáng sớm",
    )

    def _win(day_offset: int, sh: int, eh: int) -> OpenWindow:
        d = start + timedelta(days=day_offset)
        return OpenWindow(start=d.replace(hour=sh, minute=0), end=d.replace(hour=eh, minute=0))

    day1_place = Place(
        canonicalId="goong:d1",
        name="Bến Ninh Kiều",
        category="tourism.attraction",
        location=Location(lat=10.03, lng=105.78),
        tags=["explore"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="CURRENT_NEXT_7_DAYS",
        openWindows=[_win(0, 7, 22), _win(1, 7, 22)],
        visitDurationMinutes=60,
        score=85.0,
        sources=[],
        dataStatus="live",
    )
    floating_market = Place(
        canonicalId="goong:early1",
        name="Chợ nổi Cái Răng",
        category="commercial.marketplace",
        location=Location(lat=10.00, lng=105.74),
        tags=["market", "local"],
        businessStatus="OPERATIONAL",
        openingHoursQuality="CURRENT_NEXT_7_DAYS",
        openWindows=[_win(0, 5, 8), _win(1, 5, 8)],
        visitDurationMinutes=90,
        preferredTimeSlot="early_morning",
        score=90.0,
        sources=[],
        dataStatus="live",
    )
    all_ids = ["goong:origin", day1_place.canonicalId, floating_market.canonicalId]
    matrix = {
        (a, b): RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=start,
            distanceMeters=2000, durationSeconds=300, routeStatus="OK", source="goong_routes",
        )
        for a in all_ids for b in all_ids if a != b
    }

    class FakeRoutes:
        async def quote(self, origin_id, target_id, mode, departure):
            return matrix[(origin_id, target_id)]

    days, _, _, _ = asyncio.run(
        schedule([day1_place, floating_market], prefs, set(), "goong:origin", FakeRoutes(), matrix, destination_id="goong:origin")
    )
    assert len(days) == 2
    day2_first = days[1].stops[0]
    assert day2_first.place.canonicalId == "goong:early1"
    assert day2_first.arriveAt.hour == 5 and day2_first.arriveAt.minute < 45


def test_admin_filter_and_25km_meal_cap_and_missing_breakfast_warning():
    from app.domain.matcher import filter_avoided
    from app.domain.planner import schedule
    from app.schemas import RouteLeg

    start = datetime(2026, 12, 5, 8, 0, tzinfo=VN)
    w = OpenWindow(start=start.replace(hour=7, minute=0), end=start.replace(hour=22, minute=0))

    def _p(pid: str, name: str, cat: str = "tourism.attraction", tags: list[str] | None = None, score: float = 80.0) -> Place:
        return Place(
            canonicalId=pid, name=name, category=cat,
            location=Location(lat=21.26, lng=104.46),
            tags=tags or [], businessStatus="OPERATIONAL",
            openingHoursQuality="CURRENT_NEXT_7_DAYS", openWindows=[w],
            visitDurationMinutes=60, score=score, sources=[], dataStatus="live",
        )

    admin_candidates = [
        _p("goong:a1", "UBND xã Tà Xùa"),
        _p("goong:a2", "Văn phòng huyện Bắc Yên"),
        _p("goong:a3", "Trung tâm xã Tà Xùa"),
        _p("goong:a4", "Tà xùa, Bắc yên , Sơn La", cat="establishment"),
        _p("goong:ok1", "Bếp Tấm", cat="catering.restaurant", tags=["food", "restaurant"]),
        _p("goong:ok2", "Sống Lưng Khủng Long - điểm Săn Mây", tags=["explore"]),
    ]
    kept = filter_avoided(admin_candidates, [], set())
    assert [p.canonicalId for p in kept] == ["goong:ok1", "goong:ok2"]

    prefs = Preferences(
        origin="Hà Nội", region="Tà Xùa", startAt=start, days=1,
        tripEnd="destination", dayEndHour=22, travelMode="TWO_WHEELER",
    )
    spot = _p("goong:spot", "Sống Lưng Khủng Long", tags=["explore"], score=85.0)
    far_rest = _p("goong:far", "QUÁN ĂN NAM PHONG", cat="catering.restaurant", tags=["food", "restaurant"], score=99.0)
    near_rest = _p("goong:near", "Bếp Tấm", cat="catering.restaurant", tags=["food", "restaurant"], score=60.0)
    evening_spot = _p("goong:ev", "Thảo nguyên Tà Xùa", tags=["explore"], score=75.0).model_copy(
        update={"location": Location(lat=21.28, lng=104.48)}
    )
    all_ids = ["goong:origin", spot.canonicalId, far_rest.canonicalId, near_rest.canonicalId, evening_spot.canonicalId]
    matrix = {}
    for a in all_ids:
        for b in all_ids:
            if a == b:
                continue
            is_far = b == "goong:far" or a == "goong:far"
            matrix[(a, b)] = RouteLeg(
                fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=start,
                distanceMeters=50_500 if is_far else 2_000,
                durationSeconds=4500 if is_far else 300,
                routeStatus="OK", source="goong_routes",
            )

    class FakeRoutes:
        async def quote(self, origin_id, target_id, mode, departure):
            return matrix[(origin_id, target_id)]

    days, _, warnings, _ = asyncio.run(
        schedule([spot, far_rest, near_rest, evening_spot], prefs, set(), "goong:origin", FakeRoutes(), matrix, destination_id="goong:origin")
    )
    scheduled_ids = [s.place.canonicalId for s in days[0].stops]
    assert "goong:far" not in scheduled_ids
    assert "goong:near" in scheduled_ids
    assert any("ăn sáng" in w for w in warnings)

