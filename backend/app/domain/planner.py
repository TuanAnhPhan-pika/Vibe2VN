import math
import re
from datetime import datetime, time, timedelta

from app.domain.day_order import improve_day_order
from app.domain.experience import brand_key, dish_family, infer_time_contexts, is_temple_place, user_requested_dish, venue_kind
from app.domain.route_opening_check import BUFFER_MINUTES, usable_leg, verify_visit, visit_window
from app.domain.visit_cost import transport_cost, trip_price
from app.errors import PlannerError
from app.schemas import DayPlan, MustVisitTiming, Place, PlanStop, Preferences, RouteMatrix, Totals
from app.services.intent_parser import plain
from app.timezones import VN


def _must_visit_timing_for(place: Place, prefs: Preferences) -> MustVisitTiming | None:
    timings = prefs.mustVisitTimings or {}
    if not timings:
        return None
    if place.canonicalId in timings:
        return timings[place.canonicalId]
    target_name = plain(place.name)
    for key, timing in timings.items():
        if key == place.name or plain(key) == target_name:
            return timing
    return None


def _must_visit_bounds(timing: MustVisitTiming | None, day_start, day_end):
    if timing is None or timing.mode == "any":
        return None
    base = day_start.replace(hour=0, minute=0, second=0, microsecond=0)
    if timing.mode == "morning":
        return base + timedelta(hours=7), base + timedelta(hours=11)
    if timing.mode == "lunch":
        return base + timedelta(hours=11), base + timedelta(hours=14)
    if timing.mode == "afternoon":
        return base + timedelta(hours=14), base + timedelta(hours=17, minutes=30)
    if timing.mode == "evening":
        return base + timedelta(hours=17, minutes=30), day_end
    if timing.mode == "exact" and timing.exactTime:
        hh, mm = (int(part) for part in timing.exactTime.split(":", 1))
        target = base + timedelta(hours=hh, minutes=mm)
        return target, target + timedelta(minutes=30)
    return None


_EARLY_MORNING_RE = re.compile(r"\b(cho noi|san may|binh minh|sunrise)\b")


def _is_early_morning_place(place: Place) -> bool:
    return place.preferredTimeSlot == "early_morning" or bool(_EARLY_MORNING_RE.search(plain(place.name)))


def _initial_day_clock(day_start, day_end, current, stop_index: int, *, day_index: int = 0, allow_early: bool = False):
    if not allow_early and stop_index == 0 and day_index > 0 and day_start.hour < 8 and (day_end - day_start).total_seconds() >= 10 * 3600:
        anchor = day_start.replace(hour=8, minute=0, second=0, microsecond=0)
        if anchor > current:
            return anchor
    return current


_NON_BREAKFAST_RE = re.compile(r"\b(nuong|bbq|lau|buffet|nhau|bia|com nieu|hai san|steak)\b")


def _is_breakfast_venue(place: Place) -> bool:
    meal_role = getattr(place, "mealRole", None)
    name_plain = plain(place.name)
    if _NON_BREAKFAST_RE.search(name_plain):
        return False
    regex_breakfast = bool(
        re.search(
            r"\b(phở|bún|cháo|xôi|cơm tấm|bánh mì|bánh căn|bánh ướt|bánh cuốn|bánh canh|bánh khọt|bánh bèo|hủ tiếu|mì quảng|cao lầu|điểm tâm|ăn sáng|lòng gà|dimsum|dim sum)\b",
            place.name.lower(),
        )
        or re.search(
            r"\b(pho bo|pho ga|pho kho|quan pho|tiem pho|bun|chao|xoi|com tam|banh mi|banh can|banh uot|banh cuon|banh canh|banh khot|banh beo|hu tieu|mi quang|my quang|cao lau|diem tam|an sang|long ga|dimsum|dim sum)\b",
            name_plain,
        )
    )
    if meal_role == "breakfast":
        return True
    if meal_role == "all_meals":
        return regex_breakfast
    return regex_breakfast and meal_role not in {"dinner", "none"}


def _brand_stem(name: str, region: str = "") -> str:
    head = re.split(r"\s[-–—|·:]\s", name.strip(), maxsplit=1)[0]
    norm = plain(head)
    norm = re.sub(r"^(?:nha hang|quan an|quan|tiem an|tiem)\s+", "", norm).strip()
    if region_norm := plain(region).strip():
        norm = re.sub(rf"\b{re.escape(region_norm)}\b$", "", norm).strip()
    norm = re.sub(r"\b(?:co so|cs|chi nhanh|cn)?\s*\d+\b$", "", norm).strip()
    if region_norm := plain(region).strip():
        norm = re.sub(rf"\b{re.escape(region_norm)}\b$", "", norm).strip()
    tokens = [t for t in norm.split() if t]
    if len(tokens) < 2 and len(norm) < 6:
        return ""
    return " ".join(tokens[:4])


def _is_meal_stop_for_warning(place: Place, is_veg_trip: bool) -> bool:
    if venue_kind(place) in {"restaurant", "seafood"}:
        return True
    if not is_veg_trip:
        return False
    text = plain(f"{place.name} {place.category} {' '.join(place.tags)}")
    return bool(re.search(r"\b(chay|vegetarian|vegan)\b", text))


def _is_sightseeing_place(place: Place) -> bool:
    if _is_night_only_place(place):
        return False
    return venue_kind(place) in {None, "attraction", "park", "beach"}


def _attraction_subkind(place: Place) -> str | None:
    if venue_kind(place) not in {None, "attraction", "park"}:
        return None
    name = plain(place.name)
    if re.search(r"\b(doi|nui|dinh|san may)\b", name):
        return "hill"
    if re.search(r"\b(thac|waterfall)\b", name):
        return "waterfall"
    if re.search(r"\b(ho|lake)\b", name) and "ho chi minh" not in name:
        return "lake"
    if re.search(r"\b(nong trai|farm|vuon thu|vuon dau|hai dau)\b", name):
        return "farm"
    if re.search(r"\b(vuon hoa|thung lung hoa|canh dong hoa)\b", name):
        return "flower_garden"
    if re.search(r"\b(bao tang|museum)\b", name):
        return "museum"
    return None


def _canonical_place_slug(name: str) -> str:
    slug = plain(name).strip()
    slug = re.sub(
        r"^(?:bai tam|bai bien|bai|bien|cong chua|cong|khu du lich|cho dem|night market|chua|pagoda|bao tang|museum|cong vien|park)\s+",
        "",
        slug,
    ).strip()
    return re.sub(r"\s+(?:beach|night market|pagoda|museum|park)$", "", slug).strip()


def _is_temple_cluster_place(place: Place) -> bool:
    return is_temple_place(place) or bool(
        re.search(r"\b(tuong quan the am|thap xa loi|linh ung|cong chua|tam bao)\b", plain(place.name))
    )


def _is_sunset_bar(place: Place) -> bool:
    return venue_kind(place) == "nightlife" and bool(re.search(r"\b(sunset|hoang hon)\b", plain(place.name)))


def _is_daytime_view_cafe(place: Place) -> bool:
    if venue_kind(place) != "cafe":
        return False
    if place.preferredTimeSlot in {"early_morning", "morning", "afternoon"}:
        return True
    text = plain(f"{place.name} {' '.join(place.reasons)}")
    return bool(re.search(r"\b(san may|binh minh|view doi|doi che|tu mo to|tui mo to|hoang hon|sunset)\b", text))


def _is_night_only_place(place: Place) -> bool:
    if place.dataStatus == "fixture":
        return False
    if place.preferredTimeSlot == "night":
        return True
    text = plain(f"{place.name} {place.category} {' '.join(place.tags)}")
    return bool(re.search(r"\b(cho dem|night market|pho dem|cho am phu)\b", text))


def _is_lunch_only_place(place: Place) -> bool:
    if place.dataStatus == "fixture":
        return False
    if getattr(place, "mealRole", None) == "lunch":
        return True
    name_plain = plain(place.name)
    if re.search(r"\b(toi|dem|dinner|24h)\b", name_plain):
        return False
    return bool(re.search(r"\b(an trua|com trua|bua trua|lunch)\b", name_plain))


def _is_unverified_breakfast_only(place: Place) -> bool:
    if place.dataStatus == "fixture":
        return False
    return (
        getattr(place, "mealRole", None) == "breakfast"
        and place.openingHoursQuality in {"MISSING", "UNVERIFIED"}
    )


def _has_meal_in_window(stops: list[PlanStop], start_h: float, end_h: float) -> bool:
    for stop in stops:
        if venue_kind(stop.place) in {"restaurant", "seafood"}:
            h = stop.arriveAt.hour + stop.arriveAt.minute / 60.0
            if start_h <= h <= end_h:
                return True
    return False


def _time_context_adjustment(place: Place, arrival, stops: list[PlanStop], wishes_plain: str = "", *, wait_minutes: float = 0.0, dietary_tokens: set[str] | None = None) -> float:
    if place.dataStatus == "fixture":
        return 0.0
    hour = arrival.hour + arrival.minute / 60.0
    effective_hour = hour + 24.0 if arrival.hour < 5 else hour
    contexts = set(infer_time_contexts(place))
    if place.preferredTimeSlot in {"night", "evening"}:
        contexts.add("night")
    elif place.preferredTimeSlot == "early_morning":
        contexts.add("morning")
    elif place.preferredTimeSlot == "sunset":
        contexts.add("sunset")
    score = 0.0
    if contexts & {"evening", "night"}:
        score += 14.0 if effective_hour >= 17.5 else (-22.0 if effective_hour < 16.5 else 0.0)
        if effective_hour >= 20.5:
            score += 6.0
    if contexts & {"sunset", "golden_hour"}:
        if 15.5 <= effective_hour <= 18.5:
            score += 16.0
        elif effective_hour < 14.5:
            score -= 20.0
        elif effective_hour >= 19.5:
            score -= 12.0
    if contexts & {"morning", "sunrise"}:
        if effective_hour <= 9.5:
            score += 16.0
        elif effective_hour < 11.0:
            score += 8.0
        elif effective_hour >= 14.0:
            score -= 20.0
    if contexts & {"noon"}:
        score += 8.0 if 11.0 <= effective_hour <= 13.75 else 0.0
    kind = venue_kind(place)
    if kind in {"restaurant", "seafood"}:
        meal_role = getattr(place, "mealRole", None)
        is_breakfast = _is_breakfast_venue(place)
        is_lunch_only = _is_lunch_only_place(place)
        if effective_hour < 10.75 and not is_breakfast:
            score -= 18.0
        if is_lunch_only and effective_hour >= 17.0:
            score -= 30.0
        for prev in stops:
            if venue_kind(prev.place) in {"restaurant", "seafood"}:
                gap_hours = abs((arrival - prev.arriveAt).total_seconds()) / 3600.0
                if gap_hours < 3.5:
                    score -= 25.0
                    break
        diet_set = dietary_tokens or set()
        skip_breakfast = "skip_breakfast" in diet_set or "bo an sang" in wishes_plain or "khong an sang" in wishes_plain
        skip_lunch = "skip_lunch" in diet_set or "bo an trua" in wishes_plain or "khong an trua" in wishes_plain
        skip_dinner = "skip_dinner" in diet_set or "bo an toi" in wishes_plain or "khong an toi" in wishes_plain
        if meal_role != "none" and wait_minutes < 45.0:
            if 7.0 <= effective_hour <= 9.25 and is_breakfast and not skip_breakfast and not _has_meal_in_window(stops, 6.5, 9.5):
                score += 75.0
            elif 10.75 <= effective_hour <= 13.5 and not skip_lunch and not _has_meal_in_window(stops, 10.5, 13.75):
                score += 75.0
            elif 17.75 <= effective_hour <= 20.25 and meal_role != "breakfast" and not is_lunch_only and not skip_dinner and not _has_meal_in_window(stops, 17.5, 20.5):
                score += 75.0
            elif 11.25 <= effective_hour <= 13.5 or ((17.5 <= effective_hour <= 20.5 or effective_hour >= 21.5) and not is_lunch_only):
                score += 6.0
    elif kind in {"shopping", "market"} and (
        (11.0 <= effective_hour <= 13.25 and not _has_meal_in_window(stops, 10.5, 13.75))
        or (17.75 <= effective_hour <= 20.25 and not _has_meal_in_window(stops, 17.5, 20.5))
    ):
        score -= 18.0
    elif _is_sightseeing_place(place) and 8.0 <= effective_hour <= 17.5:
        score += 6.0
        if 8.5 <= effective_hour <= 16.5 and not any(_is_sightseeing_place(s.place) for s in stops):
            score += 18.0
        if stops and venue_kind(stops[-1].place) in {"restaurant", "seafood", "cafe"}:
            score += 4.0
    elif effective_hour >= 20.5 and not (contexts & {"evening", "night"}):
        score -= 8.0
    if _is_daytime_view_cafe(place) and effective_hour >= 19.0:
        score -= 35.0
    return score


async def schedule(
    candidates: list[Place], prefs: Preferences, locked: set[str], origin_id: str, routes, matrix: RouteMatrix,
    *, destination_id: str | None = None, trip_arrival: datetime | None = None,
) -> tuple[list[DayPlan], Totals, list[str], list[str]]:
    """G. Choose the itinerary using the constraints, scores and verified legs."""
    remaining = {p.canonicalId: p for p in candidates}
    days, warnings, explanations = [], [], []
    known_max = known_min = 0
    distance_done = 0
    to_destination = prefs.tripEnd == "destination" and destination_id is not None
    end_id = destination_id if to_destination else origin_id
    self_managed = prefs.transport is not None and prefs.transport.method == "self"
    include_transport = prefs.budgetHard and prefs.transport is not None and not self_managed
    if include_transport and transport_cost(prefs, 0) is None:
        raise PlannerError("TRANSPORT_PRICE_REQUIRED", "Điền chi phí đi xe để kiểm tra ngân sách cứng.", 422)
    reported_max = reported_min = reported_count = missing_count = 0
    covered_activities = set()
    covered_groups = set()
    provider_failed_locked: set[str] = set()
    has_matching_places = any(place.activityMatches and place.openWindows for place in candidates)
    has_variety = len({
        kind for place in candidates if place.activityMatches and place.openWindows and (kind := venue_kind(place))
    }) >= 3
    weights = prefs.weights.model_dump()
    coverage_weight = weights["vibe"] / sum(weights.values())
    start_vn = prefs.startAt.astimezone(VN)
    effective_trip_arrival = trip_arrival.astimezone(VN) if trip_arrival is not None else None
    if effective_trip_arrival is None and to_destination and origin_id != end_id:
        direct_leg = matrix.get((origin_id, end_id))
        if usable_leg(direct_leg, prefs.travelMode):
            effective_trip_arrival = start_vn + timedelta(seconds=direct_leg.durationSeconds)
        else:
            inbound_secs = [
                leg.durationSeconds
                for p in candidates
                if usable_leg((leg := matrix.get((origin_id, p.canonicalId))), prefs.travelMode)
            ]
            if inbound_secs:
                effective_trip_arrival = start_vn + timedelta(seconds=min(inbound_secs))
    overnight_inbound = bool(
        to_destination
        and origin_id != end_id
        and effective_trip_arrival is not None
        and effective_trip_arrival.date() > start_vn.date()
    )
    first_tour_date = effective_trip_arrival.date() if overnight_inbound else start_vn.date()
    trip_dish_counts: dict[str, int] = {}
    for day_index in range(prefs.days):
        day_dish_counts: dict[str, int] = {}
        tour_date = first_tour_date + timedelta(days=day_index)
        day_base = datetime.combine(tour_date, time(0, 0), VN)
        day_end = day_base + timedelta(hours=prefs.dayEndHour)
        prior_stops = [s for d in days for s in d.stops]
        wishes_plain = plain(prefs.wishes)
        sessions = set(prefs.activeSessions or ["morning", "afternoon", "evening"])
        has_done_early = any(_is_early_morning_place(s.place) for s in prior_stops)
        has_early_candidate = any(_is_early_morning_place(p) for p in remaining.values())
        wants_early_morning = (
            day_index > 0
            and "morning" in sessions
            and not has_done_early
            and (has_early_candidate or bool(_EARLY_MORNING_RE.search(wishes_plain)))
        )
        if day_index == 0:
            day_start = start_vn
            current = start_vn
        else:
            early_hour = timedelta(hours=5, minutes=30) if wants_early_morning else timedelta(hours=8)
            day_start = (day_base + early_hour) if to_destination else (start_vn + timedelta(days=day_index))
            current = day_start
        if current >= day_end:
            raise PlannerError(
                "INVALID_DAY_WINDOW",
                "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.",
                422,
                action_hint="Bấm Sửa điều kiện để chọn giờ khởi hành sớm hơn hoặc tăng giờ kết thúc mỗi ngày (ví dụ tới 00:00–02:00).",
            )
        if day_index == 0 and overnight_inbound:
            tour_clock_start = max(effective_trip_arrival, day_base + timedelta(hours=7))
            day_span_hours = max(1.0, (day_end - tour_clock_start).total_seconds() / 3600.0)
        else:
            day_span_hours = (day_end - day_start).total_seconds() / 3600.0
        start_id = end_id if to_destination and day_index else origin_id
        location, stops, last_return = start_id, [], None
        prior_stops = [s for d in days for s in d.stops]
        day_distance = 0
        has_live_candidates = any(p.dataStatus != "fixture" for p in remaining.values())
        wishes_plain = plain(prefs.wishes)
        food_tour_mode = any(k in wishes_plain for k in ("food tour", "foodtour", "chuyen an", "an lien tuc"))
        cafe_hopping_mode = any(k in wishes_plain for k in ("cafe hopping", "ca phe hopping", "quan cafe lien tiep"))
        bar_hopping_mode = any(k in wishes_plain for k in ("bar hopping", "pub crawl", "nhieu quan bar", "nhieu bar"))
        wants_multi_hill = any(k in wishes_plain for k in ("nhieu doi", "cac doi", "san may nhieu"))
        max_cafes = 4 if cafe_hopping_mode else (2 if (day_span_hours >= 12 or prefs.dayEndHour >= 22) else 1)
        max_nightlife = 3 if bar_hopping_mode else 1
        max_meals = 5 if food_tour_mode else 3
        wants_market_wish = any(k in wishes_plain for k in ("cho", "mua sam"))
        wants_park_wish = any(k in wishes_plain for k in ("cong vien", "park"))
        wants_multi_beach = any(k in wishes_plain for k in ("nhieu bai bien", "cac bai bien", "tam bien ca ngay"))
        wants_temple_tour = any(k in wishes_plain for k in ("hanh huong", "di nhieu chua", "tour chua"))
        dietary_tokens = {plain(d) for d in (prefs.dietaryConstraints or [])}
        skip_all_meals = "skip_all_meals" in dietary_tokens or bool(re.search(r"\b(?:bo|khong)\s+(?:xep\s+)?(?:tat ca\s+)?(?:cac\s+)?(?:bua\s+an|an\s+uong|quan\s+an|nha\s+hang)\b", wishes_plain))
        skip_breakfast = "skip_breakfast" in dietary_tokens or "bo an sang" in wishes_plain or "khong an sang" in wishes_plain
        skip_lunch = "skip_lunch" in dietary_tokens or "bo an trua" in wishes_plain or "khong an trua" in wishes_plain
        skip_dinner = "skip_dinner" in dietary_tokens or "bo an toi" in wishes_plain or "khong an toi" in wishes_plain
        max_markets = 2 if wants_market_wish else 1
        pace_base = {"relaxed": 6, "balanced": 7, "packed": 8}.get(prefs.pace, 7)
        explicit_target = (
            prefs.stopsPerDay[day_index]
            if prefs.stopsPerDay and day_index < len(prefs.stopsPerDay)
            else None
        )
        target_units = explicit_target if explicit_target is not None else pace_base
        if day_index == 0 and start_id != end_id and remaining:
            inbound_secs = [
                leg.durationSeconds
                for p in remaining.values()
                if usable_leg((leg := matrix.get((start_id, p.canonicalId))), prefs.travelMode)
            ]
            if inbound_secs:
                earliest_arrival = day_start + timedelta(seconds=min(inbound_secs))
                if earliest_arrival.hour > 17 or (earliest_arrival.hour == 17 and earliest_arrival.minute >= 30):
                    target_units = max(2, round(target_units / 3))
                elif earliest_arrival.hour >= 12:
                    target_units = max(3, round(target_units * 2 / 3))
        sessions = set(prefs.activeSessions or ["morning", "afternoon", "evening"])
        if len(sessions) < 3 and explicit_target is None:
            target_units = max(3, round(target_units * len(sessions) / 3))
        days_left = max(1, prefs.days - day_index)
        if explicit_target is None and prefs.days > 1 and has_live_candidates:
            target_units = min(target_units, max(3, math.ceil(len(remaining) / days_left)))
        max_stops_today = (
            min(8, len(remaining))
            if not has_live_candidates
            else min(len(remaining), max(2, target_units + (2 if explicit_target is None else 0)))
        )
        day_visit_budget = min(int(max(4.0, day_span_hours - 1.5) * 60), max(420, target_units * 65))
        clock_jumps = 0
        for stop_idx in range(max_stops_today + 3):
            morning_floor = (day_base + timedelta(hours=7)) if (day_index == 0 and overnight_inbound and stop_idx == 0) else None
            current_tour_hour = 7 if current.date() < tour_date else current.hour
            day_visit_minutes = sum(s.visitDurationMinutes for s in stops)
            units_used = sum(max(1, s.place.activityWeight) for s in stops)
            has_remaining_locked = any(
                p.canonicalId in locked
                and (
                    (lt := _must_visit_timing_for(p, prefs)) is None
                    or lt.day is None
                    or lt.day == day_index + 1
                )
                for p in remaining.values()
            )
            has_any_meal_today = any(venue_kind(s.place) in {"restaurant", "seafood"} for s in stops)
            has_remaining_meal = any(venue_kind(p) in {"restaurant", "seafood"} for p in remaining.values())
            has_breakfast_today = _has_meal_in_window(stops, 5.0, 10.5)
            has_lunch_today = _has_meal_in_window(stops, 10.5, 14.5)
            has_dinner_today = _has_meal_in_window(stops, 17.0, 21.5)
            has_remaining_dinner = any(
                venue_kind(p) in {"restaurant", "seafood"}
                and getattr(p, "mealRole", None) not in {"breakfast", "lunch", "none"}
                and not _is_lunch_only_place(p)
                for p in remaining.values()
            )
            has_nightlife_today = any(
                _is_night_only_place(s.place) or venue_kind(s.place) == "nightlife"
                for s in stops
            )
            has_remaining_nightlife = any(
                _is_night_only_place(p) or venue_kind(p) == "nightlife"
                for p in remaining.values()
            )
            need_forced_meal = (
                explicit_target is None
                and not skip_all_meals
                and not has_any_meal_today
                and has_remaining_meal
                and current_tour_hour < 20
            )
            need_forced_dinner = (
                explicit_target is None
                and not skip_all_meals
                and not skip_dinner
                and prefs.dayEndHour >= 20
                and "evening" in sessions
                and not has_dinner_today
                and has_remaining_dinner
                and current_tour_hour < 20.5
            )
            want_early_slot = (
                has_live_candidates and stop_idx == 0 and current_tour_hour < 7.0 and has_early_candidate
            )
            want_breakfast_slot = (
                has_live_candidates and not food_tour_mode and not skip_all_meals
                and not skip_breakfast and "morning" in sessions
                and not want_early_slot and stop_idx <= 1 and current_tour_hour < 9.5 and not has_breakfast_today
            )
            want_lunch_slot = (
                has_live_candidates and not food_tour_mode and not skip_all_meals
                and not skip_lunch and not has_lunch_today and 11.0 <= current_tour_hour < 14.0
            )
            want_dinner_slot = (
                has_live_candidates and not food_tour_mode and not skip_all_meals
                and not skip_dinner and "evening" in sessions and prefs.dayEndHour >= 20
                and not has_dinner_today and 16.75 <= current_tour_hour < 20.5
            )
            need_forced_nightlife = (
                explicit_target is None
                and prefs.dayEndHour >= 22
                and "evening" in sessions
                and not has_nightlife_today
                and has_remaining_nightlife
                and current < day_end - timedelta(hours=1)
            )
            over_unit_budget = has_live_candidates and not has_remaining_locked and (
                units_used >= target_units or (len(stops) >= 3 and day_visit_minutes >= day_visit_budget)
            )
            if over_unit_budget and not need_forced_meal and not need_forced_dinner and not need_forced_nightlife:
                break
            paced_current = _initial_day_clock(
                day_start, day_end, current, stop_idx, day_index=day_index, allow_early=wants_early_morning,
            ) if has_live_candidates else current
            options = []
            previous_return = matrix.get((location, end_id))
            prev_kind = venue_kind(stops[-1].place) if stops else None
            for place in remaining.values():
                required = place.canonicalId in locked
                req_timing = _must_visit_timing_for(place, prefs) if required else None
                if required and req_timing and req_timing.day is not None and req_timing.day != day_index + 1:
                    continue
                req_bounds = _must_visit_bounds(req_timing, day_base, day_end) if required else None
                if not required and place.groupOffer and place.groupOffer.groupIndex in covered_groups:
                    continue
                if not required and place.dataStatus != "fixture":
                    if prefs.vibeMode == "strict" and has_matching_places and not place.activityMatches and not place.scoreBreakdown.get("vibe"):
                        continue
                    kind = venue_kind(place)
                    if over_unit_budget:
                        if need_forced_meal and kind not in {"restaurant", "seafood"}:
                            continue
                        if not need_forced_meal and need_forced_dinner and (
                            kind not in {"restaurant", "seafood"}
                            or getattr(place, "mealRole", None) in {"breakfast", "lunch", "none"}
                            or _is_lunch_only_place(place)
                        ):
                            continue
                        if not need_forced_meal and not need_forced_dinner and need_forced_nightlife and not (
                            _is_night_only_place(place) or kind == "nightlife"
                        ):
                            continue
                    bkey = brand_key(place.name)
                    place_slug = _canonical_place_slug(place.name)
                    place_temple = _is_temple_cluster_place(place)
                    if any(
                        plain(place.name) == plain(stop.place.name)
                        or (place_slug and place_slug == _canonical_place_slug(stop.place.name))
                        or (len(bkey) >= 6 and bkey == brand_key(stop.place.name))
                        or (
                            place_temple and _is_temple_cluster_place(stop.place)
                            and math.hypot(place.location.lat - stop.place.location.lat,
                                           place.location.lng - stop.place.location.lng) < 0.008
                        )
                        or (
                            kind is not None and kind == venue_kind(stop.place)
                            and math.hypot(place.location.lat - stop.place.location.lat,
                                           place.location.lng - stop.place.location.lng) < 0.0015
                        )
                        for stop in [*prior_stops, *stops]
                    ):
                        continue
                    subkind = _attraction_subkind(place)
                    prev_subkind = _attraction_subkind(stops[-1].place) if stops else None
                    max_trip_parks = max(2, prefs.days)
                    max_trip_beaches = max(2, prefs.days)
                    max_trip_shopping = max(1, (prefs.days + 1) // 2)
                    max_trip_temples = max(3, prefs.days + 1)
                    if (
                        (kind == "cafe" and not cafe_hopping_mode and prev_kind == "cafe") or
                        (kind == "cafe" and sum(1 for stop in stops if venue_kind(stop.place) == "cafe") >= max_cafes) or
                        (kind == "nightlife" and not bar_hopping_mode and prev_kind == "nightlife") or
                        (kind == "nightlife" and sum(1 for stop in stops if venue_kind(stop.place) == "nightlife") >= max_nightlife) or
                        (subkind is not None and subkind == prev_subkind) or
                        (subkind == "hill" and not wants_multi_hill and sum(1 for stop in stops if _attraction_subkind(stop.place) == "hill") >= 1) or
                        (kind == "park" and not wants_park_wish and prev_kind == "park") or
                        (kind == "park" and not wants_park_wish and sum(1 for stop in stops if venue_kind(stop.place) == "park") >= 1) or
                        (kind == "park" and not wants_park_wish and sum(1 for stop in [*prior_stops, *stops] if venue_kind(stop.place) == "park") >= max_trip_parks) or
                        (kind == "beach" and not wants_multi_beach and prev_kind == "beach") or
                        (kind == "beach" and not wants_multi_beach and sum(1 for stop in stops if venue_kind(stop.place) == "beach") >= 1) or
                        (kind == "beach" and not wants_multi_beach and sum(1 for stop in [*prior_stops, *stops] if venue_kind(stop.place) == "beach") >= max_trip_beaches) or
                        (kind in {"restaurant", "seafood"} and not food_tour_mode and not (over_unit_budget and need_forced_dinner) and prev_kind in {"restaurant", "seafood"}) or
                        (kind in {"restaurant", "seafood"} and sum(1 for stop in stops if venue_kind(stop.place) in {"restaurant", "seafood"}) >= max_meals) or
                        (kind in {"market", "shopping"} and sum(1 for stop in stops if venue_kind(stop.place) in {"market", "shopping"}) >= max_markets) or
                        (kind == "shopping" and not wants_market_wish and sum(1 for stop in [*prior_stops, *stops] if venue_kind(stop.place) == "shopping") >= max_trip_shopping) or
                        (kind in {"market", "shopping"} and prev_kind in {"market", "shopping"} and len(remaining) > 2) or
                        (not wants_temple_tour and is_temple_place(place) and (
                            sum(1 for stop in stops if is_temple_place(stop.place)) >= 2
                            or sum(1 for stop in [*prior_stops, *stops] if is_temple_place(stop.place)) >= max_trip_temples
                        )) or
                        (has_variety and stop_idx < 4 and kind is not None and kind not in {"restaurant", "seafood"} and any(kind == venue_kind(stop.place) for stop in stops) and not food_tour_mode and not cafe_hopping_mode)
                    ):
                        continue
                estimated = matrix.get((location, place.canonicalId))
                if not usable_leg(estimated, prefs.travelMode):
                    continue
                is_intra_region_leg = (location != origin_id) or (origin_id == end_id)
                if (
                    not required
                    and place.dataStatus != "fixture"
                    and kind in {"restaurant", "seafood", "cafe"}
                    and is_intra_region_leg
                    and estimated.distanceMeters is not None
                    and estimated.distanceMeters > 25_000
                ):
                    continue
                is_meal_venue = venue_kind(place) in {"restaurant", "seafood"}
                raw_arrival = paced_current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES)
                earliest_base = max(raw_arrival, morning_floor) if morning_floor is not None else raw_arrival
                if "morning" not in sessions and not is_meal_venue:
                    noon_floor = day_base + timedelta(hours=12)
                    if day_end >= noon_floor and earliest_base < noon_floor:
                        earliest_base = noon_floor
                if not required and place.dataStatus != "fixture" and not food_tour_mode and is_meal_venue:
                    if not _is_breakfast_venue(place):
                        lunch_floor = day_base + timedelta(hours=11)
                        if day_end >= lunch_floor and earliest_base < lunch_floor:
                            earliest_base = lunch_floor
                    if _has_meal_in_window(stops, 10.5, 14.5):
                        dinner_floor = day_base + timedelta(hours=17, minutes=30)
                        if day_end >= dinner_floor and earliest_base < dinner_floor:
                            earliest_base = dinner_floor
                if not required and place.dataStatus != "fixture" and venue_kind(place) == "nightlife":
                    if _is_sunset_bar(place):
                        bar_floor_hour = 16
                    elif not skip_all_meals and not skip_dinner and not _has_meal_in_window(stops, 17.0, 21.5) and has_remaining_dinner:
                        bar_floor_hour = 20
                    else:
                        bar_floor_hour = 18
                    bar_floor = day_base + timedelta(hours=bar_floor_hour)
                    if day_end >= bar_floor and earliest_base < bar_floor:
                        earliest_base = bar_floor
                if _is_night_only_place(place) or (over_unit_budget and not need_forced_meal and need_forced_dinner):
                    night_floor = day_base + timedelta(hours=18)
                    if day_end >= night_floor and earliest_base < night_floor:
                        earliest_base = night_floor
                if over_unit_budget and not need_forced_meal and not need_forced_dinner and need_forced_nightlife:
                    late_floor = day_base + timedelta(hours=20)
                    if day_end >= late_floor and earliest_base < late_floor:
                        earliest_base = late_floor
                if req_bounds is not None and earliest_base < req_bounds[0]:
                    earliest_base = req_bounds[0]
                slot = visit_window(place, earliest_base, day_end)
                if slot is None and paced_current > current and req_bounds is None and not _is_night_only_place(place) and not ("morning" not in sessions and not is_meal_venue) and not is_meal_venue:
                    slot = visit_window(place, current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES), day_end)
                if slot is None:
                    continue
                arrival, closing = slot
                if req_bounds is not None and arrival > req_bounds[1]:
                    continue
                if not required and place.dataStatus != "fixture" and not food_tour_mode and is_meal_venue and any(
                    venue_kind(prev.place) in {"restaurant", "seafood"}
                    and abs((arrival - prev.arriveAt).total_seconds()) < 3 * 3600
                    for prev in stops
                ):
                    continue
                fam = dish_family(place)
                if not required and fam is not None and not user_requested_dish(fam, wishes_plain):
                    if day_dish_counts.get(fam, 0) >= 1:
                        continue
                    if trip_dish_counts.get(fam, 0) >= max(2, (prefs.days + 1) // 2):
                        continue
                if not required and is_meal_venue:
                    stem = _brand_stem(place.name, prefs.region)
                    if stem and any(
                        _brand_stem(prev.place.name, prefs.region) == stem
                        for prev in [*prior_stops, *stops]
                        if venue_kind(prev.place) in {"restaurant", "seafood"}
                    ):
                        continue
                eff_arr_hour = arrival.hour + 24 if arrival.hour < 5 else arrival.hour
                if _is_night_only_place(place) and eff_arr_hour < 18:
                    continue
                if not required and _is_lunch_only_place(place) and eff_arr_hour >= 17:
                    continue
                if not required and not food_tour_mode and _is_unverified_breakfast_only(place) and eff_arr_hour >= 11:
                    continue
                if not required and place.dataStatus != "fixture" and venue_kind(place) == "nightlife":
                    if _is_sunset_bar(place):
                        bar_min_hour = 16
                    elif not skip_all_meals and not skip_dinner and not _has_meal_in_window(stops, 17.0, 21.5) and has_remaining_dinner:
                        bar_min_hour = 20
                    else:
                        bar_min_hour = 18
                    if eff_arr_hour < bar_min_hour:
                        continue
                if not required and place.dataStatus != "fixture" and _is_daytime_view_cafe(place) and eff_arr_hour >= 19:
                    continue
                if not required and place.preferredTimeSlot == "early_morning" and eff_arr_hour > 10:
                    continue
                if not required and place.dataStatus != "fixture" and len(sessions) < 3:
                    arr_h = arrival.hour + arrival.minute / 60.0
                    in_morning_meal = 7.0 <= arr_h <= 9.0 and is_meal_venue
                    in_lunch_meal = 11.0 <= arr_h <= 13.0 and is_meal_venue
                    in_dinner_meal = 18.0 <= arr_h <= 20.0 and is_meal_venue
                    if "morning" not in sessions and arr_h < 12.0 and not (in_morning_meal or in_lunch_meal):
                        continue
                    if "evening" not in sessions and arr_h >= 18.0 and not in_dinner_meal:
                        continue
                cost = trip_price(place.price, prefs.travelers)
                estimate = None if prefs.budgetHard else trip_price(place.reportedSpend, prefs.travelers)
                budget_cost = cost or estimate
                returning = matrix.get((place.canonicalId, end_id))
                est_return_dist = returning.distanceMeters if usable_leg(returning, prefs.travelMode) else 0
                est_drive_cost = (
                    transport_cost(prefs, distance_done + day_distance + estimated.distanceMeters + est_return_dist) or 0
                ) if include_transport else 0
                overrun = max(0, known_max + reported_max + budget_cost[1] + est_drive_cost - prefs.budgetVnd) if budget_cost else 0
                inbound_minutes = (arrival - current).total_seconds() / 60
                detour_minutes = 0
                if usable_leg(returning, prefs.travelMode) and (location == end_id or usable_leg(previous_return, prefs.travelMode)):
                    baseline = 0 if location == end_id else previous_return.durationSeconds
                    detour_minutes = max(0, (estimated.durationSeconds + returning.durationSeconds - baseline) / 60)
                best_match = max(place.activityMatches, key=lambda match: match.score, default=None)
                new_match = max(
                    (match for match in place.activityMatches if match.activityIndex not in covered_activities),
                    key=lambda match: match.score, default=None,
                )
                repeat_penalty = 0
                if new_match and new_match.score >= 5:
                    best_match = new_match
                elif place.dataStatus != "fixture" and has_matching_places and best_match and best_match.activityIndex in covered_activities:
                    repeat_penalty = 18
                    best_match = None
                if not required and fam is not None and not user_requested_dish(fam, wishes_plain) and trip_dish_counts.get(fam, 0) == 1:
                    repeat_penalty += 28
                coverage_bonus = 1.2 * coverage_weight * new_match.score if new_match and new_match.score >= 5 else 0
                wait_base = max(raw_arrival, morning_floor) if morning_floor is not None else raw_arrival
                wait_minutes = max(0.0, (arrival - wait_base).total_seconds() / 60.0)
                time_adj = _time_context_adjustment(place, arrival, stops, wishes_plain=wishes_plain, wait_minutes=wait_minutes, dietary_tokens=dietary_tokens)
                matched_night = place.dataStatus != "fixture" and bool(
                    re.search(r"\b(ve dem|ban dem|buoi toi|len den)\b", plain(" ".join(place.reasons)))
                )
                if matched_night and prefs.dayEndHour >= 20:
                    if eff_arr_hour < 17:
                        time_adj -= 35.0
                    elif eff_arr_hour >= 18:
                        time_adj += 15.0
                excess_penalty = 0.0
                if place.dataStatus != "fixture" and ((location != origin_id) or (origin_id == end_id)):
                    excess_in = max(0.0, inbound_minutes - 25.0)
                    excess_detour = max(0.0, detour_minutes - 25.0)
                    excess_penalty = excess_in * 0.8 + excess_detour * 0.8
                    if venue_kind(place) in {"restaurant", "seafood", "cafe"}:
                        excess_penalty += excess_in * 0.5
                utility = place.score + coverage_bonus + time_adj - repeat_penalty - inbound_minutes * 0.15 - detour_minutes * 0.15 - excess_penalty - 30 * overrun / prefs.budgetVnd
                # Try the earliest-closing required stop first, then compare optional stops by utility.
                # If a timed required stop is still far in the future (>75m away), let earlier stops fit first
                # as long as they won't make us miss the required stop's window.
                defer_timed_req = (
                    required
                    and req_bounds is not None
                    and (req_bounds[0] - (paced_current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES))).total_seconds() > 75 * 60
                )
                is_deferred = defer_timed_req or (
                    required and current_tour_hour < 16 and arrival.hour >= 17 and inbound_minutes >= 120
                )
                # Ensure optional stops do not overrun an upcoming timed required stop on this day.
                if not required:
                    opt_depart = arrival + timedelta(minutes=place.visitDurationMinutes)
                    overruns_timed = False
                    for other in remaining.values():
                        if other.canonicalId not in locked:
                            continue
                        ot = _must_visit_timing_for(other, prefs)
                        if ot and ot.day is not None and ot.day != day_index + 1:
                            continue
                        ob = _must_visit_bounds(ot, day_base, day_end)
                        # Only guard against overrunning a timed required stop whose window is still ahead today.
                        if (
                            ob is not None
                            and current < ob[1] - timedelta(minutes=30)
                            and opt_depart + timedelta(minutes=30) > ob[1]
                        ):
                            overruns_timed = True
                            break
                    if overruns_timed:
                        continue
                remaining_locked_count = sum(1 for other in remaining.values() if other.canonicalId in locked)
                slots_left_today = max(0, max_stops_today - len(stops))
                urgent_required = required and (
                    (req_bounds is not None and not defer_timed_req)
                    or (closing - arrival).total_seconds() <= 3 * 3600
                    or (
                        day_index == prefs.days - 1
                        and (
                            remaining_locked_count >= max(1, slots_left_today - 1)
                            or (day_end - current).total_seconds() <= 3.5 * 3600
                        )
                    )
                )
                effective_utility = utility + (12.0 if required and not urgent_required else 0.0)
                meal_slot_priority = 0
                if not required and place.dataStatus != "fixture":
                    if want_early_slot:
                        meal_slot_priority = 0 if _is_early_morning_place(place) else 1
                    elif want_breakfast_slot:
                        meal_slot_priority = 0 if (is_meal_venue and _is_breakfast_venue(place)) else 1
                    elif want_lunch_slot:
                        meal_slot_priority = 0 if (
                            is_meal_venue and getattr(place, "mealRole", None) not in {"breakfast", "dinner", "none"}
                        ) else 1
                    elif want_dinner_slot:
                        meal_slot_priority = 0 if (
                            is_meal_venue
                            and getattr(place, "mealRole", None) not in {"breakfast", "lunch", "none"}
                            and not _is_lunch_only_place(place)
                        ) else 1
                priority = (
                    is_deferred,
                    not urgent_required,
                    meal_slot_priority,
                    closing if urgent_required else day_end,
                    -effective_utility,
                    place.canonicalId,
                )
                jump_to_evening = is_deferred or (
                    (not required)
                    and (current_tour_hour < 16)
                    and ((arrival.hour >= 16 and inbound_minutes >= 120) or wait_minutes >= 120)
                )
                options.append((priority, place, detour_minutes, best_match, jump_to_evening, arrival))
            sorted_options = sorted(options, key=lambda item: item[0])
            if not (over_unit_budget and (need_forced_dinner or need_forced_nightlife)):
                daytime_options = [opt for opt in sorted_options if not opt[4]]
                if daytime_options:
                    sorted_options = [*daytime_options, *(opt for opt in sorted_options if opt[4])]
                elif (
                    sorted_options
                    and has_live_candidates
                    and clock_jumps < 2
                    and current_tour_hour < 15
                    and len(stops) < max_stops_today
                ):
                    # All currently available options require a long wait (>= 2h) or late-afternoon/evening jump.
                    # Before skipping lunch/afternoon, check if a remaining meal venue was only blocked by
                    # the 3-hour meal gap and can be visited earlier than the long-wait jump.
                    meal_stops = [s for s in stops if venue_kind(s.place) in {"restaurant", "seafood"}]
                    has_more_meals = (
                        len(meal_stops) < max_meals
                        and any(venue_kind(p) in {"restaurant", "seafood"} for p in remaining.values())
                    )
                    if meal_stops and has_more_meals:
                        cooldown_end = meal_stops[-1].arriveAt + timedelta(hours=3)
                        earliest_jump_arrival = min(opt[5] for opt in sorted_options)
                        if (
                            cooldown_end > current
                            and cooldown_end < earliest_jump_arrival - timedelta(minutes=45)
                            and cooldown_end < day_end - timedelta(minutes=60)
                        ):
                            current = cooldown_end
                            clock_jumps += 1
                            continue
            chosen = None
            for _, place, detour_minutes, activity, _, _ in sorted_options:
                try:
                    start_clock = paced_current if visit_window(place, paced_current + timedelta(seconds=(matrix.get((location, place.canonicalId)).durationSeconds), minutes=BUFFER_MINUTES), day_end) is not None else current
                    if "morning" not in sessions and venue_kind(place) not in {"restaurant", "seafood"}:
                        noon_anchor = day_base + timedelta(hours=12)
                        noon_start = noon_anchor - timedelta(
                            seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                        )
                        if noon_start > start_clock and day_end >= noon_anchor:
                            start_clock = noon_start
                    if place.canonicalId not in locked and place.dataStatus != "fixture" and not food_tour_mode and venue_kind(place) in {"restaurant", "seafood"}:
                        if not _is_breakfast_venue(place):
                            lunch_anchor = day_base + timedelta(hours=11)
                            lunch_start = lunch_anchor - timedelta(
                                seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                            )
                            if lunch_start > start_clock and day_end >= lunch_anchor:
                                start_clock = lunch_start
                        if _has_meal_in_window(stops, 10.5, 14.5):
                            dinner_anchor = day_base + timedelta(hours=17, minutes=30)
                            dinner_start = dinner_anchor - timedelta(
                                seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                            )
                            if dinner_start > start_clock and day_end >= dinner_anchor:
                                start_clock = dinner_start
                    if place.canonicalId not in locked and place.dataStatus != "fixture" and venue_kind(place) == "nightlife":
                        if _is_sunset_bar(place):
                            bar_floor_hour = 16
                        elif not skip_all_meals and not skip_dinner and not _has_meal_in_window(stops, 17.0, 21.5) and has_remaining_dinner:
                            bar_floor_hour = 20
                        else:
                            bar_floor_hour = 18
                        bar_anchor = day_base + timedelta(hours=bar_floor_hour)
                        bar_start = bar_anchor - timedelta(
                            seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                        )
                        if bar_start > start_clock and day_end >= bar_anchor:
                            start_clock = bar_start
                    if _is_night_only_place(place) or (over_unit_budget and not need_forced_meal and need_forced_dinner):
                        night_anchor = day_base + timedelta(hours=18)
                        night_start = night_anchor - timedelta(
                            seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                        )
                        if night_start > start_clock and day_end >= night_anchor:
                            start_clock = night_start
                    if over_unit_budget and not need_forced_meal and not need_forced_dinner and need_forced_nightlife:
                        late_anchor = day_base + timedelta(hours=20)
                        late_start = late_anchor - timedelta(
                            seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                        )
                        if late_start > start_clock and day_end >= late_anchor:
                            start_clock = late_start
                    place_req_timing = _must_visit_timing_for(place, prefs) if place.canonicalId in locked else None
                    place_req_bounds = _must_visit_bounds(place_req_timing, day_base, day_end) if place_req_timing else None
                    if place_req_bounds is not None:
                        timed_start = place_req_bounds[0] - timedelta(
                            seconds=matrix.get((location, place.canonicalId)).durationSeconds, minutes=BUFFER_MINUTES
                        )
                        if timed_start > start_clock:
                            start_clock = timed_start
                    visit, reason = await verify_visit(
                        routes, place, prefs, location, start_id, start_clock, day_end,
                        end_id=end_id,
                        earliest_floor=morning_floor,
                        preserve_departure=(morning_floor is not None),
                    )
                    if reason:
                        explanations.append(reason)
                    if visit is None:
                        continue
                    if place_req_bounds is not None and visit.arrive > place_req_bounds[1]:
                        continue
                    cost = trip_price(place.price, prefs.travelers)
                    estimate = None if prefs.budgetHard else trip_price(place.reportedSpend, prefs.travelers)
                    projected_distance = distance_done + day_distance + visit.leg.distanceMeters + visit.return_leg.distanceMeters
                    drive_cost = transport_cost(prefs, projected_distance) if include_transport else 0
                    if prefs.budgetHard and (cost is None or known_max + cost[1] + drive_cost > prefs.budgetVnd):
                        continue
                    issues = []
                    public_access = place.openingHoursQuality == "PUBLIC_ACCESS"
                    if public_access:
                        issues.append("PUBLIC_DAYLIGHT_WINDOW")
                    elif place.openingHoursQuality != "CURRENT_NEXT_7_DAYS":
                        issues.append("MOCK_HOURS" if place.dataStatus == "fixture" else "REGULAR_HOURS_RECHECK")
                    if cost is None and estimate is None:
                        issues.append("NO_PRICE")
                    elif cost is None:
                        issues.append("REVIEW_REPORTED_SPEND")
                    opening_verified = None if public_access or place.dataStatus == "fixture" or place.openingHoursQuality in ("MISSING", "UNVERIFIED") else True
                    chosen = PlanStop(place=place, arriveAt=visit.arrive, departAt=visit.depart, visitDurationMinutes=place.visitDurationMinutes, openAtArrival=opening_verified, openForFullVisit=opening_verified, locked=place.canonicalId in locked, leg=visit.leg, issues=issues)
                    if activity and activity.score >= 5:
                        chosen.matchedActivityIndex = activity.activityIndex
                        covered_activities.add(activity.activityIndex)
                    if place.groupOffer:
                        covered_groups.add(place.groupOffer.groupIndex)
                        covered_activities.update(place.groupOffer.matchedIndices)
                    last_return = visit.return_leg
                    day_distance += visit.leg.distanceMeters
                    if cost is not None:
                        known_min += cost[0]
                        known_max += cost[1]
                    elif estimate is not None:
                        reported_min += estimate[0]
                        reported_max += estimate[1]
                        reported_count += 1
                    else:
                        missing_count += 1
                    if visit.arrive > visit.earliest:
                        explanations.append(f"Chờ tới {visit.arrive:%H:%M} để {place.name} mở cửa; đã tính đủ {place.visitDurationMinutes} phút ghé thăm.")
                    longer = next(
                        (other for _, other, detour, _, _, _ in options
                         if other.score > place.score and detour >= detour_minutes + 15),
                        None,
                    )
                    if longer and not chosen.locked and len([e for e in explanations if e.startswith("Xếp ")]) < 2:
                        explanations.append(f"Xếp {place.name} trước {longer.name} vì ước tính ít đi vòng hơn khi tính cả chặng cuối.")
                    break
                except PlannerError:
                    if place.canonicalId in locked:
                        provider_failed_locked.add(place.canonicalId)
                    warnings.append(f"Không xác minh được chặng đến {place.name} bằng {prefs.travelMode}.")
            if not chosen:
                # If remaining restaurants/seafood were only skipped because of the 3-hour meal gap
                # (e.g. early lunch finished around noon), advance the clock to the next meal/evening slot
                # instead of ending the day at noon and leaving the entire afternoon/evening empty.
                if (
                    has_live_candidates
                    and clock_jumps < 2
                    and current < day_end - timedelta(minutes=90)
                    and len(stops) < max_stops_today
                ):
                    meal_stops = [s for s in stops if venue_kind(s.place) in {"restaurant", "seafood"}]
                    has_more_meals = (
                        sum(1 for s in stops if venue_kind(s.place) in {"restaurant", "seafood"}) < max_meals
                        and any(venue_kind(p) in {"restaurant", "seafood"} for p in remaining.values())
                    )
                    next_clock = None
                    if meal_stops and has_more_meals:
                        cooldown_end = meal_stops[-1].arriveAt + timedelta(hours=3)
                        dinner_floor = day_base + timedelta(hours=17, minutes=45)
                        if cooldown_end > current:
                            next_clock = cooldown_end
                        elif need_forced_dinner and dinner_floor > current:
                            next_clock = dinner_floor
                    if next_clock is not None and next_clock < day_end - timedelta(minutes=60):
                        current = next_clock
                        clock_jumps += 1
                        continue
                break
            stops.append(chosen)
            if fam := dish_family(chosen.place):
                day_dish_counts[fam] = day_dish_counts.get(fam, 0) + 1
                trip_dish_counts[fam] = trip_dish_counts.get(fam, 0) + 1
            current, location = chosen.departAt, chosen.place.canonicalId
            remaining.pop(location)
            if len(stops) >= max_stops_today:
                break
        if stops:
            has_timed_lock = any(
                s.locked and _must_visit_bounds(_must_visit_timing_for(s.place, prefs), day_base, day_end) is not None
                for s in stops
            )
            should_reorder = not has_timed_lock and not (day_index == 0 and overnight_inbound) and (not has_live_candidates or any(
                s.place.openingHoursQuality == "CURRENT_NEXT_7_DAYS" for s in stops
            ))
            if should_reorder:
                reordered, final_return, change = await improve_day_order(
                    stops, last_return, day_start, day_end, start_id, prefs, routes, matrix, end_id=end_id,
                    max_distance=day_distance + last_return.distanceMeters if include_transport else None,
                )
            else:
                reordered, final_return, change = stops, last_return, None
            if change:
                moved_names = {stop.place.name for stop in stops}
                explanations = [line for line in explanations if not (
                    line.startswith(("Chờ tới ", "Xếp ")) and any(name in line for name in moved_names)
                )]
                explanations.append(change)
            distance_done += sum(stop.leg.distanceMeters for stop in reordered) + final_return.distanceMeters
            days.append(DayPlan(day=day_index + 1, date=tour_date.isoformat(), stops=reordered,
                                endLeg=final_return if to_destination else None,
                                returnLeg=None if to_destination else final_return))
            if explicit_target is not None and len(reordered) < explicit_target:
                warnings.append(
                    f"Ngày {day_index + 1} chỉ xếp được {len(reordered)}/{explicit_target} điểm khả thi theo giờ mở cửa và thời gian di chuyển thực tế."
                )
        elif to_destination and day_index == 0 and start_id != end_id:
            direct = await routes.quote(start_id, end_id, prefs.travelMode, day_start)
            if not usable_leg(direct, prefs.travelMode):
                raise PlannerError(
                    "DESTINATION_NOT_REACHABLE",
                    f"Không tìm được tuyến đường bộ từ {prefs.origin} đến {prefs.region} (có thể do tuyến qua đảo hoặc nguồn định tuyến đang quá tải). Hãy đặt điểm xuất phát tại {prefs.region} hoặc thử lại.",
                )
            if include_transport and transport_cost(prefs, direct.distanceMeters) > prefs.budgetVnd:
                raise PlannerError("TRANSPORT_ABOVE_BUDGET", "Riêng tiền xe đến điểm kết thúc đã vượt ngân sách.")
            arrival = day_start + timedelta(seconds=direct.durationSeconds)
            distance_done = direct.distanceMeters
            days.append(DayPlan(day=1, date=tour_date.isoformat(), stops=[], endLeg=direct))
            if arrival > day_end:
                warnings.append(
                    f"Ngày 1 di chuyển từ {prefs.origin} đến {prefs.region} (dự kiến đến lúc {arrival:%H:%M}, sau mốc tham quan {day_end:%H:%M}); lịch tham quan bắt đầu từ Ngày 2."
                )
            else:
                warnings.append("Ngày đầu chỉ có chặng đến điểm kết thúc. Chưa tìm được điểm ghé phù hợp trong ngày này.")
    scheduled = {s.place.canonicalId for d in days for s in d.stops}
    missing = locked - scheduled
    if missing:
        by_id = {p.canonicalId: p for p in candidates}
        if missing <= provider_failed_locked:
            names = ", ".join(f"“{by_id[pid].name if pid in by_id else pid}”" for pid in sorted(missing))
            raise PlannerError(
                "PROVIDER_UNAVAILABLE",
                f"Nguồn định tuyến đang bị giới hạn lượt gọi tạm thời nên chưa xác minh được chặng đến điểm bắt buộc {names}.",
                503,
                [{"placeId": pid, "name": by_id[pid].name if pid in by_id else pid, "reason": "ROUTE_PROVIDER_RATE_LIMITED"} for pid in sorted(missing)],
                retryable=True,
                action_hint="Đợi 5–10 giây rồi bấm Thử lại (không cần đổi địa điểm bắt buộc).",
            )
        timing_names = {
            "morning": "buổi sáng (07–11h)",
            "lunch": "buổi trưa (11–14h)",
            "afternoon": "buổi chiều (14–17h30)",
            "evening": "buổi tối (17h30+)",
        }
        labels = []
        details = []
        for pid in sorted(missing):
            place = by_id.get(pid)
            name = place.name if place else pid
            timing = _must_visit_timing_for(place, prefs) if place else None
            slot_desc = None
            if timing:
                parts = []
                if timing.day:
                    parts.append(f"Ngày {timing.day}")
                if timing.mode == "exact" and timing.exactTime:
                    parts.append(f"lúc {timing.exactTime}")
                elif timing.mode in timing_names:
                    parts.append(timing_names[timing.mode])
                slot_desc = " ".join(parts) if parts else None
            labels.append(f"“{name}” ({slot_desc})" if slot_desc else f"“{name}”")
            details.append({"placeId": pid, "name": name, "requestedSlot": slot_desc, "reason": "HOURS_ROUTE_OR_BUDGET_CONFLICT"})
        raise PlannerError(
            "MUST_VISIT_CONFLICT",
            f"Không thể xếp điểm bắt buộc {', '.join(labels)} vì xung đột với giờ mở cửa thực tế, thời gian di chuyển hoặc trùng khung giờ với điểm khóa khác.",
            409,
            details,
            action_hint="Bấm Sửa điều kiện để đổi khung giờ sang Linh hoạt / giờ khác, tăng giờ kết thúc ngày, hoặc bỏ khóa bớt điểm bị trùng giờ.",
        )
    if not days:
        raise PlannerError(
            "NO_FEASIBLE_PLAN",
            "Chưa xếp được lịch trình khả thi trong khung giờ khởi hành, giờ mở cửa và ngân sách hiện tại.",
            409,
            action_hint="Bấm Sửa điều kiện để đổi giờ khởi hành sớm hơn, kéo dài giờ kết thúc ngày, tăng giới hạn km hoặc tắt ngân sách cứng.",
        )
    if len(days) < prefs.days:
        warnings.append(f"Chỉ xếp được {len(days)}/{prefs.days} ngày; chưa đủ địa điểm khả thi để lấp các ngày còn lại.")
    if not skip_all_meals:
        is_veg_trip = any(k in item for item in dietary_tokens for k in ("vegetarian", "vegan", "an chay", "chay"))
        empty_meal_days: set[int] = set()
        for day in days:
            if len(day.stops) >= 3 and not any(_is_meal_stop_for_warning(s.place, is_veg_trip) for s in day.stops):
                empty_meal_days.add(day.day)
                if is_veg_trip:
                    warnings.append(
                        f"Khu vực {prefs.region} hiện có ít quán thuần chay có giờ mở cửa xác minh trên bản đồ nên Ngày {day.day} chưa xếp được quán ăn; bạn có thể kiểm tra thêm quán chay gần nơi lưu trú."
                    )
                else:
                    warnings.append(
                        f"Ngày {day.day} chưa tìm được quán ăn phù hợp khung giờ mở cửa tại {prefs.region}; bạn có thể bổ sung quán ăn yêu thích vào điểm bắt buộc."
                    )
        skip_bf_trip = "skip_breakfast" in dietary_tokens or "bo an sang" in plain(prefs.wishes) or "khong an sang" in plain(prefs.wishes)
        sessions_trip = set(prefs.activeSessions or ["morning", "afternoon", "evening"])
        if not skip_bf_trip and "morning" in sessions_trip:
            missing_bf_days = [
                day.day for day in days
                if day.day not in empty_meal_days
                and len(day.stops) >= 3
                and day.stops[0].arriveAt.hour < 10
                and not _has_meal_in_window(day.stops, 5.0, 10.5)
            ]
            if missing_bf_days:
                day_labels = ", ".join(str(d) for d in missing_bf_days)
                warnings.append(
                    f"Ngày {day_labels}: ăn sáng tại khách sạn/homestay hoặc ăn các quán quanh khu lưu trú."
                )
    for place in remaining.values():
        if not place.openWindows:
            reason = ("không có khung giờ mở cửa phù hợp trong ngày đi"
                      if place.openingHoursQuality == "CURRENT_NEXT_7_DAYS" else "chưa xác định được giờ mở cửa")
            warnings.append(f"Chưa xếp {place.name} vì {reason}.")
    all_stops = [s for d in days for s in d.stops]
    legs = [s.leg for s in all_stops] + [leg for day in days if (leg := day.endLeg or day.returnLeg)]
    known = len(all_stops) - missing_count - reported_count
    distance_meters = sum(leg.distanceMeters for leg in legs)
    drive_cost = transport_cost(prefs, distance_meters)
    if drive_cost is None and not self_managed:
        warnings.append("Chưa có đủ thông tin để tính tiền đi xe.")
    if known_max + (drive_cost or 0) > prefs.budgetVnd:
        warnings.append("Chi phí các điểm có giá có thể vượt ngân sách." if drive_cost is None else
                        "Chi phí các điểm có giá và tiền xe đã tính có thể vượt ngân sách.")
    elif reported_count and known_max + (drive_cost or 0) + reported_max > prefs.budgetVnd:
        warnings.append("Cộng chi tiêu do khách báo, tổng tham khảo có thể vượt ngân sách.")
    if any(s.place.openingHoursQuality != "CURRENT_NEXT_7_DAYS" for s in all_stops):
        warnings.append("Giờ mở cửa tham khảo hoặc giả lập; cần kiểm tra lại gần ngày đi.")
    if any(s.place.openingHoursQuality == "PUBLIC_ACCESS" for s in all_stops):
        warnings.append("Khung ghé bãi biển ban ngày dựa trên dữ liệu lối vào công cộng. Điều kiện tắm biển cần xem tại chỗ.")
    return days, Totals(
        travelMinutes=math.ceil(sum(l.durationSeconds for l in legs) / 60),
        distanceKm=round(distance_meters / 1000, 1),
        costVndRange=[known_min, known_max] if known else None,
        transportCostVnd=drive_cost,
        reportedSpendVndRange=[reported_min, reported_max] if reported_count else None,
        reportedSpendCount=reported_count, unknownPriceCount=missing_count, costComplete=False,
    ), list(dict.fromkeys(warnings)), list(dict.fromkeys(explanations))
