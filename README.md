# VIBE2VN

Chatbot lập lịch du lịch từ video, triển khai theo tài liệu `VIBE2VN_Thiet_ke_ky_thuat_V5_So_do_khoi_AI_API (1).docx`. Theo yêu cầu bổ sung của chủ dự án, giao diện chính là **trò chuyện**, kết hợp tóm tắt điều kiện và timeline trong chat.

Mã nguồn đặt trực tiếp trong **`C:\Vibe2VN`**, tách `frontend/`, `backend/`, `docs/`. Không có database, Redis, đăng nhập hay kho lịch sử ở backend. Lịch và cuộc trò chuyện nằm trong bộ nhớ của tab; đóng/tải lại trang sẽ mất. Có thể tải JSON: bản demo xuất toàn bộ lịch mẫu; bản live chỉ xuất điều kiện do người dùng nhập và Place ID, không xuất ảnh/review/raw content Google để lưu lâu dài.

## Chạy trên Windows

Cần Node.js 22.18+ (đã kiểm tra với Node 24), npm, Python 3.12+ và [uv](https://docs.astral.sh/uv/). Chế độ mẫu không cần API key hay FFmpeg.

Mở terminal backend:

```powershell
cd C:\Vibe2VN\backend
uv sync --frozen
Copy-Item .env.example .env
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Chỉ sao chép `.env.example` khi chưa có `.env` để giữ cấu hình của bạn. Mặc định `DEMO_PROVIDER=1`.

Mở terminal frontend:

```powershell
cd C:\Vibe2VN\frontend
npm ci
npm run dev
```

Mở **http://127.0.0.1:5173**. Swagger API: **http://127.0.0.1:8000/docs**. Có thể chạy `start-dev.ps1` để mở hai tiến trình ẩn; dừng bằng `stop-dev.ps1` (chỉ các tiến trình do script tạo).

## Thử chatbot

- Bấm **Thử chuyến đi mẫu** để tạo lịch TP.HCM → Vũng Tàu với dữ liệu MOCK. Tên điểm, giờ, giá và tuyến đều giả lập; không dùng làm hướng dẫn đi thật.
- Hoặc đính kèm video rồi trả lời từng câu hỏi. Có thể sửa toàn bộ thông tin bằng nút **Điều kiện chuyến đi**.
- Bấm **Tạo lịch từ cuộc trò chuyện**. Bot không tạo lịch trước khi có phạm vi, ngày giờ và các điều kiện đầu vào.
- Sau khi có lịch, nhắn **đổi sang xe máy**, **đổi sang ô tô**, **tính lại lịch**. Có thể bắt buộc ghé/bỏ điểm tại timeline. Backend nhận toàn bộ lịch ở mỗi lần replan và trả phiên bản mới.
- Xem **Nguồn & kiểm tra** để biết provenance, cảnh báo, DNA và thay đổi V1/V2. Sidebar mở lại từng phiên bản trong phiên hiện tại.

Chat MVP dùng câu hỏi theo trường và rules xác định; chưa phải hội thoại LLM tổng quát. Điều kiện phức tạp nên nhập rõ ở phần chỉnh điều kiện. Rules nhận các mệnh đề `Nhất định ghé ...; Không đến ...` tách bằng dấu chấm phẩy; tên mơ hồ trả conflict để người dùng xác nhận.

## Bật nguồn thật

Trong `backend/.env`, đặt `DEMO_PROVIDER=0`, `GOOGLE_MAPS_API_KEY`, `OPENAI_API_KEY`, `VISION_MODEL`. Bật Google Places API (New), Routes API và billing/quota trên tài khoản của bạn. Cài FFmpeg/FFprobe, thêm vào PATH hoặc đặt `FFMPEG_BIN`/`FFPROBE_BIN`. Khởi động lại backend.

Video thật được trích 8 frame bằng FFmpeg; OpenAI Responses Structured Outputs trả DNA, không tạo POI/giá/ETA. Google Places tìm ứng viên, Routes lọc km đường bộ **trước ranking**, sau đó chỉ hydrate chi tiết top N. Các chặng cuối được gọi Compute Routes theo giờ khởi hành từng chặng. Không đổi âm thầm TWO_WHEELER sang DRIVE. Khóa bí mật chỉ nằm ở backend.

Foody có adapter nhưng chưa có connector được cấp phép, luôn báo unavailable và không crawl. Bật flag đơn thuần không kích hoạt thu thập. Khi API thật lỗi, trả lỗi/partial rõ ràng; không tự thay bằng fixture có nhãn live.

## Kiểm tra

```powershell
cd C:\Vibe2VN\backend
uv run pytest -q
cd ..\frontend
npm run build
```

Xem [kiến trúc và đối chiếu yêu cầu](docs/architecture.md), [hợp đồng API](docs/api.md), [tình trạng triển khai](docs/implementation-status.md) và [tài liệu API gốc](docs/api-references.md).
