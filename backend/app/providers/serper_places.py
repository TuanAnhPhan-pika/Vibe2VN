from app.errors import PlannerError
from app.providers.http import ProviderHTTP
from app.providers.key_health import is_cooled_down, mark_cooldown, mark_healthy
from app.providers.serpapi_places import SerpApiPlaces
from app.services.intent_parser import plain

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
    goong_discover_limit = 4

    def _has_key(self, settings) -> bool:
        return bool(getattr(settings, "serper_api_keys", None) or getattr(settings, "serper_api_key", ""))

    def _discover_cache_key(self, region: str, term: str) -> tuple[str, str]:
        return (f"serper:{plain(region)}", plain(term))

    async def _post(self, url: str, body: dict) -> dict:
        keys = getattr(self.http.settings, "serper_api_keys", None) or (
            [k] if (k := getattr(self.http.settings, "serper_api_key", "")) else []
        )
        is_live = isinstance(self.http, ProviderHTTP)
        if is_live and keys and all(is_cooled_down("serper", k) for k in keys):
            self.unavailable = True
            self.warning = "Serper đang hết lượt gọi. Đang dùng các nguồn còn lại."
            return {}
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
                        json=body,
                    )
                except PlannerError as error:
                    code = error.details[0].get("upstreamStatus") if error.details else None
                    if is_live and code in (400, 401, 403, 429):
                        mark_cooldown("serper", current_key, 900.0)
                    if code in (400, 401, 403, 429) and self.key_index + 1 < len(keys):
                        self.key_index += 1
                        continue
                    if code in (400, 401, 403, 429):
                        self.unavailable = True
                    self.warning = "Serper không trả đủ giá và đánh giá. Đang dùng các nguồn còn lại."
                    return {}
                if not isinstance(data, dict) or data.get("statusCode") in (400, 401, 403, 429):
                    if is_live:
                        mark_cooldown("serper", current_key, 900.0)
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
