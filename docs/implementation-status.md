# Trạng thái triển khai ban đầu

Ngày 22/11/2026. Đây là nền tảng MVP chạy local để bắt đầu dự án, chưa phải bản production hay tuyên bố hoàn thành toàn bộ Definition of Done của tài liệu V5.

Đã có chatbot tiếng Việt, upload và preview video, hỏi/validate điều kiện, form chỉnh chi tiết, trọng số, timeline, phiên bản lịch, tải JSON, xem nguồn, trạng thái lỗi và retry. FastAPI có orchestration và replan stateless, Google Places/Photos/Routes adapters, Vision Structured Outputs, FFmpeg temporary frames, fixture minh bạch, Foody extension point tắt.

Đã kiểm thử tự động: chat theo các trường; multipart; km đường bộ; điểm đóng vĩnh viễn; thiếu tuyến/giờ; toàn thời lượng thăm; overnight; giờ thường lệ cho tương lai; current week đóng không dùng regular thay thế; must-visit conflict; giá unknown; hard budget cho POI; mapping matrix đảo thứ tự; retry 429 giới hạn; replan đổi mode/giữ khóa; không tự fallback live thành mock.

Frontend đã build production và kiểm tra ảnh giao diện ở 1440, 768, 390px. Công cụ browser tương tác của phiên làm việc không khả dụng; các thao tác UI chưa được xác nhận bằng browser click tự động. Các luồng nghiệp vụ được kiểm tra qua API.

Chưa xác minh live end-to-end: chưa có Google/OpenAI key, billing/quota và video thật có FFmpeg trong cấu hình dự án. Cần thử Places search/details/photo, Routes TWO_WHEELER tại vùng thật, AI từ video thật, timeout/quota thật và attribution với dữ liệu thật. Trạng thái provider có key chỉ là configured_unverified.

Chat hỏi theo trường và hỗ trợ một số câu lệnh rõ ràng. Optimizer dùng heuristic. Ngày đi/về cùng điểm xuất phát. Chi phí chỉ gồm các khoản có nguồn từ địa điểm. Bản đồ mở tuyến trên Google Maps theo từng chặng.

Ngày 23/11/2026 bổ sung các API enrich/preview/optimize, điều chỉnh điều kiện và thay điểm theo phiên bản, truy vấn theo DNA, điểm thành phần, nguồn ảnh/review và liên kết tuyến. Ma trận phân biệt lỗi một phần và lỗi toàn bộ. Giờ đặc biệt của Google giữ hiệu lực trong phần ngày nằm trong cửa sổ 7 ngày. Kiểm tra lại bằng test backend, build frontend và thao tác ở 1440px/390px trong chế độ MOCK.

Backend có các module A–G theo sơ đồ V5. Đầu vào hỗ trợ tệp và URL HTTPS. Vision xuất hoạt động theo mốc khung hình; E chấm độ khớp và G theo dõi hoạt động đã được ghép vào lịch. URL MP4 công khai đã tải và trích 8 khung hình thật. Live OpenAI/Google Maps và các connector mạng xã hội/Foody vẫn cần cấu hình bằng tài khoản được cấp quyền để kiểm tra đầu cuối.

Hướng giao diện: Framed sheet, seed 337948311; nền xanh xám rất nhạt lấy từ màu biển, IBM Plex Sans tự host. Dấu V kép và bảng điều kiện phản hồi theo chat tạo nhận diện. Không dùng ảnh giả để đại diện POI thật; toàn bộ bộ mẫu nằm ở `backend/app/fixtures/places.json` và `providers/demo.py`.

## Xác minh Geoapify và Gemini

Backend local chạy với Geoapify cho địa điểm và định tuyến, Gemini cho video và `DEMO_PROVIDER=0`. Đã tạo lịch thật TP.HCM → Vũng Tàu từ YouTube công khai ở chế độ xe máy và tính lại V2 ở chế độ ô tô. Lịch xe máy gồm hai quán cà phê có giờ niêm yết. Các ứng viên thiếu giờ bị loại khỏi lịch và giá chưa có nguồn được giữ trống. Đã kiểm tra giao diện bản đồ ở 1440px và 390px với phản hồi thu từ lần chạy thật.

## Cập nhật 29–30/11/2026 (Live Goong + Serper + Gemini/Groq)

- **Stack live hiện đang vận hành:** `MAP_PROVIDER=goong` (Goong Places + DistanceMatrix 1 origin/lần có binary-split khi gặp HTTP 400 `NOT_FOUND` + Directions), `SerperPlaces` (Google Maps + Reviews có xoay vòng key & cooldown), `Gemini` / `Groq` cho bóc tách chat, AI matching và vision. Đã triển khai frontend trên Vercel (`https://www.vibe2vn.ggff.net/`) và backend trên Render.
- **Chatbot & Replan:** Hỗ trợ bóc tách câu tiếng Việt tự nhiên (gồm tự trích `mustVisit` + `mustVisitTimings`, nhận diện phân biệt dấu như *Phố Cổ* vs *Phở Cổ*), và surgical replan (`replace` / `remove`) giữ nguyên các điểm khác trong lịch.
- **Mở rộng chuyến nhiều ngày & Query Routing:**
  - Shortlist mở rộng động theo số ngày (`32 + max(0, days - 2) * 12`), loại bỏ ứng viên không có rating và điểm thấp, chạy AI matching (20 điểm/lô) và tagging (32 điểm/lô) song song.
  - `SerperPlaces` có bộ nhận diện hoạt động đặc thù mở rộng (bar/pub/lounge, săn mây, bida, karaoke, pickleball, spa, workshop, farm, vườn hoa, leo núi, zipline...), giữ tiếng Việt có dấu cho hoạt động từ DNA, trần query theo ngày (`7 / 8 / 9`), luôn khóa cứng 1 slot quán ăn, chống trùng query cafe và phát cảnh báo khi vượt trần.
- **Chất lượng lịch trình (Planner & UI):**
  - Phân loại chuẩn `venue_kind = "nightlife"` cho bar/pub/cocktail/lounge; chặn bar/club ban ngày (từ `18:00`, sunset bar từ `16:00`), tối đa 1 bar/ngày và không xếp 2 đồi/thác/hồ/farm cùng kiểu liên tiếp.
  - Giờ ăn sinh học: không xếp bữa chính (BBQ/nướng/lẩu/cơm) trước `11:00`, không xếp 2 bữa trưa liên tiếp trước `17:30`, cộng điểm đa dạng điểm tham quan ban ngày và giữ khung ăn tối + bar/chợ đêm khi `dayEndHour >= 22`.
  - Nhãn gợi ý trên thẻ UI (`Results.tsx`) đúng theo khung giờ (không gắn *"săn mây / bình minh"* cho cafe từ `11:00` trở đi; nhận diện đúng thẻ cocktail bar).
- **Kiểm thử hiện tại:** `147 passed` ở backend (`pytest -q`), `npm run build` xanh ở frontend, đã kiểm thử live các tuyến TP.HCM → Huế, TP.HCM → Phú Quốc (3 ngày) và TP.HCM → Đà Lạt (3 ngày đi đêm). Connector Foody và connector tải video mạng xã hội vẫn tắt cho tới khi có quyền truy cập phù hợp.
