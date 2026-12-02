from datetime import datetime, timedelta
import pytest
from app.domain.geo_filter import filter_by_road
from app.domain.matcher import rank
from app.domain.planner import schedule
from app.domain.route_opening_check import covering_slot
from app.domain.visit_cost import transport_cost
from app.domain.replan import replan
from app.errors import PlannerError
from app.providers.demo import DemoProvider, demo_dna
from app.providers.google_places import VN, opening_windows
from app.providers.google_routes import parse_matrix
from app.schemas import OpenWindow, Preferences, ReplanRequest, Transport, Weights
from app.config import Settings
from app.services.pipeline import Pipeline


@pytest.fixture
def prefs():
    return Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 23, 7, tzinfo=VN), useDemoVideo=True)


def test_rental_includes_fuel_and_each_rental_day_once(prefs):
    prefs.days = 2
    prefs.transport = Transport(method="rental", rentalVndPerDay=600000,
                                fuelLitersPer100Km=8, fuelVndPerLiter=25000, extraVnd=75000)
    assert transport_cost(prefs, 250000) == 1775000
    prefs.transport = Transport(method="booked", fareVndPerKm=12000, extraVnd=5000)
    assert transport_cost(prefs, 12500) == 155000


async def test_open_now_does_not_allow_visit_past_closing(prefs):
    place = (await DemoProvider().search(prefs))[1]
    place.openNow = True
    place.openWindows = [OpenWindow(start=prefs.startAt.replace(hour=7), end=prefs.startAt.replace(hour=16, minute=30))]
    assert covering_slot(place, prefs.startAt.replace(hour=16, minute=10), prefs.startAt.replace(hour=20)) is None


async def test_missing_hours_are_not_invented(prefs):
    place = (await DemoProvider().search(prefs))[0]
    place.openWindows = []
    place.openNow = True
    assert covering_slot(place, prefs.startAt, prefs.startAt.replace(hour=20)) is None


async def test_closed_and_unknown_routes_excluded_and_locked_conflicts(prefs):
    provider = DemoProvider()
    places = await provider.search(prefs)
    matrix = await provider.matrix([provider.origin_id], provider.ids, "DRIVE", prefs.startAt)
    matrix[provider.origin_id, places[0].canonicalId].durationSeconds = None
    valid, warnings = filter_by_road(places, provider.origin_id, matrix, prefs, set())
    assert places[0] not in valid and places[-1] not in valid
    assert any('không tìm được tuyến' in w for w in warnings)
    with pytest.raises(PlannerError, match="Điểm bắt buộc"):
        filter_by_road(places, provider.origin_id, matrix, prefs, {places[-1].canonicalId})


async def test_road_distance_hard_limit_not_straight_line(prefs):
    provider = DemoProvider()
    places = await provider.search(prefs)
    matrix = await provider.matrix([provider.origin_id], provider.ids, "DRIVE", prefs.startAt)
    matrix[provider.origin_id, places[0].canonicalId].distanceMeters = 160000
    valid, _ = filter_by_road(places, provider.origin_id, matrix, prefs, set())
    assert places[0] not in valid
    with pytest.raises(PlannerError):
        filter_by_road(places, provider.origin_id, matrix, prefs, {places[0].canonicalId})


def test_matrix_uses_indices_and_missing_is_not_zero(prefs):
    rows = [
        {"originIndex": 1, "destinationIndex": 0, "condition": "ROUTE_EXISTS", "duration": "600s", "distanceMeters": 4000},
        {"originIndex": 0, "destinationIndex": 1, "condition": "ROUTE_NOT_FOUND", "status": {"code": 5}},
    ]
    result = parse_matrix(rows, ["A", "B"], ["C", "D"], "TWO_WHEELER", prefs.startAt)
    assert result['B', 'C'].durationSeconds == 600
    assert result['A', 'D'].durationSeconds is None
    assert result['A', 'C'].routeStatus == "NO_ROUTE"
    assert all(leg.mode == "TWO_WHEELER" for leg in result.values())


def test_overnight_windows_and_future_regular_hours(prefs):
    # Monday open 22:00 to Tuesday 02:00; Google Sunday=0.
    raw = {"regularOpeningHours": {"periods": [{"open": {"day": 1, "hour": 22}, "close": {"day": 2, "hour": 2}}]}}
    future = prefs.model_copy(update={"startAt": prefs.startAt + timedelta(days=28)})
    windows, quality = opening_windows(raw, future, prefs.startAt)
    assert quality == "REGULAR_ONLY"
    assert len(windows) == 1 and windows[0].end - windows[0].start == timedelta(hours=4)


async def test_stateless_replan_recomputes_mode_and_preserves_lock(prefs):
    pipeline = Pipeline(Settings(demo_provider=True))
    try:
        plan = await pipeline.generate(prefs)
        place = plan.days[0].stops[0].place
        locked = await replan(ReplanRequest(plan=plan, action="lock", placeId=place.canonicalId), pipeline)
        changed = await replan(ReplanRequest(plan=locked, action="set_mode", travelMode="TWO_WHEELER"), pipeline)
        assert changed.itineraryVersion == 3
        assert any(s.locked and s.place.canonicalId == place.canonicalId for d in changed.days for s in d.stops)
        assert all(s.leg.mode == "TWO_WHEELER" for d in changed.days for s in d.stops)
        assert changed.totals.travelMinutes != plan.totals.travelMinutes
        with pytest.raises(PlannerError, match="bắt buộc"):
            await replan(ReplanRequest(plan=changed, action="remove", placeId=place.canonicalId), pipeline)
    finally:
        await pipeline.close()


async def test_unknown_price_remains_null_and_totals_exclude_it(prefs):
    pipeline = Pipeline(Settings(demo_provider=True))
    try:
        plan = await pipeline.generate(prefs)
        stops = [s for d in plan.days for s in d.stops]
        assert plan.totals.unknownPriceCount == sum(s.place.price.minVnd is None for s in stops)
        assert plan.totals.costVndRange == [sum((s.place.price.minVnd or 0) * prefs.travelers for s in stops), sum((s.place.price.maxVnd or 0) * prefs.travelers for s in stops)]
        assert plan.totals.costComplete is False
        assert plan.feasibility == "MOCK"
        assert all(s.openForFullVisit is None for s in stops)
        assert all(s.place.dataStatus == "fixture" for s in stops)
    finally:
        await pipeline.close()


async def test_locked_closed_at_arrival_returns_conflict(prefs):
    provider = DemoProvider()
    places = await provider.search(prefs)
    place = places[1]
    place.openWindows = [OpenWindow(start=prefs.startAt.replace(hour=7), end=prefs.startAt.replace(hour=8))]
    ids = [provider.origin_id, place.canonicalId]
    matrix = await provider.matrix(ids, ids, "DRIVE", prefs.startAt)
    with pytest.raises(PlannerError, match="bắt buộc"):
        await schedule([place], prefs, {place.canonicalId}, provider.origin_id, provider, matrix)


async def test_hard_budget_excludes_unknown_and_overrun(prefs):
    prefs.budgetHard, prefs.budgetVnd = True, 100000
    pipeline = Pipeline(Settings(demo_provider=True))
    try:
        plan = await pipeline.generate(prefs)
        assert plan.totals.unknownPriceCount == 0
        assert plan.totals.costVndRange[1] <= prefs.budgetVnd
    finally:
        await pipeline.close()


async def test_live_missing_key_never_falls_back_silently(prefs):
    pipeline = Pipeline(Settings(demo_provider=False, map_provider="google", google_maps_api_key="", openai_api_key=""))
    try:
        with pytest.raises(PlannerError, match="GOOGLE_MAPS_API_KEY"):
            await pipeline.generate(prefs, dna=demo_dna())
    finally:
        await pipeline.close()


def test_mixed_hours_keep_current_exceptions_inside_forecast_horizon(prefs):
    raw = {
        "currentOpeningHours": {"periods": []},
        "regularOpeningHours": {"periods": [
            {"open": {"day": day, "hour": 9}, "close": {"day": day, "hour": 18}}
            for day in (0, 1)
        ]},
    }
    trip = prefs.model_copy(update={"startAt": prefs.startAt + timedelta(days=6), "days": 2})
    windows, quality = opening_windows(raw, trip, prefs.startAt)
    assert quality == "REGULAR_ONLY"
    assert [window.start.date() for window in windows] == [(trip.startAt + timedelta(days=1)).date()]


async def test_locked_stop_with_early_closing_is_visited_first(prefs):
    provider = DemoProvider()
    late, early = (await provider.search(prefs))[:2]
    late.score = 100
    early.openWindows = [OpenWindow(start=prefs.startAt, end=prefs.startAt.replace(hour=10, minute=15))]
    ids = [provider.origin_id, late.canonicalId, early.canonicalId]
    matrix = await provider.matrix(ids, ids, "DRIVE", prefs.startAt)
    days, *_ = await schedule([late, early], prefs, set(ids[1:]), provider.origin_id, provider, matrix)
    assert [stop.place.canonicalId for stop in days[0].stops] == [early.canonicalId, late.canonicalId]


async def test_priority_weights_change_rank_and_keep_activity_evidence(prefs):
    shore, coffee, food, *_ = await DemoProvider().search(prefs)
    prefs.weights = Weights(vibe=10, price=0, reviews=0, proximity=0)
    ranked = rank([food, shore], demo_dna(), prefs, [])
    assert ranked[0] is shore
    assert shore.score == 100 and shore.activityMatches[0].score == 10

    prefs.weights = Weights(vibe=0, price=10, reviews=0, proximity=0)
    ranked = rank([shore, coffee], demo_dna(), prefs, [])
    assert ranked[0] is coffee
    assert shore.score == 0 and shore.price.maxVnd is None


def test_destination_proximity_uses_destination_distance(prefs):
    place_near_dest, place_near_origin = DemoProvider().places[:2] if hasattr(DemoProvider(), "places") else (None, None)
    from app.schemas import Place, Location, Source
    now = prefs.startAt
    near_dest = Place(
        canonicalId="geoapify:dest_near", name="Điểm gần đích", category="cafe",
        location=Location(lat=10.34, lng=107.08), sources=[Source(provider="geoapify_places", fetchedAt=now, status="live")],
        dataStatus="live", distanceFromOriginMeters=110000, distanceFromDestinationMeters=2000,
    )
    near_orig = Place(
        canonicalId="geoapify:orig_near", name="Điểm gần xuất phát", category="cafe",
        location=Location(lat=10.77, lng=106.70), sources=[Source(provider="geoapify_places", fetchedAt=now, status="live")],
        dataStatus="live", distanceFromOriginMeters=2000, distanceFromDestinationMeters=110000,
    )
    one_way = prefs.model_copy(update={"tripEnd": "destination", "weights": Weights(vibe=0, price=0, reviews=0, proximity=100)})
    ranked = rank([near_orig, near_dest], demo_dna(), one_way, [])
    assert ranked[0].canonicalId == "geoapify:dest_near"
    assert ranked[0].score > ranked[1].score


async def test_geoapify_quote_cache_reuses_same_route(prefs):
    from unittest.mock import AsyncMock
    from app.providers.geoapify_routes import GeoapifyRoutesProvider
    from app.schemas import Location

    places = AsyncMock()
    places.coordinate.side_effect = lambda pid: Location(lat=10.77, lng=106.70) if pid == "a" else Location(lat=10.34, lng=107.08)
    http = AsyncMock()
    http.settings = Settings(map_provider="geoapify", geoapify_api_key="test")
    http.request.return_value = {"features": [{"properties": {"distance": 5000, "time": 600}, "geometry": {}}]}
    provider = GeoapifyRoutesProvider(http, places)
    leg1 = await provider.quote("a", "b", "DRIVE", prefs.startAt)
    leg2 = await provider.quote("a", "b", "DRIVE", prefs.startAt + timedelta(hours=1))
    assert http.request.await_count == 1
    assert leg1.distanceMeters == leg2.distanceMeters == 5000
    assert leg2.departureTime == prefs.startAt + timedelta(hours=1)


def test_chat_budget_parsing_handles_shorthand_and_hundreds():
    from app.schemas import ChatDraft, ChatRequest
    from app.services.chat import chat

    for text, expected in [("1tr5", 1_500_000), ("500k", 500_000), ("5 trăm nghìn", 500_000), ("2 triệu", 2_000_000)]:
        res = chat(ChatRequest(message=text, field="budgetVnd", draft=ChatDraft()))
        assert res["draft"]["budgetVnd"] == expected


async def test_empty_group_plan_marked_infeasible(prefs, monkeypatch):
    from unittest.mock import AsyncMock
    from app.schemas import ExperienceGroup

    dna = demo_dna()
    dna.groups = [ExperienceGroup(title="Nhóm thử nghiệm", scope="same_venue", activityIndices=[0, 1], requiredIndices=[0, 1], status="confirmed", context="x", evidence="y")]
    pipeline = Pipeline(Settings(demo_provider=False, map_provider="geoapify", geoapify_api_key="test"))
    try:
        monkeypatch.setattr(pipeline.geo, "resolve_trip", AsyncMock(return_value=await DemoProvider().search(prefs) and __import__("app.domain.geo_filter", fromlist=["TripRoute"]).TripRoute(
            origin=__import__("app.schemas", fromlist=["TripPoint"]).TripPoint(id="geoapify:origin", name="TP.HCM", location=__import__("app.schemas", fromlist=["Location"]).Location(lat=10.77, lng=106.70)),
            destination=__import__("app.schemas", fromlist=["TripPoint"]).TripPoint(id="geoapify:dest", name="Vũng Tàu", location=__import__("app.schemas", fromlist=["Location"]).Location(lat=10.34, lng=107.08)),
            distance=__import__("app.schemas", fromlist=["TripDistance"]).TripDistance(distanceMeters=10000, durationSeconds=600, source="geoapify_routes"),
        )))
        place = (await DemoProvider().search(prefs))[0].model_copy(update={"canonicalId": "geoapify:closed_hours", "dataStatus": "live", "openWindows": []})
        monkeypatch.setattr(pipeline.place_pool, "discover", AsyncMock(return_value=([place], [])))
        monkeypatch.setattr(pipeline.place_pool, "details", AsyncMock(return_value=([place], [])))
        monkeypatch.setattr(pipeline.place_pool, "add_evidence", AsyncMock(return_value=None))
        monkeypatch.setattr(pipeline.geo, "origin_matrix", AsyncMock(return_value={("geoapify:origin", "geoapify:closed_hours"): __import__("app.schemas", fromlist=["RouteLeg"]).RouteLeg(fromPlaceId="geoapify:origin", toPlaceId="geoapify:closed_hours", mode="DRIVE", departureTime=prefs.startAt, distanceMeters=1000, durationSeconds=100, routeStatus="OK", source="geoapify_routes")}))
        monkeypatch.setattr(pipeline, "routes", DemoProvider())
        monkeypatch.setattr("app.services.pipeline.gather_group_offers", AsyncMock(return_value=([], [])))
        monkeypatch.setattr("app.services.pipeline.pair_matrix", AsyncMock(return_value={}))
        monkeypatch.setattr(pipeline.place_pool.serpapi, "photos", AsyncMock(return_value=False))
        plan = await pipeline.build_plan(prefs, dna)
        assert plan.days == []
        assert plan.feasibility == "INFEASIBLE"
    finally:
        await pipeline.close()


async def test_replan_update_preferences_preserves_locked_stops(prefs):
    pipeline = Pipeline(Settings(demo_provider=True))
    try:
        plan = await pipeline.generate(prefs)
        stop_id = plan.days[0].stops[0].place.canonicalId
        locked = await replan(ReplanRequest(plan=plan, action="lock", placeId=stop_id), pipeline)
        new_prefs = locked.preferences.model_copy(update={"dayEndHour": 19, "mustVisit": []})
        updated = await replan(ReplanRequest(plan=locked, action="update_preferences", preferences=new_prefs), pipeline)
        assert any(s.locked and s.place.canonicalId == stop_id for d in updated.days for s in d.stops)
    finally:
        await pipeline.close()


def test_vietnamese_diacritic_minimal_pairs_no_false_positives():
    from app.domain.experience import activity_kind, classify_activity_profile
    from app.domain.planner import _time_context_adjustment
    from app.schemas import Location, Place, VideoActivity
    from app.timezones import VN
    from datetime import datetime

    walk = VideoActivity(name="Dạo quanh thành phố và đường phố", startSeconds=0, endSeconds=60, features=[], tags=["explore"])
    walk_prof = classify_activity_profile(walk)
    assert walk_prof.domain != "dining"
    assert "main_meal" not in walk_prof.subtypes

    in_place = VideoActivity(name="Ăn tại chỗ", startSeconds=0, endSeconds=60, features=[], tags=["food"])
    assert activity_kind(in_place) == "restaurant"
    photo_spot = VideoActivity(name="Ghé chỗ chụp hình", startSeconds=0, endSeconds=60, features=[], tags=["explore"])
    assert activity_kind(photo_spot) != "market"

    stele = VideoActivity(name="Tham quan lâu đài và bia đá lịch sử", startSeconds=0, endSeconds=60, features=[], tags=["explore"])
    stele_prof = classify_activity_profile(stele)
    assert stele_prof.domain == "culture_heritage"
    assert "beverage_social" not in stele_prof.subtypes

    incense = VideoActivity(name="Thắp hương cầu bình an", startSeconds=0, endSeconds=60, features=[], tags=["explore"])
    incense_prof = classify_activity_profile(incense)
    assert "architecture_exploration" not in incense_prof.subtypes

    # Restaurant named "Nhà hàng Phố Núi" must not be treated as a morning breakfast shop ("phở")
    pho_nui = Place(
        canonicalId="geoapify:pho_nui", name="Nhà hàng Phố Núi", category="catering.restaurant",
        location=Location(lat=11.94, lng=108.44), tags=["food", "restaurant"], sources=[], dataStatus="live",
    )
    morning_arrival = datetime(2026, 11, 25, 8, 30, tzinfo=VN)
    assert _time_context_adjustment(pho_nui, morning_arrival, []) < 0


def test_vision_instructions_include_all_taxonomy_subcategories_and_provider_tree():
    from app.domain.experience import classify_place_profile, load_taxonomy
    from app.schemas import Location, Place
    from app.services.ai_vision import VISION_INSTRUCTIONS

    tax = load_taxonomy()
    for sub_slug in tax["subcategories"]:
        assert sub_slug in VISION_INSTRUCTIONS

    mongo_land = Place(
        canonicalId="geoapify:mongo", name="Mongo Land", category="entertainment.theme_park",
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    assert "amusement" in classify_place_profile(mongo_land).subtypes

    lululola = Place(
        canonicalId="geoapify:lululola", name="Lululola", category="tourism.attraction",
        reviewHighlights=[{"snippet": "Sân khấu nhạc sống acoustic ngắm hoàng hôn trên đồi Đà Lạt"}],
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    lulu_prof = classify_place_profile(lululola)
    assert "live_music" in lulu_prof.subtypes
    assert "sunset" in lulu_prof.time_contexts

    tran_le_xuan = Place(
        canonicalId="geoapify:tlx", name="Biệt điện Trần Lệ Xuân", category="tourism.sights.castle",
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    assert "historical_exploration" in classify_place_profile(tran_le_xuan).subtypes

    ho_xuan_huong = Place(
        canonicalId="geoapify:hxh", name="Hồ Xuân Hương", category="natural.water",
        location=Location(lat=11.9, lng=108.4), tags=["nature", "explore"], sources=[], dataStatus="live",
    )
    hxh_prof = classify_place_profile(ho_xuan_huong)
    assert "scenic_viewing" in hxh_prof.subtypes
    assert "lake_view" in hxh_prof.facets.get("view", ())

    domaine = Place(
        canonicalId="geoapify:domaine", name="Domaine de Marie", category="religion.place_of_worship",
        location=Location(lat=11.9, lng=108.4), tags=["explore"], sources=[], dataStatus="live",
    )
    assert "religious_site_visit" in classify_place_profile(domaine).subtypes


async def test_ai_place_tagger_and_disneyland_matching(monkeypatch):
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.domain.experience import classify_activity_profile, classify_place_profile, hierarchical_similarity
    from app.providers.http import ProviderHTTP
    from app.schemas import Location, Place, VideoActivity
    from app.services import place_tagger

    place_tagger._PLACE_TAG_CACHE.clear()
    disneyland = VideoActivity(
        name="Đi Disneyland",
        startSeconds=1000, endSeconds=1500,
        features=["entertainment.amusement.theme_park", "mood:wonder", "aesthetic:colorful"],
        tags=["explore", "aesthetic"],
    )
    dino_park = Place(
        canonicalId="goong:dino_dalat",
        name="Công viên Khủng Long Đà Lạt",
        category="point_of_interest",
        location=Location(lat=11.9, lng=108.4),
        tags=["explore"],
        sources=[],
        dataStatus="live",
    )
    http = ProviderHTTP(Settings(demo_provider=False, gemini_api_key="test-key", groq_api_key=""))
    try:
        mock_ai = AsyncMock(return_value='{"items":[{"id":"goong:dino_dalat","features":["entertainment.amusement.theme_park","mood:wonder","aesthetic:colorful","setting:outdoor"]}]}')
        monkeypatch.setattr(place_tagger, "request_gemini_json", mock_ai)
        await place_tagger.tag_places_with_ai([dino_park], "Đà Lạt", http)
        assert "entertainment.amusement.theme_park" in dino_park.experienceFeatures
        assert "mood:wonder" in dino_park.experienceFeatures

        # Second call uses cache without hitting AI again
        dino_park_cached = dino_park.model_copy(update={"experienceFeatures": []})
        await place_tagger.tag_places_with_ai([dino_park_cached], "Đà Lạt", http)
        assert mock_ai.await_count == 1
        assert dino_park_cached.experienceFeatures == dino_park.experienceFeatures

        score, label = hierarchical_similarity(
            classify_activity_profile(disneyland),
            classify_place_profile(dino_park),
        )
        assert score >= 8.5
        assert "entertainment.amusement" in label
    finally:
        await http.close()


async def test_planner_advances_clock_past_meal_gap_instead_of_ending_at_noon():
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    start = datetime(2026, 11, 29, 7, 0, tzinfo=VN)
    full_day = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    mk = lambda cid, name, cat, tags, lat, score, dur=45: Place(
        canonicalId=cid, name=name, category=cat, location=Location(lat=lat, lng=107.08),
        address="Vũng Tàu", tags=tags, rating=4.5, ratingCount=500, openWindows=full_day,
        visitDurationMinutes=dur, score=score, dataStatus="live", sources=[],
    )
    places = [
        mk("goong:c1", "SOHO Coffee", "catering.cafe", ["cafe"], 10.330, 80),
        mk("goong:r1", "SOHO Restaurant", "catering.restaurant", ["food", "restaurant"], 10.335, 78, dur=75),
        mk("goong:c2", "The Hill Coffee", "catering.cafe", ["cafe"], 10.340, 76),
        mk("goong:r2", "Hải Sản Gành Hào", "catering.restaurant.seafood", ["food", "restaurant", "seafood"], 10.345, 74, dur=75),
    ]
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, *(p.canonicalId for p in places)]

    def make_leg(a, b, dep):
        secs = 7200 if a == origin_id else 600
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=dep,
            distanceMeters=90000 if a == origin_id else 2500, durationSeconds=secs,
            routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="TP.HCM", region="Vũng Tàu", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=150, budgetVnd=2_000_000, travelers=2, travelMode="DRIVE",
        tripEnd="destination", useDemoVideo=False, wishes="thích biển, hải sản và cà phê ngắm hoàng hôn",
    )
    days, _, _, _ = await schedule(places, prefs, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    assert len(days) == 1
    scheduled_ids = [s.place.canonicalId for s in days[0].stops]
    assert "goong:r2" in scheduled_ids
    assert days[0].stops[-1].arriveAt.hour >= 13


async def test_must_visit_timing_schedules_exact_slot_and_conflicts_when_closed():
    from app.domain.planner import schedule
    from app.errors import PlannerError
    from app.schemas import Location, MustVisitTiming, OpenWindow, Place, Preferences, RouteLeg
    from app.services.chat import chat
    from app.schemas import ChatDraft, ChatRequest
    from app.timezones import VN

    start = datetime(2026, 11, 29, 8, 0, tzinfo=VN)
    full_day = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    early_close = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 18, 0, tzinfo=VN))]
    mk = lambda cid, name, cat, tags, lat, win: Place(
        canonicalId=cid, name=name, category=cat, location=Location(lat=lat, lng=107.08),
        address="Vũng Tàu", tags=tags, rating=4.6, ratingCount=600, openWindows=win,
        visitDurationMinutes=60, score=80, dataStatus="live", sources=[],
    )
    hill = mk("goong:hill", "Đồi Con Heo", "tourism.attraction", ["explore"], 10.33, early_close)
    cafe = mk("goong:cafe", "SOHO Coffee", "catering.cafe", ["cafe"], 10.34, full_day)
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, hill.canonicalId, cafe.canonicalId]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=dep,
            distanceMeters=2000, durationSeconds=600, routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="Vũng Tàu", region="Vũng Tàu", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=50, budgetVnd=2_000_000, travelers=2, travelMode="DRIVE",
        tripEnd="destination", useDemoVideo=False,
        mustVisit=[hill.canonicalId],
        mustVisitTimings={hill.canonicalId: MustVisitTiming(mode="exact", exactTime="16:30")},
    )
    days, _, _, _ = await schedule([hill, cafe], prefs, {hill.canonicalId}, origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    hill_stop = next(s for s in days[0].stops if s.place.canonicalId == hill.canonicalId)
    assert hill_stop.arriveAt.hour == 16 and hill_stop.arriveAt.minute == 30

    # Asking for 20:00 when hill closes at 18:00 must raise MUST_VISIT_CONFLICT
    bad_prefs = prefs.model_copy(update={
        "mustVisitTimings": {hill.canonicalId: MustVisitTiming(mode="exact", exactTime="20:00")}
    })
    with pytest.raises(PlannerError) as exc_info:
        await schedule([hill, cafe], bad_prefs, {hill.canonicalId}, origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    assert exc_info.value.code == "MUST_VISIT_CONFLICT"

    # Chatbot asks timing for unscheduled mustVisit and parses day + exact time
    draft = ChatDraft(
        origin="TP.HCM", region="Vũng Tàu", startAt=start.isoformat(), days=2,
        travelMode="DRIVE", transport={"method": "self"}, budgetVnd=3_000_000, travelers=2, mustVisit=["Đồi Con Heo"],
    )
    ask = chat(ChatRequest(message="tạo lịch", draft=draft))
    assert ask["nextField"] == "mustVisitTiming:Đồi Con Heo"
    assert ask["readyToPlan"] is False
    ans = chat(ChatRequest(message="Ngày 2 16:30", draft=ChatDraft.model_validate(ask["draft"]), field=ask["nextField"]))
    assert ans["readyToPlan"] is True
    assert ans["draft"]["mustVisitTimings"]["Đồi Con Heo"] == {"mode": "exact", "exactTime": "16:30", "day": 2}


async def test_locked_evening_stop_does_not_delay_morning_departure():
    from app.domain.planner import schedule
    from app.schemas import Location, MustVisitTiming, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    start = datetime(2026, 11, 29, 7, 0, tzinfo=VN)
    full_day = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    night_only = [OpenWindow(start=datetime(2026, 11, 29, 17, 30, tzinfo=VN), end=datetime(2026, 11, 29, 23, 0, tzinfo=VN))]
    mk = lambda cid, name, cat, tags, lat, win, slot=None: Place(
        canonicalId=cid, name=name, category=cat, location=Location(lat=lat, lng=107.08),
        address="Vũng Tàu", tags=tags, rating=4.6, ratingCount=800, openWindows=win,
        visitDurationMinutes=60, score=82, preferredTimeSlot=slot, dataStatus="live", sources=[],
    )
    oc_dem = mk("goong:oc_dem", "Ốc Đêm", "catering.restaurant.seafood", ["food", "restaurant", "seafood"], 10.33, night_only, slot="night")
    beach = mk("goong:beach", "Bãi Sau Vũng Tàu", "beach", ["sea", "beach", "nature"], 10.34, full_day)
    cafe = mk("goong:cafe", "SOHO Coffee", "catering.cafe", ["cafe"], 10.35, full_day)
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, oc_dem.canonicalId, beach.canonicalId, cafe.canonicalId]

    def make_leg(a, b, dep):
        secs = 7200 if a == origin_id else 600
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=dep,
            distanceMeters=95000 if a == origin_id else 2500, durationSeconds=secs,
            routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="TP.HCM", region="Vũng Tàu", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=150, budgetVnd=2_000_000, travelers=2, travelMode="DRIVE",
        tripEnd="destination", useDemoVideo=False,
        mustVisit=[oc_dem.canonicalId],
        mustVisitTimings={oc_dem.canonicalId: MustVisitTiming(mode="evening")},
    )
    days, _, _, _ = await schedule([oc_dem, beach, cafe], prefs, {oc_dem.canonicalId}, origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    stops = days[0].stops
    # First stop must depart around 07:00 and arrive in the morning (~09:05), NOT skip to 18:00!
    assert stops[0].place.canonicalId != oc_dem.canonicalId
    assert stops[0].arriveAt.hour < 11
    oc_stop = next(s for s in stops if s.place.canonicalId == oc_dem.canonicalId)
    assert oc_stop.arriveAt.hour >= 17


async def test_planner_does_not_skip_lunch_for_late_opening_sunset_bar():
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    start = datetime(2026, 11, 29, 8, 15, tzinfo=VN)
    morning_open = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    bar_open = [OpenWindow(start=datetime(2026, 11, 29, 16, 20, tzinfo=VN), end=datetime(2026, 11, 29, 23, 0, tzinfo=VN))]
    mk = lambda cid, name, cat, tags, lat, win, dur=45, score=80, role=None: Place(
        canonicalId=cid, name=name, category=cat, location=Location(lat=lat, lng=108.44),
        address="Đà Lạt", tags=tags, rating=4.6, ratingCount=900, openWindows=win,
        visitDurationMinutes=dur, score=score, mealRole=role, dataStatus="live", sources=[],
    )
    breakfast = mk("goong:pho", "Phở Na", "catering.restaurant", ["food", "restaurant"], 11.94, morning_open, dur=60, score=85, role="breakfast")
    cafe = mk("goong:cafe", "Tiệm cà phê Cheo veooo", "catering.cafe", ["cafe"], 11.95, morning_open, dur=45, score=82)
    lunch = mk("goong:lunch", "Cơm Niêu Đà Lạt", "catering.restaurant", ["food", "restaurant"], 11.96, morning_open, dur=60, score=80, role="lunch")
    bar = mk("goong:bar", "420 Sunset cocktail bar DaLat", "catering.bar", ["bar", "nightlife"], 11.97, bar_open, dur=45, score=88)
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, breakfast.canonicalId, cafe.canonicalId, lunch.canonicalId, bar.canonicalId]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=dep,
            distanceMeters=2500, durationSeconds=600, routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=50, budgetVnd=2_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", useDemoVideo=False,
    )
    days, _, _, _ = await schedule([breakfast, cafe, lunch, bar], prefs, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    ids_order = [s.place.canonicalId for s in days[0].stops]
    assert lunch.canonicalId in ids_order
    assert bar.canonicalId in ids_order
    assert ids_order.index(lunch.canonicalId) < ids_order.index(bar.canonicalId)
    lunch_stop = next(s for s in days[0].stops if s.place.canonicalId == lunch.canonicalId)
    assert 11 <= lunch_stop.arriveAt.hour <= 13


async def test_long_wait_before_late_venue_shifts_leg_departure_for_rest_gap():
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    start = datetime(2026, 11, 29, 9, 30, tzinfo=VN)
    cafe_open = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    bar_open = [OpenWindow(start=datetime(2026, 11, 29, 16, 20, tzinfo=VN), end=datetime(2026, 11, 29, 23, 0, tzinfo=VN))]
    cafe = Place(
        canonicalId="goong:cafe", name="Tiệm cà phê Cheo veooo", category="catering.cafe",
        location=Location(lat=11.95, lng=108.44), address="Đà Lạt", tags=["cafe"],
        rating=4.6, ratingCount=900, openWindows=cafe_open, visitDurationMinutes=45,
        score=82, dataStatus="live", sources=[],
    )
    bar = Place(
        canonicalId="goong:bar", name="420 Sunset cocktail bar DaLat", category="catering.bar",
        location=Location(lat=11.97, lng=108.44), address="Đà Lạt", tags=["bar", "nightlife"],
        rating=4.6, ratingCount=524, openWindows=bar_open, visitDurationMinutes=45,
        score=88, dataStatus="live", sources=[],
    )
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, cafe.canonicalId, bar.canonicalId]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=dep,
            distanceMeters=8400, durationSeconds=1500, routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=50, budgetVnd=2_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", useDemoVideo=False,
    )
    days, _, _, _ = await schedule([cafe, bar], prefs, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    stops = days[0].stops
    assert [s.place.canonicalId for s in stops] == [cafe.canonicalId, bar.canonicalId]
    gap_minutes = (stops[1].leg.departureTime - stops[0].departAt).total_seconds() / 60
    assert gap_minutes >= 120
    assert stops[1].leg.departureTime.hour == 15 and stops[1].leg.departureTime.minute == 50


def test_chat_extracts_named_landmarks_timings_and_surgical_replace_command():
    from app.schemas import ChatDraft, ChatRequest
    from app.services.chat import chat

    res = chat(ChatRequest(
        message="đi Cần Thơ 2 ngày từ TP.HCM bằng ô tô, đi tới 22h, 3 triệu, 2 người, thích chợ nổi Cái Răng, miệt vườn trái cây và bến Ninh Kiều buổi tối",
        draft=ChatDraft(),
    ))
    assert "chợ nổi Cái Răng" in res["draft"]["mustVisit"]
    assert "bến Ninh Kiều" in res["draft"]["mustVisit"]
    assert "miệt vườn trái cây" not in res["draft"]["mustVisit"]
    assert res["draft"]["mustVisitTimings"]["bến Ninh Kiều"]["mode"] == "evening"

    rep = chat(ChatRequest(
        message="thay nhà gỗ cafe thành chợ nổi cái răng",
        draft=ChatDraft.model_validate(res["draft"]),
        hasPlan=True,
    ))
    assert rep["replanAction"] == {
        "action": "replace",
        "placeId": "nhà gỗ cafe",
        "replacementQuery": "chợ nổi cái răng",
    }


async def test_replan_chat_replace_by_partial_name_preserves_other_stops(prefs):
    from app.config import Settings
    from app.domain.replan import replan
    from app.schemas import ReplanRequest
    from app.services.pipeline import Pipeline

    pipeline = Pipeline(Settings(demo_provider=True))
    try:
        plan = await pipeline.generate(prefs)
        stops = [s for d in plan.days for s in d.stops]
        assert len(stops) >= 2
        target = stops[0]
        kept_ids = {s.place.canonicalId for s in stops[1:]}
        other_candidate = next(p for p in plan.candidates if p.canonicalId not in {s.place.canonicalId for s in stops})
        partial_target = target.place.name.split()[0]
        updated = await replan(
            ReplanRequest(
                plan=plan,
                action="replace",
                placeId=partial_target,
                replacementQuery=other_candidate.name,
            ),
            pipeline,
        )
        new_ids = {s.place.canonicalId for d in updated.days for s in d.stops}
        assert target.place.canonicalId not in new_ids
        assert other_candidate.canonicalId in new_ids
        assert kept_ids.issubset(new_ids)
    finally:
        await pipeline.close()


async def test_non_urgent_must_visit_does_not_jump_ahead_of_morning_stop():
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    start = datetime(2026, 11, 29, 7, 30, tzinfo=VN)
    full_day = [OpenWindow(start=datetime(2026, 11, 29, 7, 0, tzinfo=VN), end=datetime(2026, 11, 29, 22, 0, tzinfo=VN))]
    breakfast = Place(
        canonicalId="goong:breakfast", name="Phở Sáng", category="catering.restaurant",
        location=Location(lat=10.03, lng=105.78), address="Cần Thơ", tags=["food", "restaurant"],
        rating=4.7, ratingCount=800, openWindows=full_day, visitDurationMinutes=45,
        score=82, mealRole="breakfast", dataStatus="live", sources=[],
    )
    sunset_spot = Place(
        canonicalId="goong:sunset", name="Đồi Ngắm Hoàng Hôn", category="tourism.sights",
        location=Location(lat=10.04, lng=105.79), address="Cần Thơ", tags=["scenic", "sunset"],
        rating=4.6, ratingCount=600, openWindows=full_day, visitDurationMinutes=60,
        score=80, preferredTimeSlot="sunset", dataStatus="live", sources=[],
    )
    cafe = Place(
        canonicalId="goong:cafe", name="Cà Phê Vườn", category="catering.cafe",
        location=Location(lat=10.035, lng=105.785), address="Cần Thơ", tags=["cafe"],
        rating=4.5, ratingCount=500, openWindows=full_day, visitDurationMinutes=45,
        score=78, dataStatus="live", sources=[],
    )
    origin_id, dest_id = "goong:origin", "goong:dest"
    ids = [origin_id, dest_id, breakfast.canonicalId, sunset_spot.canonicalId, cafe.canonicalId]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=dep,
            distanceMeters=2000, durationSeconds=600, routeStatus="OK", source="goong_routes",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="Cần Thơ", region="Cần Thơ", days=1, startAt=start, dayEndHour=22,
        maxOneWayKm=50, budgetVnd=2_000_000, travelers=2, travelMode="DRIVE",
        tripEnd="destination", useDemoVideo=False, mustVisit=[sunset_spot.canonicalId],
    )
    days, _, _, _ = await schedule([breakfast, sunset_spot, cafe], prefs, {sunset_spot.canonicalId}, origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    order = [s.place.canonicalId for s in days[0].stops]
    # Sunset must-visit (open all day) must NOT jump to stop #1 ahead of 07:30 breakfast!
    assert order[0] == breakfast.canonicalId
    assert sunset_spot.canonicalId in order


async def test_chat_llm_parses_natural_phrasing_into_surgical_replan_action(monkeypatch):
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.schemas import ChatDraft, ChatRequest
    from app.services import chat_llm

    mock_llm = AsyncMock(return_value={
        "inScope": True,
        "draftPatch": {},
        "replanAction": {
            "action": "replace",
            "placeId": "Nhà Gỗ Cafe - Wood House Coffee Cần Thơ",
            "replacementQuery": "Chợ nổi Cái Răng",
        },
        "reply": "Mình sẽ đổi Nhà Gỗ Cafe sang Chợ nổi Cái Răng và giữ nguyên các điểm còn lại.",
        "suggestions": [],
    })
    monkeypatch.setattr(chat_llm, "_call_chat_llm", mock_llm)
    res = await chat_llm.chat_with_llm(
        ChatRequest(
            message="Nhà Gỗ Cafe bỏ thế vào chợ nổi Cái Răng đi",
            draft=ChatDraft(origin="TP.HCM", region="Cần Thơ", days=2, travelers=2, budgetVnd=3_000_000, travelMode="DRIVE"),
            hasPlan=True,
            planSummary="TP.HCM -> Cần Thơ, 2 ngày, điểm: Nhà Gỗ Cafe - Wood House Coffee Cần Thơ, NHÀ HÀNG SÔNG HẬU",
        ),
        Settings(demo_provider=False, chat_provider="gemini", gemini_api_key="test-key"),
    )
    assert mock_llm.await_count == 1
    assert res["replanAction"] == {
        "action": "replace",
        "placeId": "Nhà Gỗ Cafe - Wood House Coffee Cần Thơ",
        "replacementQuery": "Chợ nổi Cái Răng",
    }


def test_must_visit_respects_vietnamese_diacritics_pho_co_vs_pho_co():
    from app.errors import PlannerError
    from app.schemas import Location, Place
    from app.services.place_pool import resolve_locked

    pho_shop = Place(
        canonicalId="goong:pho_shop", name="Phở Cổ Hà Nội", category="catering.restaurant",
        location=Location(lat=21.03, lng=105.85), address="Hà Nội", tags=["food"], sources=[], dataStatus="live",
    )
    old_quarter = Place(
        canonicalId="goong:old_quarter", name="Phố Cổ Hà Nội", category="tourism.sights",
        location=Location(lat=21.034, lng=105.852), address="Hoàn Kiếm, Hà Nội", tags=["explore"], sources=[], dataStatus="live",
    )
    # "phố cổ" with diacritics MUST match "Phố Cổ Hà Nội", NEVER "Phở Cổ Hà Nội"
    assert resolve_locked(["phố cổ"], [pho_shop, old_quarter], region="Hà Nội") == {"goong:old_quarter"}
    with pytest.raises(PlannerError) as exc:
        resolve_locked(["phố cổ"], [pho_shop], region="Hà Nội")
    assert exc.value.code == "UNRESOLVED_MUST_VISIT"


def test_chat_does_not_put_trip_description_sentence_into_must_visit():
    from app.schemas import ChatDraft, ChatRequest
    from app.services.chat import chat

    res = chat(ChatRequest(
        message="Tôi muốn đi Huế xuất phát từ HCM trong 2 ngày với 6 triệu cho 2 người. Tôi muốn đi Đại Nội Huế",
        draft=ChatDraft(),
    ))
    assert res["draft"]["mustVisit"] == ["Đại Nội Huế"]


async def test_ai_matching_batches_more_than_20_places_in_parallel(monkeypatch):
    import json
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.providers.http import ProviderHTTP
    from app.schemas import ExperienceDNA, Location, Place, Preferences
    from app.services import ai_matching
    from app.timezones import VN

    places = [
        Place(
            canonicalId=f"goong:p{i}", name=f"Quán Phú Quốc #{i}", category="catering.restaurant",
            location=Location(lat=10.2 + i * 0.001, lng=103.96), address="Phú Quốc",
            tags=["food", "restaurant"], rating=4.5, ratingCount=200, score=50.0, sources=[], dataStatus="live",
        )
        for i in range(25)
    ]
    dna = ExperienceDNA(scenes=["biển"], mood=["chill"], activityTags=["food"], aestheticTags=["sea"], unknowns=[], confidence=0.9)
    prefs = Preferences(
        origin="Phú Quốc", region="Phú Quốc", days=3, startAt=datetime(2026, 11, 30, 7, 0, tzinfo=VN),
        dayEndHour=22, maxOneWayKm=100, budgetVnd=5_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", useDemoVideo=False,
    )

    async def fake_groq(parts, http, schema, instructions, **kwargs):
        text = parts[0]["text"]
        items = []
        for p in places:
            if p.canonicalId in text:
                items.append({
                    "id": p.canonicalId, "vibeScore": 80, "dietaryOk": True, "accessibilityOk": True,
                    "preferredTimeSlot": "lunch", "activityWeight": 1, "visitDurationMinutes": 60,
                    "venueKind": "restaurant", "mealRole": "lunch", "touristRelevant": True, "reason": "Hợp gu",
                })
        return json.dumps({"items": items})

    mock_groq = AsyncMock(side_effect=fake_groq)
    monkeypatch.setattr(ai_matching, "request_groq_json", mock_groq)
    http = ProviderHTTP(Settings(demo_provider=False, groq_api_key="test-key", gemini_api_key=""))
    try:
        matched = await ai_matching.semantic_match_places(places, dna, prefs, http, locked=set())
        # 25 places -> 2 parallel chunks (20 + 5), all 25 receive AI match reason
        assert mock_groq.await_count == 2
        assert len(matched) == 25
        assert all(p.aiMatchReason == "Hợp gu" for p in matched)
    finally:
        await http.close()


def test_serper_query_builder_handles_bar_chill_bida_dedups_cafe_and_overflow_warning():
    from app.providers.serper_places import SerperPlaces
    from app.schemas import ExperienceDNA, Preferences
    from app.timezones import VN

    serper = SerperPlaces(http=None)  # type: ignore[arg-type]
    dna = ExperienceDNA(scenes=["đồi thông"], mood=["chill"], activityTags=["cafe", "food", "nature"], aestheticTags=[], unknowns=[], confidence=0.9)

    # Case 1: 3-day Đà Lạt with cafe săn mây + bar chill -> includes bar, no duplicate cafe, ceiling <= 8
    prefs_dl = Preferences(
        origin="TP.HCM", region="Đà Lạt", days=3, startAt=datetime(2026, 11, 30, 7, 0, tzinfo=VN),
        dayEndHour=24, maxOneWayKm=400, budgetVnd=3_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", wishes="thích cà phê săn mây và bar chill đêm muộn", useDemoVideo=False,
    )
    q_dl = serper._build_discover_queries(dna, ["cafe", "food", "nature"], prefs_dl, query_limit=5)
    assert any("cocktail bar" in q.lower() for q in q_dl)
    assert sum(1 for q in q_dl if "cà phê" in q.lower() or "cafe" in q.lower()) <= 1
    assert any("quán ăn" in q.lower() or "hải sản" in q.lower() for q in q_dl)
    assert len(q_dl) <= 8
    assert serper.overflow_warning is None

    # Case 2: 2-day trip with 4 explicit activities -> all 4 + mandatory food within ceiling 7
    prefs_4 = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=2, startAt=datetime(2026, 11, 30, 7, 0, tzinfo=VN),
        dayEndHour=22, maxOneWayKm=50, budgetVnd=3_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", wishes="muốn leo núi, công viên, đánh bida và vườn hoa", useDemoVideo=False,
    )
    q_4 = serper._build_discover_queries(dna, ["food"], prefs_4, query_limit=5)
    joined_4 = " | ".join(q_4).lower()
    assert "bida" in joined_4 and "leo núi" in joined_4 and "vườn hoa" in joined_4 and "công viên" in joined_4
    assert "quán ăn" in joined_4
    assert len(q_4) <= 7
    assert serper.overflow_warning is None

    # Case 3: 2-day trip with 7 explicit activities -> respects ceiling 7, keeps food, emits overflow warning
    prefs_many = prefs_4.model_copy(
        update={"wishes": "muốn leo núi, công viên, đánh bida, vườn hoa, karaoke, zipline, spa massage"}
    )
    q_many = serper._build_discover_queries(dna, ["food"], prefs_many, query_limit=5)
    assert len(q_many) <= 7
    assert any("quán ăn" in q.lower() for q in q_many)
    assert serper.overflow_warning is not None and "giảm bớt" in serper.overflow_warning


@pytest.mark.asyncio
async def test_planner_blocks_bbq_before_11am_boosts_sightseeing_and_schedules_late_bar():
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    origin_id = "origin:dl"
    dest_id = "dest:dl"
    start = datetime(2026, 11, 30, 8, 0, tzinfo=VN)
    all_day = [OpenWindow(start=datetime(2026, 11, 30, 7, 0, tzinfo=VN), end=datetime(2026, 11, 30, 23, 30, tzinfo=VN))]
    bar_open = [OpenWindow(start=datetime(2026, 11, 30, 18, 0, tzinfo=VN), end=datetime(2026, 11, 30, 23, 59, tzinfo=VN))]

    def mk(pid, name, cat, tags, lat, wins, *, dur=75, score=80.0, role=None, slot="any"):
        return Place(
            canonicalId=pid, name=name, category=cat, location=Location(lat=lat, lng=108.44),
            address="Đà Lạt", tags=tags, rating=4.6, ratingCount=300, openWindows=wins,
            visitDurationMinutes=dur, score=score, mealRole=role, preferredTimeSlot=slot,
            dataStatus="live", sources=[],
        )

    bbq = mk("g:bbq", "Tiệm Nướng Trên Mây", "catering.restaurant", ["food", "restaurant"], 11.94, all_day, score=92, role="all_meals")
    lunch2 = mk("g:lunch2", "Quán Cơm Linh", "catering.restaurant", ["food", "restaurant"], 11.945, all_day, score=88, role="lunch")
    dinner = mk("g:dinner", "Lẩu Gà Lá É Tao Ngộ", "catering.restaurant", ["food", "restaurant"], 11.95, all_day, score=86, role="dinner")
    cafe1 = mk("g:cafe1", "Cà Phê Túi Mơ To", "catering.cafe", ["cafe"], 11.955, all_day, dur=60, score=89)
    farm = mk("g:farm", "Nông Trại Cún Puppy Farm", "tourism.attraction", ["nature", "attraction"], 11.96, all_day, dur=90, score=76)
    bar = mk("g:bar", "Léon Cocktail Bar Chill", "catering.bar", ["bar", "nightlife"], 11.965, bar_open, dur=90, score=85, role="none", slot="night")

    places = [bbq, lunch2, dinner, cafe1, farm, bar]
    ids = [origin_id, dest_id, *(p.canonicalId for p in places)]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=dep,
            distanceMeters=3000, durationSeconds=600, routeStatus="OK", source="test",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    prefs = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=24,
        maxOneWayKm=50, budgetVnd=3_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", wishes="thích cà phê săn mây và bar chill đêm muộn", useDemoVideo=False,
    )
    days, _, _, _ = await schedule(places, prefs, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    stops = days[0].stops
    by_id = {s.place.canonicalId: s for s in stops}
    # BBQ must not be scheduled before 11:00
    if "g:bbq" in by_id:
        assert by_id["g:bbq"].arriveAt.hour >= 11
    # Sightseeing farm must be included despite lower raw score than cafes/restaurants
    assert "g:farm" in by_id
    # No 2 meals in 10:30-14:30
    lunch_meals = [
        s for s in stops
        if s.place.canonicalId in {"g:bbq", "g:lunch2", "g:dinner"}
        and 10.5 <= (s.arriveAt.hour + s.arriveAt.minute / 60.0) <= 14.5
    ]
    assert len(lunch_meals) <= 1
    # Late-night bar must be scheduled when dayEndHour=24
    assert "g:bar" in by_id and by_id["g:bar"].arriveAt.hour >= 18


@pytest.mark.asyncio
async def test_planner_blocks_back_to_back_hills_and_bars_and_daytime_bar():
    from app.domain.experience import venue_kind
    from app.domain.planner import schedule
    from app.schemas import Location, OpenWindow, Place, Preferences, RouteLeg
    from app.timezones import VN

    origin_id, dest_id = "origin:dl", "dest:dl"
    start = datetime(2026, 12, 1, 8, 0, tzinfo=VN)
    all_day = [OpenWindow(start=datetime(2026, 12, 1, 7, 0, tzinfo=VN), end=datetime(2026, 12, 1, 23, 30, tzinfo=VN))]

    def mk(pid, name, cat, tags, lat, score=85.0):
        return Place(
            canonicalId=pid, name=name, category=cat, location=Location(lat=lat, lng=108.44),
            address="Đà Lạt", tags=tags, rating=4.7, ratingCount=400, openWindows=all_day,
            visitDurationMinutes=90, score=score, dataStatus="live", sources=[],
        )

    hill1 = mk("g:h1", "Đồi Thiên Phúc Đức", "tourism.attraction", ["nature"], 11.94, score=90)
    hill2 = mk("g:h2", "Đồi Đa Phú", "tourism.attraction", ["nature"], 11.945, score=89)
    # Bars misclassified as tourism.attraction by Serper must still be recognized as nightlife
    bar1 = mk("g:b1", "DEEM (ĐÊM) Cocktail Bar Đà Lạt", "tourism.attraction", [], 11.95, score=95)
    bar2 = mk("g:b2", "444 - Cocktail Lovers", "tourism.attraction", [], 11.955, score=94)
    dinner = mk("g:d1", "Tiệm Nướng Thương Thương", "catering.restaurant", ["food", "restaurant"], 11.96, score=86)

    assert venue_kind(bar1) == "nightlife"
    assert venue_kind(bar2) == "nightlife"

    places = [hill1, hill2, bar1, bar2, dinner]
    ids = [origin_id, dest_id, *(p.canonicalId for p in places)]

    def make_leg(a, b, dep):
        return RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=dep,
            distanceMeters=2500, durationSeconds=600, routeStatus="OK", source="test",
        )

    matrix = {(a, b): make_leg(a, b, start) for a in ids for b in ids if a != b}

    class FakeRoutes:
        async def quote(self, a, b, mode, dep):
            return make_leg(a, b, dep)

    # 1. Full day until 24:00 -> at most 1 hill, at most 1 cocktail bar, and bar must be >= 18:00
    prefs_late = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=24,
        maxOneWayKm=50, budgetVnd=3_000_000, travelers=2, travelMode="TWO_WHEELER",
        tripEnd="destination", wishes="thích săn mây và bar chill đêm muộn", useDemoVideo=False,
    )
    days_late, _, _, _ = await schedule(places, prefs_late, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    stops_late = days_late[0].stops
    hills_scheduled = [s for s in stops_late if s.place.canonicalId in {"g:h1", "g:h2"}]
    bars_scheduled = [s for s in stops_late if s.place.canonicalId in {"g:b1", "g:b2"}]
    assert len(hills_scheduled) <= 1
    assert len(bars_scheduled) == 1
    assert bars_scheduled[0].arriveAt.hour >= 18

    # 2. Daytime-only trip (08:00 - 17:00) -> NO cocktail bar scheduled during daytime!
    prefs_day = prefs_late.model_copy(update={"dayEndHour": 17, "wishes": "tham quan ngắm cảnh"})
    days_day, _, _, _ = await schedule(places, prefs_day, set(), origin_id, FakeRoutes(), matrix, destination_id=dest_id)
    bars_day = [s for s in days_day[0].stops if s.place.canonicalId in {"g:b1", "g:b2"}]
    assert len(bars_day) == 0
