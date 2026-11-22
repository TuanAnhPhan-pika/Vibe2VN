# Tài liệu API dùng khi triển khai

Các adapter được đối chiếu tài liệu chính thức ngày 22/11/2026. Quyền API, billing, quota và vùng phủ cần kiểm tra trên tài khoản thực trước khi bật live.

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
- [Foody quy định sử dụng](https://www.foody.vn/dieu-khoan-su-dung): chưa có connector/crawler được cấp phép trong dự án này.
