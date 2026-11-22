from app.errors import PlannerError


def filter_by_road(candidates, origin_id, matrix, prefs, locked):
    valid, warnings = [], []
    for place in candidates:
        leg = matrix.get((origin_id, place.canonicalId))
        reason = None
        if place.businessStatus != "OPERATIONAL":
            reason = "BUSINESS_NOT_OPERATIONAL"
        elif not leg or leg.routeStatus != "OK" or leg.distanceMeters is None or leg.durationSeconds is None or leg.mode != prefs.travelMode:
            reason = "NO_ROUTE"
        elif leg.distanceMeters > prefs.maxOneWayKm * 1000:
            reason = "OUTSIDE_MAX_KM"
        if reason:
            if place.canonicalId in locked:
                raise PlannerError("MUST_VISIT_CONFLICT", f"Điểm bắt buộc “{place.name}” không đáp ứng điều kiện. Hãy đổi ngày/giới hạn hoặc bỏ bắt buộc.", details=[{"placeId": place.canonicalId, "reason": reason}])
            warnings.append(f"Loại {place.name}: {reason}.")
        else:
            place.distanceFromOriginMeters = leg.distanceMeters
            valid.append(place)
    return valid, warnings
