import asyncio
import math
import re
import weakref
from datetime import datetime, time, timedelta

from app.domain.experience import activity_kind, compositional_search_queries
from app.errors import PlannerError
from app.providers.cache import BoundedTTLCache
from app.providers.http import ProviderHTTP
from app.providers.key_health import is_cooled_down, mark_cooldown, mark_healthy, ordered_keys
from app.schemas import Location, OpenWindow, Place, Preferences, Source
from app.services.intent_parser import plain
from app.timezones import VN

API = "https://rsapi.goong.io"
ATTRIBUTION = "Goong Maps"

SEARCH_TERMS = {
    "sea": "bãi biển",
    "beach": "bãi biển",
    "cafe": "quán cà phê",
    "nature": "công viên thiên nhiên",
    "food": "quán ăn ngon",
    "restaurant": "nhà hàng",
    "seafood": "quán hải sản",
    "market": "chợ đêm",
    "shopping": "đặc sản mua sắm",
    "music": "nhạc sống acoustic",
    "stay": "khu nghỉ dưỡng",
    "quiet": "cà phê yên tĩnh",
    "explore": "điểm du lịch nổi tiếng",
}

EXCLUDED_TYPES = {
    "pharmacy", "drugstore", "gas_station", "atm", "bank", "hospital", "doctor",
    "dentist", "clinic", "school", "university", "convenience_store", "hardware_store",
    "car_repair", "car_wash", "car_dealer", "real_estate_agency", "accounting",
    "lawyer", "insurance_agency", "lodging", "hotel", "motel", "post_office",
    "travel_agency", "bus_station", "transit_station", "car_rental", "moving_company", "taxi_stand",
    "route", "street_address", "intersection", "political", "locality", "sublocality",
    "administrative_area_level_1", "administrative_area_level_2", "administrative_area_level_3",
}

EXCLUDED_NAME_TERMS = (
    "cua hang hoa", "shop hoa", "tiem hoa", "hoa tuoi", "dien hoa",
    "nha thuoc", "hieu thuoc", "phong nam duoc", "nam duoc", "dong y", "duoc pham", "phong kham", "nha khoa", "tram y te", "co so y te",
    "cay xang", "vat lieu xay dung", "sua xe", "rua xe", "cam do",
    "nha xe", "xe dua don", "dua don", "cho thue xe", "thue xe", "lu hanh", "van tai", "tour operator", "dat ve", "cong ty du lich", "banaway",
    "tap hoa", "bach hoa", "cua hang tien loi", "cong ty", "tnhh", "doanh nghiep",
    "van phong", "chi nhanh", "nha nghi", "khach san", "homestay", "villa", "resort",
    "ngan hang", "benh vien", "phong kham", "truong hoc", "ubnd", "buu dien", "so giao thong",
    "khu lien hop the thao", "san bong", "chung cu", "toa nha", "trung tam hanh chinh",
    "uy ban", "cong an", "nghia trang", "toilet", "nha ve sinh", "wc", "bai do xe", "parking",
)

GENERIC_BARE_NAMES = {
    "nha hang", "quan an", "quan ca phe", "ca phe", "cafe", "coffee", "quan nuoc", "cho",
}


def _infer_tags_and_category(name: str, types: list[str]) -> tuple[set[str], str]:
    text = plain(name)
    type_set = {str(t).lower() for t in types}
    tags: set[str] = set()

    if type_set & {"cafe", "bakery"} or re.search(r"\b(ca phe|cafe|coffee|tra sua|bakery|banh ngot)\b", text):
        tags.add("cafe")
    if type_set & {"restaurant", "food", "meal_takeaway", "meal_delivery"} or re.search(
        r"\b(quan an|nha hang|banh khot|banh mi|bun|pho|com|lau|nuong|an vat|quan oc|hai san|cha gio|hu tieu|banh canh)\b", text
    ):
        tags.update({"food", "restaurant"})
    if re.search(r"\bchợ\b", name.lower()) or "cho dem" in text or "cho hai san" in text or "market" in type_set:
        tags.update({"market", "shopping", "local"})
    elif "hai san" in text or re.search(r"\b(oc|cua|ghe|tom|muc|hau)\b", text):
        tags.update({"food", "restaurant", "seafood"})
    if "bai bien" in text or "bai tam" in text or "bai sau" in text or "bai truoc" in text or "bai dua" in text or "natural_feature" in type_set:
        tags.update({"sea", "nature", "beach"})
    if type_set & {"park", "campground"} or re.search(r"\b(cong vien|nui|thac|rung|ho may)\b", text):
        tags.update({"nature", "relax"})
    if type_set & {"tourist_attraction", "museum", "amusement_park", "zoo", "aquarium", "place_of_worship"} or re.search(
        r"\b(hai dang|tuong chua|chua|den|bao tang|khu du lich|cong vien nuoc|zipline|check in|mui nghinh phong|bach dinh)\b", text
    ):
        tags.add("explore")
    if type_set & {"shopping_mall", "store", "gift_shop"} or (
        ("restaurant" not in tags or re.search(r"\b(cua hang|sieu thi|qua)\b", text))
        and re.search(r"\b(dac san|qua luu niem|sieu thi)\b", text)
    ):
        tags.add("shopping")
    if re.search(r"\b(acoustic|nhac song|bar|pub|lounge|rooftop)\b", text):
        tags.add("music")

    category = (types[0] if types else None) or (
        "cafe" if "cafe" in tags else
        "restaurant" if "restaurant" in tags else
        "beach" if "beach" in tags else
        "tourist_attraction"
    )
    return tags, category


def _default_windows(prefs: Preferences, *, public_beach: bool = False, evening_only: bool = False) -> tuple[list[OpenWindow], str]:
    first_day = prefs.startAt.astimezone(VN).date()
    start_h = 6 if public_beach else 17 if evening_only else 7
    end_h = 18 if public_beach else 25 if evening_only else max(22, min(23, prefs.dayEndHour))
    windows = [
        OpenWindow(
            start=datetime.combine(first_day + timedelta(days=offset), time(start_h), VN),
            end=datetime.combine(first_day + timedelta(days=offset), time(0), VN) + timedelta(hours=end_h),
        )
        for offset in range(prefs.days)
    ]
    return windows, ("PUBLIC_ACCESS" if public_beach else "MISSING")


def _clean_goong_address(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = re.sub(
        r"^(?:địa điểm không tên|unnamed road|road|đường không tên)\s*,\s*",
        "",
        raw.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:road|đường không tên)\s*,\s*", "", cleaned.strip(), flags=re.IGNORECASE)
    return cleaned.strip(" ,")


def _normalize_detail(result: dict, prefs: Preferences, *, requested_id: str | None = None) -> Place | None:
    identifier = requested_id or result.get("place_id")
    name = result.get("name") or result.get("formatted_address")
    loc = (result.get("geometry") or {}).get("location") or {}
    lat, lng = loc.get("lat"), loc.get("lng")
    if not identifier or not name or lat is None or lng is None:
        return None
    types = [str(t) for t in (result.get("types") or []) if t]
    name_plain = plain(name).strip()
    region_plain = plain(prefs.region).strip()
    if requested_id is None and (
        set(t.lower() for t in types) & EXCLUDED_TYPES
        or any(term in name_plain for term in EXCLUDED_NAME_TERMS)
        or name_plain in GENERIC_BARE_NAMES
        or (region_plain and name_plain in {region_plain, f"thanh pho {region_plain}"})
    ):
        return None
    address = _clean_goong_address(result.get("formatted_address"))
    tags, category = _infer_tags_and_category(name, types)
    if requested_id is None and not tags:
        return None
    evening_only = bool(re.search(r"\b(cho (?:an |hai san )?dem|pho dem|night market|bar|pub|lounge|sky bar|beer club|club)\b", name_plain))
    if "beach" in tags:
        hours, quality = _default_windows(prefs, public_beach=True)
    elif not prefs.useDemoVideo:
        hours, quality = _default_windows(prefs, public_beach=False, evening_only=evening_only)
    else:
        hours, quality = [], "MISSING"
    now = datetime.now(VN)
    maps_url = result.get("url") or f"https://maps.goong.io/?pid={identifier}"
    return Place(
        canonicalId=f"goong:{identifier}",
        name=name,
        category=category,
        location=Location(lat=float(lat), lng=float(lng)),
        address=address,
        tags=sorted(tags),
        businessStatus="UNKNOWN",
        openingHoursQuality=quality,
        openWindows=hours,
        visitDurationMinutes=35 if "shopping" in tags else 45 if "cafe" in tags or "beach" in tags else 60,
        sources=[Source(provider="goong_places", status="live", fetchedAt=now, attribution=ATTRIBUTION, url=maps_url)],
        mapsUrl=maps_url,
        dataStatus="live",
    )


_GEOCODE_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=1800)
_AUTOCOMPLETE_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=1800)
_DETAIL_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=1800)
_LOCATION_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=1800)
_GOONG_KEY_LAST_AT: dict[str, float] = {}
_GOONG_RR_INDEX: int = 0
_GOONG_LOOP_STATE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _goong_loop_primitives(key_count: int) -> tuple[asyncio.Semaphore, dict[str, asyncio.Lock]]:
    loop = asyncio.get_running_loop()
    state = _GOONG_LOOP_STATE.get(loop)
    limit = min(2, max(1, key_count))
    if state is None:
        state = (asyncio.Semaphore(limit), {})
        _GOONG_LOOP_STATE[loop] = state
    return state


async def goong_request(http, path: str, params: dict) -> dict:
    import time
    global _GOONG_RR_INDEX
    keys = getattr(http.settings, "goong_api_keys", None) or (
        [k] if (k := getattr(http.settings, "goong_api_key", "")) else []
    )
    if not keys:
        return await http.request("GET", API + path, params={**params, "api_key": ""})
    is_live = isinstance(http, ProviderHTTP)
    if is_live and all(is_cooled_down("goong", k) for k in keys):
        raise PlannerError(
            "PROVIDER_ERROR",
            "Goong đang giới hạn lượt gọi (HTTP 429). Hãy chờ rồi thử lại hoặc kiểm tra hạn mức.",
            502,
            [{"provider": "Goong", "upstreamStatus": 429}],
        )
    if is_live:
        sem, key_locks = _goong_loop_primitives(len(keys))
    else:
        sem = getattr(http, "_goong_sem", None)
        if sem is None:
            sem = asyncio.Semaphore(2)
            try:
                setattr(http, "_goong_sem", sem)
            except AttributeError:
                pass
        key_locks = getattr(http, "_goong_key_locks", None)
        if key_locks is None:
            key_locks = {}
            try:
                setattr(http, "_goong_key_locks", key_locks)
            except AttributeError:
                pass

    last_error: PlannerError | None = None
    async with sem:
        tried: set[str] = set()
        while True:
            if is_live:
                healthy = [k for k in keys if not is_cooled_down("goong", k) and k not in tried]
                if not healthy:
                    raise last_error or PlannerError(
                        "PROVIDER_ERROR",
                        "Goong đang giới hạn lượt gọi (HTTP 429). Hãy chờ rồi thử lại hoặc kiểm tra hạn mức.",
                        502,
                        [{"provider": "Goong", "upstreamStatus": 429}],
                    )
                active_pair = healthy[:2]
                free = [
                    k for k in active_pair
                    if not key_locks.setdefault(k, asyncio.Lock()).locked()
                ]
                if free:
                    key = free[_GOONG_RR_INDEX % len(free)]
                else:
                    key = active_pair[_GOONG_RR_INDEX % len(active_pair)]
                _GOONG_RR_INDEX += 1
            else:
                untried = [k for k in keys if k not in tried]
                if not untried:
                    raise last_error or PlannerError("PROVIDER_ERROR", "Goong không phản hồi.", 502)
                key = untried[0]
            tried.add(key)
            try:
                if is_live:
                    async with key_locks.setdefault(key, asyncio.Lock()):
                        wait_key = 0.28 - (time.monotonic() - _GOONG_KEY_LAST_AT.get(key, 0.0))
                        if wait_key > 0:
                            await asyncio.sleep(wait_key)
                        _GOONG_KEY_LAST_AT[key] = time.monotonic()
                        res = await http.request(
                            "GET", API + path, retry_rate_limited=False, params={**params, "api_key": key},
                        )
                else:
                    res = await http.request(
                        "GET", API + path, retry_rate_limited=False, params={**params, "api_key": key},
                    )
                if is_live:
                    mark_healthy("goong", key)
                return res
            except PlannerError as exc:
                last_error = exc
                detail = exc.details[0] if exc.details else {}
                status = detail.get("upstreamStatus")
                rem = str(detail.get("rateLimitRemaining", "")).strip()
                if is_live and status in (401, 403, 429):
                    if status in (401, 403):
                        cooldown = 900.0
                    elif rem == "0":
                        cooldown = 3600.0
                    else:
                        cooldown = 15.0
                    mark_cooldown("goong", key, cooldown)
                if status in (401, 403, 429, 500, 502, 503):
                    continue
                raise


_EXTERNAL_PLACE_CACHE = BoundedTTLCache(maxsize=512, ttl_seconds=1800)


class GoongPlacesProvider:
    def __init__(self, http):
        self.http = http
        self.locations: dict[str, Location] = {}
        self.cached_places: dict[str, Place] = {}

    def _scope(self) -> str:
        return getattr(self.http.settings, "goong_api_key", "") or "default"

    async def get(self, path: str, params: dict) -> dict:
        return await goong_request(self.http, path, params)

    def _remember(self, place: Place) -> Place:
        if not self.http.settings.require_opening_hours and not place.openWindows and place.openingHoursQuality == "MISSING":
            place.openWindows, _ = _default_windows(
                Preferences(origin="VN", region="VN", startAt=datetime.now(VN)),
            )
        self.locations[place.canonicalId] = place.location
        self.cached_places[place.canonicalId] = place
        _LOCATION_CACHE[self._scope(), place.canonicalId] = place.location
        return place

    async def _fetch_detail(self, identifier: str) -> dict:
        cache_key = (self._scope(), identifier)
        if cached := _DETAIL_CACHE.get(cache_key):
            return cached
        payload = await self.get("/Place/Detail", {"place_id": identifier})
        if isinstance(payload, dict) and payload.get("result"):
            _DETAIL_CACHE[cache_key] = payload
        return payload

    def register_external(self, place: Place) -> None:
        self.locations[place.canonicalId] = place.location
        self.cached_places[place.canonicalId] = place
        _LOCATION_CACHE[self._scope(), place.canonicalId] = place.location
        _EXTERNAL_PLACE_CACHE[place.canonicalId] = place

    async def details(self, canonical_id: str, prefs: Preferences) -> Place | None:
        if cached := (self.cached_places.get(canonical_id) or _EXTERNAL_PLACE_CACHE.get(canonical_id)):
            self.locations[canonical_id] = cached.location
            self.cached_places[canonical_id] = cached
            return cached
        identifier = canonical_id.removeprefix("goong:")
        if identifier.startswith("gmap_"):
            return None
        payload = await self._fetch_detail(identifier)
        result = payload.get("result") or {}
        place = _normalize_detail(result, prefs, requested_id=identifier)
        if place and self.http.settings.require_opening_hours and place.openingHoursQuality == "MISSING":
            place.openWindows = []
        return self._remember(place) if place else None

    async def coordinate(self, place_id: str) -> Location | None:
        if place_id in self.locations:
            return self.locations[place_id]
        if cached_loc := _LOCATION_CACHE.get((self._scope(), place_id)):
            self.locations[place_id] = cached_loc
            return cached_loc
        identifier = place_id.removeprefix("goong:")
        if identifier.startswith("gmap_"):
            return None
        payload = await self._fetch_detail(identifier)
        loc = ((payload.get("result") or {}).get("geometry") or {}).get("location") or {}
        if loc.get("lat") is not None and loc.get("lng") is not None:
            location = Location(lat=float(loc["lat"]), lng=float(loc["lng"]))
            self.locations[place_id] = location
            _LOCATION_CACHE[self._scope(), place_id] = location
            return location
        return None

    async def _autocomplete(self, params: dict) -> dict:
        query_key = plain(str(params.get("input") or "")).strip()
        center_key = str(params.get("location") or "")
        cache_key = (self._scope(), query_key, center_key)
        if cached := _AUTOCOMPLETE_CACHE.get(cache_key):
            return cached
        payload = await self.get("/Place/AutoComplete", params)
        if isinstance(payload, dict) and "predictions" in payload:
            _AUTOCOMPLETE_CACHE[cache_key] = payload
        return payload

    async def search(self, query: str, prefs: Preferences, center: Location | None = None) -> list[Place]:
        params: dict[str, object] = {"input": query, "limit": 8}
        if center is not None:
            params["location"] = f"{center.lat},{center.lng}"
            params["radius"] = 30
        payload = await self._autocomplete(params)
        predictions = payload.get("predictions") or []
        place_ids = [
            p["place_id"]
            for p in predictions[:6]
            if p.get("place_id") and not any(term in plain(p.get("description", "")) for term in EXCLUDED_NAME_TERMS)
        ]
        if not place_ids:
            return []
        results = await asyncio.gather(*(self.details(f"goong:{pid}", prefs) for pid in place_ids), return_exceptions=True)
        return [r for r in results if isinstance(r, Place)]

    async def resolve(self, query: str, prefs: Preferences) -> list[Place]:
        cache_key = (self._scope(), plain(query).strip())
        if not (payload := _GEOCODE_CACHE.get(cache_key)):
            payload = await self.get("/Geocode", {"address": query})
            if isinstance(payload, dict) and payload.get("results"):
                _GEOCODE_CACHE[cache_key] = payload
        places: list[Place] = []
        now = datetime.now(VN)
        for item in (payload.get("results") or [])[:3]:
            pid = item.get("place_id")
            loc = (item.get("geometry") or {}).get("location") or {}
            address = _clean_goong_address(item.get("formatted_address")) or query
            if not pid or loc.get("lat") is None or loc.get("lng") is None:
                continue
            place = Place(
                canonicalId=f"goong:{pid}",
                name=address.split(",")[0].strip() or query,
                category="locality",
                location=Location(lat=float(loc["lat"]), lng=float(loc["lng"])),
                address=address,
                tags=["explore"],
                businessStatus="UNKNOWN",
                openingHoursQuality="MISSING",
                openWindows=[],
                sources=[Source(provider="goong_places", status="live", fetchedAt=now, attribution=ATTRIBUTION)],
                dataStatus="live",
            )
            places.append(self._remember(place))
        if places:
            return places
        fallback = await self.search(query, prefs)
        if not fallback:
            raise PlannerError("PLACE_NOT_FOUND", f"Không tìm thấy địa điểm: {query}.")
        return fallback

    async def discover(self, tags: list[str], prefs: Preferences, dna=None, destination: Location | None = None) -> list[list[Place] | Exception]:
        from app.services.place_pool import activity_phrases

        if destination is None:
            destination = (await self.resolve(prefs.region, prefs))[0].location
        region_plain = plain(prefs.region)

        queries: list[str] = []
        wishes_plain = plain(prefs.wishes)
        diet_norm = {plain(d) for d in (prefs.dietaryConstraints or []) if d}
        skip_all_meals = "skip_all_meals" in diet_norm or "bo an" in wishes_plain or "khong an" in wishes_plain
        vegetarian = any(k in item for item in diet_norm for k in ("vegetarian", "vegan", "an chay", "chay"))
        for comp in compositional_search_queries(dna, limit=4):
            q = f"{comp} {prefs.region}"
            if q not in queries:
                queries.append(q)
        if not skip_all_meals:
            meal_queries = (
                (
                    f"nhà hàng chay {prefs.region}",
                    f"quán ăn chay {prefs.region}",
                    f"cơm chay {prefs.region}",
                )
                if vegetarian
                else (
                    f"phở bún {prefs.region}",
                    f"quán ăn sáng {prefs.region}",
                    f"nhà hàng {prefs.region}",
                    f"quán ăn {prefs.region}",
                )
            )
            for meal_q in meal_queries:
                if meal_q not in queries:
                    queries.append(meal_q)
        explicit_nightlife = any(
            kw in wishes_plain for kw in ("dem", "khuya", "bar", "pub", "lounge", "nhac song", "cho dem", "rooftop")
        )
        if explicit_nightlife:
            for night_q in (f"chợ đêm {prefs.region}", f"acoustic bar lounge {prefs.region}", f"ăn đêm {prefs.region}"):
                if night_q not in queries:
                    queries.append(night_q)
        elif prefs.dayEndHour >= 22:
            night_q = f"chợ đêm {prefs.region}"
            if night_q not in queries:
                queries.append(night_q)
        for tag in tags:
            if tag in SEARCH_TERMS:
                q = f"{SEARCH_TERMS[tag]} {prefs.region}"
                if q not in queries:
                    queries.append(q)
            if len(queries) >= 10:
                break
        for phrase in activity_phrases(dna, limit=2):
            q = f"{phrase} {prefs.region}"
            if q not in queries:
                queries.append(q)
        if len(queries) < 3:
            for fallback in (f"quán ăn ngon {prefs.region}", f"quán cà phê {prefs.region}", f"điểm du lịch {prefs.region}"):
                if fallback not in queries:
                    queries.append(fallback)
        queries = queries[:10]

        async def autocomplete(q: str):
            return await self._autocomplete({
                "input": q,
                "location": f"{destination.lat},{destination.lng}",
                "radius": 30,
                "limit": 10,
            })

        ac_results = await asyncio.gather(*(autocomplete(q) for q in queries), return_exceptions=True)
        seen_ids: set[str] = set()
        per_query: list[list[str]] = []
        errors: list[Exception] = []
        for res in ac_results:
            if isinstance(res, Exception):
                errors.append(res)
                continue
            bucket: list[str] = []
            for pred in res.get("predictions") or []:
                pid = pred.get("place_id")
                if not pid or pid in seen_ids:
                    continue
                desc = plain(pred.get("description") or "")
                main_text = plain(((pred.get("structured_formatting") or {}).get("main_text") or "")).strip()
                compound = pred.get("compound") or {}
                province = plain(compound.get("province") or "")
                district = plain(compound.get("district") or "")
                if region_plain:
                    if province or district:
                        if region_plain not in province and region_plain not in district:
                            continue
                    elif region_plain not in desc:
                        continue
                if (
                    main_text in GENERIC_BARE_NAMES
                    or (region_plain and main_text in {region_plain, f"thanh pho {region_plain}"})
                    or any(term in desc for term in EXCLUDED_NAME_TERMS)
                ):
                    continue
                seen_ids.add(pid)
                bucket.append(pid)
            if bucket:
                per_query.append(bucket)

        max_candidates = min(30, max(22, prefs.days * 12))
        candidate_ids: list[str] = []
        max_len = max((len(b) for b in per_query), default=0)
        for idx in range(max_len):
            for bucket in per_query:
                if idx < len(bucket):
                    candidate_ids.append(bucket[idx])
                    if len(candidate_ids) >= max_candidates:
                        break
            if len(candidate_ids) >= max_candidates:
                break

        if not candidate_ids:
            return errors or [[]]

        detail_results = await asyncio.gather(*(self.details(f"goong:{pid}", prefs) for pid in candidate_ids), return_exceptions=True)
        places: list[Place] = []
        for item in detail_results:
            if isinstance(item, Place):
                if math.hypot(item.location.lat - destination.lat, item.location.lng - destination.lng) <= 0.25:
                    places.append(item)
            elif isinstance(item, Exception):
                errors.append(item)
        return [places, *errors] if places else (errors or [[]])
