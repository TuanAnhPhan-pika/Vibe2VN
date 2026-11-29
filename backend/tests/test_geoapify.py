from datetime import datetime, timedelta
from unittest.mock import AsyncMock

from app.config import Settings
from app.domain.geo_filter import filter_by_road
from app.domain.matcher import rank, shortlist
from app.providers.demo import demo_dna
from app.providers.geoapify_places import normalize_place, opening_windows
from app.providers.geoapify_routes import GeoapifyRoutesProvider, route_geometry
from app.schemas import Location, Preferences, VideoActivity


def preferences():
    return Preferences(origin="TP.HCM", region="Vũng Tàu",
                       startAt=datetime.fromisoformat("2026-11-24T07:00:00+07:00"),
                       travelMode="TWO_WHEELER")


def test_osm_hours_respect_overnight_and_do_not_invent_missing_hours():
    prefs = preferences()
    windows, quality = opening_windows("Mo 23:00-02:00, Tu 10:00-12:00, 14:00-17:00", prefs)
    assert quality == "REGULAR_ONLY"
    assert [(w.start.hour, w.end.hour) for w in windows] == [(0, 2), (10, 12), (14, 17)]
    assert opening_windows(None, prefs) == ([], "MISSING")
    assert opening_windows("invalid expression", prefs) == ([], "UNVERIFIED")


async def test_geoapify_matrix_preserves_motorcycle_mode_missing_routes_and_ids():
    prefs = preferences()
    places = AsyncMock()
    places.coordinate.side_effect = lambda pid: {
        "geoapify:origin": Location(lat=10.77, lng=106.70),
        "geoapify:coffee": Location(lat=10.34, lng=107.07),
        "geoapify:beach": Location(lat=10.33, lng=107.09),
    }[pid]
    http = AsyncMock()
    http.settings = Settings(map_provider="geoapify", geoapify_api_key="test")
    http.request.return_value = {"sources_to_targets": [[
        {"source_index": 0, "target_index": 1, "distance": None, "time": None},
        {"source_index": 0, "target_index": 0, "distance": 88_000, "time": 6_000},
    ]]}
    routes = GeoapifyRoutesProvider(http, places)
    matrix = await routes.matrix(["geoapify:origin"], ["geoapify:coffee", "geoapify:beach"],
                                 prefs.travelMode, prefs.startAt)
    assert http.request.await_args.kwargs["json"]["mode"] == "motorcycle"
    assert http.request.await_args.kwargs["json"]["sources"][0]["location"] == [106.70, 10.77]
    assert matrix["geoapify:origin", "geoapify:coffee"].distanceMeters == 88_000
    assert matrix["geoapify:origin", "geoapify:beach"].durationSeconds is None

    coffee = normalize_place({"place_id": "coffee", "lat": 10.34, "lon": 107.07, "name": "Cà phê",
                              "categories": ["catering.cafe"], "opening_hours": "Tu 08:00-18:00"}, prefs)
    assert coffee.businessStatus == "UNKNOWN" and coffee.price.maxVnd is None
    valid, _ = filter_by_road([coffee], "geoapify:origin", matrix, prefs, set())
    assert valid == [coffee]
    beach = normalize_place({"place_id": "beach", "lat": 10.33, "lon": 107.09, "name": "Bãi biển"}, prefs)
    assert shortlist([beach, coffee], set(), 1, prefer_known_hours=True) == [coffee]


def test_matching_uses_venue_type_for_food_shopping_and_the_beach():
    prefs = preferences()

    def place(name, category, *, extra=()):
        return normalize_place({
            "place_id": category, "lat": 10.34, "lon": 107.07, "name": name,
            "categories": [category, *extra],
        }, prefs)

    cafe = place("Quán cà phê", "catering.cafe")
    seafood = place("Quán ăn", "catering.restaurant.seafood")
    market = place("Chợ", "commercial.marketplace")
    shop = place("Siêu thị", "commercial.supermarket")
    beach = place("Bãi biển", "beach", extra=("access.yes",))
    dna = demo_dna()
    dna.activities = [
        VideoActivity(name=name, startSeconds=i, endSeconds=i + 1, features=[], tags=tags)
        for i, (name, tags) in enumerate([
            ("Thưởng thức hải sản", ["food", "local"]),
            ("Mua hải sản tại chợ", ["food", "local"]),
            ("Mua sắm tại siêu thị", ["food"]),
            ("Uống cà phê", ["food", "cafe"]),
            ("Tắm biển", ["sea", "relax"]),
        ])
    ]
    rank([cafe, seafood, market, shop, beach], dna, prefs, [])
    matches = lambda item: [match.activityIndex for match in item.activityMatches]
    assert matches(cafe) == [3]
    assert matches(seafood) == [0]
    assert matches(market) == [1, 2]
    assert matches(shop) == [2]
    assert matches(beach) == [4]
    assert beach.openingHoursQuality == "PUBLIC_ACCESS"
    assert beach.hoursFetchedAt is None


def test_route_geometry_preserves_longitude_latitude_order_and_segments():
    feature = {"geometry": {"type": "MultiLineString", "coordinates": [
        [[106.7009, 10.7769], [106.7101, 10.7720]],
        [[106.7101, 10.7720], [107.0831, 10.3459]],
    ]}}
    lines = route_geometry(feature)
    assert len(lines) == 2
    assert lines[0][0] == Location(lat=10.7769, lng=106.7009)
    assert lines[1][-1] == Location(lat=10.3459, lng=107.0831)


def test_different_videos_produce_distinct_queries_and_rank_matching_specialty():
    from app.services.place_pool import activity_phrases

    prefs = preferences()
    dna_khọt = demo_dna().model_copy(update={
        "activities": [VideoActivity(name="Thưởng thức bánh khọt", startSeconds=0, endSeconds=15, features=["bánh khọt giòn"], tags=["food"])]
    })
    dna_lau = demo_dna().model_copy(update={
        "activities": [VideoActivity(name="Ăn lẩu cá đuối", startSeconds=0, endSeconds=15, features=["nồi lẩu nóng"], tags=["food"])]
    })
    assert activity_phrases(dna_khọt) == ["bánh khọt"]
    assert activity_phrases(dna_lau) == ["lẩu cá đuối"]

    khọt = normalize_place({"place_id": "khot", "lat": 10.34, "lon": 107.07, "name": "Bánh Khọt Cô Ba", "categories": ["catering.restaurant"]}, prefs)
    lau = normalize_place({"place_id": "lau", "lat": 10.34, "lon": 107.07, "name": "Lẩu Cá Đuối Hoàng Minh", "categories": ["catering.restaurant"]}, prefs)
    generic = normalize_place({"place_id": "gen", "lat": 10.34, "lon": 107.07, "name": "Quán Ăn Gia Đình", "categories": ["catering.restaurant"]}, prefs)

    ranked_khot = rank([generic, lau, khọt], dna_khọt, prefs, [])
    assert ranked_khot[0].canonicalId == "geoapify:khot"
    ranked_lau = rank([generic, khọt, lau], dna_lau, prefs, [])
    assert ranked_lau[0].canonicalId == "geoapify:lau"


def test_flower_shop_and_convenience_store_errand_are_excluded():
    from app.domain.experience import activity_kind, venue_kind

    prefs = preferences()
    flower = normalize_place({
        "place_id": "flower", "lat": 10.34, "lon": 107.07,
        "name": "Cửa Hàng Hoa Tươi Vũng Tàu", "categories": ["commercial.florist"],
    }, prefs)
    assert flower is None

    errand = VideoActivity(name="Mua sắm tại cửa hàng tiện lợi", startSeconds=0, endSeconds=10, features=[], tags=["food"])
    assert activity_kind(errand) == "transit"

    florist_place = normalize_place({
        "place_id": "flower2", "lat": 10.34, "lon": 107.07,
        "name": "Shop X", "categories": ["commercial.florist"],
    }, prefs, requested_id="flower2")
    assert venue_kind(florist_place) is None

    oc = normalize_place({
        "place_id": "oc", "lat": 10.34, "lon": 107.07,
        "name": "Vườn Ốc WongNai", "categories": ["catering.restaurant"],
    }, prefs)
    dna_oc = demo_dna().model_copy(update={
        "activities": [VideoActivity(name="Thưởng thức ốc", startSeconds=0, endSeconds=15, features=["ăn ốc"], tags=["food"])]
    })
    assert rank([oc], dna_oc, prefs, [])[0].activityMatches[0].score > 8.0


async def test_contextual_groups_unlock_poi_matching_and_prevent_cross_day_duplicates():
    from app.domain.planner import schedule
    from app.schemas import ExperienceGroup, OpenWindow, RouteLeg

    prefs = preferences().model_copy(update={"days": 2, "travelMode": "DRIVE"})
    assert normalize_place({
        "place_id": "co", "lat": 10.34, "lon": 107.07,
        "name": "Công Ty TNHH Thương Mại Dịch Vụ Thái Bảo", "categories": ["accommodation"],
    }, prefs) is None
    assert normalize_place({
        "place_id": "tap", "lat": 10.34, "lon": 107.07,
        "name": "Tạp hóa Hữu Thiện Cô Thắm", "categories": ["commercial.convenience"],
    }, prefs) is None

    dna = demo_dna().model_copy(update={
        "activities": [
            VideoActivity(name="Thưởng thức bingsu xoài và trà sữa", startSeconds=0, endSeconds=20, features=[], tags=["cafe"]),
            VideoActivity(name="Ăn mì bò Thái Lan", startSeconds=20, endSeconds=40, features=[], tags=["food"]),
        ],
        "groups": [ExperienceGroup(
            title="Khám phá Bangkok", scope="same_venue", status="confirmed",
            context="Trong khu trung tâm thương mại Bangkok", evidence="Cùng khu",
            activityIndices=[0, 1], requiredIndices=[0, 1],
        )],
    })
    w_start, w_end = prefs.startAt.replace(hour=7), prefs.startAt.replace(hour=22)
    wins = [OpenWindow(start=w_start, end=w_end), OpenWindow(start=w_start + timedelta(days=1), end=w_end + timedelta(days=1))]
    cafe = normalize_place({"place_id": "c1", "lat": 10.34, "lon": 107.07, "name": "Cà phê Bingsu", "categories": ["catering.cafe"]}, prefs).model_copy(update={"openWindows": wins})
    oc1 = normalize_place({"place_id": "o1", "lat": 10.345, "lon": 107.075, "name": "Vườn Ốc WongNai", "categories": ["catering.restaurant"]}, prefs).model_copy(update={"openWindows": wins})
    oc2 = normalize_place({"place_id": "o2", "lat": 10.3451, "lon": 107.0751, "name": "Vườn Ốc WongNai", "categories": ["catering.restaurant"]}, prefs).model_copy(update={"openWindows": wins})
    ranked = rank([cafe, oc1, oc2], dna, prefs, [])
    assert cafe.activityMatches and cafe.activityMatches[0].activityIndex == 0
    assert oc1.activityMatches and oc1.activityMatches[0].activityIndex == 1

    ids = ["origin", cafe.canonicalId, oc1.canonicalId, oc2.canonicalId]
    matrix = {(a, b): RouteLeg(fromPlaceId=a, toPlaceId=b, mode="DRIVE", departureTime=prefs.startAt, distanceMeters=1000, durationSeconds=120, routeStatus="OK", source="test") for a in ids for b in ids if a != b}
    routes = AsyncMock()
    routes.quote.side_effect = lambda a, b, mode, dep: matrix[a, b].model_copy(update={"departureTime": dep})
    days, *_ = await schedule(ranked, prefs, set(), "origin", routes, matrix)
    scheduled_names = [s.place.name for d in days for s in d.stops]
    assert scheduled_names.count("Vườn Ốc WongNai") == 1


def test_osm_building_polygon_keeps_meaningful_category():
    prefs = preferences()
    place = normalize_place({
        "place_id": "b1", "lat": 10.34, "lon": 107.07,
        "name": "Quán Bingsu Biển", "categories": ["building", "catering.cafe"],
    }, prefs)
    assert place is not None and place.category == "catering.cafe" and "cafe" in place.tags


async def test_require_opening_hours_false_unlocks_osm_and_skips_serpapi():
    from app.providers.geoapify_places import GeoapifyPlacesProvider
    from app.providers.serpapi_places import SerpApiPlaces

    prefs = preferences()
    http = AsyncMock()
    http.settings = Settings(demo_provider=False, map_provider="geoapify", require_opening_hours=False, serpapi_api_key="test")
    provider = GeoapifyPlacesProvider(http)
    places = provider.normalize({"features": [{"properties": {
        "place_id": "no_hours", "lat": 10.34, "lon": 107.07,
        "name": "Bánh Khọt Cây Sung", "categories": ["catering.restaurant"],
    }}]}, prefs)
    assert len(places) == 1
    assert places[0].openingHoursQuality == "MISSING"
    assert len(places[0].openWindows) == 1
    assert (places[0].openWindows[0].start.hour, places[0].openWindows[0].end.hour) == (7, 22)

    serp = SerpApiPlaces(http)
    assert await serp.search(places, "Vũng Tàu") == []
    http.request.assert_not_called()


def test_cross_region_archetypes_match_local_adventure_romantic_and_spiritual_equivalents():
    from app.services.place_pool import archetype_queries

    prefs = preferences()
    dna = demo_dna().model_copy(update={
        "mood": ["lãng mạn", "mạo hiểm"],
        "activities": [
            VideoActivity(name="Trượt Zipline trên tán cây rừng", startSeconds=0, endSeconds=20, features=["cảm giác mạnh"], tags=["explore"]),
            VideoActivity(name="Dạo bãi biển ngắm hoàng hôn lãng mạn", startSeconds=20, endSeconds=40, features=["cặp đôi"], tags=["sea"]),
            VideoActivity(name="Viếng đền thờ thần Ganesha cầu bình an", startSeconds=40, endSeconds=60, features=["tâm linh"], tags=["explore"]),
        ],
    })
    queries = archetype_queries(dna, limit=4)
    assert any("cảm giác mạnh" in q for q in queries)
    assert any("hoàng hôn" in q for q in queries)
    assert any("tâm linh" in q for q in queries)

    ho_may = normalize_place({"place_id": "hm", "lat": 10.35, "lon": 107.07, "name": "Khu du lịch Hồ Mây Park - Trò chơi cảm giác mạnh", "categories": ["tourism.attraction"]}, prefs)
    hai_dang = normalize_place({"place_id": "hd", "lat": 10.33, "lon": 107.08, "name": "Hải đăng Vũng Tàu View Biển Hoàng Hôn", "categories": ["tourism.attraction"]}, prefs)
    thich_ca = normalize_place({"place_id": "tc", "lat": 10.36, "lon": 107.06, "name": "Thích Ca Phật Đài", "categories": ["tourism.attraction"]}, prefs)

    rank([ho_may, hai_dang, thich_ca], dna, prefs, [])
    assert ho_may.activityMatches[0].activityIndex == 0 and ho_may.activityMatches[0].score >= 8.5
    assert "land_adventure.height_adventure" in ho_may.reasons[0]
    assert any(m.activityIndex == 1 and m.score >= 8.5 for m in hai_dang.activityMatches)
    assert any(m.activityIndex == 2 and m.score >= 7.5 for m in thich_ca.activityMatches)


def test_three_tier_hierarchy_distinguishes_cafe_view_and_street_food_mood():
    from app.domain.experience import classify_activity_profile, compositional_search_queries

    prefs = preferences()
    dna = demo_dna().model_copy(update={
        "mood": ["romantic", "rustic"],
        "activities": [
            VideoActivity(name="Uống cà phê ăn bánh ngọt", startSeconds=0, endSeconds=15, features=["dining.cafe_dessert.coffee_drinking", "view:sea_view", "mood:romantic"], tags=["cafe"]),
            VideoActivity(name="Ăn vặt đường phố", startSeconds=15, endSeconds=30, features=["dining.street_snack.street_snack", "setting:outdoor", "aesthetic:rustic"], tags=["food"]),
        ],
    })
    p1 = normalize_place({"place_id": "c_sea", "lat": 10.34, "lon": 107.07, "name": "Cà Phê View Biển Hoàng Hôn Lãng Mạn", "categories": ["catering.cafe"]}, prefs)
    p2 = normalize_place({"place_id": "c_mall", "lat": 10.34, "lon": 107.07, "name": "Cà Phê Trong Nhà", "categories": ["catering.cafe"]}, prefs)
    ranked = rank([p2, p1], dna, prefs, [])
    assert ranked[0].canonicalId == "geoapify:c_sea"
    assert "dining.cafe_dessert" in ranked[0].reasons[0]
    assert "sea_view" in ranked[0].reasons[0]

    prof2 = classify_activity_profile(dna.activities[1], dna.mood)
    assert prof2.domain == "dining" and "street_snack" in prof2.subtypes
    queries = compositional_search_queries(dna, limit=4)
    assert any("cà phê" in q and "view biển" in q for q in queries)
    assert any("ăn vặt đường phố" in q for q in queries)


def test_expanded_3tier_taxonomy_covers_12_categories_and_extensible_tags():
    from app.domain.experience import classify_activity_profile

    cases = [
        ("Đạp xe ven biển", ["land_adventure.cycling.coastal_cycling"], "land_adventure", "cycling"),
        ("Chèo SUP bình minh", ["water_recreation.paddling.sup", "time_context:sunrise"], "water_recreation", "paddling"),
        ("Tham gia workshop làm nước hoa", ["creative_experience.craft_workshop.perfume_making"], "creative_experience", "craft_workshop"),
        ("Dạo chợ đêm mua đặc sản", ["shopping.local_market.night_market", "time_context:night"], "shopping", "local_market"),
        ("Tắm bùn khoáng và xông hơi", ["wellness.thermal_bathing.mud_bath"], "wellness", "thermal_bathing"),
        ("Đi cáp treo ngắm cảnh", ["scenic_transport.cable_car.cable_car_ride"], "scenic_transport", "cable_car"),
        ("Tham quan bảo tàng cổ", ["culture_heritage.museum_gallery.museum_visit"], "culture_heritage", "museum_gallery"),
        ("Viếng chùa cầu bình an", ["spiritual.religious_site_visit.temple_visit"], "spiritual", "religious_site_visit"),
    ]
    for name, features, expected_domain, expected_subtype in cases:
        prof = classify_activity_profile(VideoActivity(name=name, startSeconds=0, endSeconds=10, features=features, tags=["explore"]))
        assert prof.domain == expected_domain
        assert expected_subtype in prof.subtypes
