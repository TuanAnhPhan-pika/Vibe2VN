from datetime import timedelta

from app.domain.experience import venue_kind
from app.domain.route_opening_check import BUFFER_MINUTES, usable_leg, verify_visit, visit_window
from app.errors import PlannerError
from app.services.intent_parser import plain


def _respects_time_rules(
    stops, arrivals, prefs, *, enforce_meal_floor: bool = True, enforce_meal_gap: bool = True,
) -> bool:
    from app.domain.planner import (
        _is_breakfast_venue,
        _is_lunch_only_place,
        _is_night_only_place,
        _is_sunset_bar,
        _is_unverified_breakfast_only,
    )

    wishes_plain = plain(prefs.wishes or "")
    food_tour_mode = any(k in wishes_plain for k in ("food tour", "foodtour", "chuyen an", "an lien tuc"))
    meal_arrivals = []
    for stop, arrival in zip(stops, arrivals, strict=True):
        place = stop.place
        if stop.locked or place.dataStatus == "fixture":
            continue
        eff_hour = arrival.hour + 24 if arrival.hour < 5 else arrival.hour
        kind = venue_kind(place)
        if _is_night_only_place(place) and eff_hour < 18:
            return False
        if kind == "nightlife" and eff_hour < (16 if _is_sunset_bar(place) else 18):
            return False
        if place.preferredTimeSlot == "early_morning" and eff_hour > 10:
            return False
        if _is_lunch_only_place(place) and eff_hour >= 17:
            return False
        if not food_tour_mode and _is_unverified_breakfast_only(place) and eff_hour >= 11:
            return False
        if kind in {"restaurant", "seafood"} and not food_tour_mode:
            if enforce_meal_floor and not _is_breakfast_venue(place) and eff_hour < 11:
                return False
            if enforce_meal_gap and any(abs((arrival - prev).total_seconds()) < 3 * 3600 for prev in meal_arrivals):
                return False
            meal_arrivals.append(arrival)
    return True


def _baseline_meal_flags(stops) -> tuple[bool, bool]:
    from app.domain.planner import _is_breakfast_venue

    meal_arrivals = []
    meal_floor_ok = True
    meal_gap_ok = True
    for stop in stops:
        place = stop.place
        if stop.locked or place.dataStatus == "fixture" or venue_kind(place) not in {"restaurant", "seafood"}:
            continue
        eff_hour = stop.arriveAt.hour + 24 if stop.arriveAt.hour < 5 else stop.arriveAt.hour
        if not _is_breakfast_venue(place) and eff_hour < 11:
            meal_floor_ok = False
        if any(abs((stop.arriveAt - prev).total_seconds()) < 3 * 3600 for prev in meal_arrivals):
            meal_gap_ok = False
        meal_arrivals.append(stop.arriveAt)
    return meal_floor_ok, meal_gap_ok


def _matrix_effort_and_arrivals(stops, start, day_end, origin_id, mode, matrix, end_id):
    location, current, effort = origin_id, start, 0.0
    arrivals = []
    for stop in stops:
        leg = matrix.get((location, stop.place.canonicalId))
        if not usable_leg(leg, mode):
            return None, []
        arrival = current + timedelta(seconds=leg.durationSeconds, minutes=BUFFER_MINUTES)
        slot = visit_window(stop.place, arrival, day_end)
        if slot is None:
            return None, []
        arrivals.append(slot[0])
        effort += leg.durationSeconds + (slot[0] - arrival).total_seconds()
        current = slot[0] + timedelta(minutes=stop.visitDurationMinutes)
        location = stop.place.canonicalId
    returning = matrix.get((location, end_id))
    if not usable_leg(returning, mode):
        return None, []
    return effort + returning.durationSeconds, arrivals


def matrix_effort(stops, start, day_end, origin_id, mode, matrix, end_id):
    effort, _ = _matrix_effort_and_arrivals(stops, start, day_end, origin_id, mode, matrix, end_id)
    return effort


def verified_effort(stops, start, returning):
    drive = returning.durationSeconds
    wait = 0.0
    for stop in stops:
        drive += stop.leg.durationSeconds
        wait += max(0, (stop.arriveAt - start).total_seconds() - stop.leg.durationSeconds - BUFFER_MINUTES * 60)
        start = stop.departAt
    return drive + wait, wait


async def improve_day_order(stops, returning, start, day_end, origin_id, prefs, routes, matrix, *, end_id=None, max_distance=None):
    if len(stops) < 2 or returning is None or verified_effort(stops, start, returning)[1] < 20 * 60:
        return stops, returning, None
    mode = prefs.travelMode
    end_id = end_id or origin_id
    baseline = matrix_effort(stops, start, day_end, origin_id, mode, matrix, end_id)
    if baseline is None:
        return stops, returning, None
    best, best_effort = stops, baseline - 5 * 60
    enforce_meal_floor, enforce_meal_gap = _baseline_meal_flags(stops)
    # Try moving one complete stop at a time. A package stop remains indivisible.
    for index, stop in enumerate(stops):
        remainder = stops[:index] + stops[index + 1:]
        for target in range(len(stops)):
            if target == index:
                continue
            candidate = [*remainder[:target], stop, *remainder[target:]]
            effort, arrivals = _matrix_effort_and_arrivals(candidate, start, day_end, origin_id, mode, matrix, end_id)
            if effort is not None and effort < best_effort and _respects_time_rules(
                candidate, arrivals, prefs, enforce_meal_floor=enforce_meal_floor, enforce_meal_gap=enforce_meal_gap,
            ):
                best, best_effort = candidate, effort
    if best is stops:
        return stops, returning, None

    updated, location, current = [], origin_id, start
    for stop in best:
        try:
            visit, _ = await verify_visit(routes, stop.place, prefs, location, origin_id, current, day_end, end_id=end_id)
        except PlannerError:
            return stops, returning, None
        if visit is None:
            return stops, returning, None
        updated.append(stop.model_copy(update={"arriveAt": visit.arrive, "departAt": visit.depart, "leg": visit.leg}))
        current, location = visit.depart, stop.place.canonicalId

    if not _respects_time_rules(
        updated, [s.arriveAt for s in updated], prefs,
        enforce_meal_floor=enforce_meal_floor, enforce_meal_gap=enforce_meal_gap,
    ):
        return stops, returning, None
    if max_distance is not None and sum(stop.leg.distanceMeters for stop in updated) + visit.return_leg.distanceMeters > max_distance:
        return stops, returning, None
    old_effort, _ = verified_effort(stops, start, returning)
    new_effort, _ = verified_effort(updated, start, visit.return_leg)
    improvement = int((old_effort - new_effort) // 60)
    if improvement < 5:
        return stops, returning, None
    return updated, visit.return_leg, f"Đã đổi thứ tự ghé để giảm khoảng {improvement} phút chạy xe và chờ."
