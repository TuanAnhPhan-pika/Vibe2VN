from datetime import datetime, timedelta
import pytest
from app.domain.geo_filter import filter_by_road
from app.domain.planner import covering_slot, schedule
from app.domain.replan import replan
from app.errors import PlannerError
from app.providers.demo import DemoProvider, demo_dna
from app.providers.google_places import VN, opening_windows
from app.providers.google_routes import parse_matrix
from app.schemas import OpenWindow, Preferences, ReplanRequest
from app.config import Settings
from app.services.pipeline import Pipeline


@pytest.fixture
def prefs():
    return Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 23, 7, tzinfo=VN), useDemoVideo=True)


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
    assert any('NO_ROUTE' in w for w in warnings)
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
    pipeline = Pipeline(Settings(demo_provider=False, google_maps_api_key="", openai_api_key=""))
    try:
        with pytest.raises(PlannerError, match="GOOGLE_MAPS_API_KEY"):
            await pipeline.generate(prefs, dna=demo_dna())
    finally:
        await pipeline.close()
