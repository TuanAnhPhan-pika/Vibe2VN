from datetime import datetime, time, timedelta, timezone

from app.config import Settings
from app.domain.experience import venue_kind
from app.domain.geo_filter import (
    INTERCITY_TRANSPORT_LABELS,
    GeoFilter,
    GeoOrigin,
    TripRoute,
    filter_by_road,
    require_maps,
    uses_intercity_transfer,
)
from app.domain.matcher import budget_candidates, filter_avoided, rank, shortlist
from app.domain.planner import _is_breakfast_venue, schedule
from app.domain.route_opening_check import has_provider_failure, pair_matrix
from app.errors import PlannerError
from app.providers.demo import DemoProvider
from app.providers.foody import FoodyProvider
from app.providers.geoapify_places import ATTRIBUTION, GeoapifyPlacesProvider
from app.providers.geoapify_routes import GeoapifyRoutesProvider
from app.providers.google_places import GooglePlacesProvider
from app.providers.google_routes import GoogleRoutesProvider
from app.providers.goong_places import ATTRIBUTION as GOONG_ATTRIBUTION, GoongPlacesProvider
from app.providers.goong_routes import GoongRoutesProvider
from app.providers.http import ProviderHTTP
from app.providers.place_evidence import PlaceEvidence
from app.providers.serpapi_places import SerpApiPlaces
from app.providers.serper_places import SerperPlaces
from app.providers.viator import ViatorProvider
from app.schemas import ExperienceDNA, Plan, Preferences, Source, Totals
from app.services.affiliate import build_affiliate_offers, build_timeline_milestones, search_stay_suggestions
from app.services.ai_matching import semantic_match_places
from app.services.intent_parser import parse_wishes, plain
from app.services.group_offers import gather_group_offers
from app.services.place_pool import PlaceDataPool, resolve_locked
from app.services.place_tagger import tag_places_with_ai
from app.services.video_understanding import understand_video
from app.timezones import VN


def _validate_day_window(prefs: Preferences, *, trip: TripRoute | None = None) -> None:
    day_start = prefs.startAt.astimezone(VN)
    day_end = day_start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=prefs.dayEndHour)
    is_intercity_stay = (prefs.tripEnd == "destination" or uses_intercity_transfer(prefs)) and plain(prefs.origin) != plain(prefs.region)
    if trip is None:
        if not is_intercity_stay and day_start >= day_end:
            raise PlannerError(
                "INVALID_DAY_WINDOW",
                "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.",
                422,
                action_hint="Bấm Sửa điều kiện để chọn giờ khởi hành sớm hơn hoặc tăng giờ kết thúc mỗi ngày (ví dụ tới 00:00–02:00).",
            )
        return
    if is_intercity_stay:
        est_arrival = day_start + timedelta(seconds=trip.distance.durationSeconds) if trip.distance is not None else day_start
        if est_arrival.date() == day_start.date() and day_start >= day_end:
            raise PlannerError(
                "INVALID_DAY_WINDOW",
                "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.",
                422,
                action_hint="Bấm Sửa điều kiện để chọn giờ khởi hành sớm hơn hoặc tăng giờ kết thúc mỗi ngày (ví dụ tới 00:00–02:00).",
            )
    elif day_start >= day_end:
        raise PlannerError(
            "INVALID_DAY_WINDOW",
            "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.",
            422,
            action_hint="Bấm Sửa điều kiện để chọn giờ khởi hành sớm hơn hoặc tăng giờ kết thúc mỗi ngày (ví dụ tới 00:00–02:00).",
        )


class Pipeline:
    """Wire the request-scoped providers and orchestrate blocks A–G."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.http = ProviderHTTP(settings)
        demo = DemoProvider()
        if settings.map_provider == "geoapify":
            places = GeoapifyPlacesProvider(self.http)
            routes = GeoapifyRoutesProvider(self.http, places)
        elif settings.map_provider == "goong":
            places = GoongPlacesProvider(self.http)
            routes = GoongRoutesProvider(self.http, places)
        else:
            places = GooglePlacesProvider(self.http)
            routes = GoogleRoutesProvider(self.http)
        self.routes = demo if settings.demo_provider else routes
        self.geo = GeoFilter(settings, places, demo, self.routes)
        serp_places = SerperPlaces(self.http) if settings.serp_provider == "serper" else SerpApiPlaces(self.http)
        self.place_pool = PlaceDataPool(
            settings, places, demo, FoodyProvider(settings, self.http), PlaceEvidence(self.http), serp_places,
        )
        self.viator = ViatorProvider(self.http)

    async def close(self):
        await self.http.close()

    async def search_places(self, query, prefs):
        origin = await self.geo.resolve_origin(prefs, qualified=False)
        places = await self.place_pool.search(query, prefs, origin.location)
        matrix = await self.geo.origin_matrix(origin.place_id, places, prefs)
        return filter_by_road(places, origin.place_id, matrix, prefs, set())

    async def generate(self, prefs, upload=None, dna=None, version=1, changes=None, *, video_url=None, video_source=None):
        _validate_day_window(prefs)
        require_maps(self.settings)
        trip = await self.check_trip(prefs)
        _validate_day_window(prefs, trip=trip)
        if dna is None:
            dna, video_source = await understand_video(  # A
                upload, self.http, video_url=video_url, use_demo=prefs.useDemoVideo,
                wishes=prefs.wishes, region=prefs.region, day_end_hour=prefs.dayEndHour,
                dietary_constraints=prefs.dietaryConstraints, avoid=prefs.avoid,
            )
        plan = await self.build_plan(prefs, dna, version=version, changes=changes, trip=trip)
        plan.videoSource = video_source
        return plan

    async def check_trip(self, prefs: Preferences) -> TripRoute:
        trip = await self.geo.resolve_trip(prefs)
        if trip.distance is not None and trip.distance.distanceMeters > prefs.maxOneWayKm * 1000:
            km = trip.distance.distanceMeters / 1000
            raise PlannerError(
                "LIMIT_BELOW_DESTINATION",
                f"Tuyến đường {prefs.origin} → {prefs.region} dài khoảng {km:.1f} km, vượt giới hạn đã chọn.",
                422, [{"minimumKm": km, "distanceMeters": trip.distance.distanceMeters}],
            )
        return trip

    async def build_plan(
        self, prefs: Preferences, dna: ExperienceDNA, *,
        version: int = 1, changes: list[dict] | None = None, place_ids: list[str] | None = None,
        trip: TripRoute | None = None, preferred_ids: set[str] | None = None,
    ) -> Plan:
        _validate_day_window(prefs)
        intent = parse_wishes(prefs)  # B
        trip = trip or await self.check_trip(prefs)  # C
        _validate_day_window(prefs, trip=trip)
        start_vn = prefs.startAt.astimezone(VN)
        intercity_transfer = uses_intercity_transfer(prefs)
        is_intercity_stay = (prefs.tripEnd == "destination" or intercity_transfer) and plain(prefs.origin) != plain(prefs.region)
        trip_arrival = (
            (start_vn + timedelta(seconds=trip.distance.durationSeconds))
            if (is_intercity_stay and trip.distance is not None)
            else None
        )
        window_prefs = (
            prefs.model_copy(update={"startAt": datetime.combine(trip_arrival.date(), time(7, 0), VN)})
            if trip_arrival is not None and trip_arrival.date() > start_vn.date()
            else prefs
        )
        anchor = (
            GeoOrigin(trip.destination.id, trip.destination.location)
            if intercity_transfer
            else GeoOrigin(trip.origin.id, trip.origin.location)
        )
        if place_ids is None:
            pool, warnings = await self.place_pool.discover(
                window_prefs, dna, intent, anchor, destination=trip.destination.location,
            )
        else:
            pool, failures = await self.place_pool.details(place_ids, window_prefs)
            warnings = [f"Không lấy được chi tiết: {pid}." for pid in failures]
        if intercity_transfer:
            mode_label = INTERCITY_TRANSPORT_LABELS.get(prefs.intercityTransport or "", "phương tiện liên tỉnh")
            warnings.append(
                f"Lịch trình tính tuyến đường bộ nội vùng tại {prefs.region}; chặng di chuyển từ {prefs.origin} bằng {mode_label} chưa bao gồm giờ chạy và giá vé thực tế."
            )
        provider_partial = bool(warnings)

        pool = [place for place in pool if place.canonicalId != anchor.place_id]
        package_locks = {name for name in intent.must_visit if name.startswith("viator:")}
        locked = resolve_locked([name for name in intent.must_visit if name not in package_locks], pool, region=prefs.region)
        pool = filter_avoided(pool, intent.avoid, locked, dietary_constraints=prefs.dietaryConstraints)
        destination_id = trip.destination.id if (prefs.tripEnd == "destination" or intercity_transfer) else None
        initial_matrix = await self.geo.origin_matrix(anchor.place_id, pool, prefs, destination_id=destination_id)
        pool, geo_warnings = filter_by_road(pool, anchor.place_id, initial_matrix, prefs, locked, destination_id=destination_id)
        warnings.extend(geo_warnings)

        if place_ids is None and not self.settings.demo_provider:
            diet_lower = {d.lower() for d in (prefs.dietaryConstraints or [])}
            skip_all_meals = "skip_all_meals" in diet_lower
            skip_breakfast = "skip_breakfast" in diet_lower
            meal_count = sum(1 for p in pool if venue_kind(p) in {"restaurant", "seafood"})
            breakfast_count = sum(1 for p in pool if _is_breakfast_venue(p))
            need_food = not skip_all_meals and meal_count < max(4, prefs.days * 3)
            need_breakfast = not skip_all_meals and not skip_breakfast and prefs.days >= 3 and breakfast_count < prefs.days
            need_explore = len(pool) < prefs.days * 6
            if need_food or need_breakfast or need_explore:
                extra = await self.place_pool.top_up_discover(
                    window_prefs,
                    {p.canonicalId for p in pool} | {anchor.place_id},
                    trip.destination.location,
                    need_food=need_food,
                    need_explore=need_explore,
                    need_breakfast=need_breakfast,
                )
                extra = filter_avoided(extra, intent.avoid, locked, dietary_constraints=prefs.dietaryConstraints)
                if extra:
                    extra_matrix = await self.geo.origin_matrix(anchor.place_id, extra, prefs, destination_id=destination_id)
                    initial_matrix.update(extra_matrix)
                    extra_valid, extra_geo_warnings = filter_by_road(
                        extra, anchor.place_id, initial_matrix, prefs, locked, destination_id=destination_id,
                    )
                    warnings.extend(extra_geo_warnings)
                    pool.extend(extra_valid)

        needs_details = not self.settings.demo_provider and place_ids is None
        if needs_details:
            if dna.confidence < 0.5:
                warnings.append("AI có độ tin cậy thấp khi đọc các khung hình video. Hãy kiểm tra mục Experience DNA.")
        else:
            if place_ids is not None:
                await self.place_pool.add_evidence(pool, window_prefs, locked=locked)
                pool, more_warnings = filter_by_road(pool, anchor.place_id, initial_matrix, prefs, locked, destination_id=destination_id)
                warnings.extend(more_warnings)
            pool, budget_warnings = budget_candidates(pool, prefs, locked)
            warnings.extend(budget_warnings)

        shortlist_cap = 32 + max(0, prefs.days - 2) * 12
        preliminary = needs_details and self.settings.map_provider in ("geoapify", "goong")
        if not self.settings.demo_provider:
            await tag_places_with_ai(pool, prefs.region, self.http, max_places=shortlist_cap)
            kept = [
                p for p in pool
                if p.canonicalId in locked or p.touristQuality is None or p.touristQuality >= 3.5
            ]
            if len(kept) >= max(12, prefs.days * 7):
                pool = kept
        ranked = rank(pool, dna, prefs, intent.soft_tags, preliminary=preliminary)  # E
        pace_units = {"relaxed": 6, "balanced": 7, "packed": 8}.get(prefs.pace, 7)
        target_units = sum(
            (x if x is not None else pace_units)
            for x in (prefs.stopsPerDay[:prefs.days] if prefs.stopsPerDay else [])
        ) or pace_units * prefs.days
        if prefs.stopsPerDay and len(prefs.stopsPerDay) < prefs.days:
            target_units += pace_units * (prefs.days - len(prefs.stopsPerDay))
        shortlist_limit = min(shortlist_cap, max(20, self.settings.top_n, target_units * 2 + 6, prefs.days * 8 + 6))
        dietary_lower = {d.lower() for d in (prefs.dietaryConstraints or [])}
        skip_all_meals = "skip_all_meals" in dietary_lower
        skip_breakfast = "skip_breakfast" in dietary_lower
        sessions = set(prefs.activeSessions or ["morning", "afternoon", "evening"])
        start_at = prefs.startAt.astimezone(timezone(timedelta(hours=7))) if prefs.startAt.tzinfo else prefs.startAt
        wants_breakfast = (
            not skip_all_meals
            and not skip_breakfast
            and "morning" in sessions
            and (prefs.days >= 2 or start_at.hour < 10)
        )
        selected = shortlist(
            ranked, locked, shortlist_limit if place_ids is None else None,
            prefer_known_hours=preliminary and self.settings.require_opening_hours, dna=dna if preliminary else None,
            min_restaurants=0 if skip_all_meals else max(4, prefs.days * 2 + 2),
            min_breakfast=0 if not wants_breakfast else min(8, max(2, prefs.days + 1)),
        )
        if needs_details and selected:
            selected, errors = await self.place_pool.details([p.canonicalId for p in selected], window_prefs)
            if errors:
                provider_partial = True
                warnings.append(f"Không lấy được chi tiết {len(errors)} địa điểm; đã loại khỏi lịch.")
            if locked - {p.canonicalId for p in selected}:
                raise PlannerError("MUST_VISIT_DETAILS_UNAVAILABLE", "Chưa xác minh được chi tiết điểm bắt buộc. Hãy thử lại; điểm này chưa bị xóa khỏi yêu cầu.")
            selected, more_warnings = filter_by_road(selected, anchor.place_id, initial_matrix, prefs, locked, destination_id=destination_id)
            warnings.extend(more_warnings)
            await self.place_pool.add_evidence(selected, window_prefs, locked=locked)
            selected, closure_warnings = filter_by_road(selected, anchor.place_id, initial_matrix, prefs, locked, destination_id=destination_id)
            warnings.extend(closure_warnings)
            selected, budget_warnings = budget_candidates(selected, prefs, locked)
            warnings.extend(budget_warnings)
            selected = rank(selected, dna, prefs, intent.soft_tags)
        selected = await semantic_match_places(selected, dna, prefs, self.http, locked)
        has_rated_live = any(p.dataStatus != "fixture" and p.rating is not None for p in selected)
        if has_rated_live:
            selected = [
                p for p in selected
                if p.canonicalId in locked
                or p.dataStatus == "fixture"
                or p.rating is not None
                or p.score >= 25.0
            ]
        if preferred_ids:
            selected = [
                p.model_copy(update={"score": round(p.score + 30.0, 2)}) if p.canonicalId in preferred_ids else p
                for p in selected
            ]
            selected.sort(key=lambda p: (-p.score, p.canonicalId))
        if not selected and (prefs.tripEnd == "origin" or package_locks):
            if prefs.budgetHard and any(w.startswith("Loại ") for w in warnings):
                raise PlannerError("NO_ALLOWED_PLACES", "Không có địa điểm nào có giá xác minh nằm trong ngân sách cứng. Hãy tắt ngân sách cứng hoặc tăng ngân sách.")
            raise PlannerError("NO_ALLOWED_PLACES", "Không có địa điểm đáp ứng quãng đường đường bộ và điều kiện hoạt động.")

        offers = []
        if self.settings.map_provider == "geoapify":
            offers, packages = await gather_group_offers(self.viator, dna, prefs, selected)
            packages = filter_avoided(packages, intent.avoid, package_locks)
            if package_locks - {place.canonicalId for place in packages}:
                raise PlannerError("MUST_VISIT_CONFLICT", "Gói bắt buộc chưa xác minh được cho chuyến đi này.")
            if packages:
                self.place_pool.places.locations.update({place.canonicalId: place.location for place in packages})
                package_routes = await self.geo.origin_matrix(anchor.place_id, packages, prefs)
                packages, package_warnings = filter_by_road(packages, anchor.place_id, package_routes, prefs, package_locks)
                warnings += package_warnings
                selected = rank([*selected, *packages], dna, prefs, intent.soft_tags)
                locked |= package_locks
        matrix = await pair_matrix(self.routes, anchor.place_id, selected, prefs, destination_id)  # F
        route_partial = has_provider_failure(initial_matrix, matrix)
        if route_partial:
            warnings.append("Không lấy được một phần ma trận tuyến từ nhà cung cấp.")
        try:
            days, totals, planning_warnings, explanations = await schedule(  # G
                selected, prefs, locked, anchor.place_id, self.routes, matrix,
                destination_id=destination_id, trip_arrival=trip_arrival,
            )
        except PlannerError as error:
            if error.code != "NO_FEASIBLE_PLAN" or not dna.groups:
                raise
            days, planning_warnings, explanations = [], [error.message], []
            totals = Totals(travelMinutes=0, distanceKm=0, costVndRange=None, unknownPriceCount=0, costComplete=False)
        warnings += planning_warnings
        scheduled_groups = {s.place.groupOffer.groupIndex for d in days for s in d.stops if s.place.groupOffer}
        if len(scheduled_groups) < len(dna.groups):
            warnings.append("Một số trải nghiệm theo nhóm chưa đủ dữ liệu để xếp cả hoạt động vào lịch.")
        if not self.settings.demo_provider:
            if self.settings.map_provider == "geoapify":
                warnings.append("Giờ hoạt động lấy từ dữ liệu OpenStreetMap khi có. Hãy kiểm tra lại với địa điểm trước khi đi.")
            elif self.settings.map_provider == "goong":
                warnings.append("Dữ liệu địa điểm và tuyến đường lấy từ Goong Maps. Hãy kiểm tra giờ mở cửa thực tế trước khi đi.")
            else:
                warnings.append(self.place_pool.foody.status()["message"])
            if evidence_warnings := self.place_pool.evidence_warnings:
                warnings.extend(evidence_warnings)
                provider_partial = True
            warnings.append("Hãy nhập điểm bắt buộc và điểm tránh vào ô tương ứng hoặc tách từng yêu cầu bằng dấu chấm phẩy.")
        else:
            warnings.insert(0, "MOCK: địa điểm, quãng đường, giờ và DNA đều giả lập để kiểm thử; chưa phân tích video thật.")
        now = datetime.now(VN)
        if any(w.startswith("Không xác minh được chặng") for w in planning_warnings):
            route_partial = True
        route_status = "fixture" if self.settings.demo_provider else "partial" if route_partial else "live"
        status = "partial" if provider_partial and route_status == "live" else route_status
        source_map = {s.provider: s for p in selected for s in p.sources}
        route_provider, attribution = (
            ("fixture", "Tuyến đường giả lập") if self.settings.demo_provider else
            ("geoapify_routes", ATTRIBUTION) if self.settings.map_provider == "geoapify" else
            ("goong_routes", GOONG_ATTRIBUTION) if self.settings.map_provider == "goong" else
            ("google_routes", "Google Maps")
        )
        source_map["routing"] = Source(provider=route_provider, fetchedAt=now, status=route_status, attribution=attribution)
        if await self.place_pool.serpapi.photos((stop.place for day in days for stop in day.stops), prefs.region):
            photo_src = self.place_pool.serpapi.photo_source
            source_map[photo_src] = Source(provider=photo_src, fetchedAt=now, status="live",
                                           attribution=self.place_pool.serpapi.attribution)
        provisional = any(s.place.openingHoursQuality != "CURRENT_NEXT_7_DAYS" for d in days for s in d.stops)
        feasibility = (
            "MOCK" if self.settings.demo_provider else
            "INFEASIBLE" if not days else
            "PROVISIONAL" if provisional else
            "VERIFIED"
        )
        trip_km = (trip.distance.distanceMeters / 1000.0) if (trip and trip.distance) else None
        affiliate_offers = build_affiliate_offers(self.settings, prefs, trip_distance_km=trip_km)
        booking_milestones = build_timeline_milestones(self.settings, prefs, trip_distance_km=trip_km)
        stay_suggestions = await search_stay_suggestions(
            self.settings,
            prefs,
            self.place_pool.serpapi,
            trip.destination.location if trip and trip.destination else None,
            days=days,
        )
        return Plan(itineraryVersion=version, preferences=prefs, dna=dna, candidates=selected, days=days, totals=totals, warnings=list(dict.fromkeys(warnings)), explanations=explanations or ["Ưu tiên điểm bắt buộc, sau đó cân bằng độ khớp trải nghiệm, thời gian di chuyển và giờ mở cửa."], changes=changes or [], sources=list(source_map.values()), dataStatus=status, generatedAt=now, feasibility=feasibility, groupOffers=offers, affiliateOffers=affiliate_offers, bookingMilestones=booking_milestones, staySuggestions=stay_suggestions, originPoint=trip.origin, destinationPoint=trip.destination)
