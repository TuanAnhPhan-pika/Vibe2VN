# Trạng thái triển khai ban đầu

Ngày 22/11/2026. Đây là nền tảng MVP chạy local để bắt đầu dự án, chưa phải bản production hay tuyên bố hoàn thành toàn bộ Definition of Done của tài liệu V5.

Đã có chatbot tiếng Việt, upload và preview video, hỏi/validate điều kiện, form chỉnh chi tiết, trọng số, timeline, phiên bản lịch, tải JSON, xem nguồn, trạng thái lỗi và retry. FastAPI có orchestration và replan stateless, Google Places/Photos/Routes adapters, Vision Structured Outputs, FFmpeg temporary frames, fixture minh bạch, Foody extension point tắt.

Đã kiểm thử tự động: chat theo các trường; multipart; km đường bộ; điểm đóng vĩnh viễn; thiếu tuyến/giờ; toàn thời lượng thăm; overnight; giờ thường lệ cho tương lai; current week đóng không dùng regular thay thế; must-visit conflict; giá unknown; hard budget cho POI; mapping matrix đảo thứ tự; retry 429 giới hạn; replan đổi mode/giữ khóa; không tự fallback live thành mock.

Frontend đã build production và kiểm tra ảnh giao diện ở 1440, 768, 390px. Công cụ browser tương tác của phiên làm việc không khả dụng; các thao tác UI chưa được xác nhận bằng browser click tự động. Các luồng nghiệp vụ được kiểm tra qua API.

Chưa xác minh live end-to-end: chưa có Google/OpenAI key, billing/quota và video thật có FFmpeg trong cấu hình dự án. Cần thử Places search/details/photo, Routes TWO_WHEELER tại vùng thật, AI từ video thật, timeout/quota thật và attribution với dữ liệu thật. Trạng thái provider có key chỉ là configured_unverified.

Giới hạn: chat rule-based, chưa tự hiểu mọi câu tự nhiên; chưa có multi-turn LLM tổng quát. Optimizer heuristic, chưa bảo đảm tối ưu toàn cục; ngày đi/về cùng origin; chưa có booking/lưu trú, báo giá đầy đủ hay polyline toàn tuyến. Foody chưa có licensed connector. Các endpoint preview/enrich/optimize riêng chưa tách. Dedupe hiện dựa provider ID vì mới có một nguồn live; gộp liên nguồn cần hoàn thiện khi có nguồn thứ hai được cấp phép.

Hướng giao diện: Framed sheet, seed 337948311; nền xanh xám rất nhạt lấy từ màu biển, IBM Plex Sans tự host. Dấu V kép và bảng điều kiện phản hồi theo chat tạo nhận diện. Không dùng ảnh giả để đại diện POI thật; toàn bộ bộ mẫu nằm ở `backend/app/fixtures/places.json` và `providers/demo.py`.
