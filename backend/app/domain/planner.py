import math
import re
from datetime import timedelta

from app.domain.day_order import improve_day_order
from app.domain.experience import infer_time_contexts, venue_kind
from app.domain.route_opening_check import BUFFER_MINUTES, usable_leg, verify_visit, visit_window
from app.domain.visit_cost import transport_cost, trip_price
from app.errors import PlannerError
from app.schemas import DayPlan, Place, PlanStop, Preferences, RouteMatrix, Totals
from app.services.intent_parser import plain
from app.timezones import VN


def _initial_day_clock(day_start, day_end, current, stop_index: int, *, day_index: int = 0):
    if stop_index == 0 and day_index > 0 and day_start.hour < 8 and (day_end - day_start).total_seconds() >= 10 * 3600:
        anchor = day_start.replace(hour=8, minute=0, second=0, microsecond=0)
        if anchor > current:
            return anchor
    return current


def _time_context_adjustment(place: Place, arrival, stops: list[PlanStop]) -> float:
    if place.dataStatus == "fixture":
        return 0.0
    hour = arrival.hour + arrival.minute / 60.0
    effective_hour = hour + 24.0 if arrival.hour < 5 else hour
    contexts = set(infer_time_contexts(place))
    score = 0.0
    if contexts & {"evening", "night"}:
        score += 14.0 if effective_hour >= 17.5 else (-22.0 if effective_hour < 16.5 else 0.0)
        if effective_hour >= 20.5:
            score += 6.0
    if contexts & {"sunset", "golden_hour"}:
        score += 12.0 if 16.0 <= effective_hour <= 18.5 else (-10.0 if effective_hour < 14.0 else 0.0)
    if contexts & {"morning", "sunrise"}:
        score += 10.0 if effective_hour < 11.0 else (-10.0 if effective_hour >= 15.0 else 0.0)
    if contexts & {"noon"}:
        score += 8.0 if 11.0 <= effective_hour <= 13.75 else 0.0
    kind = venue_kind(place)
    if kind in {"restaurant", "seafood"}:
        is_breakfast = bool(
            re.search(r"\b(phở|bún|cháo|xôi)\b", place.name.lower())
            or re.search(r"\b(pho bo|pho ga|bun bo|bun rieu|bun ca|banh mi|hu tieu|banh canh|diem tam|an sang)\b", plain(place.name))
        )
        if effective_hour < 10.75 and not is_breakfast:
            score -= 18.0
        for prev in stops:
            if venue_kind(prev.place) in {"restaurant", "seafood"}:
                gap_hours = abs((arrival - prev.arriveAt).total_seconds()) / 3600.0
                if gap_hours < 3.5:
                    score -= 25.0
                    break
        if 11.25 <= effective_hour <= 13.5 or 17.5 <= effective_hour <= 20.5 or effective_hour >= 21.5:
            score += 6.0
    elif kind is None and 8.0 <= effective_hour <= 17.5:
        score += 6.0
        if stops and venue_kind(stops[-1].place) in {"restaurant", "seafood", "cafe"}:
            score += 4.0
    elif effective_hour >= 20.5 and not (contexts & {"evening", "night"}):
        score -= 8.0
    return score


async def schedule(
    candidates: list[Place], prefs: Preferences, locked: set[str], origin_id: str, routes, matrix: RouteMatrix,
    *, destination_id: str | None = None,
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
    has_matching_places = any(place.activityMatches and place.openWindows for place in candidates)
    has_variety = len({
        kind for place in candidates if place.activityMatches and place.openWindows and (kind := venue_kind(place))
    }) >= 3
    weights = prefs.weights.model_dump()
    coverage_weight = weights["vibe"] / sum(weights.values())
    for day_index in range(prefs.days):
        current = prefs.startAt.astimezone(VN) + timedelta(days=day_index)
        day_start = current
        day_end = day_start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=prefs.dayEndHour)
        if current >= day_end:
            raise PlannerError("INVALID_DAY_WINDOW", "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.", 422)
        day_span_hours = (day_end - day_start).total_seconds() / 3600.0
        start_id = end_id if to_destination and day_index else origin_id
        location, stops, last_return = start_id, [], None
        prior_stops = [s for d in days for s in d.stops]
        day_distance = 0
        has_live_candidates = any(p.dataStatus != "fixture" for p in remaining.values())
        max_cafes = 2 if (day_span_hours >= 12 or prefs.dayEndHour >= 22) else 1
        max_meals = 3 if day_span_hours >= 13 else 2
        wants_market_wish = any(k in plain(prefs.wishes) for k in ("cho", "mua sam"))
        max_markets = 2 if (prefs.days == 1 or wants_market_wish) else 1
        days_left = max(1, prefs.days - day_index)
        max_stops_today = (
            min(8, len(remaining))
            if not has_live_candidates
            else min(7, len(remaining))
            if prefs.days == 1
            else max(2, min(6, math.ceil(len(remaining) / days_left)))
        )
        for stop_idx in range(max_stops_today):
            day_visit_minutes = sum(s.visitDurationMinutes for s in stops)
            has_remaining_locked = any(p.canonicalId in locked for p in remaining.values())
            if prefs.days > 1 and has_live_candidates and not has_remaining_locked and len(stops) >= 2 and day_visit_minutes >= 330:
                break
            paced_current = _initial_day_clock(day_start, day_end, current, stop_idx, day_index=day_index) if has_live_candidates else current
            options = []
            previous_return = matrix.get((location, end_id))
            prev_kind = venue_kind(stops[-1].place) if stops else None
            for place in remaining.values():
                required = place.canonicalId in locked
                if not required and place.groupOffer and place.groupOffer.groupIndex in covered_groups:
                    continue
                if not required and place.dataStatus != "fixture":
                    if prefs.vibeMode == "strict" and has_matching_places and not place.activityMatches and not place.scoreBreakdown.get("vibe"):
                        continue
                    kind = venue_kind(place)
                    if any(
                        plain(place.name) == plain(stop.place.name) or (
                            kind is not None and kind == venue_kind(stop.place)
                            and math.hypot(place.location.lat - stop.place.location.lat,
                                           place.location.lng - stop.place.location.lng) < 0.0015
                        )
                        for stop in [*prior_stops, *stops]
                    ):
                        continue
                    if (
                        (kind == "cafe" and sum(1 for stop in stops if venue_kind(stop.place) == "cafe") >= max_cafes) or
                        (kind in {"restaurant", "seafood"} and sum(1 for stop in stops if venue_kind(stop.place) in {"restaurant", "seafood"}) >= max_meals) or
                        (kind in {"market", "shopping"} and sum(1 for stop in stops if venue_kind(stop.place) in {"market", "shopping"}) >= max_markets) or
                        (kind in {"market", "shopping"} and prev_kind in {"market", "shopping"} and len(remaining) > 2) or
                        (has_variety and stop_idx < 4 and kind is not None and any(kind == venue_kind(stop.place) for stop in stops))
                    ):
                        continue
                estimated = matrix.get((location, place.canonicalId))
                if not usable_leg(estimated, prefs.travelMode):
                    continue
                slot = visit_window(place, paced_current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES), day_end)
                if slot is None and paced_current > current:
                    slot = visit_window(place, current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES), day_end)
                if slot is None:
                    continue
                arrival, closing = slot
                if (
                    not required
                    and place.dataStatus != "fixture"
                    and re.search(r"\b(cho dem|night market)\b", plain(place.name))
                    and arrival.hour < 18
                ):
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
                coverage_bonus = 1.2 * coverage_weight * new_match.score if new_match and new_match.score >= 5 else 0
                time_adj = _time_context_adjustment(place, arrival, stops)
                matched_night = place.dataStatus != "fixture" and bool(
                    re.search(r"\b(ve dem|ban dem|buoi toi|len den)\b", plain(" ".join(place.reasons)))
                )
                if matched_night and prefs.dayEndHour >= 20:
                    if arrival.hour < 17:
                        time_adj -= 35.0
                    elif arrival.hour >= 18:
                        time_adj += 15.0
                utility = place.score + coverage_bonus + time_adj - repeat_penalty - inbound_minutes * 0.15 - detour_minutes * 0.15 - 30 * overrun / prefs.budgetVnd
                # Try the earliest-closing required stop first, then compare optional stops by utility.
                priority = (not required, closing if required else day_end, -utility, place.canonicalId)
                options.append((priority, place, detour_minutes, best_match))
            chosen = None
            for _, place, detour_minutes, activity in sorted(options, key=lambda item: item[0]):
                try:
                    start_clock = paced_current if visit_window(place, paced_current + timedelta(seconds=(matrix.get((location, place.canonicalId)).durationSeconds), minutes=BUFFER_MINUTES), day_end) is not None else current
                    visit, reason = await verify_visit(routes, place, prefs, location, start_id, start_clock, day_end, end_id=end_id)
                    if reason:
                        explanations.append(reason)
                    if visit is None:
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
                        (other for _, other, detour, _ in options
                         if other.score > place.score and detour >= detour_minutes + 15),
                        None,
                    )
                    if longer and not chosen.locked and len([e for e in explanations if e.startswith("Xếp ")]) < 2:
                        explanations.append(f"Xếp {place.name} trước {longer.name} vì ước tính ít đi vòng hơn khi tính cả chặng cuối.")
                    break
                except PlannerError:
                    warnings.append(f"Không xác minh được chặng đến {place.name} bằng {prefs.travelMode}.")
            if not chosen:
                break
            stops.append(chosen)
            current, location = chosen.departAt, chosen.place.canonicalId
            remaining.pop(location)
        if stops:
            should_reorder = not has_live_candidates or any(
                s.place.openingHoursQuality == "CURRENT_NEXT_7_DAYS" for s in stops
            )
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
            days.append(DayPlan(day=day_index + 1, date=day_start.date().isoformat(), stops=reordered,
                                endLeg=final_return if to_destination else None,
                                returnLeg=None if to_destination else final_return))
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
            days.append(DayPlan(day=1, date=day_start.date().isoformat(), stops=[], endLeg=direct))
            if arrival > day_end:
                warnings.append(
                    f"Ngày 1 di chuyển từ {prefs.origin} đến {prefs.region} (dự kiến đến lúc {arrival:%H:%M}, sau mốc tham quan {day_end:%H:%M}); lịch tham quan bắt đầu từ Ngày 2."
                )
            else:
                warnings.append("Ngày đầu chỉ có chặng đến điểm kết thúc. Chưa tìm được điểm ghé phù hợp trong ngày này.")
    scheduled = {s.place.canonicalId for d in days for s in d.stops}
    missing = locked - scheduled
    if missing:
        raise PlannerError("MUST_VISIT_CONFLICT", "Không thể xếp đủ các điểm bắt buộc trong giờ mở cửa, ngân sách và khung ngày đã chọn. Hãy đổi ngày/giờ hoặc điều kiện.", details=[{"placeId": p, "reason": "HOURS_ROUTE_OR_BUDGET_CONFLICT"} for p in sorted(missing)])
    if not days:
        raise PlannerError("NO_FEASIBLE_PLAN", "Chưa tìm được lịch khả thi. Hãy nới phạm vi, đổi giờ/ngày hoặc ngân sách; không có tuyến/giờ xác minh sẽ không được giả định là hợp lệ.")
    if len(days) < prefs.days:
        warnings.append(f"Chỉ xếp được {len(days)}/{prefs.days} ngày; chưa đủ địa điểm khả thi để lấp các ngày còn lại.")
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
