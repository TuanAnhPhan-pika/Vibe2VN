from app.errors import PlannerError


async def replan(request, pipeline):
    old = request.plan
    prefs = old.preferences.model_copy(deep=True)
    old_stops = {s.place.canonicalId: s for d in old.days for s in d.stops}
    place_id = request.placeId
    if request.action in ("lock", "unlock", "remove", "replace") and place_id not in old_stops:
        raise PlannerError("INVALID_STOP", "Chọn một điểm trong lịch trình hiện tại.", 422)
    # Persist all current locks in the *request*, never in server storage.
    locks = set(prefs.mustVisit) | {pid for pid, stop in old_stops.items() if stop.locked}
    timings = dict(prefs.mustVisitTimings)
    if request.action == "lock":
        locks.add(place_id)
        timings.pop(old_stops[place_id].place.name, None)
        if request.timing is not None:
            timings[place_id] = request.timing
    elif request.action == "unlock":
        locks.discard(place_id)
        locks.discard(old_stops[place_id].place.name)
        timings.pop(place_id, None)
        timings.pop(old_stops[place_id].place.name, None)
        # A hard clause must also be removed explicitly when unlocking its resolved stop.
        if any(old_stops[place_id].place.name.lower() in c.lower() for c in prefs.wishes.split(';') if 'nhất định ghé' in c.lower() or 'bắt buộc ghé' in c.lower()):
            raise PlannerError("HARD_WISH_REMAINS", "Hãy sửa mong muốn bắt buộc trong điều kiện chuyến đi trước khi bỏ khóa.")
    elif request.action in ("remove", "replace"):
        if old_stops[place_id].locked or place_id in locks or old_stops[place_id].place.name in locks:
            raise PlannerError("LOCKED_STOP", "Điểm này đang bắt buộc. Bỏ khóa trước khi xóa.")
        prefs.avoid = sorted(set(prefs.avoid + [place_id]))
        if request.action == "replace":
            replacement = request.replacementPlaceId
            if replacement in old_stops or replacement not in {p.canonicalId for p in old.candidates}:
                raise PlannerError("INVALID_REPLACEMENT", "Chọn một địa điểm khác trong danh sách ứng viên.", 422)
            locks.add(replacement)
    elif request.action == "set_mode":
        if request.travelMode is None:
            raise PlannerError("MODE_REQUIRED", "Cần chọn phương tiện mới.", 422)
        if prefs.travelMode != request.travelMode:
            prefs.transport = None
        prefs.travelMode = request.travelMode
    if request.action == "update_preferences":
        if request.preferences is None:
            raise PlannerError("PREFERENCES_REQUIRED", "Cần gửi điều kiện chuyến đi mới.", 422)
        avoid_set = set(request.preferences.avoid)
        kept_locks = {
            pid for pid, stop in old_stops.items()
            if stop.locked and pid not in avoid_set and stop.place.name not in avoid_set
        }
        merged_must = sorted(set(request.preferences.mustVisit) | kept_locks)
        merged_timings = {
            k: v for k, v in old.preferences.mustVisitTimings.items()
            if k in kept_locks
        }
        merged_timings.update(request.preferences.mustVisitTimings)
        prefs = request.preferences.model_copy(update={"mustVisit": merged_must, "mustVisitTimings": merged_timings})
    else:
        prefs = prefs.model_copy(update={"mustVisit": sorted(locks), "mustVisitTimings": timings})
    if len(prefs.mustVisit) > 8 or len(prefs.avoid) > 20:
        raise PlannerError("TOO_MANY_CONSTRAINTS", "Chuyến đi hỗ trợ tối đa 8 điểm bắt buộc và 20 điểm cần tránh.", 422)
    fresh = await pipeline.generate(prefs, dna=old.dna, version=old.itineraryVersion + 1, video_source=old.videoSource)
    new_stops = {s.place.canonicalId: s for d in fresh.days for s in d.stops}
    changes = []
    for pid, stop in old_stops.items():
        if pid not in new_stops:
            changes.append({"type": "remove", "placeId": pid, "name": stop.place.name, "reason": "Đã tính lại theo yêu cầu, tuyến và giờ mở cửa."})
        elif new_stops[pid].arriveAt != stop.arriveAt:
            changes.append({"type": "reorder", "placeId": pid, "name": stop.place.name, "from": stop.arriveAt.isoformat(), "to": new_stops[pid].arriveAt.isoformat(), "reason": "Cập nhật ETA theo tuyến, phương tiện và khung giờ mở cửa."})
    for pid, stop in new_stops.items():
        if pid not in old_stops:
            changes.append({"type": "add", "placeId": pid, "name": stop.place.name, "reason": "Ứng viên đáp ứng điều kiện của lịch mới."})
    if request.action == "replace":
        replacement = new_stops[request.replacementPlaceId].place
        changes.append({"type": "replace", "fromPlaceId": place_id, "toPlaceId": replacement.canonicalId,
                        "reason": f"Đã thay {old_stops[place_id].place.name} bằng {replacement.name} theo yêu cầu và kiểm tra lại tuyến, giờ mở cửa."})
    else:
        changes.append({"type": request.action, "placeId": place_id, "reason": f"Đã truy vấn lại dữ liệu vận hành và tính lại các chặng bằng {prefs.travelMode}."})
    fresh.changes = changes
    return fresh
