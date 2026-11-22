# Kiến trúc VIBE2VN

Nguồn yêu cầu là tài liệu V5 do chủ dự án cung cấp, có phần mở đầu V4, các mục 13–20 mở rộng operational planner và mục 21–26 xác định các khối AI/API. Yêu cầu trực tiếp mới nhất của chủ dự án đổi UI thành chatbot; các điều kiện vận hành ở backend vẫn giữ.

## Cấu trúc

```text
C:\Vibe2VN\
  frontend/
    src/
      pages/TripWizard.tsx       # chatbot, thu thập điều kiện, video, phiên bản
      pages/Results.tsx          # timeline, map, bằng chứng và diff
      components/Preferences.tsx # chỉnh điều kiện, trọng số, mong muốn
      components/Modal.tsx      # dialog có focus trap native
      api/client.ts             # chỉ gọi backend cùng origin
      types.ts                  # contract TypeScript
      state.ts                  # format, draft và preset demo
      styles.css                # token và responsive
  backend/
    app/
      main.py                   # FastAPI endpoints
      config.py                 # env, quota bounds
      schemas.py                # Pydantic contract
      errors.py                 # lỗi có code/details
      services/
        chat.py                 # hội thoại theo trường, stateless
        intent_parser.py        # wishes -> hard/soft constraints
        video_frames.py         # temporary upload, FFprobe/FFmpeg, cleanup
        ai_vision.py            # Responses API + strict JSON Schema
        pipeline.py             # request-scoped pool và điều phối
      providers/
        http.py                 # timeout, semaphore, tối đa 3 attempts
        google_places.py        # Search/Details/Photo, normalize, opening periods
        google_routes.py        # matrix theo index, final route quotes
        foody.py                # interface chưa kích hoạt connector
        demo.py                 # fixture provider có nhãn
      domain/
        geo_filter.py           # hard km, mode, business/route status
        matcher.py              # weighted similarity sau hard filter
        planner.py              # greedy + kiểm cửa sổ giờ, buffer, lượt về
        replan.py               # refresh dữ liệu, version/diff, không DB
      fixtures/places.json      # POI giả lập, không chứa Google Maps content
    tests/
  docs/
```

## Dòng dữ liệu

Chat + video + preferences → FastAPI/Pydantic → 8 frames → Vision DNA → intent rules → Places discovery song song → gộp theo provider ID → origin matrix → hard km/status filter → weighted rank → hydrate top N → pair matrix → chọn điểm theo utility/travel/wait → Compute Routes theo giờ đi từng chặng → kiểm toàn bộ thời lượng thăm và lượt về → itinerary + nguồn + cảnh báo.

FE gửi video và preferences trong cùng multipart orchestration request. Mỗi chat request gửi draft; mỗi replan request gửi whole-plan. Backend không có session store. Video chỉ vào TemporaryDirectory và bị xóa khi xử lý xong hoặc lỗi. Không lưu Google raw content, ảnh, review hay cache dài hạn.

## Quy tắc và vị trí kiểm tra

| Yêu cầu tài liệu | Nơi thực hiện |
| --- | --- |
| React/TS và FastAPI, không DB | `frontend/`, `backend/`, dependencies |
| Video + đủ điều kiện trước gợi ý | `TripWizard.tsx`, `Preferences`, `/api/analyze-and-plan` |
| 6–12 frame, AI chỉ trả DNA | `video_frames.py` (8 frames), `ai_vision.py` |
| Key chỉ ở BE | `config.py`, `.env` bị ignore; FE gọi `/api` |
| Google official API, field masks | `google_places.py`, `google_routes.py` |
| Không giả tên POI do AI suy ra | DNA không có POI; must-visit resolve bằng provider, mơ hồ -> conflict |
| Hard road km trước ranking | `geo_filter.py` chạy trước `matcher.py` |
| Hydrate top 10–20 | `TOP_N=12`, cap 20 |
| Timeout, retry, bounded concurrency, partial | `http.py`, `pipeline.py`; không có fallback live giả |
| Google openNow khác planned arrival | `opening_windows()`, `covering_slot()` không dùng openNow |
| Đủ giờ cho cả lượt ghé, overnight | interval timestamps có offset, end <= closing/dayEnd |
| Hours xa ngày -> provisional | `REGULAR_ONLY`, `REGULAR_HOURS_RECHECK`, UI/cảnh báo |
| Unknown routes không phải 0 | prefill `NO_ROUTE`, duration/distance null |
| Unknown prices không phải 0 | nullable `Price`, totals chỉ phần đã biết, costComplete=false |
| TWO_WHEELER không thay DRIVE | mode đi xuyên suốt mọi matrix và final quote |
| Locked conflict không tự xóa | `geo_filter`, `planner`, `replan` trả 409 |
| V1/V2 stateless + lý do | `replan.py`, `changes`, sidebar phiên bản trong RAM |
| Attribution, freshness và MOCK | `Source`, `Photo`, `Results.tsx`, nguồn trạng thái |
| Foody có điều kiện cấp phép | adapter unavailable, không crawler |

## Các quyết định MVP

Chat theo từng trường + rules là phạm vi ban đầu; phần video live dùng Vision LLM. Planner dùng heuristic có phạt thời gian đi/chờ, không tối ưu toàn cục. Mỗi ngày xuất phát và quay về origin; chưa hỗ trợ tour qua đêm ở nơi lưu trú khác. Điểm không có giờ mở được loại khỏi lịch thay vì khẳng định đang mở. Thiếu lịch khả thi cho đủ số ngày phải cảnh báo, không nhân bản POI để lấp lịch.

Tổng chi phí chỉ gồm các điểm có giá tham khảo nhân số người. Xăng xe, phí đường, lưu trú và khoản chưa biết luôn nêu riêng. `budgetHard` giới hạn phần giá POI đã biết và loại POI không có giá; không bảo đảm tổng chuyến đi nếu các khoản khác chưa có báo giá.

Bản đồ live hiển thị vị trí từng điểm bằng Google Maps embed, các chặng là số liệu từ Routes; chưa vẽ polyline toàn tuyến. Demo dùng sơ đồ thứ tự có nhãn giả lập. Đây là giới hạn MVP, không giả tuyến đường thực.
