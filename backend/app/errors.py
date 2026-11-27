_TRANSIENT_CODES = {
    "PROVIDER_UNAVAILABLE",
    "VIDEO_URL_UNREACHABLE",
    "VIDEO_CONNECTOR_ERROR",
    "RATE_LIMITED",
    "INTERNAL_ERROR",
}


def _default_action_hint(code: str, status: int) -> str | None:
    if code == "VIDEO_CONNECTOR_REQUIRED":
        return "Tải tệp video MP4/MOV lên trực tiếp hoặc mô tả ngắn điều bạn thích trong khung chat."
    if code == "VIDEO_SIZE" or status == 413:
        return "Chọn tệp video nhẹ hơn (tối đa 50 MB) hoặc gửi link YouTube/TikTok."
    if status == 429 or code == "RATE_LIMITED":
        return "Đợi vài giây rồi bấm Thử lại."
    if status in (502, 503, 504) or code in _TRANSIENT_CODES:
        return "Máy chủ hoặc dịch vụ ngoài đang bận/khởi động. Bấm Thử lại sau vài giây."
    if code == "LIMIT_BELOW_DESTINATION":
        return "Bấm Sửa điều kiện để tăng giới hạn quãng đường một chiều (km) lớn hơn khoảng cách tới điểm đến."
    if code == "DESTINATION_ROUTE_UNAVAILABLE":
        return "Nếu điểm đến là đảo hoặc xa, hãy đặt điểm xuất phát tại ngay điểm đến hoặc đổi sang Ô tô/Xe máy."
    if code == "INVALID_DAY_WINDOW":
        return "Bấm Sửa điều kiện để chọn giờ khởi hành sớm hơn giờ kết thúc ngày."
    if code == "LOCKED_STOP":
        return "Bấm “Bỏ bắt buộc” trên điểm đó trước khi xóa hoặc thay thế."
    if status == 409:
        return "Chọn một địa điểm thay thế gợi ý bên dưới hoặc bấm Sửa điều kiện để nới ràng buộc chuyến đi."
    return None


class PlannerError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 409,
        details=None,
        *,
        retryable: bool | None = None,
        action_hint: str | None = None,
    ):
        self.code, self.message, self.status = code, message, status
        self.details = details or []
        self.retryable = (
            retryable
            if retryable is not None
            else (status in (429, 502, 503, 504) or code in _TRANSIENT_CODES)
        )
        self.action_hint = action_hint if action_hint is not None else _default_action_hint(code, status)
        super().__init__(message)
