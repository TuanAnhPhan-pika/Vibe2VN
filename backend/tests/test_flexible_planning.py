from datetime import datetime, timedelta

from app.config import Settings
from app.domain.planner import schedule
from app.providers.demo import DemoProvider
from app.providers.http import ProviderHTTP
from app.schemas import ChatDraft, ChatRequest, Location, OpenWindow, Place, Preferences, RouteLeg, RouteMatrix, Source
from app.services.chat import chat
from app.services.video_understanding import understand_video
from app.timezones import VN


async def test_late_night_day_end_hour_and_no_five_stop_cap():
    start = datetime(2026, 11, 26, 7, 30, tzinfo=VN)
    prefs = Preferences(
        origin="Đà Lạt", region="Đà Lạt", days=1, startAt=start, dayEndHour=25,
        travelMode="TWO_WHEELER", maxOneWayKm=40, budgetVnd=5_000_000, travelers=2,
        tripEnd="origin", vibeMode="balanced",
    )
    day_date = start.date()
    win_day = [OpenWindow(start=datetime.combine(day_date, datetime.min.time(), VN) + timedelta(hours=7),
                          end=datetime.combine(day_date, datetime.min.time(), VN) + timedelta(hours=25))]
    win_night = [OpenWindow(start=datetime.combine(day_date, datetime.min.time(), VN) + timedelta(hours=21),
                            end=datetime.combine(day_date, datetime.min.time(), VN) + timedelta(hours=25))]
    places = [
        Place(
            canonicalId=f"goong:p{i}",
            name=f"Điểm {i}" if i < 6 else "Acoustic Night Bar",
            category="tourism.attraction" if i < 6 else "catering.bar",
            location=Location(lat=11.94 + i * 0.002, lng=108.44 + i * 0.002),
            tags=["explore"] if i < 6 else ["music", "explore"],
            openWindows=win_day if i < 6 else win_night,
            openingHoursQuality="REGULAR_ONLY",
            visitDurationMinutes=60,
            score=80.0 - i,
            experienceFeatures=["nature_sightseeing.scenic_viewing"] if i < 6 else ["dining.beverage_social", "time_context:night"],
            sources=[Source(provider="goong_places", status="live", fetchedAt=start)],
            dataStatus="live",
        )
        for i in range(7)
    ]
    ids = ["goong:origin", *[p.canonicalId for p in places]]
    matrix = {
        (a, b): RouteLeg(
            fromPlaceId=a, toPlaceId=b, mode="TWO_WHEELER", departureTime=start,
            distanceMeters=1500, durationSeconds=300, routeStatus="OK", source="goong_routes",
        )
        for a in ids for b in ids if a != b
    }
    class FakeRoutes:
        async def quote(self, origin_id, target_id, mode, departure):
            return RouteLeg(
                fromPlaceId=origin_id, toPlaceId=target_id, mode=mode, departureTime=departure,
                distanceMeters=1500, durationSeconds=300, routeStatus="OK", source="goong_routes",
            )

    days, _, _, _ = await schedule(places, prefs, set(), "goong:origin", FakeRoutes(), matrix)
    assert len(days) == 1
    assert len(days[0].stops) >= 6
    assert any(s.arriveAt.hour >= 21 or s.arriveAt.hour < 2 for s in days[0].stops)


async def test_chat_only_planning_without_video():
    http = ProviderHTTP(Settings(demo_provider=False, groq_api_key="", gemini_api_key=""))
    try:
        dna, src = await understand_video(
            None, http, video_url=None, use_demo=False,
            wishes="Thích cà phê yên tĩnh, ăn đặc sản và đi bar chill đêm muộn",
            region="Đà Lạt", day_end_hour=24,
        )
        assert src.kind == "wishes"
        assert len(dna.activities) >= 3
    finally:
        await http.close()


def test_chat_multi_field_and_late_night_replan():
    res = chat(ChatRequest(
        message="đi Đà Lạt 2 ngày từ TP.HCM bằng xe máy, đi tới 12h đêm, 3 triệu, 2 người, thích bar chill và ăn đêm",
        draft=ChatDraft(),
        field="origin",
        hasPlan=False,
    ))
    assert res["draft"]["origin"] == "TP.HCM"
    assert res["draft"]["region"] == "Đà Lạt"
    assert res["draft"]["days"] == 2
    assert res["draft"]["travelers"] == 2
    assert res["draft"]["travelMode"] == "TWO_WHEELER"
    assert res["draft"]["dayEndHour"] == 24
    assert res["draft"]["budgetVnd"] == 3_000_000
    assert "bar chill" in res["draft"]["wishes"]

    filled = ChatDraft(
        origin="TP.HCM", region="Đà Lạt", startAt="2026-11-26T07:30:00+07:00",
        days=2, travelMode="TWO_WHEELER", tripEnd="destination", maxOneWayKm=350,
        budgetVnd=3_000_000, travelers=2, dayEndHour=22, wishes="cà phê",
    )
    replan_res = chat(ChatRequest(
        message="kéo dài tới 1h sáng và thêm bar chill",
        draft=filled,
        hasPlan=True,
    ))
    assert replan_res["replanAction"]["action"] == "update_preferences"
    assert replan_res["replanAction"]["preferences"]["dayEndHour"] == 25
    assert "bar chill" in replan_res["replanAction"]["preferences"]["wishes"]



async def test_day_end_hour_does_not_block_road_travel_legs():
    start = datetime(2026, 11, 26, 20, 0, tzinfo=VN)
    prefs = Preferences(
        origin="TP.HCM",
        region="Đà Lạt",
        days=2,
        startAt=start,
        dayEndHour=22,
        maxOneWayKm=350,
        budgetVnd=5_000_000,
        travelers=2,
        travelMode="TWO_WHEELER",
        tripEnd="destination",
        useDemoVideo=False,
        wishes="cà phê",
    )
    places = [
        Place(
            canonicalId="goong:p_late",
            name="Quán Tối Đà Lạt",
            category="cafe",
            location=Location(lat=11.94, lng=108.44),
            address="Đà Lạt",
            openWindows=[
                OpenWindow(start=datetime(2026, 11, 26, 8, 0, tzinfo=VN), end=datetime(2026, 11, 26, 23, 0, tzinfo=VN)),
                OpenWindow(start=datetime(2026, 11, 27, 8, 0, tzinfo=VN), end=datetime(2026, 11, 27, 23, 0, tzinfo=VN)),
            ],
            openingHoursQuality="CURRENT_NEXT_7_DAYS",
            visitDurationMinutes=45,
            score=90.0,
            dataStatus="live",
            sources=[Source(provider="goong_places", status="live", fetchedAt=start)],
        )
    ]

    class LongDriveRoutes:
        async def quote(self, from_id, to_id, mode, departure):
            # 6 hours from origin -> destination; 15 min inside destination
            dur = 6 * 3600 if from_id != to_id and ("origin" in from_id or "origin" in to_id) else 900
            return RouteLeg(
                fromPlaceId=from_id, toPlaceId=to_id, mode=mode, departureTime=departure,
                distanceMeters=280_000 if dur > 900 else 1500, durationSeconds=dur,
                routeStatus="OK", source="goong_routes", fetchedAt=start,
            )

    matrix = {
        ("goong:origin", "goong:p_late"): RouteLeg(
            fromPlaceId="goong:origin", toPlaceId="goong:p_late", mode="TWO_WHEELER", departureTime=start,
            distanceMeters=280_000, durationSeconds=6 * 3600, routeStatus="OK", source="goong_routes", fetchedAt=start,
        ),
        ("goong:dest", "goong:p_late"): RouteLeg(
            fromPlaceId="goong:dest", toPlaceId="goong:p_late", mode="TWO_WHEELER", departureTime=start,
            distanceMeters=1500, durationSeconds=900, routeStatus="OK", source="goong_routes", fetchedAt=start,
        ),
        ("goong:p_late", "goong:dest"): RouteLeg(
            fromPlaceId="goong:p_late", toPlaceId="goong:dest", mode="TWO_WHEELER", departureTime=start,
            distanceMeters=1500, durationSeconds=900, routeStatus="OK", source="goong_routes", fetchedAt=start,
        ),
    }

    days, _, warnings, _ = await schedule(
        places, prefs, set(), "goong:origin", LongDriveRoutes(), matrix, destination_id="goong:dest"
    )
    assert len(days) == 1
    assert days[0].date == "2026-11-27"
    assert len(days[0].stops) == 1
    assert days[0].stops[0].leg.durationSeconds == 6 * 3600
    assert days[0].stops[0].arriveAt >= datetime(2026, 11, 27, 8, 0, tzinfo=VN)
