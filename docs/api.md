# API VIBE2VN

Base URL local `http://127.0.0.1:8000`. Xem Swagger tại `/docs` và schema máy đọc tại `/openapi.json`. Phản hồi API dùng `Cache-Control: no-store`.

| Method | Endpoint | Input / output |
| --- | --- | --- |
| GET | `/api/health` | service status, database=false |
| GET | `/api/providers/status` | fixture/configured_unverified/missing_key/unavailable; không gọi dịch vụ tính phí |
| POST | `/api/chat` | `{message,draft,field?,hasPlan}` → reply, draft, nextField, suggestions, readyToPlan, optional typed replanAction |
| POST | `/api/video/analyze` | Multipart hoặc form `video?`, `videoUrl?`, `useDemoVideo?` → `{dna,videoSource}` |
| POST | `/api/intents/parse` | JSON `Preferences` → `{soft_tags,must_visit,avoid}`. Tên điểm sẽ được đối chiếu ở bước tìm địa điểm. |
| POST | `/api/analyze-and-plan` | Multipart `preferences` (chuỗi JSON) + `video` hoặc `videoUrl` → `Plan` |
| POST | `/api/replan` | whole `plan` + action refresh/set_mode/lock/unlock/remove/replace/update_preferences → fresh Plan Vn+1 |
| POST | `/api/places/search` | `{query,preferences}` → places đã qua route guard + warnings |
| POST | `/api/places/enrich` | `{placeIds[],preferences}` → `{places,unavailablePlaceIds,dataStatus,warnings}` theo ngày đi |
| GET | `/api/places/{canonicalId}/operational?visitAt=ISO` | chi tiết vận hành cho ngày cần đến; không tự thêm điểm vào lịch |
| POST | `/api/routes/matrix` | `{origins[],destinations[],mode,departureAt}` → elements mapped by IDs, route status và mode |
| POST | `/api/trips/distance` | `{origin,region,travelMode}` → quãng đường và thời gian một chiều theo tuyến trực tiếp |
| POST | `/api/trips/tickets` | `{origin,destination,mode,departureDate,passengers}` → tối đa 3 chuyến, giá tham khảo và link đặt đúng chuyến khi có |
| POST | `/api/trips/preview`, `/api/itinerary/optimize` | `{placeIds[],preferences,dna?}` → Plan hoặc conflict; backend lấy lại giờ, giá và tuyến cho các ID đã chọn |
| GET | `/api/photos?ref=places/.../photos/...` | `{url}` từ Photo API; FE hiển thị attribution lấy từ Place |

Alias tương thích tài liệu gồm `/api/trips/generate`, `/api/trips/replan`, `/api/routes/estimate` và `/api/places/{provider}/{id}?visitAt=ISO`.

`replace` nhận `placeId` và `replacementPlaceId`. Điểm thay thế phải đến từ danh sách ứng viên, được giữ bắt buộc trong lịch mới và có thể bỏ khóa sau. `update_preferences` nhận `preferences` và tái sử dụng DNA của video trong phiên. Backend lấy lại dữ liệu vận hành trước khi chốt cả hai thay đổi.

Ví dụ preferences:

```json
{
  "origin": "TP.HCM",
  "region": "Vũng Tàu",
  "maxOneWayKm": 150,
  "startAt": "2026-11-23T07:00:00+07:00",
  "days": 1,
  "dayEndHour": 20,
  "travelMode": "DRIVE",
  "budgetVnd": 1500000,
  "budgetHard": false,
  "travelers": 2,
  "weights": {"vibe":50,"price":20,"reviews":15,"proximity":15},
  "wishes": "Ưu tiên biển và cà phê yên tĩnh",
  "mustVisit": [],
  "avoid": [],
  "useDemoVideo": true
}
```

`intercityMode` nhận `unspecified`, `self_drive`, `flight`, `train`, `bus` hoặc `ferry`. Chat gửi `draft.intercityMode: null` khi chưa trả lời để hỏi sau điểm đến. Bấm **Bỏ qua** lưu `unspecified` và lập lịch tại điểm đến. Bỏ trường này hoặc gửi `null` trong `Preferences` giữ cách lập lịch đường bộ của API cũ.

`travelMode` nhận `DRIVE`, `TWO_WHEELER` hoặc `WALK`. Ngày giờ dùng ISO 8601 có offset. Với `self_drive`, `startAt` là giờ khởi hành và `maxOneWayKm` là giới hạn đường bộ từ nơi xuất phát. Với `unspecified`, máy bay, tàu, xe khách hoặc phà, `startAt` là giờ bắt đầu tham quan. `travelMode` áp dụng cho các chặng tại điểm đến, `Plan.originPoint` là điểm bắt đầu lịch tham quan tại đó, và tổng khoảng cách, thời gian, chi phí chỉ tính lịch tham quan.

Giao diện tạo liên kết tra vé công khai từ cặp địa danh và phương tiện đã chọn, đồng thời hiển thị trang của hãng hoặc nền tảng phù hợp để người dùng tra bằng tay. Độ phủ tuyến, giá, giờ và tình trạng chỗ do trang đặt vé cung cấp.

Tra vé chạy theo yêu cầu khi người dùng chọn ngày khởi hành, riêng với ngày giờ bắt đầu tham quan. API nhận địa danh dạng slug, ví dụ `hanoi` và `da-nang`, cùng một trong các mode `flight`, `train`, `bus`, `ferry`. Chế độ MOCK dùng tuyến mẫu có nhãn và không trả link mua chuyến giả lập. Ở chế độ live, Baolau cung cấp lịch và giá đã thu thập trước đó. Người dùng xác nhận lại giá và chỗ trên trang đặt vé Baolau.

`dayEndHour` tính theo giờ Việt Nam và gồm chặng quay về. `budgetHard` loại điểm thiếu giá hoặc vượt phần ngân sách được xác minh. `mustVisit` tối đa 8 điểm, `avoid` tối đa 20.

## Video và URL

Chọn đúng một nguồn khi chạy live. Tệp MP4, MOV hoặc WebM có giới hạn 50 MB và 3 giờ. URL HTTPS tối đa 2048 ký tự và có thể chứa tham số chữ ký. Backend kiểm DNS công khai tại mỗi chuyển hướng, xác minh định dạng bằng FFprobe và lấy mẫu khung hình trải đều theo thời lượng. Chế độ MOCK chấp nhận cùng dạng input và trả DNA minh họa.

```powershell
# Lưu ví dụ Preferences ở trên thành prefs.json. Nguồn URL này là MP4 công khai.
curl.exe -F "preferences=<prefs.json" -F "videoUrl=https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4" http://127.0.0.1:8000/api/analyze-and-plan
curl.exe -F "video=@my-video.mp4;type=video/mp4" http://127.0.0.1:8000/api/video/analyze
curl.exe -F "useDemoVideo=true" http://127.0.0.1:8000/api/video/analyze
```

`dna.activities[]` có tối đa 24 hoạt động, gồm tên tiếng Việt, khoảng giây ước lượng, đặc trưng và mã tag, sắp theo mốc bắt đầu. `videoSource` trả `kind`, `status`, `provider` khi biết, giữ URL đầy đủ ở phía người dùng. Khi chọn Gemini, `videoSource.kind=youtube` cho YouTube công khai. Backend thử đọc thời lượng từ metadata công khai. Video dài được chia tối đa 8 đoạn liên tiếp để gửi Gemini, rồi ghép các mốc theo thời gian gốc. Nếu chỉ đọc được một số đoạn, phản hồi ghi rõ trong `dna.unknowns`. Mốc thời gian hỗ trợ tới 3 giờ, trong giới hạn dữ liệu mà model và quota cho phép.

## Điểm địa điểm và lịch

UI cho chỉnh bốn ưu tiên độc lập từ 0 đến 10, bước 0,1. API dùng các số nguyên tương ứng từ 0 đến 100 để giữ tương thích. Tối thiểu một ưu tiên phải dương. Điểm tổng bằng `100 × sum(trọng số × điểm thành phần) / sum(trọng số)`. `scoreBreakdown` chứa điểm thành phần 0–1. Dữ liệu giá hoặc review thiếu không đóng góp điểm và giao diện ghi rõ là thiếu.

`activityMatches[]` dùng chỉ số 0-based vào `dna.activities[]`. Điểm giống hoạt động là tỷ lệ tags khớp trên thang 0–10. Nếu có cả một hoạt động khớp và sở thích riêng nhận diện được, thành phần vibe dùng 80% điểm hoạt động cao nhất và 20% độ khớp sở thích. `matchedActivityIndex` của một lượt ghé biểu thị hoạt động dùng để tính độ bao phủ. G ưu tiên thêm hoạt động chưa có điểm tương ứng theo tỷ trọng vibe. Điểm xếp hạng vẫn phải qua kiểm tra tuyến, giờ ghé và các ràng buộc.

`Plan` chứa `preferences`, `dna`, `videoSource`, `candidates`, `days[].stops`, `days[].returnLeg`, `totals`, `sources`, `warnings`, `explanations`, `changes`, `dataStatus`, `feasibility`, `generatedAt` và `itineraryVersion`. Trạng thái nguồn gồm `live`, `partial`, `fixture`. Kết quả khả thi gồm `VERIFIED`, `PROVISIONAL`, `MOCK`. Giá và ETA thiếu là `null`.

Với `MAP_PROVIDER=geoapify`, mã địa điểm có tiền tố `geoapify:`. Places/Place Details đọc dữ liệu địa điểm và giờ niêm yết từ OpenStreetMap. Phương tiện `TWO_WHEELER`, `DRIVE`, `WALK` lần lượt dùng `motorcycle`, `drive`, `walk` cho cả ma trận và từng chặng. Thời gian đường đi là ước tính của Geoapify. Giá, ảnh và review thiếu được giữ trống và phản ánh trong trạng thái dữ liệu.

## Kết nối nguồn được cấp quyền

- `VISION_PROVIDER=gemini`, `GEMINI_API_KEY` và `GEMINI_MODEL` bật Gemini Generate Content API cho khung hình và YouTube công khai. OpenAI vẫn có thể chọn bằng `VISION_PROVIDER=openai`.
- `VIDEO_CONNECTOR_URL` nhận `POST {"url":"https://…","platform":"TikTok"}`, trả HTTP 200 và byte stream MP4, MOV hoặc WebM. Dùng `VIDEO_CONNECTOR_TOKEN` để gửi Bearer nếu dịch vụ yêu cầu. Instagram, Facebook và YouTube khi chọn OpenAI dùng cùng contract. Link trực tiếp đến tệp đi qua bộ tải HTTPS của backend.
- Foody cần `FOODY_ENABLED=true`, `FOODY_AUTHORIZED=true`, `FOODY_CONNECTOR_URL` và token nếu dịch vụ yêu cầu. Connector nhận `POST {"region":"Vũng Tàu","googlePlaceIds":["ChIJ…"]}`, trả `{"prices":[{"googlePlaceId":"ChIJ…","minVnd":80000,"maxVnd":150000,"sourceUrl":"https://www.foody.vn/…"}]}`. Giá theo người. Google Place ID phải khớp chính xác ứng viên nhà hàng và chỉ bổ sung khi giá Google thiếu.

## Lỗi

Lỗi có dạng `{error:{code,message,details}}`. HTTP 409 biểu thị xung đột điều kiện và có thể kèm ID/giải pháp. HTTP 413 biểu thị tệp vượt giới hạn. HTTP 422 biểu thị input chưa hợp lệ hoặc cần connector video. HTTP 502/503/504 biểu thị lỗi nguồn, thiếu cấu hình hoặc timeout. `UNRESOLVED_MUST_VISIT` và `AMBIGUOUS_PLACE` trả lựa chọn để người dùng xác nhận.
