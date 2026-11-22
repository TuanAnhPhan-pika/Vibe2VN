import re
from datetime import datetime, timedelta
from app.services.intent_parser import plain
from app.providers.google_places import VN
from app.schemas import ChatDraft, Preferences

QUESTIONS = {
    "origin": ("Bạn sẽ xuất phát từ đâu?", ["TP.HCM", "Hà Nội", "Đà Nẵng"]),
    "region": ("Bạn muốn khám phá khu vực nào?", ["Vũng Tàu", "Cần Giờ", "Tây Ninh"]),
    "startAt": ("Bạn khởi hành ngày nào, lúc mấy giờ? Ví dụ: 23/11/2026 07:00.", ["Ngày mai 07:00", "Ngày mai 08:00"]),
    "days": ("Chuyến đi kéo dài bao nhiêu ngày?", ["1 ngày", "2 ngày", "3 ngày"]),
    "travelMode": ("Bạn muốn di chuyển bằng phương tiện nào?", ["Ô tô", "Xe máy", "Đi bộ"]),
    "maxOneWayKm": ("Giới hạn quãng đường một chiều từ nơi xuất phát là bao nhiêu km?", ["100 km", "150 km", "200 km"]),
    "budgetVnd": ("Ngân sách dự kiến cho cả nhóm là bao nhiêu? Đây là ngân sách tham khảo, giá chưa biết sẽ được tách riêng.", ["1 triệu", "1,5 triệu", "2 triệu"]),
    "travelers": ("Có bao nhiêu người cùng đi?", ["1 người", "2 người", "4 người"]),
}


def next_field(draft):
    return next((key for key in QUESTIONS if getattr(draft, key) is None), None)


def parse_date(text):
    normalized = plain(text)
    now = datetime.now(VN)
    clock = re.search(r"(\d{1,2})[:h](\d{2})", normalized)
    hour, minute = (int(clock[1]), int(clock[2])) if clock else (7, 0)
    if "ngay mai" in normalized:
        return (now + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()
    match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        return datetime(int(match[3]), int(match[2]), int(match[1]), hour, minute, tzinfo=VN).isoformat()
    value = datetime.fromisoformat(text)
    return (value.replace(tzinfo=VN) if value.utcoffset() is None else value.astimezone(VN)).isoformat()


def chat(request):
    draft = request.draft.model_copy(deep=True)
    message, text = request.message.strip(), plain(request.message)
    mode = next((v for words, v in [(('xe may', 'motorbike'), 'TWO_WHEELER'), (('o to', 'xe hoi', 'car'), 'DRIVE'), (('di bo', 'walk'), 'WALK')] if any(w in text for w in words)), None)
    if request.hasPlan:
        if mode:
            return {"reply": "Mình sẽ đổi phương tiện và kiểm tra lại toàn bộ ETA, tuyến đường, giờ mở cửa.", "draft": draft.model_dump(), "nextField": None, "suggestions": [], "readyToPlan": False, "replanAction": {"action": "set_mode", "travelMode": mode}}
        if any(word in text for word in ("cap nhat", "tinh lai", "lam moi")):
            return {"reply": "Mình sẽ truy vấn lại dữ liệu và tính phiên bản lịch trình mới.", "draft": draft.model_dump(), "nextField": None, "suggestions": [], "readyToPlan": False, "replanAction": {"action": "refresh"}}
        return {"reply": "Bạn có thể nhắn “đổi sang xe máy”, “đổi sang ô tô” hoặc “tính lại lịch”. Để đổi ngày, ngân sách hay điểm bắt buộc, mở Điều kiện chuyến đi rồi tạo lại. Có thể khóa/xóa từng điểm ngay trong lịch.", "draft": draft.model_dump(), "nextField": None, "suggestions": ["Đổi sang xe máy", "Tính lại lịch"], "readyToPlan": False}
    field = request.field or next_field(draft)
    try:
        if field in ("origin", "region"):
            if len(message) < 2 or len(message) > 200:
                raise ValueError()
            setattr(draft, field, message)
        elif field == "startAt":
            draft.startAt = parse_date(message)
        elif field == "travelMode":
            if not mode:
                raise ValueError()
            draft.travelMode = mode
        elif field in ("days", "travelers", "maxOneWayKm", "budgetVnd"):
            match = re.search(r"\d+(?:[.,]\d+)*", text)
            if not match:
                raise ValueError()
            number = match[0]
            if field == "budgetVnd":
                if any(w in text for w in ("trieu", "tr", "million")):
                    value = float(number.replace(',', '.')) * 1000000
                elif re.search(r"\d\s*(?:k|nghin|ngan)", text):
                    value = float(number.replace(',', '.')) * 1000
                else:
                    value = float(number.replace('.', '').replace(',', ''))
            else:
                value = float(number.replace(',', '.'))
            if field in ("days", "travelers") and not value.is_integer():
                raise ValueError()
            setattr(draft, field, value if field == "maxOneWayKm" else int(value))
        elif field == "wishes" or (field is None and not any(w in text for w in ("tao lich", "lap lich", "bat dau"))):
            draft.wishes = message
        draft = ChatDraft.model_validate(draft.model_dump())
    except (ValueError, OverflowError):
        question, suggestions = QUESTIONS.get(field, ("Hãy nhập mong muốn ngắn gọn.", []))
        return {"reply": f"Mình chưa đọc được giá trị phù hợp. {question}", "draft": request.draft.model_dump(), "nextField": field, "suggestions": suggestions, "readyToPlan": False}
    field = next_field(draft)
    if field:
        question, suggestions = QUESTIONS[field]
        return {"reply": question, "draft": draft.model_dump(), "nextField": field, "suggestions": suggestions, "readyToPlan": False}
    Preferences.model_validate(draft.model_dump())
    return {"reply": "Mình đã có đủ điều kiện chuyến đi. Gửi video và bấm Tạo lịch từ cuộc trò chuyện; bạn có thể thêm mong muốn hoặc chỉnh trọng số trước khi tạo.", "draft": draft.model_dump(), "nextField": None, "suggestions": ["Ưu tiên yên tĩnh, cà phê và biển", "Ưu tiên ẩm thực địa phương"], "readyToPlan": True}
