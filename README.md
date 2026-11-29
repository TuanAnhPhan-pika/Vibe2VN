# VIBE2VN

Chatbot lập lịch du lịch Việt Nam từ mô tả chat hoặc video cảm hứng, thiết kế theo mô hình stateless **React / TypeScript + FastAPI** (không database, không Redis, không server session hay lưu lịch sử người dùng ở máy chủ).

## Tính năng chính

- **Chatbot hội thoại thông minh & Giao diện Split-Screen**:
  - Bên trái là chatbot AI tiếng Việt tự bóc tách điều kiện từ câu tự nhiên (xuất phát, điểm đến, số ngày, giờ đi/về đến đêm muộn, ngân sách, số người, phương tiện, điểm bắt buộc kèm khung giờ, mong muốn/vibe) và hỗ trợ chỉnh sửa/thay thế cục bộ từng điểm trong lịch.
  - Bên phải là bảng điều kiện, bản đồ tương tác MapLibre GL và lịch trình từng ngày kèm ảnh, đánh giá, ước lượng chi phí và liên kết chỉ đường từng chặng.
- **Lập lịch từ Chat hoặc Video DNA**:
  - Có thể tạo lịch trực tiếp từ yêu cầu chat (không bắt buộc video), hoặc tải tệp video (`MP4`, `MOV`, `WebM`) / dán link HTTPS / link YouTube công khai để trích khung hình bằng FFmpeg và phân tích `ExperienceDNA` bằng Gemini hoặc Groq Vision.
- **Bản đồ & Nguồn địa điểm Việt Nam (Serper + Goong + SerpApi)**:
  - Hỗ trợ `MAP_PROVIDER=goong` (Places, Place Detail, Distance Matrix, Routing, Vector Map) kết hợp **Serper** (Google Maps & Reviews) và **SerpApi** (fallback) hoặc `geoapify` / `google`.
  - Xoay vòng nhiều API key (`SERPER_API_KEY`, `SERPAPI_API_KEY`, `GOONG_API_KEY`, `GEMINI_API_KEY`) phân tách bằng dấu phẩy và tự động đánh dấu cooldown khi gặp lỗi quota/rate-limit.
  - Bộ định tuyến query thông minh: mặc định **4–5 query** (1–2 ngày), **5–6** (3 ngày), **6–7** (4–5+ ngày); tự nới tối đa lên trần **7 / 8 / 9 query** khi người dùng yêu cầu nhiều hoạt động đặc thù (bar chill, săn mây, bida, zipline, farm, leo núi...), luôn khóa cứng 1 slot quán ăn, chống trùng danh mục và cảnh báo khi vượt trần.
  - Giữ riêng chế độ `TWO_WHEELER` (xe máy) và `DRIVE` (ô tô), không thay thế âm thầm.
- **Lọc cứng, AI Semantic Matching & Xếp lịch sinh học**:
  - Lọc trước theo km đường bộ thực tế, trạng thái hoạt động và khung giờ mở cửa theo múi giờ Việt Nam (`Asia/Ho_Chi_Minh`).
  - AI Semantic Matching chạy song song theo lô (20 điểm/lô) để chấm `vibeScore` theo không khí tổng thể chuyến đi, vai trò bữa ăn (`mealRole`), thời lượng thăm và độ liên quan du lịch.
  - Planner đảm bảo đa dạng điểm tham quan ban ngày, giờ ăn hợp lý (không xếp nướng/lẩu/bữa chính trước `11:00`, không xếp 2 bữa trưa liên tiếp), chặn bar/club ban ngày (trước `18:00`, riêng sunset bar từ `16:00`), tránh lặp 2 bar hoặc 2 đồi liên tiếp, và giữ lịch buổi tối/đêm khi `dayEndHour >= 22`.
  - Điểm bắt buộc (`mustVisit`) không khả thi sẽ trả xung đột rõ ràng (`409`); hỗ trợ **replan toàn lịch** trả về version và diff.
- **Chế độ mẫu (MOCK)**: Chạy thử ngay không cần API key với dữ liệu được gắn nhãn `MOCK` rõ ràng.

## Cấu trúc thư mục

```text
Vibe2VN/
├── backend/          # FastAPI, domain planner/matcher/replan, services (chat LLM, AI matching, vision), providers (Serper, Goong, SerpApi, Geoapify)
├── frontend/         # React + TypeScript + Vite + MapLibre GL
├── docs/             # Kiến trúc, hợp đồng API, trạng thái triển khai, hướng dẫn sử dụng và tài liệu thiết kế V5
├── README.md
└── AGENTS.md
```

## Cài đặt & Chạy trên Windows

Yêu cầu: **Node.js 22+**, **npm**, **Python 3.12+**, **[uv](https://docs.astral.sh/uv/)** (hoặc `venv` trong `backend/.venv`), và **FFmpeg/FFprobe** (nếu xử lý tệp video local).

### 1. Backend

```powershell
cd backend
uv sync --frozen
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

> Hoặc dùng `.venv` có sẵn: `.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload`.

### 2. Frontend

```powershell
cd frontend
npm ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm run dev -- --host 127.0.0.1 --port 5173
```

Mở **http://127.0.0.1:5173** (Swagger API tại **http://127.0.0.1:8000/docs**).

## Bảo mật & Biến môi trường

- **Không bao giờ commit file `.env`, `.env.local` hay API key thật lên Git.** Toàn bộ file `.env` và `.env.*` (trừ `.env.example`) đã được chặn trong `.gitignore`.
- API key của Serper, Goong, SerpApi, Gemini, Groq, OpenAI, Viator chỉ đọc ở backend (`backend/.env`).
- Các biến `SERPER_API_KEY`, `SERPAPI_API_KEY`, `GOONG_API_KEY`, `GEMINI_API_KEY` hỗ trợ truyền nhiều key cách nhau bởi dấu phẩy (`key1,key2,...`) để backend tự động xoay vòng khi gặp lỗi quota.

## Kiểm thử & Build

```powershell
# Backend
cd backend
uv run pytest -q
# hoặc: .\.venv\Scripts\pytest.exe -q

# Frontend
cd ..\frontend
npm run build
```

Xem thêm tài liệu chi tiết tại [docs/architecture.md](docs/architecture.md), [docs/api.md](docs/api.md) và [docs/implementation-status.md](docs/implementation-status.md).
