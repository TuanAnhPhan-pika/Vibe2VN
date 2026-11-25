from datetime import timedelta

from app.domain.route_opening_check import BUFFER_MINUTES, usable_leg, verify_visit, visit_window
from app.errors import PlannerError


def matrix_effort(stops, start, day_end, origin_id, mode, matrix, end_id):
    location, current, effort = origin_id, start, 0.0
    for stop in stops:
        leg = matrix.get((location, stop.place.canonicalId))
        if not usable_leg(leg, mode):
            return None
        arrival = current + timedelta(seconds=leg.durationSeconds, minutes=BUFFER_MINUTES)
        slot = visit_window(stop.place, arrival, day_end)
        if slot is None:
            return None
        effort += leg.durationSeconds + (slot[0] - arrival).total_seconds()
        current = slot[0] + timedelta(minutes=stop.visitDurationMinutes)
        location = stop.place.canonicalId
    returning = matrix.get((location, end_id))
    if not usable_leg(returning, mode):
        return None
    return effort + returning.durationSeconds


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
    # Try moving one complete stop at a time. A package stop remains indivisible.
    for index, stop in enumerate(stops):
        remainder = stops[:index] + stops[index + 1:]
        for target in range(len(stops)):
            if target == index:
                continue
            candidate = [*remainder[:target], stop, *remainder[target:]]
            effort = matrix_effort(candidate, start, day_end, origin_id, mode, matrix, end_id)
            if effort is not None and effort < best_effort:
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

    if max_distance is not None and sum(stop.leg.distanceMeters for stop in updated) + visit.return_leg.distanceMeters > max_distance:
        return stops, returning, None
    old_effort, _ = verified_effort(stops, start, returning)
    new_effort, _ = verified_effort(updated, start, visit.return_leg)
    improvement = int((old_effort - new_effort) // 60)
    if improvement < 5:
        return stops, returning, None
    return updated, visit.return_leg, f"Đã đổi thứ tự ghé để giảm khoảng {improvement} phút chạy xe và chờ."
