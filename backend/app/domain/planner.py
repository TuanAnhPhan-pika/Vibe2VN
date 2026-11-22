import math
from datetime import timedelta
from app.errors import PlannerError
from app.providers.google_places import VN
from app.schemas import DayPlan, PlanStop, Totals

BUFFER_MINUTES = 5


def covering_slot(place, earliest, day_end):
    duration = timedelta(minutes=place.visitDurationMinutes)
    for window in sorted(place.openWindows, key=lambda w: w.start):
        arrive = max(earliest, window.start)
        if arrive + duration <= min(window.end, day_end):
            return arrive
    return None


async def schedule(candidates, prefs, locked, origin_id, routes, matrix):
    remaining = {p.canonicalId: p for p in candidates}
    days, warnings, explanations = [], [], []
    known_max = known_min = 0
    for day_index in range(prefs.days):
        current = prefs.startAt.astimezone(VN) + timedelta(days=day_index)
        day_end = current.replace(hour=prefs.dayEndHour, minute=0, second=0, microsecond=0)
        if current >= day_end:
            raise PlannerError("INVALID_DAY_WINDOW", "Giờ khởi hành phải sớm hơn giờ kết thúc ngày.", 422)
        location, stops, last_return = origin_id, [], None
        attempted = set()
        for _ in range(min(5, len(remaining))):
            options = []
            for place in remaining.values():
                if place.canonicalId in attempted:
                    continue
                estimated = matrix.get((location, place.canonicalId))
                if not estimated or estimated.routeStatus != "OK" or estimated.durationSeconds is None:
                    continue
                arrival = covering_slot(place, current + timedelta(seconds=estimated.durationSeconds, minutes=BUFFER_MINUTES), day_end)
                if arrival is None:
                    continue
                # Must-visits lead. Then score minus transit and waiting penalties.
                wait = (arrival - current).total_seconds() / 60
                utility = place.score - wait * 0.15 + (1000 if place.canonicalId in locked else 0)
                options.append((utility, place))
            chosen = None
            for _, place in sorted(options, key=lambda item: (-item[0], item[1].canonicalId)):
                attempted.add(place.canonicalId)
                try:
                    leg = await routes.quote(location, place.canonicalId, prefs.travelMode, current)
                    if leg.routeStatus != "OK" or leg.durationSeconds is None or leg.mode != prefs.travelMode:
                        continue
                    if location == origin_id and (leg.distanceMeters is None or leg.distanceMeters > prefs.maxOneWayKm * 1000):
                        continue
                    earliest = current + timedelta(seconds=leg.durationSeconds, minutes=BUFFER_MINUTES)
                    arrive = covering_slot(place, earliest, day_end)
                    if arrive is None:
                        explanations.append(f"Không ghé {place.name} ở khung này: không đủ giờ mở cửa cho toàn bộ lượt thăm.")
                        continue
                    depart = arrive + timedelta(minutes=place.visitDurationMinutes)
                    return_leg = await routes.quote(place.canonicalId, origin_id, prefs.travelMode, depart)
                    if return_leg.routeStatus != "OK" or return_leg.durationSeconds is None or depart + timedelta(seconds=return_leg.durationSeconds, minutes=BUFFER_MINUTES) > day_end:
                        continue
                    lo, hi = place.price.minVnd, place.price.maxVnd
                    if prefs.budgetHard and (hi is None or known_max + hi * prefs.travelers > prefs.budgetVnd):
                        continue
                    issues = []
                    if place.openingHoursQuality != "CURRENT_NEXT_7_DAYS":
                        issues.append("MOCK_HOURS" if place.dataStatus == "fixture" else "REGULAR_HOURS_RECHECK")
                    if lo is None:
                        issues.append("NO_PRICE")
                    chosen = PlanStop(place=place, arriveAt=arrive, departAt=depart, visitDurationMinutes=place.visitDurationMinutes, openAtArrival=True if place.dataStatus != "fixture" else None, openForFullVisit=True if place.dataStatus != "fixture" else None, locked=place.canonicalId in locked, leg=leg, issues=issues)
                    last_return = return_leg
                    known_min += (lo or 0) * prefs.travelers
                    known_max += (hi or 0) * prefs.travelers
                    if arrive > earliest:
                        explanations.append(f"Chờ tới {arrive:%H:%M} để {place.name} mở cửa; đã tính đủ {place.visitDurationMinutes} phút ghé thăm.")
                    break
                except PlannerError:
                    warnings.append(f"Không xác minh được chặng đến {place.name} bằng {prefs.travelMode}.")
            if not chosen:
                break
            stops.append(chosen)
            current, location = chosen.departAt, chosen.place.canonicalId
            remaining.pop(location)
            attempted.clear()
        if stops:
            days.append(DayPlan(day=day_index + 1, date=current.date().isoformat(), stops=stops, returnLeg=last_return))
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
            warnings.append(f"{place.name}: UNKNOWN_HOURS, chưa đưa vào lịch.")
    all_stops = [s for d in days for s in d.stops]
    legs = [s.leg for s in all_stops] + [d.returnLeg for d in days if d.returnLeg]
    unknown = sum(s.place.price.minVnd is None for s in all_stops)
    known = len(all_stops) - unknown
    warnings.append("Chi phí chỉ gồm các lượt ghé có giá tham khảo; chưa gồm xăng xe, phí đường, lưu trú và các khoản chưa biết.")
    if known_max > prefs.budgetVnd:
        warnings.append("Tổng phần chi phí đã biết có thể vượt ngân sách.")
    if any(s.place.openingHoursQuality != "CURRENT_NEXT_7_DAYS" for s in all_stops):
        warnings.append("Giờ mở cửa tham khảo hoặc giả lập; cần kiểm tra lại gần ngày đi.")
    return days, Totals(travelMinutes=math.ceil(sum(l.durationSeconds for l in legs) / 60), distanceKm=round(sum(l.distanceMeters for l in legs) / 1000, 1), costVndRange=[known_min, known_max] if known else None, unknownPriceCount=unknown, costComplete=False), warnings, explanations
