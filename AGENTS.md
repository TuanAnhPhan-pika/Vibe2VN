# VIBE2VN

Đọc `docs/architecture.md` và `docs/implementation-status.md` trước khi sửa. Nguồn yêu cầu gốc nằm ở `docs/reference/VIBE2VN_technical_design_V5.docx` và bản trích `specification.txt`. Yêu cầu trực tiếp của chủ dự án ưu tiên hơn tài liệu; UI chính đã đổi thành chatbot.

- Giữ React/TypeScript + FastAPI, không database/Redis/server session hay lưu lịch người dùng.
- Key Google/OpenAI chỉ ở backend env, không commit `.env` hoặc đưa secret vào FE.
- Tách providers, services, domain và schemas theo cấu trúc đã có.
- Filter km đường bộ, business status, mode và hard constraints trước ranking. Không dùng đường chim bay để áp hard max km.
- Không suy ra planned arrival từ openNow. Kiểm toàn thời lượng thăm trong cửa sổ giờ có timezone; unknown phải rõ ràng.
- Route unknown không gán 0, TWO_WHEELER không thay âm thầm bằng DRIVE. Giá unknown không gán 0đ.
- Must-visit không khả thi phải trả conflict; không tự bỏ. Replan nhận whole-plan và trả version/diff, refresh dữ liệu nguồn.
- Fixture luôn ghi MOCK. Không tự báo live hoặc fallback fixture khi key/quota thật lỗi.
- Google Content chỉ dùng tạm theo request/hiển thị với attribution; không xây kho/crawl HTML. Foody chỉ sau khi có connector/quyền phù hợp.
- Video dùng temp file tên do backend sinh, có size/duration/type bounds và cleanup.
- Kiểm tra diff để giữ thay đổi của người dùng; chỉ sửa trong dự án này.
- Kiểm tra backend bằng `uv run pytest -q`, frontend bằng `npm run build`; UI cần kiểm tra desktop/mobile. Không tuyên bố kiểm tra live khi chưa có key/billing/video/FFmpeg thật.
