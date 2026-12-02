from datetime import timezone, timedelta
import re

from app.errors import PlannerError
from app.providers.http import ProviderHTTP
from app.providers.key_health import is_cooled_down, mark_cooldown, mark_healthy
from app.providers.serpapi_places import SerpApiPlaces
from app.schemas import Preferences
from app.services.intent_parser import plain, strip_negated_clauses

MAPS_API = "https://google.serper.dev/maps"
REVIEWS_API = "https://google.serper.dev/reviews"
ATTRIBUTION = "Google Maps qua Serper"
RATING_SOURCE = "serper_maps_rating"
REVIEW_SOURCE = "serper_maps_reviews"
STATUS_SOURCE = "serper_maps_status"
HOURS_SOURCE = "serper_maps_hours"
PHOTO_SOURCE = "serper_maps_photos"
PLACES_SOURCE = "serper_maps_places"
PRICE_SOURCE = "serper_maps_price"

WISH_ACTIVITY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(?:cocktail|lounge|pub|beer\s*club|bar\s*chill|di\s*bar|quan\s*bar|bar|dem\s*muon|chill\s*dem)\b", "cocktail bar pub lounge chill"),
    (r"\b(?:san\s*may)\b", "đồi săn mây"),
    (r"\b(?:bida|billiards?|bi[\s-]?a)\b", "quán bida billiards"),
    (r"\b(?:karaoke)\b", "quán karaoke"),
    (r"\b(?:pickleball)\b", "sân pickleball"),
    (r"\b(?:cau\s*long|badminton)\b", "sân cầu lông"),
    (r"\b(?:spa|massage|onsen|tam\s*bun|suoi\s*khoang)\b", "spa massage thư giãn"),
    (r"\b(?:workshop|lam\s*gom|ve\s*tranh|thu\s*cong)\b", "workshop làm gốm thủ công"),
    (r"\b(?:board\s*game|escape\s*room)\b", "quán board game"),
    (r"\b(?:cam\s*trai|glamping|camping)\b", "khu cắm trại glamping"),
    (r"\b(?:cau\s*ca|cau\s*muc)\b", "dịch vụ câu cá câu mực"),
    (r"\b(?:nong\s*trai|farm|vuon\s*thu|hai\s*dau)\b", "nông trại tham quan check in"),
    (r"\b(?:vuon\s*hoa|cong\s*vien\s*hoa)\b", "vườn hoa tham quan"),
    (r"\b(?:cong\s*vien|thao\s*cam\s*vien)\b", "công viên tham quan"),
    (r"\b(?:leo\s*nui|trekking|hiking)\b", "địa điểm leo núi trekking"),
    (r"\bzipline\b", "zipline"),
    (r"\b(?:go[\s-]?kart|kart|dua xe)\b", "đua xe go kart"),
    (r"\b(?:cano|ca no|moto nuoc|jet[\s-]?ski)\b", "cano mô tô nước"),
    (r"\b(?:patin|truot patin|roller)\b", "sân trượt patin"),
    (r"\b(?:du luon|paragliding)\b", "dù lượn"),
    (r"\b(?:dua ngua|cuoi ngua)\b", "cưỡi ngựa đua ngựa"),
    (r"\b(?:cheo sup|kayak|sup)\b", "chèo SUP kayak"),
    (r"\b(?:lan bien|lan san ho|snorkeling|diving)\b", "lặn biển san hô"),
    (r"\b(?:truot thac|canyoning|vuot thac)\b", "trượt thác"),
    (r"\b(?:cong vien nuoc|water park)\b", "công viên nước"),
    (r"\b(?:cap treo|cable car)\b", "cáp treo"),
    (r"\b(?:cam giac manh|khu vui choi|cong vien giai tri|theme park)\b", "khu vui chơi giải trí"),
    (r"\b(?:ban cung|bowling)\b", "khu vui chơi thể thao"),
)

_FOOD_TOKENS = ("nha hang", "quan an", "hai san", "dac san", "an uong", "am thuc", "an toi", "an trua")
_BREAKFAST_TOKENS = (
    "an sang", "pho", "bun", "chao", "xoi", "banh mi", "banh cuon",
    "banh can", "hu tieu", "mi quang", "diem tam", "dimsum", "dim sum",
)
_VN_TZ = timezone(timedelta(hours=7))
_CAFE_TOKENS = ("ca phe", "cafe", "coffee", "tra sua", "bakery", "hoang hon")
_EXPLORE_TOKENS = (
    "bien", "tham quan", "du lich", "cong vien", "thien nhien", "hai dang", "khu vui choi",
    "zipline", "kart", "cano", "patin", "du luon", "ngua", "cap treo", "lan bien", "kayak", "sup",
    "nong trai", "farm", "vuon hoa", "leo nui", "trekking", "san may", "cam trai", "glamping",
)
_NIGHT_TOKENS = ("cho dem", "pho di bo", "bar", "pub", "lounge", "cocktail", "acoustic", "buoi toi", "ban dem", "an toi")


def _normalize_place_row(item: dict) -> dict:
    row: dict = {
        "place_id": item.get("placeId"),
        "data_id": item.get("fid"),
        "title": item.get("title"),
        "address": item.get("address"),
        "rating": item.get("rating"),
        "reviews": item.get("ratingCount"),
        "type": item.get("type"),
        "types": item.get("types"),
        "website": item.get("website"),
        "thumbnail": item.get("thumbnailUrl"),
        "operating_hours": item.get("openingHours"),
        "price": item.get("priceLevel") or item.get("price"),
        "description": item.get("description"),
        "open_state": item.get("openState"),
    }
    if item.get("latitude") is not None and item.get("longitude") is not None:
        row["gps_coordinates"] = {
            "latitude": item["latitude"],
            "longitude": item["longitude"],
        }
    return row


def _normalize_review_row(item: dict) -> dict:
    snippet = item.get("snippet")
    translated = item.get("translatedSnippet")
    row: dict = {
        "review_id": item.get("id") or item.get("review_id"),
        "iso_date": item.get("isoDate") or item.get("iso_date"),
        "snippet": snippet,
        "extracted_snippet": {
            "translated": translated,
            "original": snippet,
        },
        "user": item.get("user"),
        "link": item.get("link"),
    }
    if isinstance(item.get("details"), dict):
        row["details"] = item["details"]
    return row


def _is_credit_or_quota_400(message: str | None) -> bool:
    if not message:
        return False
    lowered = str(message).lower()
    return any(tok in lowered for tok in ("credit", "quota", "limit", "unauthorized", "invalid api key"))


class SerperPlaces(SerpApiPlaces):
    """Serper.dev adapter (Google Maps + Reviews, 1 cover thumbnail per place)."""

    attribution = ATTRIBUTION
    rating_source = RATING_SOURCE
    review_source = REVIEW_SOURCE
    status_source = STATUS_SOURCE
    hours_source = HOURS_SOURCE
    photo_source = PHOTO_SOURCE
    places_source = PLACES_SOURCE
    price_source = PRICE_SOURCE
    supports_photo_album = False
    goong_discover_limit = 5
    per_query_limit = 10
    review_limit = 3

    def _has_key(self, settings) -> bool:
        return bool(getattr(settings, "serper_api_keys", None) or getattr(settings, "serper_api_key", ""))

    def _discover_cache_key(self, region: str, term: str) -> tuple[str, str]:
        return (f"serper:{plain(region)}", plain(term))

    def _build_discover_queries(self, dna, tags: list[str], prefs: Preferences, query_limit: int) -> list[str]:
        from app.services.place_pool import SEARCH_TERMS, activity_phrases, archetype_queries

        self.overflow_warning: str | None = None
        wishes_norm = plain(prefs.wishes or "")
        wishes_positive = strip_negated_clauses(wishes_norm)
        dietary_set = {plain(d) for d in (prefs.dietaryConstraints or [])}
        avoid_set = {plain(a) for a in (prefs.avoid or [])}
        no_seafood = "no_seafood" in dietary_set or any("hai san" in x for x in (*dietary_set, *avoid_set))
        skip_all_meals = "skip_all_meals" in dietary_set
        skip_breakfast = "skip_breakfast" in dietary_set
        vegetarian = any(k in item for item in dietary_set for k in ("vegetarian", "vegan", "an chay", "chay"))
        sessions = set(prefs.activeSessions or ["morning", "afternoon", "evening"])
        start_at = prefs.startAt.astimezone(_VN_TZ) if prefs.startAt.tzinfo else prefs.startAt
        wants_breakfast = (
            not skip_all_meals
            and not skip_breakfast
            and "morning" in sessions
            and (prefs.days >= 2 or start_at.hour < 10)
        )
        wants_evening = prefs.dayEndHour >= 20 and "evening" in sessions
        cafe_hopping_mode = any(k in wishes_positive for k in ("cafe hopping", "ca phe hopping", "quan cafe lien tiep"))
        extra_queries = 0 if prefs.days <= 2 else (1 if prefs.days == 3 else (2 if prefs.days <= 5 else 3))
        base_limit = (5 if wants_evening else 4) + extra_queries
        max_ceiling = 7 + extra_queries
        tag_set = set(tags)
        wants_cafe = "cafe" in tag_set or any(k in wishes_positive for k in ("ca phe", "cafe", "coffee", "hoang hon"))

        queries: list[str] = []

        def matches_tokens(term: str, tokens: tuple[str, ...]) -> bool:
            norm = plain(term)
            return any(tok in norm for tok in tokens)

        def has_bucket(tokens: tuple[str, ...]) -> bool:
            return any(matches_tokens(q, tokens) for q in queries)

        def main_food_count() -> int:
            return sum(
                1 for q in queries
                if matches_tokens(q, _FOOD_TOKENS)
                and not matches_tokens(q, _BREAKFAST_TOKENS)
                and not matches_tokens(q, _NIGHT_TOKENS)
            )

        max_food_queries = 2 if prefs.days >= 4 else 1

        def add(term: str | None, *, allow_dup_cafe: bool = False) -> bool:
            if not term:
                return False
            cleaned = term.strip()
            if not cleaned:
                return False
            norm = plain(cleaned)
            if any(plain(q) == norm for q in queries):
                return False
            if not allow_dup_cafe and not cafe_hopping_mode and matches_tokens(cleaned, _CAFE_TOKENS) and has_bucket(_CAFE_TOKENS):
                return False
            queries.append(cleaned)
            return True

        # Priority 1: Explicit activity wishes (bar chill, bida, zipline, farm, leo núi, săn mây, ...)
        matched_wishes: list[str] = []
        seen_wish_norm: set[str] = set()
        for pattern, term in WISH_ACTIVITY_PATTERNS:
            if re.search(pattern, wishes_positive):
                norm_t = plain(term)
                if norm_t not in seen_wish_norm:
                    matched_wishes.append(term)
                    seen_wish_norm.add(norm_t)

        # Calculate reserved core slots (Food is mandatory unless skip_all_meals)
        wishes_cover_explore = any(matches_tokens(w, _EXPLORE_TOKENS) for w in matched_wishes)
        wishes_cover_night = any(matches_tokens(w, _NIGHT_TOKENS) for w in matched_wishes)
        wishes_cover_cafe = any(matches_tokens(w, _CAFE_TOKENS) for w in matched_wishes)
        wishes_cover_breakfast = any(matches_tokens(w, _BREAKFAST_TOKENS) for w in matched_wishes)
        reserved_core = (
            (0 if skip_all_meals else 1)  # food (mandatory unless skipped)
            + (1 if (wants_breakfast and not wishes_cover_breakfast) else 0)
            + (0 if wishes_cover_explore else 1)
            + (1 if (wants_evening and not wishes_cover_night) else 0)
            + (1 if (wants_cafe and not wishes_cover_cafe) else 0)
        )
        max_wish_slots = max(2, min(4 + extra_queries, max_ceiling - reserved_core))
        if len(matched_wishes) > max_wish_slots:
            self.overflow_warning = (
                f"Bạn yêu cầu khá nhiều hoạt động đặc thù ({len(matched_wishes)} nhóm) nên không thể xếp hết trong {prefs.days} ngày. "
                "Hệ thống đã ưu tiên các hoạt động chính trước — bạn có thể giảm bớt hoạt động hoặc tăng số ngày nếu muốn đi trọn vẹn hơn."
            )

        selected_wishes = matched_wishes[:max_wish_slots]
        for term in selected_wishes:
            add(term)

        effective_limit = min(max_ceiling, max(base_limit, len(queries) + reserved_core))
        if query_limit and query_limit < base_limit:
            effective_limit = min(effective_limit, max(query_limit + extra_queries, len(queries) + reserved_core))

        # Priority 2: Specific activities extracted from chat/video ExperienceDNA (if slots allow before core)
        dna_pre_cap = min(max(2, len(selected_wishes) + 1), max(0, effective_limit - reserved_core))
        for phrase in activity_phrases(dna, limit=4):
            if len(queries) >= dna_pre_cap:
                break
            add(phrase)
        for query in archetype_queries(dna, limit=2):
            if len(queries) >= dna_pre_cap:
                break
            if plain(query) == "khong khi dem":
                continue
            add(query)

        # Priority 3: Balanced core buckets (Food guaranteed unless skip_all_meals, plus Breakfast, Explore, Cafe, Night)
        if not skip_all_meals and len(queries) < effective_limit and not has_bucket(_FOOD_TOKENS):
            if vegetarian:
                add("nhà hàng quán ăn chay ngon")
            elif not no_seafood and ("seafood" in tag_set or "hai san" in wishes_positive):
                add("nhà hàng hải sản ngon")
            else:
                add("quán ăn đặc sản ngon")

        if wants_breakfast and len(queries) < effective_limit and not has_bucket(_BREAKFAST_TOKENS):
            add("quán ăn sáng chay ngon" if vegetarian else "quán ăn sáng đặc sản ngon")

        if len(queries) < effective_limit and not has_bucket(_EXPLORE_TOKENS):
            if ({"sea", "beach"} & tag_set) or "bien" in wishes_positive:
                add("bãi biển đẹp")
            else:
                add("điểm du lịch tham quan nổi tiếng")

        if len(queries) < effective_limit and wants_cafe and not has_bucket(_CAFE_TOKENS):
            add("quán cà phê ngắm hoàng hôn" if "hoang hon" in wishes_positive else "quán cà phê view đẹp")

        if wants_evening and len(queries) < effective_limit and not has_bucket(_NIGHT_TOKENS):
            add("chợ đêm phố đi bộ ăn tối")
        elif wants_evening and len(queries) < effective_limit and not any("cho dem" in plain(q) for q in queries):
            # If user asked for bar chill, also add night market when evening slots allow
            add("chợ đêm phố đi bộ")

        # Priority 4: Fill any remaining slot from uncovered DNA activities, sightseeing/food tags (no duplicate cafe!)
        if wants_breakfast and prefs.days >= 4 and len(queries) < effective_limit:
            bf_count = sum(
                1 for q in queries
                if matches_tokens(q, _BREAKFAST_TOKENS) and not matches_tokens(q, _NIGHT_TOKENS)
            )
            if bf_count < 2:
                add("bánh mì chay xôi chay ăn sáng" if vegetarian else "điểm tâm bánh mì bánh cuốn ngon")
        for phrase in activity_phrases(dna, limit=6):
            if len(queries) >= effective_limit:
                break
            add(phrase)
        for tag in tags:
            if len(queries) >= effective_limit:
                break
            if no_seafood and tag == "seafood":
                continue
            term = SEARCH_TERMS.get(tag)
            if not term:
                continue
            if matches_tokens(term, _FOOD_TOKENS) and (skip_all_meals or main_food_count() >= max_food_queries):
                continue
            add(term)
        fallback_food = "quán chay buffet chay ngon" if vegetarian else "quán ăn ngon địa phương"
        for fallback in ("điểm du lịch nổi tiếng", "địa điểm tham quan thiên nhiên", fallback_food, "quán ăn ngon"):
            if len(queries) >= effective_limit:
                break
            if matches_tokens(fallback, _FOOD_TOKENS) and (skip_all_meals or main_food_count() >= max_food_queries):
                continue
            add(fallback)
        return queries[:effective_limit]

    async def _post(self, url: str, body: dict) -> dict:
        keys = getattr(self.http.settings, "serper_api_keys", None) or (
            [k] if (k := getattr(self.http.settings, "serper_api_key", "")) else []
        )
        is_live = isinstance(self.http, ProviderHTTP)
        if is_live and keys and all(is_cooled_down("serper", k) for k in keys):
            self.unavailable = True
            self.warning = "Serper đang hết lượt gọi. Đang dùng các nguồn còn lại."
            return {}
        req_body = body
        retried_no_ll = False
        async with self.semaphore:
            while not self.unavailable and self.key_index < len(keys):
                current_key = keys[self.key_index]
                if is_live and is_cooled_down("serper", current_key):
                    self.key_index += 1
                    continue
                try:
                    data = await self.http.request(
                        "POST",
                        url,
                        timeout=6,
                        retry_rate_limited=False,
                        headers={"X-API-KEY": current_key, "Content-Type": "application/json"},
                        json=req_body,
                    )
                except PlannerError as error:
                    detail = error.details[0] if error.details else {}
                    code = detail.get("upstreamStatus")
                    err_msg = detail.get("upstreamMessage")
                    if code == 400 and not _is_credit_or_quota_400(err_msg):
                        if not retried_no_ll and url == MAPS_API and "ll" in req_body:
                            retried_no_ll = True
                            req_body = {k: v for k, v in req_body.items() if k != "ll"}
                            continue
                        return {}
                    is_exhausted_400 = code == 400 and _is_credit_or_quota_400(err_msg)
                    if is_live and (code in (401, 403, 429) or is_exhausted_400):
                        mark_cooldown("serper", current_key, 3600.0 if is_exhausted_400 else 900.0)
                    if (code in (401, 403, 429) or is_exhausted_400) and self.key_index + 1 < len(keys):
                        self.key_index += 1
                        continue
                    if code in (401, 403, 429) or is_exhausted_400:
                        self.unavailable = True
                    self.warning = "Serper không trả đủ giá và đánh giá. Đang dùng các nguồn còn lại."
                    return {}
                status_code = data.get("statusCode") if isinstance(data, dict) else None
                data_msg = data.get("message") if isinstance(data, dict) else None
                if status_code == 400 and not _is_credit_or_quota_400(data_msg):
                    if not retried_no_ll and url == MAPS_API and "ll" in req_body:
                        retried_no_ll = True
                        req_body = {k: v for k, v in req_body.items() if k != "ll"}
                        continue
                    return {}
                is_exhausted_data_400 = status_code == 400 and _is_credit_or_quota_400(data_msg)
                if not isinstance(data, dict) or status_code in (401, 403, 429) or is_exhausted_data_400:
                    if is_live:
                        mark_cooldown("serper", current_key, 3600.0 if is_exhausted_data_400 else 900.0)
                    if self.key_index + 1 < len(keys):
                        self.key_index += 1
                        continue
                    self.unavailable = True
                    self.warning = "Serper không trả đủ giá và đánh giá. Đang dùng các nguồn còn lại."
                    return {}
                if is_live:
                    mark_healthy("serper", current_key)
                return data
            return {}

    async def request(self, **params):
        engine = params.get("engine")
        if engine == "google_maps":
            body: dict = {"q": params.get("q", ""), "gl": "vn", "hl": "vi"}
            if ll := params.get("ll"):
                body["ll"] = ll
            data = await self._post(MAPS_API, body)
            places = data.get("places")
            if not isinstance(places, list):
                return {}
            return {
                "local_results": [
                    _normalize_place_row(item)
                    for item in places
                    if isinstance(item, dict)
                ]
            }
        if engine == "google_maps_reviews":
            place_id = params.get("place_id")
            if not place_id:
                return {}
            body = {"placeId": place_id, "gl": "vn", "hl": "vi", "sortBy": "newest"}
            data = await self._post(REVIEWS_API, body)
            reviews = data.get("reviews")
            if not isinstance(reviews, list):
                return {}
            return {
                "reviews": [
                    _normalize_review_row(item)
                    for item in reviews
                    if isinstance(item, dict)
                ]
            }
        return {}
