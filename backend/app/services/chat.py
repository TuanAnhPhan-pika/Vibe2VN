import re
from datetime import datetime, timedelta
from app.services.intent_parser import plain
from app.schemas import ChatDraft, MustVisitTiming, PartyComposition, Preferences, Transport
from app.timezones import VN

QUESTIONS = {
    "origin": ("Bạn xuất phát từ đâu? (ví dụ: TP.HCM, Hà Nội, Đà Nẵng)", ["TP.HCM", "Hà Nội", "Đà Nẵng"]),
    "region": ("Bạn muốn đi đâu chơi? (ví dụ: Đà Lạt, Vũng Tàu, Phú Quốc)", ["Đà Lạt", "Vũng Tàu", "Phú Quốc"]),
    "startAt": ("Bạn dự kiến khởi hành ngày nào?", ["Ngày mai 07:00", "Cuối tuần này 07:00", "Bỏ qua"]),
    "days": ("Chuyến đi mấy ngày?", ["1 ngày", "2 ngày", "3 ngày"]),
    "travelMode": ("Bạn đi bằng phương tiện gì?", ["Ô tô", "Xe máy", "Bỏ qua"]),
    "budgetVnd": ("Ngân sách dự kiến cho cả đoàn khoảng bao nhiêu?", ["2 triệu", "5 triệu", "10 triệu", "Bỏ qua"]),
    "travelers": ("Đoàn mình có bao nhiêu người (có trẻ em hay người lớn tuổi không)?", ["2 người lớn", "4 người lớn", "Bỏ qua"]),
}


def _parse_timing_answer(message: str, max_days: int = 5) -> MustVisitTiming | None:
    norm = plain(message).strip()
    if not norm:
        return None
    day_num: int | None = None
    if m_day := re.search(r"\bngay\s*(\d)\b", norm):
        parsed_day = int(m_day[1])
        if 1 <= parsed_day <= max(1, max_days):
            day_num = parsed_day
    if any(k in norm for k in ("tu dong", "linh hoat", "bo qua", "mac dinh", "luc nao cung duoc", "ngay nao cung duoc", "tu xep", "tu match")):
        return MustVisitTiming(mode="any", day=day_num)
    if m_clock := re.search(r"\b(\d{1,2})\s*(?::|h|gio)\s*(\d{2})?\s*(sang|chieu|toi|dem)?\b", norm):
        hh = int(m_clock[1])
        mm = int(m_clock[2] or 0)
        period = m_clock[3] or ""
        if period in ("chieu", "toi", "dem") and 1 <= hh <= 11:
            hh += 12
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return MustVisitTiming(mode="exact", exactTime=f"{hh:02d}:{mm:02d}", day=day_num)
    if any(k in norm for k in ("buoi sang", "sang")):
        return MustVisitTiming(mode="morning", day=day_num)
    if any(k in norm for k in ("buoi trua", "trua")):
        return MustVisitTiming(mode="lunch", day=day_num)
    if any(k in norm for k in ("buoi chieu", "chieu", "hoang hon")):
        return MustVisitTiming(mode="afternoon", day=day_num)
    if any(k in norm for k in ("buoi toi", "toi", "ban dem", "dem")):
        return MustVisitTiming(mode="evening", day=day_num)
    if day_num is not None:
        return MustVisitTiming(mode="any", day=day_num)
    return None


def _extract_inline_must_visits(message: str, draft: ChatDraft) -> None:
    for match in re.finditer(
        r"(?:nhất định ghé|bắt buộc ghé|phải ghé|phải đi|nhat dinh ghe|bat buoc ghe|phai ghe|phai di)\s+([^,.;\n]{2,60})",
        message,
        re.IGNORECASE,
    ):
        raw_clause = match[1].strip(" ,.;")
        if not raw_clause:
            continue
        # Separate optional trailing time/day phrase from the place name
        place_part = re.split(
            r"\s+(?:lúc|vào|buổi|sáng|trưa|chiều|tối|ngày\s+\d|luc|vao|buoi|sang|trua|chieu|toi|ngay\s+\d)\b",
            raw_clause,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip(" ,.;")
        if len(place_part) < 2:
            continue
        if place_part not in draft.mustVisit and len(draft.mustVisit) < 8:
            draft.mustVisit.append(place_part)
        timing_tail = raw_clause[len(place_part):].strip()
        if timing_tail:
            parsed = _parse_timing_answer(timing_tail, max_days=draft.days or 5)
            if parsed is not None:
                draft.mustVisitTimings[place_part] = parsed


def _next_unasked_must_visit(draft: ChatDraft) -> str | None:
    for item in draft.mustVisit:
        if item not in draft.mustVisitTimings:
            return item
    return None


def next_field(draft):
    return next((key for key in QUESTIONS if getattr(draft, key) is None), None)


def parse_date(text):
    normalized = plain(text)
    now = datetime.now(VN)
    clock = re.search(r"(\d{1,2})[:h](\d{2})", normalized)
    hour, minute = (int(clock[1]), int(clock[2])) if clock else (7, 0)
    if "ngay mai" in normalized:
        return (now + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()
    if "cuoi tuan" in normalized:
        days_until_sat = (5 - now.weekday()) % 7 or 7
        return (now + timedelta(days=days_until_sat)).replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()
    match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if match:
        return datetime(int(match[3]), int(match[2]), int(match[1]), hour, minute, tzinfo=VN).isoformat()
    short_dm = re.search(r"(?:ngay\s+)?(\d{1,2})[/-](\d{1,2})\b(?![/-]\d)", normalized)
    if short_dm:
        day, month = int(short_dm[1]), int(short_dm[2])
        year = now.year
        candidate = datetime(year, month, day, hour, minute, tzinfo=VN)
        if candidate.date() < now.date():
            candidate = datetime(year + 1, month, day, hour, minute, tzinfo=VN)
        return candidate.isoformat()
    value = datetime.fromisoformat(text)
    return (value.replace(tzinfo=VN) if value.utcoffset() is None else value.astimezone(VN)).isoformat()


def _extract_day_end_hour(text: str) -> int | None:
    if any(k in text for k in ("12h dem", "0h", "00h", "nua dem")):
        return 24
    if m := re.search(r"(?:toi|den|choi toi|ve luc|ket thuc luc)\s*(\d{1,2})\s*(?:h|gio|:00)?\s*(sang|dem|khuya|toi)?", text):
        hour = int(m[1])
        period = m[2] or ""
        if period == "sang" and 1 <= hour <= 2:
            return 24 + hour
        if period in ("dem", "khuya") and hour == 12:
            return 24
        if period in ("toi", "dem") and 1 <= hour <= 11:
            return min(26, hour + 12)
        if 12 <= hour <= 23:
            return hour
    if "dem muon" in text or "xuyen dem" in text:
        return 25
    return None


def _extract_budget(text: str) -> int | None:
    shorthand = re.search(r"(\d+)\s*(?:tr|trieu)\s*(\d+)", text)
    if shorthand:
        digits = shorthand[2]
        return int((int(shorthand[1]) + int(digits) / (10 ** len(digits))) * 1_000_000)
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(trieu|tr|million|tram\s*(?:nghin|ngan|k)|k|nghin|ngan)\b", text)
    if not match:
        return None
    val = float(match[1].replace(",", "."))
    unit = match[2]
    if unit in ("trieu", "tr", "million"):
        return int(val * 1_000_000)
    if "tram" in unit:
        return int(val * 100_000)
    return int(val * 1_000)


def _extract_vibe_mode(text: str) -> str | None:
    if any(k in text for k in ("bam sat video", "theo sat video", "giong video nhat")):
        return "strict"
    if any(k in text for k in ("linh hoat", "thoai mai", "tu do", "kham pha them")):
        return "flexible"
    if "can bang" in text:
        return "balanced"
    return None


def _apply_multi_fields(message: str, text: str, draft: ChatDraft) -> list[str]:
    updated: list[str] = []
    if m := re.search(r"(?:tu|xuat phat tu)\s+([a-zA-ZÀ-ỹ0-9.\s]{2,40}?)(?:\s+(?:di|den|toi|sang)\s+([a-zA-ZÀ-ỹ0-9.\s]{2,40}?))(?=\s+\d|\s*,|\s*\n|\s+bang|\s+ngay|\s+toi|\s+thich|$)", message, re.IGNORECASE):
        draft.origin = m[1].strip(" ,.\n")
        draft.region = m[2].strip(" ,.\n")
        draft.maxOneWayKm = None
        updated.extend(["origin", "region"])
    else:
        if m := re.search(r"(?:từ|xuất phát từ)\s+([a-zA-ZÀ-ỹ0-9.\s]{2,40}?)(?=\s+(?:đi|đến|tới|bằng|ngày|\d)|,|\n|$)", message, re.IGNORECASE):
            draft.origin = m[1].strip(" ,.\n")
            draft.maxOneWayKm = None
            updated.append("origin")
        if draft.region is None:
            first_line = message.splitlines()[0].strip(" ,.")
            m_line = None
            if (
                "\n" in message
                and 2 <= len(first_line) <= 35
                and not re.search(r"^(từ|xuất phát|ngày|kinh phí|số người|muốn|thích|\d)", first_line, re.IGNORECASE)
            ):
                m_line = first_line
            else:
                m = re.search(r"(?:^|\b)(?:đi|đến|du lịch|khám phá)\s+([a-zA-ZÀ-ỹ0-9.\s]{2,35}?)(?=\s+\d+\s*ngày|\s+từ\s|\s+bằng\s|\s*,|\s*\n|\s+tới|\s+thích|$)", message, re.IGNORECASE)
                if m:
                    m_line = m[1].strip(" ,.\n")
                elif m := re.match(r"^\s*([a-zA-ZÀ-ỹ0-9.\s]{2,35}?)(?=\s+\d+\s*ngày|\s+từ\s+)", message, re.IGNORECASE):
                    candidate = m[1].strip(" ,.\n")
                    if not re.match(r"^(?:từ|xuất phát|ngày|kinh phí|số người|muốn|thích|đi|đến|bằng|\d)", candidate, re.IGNORECASE):
                        m_line = candidate
            if m_line and not re.match(r"^(?:bo|choi|an|uong|dem|xe may|o to|tham quan|nghi|mua|chup)\b", plain(m_line)):
                draft.region = m_line
                draft.maxOneWayKm = None
                updated.append("region")
    if m := re.search(r"(\d+)\s*ngay\b", text):
        days = int(m[1])
        if 1 <= days <= 5:
            draft.days = days
            updated.append("days")
    adults = int(m[1]) if (m := re.search(r"(\d+)\s*nguoi\s*lon\b", text)) else 0
    children = int(m[1]) if (m := re.search(r"(\d+)\s*(?:tre\s*em|be|em\s*be)\b", text)) else 0
    seniors = int(m[1]) if (m := re.search(r"(\d+)\s*(?:nguoi\s*gia|nguoi\s*lon\s*tuoi|ong\s*ba)\b", text)) else 0
    if adults or children or seniors:
        total = max(1, min(20, adults + children + seniors))
        draft.partyComposition = PartyComposition(adults=adults, children=children, seniors=seniors)
        draft.travelers = total
        if seniors > 0:
            draft.pace = "relaxed"
            if "avoid_steep_walk" not in draft.accessibilityNotes:
                draft.accessibilityNotes = [*draft.accessibilityNotes, "avoid_steep_walk"]
        if children > 0 and "kid_friendly" not in draft.accessibilityNotes:
            draft.accessibilityNotes = [*draft.accessibilityNotes, "kid_friendly"]
        updated.extend(["partyComposition", "travelers"])
    elif m := re.search(r"(\d+)\s*nguoi\b", text):
        travelers = int(m[1])
        if 1 <= travelers <= 20:
            draft.travelers = travelers
            updated.append("travelers")
    if any(k in text for k in ("nghi ngoi nhieu", "nhe nhang", "choi it")):
        draft.pace = "relaxed"
        updated.append("pace")
    elif any(k in text for k in ("choi nhieu", "day dac", "kin lich")):
        draft.pace = "packed"
        updated.append("pace")
    if day_matches := [m for m in re.finditer(r"ngay\s*(\d+)\s*(?:choi|di)?\s*(\d{1,2})\s*(?:dia\s*)?diem\b", text) if 1 <= int(m[1]) <= 5]:
        max_day = max(int(m[1]) for m in day_matches)
        total_days = max(draft.days or 1, max_day)
        per_day: list[int | None] = list(draft.stopsPerDay or [None] * total_days)
        while len(per_day) < total_days:
            per_day.append(None)
        for m in day_matches:
            day_idx, count = int(m[1]) - 1, max(3, min(10, int(m[2])))
            per_day[day_idx] = count
        draft.stopsPerDay = per_day
        updated.append("stopsPerDay")
    elif m := re.search(r"(?:moi ngay|1 ngay|choi)\s*(\d{1,2})\s*(?:dia\s*)?diem\b", text):
        count = max(3, min(10, int(m[1])))
        total_days = draft.days or 1
        draft.stopsPerDay = [count] * total_days
        updated.append("stopsPerDay")
    if any(k in text for k in ("khong choi toi", "chi choi sang va chieu", "khong di toi")):
        draft.activeSessions = ["morning", "afternoon"]
        updated.append("activeSessions")
    elif any(k in text for k in ("khong choi sang", "chi choi chieu toi", "chi choi chieu va toi")):
        draft.activeSessions = ["afternoon", "evening"]
        updated.append("activeSessions")
    dietary: list[str] = list(draft.dietaryConstraints)
    if any(k in text for k in ("khong thit heo", "khong an thit heo", "khong co thit heo", "dao hoi", "halal")):
        for tag in ("no_pork", "halal"):
            if tag not in dietary:
                dietary.append(tag)
    if any(k in text for k in ("di ung hai san", "khong an hai san", "kieng hai san")):
        if "no_seafood" not in dietary:
            dietary.append("no_seafood")
    if any(k in text for k in ("an chay", "chay truong")):
        if "vegetarian" not in dietary:
            dietary.append("vegetarian")
    if dietary != draft.dietaryConstraints:
        draft.dietaryConstraints = dietary
        updated.append("dietaryConstraints")
    if mode := next((v for words, v in [(("xe may", "motorbike"), "TWO_WHEELER"), (("o to", "xe hoi", "car"), "DRIVE"), (("di bo", "walk"), "WALK")] if any(w in text for w in words)), None):
        if mode != draft.travelMode:
            draft.maxOneWayKm = None
        draft.travelMode = mode
        if mode != "WALK" and draft.transport is None:
            draft.transport = Transport(method="self")
        updated.append("travelMode")
    if any(w in text for w in ("thue xe tu lai", "thue tu lai")):
        draft.transport = Transport(method="rental")
    elif any(w in text for w in ("dat xe", "taxi", "xe khach", "limousine", "may bay")):
        draft.transport = Transport(method="booked")
    if budget := _extract_budget(text):
        draft.budgetVnd = budget
        updated.append("budgetVnd")
    elif "ngan sach vua" in text and draft.budgetVnd is None:
        draft.budgetVnd = 2_000_000 * max(1, draft.days or 1)
        updated.append("budgetVnd")
    if end_h := _extract_day_end_hour(text):
        draft.dayEndHour = end_h
        updated.append("dayEndHour")
    if vm := _extract_vibe_mode(text):
        draft.vibeMode = vm
        updated.append("vibeMode")
    if any(k in text for k in ("ngay mai", "cuoi tuan")) or re.search(r"(?:ngay\s+)?\d{1,2}[/-]\d{1,2}(?:[/-]\d{4})?", message):
        try:
            draft.startAt = parse_date(message)
            updated.append("startAt")
        except ValueError:
            pass
    if any(k in text for k in ("thich", "muon", "uu tien", "bar", "pub", "lounge", "cho dem", "an dem", "cafe", "bien", "yen tinh", "nhac song", "van hoa", "tam linh", "dac san", "noi tieng", "tham quan")):
        draft.wishes = f"{draft.wishes}; {message}".strip("; ") if draft.wishes and message not in draft.wishes else message
        updated.append("wishes")
    return updated


def chat(request):
    draft = request.draft.model_copy(deep=True)
    message, text = request.message.strip(), plain(request.message)
    mode = next((v for words, v in [(("xe may", "motorbike"), "TWO_WHEELER"), (("o to", "xe hoi", "car"), "DRIVE"), (("di bo", "walk"), "WALK")] if any(w in text for w in words)), None)
    if request.hasPlan:
        if mode and not any(k in text for k in ("toi ", "den ", "dem", "them ", "ngan sach", "linh hoat", "bam sat")):
            return {"reply": "Mình sẽ đổi phương tiện và kiểm tra lại toàn bộ ETA, tuyến đường, giờ mở cửa.", "draft": draft.model_dump(), "nextField": None, "suggestions": [], "readyToPlan": False, "replanAction": {"action": "set_mode", "travelMode": mode}}
        if any(word in text for word in ("cap nhat", "tinh lai", "lam moi")):
            return {"reply": "Mình sẽ truy vấn lại dữ liệu và tính phiên bản lịch trình mới.", "draft": draft.model_dump(), "nextField": None, "suggestions": [], "readyToPlan": False, "replanAction": {"action": "refresh"}}
        changed = False
        notes: list[str] = []
        if end_h := _extract_day_end_hour(text):
            draft.dayEndHour = end_h
            changed = True
            notes.append(f"kéo dài lịch tới {end_h - 24:02d}:00 sáng" if end_h >= 24 else f"kết thúc lúc {end_h:02d}:00")
        if vm := _extract_vibe_mode(text):
            draft.vibeMode = vm
            changed = True
            notes.append(f"chế độ bám video: {vm}")
        if budget := _extract_budget(text):
            draft.budgetVnd = budget
            changed = True
            notes.append(f"ngân sách {budget:,} đ")
        if mode:
            draft.travelMode = mode
            changed = True
            notes.append(f"phương tiện {mode}")
        if any(k in text for k in ("them ", "muon ", "uu tien ", "thich ", "bar", "pub", "lounge", "cho dem", "an dem", "nhac song")):
            draft.wishes = f"{draft.wishes}; {message}".strip("; ") if draft.wishes else message
            changed = True
            notes.append("bổ sung mong muốn mới")
        if changed:
            prefs = Preferences.model_validate({**draft.model_dump(), "tripEnd": draft.tripEnd or "destination"})
            return {
                "reply": f"Đã cập nhật ({', '.join(notes)}) và đang tính lại lịch trình cho bạn.",
                "draft": draft.model_dump(),
                "nextField": None,
                "suggestions": ["Kéo dài tới 00:00", "Thêm bar chill & ăn đêm", "Tính lại lịch"],
                "readyToPlan": False,
                "replanAction": {"action": "update_preferences", "preferences": prefs.model_dump(mode="json")},
            }
        return {"reply": "Bạn có thể nhắn tự nhiên để chỉnh lịch ngay, ví dụ: “kéo dài tới 12h đêm”, “thêm bar chill và ăn đêm”, “đổi sang xe máy”, hoặc “tính lại lịch”.", "draft": draft.model_dump(), "nextField": None, "suggestions": ["Kéo dài tới 12h đêm", "Thêm bar chill & ăn đêm", "Đổi sang xe máy"], "readyToPlan": False}
    field = request.field or next_field(draft)
    try:
        _extract_inline_must_visits(message, draft)
        if field and field.startswith("mustVisitTiming:"):
            target_place = field.split(":", 1)[1]
            parsed_timing = _parse_timing_answer(message, max_days=draft.days or 5)
            if parsed_timing is None:
                raise ValueError()
            draft.mustVisitTimings[target_place] = parsed_timing
        else:
            is_multi = (
                bool(re.match(r"^(?:tu|xuat phat tu)\s+\S+", text))
                or (
                    (len(message.split()) >= 5 or "\n" in message)
                    and any(k in text for k in ("tu ", "ngay", "dem", "xe may", "o to", "trieu", "thich", "muon", "nguoi lon", "tre em", "nguoi gia", "kinh phi"))
                )
            )
            if re.match(r"^(?:bo qua|dung mac dinh|mac dinh)$", text):
                if field == "startAt":
                    draft.startAt = parse_date("ngày mai 07:00")
                elif field == "days":
                    draft.days = 2
                elif field == "travelMode":
                    draft.travelMode = "DRIVE"
                    draft.transport = draft.transport or Transport(method="self")
                elif field == "budgetVnd":
                    draft.budgetVnd = 2_000_000 * max(1, draft.days or 1)
                elif field == "travelers":
                    draft.travelers = 2
                    draft.partyComposition = draft.partyComposition or PartyComposition(adults=2, children=0, seniors=0)
                else:
                    raise ValueError()
            elif re.match(r"^(?:xuat phat|bat dau)\s+(?:tai|o)\s+(.+)$", text) and draft.region:
                m_origin = re.match(r"^(?:xuat phat|bat dau)\s+(?:tai|o)\s+(.+)$", message.strip(), re.I)
                if m_origin:
                    draft.origin = m_origin.group(1).strip()
                    draft.maxOneWayKm = None
            elif is_multi and (multi_hits := _apply_multi_fields(message, text, draft)):
                _ = multi_hits
            elif field in ("origin", "region"):
                if len(message) < 2 or len(message) > 200:
                    raise ValueError()
                if message != getattr(draft, field):
                    draft.maxOneWayKm = None
                setattr(draft, field, message)
            elif field == "startAt":
                draft.startAt = parse_date(message)
            elif field == "travelMode":
                if not mode:
                    raise ValueError()
                if mode != draft.travelMode:
                    draft.maxOneWayKm = None
                    draft.transport = None
                draft.travelMode = mode
            elif field == "transport":
                if any(word in text for word in ("thue xe tu lai", "thue tu lai")):
                    draft.transport = Transport(method="rental")
                elif any(word in text for word in ("tu tuc", "xe rieng", "tu lai")):
                    draft.transport = Transport(method="self")
                elif any(word in text for word in ("dat xe", "thue xe", "taxi")):
                    draft.transport = Transport(method="booked")
                else:
                    raise ValueError()
            elif field in ("days", "travelers", "maxOneWayKm", "budgetVnd"):
                if field == "budgetVnd":
                    shorthand = re.search(r"(\d+)\s*(?:tr|trieu)\s*(\d+)", text)
                    if shorthand:
                        digits = shorthand[2]
                        value = (int(shorthand[1]) + int(digits) / (10 ** len(digits))) * 1_000_000
                    else:
                        match = re.search(r"\d+(?:[.,]\d+)*", text)
                        if not match:
                            raise ValueError()
                        number = match[0]
                        if re.search(r"\b(?:trieu|tr|million)\b|\d(?:trieu|tr)\b", text):
                            value = float(number.replace(',', '.')) * 1_000_000
                        elif re.search(r"\b(?:tram\s*(?:nghin|ngan|k))\b", text):
                            value = float(number.replace(',', '.')) * 100_000
                        elif re.search(r"(?:\b|\d)\s*(?:k|nghin|ngan)\b", text):
                            value = float(number.replace(',', '.')) * 1_000
                        else:
                            value = float(number.replace('.', '').replace(',', ''))
                else:
                    match = re.search(r"\d+(?:[.,]\d+)*", text)
                    if not match:
                        raise ValueError()
                    value = float(match[0].replace(',', '.'))
                if field in ("days", "travelers") and not value.is_integer():
                    raise ValueError()
                setattr(draft, field, value if field == "maxOneWayKm" else int(value))
            elif field == "wishes" or (field is None and not any(w in text for w in ("tao lich", "lap lich", "bat dau"))):
                draft.wishes = message
        draft = ChatDraft.model_validate(draft.model_dump())
    except (ValueError, OverflowError):
        if field and field.startswith("mustVisitTiming:"):
            target_place = field.split(":", 1)[1]
            return {
                "reply": f"Mình chưa đọc được mốc giờ cho “{target_place}”. Bạn chọn Sáng / Trưa / Chiều / Tối, nhập giờ (vd 16:30 hoặc Ngày 2 16:30), hay bấm Tự động nhé.",
                "draft": request.draft.model_dump(),
                "nextField": field,
                "suggestions": ["Tự động (linh hoạt)", "Buổi sáng", "Buổi trưa", "Buổi chiều", "Buổi tối"],
                "readyToPlan": False,
            }
        question, suggestions = QUESTIONS.get(field, ("Hãy nhập mong muốn ngắn gọn.", []))
        return {"reply": f"Mình chưa đọc được giá trị phù hợp. {question}", "draft": request.draft.model_dump(), "nextField": field, "suggestions": suggestions, "readyToPlan": False}
    ISLAND_REGIONS = ("phu quoc", "con dao", "ly son", "cat ba", "nam du", "phu quy")
    island_note = ""
    island_suggestion: list[str] = []
    if (
        draft.origin
        and draft.region
        and plain(draft.origin) != plain(draft.region)
        and any(k in plain(draft.region) for k in ISLAND_REGIONS)
        and draft.travelMode != "WALK"
    ):
        island_note = (
            f"Lưu ý: {draft.region} là tuyến đảo, không có đường bộ trực tiếp từ {draft.origin}. "
            f"Nếu bạn bay hoặc đi tàu tới nơi rồi mới thuê xe, hãy chọn “Xuất phát tại {draft.region}” nhé.\n\n"
        )
        island_suggestion = [f"Xuất phát tại {draft.region}"]

    if draft.travelMode and draft.travelMode != "WALK" and draft.transport is None:
        draft.transport = Transport(method="self")
    field = next_field(draft)
    if field:
        question, suggestions = QUESTIONS[field]
        merged_suggestions = [*island_suggestion, *[s for s in suggestions if s not in island_suggestion]]
        return {"reply": f"{island_note}{question}", "draft": draft.model_dump(), "nextField": field, "suggestions": merged_suggestions, "readyToPlan": False}
    if pending_place := _next_unasked_must_visit(draft):
        day_hint = f" và ngày mấy (1–{draft.days})" if (draft.days or 1) > 1 else ""
        timing_suggestions = ["Tự động (linh hoạt)", "Buổi sáng", "Buổi trưa", "Buổi chiều", "Buổi tối"]
        return {
            "reply": (
                f"{island_note}Bạn muốn ghé điểm bắt buộc “{pending_place}” vào khung giờ nào{day_hint}? "
                "Bạn có thể chọn buổi, nhập giờ cụ thể (vd 16:30 hoặc Ngày 2 16:30), hoặc chọn Tự động để mình tự sắp xếp hợp lý."
            ),
            "draft": draft.model_dump(),
            "nextField": f"mustVisitTiming:{pending_place}",
            "suggestions": timing_suggestions,
            "readyToPlan": False,
        }
    if draft.maxOneWayKm is None:
        draft.maxOneWayKm = 1500
    Preferences.model_validate({**draft.model_dump(), "tripEnd": draft.tripEnd or "destination"})
    return {
        "reply": f"{island_note}Mình đã có đủ điều kiện chuyến đi. Gửi video rồi bấm Tạo lịch ngay bên dưới.",
        "draft": draft.model_dump(),
        "nextField": None,
        "suggestions": [*island_suggestion, "Ưu tiên yên tĩnh, cà phê và biển", "Ưu tiên ẩm thực địa phương"],
        "readyToPlan": True,
    }
