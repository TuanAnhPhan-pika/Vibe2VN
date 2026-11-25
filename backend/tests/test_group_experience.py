import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

from app.domain.group_matching import match_package
from app.domain.day_order import improve_day_order
from app.domain.matcher import rank
from app.providers.demo import demo_dna
from app.providers.place_evidence import apply_rating, site_evidence
from app.schemas import ExperienceGroup, Location, OpenWindow, Place, PlanStop, Preferences, RouteLeg, VideoActivity
from app.services import experience_grouping
from app.services.group_offers import open_from_schedule


def example(unclear=False):
    dna = demo_dna()
    dna.activities = [
        VideoActivity(name=name, startSeconds=begin, endSeconds=begin + 12, features=[], tags=["food"])
        for begin, name in [(0, "Chèo thuyền kayak"), (35, "Câu cá"), (75, "Ăn cá sống ngay trên thuyền")]
    ]
    group = ExperienceGroup(title="Chuyến chèo thuyền", scope="same_service", activityIndices=[0, 1, 2],
                            requiredIndices=[0, 1, 2], status="unclear" if unclear else "confirmed",
                            context="Trên cùng thuyền ra biển", evidence="Thấy hoạt động trên thuyền.")
    dna.groups = [group]
    return dna, group


def place_at(lat=10.35):
    return Place(canonicalId="geoapify:example", name="Quán Cá", category="catering.restaurant",
                 address="25 Trần Phú, Vũng Tàu", location=Location(lat=lat, lng=107.07),
                 tags=["food", "restaurant", "seafood"], sources=[], dataStatus="live")


def prefs():
    return Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime.fromisoformat("2026-11-24T07:00:00+07:00"))


def test_boat_group_rejects_a_raw_fish_meal_on_shore():
    dna, group = example()
    package = {"inclusions": [{"otherDescription": "Kayaking and fishing. Raw fish lunch in a restaurant on shore."}]}
    assert match_package(package, group, dna)[:2] == ([0, 1], False)
    package["inclusions"].append({"otherDescription": "Raw fish served onboard."})
    assert match_package(package, group, dna)[:2] == ([0, 1, 2], True)
    group.status = "unclear"
    assert match_package(package, group, dna)[1] is False
    assert rank([place_at()], dna, prefs(), [])[0].activityMatches == []


async def test_third_scene_requested_when_two_windows_do_not_resolve(monkeypatch):
    dna, group = example(unclear=True)
    observation = AsyncMock(return_value="Có một phần mạn thuyền trong hình.")
    verdicts = AsyncMock(side_effect=[
        '{"verdict":"unclear","evidence":"Thiếu cảnh chuyển."}',
        '{"verdict":"confirmed","evidence":"Cảnh giữa cho thấy cả nhóm vẫn trên cùng thuyền."}',
    ])
    monkeypatch.setattr(experience_grouping, "observe", observation)
    monkeypatch.setattr(experience_grouping, "request_gemini_json", verdicts)
    revised = await experience_grouping.verify_group(group, dna, None, 100, None)
    assert observation.await_count == 3
    assert verdicts.await_count == 2
    assert revised.status == "confirmed"


def test_official_facts_only_apply_to_matched_branch_and_keep_menu_prices_separate():
    restaurant = {
        "@type": "Restaurant", "name": "Quán Cá", "geo": {"latitude": 10.35, "longitude": 107.07},
        "priceRange": "80.000 - 150.000 đ / người", "aggregateRating": {"ratingValue": "4.5", "reviewCount": "30"},
        "hasMenu": {"hasMenuItem": {"@type": "MenuItem", "offers": {"priceCurrency": "VND", "price": "95000"}}},
    }
    html = f'<script type="application/ld+json">{json.dumps(restaurant)}</script>'
    assert site_evidence(html, place_at(11)) is None
    place = place_at()
    price, menu, rating = site_evidence(html, place)
    assert price == (80_000, 150_000) and menu == (95_000, 95_000)
    assert apply_rating(place, rating) and (place.rating, place.ratingCount) == (4.5, 30)
    restaurant["priceRange"] = "$$"
    assert site_evidence(f'<script type="application/ld+json">{json.dumps(restaurant)}</script>', place)[0] is None


def test_package_start_time_uses_provider_calendar():
    day = "2026-11-24"
    schedule = {"bookableItems": [{"productOptionCode": "TG1", "seasons": [{
        "startDate": day, "pricingRecords": [{"daysOfWeek": ["TUESDAY"], "timedEntries": [
            {"startTime": "09:30"}, {"startTime": "10:30", "unavailableDates": [{"date": day}]},
        ]}],
    }]}]}
    window, = open_from_schedule(schedule, "TG1", 120, prefs())
    assert (window.start.hour, window.end.hour, window.end.minute) == (9, 11, 30)


async def test_reordering_moves_complete_stops_into_the_wait_and_rechecks_routes():
    preferences = prefs()
    start = preferences.startAt
    close = start.replace(hour=20)
    late = place_at().model_copy(update={"canonicalId": "late", "name": "Điểm mở lúc 10h"})
    early = place_at().model_copy(update={"canonicalId": "early", "name": "Điểm mở sớm"})
    late.openWindows = [OpenWindow(start=start.replace(hour=10), end=close)]
    early.openWindows = [OpenWindow(start=start, end=close)]
    ids = ["origin", "late", "early"]
    matrix = {(a, b): RouteLeg(fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=start,
                               distanceMeters=1000, durationSeconds=300, routeStatus="OK", source="test")
              for a in ids for b in ids if a != b}
    late_stop = PlanStop(place=late, arriveAt=start.replace(hour=10), departAt=start.replace(hour=11),
                         visitDurationMinutes=60, openAtArrival=True, openForFullVisit=True, locked=False,
                         leg=matrix["origin", "late"])
    early_stop = PlanStop(place=early, arriveAt=late_stop.departAt + timedelta(minutes=10),
                          departAt=late_stop.departAt + timedelta(minutes=70), visitDurationMinutes=60,
                          openAtArrival=True, openForFullVisit=True, locked=False, leg=matrix["late", "early"])
    routes = AsyncMock()
    routes.quote.side_effect = lambda a, b, mode, departure: matrix[a, b].model_copy(update={"departureTime": departure})
    ordered, returning, change = await improve_day_order(
        [late_stop, early_stop], matrix["early", "origin"], start, close, "origin", preferences, routes, matrix,
    )
    assert [stop.place.canonicalId for stop in ordered] == ["early", "late"]
    assert returning.fromPlaceId == "late" and change and routes.quote.await_count == 4
