# Kiến trúc VIBE2VN

Nguồn yêu cầu là tài liệu V5 do chủ dự án cung cấp, có phần mở đầu V4, các mục 13–20 mở rộng operational planner và mục 21–26 xác định các khối AI/API. Yêu cầu trực tiếp mới nhất của chủ dự án đổi UI thành chatbot; các điều kiện vận hành ở backend vẫn giữ.

## Cấu trúc

```text
Vibe2VN/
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
        video_understanding.py  # A · file/URL -> ExperienceDNA
        intent_parser.py        # B · wishes -> TripIntent
        place_pool.py           # D · truy vấn, hợp nhất, chuẩn hóa ứng viên
        video_frames.py         # temporary upload, FFprobe/FFmpeg, cleanup
        ai_vision.py            # Responses API + strict JSON Schema
        pipeline.py             # khởi tạo adapter và điều phối A–G
      providers/
        http.py                 # timeout, semaphore, tối đa 3 attempts
        geoapify_places.py      # geocode, tìm điểm, chi tiết và giờ từ OpenStreetMap
        geoapify_routes.py      # ma trận thời gian/khoảng cách, tuyến từng chặng
        place_evidence.py       # giá website và rating cho danh sách rút gọn
        serpapi_places.py       # đánh giá và khoảng chi tiêu do khách báo
        viator.py               # danh mục, phần bao gồm, điểm hẹn, lịch gói
        google_places.py        # Search/Details/Photo, normalize, opening periods
        google_routes.py        # matrix theo index, partial batches, final route quotes
        foody.py                # bổ sung giá từ connector được cấp phép
        video_source.py         # tải HTTPS hoặc nhận byte stream từ connector
        demo.py                 # fixture provider có nhãn
      domain/
        geo_filter.py           # C · resolve xuất phát, lọc km/trạng thái
        matcher.py              # E · lọc điều kiện, chấm điểm và chọn top N
        route_opening_check.py  # F · ma trận, kiểm tra giờ và tuyến tại ETA
        planner.py              # G · chọn và xếp điểm, tính tổng, trả cảnh báo
        replan.py               # refresh dữ liệu, version/diff, không DB
      fixtures/places.json      # POI giả lập, không chứa Google Maps content
    tests/
  docs/
```

## Dòng dữ liệu

FastAPI nhận nguồn video và điều kiện. A trích khung hình kèm mốc giây. B tách điểm bắt buộc, điểm tránh và sở thích. C xác định điểm xuất phát để D tìm ứng viên theo DNA và khu vực. C kiểm km đường bộ trước E. E chọn danh sách lấy Place Details, sau đó lọc ngân sách cứng và xếp hạng lại. F lấy ma trận giữa các điểm đã chọn. G dùng F để xác minh từng lượt ghé và lượt về trước khi chốt lịch.

Gemini nhóm các bước có cùng phạm vi venue hoặc cùng dịch vụ. Khi nhóm đầu tiên còn mơ hồ, A đọc thêm hai cảnh rồi cân nhắc cảnh thứ ba. D tra dữ liệu website của ứng viên đã qua danh sách rút gọn và có thể gọi Brave Place Search khi có key. D kiểm danh mục Viator theo vùng; E đối chiếu bước bắt buộc với phần bao gồm của một gói, giữ trạng thái khớp một phần khi thiếu bằng chứng. G chỉ xếp gói đầy đủ khi có điểm hẹn, khung giờ, thời lượng và tuyến phù hợp. Nếu thời gian chờ đáng kể, G thử chuyển vị trí của cả lượt ghé và xác minh lại phương án tốt hơn bằng F.

Gửi tệp hoặc URL cùng preferences bằng multipart. Replan nhận lịch hiện tại, giữ DNA của video và lấy mới giờ, giá, tuyến. Backend xử lý theo request, xóa tệp tạm sau khi trích khung hình và chỉ trả thông tin loại nguồn video. Lịch live xuất điều kiện cùng Place ID.

Khi dùng Geoapify và cấu hình SerpApi, E dành chỗ tra cứu theo hoạt động, rồi D đối chiếu tên, số nhà và tọa độ. Mỗi lần lập lịch có tối đa 6 lượt tìm và 4 lượt lấy review. E áp đầy đủ trọng số sau khi bổ sung nguồn. D giữ giá từng món để tham khảo, còn chi tiêu từ review cần ít nhất 3 lượt trong cùng khoảng và ít nhất 60% số review có giá trong mẫu. Chi tiêu do khách báo góp điểm cho ngân sách linh hoạt và có tổng riêng; ngân sách cứng dùng phần giá có nguồn của lượt ghé. Giờ cho toàn lượt ghé vẫn được kiểm tại F.

## Ranh giới để phát triển và bảo trì

| Khối | Hợp đồng nội bộ | Điểm mở rộng |
| --- | --- | --- |
| A · Video Understanding | Tệp hoặc URL → `ExperienceDNA`, `VideoSource` | Thay nguồn video ở `providers/video_source.py`, thay cách lấy khung hình ở `video_frames.py`, thay mô hình ở `ai_vision.py`. Các mốc thời gian là ước lượng từ khung hình. |
| B · Intent Parsing | `Preferences` → `TripIntent` | Có thể bổ sung bộ hiểu ngôn ngữ trả cùng kiểu dữ liệu. D mới đối chiếu tên địa điểm với ID từ nguồn. |
| C · Geo Filter | Điểm xuất phát, ứng viên, phương tiện → `GeoOrigin`, `RouteMatrix`, danh sách đủ điều kiện | Kiểm thử riêng giới hạn km, route thiếu và xung đột điểm bắt buộc. |
| D · Place Data Pool | DNA, intent, khu vực → `Place[]` có nguồn | Viết adapter nguồn mới rồi chuẩn hóa tại D. Foody bổ sung giá cho Google Place ID đã xác minh. |
| E · Experience Matching | Ứng viên hợp lệ, DNA, trọng số → `Place[]` kèm điểm và lý do | Thay rubric hoặc đặc trưng tại `rank()`. Test riêng thứ hạng, giá thiếu và thang điểm. |
| F · Route & Opening Check | Điểm chọn, ETA, mode, khung giờ → ma trận và `VerifiedVisit` | Thay định tuyến ở adapter, kiểm cả lượt ghé và lượt về tại `verify_visit()`. |
| G · Itinerary Optimizer | Ứng viên có điểm, ma trận, ràng buộc → `DayPlan[]`, `Totals`, cảnh báo và lý do | Có thể đổi thuật toán chọn điểm và tái sử dụng F để xác minh lịch được đề xuất. |

Giữ `pipeline.py` ở vai trò tổ chức thứ tự, đóng kết nối và ghép kết quả. Thêm test vào khối thay đổi trước, sau đó chạy `test_api.py` để xác nhận hợp đồng tạo lịch, xem trước và replan.

## Quy tắc và vị trí kiểm tra

| Yêu cầu tài liệu | Nơi thực hiện |
| --- | --- |
| React/TS và FastAPI, không DB | `frontend/`, `backend/`, dependencies |
| Video + đủ điều kiện trước gợi ý | `TripWizard.tsx`, `Preferences`, `/api/analyze-and-plan` |
| Lấy mẫu theo thời lượng tệp, phân tích YouTube qua Gemini | `video_frames.py` (8–36 khung hình), `gemini_vision.py`, `ai_vision.py` |
| Phân tích tệp hoặc link video trực tiếp qua Groq | `FILE_VISION_PROVIDER=groq` dùng `groq_vision.py` để gửi lưới khung hình có mốc giây, giữ cùng hợp đồng `ExperienceDNA`. |
| Key chỉ ở BE | `config.py`, `.env` bị ignore; FE gọi `/api` |
| Google official API, field masks | `google_places.py`, `google_routes.py` |
| Không giả tên POI do AI suy ra | DNA không có POI; must-visit resolve bằng provider, mơ hồ -> conflict |
| Hard road km trước ranking | `geo_filter.py` chạy trước `matcher.py` |
| Hydrate top 10–20 | `TOP_N=12`, cap 20 |
| Timeout, retry, bounded concurrency, partial | `http.py`, `video_source.py`, `place_pool.py`, `google_routes.py` |
| Google openNow khác planned arrival | `opening_windows()`, `covering_slot()` không dùng openNow |
| Đủ giờ cho cả lượt ghé, overnight | interval timestamps có offset, end <= closing/dayEnd |
| Hours xa ngày -> provisional | `REGULAR_ONLY`, `REGULAR_HOURS_RECHECK`, UI/cảnh báo |
| Unknown routes không phải 0 | prefill `NO_ROUTE`, duration/distance null |
| Unknown prices không phải 0 | nullable `Price`, totals chỉ phần đã biết, costComplete=false |
| TWO_WHEELER không thay DRIVE | mode đi xuyên suốt mọi matrix và final quote |
| Locked conflict không tự xóa | `geo_filter`, `planner`, `replan` trả 409 |
| V1/V2 stateless + lý do | `replan.py`, `changes`, sidebar phiên bản trong RAM |
| Attribution, freshness và MOCK | `Source`, `Photo`, `Results.tsx`, nguồn trạng thái |
| Foody có điều kiện cấp phép | adapter chỉ gọi endpoint đã cấu hình khi bật cả cờ cho phép và sử dụng |

## Các quyết định MVP

Chat theo từng trường + rules là phạm vi ban đầu; phần video live dùng Vision LLM. Planner dùng heuristic có phạt thời gian đi/chờ, không tối ưu toàn cục. Mỗi ngày xuất phát và quay về origin; chưa hỗ trợ tour qua đêm ở nơi lưu trú khác. Điểm không có giờ mở được loại khỏi lịch thay vì khẳng định đang mở. Thiếu lịch khả thi cho đủ số ngày phải cảnh báo, không nhân bản POI để lấp lịch.

Tổng chi phí chỉ gồm các điểm có giá tham khảo nhân số người. Xăng xe, phí đường, lưu trú và khoản chưa biết luôn nêu riêng. `budgetHard` giới hạn phần giá POI đã biết và loại POI không có giá; không bảo đảm tổng chuyến đi nếu các khoản khác chưa có báo giá.

Bản đồ Geoapify hiển thị vị trí điểm trên OpenStreetMap, kèm giờ dự kiến, thời gian và khoảng cách tuyến Geoapify. Các chặng dùng cấu hình định tuyến theo phương tiện đã chọn. Giờ mở cửa từ OpenStreetMap được kiểm tra cho toàn bộ khung giờ ghé và được đánh dấu theo lịch niêm yết. Adapter Google có liên kết từng chặng và polyline theo phản hồi nguồn. Demo dùng sơ đồ thứ tự có nhãn giả lập.
