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
        chat_llm.py             # bóc tách câu chat tiếng Việt & surgical replan bằng LLM
        video_understanding.py  # A · file/URL hoặc wishes -> ExperienceDNA
        intent_parser.py        # B · wishes -> TripIntent
        place_pool.py           # D · truy vấn, hợp nhất, chuẩn hóa ứng viên
        ai_matching.py          # Tier-2 AI semantic matching (song song 20 điểm/lô)
        place_tagger.py         # gắn nhãn trải nghiệm song song (32 điểm/lô)
        affiliate.py            # gợi ý đặt phòng/di chuyển (Traveloka, Trip.com, Vexere...)
        video_frames.py         # temporary upload, FFprobe/FFmpeg, cleanup
        ai_vision.py            # OpenAI Vision + strict JSON Schema
        gemini_vision.py        # Gemini JSON/Vision adapter (xoay vòng key)
        groq_vision.py          # Groq JSON/Vision adapter
        pipeline.py             # khởi tạo adapter và điều phối A–G
      providers/
        http.py                 # timeout, semaphore, retry có giới hạn
        key_health.py           # theo dõi cooldown/sức khỏe API key theo provider
        serper_places.py        # Google Maps & Reviews qua Serper (query routing + trần động)
        goong_places.py         # geocode, tìm điểm và chi tiết Goong Maps
        goong_routes.py         # DistanceMatrix (1 origin/lần + binary split 400) & Directions
        geoapify_places.py      # geocode, tìm điểm, chi tiết và giờ từ OpenStreetMap
        geoapify_routes.py      # ma trận thời gian/khoảng cách, tuyến từng chặng
        place_evidence.py       # giá website và rating cho danh sách rút gọn
        serpapi_places.py       # đánh giá và khoảng chi tiêu do khách báo (fallback)
        viator.py               # danh mục, phần bao gồm, điểm hẹn, lịch gói
        google_places.py        # Search/Details/Photo, normalize, opening periods
        google_routes.py        # matrix theo index, partial batches, final route quotes
        foody.py                # bổ sung giá từ connector được cấp phép
        video_source.py         # tải HTTPS hoặc nhận byte stream từ connector
        demo.py                 # fixture provider có nhãn
      domain/
        experience.py           # phân loại venue_kind (gồm nightlife), nhận diện chùa/brand/facets
        geo_filter.py           # C · resolve xuất phát, lọc km/trạng thái
        matcher.py              # E · lọc điều kiện, chấm điểm và chọn shortlist theo số ngày
        route_opening_check.py  # F · ma trận, kiểm tra giờ và tuyến tại ETA
        day_order.py            # tối ưu thứ tự chặng trong ngày
        visit_cost.py           # ước lượng chi phí tham quan & di chuyển
        planner.py              # G · chọn và xếp điểm, giờ ăn/nightlife, đa dạng, tính tổng
        replan.py               # refresh dữ liệu, surgical replace/remove, version/diff, không DB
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

## Các quyết định vận hành hiện tại

Chat hỗ trợ cả nhập tự nhiên qua LLM (`chat_llm.py`) lẫn chỉnh từng trường trong modal; đầu vào video là tùy chọn (có thể lập lịch trực tiếp từ mô tả chat qua `analyze_wishes_to_dna`).

Discovery với `SerperPlaces` mặc định chạy `4–5 query` (1–2 ngày), `5–6` (3 ngày), `6–7` (4–5+ ngày), và tự nới lên trần `7 / 8 / 9 query` khi người dùng yêu cầu nhiều hoạt động đặc thù (kèm cảnh báo nếu vượt trần). Luôn giữ tối thiểu 1 slot quán ăn, chống trùng query cafe, và giữ tiếng Việt có dấu cho hoạt động trích từ DNA. Shortlist mở rộng theo số ngày (`32 + max(0, days - 2) * 12`) với AI matching song song 20 điểm/lô và tagging 32 điểm/lô.

Planner hỗ trợ cả đi về trong ngày (`tripEnd="origin"`) và lưu trú tại điểm đến nhiều ngày (`tripEnd="destination"`). Bữa ăn chính (không phải điểm tâm) được dời sang từ `11:00`, bữa thứ 2 sau bữa trưa dời sang `17:30`; bar/club/lounge không xếp ban ngày (từ `18:00`, sunset bar từ `16:00`), tối đa 1 bar/ngày và không xếp 2 đồi/thác/hồ/farm cùng kiểu liên tiếp. Khi `dayEndHour >= 22`, planner giữ khung tối/đêm cho ăn tối, chợ đêm hoặc bar chill thay vì dừng sớm lúc chiều. Điểm không có giờ mở được loại khỏi lịch thay vì khẳng định đang mở.

Tổng chi phí chỉ gồm các điểm có giá tham khảo nhân số người. Xăng xe, phí đường, lưu trú và khoản chưa biết luôn nêu riêng. `budgetHard` giới hạn phần giá POI đã biết và loại POI không có giá; không bảo đảm tổng chuyến đi nếu các khoản khác chưa có báo giá.

Bản đồ hỗ trợ Goong Maps / Geoapify / Google Maps theo cấu hình `MAP_PROVIDER`, hiển thị vị trí điểm, giờ dự kiến, thời gian và khoảng cách từng chặng theo đúng phương tiện đã chọn (`TWO_WHEELER` hoặc `DRIVE`). Demo dùng sơ đồ thứ tự có nhãn giả lập `MOCK`.
