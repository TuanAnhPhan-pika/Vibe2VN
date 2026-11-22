# API VIBE2VN

Base URL local: `http://127.0.0.1:8000`. Schema đầy đủ tại `/docs`, `/openapi.json`. Tất cả response API có `Cache-Control: no-store`.

| Method | Endpoint | Input / output |
| --- | --- | --- |
| GET | `/api/health` | service status, database=false |
| GET | `/api/providers/status` | fixture/configured_unverified/missing_key/unavailable; không gọi dịch vụ tính phí |
| POST | `/api/chat` | `{message,draft,field?,hasPlan}` → reply, draft, nextField, suggestions, readyToPlan, optional typed replanAction |
| POST | `/api/analyze-and-plan` | multipart `video` + `preferences` JSON → Plan |
| POST | `/api/replan` | whole `plan` + action refresh/set_mode/lock/unlock/remove → fresh Plan Vn+1 |
| POST | `/api/places/search` | `{query,preferences}` → places đã qua route guard + warnings |
| GET | `/api/places/{canonicalId}/operational?visitAt=ISO` | chi tiết vận hành cho ngày cần đến; không tự thêm điểm vào lịch |
| POST | `/api/routes/matrix` | `{origins[],destinations[],mode,departureAt}` → elements mapped by IDs, route status và mode |
| GET | `/api/photos?ref=places/.../photos/...` | `{url}` từ Photo API; FE hiển thị attribution lấy từ Place |

Alias tương thích tài liệu: `/api/trips/generate`, `/api/trips/replan`. Các endpoint preview/optimize/enrich riêng chưa tách; chức năng nằm trong orchestration như mục 25 cho phép.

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

`useDemoVideo` chỉ thay video khi backend đang ở chế độ demo; live luôn cần upload video hợp lệ. Mode: DRIVE/TWO_WHEELER/WALK. ISO datetimes phải có offset. Nhập video tối đa 50 MB, 180 giây; trích đủ ít nhất 6 frame, mục tiêu 8.

Plan chứa `preferences`, `dna`, `candidates`, `days[].stops`, `returnLeg`, `totals`, `sources`, `warnings`, `explanations`, `changes`, `dataStatus`, `feasibility`, `generatedAt`, `itineraryVersion`.

Lỗi có dạng `{error:{code,message,details}}`. HTTP 409 dùng cho conflict điều kiện; 422 cho input chưa hợp lệ; 502/503/504 cho nguồn dữ liệu, cấu hình hoặc timeout. `UNRESOLVED_MUST_VISIT`/`AMBIGUOUS_PLACE` trả lựa chọn/ID cần xác nhận; không tự bỏ must-visit.
