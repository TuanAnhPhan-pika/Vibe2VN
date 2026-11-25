from datetime import datetime
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.providers.demo import demo_dna
from app.providers.goong_places import GoongPlacesProvider
from app.providers.goong_routes import GoongRoutesProvider, decode_polyline
from app.schemas import Location, Preferences
from app.services.pipeline import Pipeline
from app.timezones import VN


def _prefs() -> Preferences:
    return Preferences(
        origin="TP.HCM",
        region="Vũng Tàu",
        maxOneWayKm=150,
        startAt=datetime(2026, 6, 1, 8, 0, tzinfo=VN),
        days=1,
        travelMode="TWO_WHEELER",
    )


def test_decode_polyline_returns_locations():
    points = decode_polyline("_vc~@wzqlSn@TdBn@lAr@")
    assert points is not None
    assert len(points) >= 2
    assert all(isinstance(p, Location) for p in points)


async def test_goong_places_and_routes_build_motorcycle_leg():
    http = AsyncMock()
    http.settings = Settings(
        demo_provider=False,
        map_provider="goong",
        goong_api_key="test-goong",
        require_opening_hours=False,
    )

    async def fake_request(method, url, **kwargs):
        if url.endswith("/Geocode"):
            return {
                "results": [{
                    "place_id": "vt_city",
                    "formatted_address": "Thành phố Vũng Tàu, Bà Rịa-Vũng Tàu",
                    "geometry": {"location": {"lat": 10.3485, "lng": 107.0790}},
                }]
            }
        if url.endswith("/Place/AutoComplete"):
            return {
                "predictions": [
                    {
                        "place_id": "banh_khot_1",
                        "description": "Cô Hai - Bánh khọt Vũng Tàu, Phường 3, Vũng Tàu",
                        "compound": {"province": "Bà Rịa-Vũng Tàu", "district": "Vũng Tàu"},
                    },
                    {
                        "place_id": "wrong_province",
                        "description": "Bánh khọt Vũng Tàu Cô Ba, Quận 3, Hồ Chí Minh",
                        "compound": {"province": "Hồ Chí Minh", "district": "Quận 3"},
                    },
                ]
            }
        if url.endswith("/Place/Detail"):
            return {
                "result": {
                    "place_id": "banh_khot_1",
                    "name": "Cô Hai - Bánh khọt Vũng Tàu",
                    "formatted_address": "17 Hoàng Hoa Thám, Phường 3, Vũng Tàu",
                    "geometry": {"location": {"lat": 10.3405, "lng": 107.0799}},
                    "types": ["restaurant"],
                }
            }
        if url.endswith("/DistanceMatrix"):
            assert kwargs["params"]["vehicle"] == "bike"
            return {
                "rows": [{
                    "elements": [{
                        "status": "OK",
                        "distance": {"value": 1152},
                        "duration": {"value": 157},
                    }]
                }]
            }
        if url.endswith("/Direction"):
            assert kwargs["params"]["vehicle"] == "bike"
            return {
                "routes": [{
                    "legs": [{"distance": {"value": 1155}, "duration": {"value": 290}}],
                    "overview_polyline": {"points": "_vc~@wzqlSn@TdBn@lAr@"},
                }]
            }
        raise AssertionError(f"Unexpected URL {url}")

    http.request.side_effect = fake_request
    places = GoongPlacesProvider(http)
    routes = GoongRoutesProvider(http, places)
    prefs = _prefs()

    discovered = await places.discover(["food", "sea"], prefs, dna=demo_dna())
    found_places = [p for group in discovered if isinstance(group, list) for p in group]
    assert len(found_places) == 1
    assert found_places[0].canonicalId == "goong:banh_khot_1"
    assert found_places[0].openWindows

    origin = (await places.resolve("Vũng Tàu", prefs))[0]
    matrix = await routes.matrix([origin.canonicalId], [found_places[0].canonicalId], "TWO_WHEELER", prefs.startAt)
    leg = matrix[origin.canonicalId, found_places[0].canonicalId]
    assert leg.routeStatus == "OK"
    assert leg.source == "goong_routes"
    assert leg.distanceMeters == 1152

    quoted = await routes.quote(origin.canonicalId, found_places[0].canonicalId, "TWO_WHEELER", prefs.startAt)
    assert quoted.routeStatus == "OK"
    assert quoted.geometry and len(quoted.geometry[0]) >= 2

    walk_leg = await routes.quote(origin.canonicalId, found_places[0].canonicalId, "WALK", prefs.startAt)
    assert walk_leg.routeStatus == "NO_ROUTE"


def test_admin_config_endpoint_returns_flags_without_secret_values(monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.FilePath", lambda _: tmp_path / "app" / "main.py")
    client = TestClient(app)
    res = client.get("/api/admin/config")
    assert res.status_code == 200
    data = res.json()
    assert data["demo_provider"] is True
    assert "keys" in data
    assert isinstance(data["keys"]["goong"], int)

    pipeline = Pipeline(Settings(demo_provider=True, map_provider="goong", goong_api_key="test"))
    assert isinstance(pipeline.geo.places, GoongPlacesProvider)


async def test_goong_caches_places_and_skips_all_pairs_distance_matrix():
    calls: list[str] = []
    http = AsyncMock()
    http.settings = Settings(
        demo_provider=False,
        map_provider="goong",
        goong_api_key="cache-test-key",
        require_opening_hours=False,
    )

    async def fake_request(method, url, **kwargs):
        calls.append(url)
        if url.endswith("/Geocode"):
            return {
                "results": [{
                    "place_id": "vt_origin",
                    "formatted_address": "Vũng Tàu, Bà Rịa-Vũng Tàu",
                    "geometry": {"location": {"lat": 10.3485, "lng": 107.0790}},
                }]
            }
        if url.endswith("/Place/Detail"):
            pid = kwargs["params"]["place_id"]
            offset = 0.01 if pid == "p1" else 0.02
            return {
                "result": {
                    "place_id": pid,
                    "name": f"Quán {pid}",
                    "formatted_address": "Vũng Tàu",
                    "geometry": {"location": {"lat": 10.34 + offset, "lng": 107.07 + offset}},
                    "types": ["restaurant"],
                }
            }
        if url.endswith("/DistanceMatrix"):
            return {
                "rows": [{
                    "elements": [
                        {"status": "OK", "distance": {"value": 1200}, "duration": {"value": 180}},
                        {"status": "OK", "distance": {"value": 2400}, "duration": {"value": 300}},
                    ]
                }]
            }
        if url.endswith("/Direction"):
            return {
                "routes": [{
                    "legs": [{"distance": {"value": 1300}, "duration": {"value": 200}}],
                    "overview_polyline": {"points": "_vc~@wzqlSn@TdBn@lAr@"},
                }]
            }
        raise AssertionError(f"Unexpected URL {url}")

    http.request.side_effect = fake_request
    prefs = _prefs()
    places = GoongPlacesProvider(http)
    routes = GoongRoutesProvider(http, places)

    await places.resolve("Vũng Tàu", prefs)
    await places.details("goong:p1", prefs)
    await places.details("goong:p2", prefs)
    await routes.matrix(["goong:vt_origin"], ["goong:p1", "goong:p2"], "DRIVE", prefs.startAt)

    # All-pairs matrix should not fire any extra /DistanceMatrix HTTP requests.
    dm_before = sum(1 for u in calls if u.endswith("/DistanceMatrix"))
    pair = await routes.matrix(
        ["goong:vt_origin", "goong:p1", "goong:p2"],
        ["goong:vt_origin", "goong:p1", "goong:p2"],
        "DRIVE",
        prefs.startAt,
    )
    dm_after = sum(1 for u in calls if u.endswith("/DistanceMatrix"))
    assert dm_before == 1 and dm_after == 1
    assert pair["goong:p1", "goong:p2"].routeStatus == "OK"

    # A second provider instance with the same key reuses Geocode, Detail, Matrix, and Direction caches.
    places2 = GoongPlacesProvider(http)
    routes2 = GoongRoutesProvider(http, places2)
    calls.clear()
    await places2.resolve("Vũng Tàu", prefs)
    await places2.details("goong:p1", prefs)
    await routes.quote("goong:vt_origin", "goong:p1", "DRIVE", prefs.startAt)
    await routes2.quote("goong:vt_origin", "goong:p1", "DRIVE", prefs.startAt)
    assert sum(1 for u in calls if u.endswith("/Geocode")) == 0
    assert sum(1 for u in calls if u.endswith("/Place/Detail")) == 0
    assert sum(1 for u in calls if u.endswith("/Direction")) == 1



def test_goong_route_leg_normalizes_slow_intercity_motorbike_speed():
    from datetime import datetime
    from app.providers.goong_routes import route_leg
    from app.timezones import VN

    dep = datetime(2026, 11, 26, 7, 0, tzinfo=VN)
    # Inter-city leg (>30 km) where Goong vehicle=bike reports ~26 km/h (289.8 km in 40,004s)
    long_leg = route_leg(
        "o",
        "d",
        "TWO_WHEELER",
        dep,
        {"status": "OK", "distance": {"value": 289857}, "duration": {"value": 40004}},
    )
    assert long_leg.distanceMeters == 289857
    assert long_leg.durationSeconds is not None
    assert 24000 <= long_leg.durationSeconds <= 25500  # ~42 km/h (~6h54m)

    # Short urban leg (<=30 km) keeps Goong's raw duration untouched
    short_leg = route_leg(
        "o",
        "d",
        "TWO_WHEELER",
        dep,
        {"status": "OK", "distance": {"value": 5000}, "duration": {"value": 900}},
    )
    assert short_leg.durationSeconds == 900.0


def test_chat_preprocesses_island_destination_from_mainland():
    from app.schemas import ChatDraft, ChatRequest
    from app.services.chat import chat

    req = ChatRequest(
        message="đi Phú Quốc 3 ngày từ TP.HCM bằng xe máy",
        draft=ChatDraft(),
    )
    res = chat(req)
    assert "tuyến đảo" in res["reply"].lower()
    assert "Xuất phát tại Phú Quốc" in res["suggestions"]



def test_rank_prioritizes_prominent_high_review_places_over_unrated_or_lowkey():
    from datetime import datetime
    from app.domain.matcher import rank
    from app.schemas import ExperienceDNA, Location, OpenWindow, Place, Preferences, Source
    from app.timezones import VN

    start = datetime(2026, 11, 26, 8, 0, tzinfo=VN)
    base_prefs = dict(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=50, budgetVnd=2_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", useDemoVideo=False, wishes="cà phê đẹp",
    )
    prefs = Preferences(**base_prefs)
    dna = ExperienceDNA(
        scenes=["cafe"], mood=["relaxed"], activities=[], activityTags=["cafe"],
        aestheticTags=[], unknowns=[], confidence=0.8,
    )
    win = [OpenWindow(start=datetime(2026, 11, 26, 7, 0, tzinfo=VN), end=datetime(2026, 11, 26, 22, 0, tzinfo=VN))]

    prominent = Place(
        canonicalId="google:famous", name="Quán Cà Phê Nổi Tiếng", category="cafe",
        location=Location(lat=11.94, lng=108.44), address="Đà Lạt", tags=["cafe"],
        rating=4.6, ratingCount=1800, openWindows=win, visitDurationMinutes=45,
        dataStatus="live", sources=[Source(provider="serpapi_maps_rating", status="live", fetchedAt=start)],
    )
    solid = Place(
        canonicalId="google:solid", name="Quán Cà Phê Ổn Áp", category="cafe",
        location=Location(lat=11.94, lng=108.44), address="Đà Lạt", tags=["cafe"],
        rating=4.6, ratingCount=120, openWindows=win, visitDurationMinutes=45,
        dataStatus="live", sources=[Source(provider="serpapi_maps_rating", status="live", fetchedAt=start)],
    )
    tiny = Place(
        canonicalId="google:tiny", name="Quán Cóc 3 Review", category="cafe",
        location=Location(lat=11.94, lng=108.44), address="Đà Lạt", tags=["cafe"],
        rating=5.0, ratingCount=3, openWindows=win, visitDurationMinutes=45,
        dataStatus="live", sources=[Source(provider="serpapi_maps_rating", status="live", fetchedAt=start)],
    )
    unrated = Place(
        canonicalId="goong:takeaway", name="Quán Cà Phê Take Away", category="cafe",
        location=Location(lat=11.94, lng=108.44), address="Đà Lạt", tags=["cafe"],
        rating=None, ratingCount=None, openWindows=win, visitDurationMinutes=45,
        dataStatus="live", sources=[Source(provider="goong_places", status="live", fetchedAt=start)],
    )

    ranked = rank([unrated, tiny, solid, prominent], dna, prefs, ["cafe"])
    assert [p.canonicalId for p in ranked] == ["google:famous", "google:solid", "google:tiny", "goong:takeaway"]
    assert ranked[0].score > ranked[1].score > ranked[2].score > ranked[3].score
    assert ranked[0].score - ranked[1].score <= 6.0
    assert ranked[1].score - ranked[2].score >= 15.0


async def test_serpapi_discover_caches_region_queries_and_caps_goong_mode():
    from datetime import datetime
    from unittest.mock import AsyncMock, MagicMock
    from app.config import Settings
    from app.providers.serpapi_places import SerpApiPlaces, _DISCOVER_CACHE
    from app.schemas import ExperienceDNA, Location, Preferences
    from app.timezones import VN

    _DISCOVER_CACHE.clear()
    http = MagicMock()
    http.settings = Settings(demo_provider=False, map_provider="goong", serpapi_api_key="test-serp", require_opening_hours=False)
    http.request = AsyncMock(return_value={
        "local_results": [
            {
                "place_id": "ChIJfamous1",
                "title": "Quảng Trường Lâm Viên",
                "type": "Tourist attraction",
                "address": "Đà Lạt",
                "gps_coordinates": {"latitude": 11.9404, "longitude": 108.4448},
                "rating": 4.6,
                "reviews": 12000,
            }
        ]
    })
    serp = SerpApiPlaces(http)
    prefs = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=datetime(2026, 11, 26, 8, 0, tzinfo=VN),
        dayEndHour=22, maxOneWayKm=50, budgetVnd=2_000_000, travelers=2,
        travelMode="TWO_WHEELER", tripEnd="destination", useDemoVideo=False, wishes="cà phê",
    )
    dna = ExperienceDNA(
        scenes=["cafe"], mood=["relaxed"], activities=[], activityTags=["cafe", "explore", "food"],
        aestheticTags=[], unknowns=[], confidence=0.8,
    )

    first = await serp.discover(dna, ["cafe", "explore", "food"], prefs, Location(lat=11.94, lng=108.44))
    assert len(first) == 1
    assert first[0].canonicalId.startswith("goong:gmap_")
    assert http.request.await_count <= 2

    calls_before = http.request.await_count
    second = await serp.discover(dna, ["cafe", "explore", "food"], prefs, Location(lat=11.94, lng=108.44))
    assert len(second) == 1
    assert http.request.await_count == calls_before
