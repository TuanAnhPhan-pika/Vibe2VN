import asyncio
import re

from app.config import Settings
from app.domain.experience import activity_kind, compositional_search_queries
from app.domain.geo_filter import require_maps, validate_place_id
from app.errors import PlannerError
from app.providers.foody import FoodyProvider
from app.providers.place_evidence import PlaceEvidence
from app.providers.serpapi_places import SerpApiPlaces
from app.schemas import Place
from app.services.intent_parser import plain


SEARCH_TERMS = {
    "sea": "bãi biển", "cafe": "quán cà phê", "nature": "điểm tham quan thiên nhiên",
    "food": "quán ăn địa phương", "music": "địa điểm nhạc sống", "stay": "điểm nghỉ dưỡng",
    "quiet": "công viên yên tĩnh", "explore": "điểm tham quan",
    "seafood": "nhà hàng hải sản", "market": "chợ địa phương", "shopping": "siêu thị và cửa hàng đặc sản",
    "beach": "bãi biển", "restaurant": "quán ăn địa phương",
}


def experience_tags(dna, soft_tags):
    activity_tags = [tag for activity in dna.activities for tag in activity.tags]
    kinds = [kind for activity in dna.activities if (kind := activity_kind(activity))]
    return list(dict.fromkeys([*soft_tags, *kinds, *activity_tags, *dna.activityTags, *dna.aestheticTags]))


GENERIC_ACTIVITY_PREFIX = re.compile(
    r"^(?:thưởng thức|thuong thuc|trải nghiệm|trai nghiem|khám phá|kham pha|tham quan|đi dạo|di dao|"
    r"check[\s-]?in|uống|uong|ăn|an|đi|di|ghé|ghe|mua|chơi|choi|đánh|danh|lái|lai|tắm|tam|ngắm|ngam|"
    r"chụp|chup|làm|lam|thuê|thue)\s+",
    re.IGNORECASE,
)
GENERIC_ACTIVITY_SUFFIX = re.compile(
    r"\s+(?:tại|tai|ở|o|trên|tren|cùng|cung|với|voi|về lại|ve lai|ra đảo|ra dao|bên bờ|ben bo|ngắm|ngam|"
    r"buổi sáng|buoi sang|buổi trưa|buoi trua|buổi chiều|buoi chieu|buổi tối|buoi toi|ban đêm|ban dem|"
    r"đêm muộn|dem muon|giải trí|giai tri|thư giãn|thu gian)\b.*$",
    re.IGNORECASE,
)
GENERIC_ACTIVITY_PHRASES = {
    "hai san", "ca phe", "cafe", "tam bien", "di dao", "mua sam",
    "an uong", "mon an", "bua trua", "bua toi", "bua sang", "bua chinh",
    "an nhe", "do uong", "quan an", "nha hang", "khach san", "resort",
    "dac san", "dac san dia phuong",
}


def archetype_queries(dna, *, limit: int = 4) -> list[str]:
    return compositional_search_queries(dna, limit=limit)


def activity_phrases(dna, *, limit: int = 4) -> list[str]:
    if dna is None or not getattr(dna, "activities", None):
        return []
    phrases: list[str] = []
    seen_norm: set[str] = set()
    for activity in dna.activities:
        if activity_kind(activity) == "transit":
            continue
        cleaned = " ".join((activity.name or "").strip().split())
        # Strip up to two leading generic verbs while preserving Vietnamese diacritics
        for _ in range(2):
            next_cleaned = GENERIC_ACTIVITY_PREFIX.sub("", cleaned).strip(" ,.-")
            if next_cleaned == cleaned:
                break
            cleaned = next_cleaned
        cleaned = GENERIC_ACTIVITY_SUFFIX.sub("", cleaned).strip(" ,.-")
        words = cleaned.split()
        if 5 <= len(words) <= 6:
            cleaned = " ".join(words[:4])
            words = cleaned.split()
        norm = plain(cleaned)
        if 1 <= len(words) <= 4 and len(norm) >= 3 and norm not in GENERIC_ACTIVITY_PHRASES and norm not in seen_norm:
            phrases.append(cleaned)
            seen_norm.add(norm)
        if len(phrases) >= limit:
            break
    return phrases


def experience_queries(tags, region, dna=None, *, dietary_constraints=None):
    diet_norm = {plain(d) for d in (dietary_constraints or []) if d}
    skip_all_meals = "skip_all_meals" in diet_norm
    vegetarian = any(k in item for item in diet_norm for k in ("vegetarian", "vegan", "an chay", "chay"))
    terms = archetype_queries(dna, limit=4)
    for phrase in activity_phrases(dna, limit=2):
        if phrase not in terms:
            terms.append(phrase)
    for tag in tags:
        if tag in SEARCH_TERMS and SEARCH_TERMS[tag] not in terms:
            terms.append(SEARCH_TERMS[tag])
        if len(terms) >= 5:
            break
    if len(terms) < 2:
        fallback_food = "quán ăn chay ngon" if vegetarian else "quán ăn địa phương"
        terms.extend(term for term in ("điểm tham quan", fallback_food) if term not in terms)
    terms = terms[:5]
    if not skip_all_meals:
        meal_terms = (
            ("quán ăn chay cơm chay", "nhà hàng chay ngon")
            if vegetarian
            else ("quán ăn sáng phở bún bánh mì", "quán ăn nhà hàng ngon")
        )
        for meal_term in meal_terms:
            if meal_term not in terms:
                terms.append(meal_term)
    return [f"{term} {region}" for term in terms[:7]]


def _norm_accent(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _has_diacritics(value: str) -> bool:
    return _norm_accent(value) != plain(value).strip()


def _strip_beach_prefix(norm_value: str) -> str:
    return re.sub(r"^(?:bai tam|bai bien|bai|bien)\s+", "bien ", norm_value).strip()


def _exact_place_name_match(candidate_name: str, requested_name: str, region: str = "") -> bool:
    req = _norm_accent(requested_name)
    cand = _norm_accent(candidate_name)
    req_with_region = _norm_accent(f"{requested_name} {region}") if region else ""
    if _strip_beach_prefix(plain(cand)) == _strip_beach_prefix(plain(req)) and plain(req).startswith(("bien ", "bai ")):
        return True
    if _has_diacritics(requested_name):
        # Respect Vietnamese diacritics so "Phố cổ Hà Nội" never silently matches "Phở Cổ Hà Nội".
        if cand == req or (req_with_region and cand == req_with_region):
            return True
        # Also allow unaccented candidate names (e.g. "Pho Co Ha Noi") if candidate itself has no diacritics.
        if not _has_diacritics(candidate_name):
            return plain(cand) == plain(req) or (bool(req_with_region) and plain(cand) == plain(req_with_region))
        return False
    return plain(cand) == plain(req) or (bool(req_with_region) and plain(cand) == plain(req_with_region))


def _pick_same_cluster_match(matches):
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        lats = [p.location.lat for p in matches]
        lngs = [p.location.lng for p in matches]
        if max(lats) - min(lats) <= 0.05 and max(lngs) - min(lngs) <= 0.05:
            return max(
                matches,
                key=lambda p: (bool(p.openWindows), p.rating is not None, p.ratingCount or 0, ":gmap_" in p.canonicalId),
            )
    return None


def resolve_locked(names, candidates, *, region: str = ""):
    locked = set()
    for name in names:
        matches = [
            p for p in candidates
            if p.canonicalId == name or _exact_place_name_match(p.name, name, region=region)
        ]
        picked = _pick_same_cluster_match(matches)
        if picked is None:
            raise PlannerError("UNRESOLVED_MUST_VISIT", f"Cần xác nhận chính xác điểm bắt buộc “{name}”. Chọn ID từ danh sách địa điểm, không tự suy đoán.", details=[{"name": name, "choices": [{"id": p.canonicalId, "name": p.name, "address": p.address} for p in candidates if plain(name) in plain(p.name)]}])
        locked.add(picked.canonicalId)
    return locked


class PlaceDataPool:
    """D. Collect and normalize request-scoped place data through provider adapters."""

    def __init__(self, settings: Settings, places, demo, foody: FoodyProvider, evidence: PlaceEvidence, serpapi: SerpApiPlaces):
        self.settings = settings
        self.places = places
        self.demo = demo
        self.foody = foody
        self.evidence = evidence
        self.serpapi = serpapi
        self.foody_warning: str | None = None

    @property
    def evidence_warnings(self):
        return [
            warning
            for warning in (
                self.foody_warning,
                self.serpapi.warning,
                getattr(self.serpapi, "overflow_warning", None),
            )
            if warning
        ]

    async def search(self, query, prefs, location):
        if self.settings.demo_provider:
            return await self.demo.search(prefs)
        serp_rows = await self.serpapi.search_named(query, prefs, location) if hasattr(self.serpapi, "search_named") else []
        for p in serp_rows:
            if hasattr(self.places, "register_external"):
                self.places.register_external(p)
        goong_rows = await self.places.search(f"{query} {prefs.region}", prefs, location)
        merged: dict[str, Place] = {}
        for p in [*serp_rows, *goong_rows]:
            merged.setdefault(p.canonicalId, p)
        return list(merged.values())

    async def operational_place(self, place_id, prefs):
        if self.settings.demo_provider:
            places = await self.demo.search(prefs)
            place = next((p for p in places if p.canonicalId == place_id), None)
            if place is None:
                raise PlannerError("PLACE_NOT_FOUND", "Không có địa điểm trong bộ mẫu.", 404)
            return place
        require_maps(self.settings)
        validate_place_id(place_id, self.settings)
        place = await self.places.details(place_id, prefs)
        if place is None:
            raise PlannerError("PLACE_NOT_FOUND", "Không lấy được dữ liệu vận hành cho địa điểm.", 404)
        return place

    async def photo(self, ref):
        if self.settings.demo_provider or self.settings.map_provider != "google" or not self.settings.google_maps_api_key:
            raise PlannerError("PHOTO_UNAVAILABLE", "Không có ảnh live trong chế độ hiện tại.", 404)
        return (await self.places.photo(ref)).get("photoUri")

    async def enrich(self, place_ids, prefs):
        places, missing = await self.details(place_ids, prefs)
        await self.add_evidence(places, prefs)
        return places, missing

    async def details(self, place_ids, prefs):
        if not place_ids:
            return [], []
        if self.settings.demo_provider:
            pool = {place.canonicalId: place for place in await self.demo.search(prefs)}
            return [pool[pid] for pid in place_ids if pid in pool], [pid for pid in place_ids if pid not in pool]
        require_maps(self.settings)
        for pid in place_ids:
            validate_place_id(pid, self.settings)
        results = await asyncio.gather(*(self.places.details(pid, prefs) for pid in place_ids), return_exceptions=True)
        if all(isinstance(result, PlannerError) for result in results):
            raise results[0]
        places = [result for result in results if result and not isinstance(result, Exception)]
        return places, [
            pid for pid, result in zip(place_ids, results) if result is None or isinstance(result, Exception)
        ]

    async def add_evidence(self, places, prefs, *, locked=frozenset()):
        if not places or self.settings.demo_provider:
            return
        if self.settings.map_provider == "goong" and not self.settings.goong_use_serp_enrich:
            return
        self.foody_warning = await self.foody.enrich_prices(places, prefs.region)
        matched = await self.serpapi.search(places, prefs.region, locked=locked, prefs=prefs)
        eligible = [place for place in places if place.businessStatus != "CLOSED_PERMANENTLY"]
        await self.evidence.enrich(eligible, prefs.region, prefs=prefs)
        await self.serpapi.reviews(matched)

    async def discover(self, prefs, dna, intent, origin, *, destination=None):
        if self.settings.demo_provider:
            return await self.demo.search(prefs), []
        # Geographic search bias is discovery only. The road guard below is authoritative.
        tags = experience_tags(dna, intent.soft_tags)
        search_center = destination or origin.location
        if self.settings.map_provider == "geoapify":
            geo_task = self.places.discover(tags, prefs, dna=dna)
            if self.settings.serp_configured:
                results, serp_places = await asyncio.gather(
                    geo_task, self.serpapi.discover(dna, tags, prefs, search_center),
                )
            else:
                results, serp_places = await geo_task, []
        elif self.settings.map_provider == "goong":
            goong_task = self.places.discover(tags, prefs, dna=dna, destination=search_center)
            if self.settings.serp_configured and self.settings.goong_use_serp_enrich:
                results, serp_places = await asyncio.gather(
                    goong_task, self.serpapi.discover(dna, tags, prefs, search_center),
                )
            else:
                results, serp_places = await goong_task, []
        else:
            queries = experience_queries(tags, prefs.region, dna=dna, dietary_constraints=prefs.dietaryConstraints)
            results = await asyncio.gather(*(self.places.search(q, prefs, search_center) for q in queries), return_exceptions=True)
            serp_places = []
        warnings, by_id = [], {}
        for result in results:
            if isinstance(result, Exception):
                warnings.append("Một truy vấn Places lỗi; đang dùng phần ứng viên còn lại.")
            else:
                for place in result:
                    if place.canonicalId != origin.place_id:
                        by_id[place.canonicalId] = place
        for place in serp_places:
            if place.canonicalId != origin.place_id:
                if hasattr(self.places, "register_external"):
                    self.places.register_external(place)
                else:
                    if hasattr(self.places, "locations"):
                        self.places.locations[place.canonicalId] = place.location
                    if hasattr(self.places, "cached_places"):
                        self.places.cached_places[place.canonicalId] = place
                by_id[place.canonicalId] = place

        deduped = {}
        for place in by_id.values():
            dedup_key = (plain(place.name).strip(), round(place.location.lat, 3), round(place.location.lng, 3))
            existing = deduped.get(dedup_key)
            if existing is None or (bool(place.openWindows), place.rating is not None, ":gmap_" in place.canonicalId) > (bool(existing.openWindows), existing.rating is not None, ":gmap_" in existing.canonicalId):
                deduped[dedup_key] = place
        by_id = {place.canonicalId: place for place in deduped.values()}
        # Resolve hard names only through the provider, before filtering; ambiguous names conflict.
        for name in intent.must_visit:
            if name.startswith("viator:") and self.settings.map_provider == "geoapify":
                continue  # Resolved from the verified package for this video group.
            if name.startswith(("google:", "geoapify:", "goong:", "serpapi:")):
                if not name.startswith("serpapi:"):
                    validate_place_id(name, self.settings)
                place = await self.places.details(name, prefs)
                if place:
                    by_id[place.canonicalId] = place
            elif not any(_exact_place_name_match(p.name, name, region=prefs.region) for p in by_id.values()):
                serp_choices = await self.serpapi.search_named(name, prefs, search_center) if hasattr(self.serpapi, "search_named") else []
                for p in serp_choices:
                    if hasattr(self.places, "register_external"):
                        self.places.register_external(p)
                if self.settings.demo_provider or self.settings.map_provider not in ("goong", "geoapify"):
                    goong_choices = await self.places.resolve(name + " " + prefs.region, prefs)
                else:
                    goong_choices = await self.places.search(name + " " + prefs.region, prefs, search_center)
                    if not goong_choices and not serp_choices:
                        goong_choices = await self.places.resolve(name + " " + prefs.region, prefs)
                combined_map: dict[tuple[str, float, float], Place] = {}
                for p in [*serp_choices, *goong_choices]:
                    dedup_key = (plain(p.name).strip(), round(p.location.lat, 2), round(p.location.lng, 2))
                    existing = combined_map.get(dedup_key)
                    if existing is None or (bool(p.openWindows), p.rating is not None, ":gmap_" in p.canonicalId) > (
                        bool(existing.openWindows), existing.rating is not None, ":gmap_" in existing.canonicalId
                    ):
                        combined_map[dedup_key] = p
                choices = list(combined_map.values())
                if search_center is not None and choices:
                    near = [
                        p for p in choices
                        if abs(p.location.lat - search_center.lat) <= 1.2 and abs(p.location.lng - search_center.lng) <= 1.2
                    ]
                    if near:
                        choices = near
                exact = [p for p in choices if _exact_place_name_match(p.name, name, region=prefs.region)]
                picked = _pick_same_cluster_match(exact)
                if picked is None:
                    req_acc = _norm_accent(name)
                    ordered_choices = sorted(
                        choices,
                        key=lambda p: (
                            0 if req_acc in _norm_accent(p.name) else 1,
                            0 if plain(name) in plain(p.name) else 1,
                        ),
                    )
                    raise PlannerError("AMBIGUOUS_PLACE", f"Tên “{name}” chưa đủ rõ; hãy chọn đúng địa điểm.", details=[{
                        "name": name,
                        "choices": [{"id": p.canonicalId, "name": p.name, "address": p.address} for p in ordered_choices],
                    }])
                by_id[picked.canonicalId] = picked
        if not by_id:
            provider_error = next((result for result in results if isinstance(result, PlannerError)), None)
            if provider_error and all(isinstance(result, Exception) for result in results):
                raise provider_error
            raise PlannerError("NO_PLACES", "Chưa lấy được địa điểm phù hợp. Hãy thử khu vực khác hoặc kiểm tra nguồn.", 503)
        return list(by_id.values()), warnings

    async def top_up_discover(
        self, prefs, existing_ids: set[str], search_center, *, need_food: bool = False, need_explore: bool = False, need_breakfast: bool = False,
    ) -> list[Place]:
        if self.settings.demo_provider or not self.settings.serp_configured or not hasattr(self.serpapi, "search_named"):
            return []
        dietary_set = {plain(d) for d in (prefs.dietaryConstraints or [])}
        avoid_set = {plain(a) for a in (prefs.avoid or [])}
        skip_all_meals = "skip_all_meals" in dietary_set
        skip_breakfast = "skip_breakfast" in dietary_set
        vegetarian = any(k in item for item in dietary_set for k in ("vegetarian", "vegan", "an chay", "chay"))
        no_seafood = "no_seafood" in dietary_set or any("hai san" in x for x in (*dietary_set, *avoid_set))
        queries: list[str] = []
        if need_breakfast and not skip_all_meals and not skip_breakfast:
            queries.append("quán ăn sáng chay" if vegetarian else "bún phở bánh mì ăn sáng")
        if need_food and not skip_all_meals:
            if vegetarian:
                queries.extend(["nhà hàng chay ngon", "quán ăn chay cơm chay"])
            else:
                queries.append("nhà hàng ăn tối ngon" if no_seafood else "quán ăn đặc sản ngon")
        if need_explore:
            queries.append("điểm tham quan đẹp")
        if not queries:
            return []
        batches = await asyncio.gather(
            *(self.serpapi.search_named(q, prefs, search_center) for q in queries[:3]),
            return_exceptions=True,
        )
        added: dict[str, Place] = {}
        for batch in batches:
            if isinstance(batch, Exception):
                continue
            for place in batch:
                if place.canonicalId in existing_ids or place.canonicalId in added:
                    continue
                if hasattr(self.places, "register_external"):
                    self.places.register_external(place)
                added[place.canonicalId] = place
        return list(added.values())
