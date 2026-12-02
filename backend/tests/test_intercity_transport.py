from datetime import datetime
import pytest

from app.config import Settings
from app.domain.geo_filter import GeoFilter, uses_intercity_transfer
from app.schemas import (
    ChatDraft,
    ChatRequest,
    Location,
    OpenWindow,
    Place,
    Preferences,
    RouteLeg,
    Transport,
)
from app.services.affiliate import build_timeline_milestones
from app.services.chat import chat
from app.services.pipeline import Pipeline
from app.timezones import VN


def test_chat_2step_airport_island_flight_then_rental_bike():
    draft = ChatDraft(
        origin="TP.HCM",
        region="Phú Quốc",
        startAt="2026-12-10T07:00:00+07:00",
        days=3,
    )
    # Step 1: asks intercityTransport with airport-island options
    step1 = chat(ChatRequest(message="3 ngày", draft=draft, field="days"))
    assert step1["nextField"] == "intercityTransport"
    assert step1["suggestions"] == ["Máy bay", "Tàu cao tốc / phà", "Bỏ qua"]

    # User picks Máy bay -> Step 2 asks local transport at destination
    step2 = chat(
        ChatRequest(
            message="Máy bay",
            draft=ChatDraft.model_validate(step1["draft"]),
            field="intercityTransport",
        )
    )
    assert step2["draft"]["intercityTransport"] == "flight"
    assert step2["nextField"] == "travelMode"
    assert step2["suggestions"] == [
        "Thuê xe máy",
        "Thuê ô tô tự lái",
        "Taxi / đặt xe",
        "Đi bộ",
        "Bỏ qua",
    ]

    # User picks Thuê xe máy -> sets TWO_WHEELER + rental in 1 tap
    step3 = chat(
        ChatRequest(
            message="Thuê xe máy",
            draft=ChatDraft.model_validate(step2["draft"]),
            field="travelMode",
        )
    )
    assert step3["draft"]["travelMode"] == "TWO_WHEELER"
    assert step3["draft"]["transport"]["method"] == "rental"
    assert step3["nextField"] == "budgetVnd"


def test_chat_ferry_only_island_and_mainland_and_same_city():
    # Ferry-only island: no flight option
    ferry_island = chat(
        ChatRequest(
            message="3 ngày",
            draft=ChatDraft(
                origin="TP.HCM",
                region="Phú Quý",
                startAt="2026-12-10T07:00:00+07:00",
                days=3,
            ),
            field="days",
        )
    )
    assert ferry_island["nextField"] == "intercityTransport"
    assert ferry_island["suggestions"] == ["Tàu cao tốc / phà", "Bỏ qua"]

    # Mainland intercity: all 5 options
    mainland = chat(
        ChatRequest(
            message="3 ngày",
            draft=ChatDraft(
                origin="TP.HCM",
                region="Đà Lạt",
                startAt="2026-12-10T07:00:00+07:00",
                days=3,
            ),
            field="days",
        )
    )
    assert mainland["nextField"] == "intercityTransport"
    assert mainland["suggestions"] == [
        "Máy bay",
        "Tàu hỏa",
        "Xe khách",
        "Tự lái / đi phượt",
        "Bỏ qua",
    ]

    # Same city: skips intercityTransport completely
    same_city = chat(
        ChatRequest(
            message="1 ngày",
            draft=ChatDraft(
                origin="TP.HCM",
                region="TP.HCM",
                startAt="2026-12-10T07:00:00+07:00",
                days=1,
            ),
            field="days",
        )
    )
    assert same_city["nextField"] == "travelMode"


@pytest.mark.asyncio
async def test_resolve_trip_skips_origin_matrix_and_returns_none_distance_for_flight_or_ferry():
    origin_loc = Location(lat=10.7769, lng=106.7009)
    pq_loc = Location(lat=10.2270, lng=103.9570)
    win = [OpenWindow(start=datetime(2026, 12, 10, 7, 0, tzinfo=VN), end=datetime(2026, 12, 10, 22, 0, tzinfo=VN))]

    class FakePlaces:
        async def resolve(self, query, prefs):
            if "Phú Quốc" in query:
                return [Place(canonicalId="goong:pq", name="Phú Quốc", category="city", location=pq_loc, address="Phú Quốc", openWindows=win, dataStatus="live", sources=[])]
            return [Place(canonicalId="goong:hcm", name="TP.HCM", category="city", location=origin_loc, address="TP.HCM", openWindows=win, dataStatus="live", sources=[])]

    class FailIfOriginCalledRoutes:
        async def matrix(self, origins, destinations, mode, dep):
            raise AssertionError("Should not call origin->destination road matrix for flight/ferry")

    st = Settings(demo_provider=False, map_provider="goong", goong_api_key="test")
    geo = GeoFilter(st, FakePlaces(), None, FailIfOriginCalledRoutes())

    for ic in ("flight", "ferry"):
        prefs = Preferences(
            origin="TP.HCM",
            region="Phú Quốc",
            startAt=datetime(2026, 12, 10, 7, 0, tzinfo=VN),
            days=3,
            travelMode="TWO_WHEELER",
            intercityTransport=ic,
            transport=Transport(method="rental"),
            maxOneWayKm=20,  # small local limit; must NOT trigger LIMIT_BELOW_DESTINATION
            budgetVnd=5_000_000,
            travelers=2,
            tripEnd="destination",
        )
        assert uses_intercity_transfer(prefs) is True
        trip = await geo.resolve_trip(prefs)
        assert trip.distance is None
        pipeline = Pipeline(st)
        pipeline.geo = geo
        checked = await pipeline.check_trip(prefs)
        assert checked.distance is None
        await pipeline.close()


@pytest.mark.asyncio
async def test_pipeline_build_plan_anchors_at_destination_for_intercity_transfer(monkeypatch):
    st = Settings(demo_provider=True)
    pipeline = Pipeline(st)
    prefs = Preferences(
        origin="TP.HCM",
        region="Vũng Tàu",
        startAt=datetime(2026, 12, 10, 7, 0, tzinfo=VN),
        days=1,
        travelMode="TWO_WHEELER",
        intercityTransport="bus",
        transport=Transport(method="rental"),
        maxOneWayKm=150,
        budgetVnd=3_000_000,
        travelers=2,
        tripEnd="destination",
        useDemoVideo=True,
    )
    plan = await pipeline.generate(prefs)
    await pipeline.close()
    assert any("xe khách" in w.lower() and "chưa bao gồm giờ chạy" in w.lower() for w in plan.warnings)
    assert plan.days


def test_affiliate_milestones_for_all_intercity_modes():
    st = Settings(
        accesstrade_pub_id="pub123",
        accesstrade_traveloka_campaign_id="camp_tvl",
        accesstrade_trip_campaign_id="camp_trip",
        accesstrade_bestprice_campaign_id="camp_bp",
        accesstrade_gotadi_campaign_id="camp_gtd",
        klook_affiliate_url="https://klook.example/aff",
    )
    base = dict(
        origin="TP.HCM",
        region="Phú Quốc",
        startAt=datetime(2026, 12, 10, 7, 0, tzinfo=VN),
        days=3,
        travelMode="TWO_WHEELER",
        budgetVnd=5_000_000,
        travelers=2,
        tripEnd="destination",
    )

    # flight + rental -> departure(flight) + arrival_rental(car_rental)
    ms_flight = build_timeline_milestones(
        st,
        Preferences(**base, intercityTransport="flight", transport=Transport(method="rental")),
        trip_distance_km=None,
    )
    assert [m.category for m in ms_flight] == ["flight", "car_rental"]
    assert any(l.partner == "Traveloka" for l in ms_flight[0].links)

    # train + booked -> departure(train)
    ms_train = build_timeline_milestones(
        st,
        Preferences(**{**base, "region": "Đà Nẵng"}, intercityTransport="train", transport=Transport(method="booked")),
        trip_distance_km=None,
    )
    assert [m.category for m in ms_train] == ["train"]

    # bus + booked -> departure(bus)
    ms_bus = build_timeline_milestones(
        st,
        Preferences(**{**base, "region": "Đà Lạt"}, intercityTransport="bus", transport=Transport(method="booked")),
        trip_distance_km=None,
    )
    assert [m.category for m in ms_bus] == ["bus"]

    # ferry on small island -> departure(ferry) with harbor schedule note
    ms_ferry = build_timeline_milestones(
        st,
        Preferences(**{**base, "region": "Phú Quý"}, intercityTransport="ferry", transport=Transport(method="rental")),
        trip_distance_km=None,
    )
    assert [m.category for m in ms_ferry] == ["ferry", "car_rental"]
    assert "Superdong" in ms_ferry[0].subtitle

    # self_drive -> no departure ticket
    ms_self = build_timeline_milestones(
        st,
        Preferences(**{**base, "region": "Vũng Tàu"}, intercityTransport="self_drive", transport=Transport(method="self")),
        trip_distance_km=100.0,
    )
    assert ms_self == []


def test_chat_prompts_self_vs_rental_when_user_says_by_car_without_method():
    res = chat(
        ChatRequest(
            message="từ TP.HCM đi Sa Pa 2 ngày bằng ô tô",
            draft=ChatDraft(startAt="2026-12-10T07:00:00+07:00"),
        )
    )
    assert res["draft"]["travelMode"] == "DRIVE"
    assert res["draft"]["transport"] is None
    assert res["nextField"] == "transport"
    assert res["suggestions"] == ["Tự túc (xe riêng)", "Thuê xe tự lái", "Đặt xe / taxi", "Bỏ qua"]
