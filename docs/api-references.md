# Tài liệu API dùng khi triển khai

Các adapter được đối chiếu tài liệu chính thức ngày 22/11/2026. Quyền API, billing, quota và vùng phủ cần kiểm tra trên tài khoản thực trước khi bật live.

- [Geoapify Geocoding](https://apidocs.geoapify.com/docs/geocoding/forward-geocoding/) cho điểm xuất phát và vùng đích.
- [Geoapify Places](https://apidocs.geoapify.com/docs/places/index.html) tìm ứng viên theo danh mục và bán kính.
- [Geoapify Place Details](https://apidocs.geoapify.com/how-to/place-discovery/place-details-by-id-or-coordinates/) lấy chi tiết và giờ mở cửa khi có dữ liệu nguồn.
- [Geoapify Route Matrix](https://apidocs.geoapify.com/docs/routing/route-matrix/) lấy khoảng cách và thời gian theo cặp.
- [Geoapify Routing](https://apidocs.geoapify.com/docs/routing/) định tuyến từng chặng theo cấu hình phương tiện.

- [Google Places Text Search](https://developers.google.com/maps/documentation/places/web-service/text-search): POST searchText, field masks và location bias; road guard vẫn chạy sau search.
- [Google Place Details](https://developers.google.com/maps/documentation/places/web-service/place-details): hydrate top N, field masks có ảnh hưởng billing.
- [Place resource](https://developers.google.com/maps/documentation/places/web-service/reference/rest/v1/places): business status và opening periods.
- [Google Place Photos](https://developers.google.com/maps/documentation/places/web-service/place-photos): photo resource name và attribution.
- [Google Compute Route Matrix](https://developers.google.com/maps/documentation/routes/compute_route_matrix): giới hạn phần tử, lỗi từng cặp, ánh xạ originIndex/destinationIndex.
- [Google Compute Routes](https://developers.google.com/maps/documentation/routes/compute_route_directions): xác nhận các chặng theo mode và departureTime.
- [Google two-wheeler](https://developers.google.com/maps/documentation/routes/route_two_wheel): vùng phủ và cảnh báo phương tiện.
- [Google Places policies](https://developers.google.com/maps/documentation/places/web-service/policies): attribution và hạn chế lưu nội dung.
- [OpenAI image input](https://developers.openai.com/api/docs/guides/images-vision): gửi các frame ảnh vào Responses.
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs): strict JSON Schema cho ExperienceDNA.
- [HTTPX request extensions](https://www.python-httpx.org/advanced/extensions/#sni_hostname): kết nối IP đã xác minh và vẫn xác thực TLS bằng hostname gốc.
- [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies): yêu cầu phê duyệt cho thao tác tải nội dung nghe nhìn.
- [TikTok Display API](https://developers.tiktok.com/docs/en/display-api-overview): endpoint metadata và trình phát nhúng.
- [Foody quy định sử dụng](https://www.foody.vn/dieu-khoan-su-dung): adapter cần nguồn được cấp phép và quyền truy cập phù hợp.
