import asyncio
from datetime import datetime
from app.config import Settings
from app.domain.geo_filter import filter_by_road
from app.services.intent_parser import parse_wishes, plain
from app.domain.matcher import rank
from app.domain.planner import schedule
from app.errors import PlannerError
from app.providers.demo import DemoProvider, demo_dna
from app.providers.foody import FoodyProvider
from app.providers.google_places import GooglePlacesProvider, VN
from app.providers.google_routes import GoogleRoutesProvider
from app.providers.http import ProviderHTTP
from app.schemas import Plan, Source
from app.services.ai_vision import analyze_frames
from app.services.video_frames import extract_frames


def resolve_locked(names, candidates):
    locked = set()
    for name in names:
        matches = [p for p in candidates if p.canonicalId == name or plain(p.name) == plain(name)]
        if len(matches) != 1:
            raise PlannerError("UNRESOLVED_MUST_VISIT", f"Cần xác nhận chính xác điểm bắt buộc “{name}”. Chọn ID từ danh sách địa điểm, không tự suy đoán.", details=[{"name": name, "choices": [{"id": p.canonicalId, "name": p.name, "address": p.address} for p in candidates if plain(name) in plain(p.name)]}])
        locked.add(matches[0].canonicalId)
    return locked


class Pipeline:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.http = ProviderHTTP(settings)
        self.places = GooglePlacesProvider(self.http)
        self.demo = DemoProvider()
        self.routes = self.demo if settings.demo_provider else GoogleRoutesProvider(self.http)

    async def close(self):
        await self.http.close()

    async def discover(self, prefs, dna, must_names):
        if self.settings.demo_provider:
            return self.demo.origin_id, await self.demo.search(prefs), []
        if not self.settings.google_maps_api_key:
            raise PlannerError("GOOGLE_NOT_CONFIGURED", "Chưa cấu hình GOOGLE_MAPS_API_KEY. Có thể bật DEMO_PROVIDER=1 để dùng dữ liệu mẫu có nhãn.", 503)
        origins = await self.places.resolve(prefs.origin + ", Việt Nam", prefs)
        origin = origins[0]
        # Geographic search bias is discovery only. The road guard below is authoritative.
        queries = [f"cảnh đẹp thiên nhiên {prefs.region}", f"quán cà phê {prefs.region}", f"ẩm thực địa phương {prefs.region}"]
        if "sea" in dna.activityTags:
            queries[0] = f"bãi biển {prefs.region}"
        results = await asyncio.gather(*(self.places.search(q, prefs, origin.location) for q in queries), return_exceptions=True)
        warnings, by_id = [], {}
        for result in results:
            if isinstance(result, Exception):
                warnings.append("Một truy vấn Places lỗi; đang dùng phần ứng viên còn lại.")
            else:
                for place in result:
                    by_id[place.canonicalId] = place
        # Resolve hard names only through the provider, before filtering; ambiguous names conflict.
        for name in must_names:
            if name.startswith("google:"):
                place = await self.places.details(name, prefs)
                if place:
                    by_id[place.canonicalId] = place
            elif not any(plain(p.name) == plain(name) for p in by_id.values()):
                choices = await self.places.resolve(name + " " + prefs.region, prefs)
                exact = [p for p in choices if plain(p.name) == plain(name)]
                if len(exact) != 1:
                    raise PlannerError("AMBIGUOUS_PLACE", f"Tên “{name}” chưa đủ rõ; hãy chọn đúng địa điểm.", details=[{"id": p.canonicalId, "name": p.name, "address": p.address} for p in choices])
                by_id[exact[0].canonicalId] = exact[0]
        if not by_id:
            raise PlannerError("NO_PLACES", "Chưa lấy được địa điểm từ Google. Hãy thử lại hoặc kiểm tra quota.", 503)
        return origin.canonicalId, list(by_id.values()), warnings

    async def generate(self, prefs, upload=None, dna=None, version=1, changes=None):
        if dna is None:
            if self.settings.demo_provider:
                if not prefs.useDemoVideo and upload is None:
                    raise PlannerError("VIDEO_REQUIRED", "Gửi video hoặc chọn trải nghiệm mẫu.", 422)
                dna = demo_dna()
            else:
                if upload is None:
                    raise PlannerError("VIDEO_REQUIRED", "Cần gửi video để phân tích trải nghiệm thật.", 422)
                dna = await analyze_frames(await extract_frames(upload, self.settings), self.http)
        soft_tags, must_names, avoid_names = parse_wishes(prefs)
        origin, pool, warnings = await self.discover(prefs, dna, must_names)
        locked = resolve_locked(must_names, pool)
        blocked = [p for p in pool if p.canonicalId in avoid_names or any(plain(n) in plain(p.name) for n in avoid_names if n)]
        if locked & {p.canonicalId for p in blocked}:
            raise PlannerError("CONTRADICTORY_CONSTRAINTS", "Một địa điểm vừa bắt buộc vừa nằm trong danh sách tránh. Hãy sửa điều kiện.")
        pool = [p for p in pool if p not in blocked]
        initial_matrix = await self.routes.matrix([origin], [p.canonicalId for p in pool], prefs.travelMode, prefs.startAt)
        pool, geo_warnings = filter_by_road(pool, origin, initial_matrix, prefs, locked)
        warnings.extend(geo_warnings)
        ranked = rank(pool, dna, prefs, soft_tags)
        selected = [p for p in ranked if p.canonicalId in locked] + [p for p in ranked if p.canonicalId not in locked][:self.settings.top_n - len(locked)]
        if not self.settings.demo_provider:
            selected, errors = await self.places.hydrate(selected, prefs)
            if errors:
                warnings.append(f"Không lấy được chi tiết {len(errors)} địa điểm; đã loại khỏi lịch.")
            if locked - {p.canonicalId for p in selected}:
                raise PlannerError("MUST_VISIT_DETAILS_UNAVAILABLE", "Chưa xác minh được chi tiết điểm bắt buộc. Hãy thử lại; điểm này chưa bị xóa khỏi yêu cầu.")
            selected, more_warnings = filter_by_road(selected, origin, initial_matrix, prefs, locked)
            warnings.extend(more_warnings)
            selected = rank(selected, dna, prefs, soft_tags)
        if not selected:
            raise PlannerError("NO_ALLOWED_PLACES", "Không có địa điểm đáp ứng quãng đường đường bộ và điều kiện hoạt động.")
        ids = [origin] + [p.canonicalId for p in selected]
        matrix = await self.routes.matrix(ids, ids, prefs.travelMode, prefs.startAt)
        days, totals, planning_warnings, explanations = await schedule(selected, prefs, locked, origin, self.routes, matrix)
        warnings += planning_warnings
        if not self.settings.demo_provider:
            warnings.append(FoodyProvider(self.settings).status()["message"])
            warnings.append("Phân tích mong muốn đang dùng rules: điểm bắt buộc/điểm tránh nên nhập riêng hoặc tách bằng dấu chấm phẩy.")
        else:
            warnings.insert(0, "MOCK: địa điểm, quãng đường, giờ và DNA đều giả lập để kiểm thử; chưa phân tích video thật.")
        now = datetime.now(VN)
        status = "fixture" if self.settings.demo_provider else ("partial" if any("lỗi" in w or "chi tiết" in w for w in warnings) else "live")
        source_map = {s.provider: s for p in selected for s in p.sources}
        source_map["routing"] = Source(provider="fixture" if self.settings.demo_provider else "google_routes", fetchedAt=now, status="fixture" if self.settings.demo_provider else "live", attribution="Tuyến đường giả lập" if self.settings.demo_provider else "Google Maps")
        provisional = any(s.place.openingHoursQuality != "CURRENT_NEXT_7_DAYS" for d in days for s in d.stops)
        return Plan(itineraryVersion=version, preferences=prefs, dna=dna, candidates=selected, days=days, totals=totals, warnings=list(dict.fromkeys(warnings)), explanations=explanations or ["Ưu tiên điểm bắt buộc, sau đó cân bằng độ khớp trải nghiệm, thời gian di chuyển và giờ mở cửa. Mỗi ngày có tuyến về điểm xuất phát."], changes=changes or [], sources=list(source_map.values()), dataStatus=status, generatedAt=now, feasibility="MOCK" if self.settings.demo_provider else "PROVISIONAL" if provisional else "VERIFIED")
