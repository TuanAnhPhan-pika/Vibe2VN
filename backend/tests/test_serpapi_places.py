from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import Settings
from app.domain.matcher import budget_candidates, rank, shortlist
from app.domain.planner import schedule
from app.errors import PlannerError
from app.providers.demo import DemoProvider, demo_dna
from app.providers.http import ProviderHTTP
from app.providers.serpapi_places import SerpApiPlaces, match_place, recent_spend, review_amount
from app.schemas import ExperienceDNA, Location, Place, Preferences, Price, ReportedSpend, Weights
from app.timezones import VN


def branch():
    return Place(
        canonicalId="geoapify:sample", name="Quán Bánh Khọt Mẫu", category="catering.restaurant",
        address="1 Hoàng Hoa Thám, Vũng Tàu", location=Location(lat=10.3413, lng=107.0785),
        sources=[], dataStatus="live",
    )


def listing(identifier="test_map_id", number="1"):
    return {
        "title": "Quán Bánh Khọt Mẫu", "address": f"{number} Hoàng Hoa Thám, Vũng Tàu",
        "gps_coordinates": {"latitude": 10.34135, "longitude": 107.0785},
        "place_id": identifier, "rating": 4.3, "reviews": 240, "price": "$$",
    }


def review(index, amount, date):
    return {
        "review_id": f"review_{index}", "iso_date": date.isoformat(),
        "details": {"giá_mỗi_người": amount, "thời_gian_chờ": "Không cần chờ"},
        "user": {"name": "Khách mẫu"}, "snippet": "Có nhận xét.",
        "link": f"https://www.google.com/maps/reviews/data={index}",
    }


def test_branch_matching_verifies_house_and_rejects_ambiguity():
    place = branch()
    right = listing(number="01")
    wrong = listing("nearby_branch", "12/1")
    assert match_place(place, {"place_results": wrong, "local_results": [right]}) == right
    assert match_place(place, {"local_results": [wrong]}) is None
    assert match_place(place, {"local_results": [right, listing("another_listing")]}) is None
    assert match_place(place, {"place_results": right, "local_results": [right]}) == right
    reordered = {**right, "title": "Bánh Khọt Mẫu - Quán"}
    assert match_place(place, {"place_results": reordered}) == reordered
    assert match_place(place, {"place_results": {**reordered, "address": wrong["address"]}}) is None


def test_market_entrance_uses_venue_name_and_street():
    place = branch().model_copy(update={
        "name": "Chợ Mẫu", "address": "Chợ Mẫu, Nguyễn Công Trứ, Vũng Tàu",
        "streetAddress": "Nguyen Cong Tru Street", "category": "commercial.marketplace", "tags": ["market"],
    })
    row = {**listing(), "title": "Chợ Mẫu, Vung Tau VN", "address": "7 Nguyễn Công Trứ, Vũng Tàu",
           "gps_coordinates": {"latitude": 10.3418, "longitude": 107.0788}}
    assert match_place(place, {"place_results": row}, "Vũng Tàu") == row
    row["address"] = "7 Nguyễn Du, Vũng Tàu"
    assert match_place(place, {"place_results": row}, "Vũng Tàu") is None


def test_photo_alias_matches_core_name_with_nearby_address_and_coordinates():
    place = branch().model_copy(update={"name": "Hủ tiếu Tùng Hưng (Hủ tiếu chui)"})
    row = {**listing(), "title": "Hủ tiếu mì sườn Tùng Hưng A Tỷ"}
    assert match_place(place, {"place_results": row}, photo_alias=True) == row
    assert match_place(place, {"place_results": row}) is None
    nearby = {**row, "title": "Tùng Hưng A Tỷ", "address": "5 Hoàng Hoa Thám, Vũng Tàu"}
    assert match_place(place, {"place_results": nearby}, photo_alias=True) == nearby
    assert match_place(place, {"place_results": nearby}) is None
    for wrong in ({"address": "6 Hoàng Hoa Thám, Vũng Tàu"},
                  {"address": "1/2 Hoàng Hoa Thám, Vũng Tàu"},
                  {"address": "1 Nguyễn Du, Vũng Tàu"},
                  {"gps_coordinates": {"latitude": 10.3422, "longitude": 107.0785}},
                  {"title": "Cửa hàng hoa tươi"}):
        assert match_place(place, {"place_results": {**row, **wrong}}, photo_alias=True) is None
    distant_pin = {**nearby, "gps_coordinates": {"latitude": 10.342, "longitude": 107.0785}}
    assert match_place(place, {"place_results": distant_pin}, photo_alias=True) is None
    ambiguous = {**nearby, "place_id": "another_id"}
    assert match_place(place, {"local_results": [nearby, ambiguous]}, photo_alias=True) is None
    exact = {**listing("exact_id"), "title": place.name}
    assert match_place(place, {"local_results": [nearby, exact]}, photo_alias=True) == exact


async def test_photo_lookup_retries_beach_alias_and_verifies_the_pin(monkeypatch):
    provider = SerpApiPlaces(None)
    beach = branch().model_copy(update={
        "name": "Bãi Dứa", "address": "Pineapple Beach, Vũng Tàu", "category": "beach",
        "location": Location(lat=10.3275235, lng=107.080327),
    })
    nearby = {
        "place_id": "correct_beach", "title": "Bãi Dứa", "address": "16 Hạ Long, Vũng Tàu",
        "gps_coordinates": {"latitude": 10.3274236, "longitude": 107.0806845},
    }
    distant = {**nearby, "place_id": "wrong_beach",
               "gps_coordinates": {"latitude": 10.3295288, "longitude": 107.0767365}}
    queries = []

    async def search(**params):
        queries.append(params["q"])
        return {"local_results": [distant] if "ll" in params else [distant, nearby]}

    monkeypatch.setattr(provider, "request", search)
    assert await provider.find_listing(beach, "Vũng Tàu", photo_alias=True) == nearby
    assert queries == ["Bãi Dứa, Vũng Tàu", "Pineapple Beach Vũng Tàu"]


def test_price_requires_recent_consensus_and_keeps_open_ended_outlier_in_count():
    now = datetime.now(VN)
    amounts = ["1-100.000 ₫"] * 6 + ["Trên 1.000.000 ₫"]
    rows = [review(i, amount, now - timedelta(days=7)) for i, amount in enumerate(amounts)]
    rows.append(review(7, "100-200 N ₫", now - timedelta(days=366)))
    spend = recent_spend(rows, now)
    assert (spend.minVnd, spend.maxVnd, spend.matchedReviewCount, spend.pricedReviewCount) == (1, 100_000, 6, 7)
    assert review_amount("100-200 N ₫") == (100_000, 200_000)
    assert review_amount("$10–20") is None
    mixed = [review(i, amount, now) for i, amount in enumerate(
        ("100-200 N ₫", "200-300 N ₫", "300-400 N ₫", "400-500 N ₫"),
    )]
    assert recent_spend(mixed, now) is None


@pytest.mark.parametrize("status", [200, 429])
async def test_provider_enriches_verified_branch_or_returns_partial_without_retry(status):
    http = ProviderHTTP(Settings(demo_provider=False, serpapi_api_key="test-only"))
    now = datetime.now(VN)
    calls = []

    def respond(request):
        calls.append(request.url.params["engine"])
        assert request.url.params["api_key"] == "test-only"
        if status == 429:
            return httpx.Response(429)
        if calls[-1] == "google_maps":
            return httpx.Response(200, json={"local_results": [listing("other", "12/1"), listing()]})
        assert request.url.params["place_id"] == "test_map_id"
        rows = [review(i, "100-200 N ₫", now) for i in range(4)]
        return httpx.Response(200, json={"reviews": rows + [rows[0]]})

    await http.client.aclose()
    http.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    place = branch()
    provider = SerpApiPlaces(http)
    try:
        await provider.reviews(await provider.search([place], "Vũng Tàu"))
    finally:
        await http.close()
    assert place.price.maxVnd is None
    if status == 429:
        assert provider.warning and provider.unavailable
        assert calls == ["google_maps"] and place.rating is None
    else:
        assert (place.rating, place.ratingCount, len(place.reviewHighlights)) == (4.3, 240, 3)
        assert place.reportedSpend.maxVnd == 200_000 and place.reportedSpend.pricedReviewCount == 4
        assert place.sources[0].url.endswith("query_place_id=test_map_id")


def test_preliminary_selection_keeps_market_group_and_cafe():
    dna = ExperienceDNA.model_validate({
        "scenes": [], "mood": [], "activityTags": ["market", "cafe"], "aestheticTags": [],
        "unknowns": [], "confidence": 0.9,
        "activities": [
            {"name": "Đi chợ hải sản", "startSeconds": 0, "endSeconds": 10, "features": [], "tags": ["market"]},
            {"name": "Ăn hải sản tại chợ", "startSeconds": 10, "endSeconds": 30, "features": [], "tags": ["seafood"]},
            {"name": "Uống cà phê", "startSeconds": 30, "endSeconds": 50, "features": [], "tags": ["cafe"]},
        ],
        "groups": [{"title": "Đi chợ hải sản", "scope": "same_venue", "status": "confirmed",
                    "context": "Trong cùng chợ", "evidence": "Giữ nguyên bối cảnh",
                    "activityIndices": [0, 1], "requiredIndices": [0, 1]}],
    })
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 24, 7, tzinfo=VN))
    market = branch().model_copy(update={"name": "Chợ Mẫu", "tags": ["market"], "canonicalId": "geoapify:market"})
    first = branch().model_copy(update={"name": "Cà phê Mẫu 1", "tags": ["cafe"], "canonicalId": "geoapify:cafe1"})
    second = branch().model_copy(update={"name": "Cà phê Mẫu 2", "tags": ["cafe"], "canonicalId": "geoapify:cafe2"})
    ranked = rank([first, second, market], dna, prefs, [], preliminary=True)
    selected = shortlist(ranked, set(), 2, prefer_known_hours=True, dna=dna)
    assert {place.canonicalId for place in selected} == {"geoapify:market", "geoapify:cafe1"}
    assert not market.activityMatches


async def test_review_spend_only_in_soft_budget_and_menu_item_has_no_price_score():
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 24, 7, tzinfo=VN),
                        travelers=2, weights=Weights(vibe=0, proximity=0, price=100, reviews=0))
    demo = DemoProvider()
    place = next(p for p in await demo.search(prefs) if p.canonicalId == "fixture:coffee")
    place.price = Price()
    place.menuPrice = Price(minVnd=20_000, maxVnd=50_000, unit="item")
    assert rank([place], demo_dna(), prefs, [])[0].score == 0
    place.reportedSpend = ReportedSpend(minVnd=40_000, maxVnd=100_000, matchedReviewCount=4, pricedReviewCount=5)
    assert 0 < rank([place], demo_dna(), prefs, [])[0].score < 65
    origin = demo.origin_id
    matrix = await demo.matrix([origin, place.canonicalId], [origin, place.canonicalId], prefs.travelMode, prefs.startAt)
    _, totals, _, _ = await schedule([place], prefs, set(), origin, demo, matrix)
    assert totals.costVndRange is None and totals.reportedSpendVndRange == [80_000, 200_000]
    assert totals.unknownPriceCount == 0 and totals.reportedSpendCount == 1
    prefs.budgetHard = True
    assert budget_candidates([place], prefs, set())[0] == []
    assert rank([place], demo_dna(), prefs, [])[0].score == 0
    with pytest.raises(PlannerError, match="điểm bắt buộc"):
        await schedule([place], prefs, {place.canonicalId}, origin, demo, matrix)


def test_serpapi_and_website_opening_hours_hydrate_missing_osm_hours():
    import json
    from app.providers.place_evidence import site_opening_windows
    from app.providers.serpapi_places import serpapi_opening_windows

    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 24, 7, tzinfo=VN))  # Tuesday
    row = {"operating_hours": {"thứ_ba": "7:00 AM–10:30 PM", "thứ_tư": "Đóng cửa"}}
    windows = serpapi_opening_windows(row, prefs)
    assert any(w.start.date().isoformat() == "2026-11-24" and (w.start.hour, w.end.hour, w.end.minute) == (7, 22, 30) for w in windows)

    place = branch()
    ld = {
        "@type": "Restaurant", "name": place.name,
        "geo": {"latitude": place.location.lat, "longitude": place.location.lng},
        "openingHours": "Mo-Su 08:00-21:00",
    }
    html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    site_windows = site_opening_windows(html, place, prefs)
    assert any(w.start.date().isoformat() == "2026-11-24" and (w.start.hour, w.end.hour) == (8, 21) for w in site_windows)


async def test_serpapi_discover_builds_places_with_hours_and_skips_non_tourist(monkeypatch):
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 24, 7, tzinfo=VN))
    http = ProviderHTTP(Settings(demo_provider=False, map_provider="geoapify", serpapi_api_key="test"))
    provider = SerpApiPlaces(http)
    monkeypatch.setattr(provider, "request", AsyncMock(return_value={
        "local_results": [
            {
                "place_id": "ChIJ_banhkhot", "title": "Bánh Khọt Gốc Vú Sữa",
                "type": "Nhà hàng Việt Nam", "types": ["Restaurant"],
                "address": "14 Nguyễn Trường Tộ, Vũng Tàu",
                "gps_coordinates": {"latitude": 10.338, "longitude": 107.079},
                "rating": 4.4, "reviews": 1200, "price": "100-200 N ₫",
                "hours": "Đang mở cửa · Đóng cửa vào 21:00",
            },
            {
                "place_id": "ChIJ_hotel", "title": "Khách sạn ABC",
                "type": "Khách sạn", "types": ["Hotel"],
                "address": "10 Thùy Vân, Vũng Tàu",
                "gps_coordinates": {"latitude": 10.335, "longitude": 107.085},
            },
        ]
    }))
    try:
        places = await provider.discover(demo_dna(), ["food"], prefs, Location(lat=10.34, lng=107.08))
    finally:
        await http.close()
    assert [p.name for p in places] == ["Bánh Khọt Gốc Vú Sữa"]
    assert places[0].canonicalId == "geoapify:gmap_ChIJ_banhkhot"
    assert places[0].openWindows and places[0].rating == 4.4
    assert (places[0].price.minVnd, places[0].price.maxVnd, places[0].price.unit) == (100_000, 200_000, "person")


async def test_serpapi_rotates_to_fallback_key_on_429():
    http = ProviderHTTP(Settings(demo_provider=False, serpapi_api_key="key-one,key-two"))
    seen_keys = []

    def respond(request):
        key = request.url.params["api_key"]
        seen_keys.append(key)
        if key == "key-one":
            return httpx.Response(429)
        return httpx.Response(200, json={"local_results": [{"place_id": "ok"}]})

    await http.client.aclose()
    http.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    provider = SerpApiPlaces(http)
    try:
        data = await provider.request(engine="google_maps", type="search", q="Vũng Tàu")
    finally:
        await http.close()
    assert seen_keys == ["key-one", "key-two"]
    assert data == {"local_results": [{"place_id": "ok"}]}
    assert not provider.unavailable and provider.warning is None


async def test_serper_goong_enrich_discover_reviews_and_single_photo():
    from app.providers.serper_places import SerperPlaces
    from app.services.pipeline import Pipeline

    settings = Settings(
        demo_provider=False,
        map_provider="goong",
        goong_api_key="test-goong",
        goong_use_serp_enrich=True,
        serp_provider="serper",
        serper_api_key="serper-key-1",
        require_opening_hours=False,
    )
    pipeline = Pipeline(settings)
    assert isinstance(pipeline.place_pool.serpapi, SerperPlaces)
    await pipeline.close()

    http = ProviderHTTP(settings)
    called_urls = []

    def respond(request):
        called_urls.append(str(request.url))
        assert request.headers["x-api-key"] == "serper-key-1"
        if str(request.url).endswith("/maps"):
            return httpx.Response(200, json={
                "places": [
                    {
                        "title": "SOHO Coffee",
                        "address": "66 Hạ Long, Phường 2, Vũng Tàu",
                        "latitude": 10.3305,
                        "longitude": 107.0764,
                        "rating": 4.5,
                        "ratingCount": 3749,
                        "type": "Quán cà phê",
                        "types": ["Quán cà phê"],
                        "website": "https://sohocoffee.example.vn",
                        "openingHours": {"Thứ Hai": "07:00–23:00", "Thứ Ba": "07:00–23:00"},
                        "thumbnailUrl": "https://lh3.googleusercontent.com/grass-cs/sample-thumb",
                        "fid": "0x317565d29483e3dd:0x1da3a31f35f867c",
                        "placeId": "ChIJ3eODlNJldTERfIZf8zE62gE",
                    }
                ]
            })
        if str(request.url).endswith("/reviews"):
            return httpx.Response(200, json={
                "reviews": [
                    {
                        "id": "rev-1",
                        "isoDate": datetime.now(VN).isoformat(),
                        "snippet": "Great view",
                        "translatedSnippet": "View biển đẹp, cà phê ổn.",
                        "user": {"name": "Lan"},
                        "link": "https://www.google.com/maps/reviews/data=rev1",
                    }
                ]
            })
        raise AssertionError(f"Unexpected URL {request.url}")

    await http.client.aclose()
    http.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    provider = SerperPlaces(http)
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", days=1, startAt=datetime(2026, 6, 1, 8, 0, tzinfo=VN))
    goong_place = Place(
        canonicalId="goong:soho_1",
        name="SOHO Coffee",
        category="catering.cafe",
        location=Location(lat=10.3305, lng=107.0764),
        address="66 Hạ Long, Phường 2, Vũng Tàu",
        streetAddress="66 Hạ Long",
        tags=["cafe"],
        sources=[],
        dataStatus="live",
    )
    try:
        matches = await provider.search([goong_place], "Vũng Tàu", prefs=prefs)
        assert len(matches) == 1
        assert goong_place.rating == 4.5
        assert goong_place.ratingCount == 3749
        assert any(s.provider == "serper_maps_rating" for s in goong_place.sources)
        await provider.reviews(matches)
        assert len(goong_place.reviewHighlights) == 1
        assert goong_place.reviewHighlights[0]["text"] == "View biển đẹp, cà phê ổn."
        assert any(s.provider == "serper_maps_reviews" for s in goong_place.sources)
        got_photo = await provider.photos([goong_place], "Vũng Tàu")
        assert got_photo is True
        assert len(goong_place.photos) == 1
        assert "/grass-cs/" in goong_place.photos[0].thumbnailUrl
    finally:
        await http.close()
    assert all(url.endswith(("/maps", "/reviews")) for url in called_urls)


def test_admin_config_switches_serp_provider(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    env_file = tmp_path / ".env"
    env_file.write_text("SERP_PROVIDER=serpapi\nGOONG_USE_SERP_ENRICH=false\n", encoding="utf-8")
    monkeypatch.setattr("app.main.settings.admin_secret", "")
    monkeypatch.setattr("app.main.FilePath", lambda _: tmp_path / "app" / "main.py")
    client = TestClient(app)

    res = client.post("/api/admin/config", json={"serp_provider": "serper", "goong_use_serp_enrich": True})
    assert res.status_code == 200
    data = res.json()
    assert data["serp_provider"] == "serper"
    assert data["goong_use_serp_enrich"] is True
    assert "serper" in data["keys"]
    written = env_file.read_text(encoding="utf-8")
    assert "SERP_PROVIDER=serper" in written
    assert "GOONG_USE_SERP_ENRICH=true" in written


async def test_serper_prioritizes_adventure_wishes_skips_redundant_photos_and_goong_fallback():
    from unittest.mock import AsyncMock, MagicMock
    from app.domain.geo_filter import GeoOrigin
    from app.providers.serper_places import SerperPlaces
    from app.schemas import ExperienceDNA, Photo
    from app.services.intent_parser import TripIntent
    from app.services.place_pool import PlaceDataPool

    settings = Settings(
        demo_provider=False,
        map_provider="goong",
        goong_api_key="test-goong",
        goong_use_serp_enrich=True,
        serp_provider="serper",
        serper_api_key="serper-key-1",
        require_opening_hours=False,
    )
    http = MagicMock()
    http.settings = settings
    serper = SerperPlaces(http)

    dna = ExperienceDNA(scenes=[], mood=[], activities=[], activityTags=[], aestheticTags=[], unknowns=[], confidence=0.5)
    prefs = Preferences(
        origin="TP.HCM", region="Đà Lạt", days=1, startAt=datetime(2026, 6, 1, 8, 0, tzinfo=VN),
        dayEndHour=22, wishes="muốn chơi zipline, đua xe go-kart, ăn đặc sản và đi chợ đêm",
    )
    queries = serper._build_discover_queries(dna, ["explore", "food"], prefs, 5)
    assert "zipline" in queries
    assert "đua xe go kart" in queries
    assert any("đặc sản" in q or "quán ăn" in q for q in queries)
    assert any("chợ đêm" in q for q in queries)
    assert len(queries) <= 5

    # photos() must not call /maps again when the place already has its cover thumbnail
    serper.find_listing = AsyncMock()
    already_has_photo = Place(
        canonicalId="goong:gmap_ChIJ1",
        name="SOHO Coffee",
        category="catering.cafe",
        location=Location(lat=10.33, lng=107.07),
        photos=[Photo(ref="google-maps:ChIJ1:cover", thumbnailUrl="https://lh3.googleusercontent.com/grass-cs/ok")],
        sources=[],
        dataStatus="live",
    )
    assert await serper.photos([already_has_photo], "Vũng Tàu") is True
    assert serper.find_listing.await_count == 0

    # PlaceDataPool in Goong + Serper mode merges BOTH goong.discover and serper.discover in parallel
    goong_landmark = Place(
        canonicalId="goong:landmark_1",
        name="Ngọn Hải Đăng Vũng Tàu",
        category="tourist_attraction",
        location=Location(lat=10.336, lng=107.077),
        tags=["explore"],
        sources=[],
        dataStatus="live",
    )
    goong_places = MagicMock()
    goong_places.discover = AsyncMock(return_value=[[goong_landmark]])
    goong_places.register_external = MagicMock()
    serper_mock = MagicMock()
    serper_mock.discover = AsyncMock(return_value=[already_has_photo])
    pool = PlaceDataPool(settings, goong_places, MagicMock(), MagicMock(), MagicMock(), serper_mock)
    origin = GeoOrigin("goong:origin", Location(lat=10.77, lng=106.70))
    intent = TripIntent(must_visit=[], avoid=[], soft_tags=["cafe"])

    found, _ = await pool.discover(prefs, dna, intent, origin, destination=Location(lat=10.34, lng=107.08))
    assert {p.canonicalId for p in found} == {"goong:landmark_1", "goong:gmap_ChIJ1"}
    assert goong_places.discover.await_count == 1
    assert serper_mock.discover.await_count == 1


def test_serpapi_filters_low_rated_places_and_ai_matching_clamps_duration(monkeypatch):
    import asyncio
    import json
    from unittest.mock import AsyncMock
    from app.providers.serpapi_places import _serpapi_row_to_place
    from app.schemas import ExperienceDNA
    from app.services import ai_matching

    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", days=1, startAt=datetime(2026, 6, 1, 8, 0, tzinfo=VN))
    low_rated_row = {
        "place_id": "ChIJ_bad",
        "title": "Quán Sóng Biển Hải Sản",
        "type": "Seafood restaurant",
        "address": "Vũng Tàu",
        "gps_coordinates": {"latitude": 10.34, "longitude": 107.08},
        "rating": 3.3,
        "reviews": 133,
    }
    assert _serpapi_row_to_place(low_rated_row, prefs, require_opening_hours=False) is None

    hill = Place(
        canonicalId="goong:gmap_hill",
        name="Đồi Con Heo",
        category="tourism.attraction",
        location=Location(lat=10.33, lng=107.08),
        tags=["explore", "aesthetic"],
        visitDurationMinutes=60,
        sources=[],
        dataStatus="live",
    )
    http = ProviderHTTP(Settings(demo_provider=False, groq_api_key="test-groq"))
    fake_llm = json.dumps({
        "items": [{
            "id": "goong:gmap_hill",
            "vibeScore": 85,
            "dietaryOk": True,
            "accessibilityOk": True,
            "preferredTimeSlot": "sunset",
            "activityWeight": 2,
            "visitDurationMinutes": 180,
            "venueKind": "attraction",
            "mealRole": "none",
            "touristRelevant": True,
            "reason": "Ngắm hoàng hôn đẹp",
        }]
    })
    monkeypatch.setattr(ai_matching, "request_groq_json", AsyncMock(return_value=fake_llm))
    dna = ExperienceDNA(scenes=[], mood=[], activities=[], activityTags=[], aestheticTags=[], unknowns=[], confidence=0.5)

    async def _run():
        try:
            return await ai_matching.semantic_match_places([hill], dna, prefs, http, set())
        finally:
            await http.close()

    matched = asyncio.run(_run())
    assert len(matched) == 1
    assert matched[0].visitDurationMinutes <= 90
    assert matched[0].activityWeight == 1


def test_serper_build_discover_queries_includes_breakfast_within_ceiling():
    from app.providers.serper_places import SerperPlaces
    from app.schemas import ExperienceDNA, Preferences, VideoActivity

    serper = SerperPlaces.__new__(SerperPlaces)
    prefs = Preferences(
        origin="origin:hanoi",
        region="Sa Pa",
        startAt="2026-12-03T07:00:00+07:00",
        days=3,
        dayEndHour=22,
        wishes="săn mây, ruộng bậc thang, bản làng, lẩu cá hồi",
    )
    feats = ["thư thái", "ngoài trời", "thiên nhiên"]
    dna = ExperienceDNA(
        scenes=["Sa Pa"],
        mood=["thư thái"],
        activities=[
            VideoActivity(name="Đồi săn mây", tags=["nature", "explore"], startSeconds=0, endSeconds=10, features=feats),
            VideoActivity(name="Bản Cát Cát", tags=["explore"], startSeconds=10, endSeconds=20, features=feats),
            VideoActivity(name="Nhà hàng lẩu cá hồi", tags=["food"], startSeconds=20, endSeconds=30, features=feats),
        ],
        activityTags=["explore", "food"],
        aestheticTags=[],
        unknowns=[],
        confidence=0.9,
    )
    queries = serper._build_discover_queries(dna, ["explore", "food"], prefs, query_limit=6)
    assert "quán ăn sáng đặc sản ngon" in queries
    assert len(queries) <= 8


def test_serper_build_discover_queries_skips_breakfast_when_not_needed_or_vegetarian():
    from app.providers.serper_places import SerperPlaces
    from app.schemas import ExperienceDNA, Preferences

    serper = SerperPlaces.__new__(SerperPlaces)
    dna = ExperienceDNA(scenes=["Sa Pa"], mood=[], activities=[], activityTags=[], aestheticTags=[], unknowns=[], confidence=0.8)

    for kwargs in (
        {"days": 3, "startAt": "2026-12-03T07:00:00+07:00", "dietaryConstraints": ["skip_breakfast"]},
        {"days": 3, "startAt": "2026-12-03T07:00:00+07:00", "dietaryConstraints": ["skip_all_meals"]},
        {"days": 3, "startAt": "2026-12-03T07:00:00+07:00", "activeSessions": ["afternoon", "evening"]},
        {"days": 1, "startAt": "2026-12-03T11:00:00+07:00"},
    ):
        prefs = Preferences(origin="origin:hanoi", region="Sa Pa", **kwargs)
        queries = serper._build_discover_queries(dna, ["explore", "food"], prefs, query_limit=5)
        assert not any("ăn sáng" in q.lower() for q in queries), f"Unexpected breakfast query for {kwargs}: {queries}"

    veg_prefs = Preferences(origin="origin:hanoi", region="Sa Pa", startAt="2026-12-03T07:00:00+07:00", days=2, dietaryConstraints=["vegetarian"])
    veg_queries = serper._build_discover_queries(dna, ["explore", "food"], veg_prefs, query_limit=5)
    assert "quán ăn sáng chay ngon" in veg_queries


def test_shortlist_reserves_breakfast_candidates_above_cutoff():
    from app.domain.matcher import shortlist
    from app.schemas import ExperienceDNA, Place, VideoActivity

    bf_names = ["Phở Bò Hà Nội", "Bún Chả Cô Nga", "Bánh Cuốn Nóng Lan", "Xôi Ngon Sapa"]
    dinner_names = [
        "Lẩu Cá Hồi A Phủ", "Nhà Hàng Hải Lâm", "Thắng Cố A Quỳnh", "Chợ Tình Quán",
        "Nhà Hàng Hương Rừng", "Sapa Emotion", "Tiệm Gà Tuk Tuk", "Nhà Hàng Sapa Tv",
        "Chạm Quán Sapa", "Nhà Hàng Cầu Mây",
    ]
    places = [
        Place(
            canonicalId=f"dinner-{i}",
            name=dinner_names[i],
            category="restaurant",
            tags=["food"],
            location={"lat": 22.33 + i * 0.001, "lng": 103.84},
            score=90.0 - i,
            dataStatus="live",
            sources=[],
        )
        for i in range(10)
    ] + [
        Place(
            canonicalId=f"bf-{i}",
            name=bf_names[i],
            category="restaurant",
            tags=["food"],
            mealRole="breakfast",
            location={"lat": 22.34 + i * 0.001, "lng": 103.85},
            score=35.0 - i,
            dataStatus="live",
            sources=[],
        )
        for i in range(4)
    ]
    feats = ["ấm áp", "trong nhà", "ấm cúng"]
    dna = ExperienceDNA(
        scenes=["Sa Pa"],
        mood=[],
        activities=[VideoActivity(name="Nhà hàng lẩu cá hồi", tags=["food"], startSeconds=0, endSeconds=10, features=feats)],
        activityTags=["food"],
        aestheticTags=[],
        unknowns=[],
        confidence=0.9,
    )
    selected_dna = shortlist(places, set(), 8, dna=dna, min_restaurants=4, min_breakfast=3)
    bf_ids = [p.canonicalId for p in selected_dna if p.canonicalId.startswith("bf-")]
    assert len(bf_ids) == 3

    selected_plain = shortlist(places, set(), 8, dna=None, min_restaurants=4, min_breakfast=3)
    bf_ids_plain = [p.canonicalId for p in selected_plain if p.canonicalId.startswith("bf-")]
    assert len(bf_ids_plain) == 3


def test_ai_matching_recompute_score_keeps_vibe_unit_scale(monkeypatch):
    from unittest.mock import AsyncMock
    import asyncio
    import json
    from app.services import ai_matching
    from app.schemas import ExperienceDNA, Place, Preferences

    prefs = Preferences(origin="origin:hanoi", region="Sa Pa", startAt="2026-12-03T07:00:00+07:00", days=2)
    spot = Place(
        canonicalId="sapa-cloud",
        name="Biển Mây Ô Quý Hồ",
        category="destination",
        tags=["nature", "explore"],
        rating=4.5,
        ratingCount=230,
        location={"lat": 22.35, "lng": 103.78},
        score=55.0,
        scoreBreakdown={"vibe": 0.67, "price": 0.0, "reviews": 0.78, "proximity": 0.99},
        dataStatus="live",
        sources=[],
    )

    from app.config import Settings
    from app.providers.http import ProviderHTTP
    http = ProviderHTTP(Settings(demo_provider=False, groq_api_key="test-key"))
    fake_llm = json.dumps({
        "items": [{
            "id": "sapa-cloud",
            "dietaryOk": True,
            "accessibilityOk": True,
            "vibeScore": 88,
            "preferredTimeSlot": "morning",
            "visitDurationMinutes": 90,
            "activityWeight": 1,
            "mealRole": "none",
            "touristRelevant": True,
            "reason": "Săn mây đẹp",
        }]
    })
    monkeypatch.setattr(ai_matching, "request_groq_json", AsyncMock(return_value=fake_llm))
    dna = ExperienceDNA(scenes=["Sa Pa"], mood=[], activities=[], activityTags=[], aestheticTags=[], unknowns=[], confidence=0.8)

    async def _run():
        try:
            return await ai_matching.semantic_match_places([spot], dna, prefs, http, set())
        finally:
            await http.close()

    matched = asyncio.run(_run())
    assert len(matched) == 1
    assert 0.0 <= matched[0].scoreBreakdown["vibe"] <= 1.0
    assert 0.7 <= matched[0].scoreBreakdown["vibe"] <= 0.9
    assert 50.0 <= matched[0].score <= 90.0


def test_goong_request_fails_fast_when_keys_cooled_down(monkeypatch):
    import asyncio
    import pytest
    from app.config import Settings
    from app.errors import PlannerError
    from app.providers.goong_places import goong_request
    from app.providers.http import ProviderHTTP
    from app.providers.key_health import mark_cooldown, mark_healthy

    http = ProviderHTTP(Settings(demo_provider=False, goong_api_key="test-goong-key"))
    called = False

    async def _fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        return {}

    monkeypatch.setattr(http, "request", _fail_if_called)
    mark_cooldown("goong", "test-goong-key", 30.0)
    try:
        async def _run():
            try:
                return await goong_request(http, "/Direction", {"origin": "1,1", "destination": "2,2"})
            finally:
                await http.close()

        with pytest.raises(PlannerError) as exc_info:
            asyncio.run(_run())
        assert exc_info.value.details[0]["upstreamStatus"] == 429
        assert called is False
    finally:
        mark_healthy("goong", "test-goong-key")


def test_goong_request_sticks_to_active_pair_and_promotes_on_exhaustion(monkeypatch):
    import asyncio
    from collections import Counter
    from app.config import Settings
    from app.errors import PlannerError
    from app.providers.goong_places import goong_request
    from app.providers.http import ProviderHTTP
    from app.providers.key_health import is_cooled_down, mark_healthy

    keys = ["k1-active-test", "k2-active-test", "k3-backup-test", "k4-backup-test"]
    for k in keys:
        mark_healthy("goong", k)
    http = ProviderHTTP(Settings(demo_provider=False, goong_api_key=",".join(keys)))
    used = Counter()
    exhaust_k1 = False

    async def _fake_req(method, url, *, retry_rate_limited=True, max_attempts=3, **kwargs):
        key = kwargs["params"]["api_key"]
        used[key] += 1
        await asyncio.sleep(0.02)
        if exhaust_k1 and key == "k1-active-test":
            raise PlannerError("PROVIDER_ERROR", "429", 502, [{"provider": "Goong", "upstreamStatus": 429, "rateLimitRemaining": "0"}])
        return {"status": "OK"}

    monkeypatch.setattr(http, "request", _fake_req)
    try:
        async def _run():
            nonlocal exhaust_k1
            try:
                await asyncio.gather(*(goong_request(http, "/Direction", {"origin": "1,1", "destination": "2,2"}) for _ in range(6)))
                assert used["k1-active-test"] > 0 and used["k2-active-test"] > 0
                assert used["k3-backup-test"] == 0 and used["k4-backup-test"] == 0

                exhaust_k1 = True
                used.clear()
                await asyncio.gather(*(goong_request(http, "/Direction", {"origin": "1,1", "destination": "2,2"}) for _ in range(6)))
                assert is_cooled_down("goong", "k1-active-test")
                assert used["k2-active-test"] > 0 and used["k3-backup-test"] > 0
                assert used["k4-backup-test"] == 0
            finally:
                await http.close()

        asyncio.run(_run())
    finally:
        for k in keys:
            mark_healthy("goong", k)


def test_chat_llm_allows_same_city_destination(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.schemas import ChatDraft, ChatRequest
    from app.services import chat_llm

    req = ChatRequest(
        message="tp hcm",
        field="region",
        draft=ChatDraft(origin="Sài Gòn"),
    )
    fake_llm = {
        "inScope": True,
        "draftPatch": {"region": None},
        "reply": "TP.HCM là nơi bạn xuất phát rồi. Bạn muốn đi đâu chơi?",
        "suggestions": ["Đà Lạt", "Vũng Tàu"],
    }
    monkeypatch.setattr(chat_llm, "_call_chat_llm", AsyncMock(return_value=fake_llm))
    res = asyncio.run(chat_llm.chat_with_llm(req, Settings(demo_provider=False, chat_provider="groq", groq_api_key="test-key")))
    assert res["draft"]["region"] == "tp hcm"
    assert res["nextField"] == "startAt"
    assert "nơi bạn xuất phát rồi" not in res["reply"]
