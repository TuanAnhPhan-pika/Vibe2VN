from app.errors import PlannerError


async def replan(request, pipeline):
    old = request.plan
    prefs = old.preferences.model_copy(deep=True)
    old_stops = {s.place.canonicalId: s for d in old.days for s in d.stops}
    place_id = request.placeId
    if request.action in ("lock", "unlock", "remove") and place_id not in old_stops:
        raise PlannerError("INVALID_STOP", "Chọn một điểm trong lịch trình hiện tại.", 422)
    # Persist all current locks in the *request*, never in server storage.
    locks = set(prefs.mustVisit) | {pid for pid, stop in old_stops.items() if stop.locked}
    if request.action == "lock":
        locks.add(place_id)
    elif request.action == "unlock":
        locks.discard(place_id)
        locks.discard(old_stops[place_id].place.name)
        # A hard clause must also be removed explicitly when unlocking its resolved stop.
        if any(old_stops[place_id].place.name.lower() in c.lower() for c in prefs.wishes.split(';') if 'nhất định ghé' in c.lower() or 'bắt buộc ghé' in c.lower()):
            raise PlannerError("HARD_WISH_REMAINS", "Hãy sửa mong muốn bắt buộc trong điều kiện chuyến đi trước khi bỏ khóa.")
    elif request.action == "remove":
        if old_stops[place_id].locked or place_id in locks or old_stops[place_id].place.name in locks:
            raise PlannerError("LOCKED_STOP", "Điểm này đang bắt buộc. Bỏ khóa trước khi xóa.")
        prefs.avoid = list(set(prefs.avoid + [place_id]))
    elif request.action == "set_mode":
        if request.travelMode is None:
            raise PlannerError("MODE_REQUIRED", "Cần chọn phương tiện mới.", 422)
        prefs.travelMode = request.travelMode
    prefs.mustVisit = sorted(locks)
    fresh = await pipeline.generate(prefs, dna=old.dna, version=old.itineraryVersion + 1)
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
    changes.append({"type": request.action, "placeId": place_id, "reason": f"Yêu cầu {request.action}; đã truy vấn lại dữ liệu vận hành và tính lại các chặng bằng {prefs.travelMode}."})
    fresh.changes = changes
    return fresh
