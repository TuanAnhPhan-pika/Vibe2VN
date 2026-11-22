# Sửa lỗi cuộn hội thoại

Đã tái hiện lỗi bằng cuộc trò chuyện 35 tin nhắn. Grid/flex ancestor không giới hạn chiều cao khiến chat-log giãn theo nội dung, ô nhập bị đẩy ra ngoài cửa sổ. Ở 1440x900, ô nhập trước sửa nằm ngoài màn hình, vùng composer bắt đầu khoảng y=3137.

Đã giới hạn grid row bằng minmax(0, 1fr), cho workspace co chiều cao với min-height:0, giữ header/composer không bị co, và cho chat-log chiếm phần chiều cao còn lại với overflow-y:auto. Thanh cuộn có màu và bề rộng rõ; vùng hội thoại nhận focus để cuộn bằng bàn phím. Giữ nhận diện Framed sheet và cơ chế tự cuộn hiện có.

Kiểm tra bản production bằng Chrome headless, gửi 35 tin nhắn thật qua giao diện, dùng mouse wheel lên/xuống rồi nhập và gửi tiếp: đạt ở 1440x900, 1143x900 (gần ảnh báo lỗi), 768x1024, 390x844 và 390x480. Ở cả 5 kích thước, ô nhập luôn hiện, composer không đổi vị trí khi cuộn, scrollTop thay đổi đúng hướng, không tràn ngang/tràn trang và không có JavaScript exception. Sau sửa ở 1440x900, composer nằm trong y=642..891.

TypeScript + Vite production build thành công. Inspector 1440/768/390: 0 FAIL, 0 WARN. Đã xem ảnh màn hình đầu và cả 5 ảnh hội thoại dài. Source lint có 2 cảnh báo cũ cho tên action unlock, không liên quan CSS.

Ảnh và số đo trước/sau ở .taste-skill/scroll/. Chỉ sửa styles.css và thêm tabIndex cho chat-log trong TripWizard.tsx; không thay API hay logic lập lịch. Việc kiểm tra này không mô phỏng bàn phím ảo iOS/Android thực.