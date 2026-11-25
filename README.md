# VIBE2VN

Chatbot lập lịch du lịch Việt Nam từ video cảm hứng, thiết kế theo mô hình stateless **React / TypeScript + FastAPI** (không database, không Redis, không server session hay lưu lịch sử người dùng ở máy chủ).

## Tính năng chính

- **Giao diện Split-Screen Editorial**: Bên trái là chatbot hội thoại thu thập điều kiện theo từng bước với thanh tiến độ 8 mục; bên phải là canvas khám phá 9 mẫu điểm đến, bản đồ tương tác và lịch trình từng ngày.
- **Trích xuất Video DNA**: Hỗ trợ tải tệp video (`MP4`, `MOV`, `WebM`), dán link HTTPS trực tiếp hoặc link YouTube công khai; lấy mẫu khung hình bằng FFmpeg và phân tích hoạt động / thẩm mỹ / nhịp độ bằng Gemini hoặc Groq Vision.
- **Bản đồ & Tuyến đường Việt Nam (Goong + SerpApi)**:
  - Hỗ trợ `MAP_PROVIDER=goong` (Places, Place Detail, Distance Matrix, Routing, Vector Map) hoặc `geoapify` / `google`.
  - Bổ sung đánh giá, số lượt review và ảnh từ Google Maps qua SerpApi với cơ chế **xoay vòng nhiều API key** (`SERPAPI_API_KEY` phân tách bằng dấu phẩy).
  - Giữ riêng chế độ `TWO_WHEELER` (xe máy) và `DRIVE` (ô tô), không thay thế âm thầm.
- **Lọc cứng & Xếp hạng cân bằng**:
  - Lọc trước theo km đường bộ thực tế, trạng thái hoạt động và khung giờ mở cửa theo múi giờ Việt Nam (`Asia/Ho_Chi_Minh`).
  - Thang điểm mặc định: `vibe 45 · reviews 25 · price 15 · proximity 15`; nén chênh lệch số lượng review phía trên mốc 100 đánh giá để tránh điểm ảo/quá lệch.
  - Địa điểm bắt buộc (`mustVisit`) không khả thi sẽ trả xung đột rõ ràng để người dùng quyết định; hỗ trợ **replan toàn lịch** trả về version và diff.
- **Chế độ mẫu (MOCK)**: Chạy thử ngay không cần API key với dữ liệu được gắn nhãn `MOCK` rõ ràng.

## Cấu trúc thư mục

```text
Vibe2VN/
├── backend/          # FastAPI, domain planner/matcher/replan, providers (Goong, SerpApi, Geoapify, Vision)
├── frontend/         # React + TypeScript + Vite + MapLibre GL
├── docs/             # Kiến trúc, hợp đồng API, trạng thái triển khai và tài liệu thiết kế V5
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
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

> Hoặc nếu dùng `.venv` có sẵn: `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.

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
- API key của Goong, SerpApi, Gemini, Groq, OpenAI, Viator chỉ đọc ở backend (`backend/.env`).
- `SERPAPI_API_KEY` hỗ trợ truyền nhiều key cách nhau bởi dấu phẩy (`key1,key2,...`) để backend tự động xoay vòng khi hết quota.

## Kiểm thử & Build

```powershell
# Backend
cd backend
uv run pytest -q
# hoặc: .venv\Scripts\python.exe -m pytest -q

# Frontend
cd ..\frontend
npm run build
```

Xem thêm tài liệu chi tiết tại [docs/architecture.md](docs/architecture.md), [docs/api.md](docs/api.md) và [docs/implementation-status.md](docs/implementation-status.md).
