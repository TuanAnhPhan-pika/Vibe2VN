from app.errors import PlannerError
from app.schemas import MustVisitTiming
from app.services.intent_parser import plain


def _session_for_time(dt) -> str:
    h = dt.hour + dt.minute / 60.0
    if h < 11.0:
        return "morning"
    if h < 14.0:
        return "lunch"
    if h < 17.5:
        return "afternoon"
    return "evening"


def _can_inherit_slot(place, session: str) -> bool:
    if place is None:
        return False
    slot = getattr(place, "preferredTimeSlot", None)
    if slot == "early_morning" and session != "morning":
        return False
    if slot == "night" and session != "evening":
        return False
    if slot == "sunset" and session not in ("afternoon", "evening"):
        return False
    windows = getattr(place, "openWindows", None) or []
    if not windows:
        return True
    session_ranges = {
        "morning": (7.0, 11.0),
        "lunch": (11.0, 14.0),
        "afternoon": (14.0, 17.5),
        "evening": (17.5, 23.0),
    }
    lo, hi = session_ranges[session]
    for w in windows:
        w_start = w.start.hour + w.start.minute / 60.0
        w_end = w.end.hour + w.end.minute / 60.0
        if w_end <= w_start:
            w_end += 24.0
        if min(hi, w_end) - max(lo, w_start) >= 0.75:
            return True
    return False


def _resolve_stop_id(raw_id: str | None, old_stops: dict) -> str | None:
    if not raw_id:
        return None
    if raw_id in old_stops:
        return raw_id
    query = plain(raw_id).strip()
    if not query:
        return None
    # 1. Exact normalized name match
    for pid, stop in old_stops.items():
        if plain(stop.place.name).strip() == query:
            return pid
    # 2. Substring match (e.g. "nhà gỗ cafe" -> "Nhà Gỗ Cafe - Wood House Coffee Cần Thơ")
    matches = [
        (len(plain(stop.place.name)), pid)
        for pid, stop in old_stops.items()
        if query in plain(stop.place.name) or plain(stop.place.name) in query
    ]
    if matches:
        matches.sort(key=lambda item: item[0])
        return matches[0][1]
    # 3. Token overlap fallback (>= 2/3 of query tokens present in stop name)
    q_tokens = [tok for tok in query.split() if len(tok) >= 2]
    if q_tokens:
        best_pid, best_hits = None, 0
        for pid, stop in old_stops.items():
            name_norm = plain(stop.place.name)
            hits = sum(1 for tok in q_tokens if tok in name_norm)
            if hits > best_hits:
                best_pid, best_hits = pid, hits
        if best_pid and best_hits >= max(1, (len(q_tokens) * 2 + 2) // 3):
            return best_pid
    return raw_id


async def _resolve_replacement_query(query: str, old, old_stops: dict, prefs, pipeline) -> str:
    norm_q = plain(query).strip()
    if not norm_q:
        raise PlannerError("INVALID_REPLACEMENT", "Nhập tên địa điểm muốn thay thế.", 422)
    # 1. Reuse from existing candidates first (excluding stops already in the itinerary)
    for cand in old.candidates:
        if cand.canonicalId in old_stops:
            continue
        cand_norm = plain(cand.name)
        if norm_q == cand_norm or norm_q in cand_norm or cand_norm in norm_q:
            return cand.canonicalId
    # 2. Search live / demo provider for the requested place
    found = await pipeline.place_pool.search(query, prefs, None)
    available = [p for p in found if p.canonicalId not in old_stops]
    if not available:
        raise PlannerError(
            "REPLACEMENT_NOT_FOUND",
            f"Không tìm thấy địa điểm mới phù hợp với “{query}” tại {prefs.region}.",
            409,
        )
    best = max(
        available,
        key=lambda p: (
            norm_q in plain(p.name),
            sum(1 for tok in norm_q.split() if tok in plain(p.name)),
            p.rating or 0.0,
        ),
    )
    places_provider = getattr(getattr(pipeline, "place_pool", None), "places", None)
    if places_provider is not None and hasattr(places_provider, "register_external"):
        places_provider.register_external(best)
    return best.canonicalId


async def replan(request, pipeline):
    old = request.plan
    prefs = old.preferences.model_copy(deep=True)
    old_stops = {s.place.canonicalId: s for d in old.days for s in d.stops}
    # Ensure cached external places from the previous plan remain resolvable across requests/reloads.
    places_provider = getattr(getattr(pipeline, "place_pool", None), "places", None)
    if places_provider is not None and hasattr(places_provider, "register_external"):
        for p in old.candidates:
            places_provider.register_external(p)
        for s in old_stops.values():
            places_provider.register_external(s.place)
    place_id = _resolve_stop_id(request.placeId, old_stops) if request.action in ("lock", "unlock", "remove", "replace") else request.placeId
    if request.action in ("lock", "unlock", "remove", "replace") and place_id not in old_stops:
        raise PlannerError("INVALID_STOP", f"Không tìm thấy điểm “{request.placeId}” trong lịch trình hiện tại.", 422)
    # Persist all current locks in the *request*, never in server storage.
    locks = set(prefs.mustVisit) | {pid for pid, stop in old_stops.items() if stop.locked}
    timings = dict(prefs.mustVisitTimings)
    replacement_id = request.replacementPlaceId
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
        is_chat_replace = request.action == "replace" and bool(request.replacementQuery)
        if not is_chat_replace and (old_stops[place_id].locked or place_id in locks or old_stops[place_id].place.name in locks):
            raise PlannerError("LOCKED_STOP", "Điểm này đang bắt buộc. Bỏ khóa trước khi xóa.")
        if is_chat_replace:
            locks.discard(place_id)
            locks.discard(old_stops[place_id].place.name)
            timings.pop(place_id, None)
            timings.pop(old_stops[place_id].place.name, None)
        prefs.avoid = sorted(set(prefs.avoid + [place_id]))
        if request.action == "replace":
            if not replacement_id and request.replacementQuery:
                replacement_id = await _resolve_replacement_query(request.replacementQuery, old, old_stops, prefs, pipeline)
            elif replacement_id in old_stops or replacement_id not in {p.canonicalId for p in old.candidates}:
                raise PlannerError("INVALID_REPLACEMENT", "Chọn một địa điểm khác trong danh sách ứng viên.", 422)
            locks.add(replacement_id)
            if replacement_id not in timings:
                old_stop = old_stops[place_id]
                old_day_num = next((d.day for d in old.days if any(s.place.canonicalId == place_id for s in d.stops)), None)
                old_session = _session_for_time(old_stop.arriveAt)
                cand_map = {p.canonicalId: p for p in old.candidates}
                cached_map = getattr(places_provider, "cached_places", {}) if places_provider is not None else {}
                rep_place = cand_map.get(replacement_id) or cached_map.get(replacement_id)
                if _can_inherit_slot(rep_place, old_session):
                    timings[replacement_id] = MustVisitTiming(mode=old_session, day=old_day_num)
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
    preserve_actions = ("remove", "replace", "lock", "unlock", "set_mode")
    kept_stop_ids = [
        stop.place.canonicalId
        for day in old.days
        for stop in day.stops
        if stop.place.canonicalId != (place_id if request.action in ("remove", "replace") else None)
        and stop.place.canonicalId not in prefs.avoid
    ]
    if request.action == "replace" and replacement_id:
        priority_ids = [*kept_stop_ids, replacement_id]
    else:
        priority_ids = kept_stop_ids
    replan_pool_ids = list(dict.fromkeys([
        *priority_ids,
        *(
            p.canonicalId
            for p in old.candidates
            if p.canonicalId != (place_id if request.action in ("remove", "replace") else None)
            and p.canonicalId not in prefs.avoid
        ),
    ]))[:max(20, len(priority_ids) + 6)]
    provider_prefix = "fixture:" if pipeline.settings.demo_provider else f"{pipeline.settings.map_provider}:"
    can_reuse_pool = (
        request.action in preserve_actions
        and len(replan_pool_ids) >= max(1, len(priority_ids))
        and all(pid.startswith(provider_prefix) for pid in replan_pool_ids)
    )
    if can_reuse_pool:
        fresh = await pipeline.build_plan(
            prefs,
            old.dna,
            version=old.itineraryVersion + 1,
            place_ids=replan_pool_ids,
            preferred_ids=set(priority_ids),
        )
        fresh.videoSource = old.videoSource
    else:
        fresh = await pipeline.generate(prefs, dna=old.dna, version=old.itineraryVersion + 1, video_source=old.videoSource)
    new_stops = {s.place.canonicalId: s for d in fresh.days for s in d.stops}
    changes = []
    for pid, stop in old_stops.items():
        if pid not in new_stops:
            changes.append({"type": "remove", "placeId": pid, "name": stop.place.name, "reason": "Bỏ khỏi lịch mới do thay đổi thời gian di chuyển hoặc giờ mở cửa."})
        elif new_stops[pid].arriveAt != stop.arriveAt:
            changes.append({"type": "reorder", "placeId": pid, "name": stop.place.name, "from": stop.arriveAt.isoformat(), "to": new_stops[pid].arriveAt.isoformat(), "reason": "Cập nhật ETA theo tuyến, phương tiện và khung giờ mở cửa."})
    for pid, stop in new_stops.items():
        if pid not in old_stops:
            changes.append({"type": "add", "placeId": pid, "name": stop.place.name, "reason": "Ứng viên đáp ứng điều kiện của lịch mới."})
    if request.action == "replace" and replacement_id and replacement_id in new_stops:
        replacement = new_stops[replacement_id].place
        changes.append({"type": "replace", "fromPlaceId": place_id, "toPlaceId": replacement.canonicalId,
                        "reason": f"Đã thay {old_stops[place_id].place.name} bằng {replacement.name} theo yêu cầu và giữ nguyên các điểm còn lại."})
    else:
        mode_vi = {"DRIVE": "Ô tô", "TWO_WHEELER": "Xe máy", "WALK": "Đi bộ"}.get(prefs.travelMode, prefs.travelMode)
        changes.append({"type": request.action, "placeId": place_id, "reason": f"Đã truy vấn lại dữ liệu vận hành và tính lại các chặng bằng {mode_vi}."})
    fresh.changes = changes
    return fresh
