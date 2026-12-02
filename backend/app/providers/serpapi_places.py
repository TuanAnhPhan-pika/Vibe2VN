import asyncio
import math
import re
from collections import Counter
from datetime import datetime, time, timedelta
from urllib.parse import urlencode, urlsplit

from app.domain.experience import NON_TOURIST_NAMES, venue_kind
from app.errors import PlannerError
from app.providers.cache import BoundedTTLCache
from app.providers.http import ProviderHTTP
from app.providers.key_health import is_cooled_down, mark_cooldown, mark_healthy
from app.providers.place_evidence import apply_rating, number, website, words
from app.schemas import Location, OpenWindow, Photo, Place, Preferences, Price, ReportedSpend, Source
from app.services.intent_parser import plain
from app.timezones import VN

API = "https://serpapi.com/search.json"
ATTRIBUTION = "Google Maps qua SerpApi"
RATING_SOURCE = "serpapi_maps_rating"
REVIEW_SOURCE = "serpapi_maps_reviews"
STATUS_SOURCE = "serpapi_maps_status"
HOURS_SOURCE = "serpapi_maps_hours"
PHOTO_SOURCE = "serpapi_maps_photos"
SEARCH_LIMIT = 6
REVIEW_LIMIT = 4
REVIEW_PAGE_SIZE = 10
REVIEW_MAX_AGE = timedelta(days=365)
_DISCOVER_CACHE = BoundedTTLCache(maxsize=256, ttl_seconds=1800)

WEEKDAY_MAP = {
    "monday": 0, "thu_hai": 0, "thu hai": 0,
    "tuesday": 1, "thu_ba": 1, "thu ba": 1,
    "wednesday": 2, "thu_tu": 2, "thu tu": 2,
    "thursday": 3, "thu_nam": 3, "thu nam": 3,
    "friday": 4, "thu_sau": 4, "thu sau": 4,
    "saturday": 5, "thu_bay": 5, "thu bay": 5,
    "sunday": 6, "chu_nhat": 6, "chu nhat": 6,
}
CLOCK_TOKEN = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|sa|ch)?\s*$", re.IGNORECASE)


def _parse_clock(token: str) -> tuple[int, int] | None:
    match = CLOCK_TOKEN.fullmatch(token.strip())
    if not match:
        return None
    hour = int(match[1])
    minute = int(match[2] or 0)
    meridiem = (match[3] or "").lower()
    if minute > 59 or hour > 24:
        return None
    if meridiem in ("am", "sa"):
        if hour == 12:
            hour = 0
        elif hour > 12:
            return None
    elif meridiem in ("pm", "ch"):
        if hour < 12:
            hour += 12
        elif hour > 12:
            return None
    return hour, minute


def _hours_fallback_windows(row: dict, prefs: Preferences) -> list[OpenWindow]:
    hours_text = row.get("hours")
    if not isinstance(hours_text, str) or not hours_text.strip():
        return []
    norm = plain(hours_text)
    if any(w in norm for w in ("dong cua vinh vien", "tam dong cua", "permanently closed", "temporarily closed")):
        return []
    first_day = prefs.startAt.astimezone(VN).date()
    if any(w in norm for w in ("ca ngay", "24 gio", "24 hours")):
        span = ((0, 0), (24, 0))
    elif m_close := re.search(r"(?:dong cua vao|closes?)\s*(\d{1,2}[:\d]*\s*(?:am|pm|sa|ch)?)", norm):
        cl = _parse_clock(m_close[1])
        if not cl or cl == (0, 0):
            return []
        span = ((8, 0), cl)
    elif m_open := re.search(r"(?:mo cua luc|opens?)\s*(\d{1,2}[:\d]*\s*(?:am|pm|sa|ch)?)", norm):
        op = _parse_clock(m_open[1])
        if not op:
            return []
        span = (op, (21, 30))
    else:
        return []
    (oh, om), (ch, cm) = span
    windows = []
    for offset in range(-1, prefs.days + 1):
        day = first_day + timedelta(days=offset)
        op = datetime.combine(day, time(oh, om), VN)
        extra = 1 if (ch == 24 or (ch, cm) <= (oh, om)) else 0
        cl = datetime.combine(day + timedelta(days=extra), time(0 if ch == 24 else ch, cm), VN)
        windows.append(OpenWindow(start=op, end=cl))
    return windows


def serpapi_opening_windows(row: dict, prefs: Preferences) -> list[OpenWindow]:
    operating = row.get("operating_hours")
    if not isinstance(operating, dict) or not operating:
        return _hours_fallback_windows(row, prefs)
    by_day: dict[int, list[tuple[tuple[int, int], tuple[int, int]]]] = {}
    for key, value in operating.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        weekday = WEEKDAY_MAP.get(plain(key).strip().replace("-", "_"))
        if weekday is None:
            continue
        norm = plain(value).strip()
        if not norm or any(w in norm for w in ("closed", "dong cua")):
            continue
        if any(w in norm for w in ("24 hours", "ca ngay", "24 gio", "24/24")):
            by_day[weekday] = [((0, 0), (24, 0))]
            continue
        slots = []
        for part in norm.split(","):
            bounds = re.split(r"\s*[-–—]\s*", part.strip())
            if len(bounds) != 2:
                continue
            start_hm = _parse_clock(bounds[0])
            end_hm = _parse_clock(bounds[1])
            if start_hm and end_hm:
                slots.append((start_hm, end_hm))
        if slots:
            by_day[weekday] = slots
    if not by_day:
        return _hours_fallback_windows(row, prefs)
    first_day = prefs.startAt.astimezone(VN).date()
    windows = []
    for offset in range(-1, prefs.days + 1):
        day = first_day + timedelta(days=offset)
        for (oh, om), (ch, cm) in by_day.get(day.weekday(), []):
            if oh == 24:
                continue
            op = datetime.combine(day, time(oh, om), VN)
            extra_day = 1 if (ch == 24 or (ch, cm) <= (oh, om)) else 0
            cl = datetime.combine(day + timedelta(days=extra_day), time(0 if ch == 24 else ch, cm), VN)
            windows.append(OpenWindow(start=op, end=cl))
    return windows

HOUSE = re.compile(r"^(?:so\s+)?(\d+[a-z]?(?:/\d+[a-z]?)*)[ .-]+(.+)$")
HOUSE_ONLY = re.compile(r"^(?:so\s+)?\d{1,4}[a-z]?(?:/\d+[a-z]?)*$")
STREET_NUMBER = re.compile(r"(\d+)[a-z]?")
PHOTO_HOUSE_TOLERANCE = 4
STREET_PREFIX = re.compile(r"^(?:duong|d\.)\s+")
NAME_PREFIX = re.compile(r"^(?:(?:nha hang|quan an|quan)\s+)")
AMOUNT = r"(?:\d{1,3}(?:[., ]\d{3})+|\d{1,9})(?:\s*[nk])?"
SPEND = re.compile(rf"(?:(tren|duoi|den)\s+)?({AMOUNT})(?:\s*[-–—]\s*({AMOUNT}))?\s*(?:₫|d|vnd)")
PRICE_LEVEL = re.compile(r"[$]{1,4}")


def street_parts(address):
    segments = address.split(",")
    for index, segment in enumerate(segments[:3]):
        item = STREET_PREFIX.sub("", plain(segment).strip())
        if HOUSE_ONLY.fullmatch(item) and index + 1 < len(segments):
            item += " " + plain(segments[index + 1]).strip()
        if match := HOUSE.fullmatch(item):
            street = street_name(match[2])
            if street:
                house = "/".join(re.sub(r"^0+(?=\d)", "", part) for part in match[1].split("/"))
                return house, street
    return None


def street_name(value):
    return words(STREET_PREFIX.sub("", plain(value))).removesuffix(" street")


def nearby_street_address(address, candidate):
    if not address or not candidate or address[1] != candidate[1]:
        return False
    left = STREET_NUMBER.fullmatch(address[0])
    right = STREET_NUMBER.fullmatch(candidate[0])
    return bool(left and right and abs(int(left[1]) - int(right[1])) <= PHOTO_HOUSE_TOLERANCE)


def same_branch(place, row, region="", *, photo_alias=False):
    title = row.get("title")
    if not isinstance(title, str):
        return False
    head, _, suffix = title.rpartition(",")
    locality = words(region)
    if locality and words(suffix) in {locality, f"{locality} vn", f"{locality} viet nam"} and head:
        title = head
    name, candidate = words(place.name), words(title)
    if not name or not candidate:
        return False
    addr = street_parts(place.streetAddress) or street_parts(place.address)
    address = row.get("address")
    match_addr = street_parts(address) if isinstance(address, str) else None
    has_exact_address = addr is not None and addr == match_addr
    nearby_address = photo_alias and not has_exact_address and nearby_street_address(addr, match_addr)
    has_address_match = has_exact_address or nearby_address
    if addr and match_addr and not has_address_match:
        return False
    partial_name = False
    if name != candidate:
        same_name = has_address_match and (sorted(name.split()) == sorted(candidate.split()) or
                                          NAME_PREFIX.sub("", name) == NAME_PREFIX.sub("", candidate))
        if photo_alias and has_address_match and not same_name:
            primary_words = set(NAME_PREFIX.sub("", words(place.name.split("(", 1)[0])).split())
            candidate_words = set(NAME_PREFIX.sub("", words(title.split("(", 1)[0])).split())
            shared = len(primary_words & candidate_words)
            partial_name = shared >= 2 and shared * 2 >= min(len(primary_words), len(candidate_words))
        if not same_name and not partial_name:
            return False
    coords = row.get("gps_coordinates")
    if not isinstance(coords, dict):
        return False
    lat, lng = number(coords.get("latitude")), number(coords.get("longitude"))
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return False
    north_m = (lat - place.location.lat) * 111_320
    east_m = (lng - place.location.lng) * 111_320 * math.cos(math.radians(place.location.lat))
    # Large markets can have an unnumbered entrance on the same street as the listing.
    market_entrance = (addr is None and match_addr is not None and name == candidate and
                       venue_kind(place) == "market" and street_name(place.streetAddress) == match_addr[1])
    limit_m = 150 if market_entrance else 120 if has_exact_address else 35
    if nearby_address:
        limit_m = 60
    elif partial_name:
        limit_m = 80
    if photo_alias and name == candidate and venue_kind(place) == "beach" and not has_address_match:
        limit_m = 120
    return math.hypot(north_m, east_m) <= limit_m


def match_place(place, payload, region="", *, photo_alias=False):
    local = payload.get("local_results")
    rows = [payload.get("place_results"), *(local[:8] if isinstance(local, list) else [])]
    matches = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(pid := row.get("place_id"), str):
            if re.fullmatch(r"[A-Za-z0-9_-]{1,256}", pid) and same_branch(place, row, region, photo_alias=photo_alias):
                matches.setdefault(pid, row)
    if photo_alias and len(matches) > 1:
        exact_matches = [row for row in matches.values() if same_branch(place, row, region)]
        return exact_matches[0] if len(exact_matches) == 1 else None
    return next(iter(matches.values())) if len(matches) == 1 else None


def amount_vnd(text, abbreviated):
    value = int(re.sub(r"\D", "", text))
    return value * 1_000 if abbreviated or text.endswith(("k", "n")) else value


def review_amount(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    label = SPEND.fullmatch(" ".join(plain(value).split()))
    if not label or (label[1] and label[3]):
        return None
    abbreviated = bool(label[3] and label[3].endswith(("n", "k")) and label[2].isdigit())
    lo = amount_vnd(label[2], abbreviated)
    hi = amount_vnd(label[3], False) if label[3] else lo
    if not 0 < lo <= hi <= 100_000_000:
        return None
    if label[1] == "tren":
        return lo, None
    return (1 if label[1] else lo), hi


def recent_spend(reviews, now, *, source: str = REVIEW_SOURCE):
    amounts = []
    for review in reviews:
        try:
            date = datetime.fromisoformat(review.get("iso_date") or "")
        except (ValueError, TypeError):
            continue
        if date.tzinfo is None or not now - REVIEW_MAX_AGE <= date <= now:
            continue
        for field in ("details", "translated_details"):
            details = review.get(field)
            if isinstance(details, dict):
                amount = review_amount(details.get("giá_mỗi_người") or details.get("price_per_person"))
                if amount is not None:
                    amounts.append(amount)
                    break
    if not amounts:
        return None
    (lo, hi), count = Counter(amounts).most_common(1)[0]
    if hi is None or count < 3 or count * 5 < len(amounts) * 3:
        return None
    return ReportedSpend(
        minVnd=lo, maxVnd=hi, confidence="reference", source=source, fetchedAt=now,
        matchedReviewCount=count, pricedReviewCount=len(amounts),
    )


def maps_link(place, google_id):
    return "https://www.google.com/maps/search/?" + urlencode({
        "api": 1, "query": place.name, "query_place_id": google_id,
    })


def google_photo_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if (url.scheme == "https" and re.fullmatch(r"lh[0-9]+\.googleusercontent\.com", url.netloc)
            and url.path.startswith(("/p/", "/gps-cs-s/", "/gps-cs/", "/grass-cs/", "/gps-proxy/"))):
        return value
    return None


def review_link(value):
    if isinstance(value, str) and len(value) <= 2048:
        parts = urlsplit(value)
        if parts.scheme == "https" and parts.netloc == "www.google.com" and parts.path.startswith("/maps/reviews/"):
            return value
    return None


def review_highlights(reviews):
    highlights = []
    for review in reviews:
        user, snippet = review.get("user"), review.get("extracted_snippet")
        author = user.get("name") if isinstance(user, dict) else None
        text = (snippet.get("translated") or snippet.get("original")) if isinstance(snippet, dict) else None
        text = text or review.get("snippet")
        try:
            url = review_link(review.get("link"))
        except ValueError:
            url = None
        if author and isinstance(author, str) and text and isinstance(text, str) and url:
            highlights.append({"author": author[:150], "text": text[:600], "sourceUrl": url})
            if len(highlights) == 3:
                break
    return highlights


NON_TOURIST_TYPES = (
    "hotel", "motel", "lodging", "guesthouse", "hostel", "convenience store", "grocery",
    "pharmacy", "drugstore", "florist", "flower", "gas station", "atm", "bank",
    "hardware", "real estate", "clinic", "hospital", "school", "office",
    "khach san", "nha nghi", "cua hang tien loi", "tap hoa", "nha thuoc", "cua hang hoa",
)


def _serpapi_row_to_place(
    row: dict, prefs: Preferences, default_tags: tuple[str, ...] = (), *,
    require_opening_hours: bool = True, prefix: str = "geoapify",
    attribution: str = ATTRIBUTION, places_source: str = "serpapi_maps_places",
    price_source: str = "serpapi_maps_price",
) -> Place | None:
    pid = row.get("place_id")
    title = row.get("title")
    coords = row.get("gps_coordinates")
    if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", pid) or not isinstance(title, str) or not isinstance(coords, dict):
        return None
    lat, lng = number(coords.get("latitude")), number(coords.get("longitude"))
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    if words(row.get("open_state")) in {"permanently closed", "da dong cua vinh vien", "dong cua vinh vien"}:
        return None
    rating_val = number(row.get("rating"))
    reviews_val = number(row.get("reviews")) or 0
    if rating_val is not None and rating_val < 3.8 and reviews_val >= 15:
        return None
    types = [t for t in ([row.get("type"), *(row.get("types") or [])]) if isinstance(t, str)]
    type_blob = plain(" ".join(types))
    title_norm = plain(title)
    if any(term in title_norm for term in NON_TOURIST_NAMES) or any(term in type_blob for term in NON_TOURIST_TYPES):
        return None
    tags = set(default_tags)
    category = "tourism.attraction"
    if any(k in type_blob for k in ("seafood", "hai san")) or re.search(r"\b(hai san|oc|cua|ghe|tom|muc)\b", title_norm):
        tags.update({"food", "restaurant", "seafood"})
        category = "catering.restaurant.seafood"
    elif any(k in type_blob for k in ("cafe", "coffee", "tea", "bakery", "dessert", "ice cream", "ca phe", "tra sua", "banh")):
        tags.update({"cafe", "slow", "aesthetic"})
        category = "catering.cafe"
    elif any(k in type_blob for k in ("restaurant", "food", "eatery", "bistro", "noodle", "nha hang", "quan an", "com", "pho", "bun", "lau", "nuong")):
        tags.update({"food", "restaurant", "local"})
        category = "catering.restaurant"
    elif any(k in type_blob for k in ("beach", "bai bien")):
        tags.update({"sea", "nature", "beach", "relax"})
        category = "beach"
    elif any(k in type_blob for k in ("market", "cho")):
        tags.update({"market", "shopping", "local"})
        category = "commercial.marketplace"
    elif any(k in type_blob for k in ("shopping", "mall", "souvenir", "gift", "qua luu niem")):
        tags.update({"shopping"})
        category = "commercial.gift_and_souvenir"
    elif any(k in type_blob for k in ("park", "garden", "cong vien", "spa")):
        tags.update({"nature", "relax"})
        category = "leisure.park"
    elif any(k in type_blob for k in ("temple", "pagoda", "shrine", "museum", "park", "theme park", "amusement", "tourist", "attraction", "chua", "den", "khu du lich")) or re.search(r"\b(ho may|khu du lich|cong vien|hai dang|doi con heo|mui nghinh phong|chua|tuong|phat dai|tinh xa|mieu|go ?kart)\b", title_norm):
        tags.update({"explore"})
        category = "tourism.attraction"
        if re.search(r"\b(ho may|cong vien|tro choi|go ?kart|cam giac manh|mao hiem|amusement|theme park)\b", f"{title_norm} {type_blob}"):
            tags.add("nature")
        if re.search(r"\b(hai dang|doi con heo|mui nghinh phong|hoang hon|sunset|view bien)\b", f"{title_norm} {type_blob}"):
            tags.update({"aesthetic", "relax"})

    windows = serpapi_opening_windows(row, prefs)
    opening_quality = "REGULAR_ONLY" if windows else "MISSING"
    hours_fetched = datetime.now(VN) if windows else None
    if not windows and not require_opening_hours:
        first_day = prefs.startAt.astimezone(VN).date()
        windows = [
            OpenWindow(
                start=datetime.combine(first_day + timedelta(days=offset), time(7), VN),
                end=datetime.combine(first_day + timedelta(days=offset), time(22), VN),
            )
            for offset in range(prefs.days)
        ]
    now = datetime.now(VN)
    maps_url = maps_link(type("P", (), {"name": title})(), pid)
    photos = []
    if cover := google_photo_url(row.get("thumbnail")):
        photos = [Photo(ref=f"google-maps:{pid}:cover", thumbnailUrl=cover, sourceUrl=maps_url)]
    level = row.get("price")
    parsed_price = review_amount(level) if isinstance(level, str) else None
    price = (
        Price(minVnd=parsed_price[0], maxVnd=parsed_price[1], unit="person",
              confidence="reference", source=price_source, fetchedAt=now)
        if parsed_price and parsed_price[1] is not None else Price()
    )
    official = website(row.get("website"))
    place = Place(
        canonicalId=f"{prefix}:gmap_{pid}",
        name=title,
        category=category,
        location=Location(lat=lat, lng=lng),
        address=row.get("address") or "",
        tags=sorted(tags),
        businessStatus="OPERATIONAL",
        openingHoursQuality=opening_quality,
        openWindows=windows,
        hoursFetchedAt=hours_fetched,
        priceLevel=level if isinstance(level, str) and PRICE_LEVEL.fullmatch(level) else None,
        price=price,
        websiteUrl=str(official) if official else None,
        photos=photos,
        mapsUrl=maps_url,
        visitDurationMinutes=35 if "shopping" in tags else 45 if "cafe" in tags or "beach" in tags else 60,
        sources=[Source(provider=places_source, status="live", fetchedAt=now, attribution=attribution, url=maps_url)],
        dataStatus="live",
    )
    apply_rating(place, {"ratingValue": row.get("rating"), "reviewCount": row.get("reviews")})
    return place


class SerpApiPlaces:
    """Optional, request-scoped evidence for known places. Geoapify/Goong IDs stay authoritative."""

    attribution = ATTRIBUTION
    rating_source = RATING_SOURCE
    review_source = REVIEW_SOURCE
    status_source = STATUS_SOURCE
    hours_source = HOURS_SOURCE
    photo_source = PHOTO_SOURCE
    places_source = "serpapi_maps_places"
    price_source = "serpapi_maps_price"
    supports_photo_album = True
    goong_discover_limit = 2
    per_query_limit = 12
    review_limit = REVIEW_LIMIT

    def __init__(self, http):
        self.http = http
        self.warning: str | None = None
        self.unavailable = False
        self.key_index = 0
        self.semaphore = asyncio.Semaphore(2)
        self.matched_places: dict[str, dict | None] = {}

    def _has_key(self, settings) -> bool:
        return bool(getattr(settings, "serpapi_api_keys", None) or getattr(settings, "serpapi_api_key", ""))

    def _discover_cache_key(self, region: str, term: str) -> tuple[str, str]:
        return (plain(region), plain(term))

    async def request(self, **params):
        keys = getattr(self.http.settings, "serpapi_api_keys", None) or (
            [k] if (k := getattr(self.http.settings, "serpapi_api_key", "")) else []
        )
        is_live = isinstance(self.http, ProviderHTTP)
        if is_live and keys and all(is_cooled_down("serpapi", k) for k in keys):
            self.unavailable = True
            self.warning = "SerpApi đang hết lượt gọi. Đang dùng các nguồn còn lại."
            return {}
        async with self.semaphore:
            while not self.unavailable and self.key_index < len(keys):
                current_key = keys[self.key_index]
                if is_live and is_cooled_down("serpapi", current_key):
                    self.key_index += 1
                    continue
                try:
                    data = await self.http.request(
                        "GET", API, timeout=4, retry_rate_limited=False,
                        params={"api_key": current_key, "hl": "vi", **params},
                    )
                except PlannerError as error:
                    code = error.details[0].get("upstreamStatus") if error.details else None
                    if is_live and code in (401, 403, 429):
                        mark_cooldown("serpapi", current_key, 900.0)
                    if code in (401, 403, 429) and self.key_index + 1 < len(keys):
                        self.key_index += 1
                        continue
                    if code in (401, 403, 429):
                        self.unavailable = True
                    self.warning = "SerpApi không trả đủ giá và đánh giá. Đang dùng các nguồn còn lại."
                    return {}
                if not isinstance(data, dict) or data.get("error"):
                    if is_live:
                        mark_cooldown("serpapi", current_key, 900.0)
                    if self.key_index + 1 < len(keys):
                        self.key_index += 1
                        continue
                    self.unavailable = True
                    self.warning = "SerpApi không trả đủ giá và đánh giá. Đang dùng các nguồn còn lại."
                    return {}
                if is_live:
                    mark_healthy("serpapi", current_key)
                return data
            return {}

    async def find_listing(self, place, region, *, photo_alias=False):
        address = f"{place.streetAddress}, {region}" if place.streetAddress else place.address or region
        name = place.name
        if photo_alias:
            name = name.split("(", 1)[0].strip() or name
            address = f"{place.streetAddress}, {region}" if place.streetAddress else region or place.address
        payload = await self.request(
            engine="google_maps", type="search", q=f"{name}, {address}",
            ll=f"@{place.location.lat},{place.location.lng},16z",
        )
        row = match_place(place, payload, region, photo_alias=photo_alias)
        if row is None and photo_alias and not self.unavailable:
            query = f"{name} {address}".strip()
            if venue_kind(place) == "beach":
                # Geoapify may supply the English beach name in its formatted address.
                alias = place.address.split(",", 1)[0].strip()
                if alias and words(alias) != words(name) and any(char.isalpha() for char in alias):
                    query = f"{alias} {region}".strip()
            payload = await self.request(engine="google_maps", type="search", q=query)
            row = match_place(place, payload, region, photo_alias=True)
        if not photo_alias:
            self.matched_places[place.canonicalId] = row
        return row

    async def lookup(self, place, region, prefs: Preferences | None = None):
        row = await self.find_listing(place, region)
        if row is None:
            return None
        now = datetime.now(VN)
        url = maps_link(place, row["place_id"])
        if words(row.get("open_state")) in {"permanently closed", "da dong cua vinh vien", "dong cua vinh vien"}:
            self.matched_places[place.canonicalId] = None
            place.businessStatus = "CLOSED_PERMANENTLY"
            place.sources.append(Source(provider=self.status_source, status="live", fetchedAt=now, attribution=self.attribution, url=url))
            return None
        if apply_rating(place, {"ratingValue": row.get("rating"), "reviewCount": row.get("reviews")}):
            place.sources.append(Source(provider=self.rating_source, status="live", fetchedAt=now, attribution=self.attribution, url=url))
        if not place.openWindows and prefs is not None:
            if windows := serpapi_opening_windows(row, prefs):
                place.openWindows = windows
                place.openingHoursQuality = "REGULAR_ONLY"
                place.hoursFetchedAt = now
                place.sources.append(Source(provider=self.hours_source, status="live", fetchedAt=now, attribution=self.attribution, url=url))
        level = row.get("price")
        if not place.priceLevel and isinstance(level, str) and PRICE_LEVEL.fullmatch(level):
            place.priceLevel = level
        if not place.websiteUrl and (official := website(row.get("website"))):
            place.websiteUrl = str(official)
        return place, row["place_id"]

    async def photos(self, places, region):
        settings = self.http.settings
        goong_allowed = settings.map_provider == "goong" and settings.goong_use_serp_enrich
        if settings.demo_provider or (settings.map_provider != "geoapify" and not goong_allowed) or not self._has_key(settings):
            return False
        eligible = {}
        for place in places:
            if place.canonicalId.startswith(("geoapify:", "goong:")):
                eligible[place.canonicalId] = place

        async def attach(place):
            if self.unavailable:
                return
            if not self.supports_photo_album and place.photos:
                return
            row = self.matched_places.get(place.canonicalId)
            if row is None:
                row = await self.find_listing(place, region, photo_alias=True)
            if self.unavailable or not row or words(row.get("open_state")) in {"permanently closed", "da dong cua vinh vien", "dong cua vinh vien"}:
                return
            source = maps_link(place, row["place_id"])
            if cover := google_photo_url(row.get("thumbnail")):
                place.photos = [Photo(ref=f"google-maps:{row['place_id']}:cover", thumbnailUrl=cover, sourceUrl=source)]
            if not self.supports_photo_album:
                return
            data_id = row.get("data_id")
            result = {}
            if not self.unavailable and isinstance(data_id, str) and re.fullmatch(r"0x[0-9a-f]+:0x[0-9a-f]+", data_id, re.I):
                result = await self.request(engine="google_maps_photos", data_id=data_id)
            items = result.get("photos")
            photos = {}
            for item in [*(items[:12] if isinstance(items, list) else []), row]:
                if not isinstance(item, dict) or not (url := google_photo_url(item.get("thumbnail"))):
                    continue
                identity = urlsplit(url).path.rsplit("=", 1)[0]
                if identity not in photos:
                    user = item.get("user")
                    author = user.get("name") if isinstance(user, dict) else None
                    photos[identity] = Photo(ref=f"google-maps:{row['place_id']}:{len(photos) + 1}", thumbnailUrl=url,
                                            sourceUrl=source, attributions=[author[:150]] if isinstance(author, str) else [])
                if len(photos) == 3:
                    break
            place.photos = list(photos.values())

        try:
            async with asyncio.timeout(6):
                await asyncio.gather(*(attach(place) for place in eligible.values()))
        except TimeoutError:
            pass
        return any(place.photos for place in eligible.values())

    def _build_discover_queries(self, dna, tags: list[str], prefs: Preferences, query_limit: int) -> list[str]:
        from app.services.place_pool import SEARCH_TERMS, activity_phrases, archetype_queries
        queries = archetype_queries(dna, limit=3)
        for phrase in activity_phrases(dna, limit=2):
            if phrase not in queries:
                queries.append(phrase)
            if len(queries) >= query_limit:
                break
        for tag in tags:
            term = SEARCH_TERMS.get(tag)
            if term and term not in queries:
                queries.append(term)
            if len(queries) >= query_limit:
                break
        if query_limit >= 3:
            non_food_tokens = ("bien", "tham quan", "du lich", "cong vien", "thien nhien", "cho", "hai dang")
            if not any(any(tok in plain(q) for tok in non_food_tokens) for q in queries):
                fallback_explore = "bãi biển" if any(t in tags for t in ("sea", "beach")) else "điểm du lịch nổi tiếng"
                if len(queries) >= query_limit:
                    queries[query_limit - 1] = fallback_explore
                else:
                    queries.append(fallback_explore)
        if not queries:
            queries = ["điểm du lịch nổi tiếng", "quán cà phê ăn uống nổi tiếng"]
        return queries[:query_limit]

    async def discover(self, dna, tags: list[str], prefs: Preferences, center: Location | None = None) -> list[Place]:
        settings = self.http.settings
        if settings.demo_provider or settings.map_provider not in ("geoapify", "goong") or not self._has_key(settings):
            return []
        query_limit = self.goong_discover_limit if settings.map_provider == "goong" else 4
        queries = self._build_discover_queries(dna, tags, prefs, query_limit)

        per_query_cap = max(self.per_query_limit, 15) if prefs.days >= 3 else self.per_query_limit

        async def fetch_query(idx: int, term: str):
            zoom = "12z" if prefs.days >= 3 and idx >= 4 else "13z"
            cache_key = self._discover_cache_key(prefs.region, f"{term}:{zoom}" if zoom != "13z" else term)
            payload = _DISCOVER_CACHE.get(cache_key)
            if payload is None:
                params = {"engine": "google_maps", "type": "search", "q": f"{term} {prefs.region}"}
                if center is not None:
                    params["ll"] = f"@{center.lat},{center.lng},{zoom}"
                payload = await self.request(**params)
                if isinstance(payload, dict) and payload.get("local_results"):
                    _DISCOVER_CACHE[cache_key] = payload
            raw_rows = [r for r in (payload.get("local_results") or []) if isinstance(r, dict)]
            raw_rows.sort(
                key=lambda r: (
                    (number(r.get("rating")) or 0.0) * math.log1p(max(0.0, number(r.get("reviews")) or 0.0)),
                    number(r.get("rating")) or 0.0,
                ),
                reverse=True,
            )
            found = []
            for row in raw_rows:
                if place := _serpapi_row_to_place(
                    row, prefs, require_opening_hours=settings.require_opening_hours, prefix=settings.map_provider,
                    attribution=self.attribution, places_source=self.places_source, price_source=self.price_source,
                ):
                    self.matched_places[place.canonicalId] = row
                    found.append(place)
                    if len(found) >= per_query_cap:
                        break
            return found

        batches = await asyncio.gather(*(fetch_query(i, q) for i, q in enumerate(queries)), return_exceptions=True)
        by_id = {}
        for batch in batches:
            if isinstance(batch, list):
                for place in batch:
                    by_id.setdefault(place.canonicalId, place)
        return list(by_id.values())

    async def search_named(self, query: str, prefs: Preferences, center: Location | None = None, *, limit: int = 5) -> list[Place]:
        settings = self.http.settings
        if settings.demo_provider or settings.map_provider not in ("geoapify", "goong") or not self._has_key(settings):
            return []
        term = query.strip()
        if not term:
            return []
        q_text = term if plain(prefs.region) in plain(term) else f"{term} {prefs.region}"
        cache_key = self._discover_cache_key(prefs.region, f"named:{term}")
        payload = _DISCOVER_CACHE.get(cache_key)
        if payload is None:
            params: dict = {"engine": "google_maps", "type": "search", "q": q_text}
            if center is not None:
                params["ll"] = f"@{center.lat},{center.lng},13z"
            payload = await self.request(**params)
            if isinstance(payload, dict) and payload.get("local_results"):
                _DISCOVER_CACHE[cache_key] = payload
        raw_rows = [r for r in ((payload or {}).get("local_results") or []) if isinstance(r, dict)]
        found: list[Place] = []
        for row in raw_rows:
            if place := _serpapi_row_to_place(
                row, prefs, require_opening_hours=settings.require_opening_hours, prefix=settings.map_provider,
                attribution=self.attribution, places_source=self.places_source, price_source=self.price_source,
            ):
                self.matched_places[place.canonicalId] = row
                found.append(place)
                if len(found) >= limit:
                    break
        return found

    async def search(self, places: list[Place], region: str, *, locked=frozenset(), prefs: Preferences | None = None):
        settings = self.http.settings
        goong_enrich = settings.map_provider == "goong" and settings.goong_use_serp_enrich
        if settings.demo_provider or (settings.map_provider != "geoapify" and not goong_enrich) or not self._has_key(settings):
            return []
        already_matched = [
            (place, row["place_id"])
            for place in places
            if (row := self.matched_places.get(place.canonicalId)) and isinstance(row.get("place_id"), str)
        ]
        if settings.map_provider == "geoapify" and not settings.require_opening_hours:
            return already_matched
        prefix = f"{settings.map_provider}:"
        candidates = [
            place for place in places
            if place.canonicalId.startswith(prefix) and place.canonicalId not in self.matched_places
            and place.businessStatus != "CLOSED_PERMANENTLY"
            and (not place.openWindows or place.rating is None or place.ratingCount is None or place.price.maxVnd is None or not place.reviewHighlights)
        ]
        price_categories = {"market", "restaurant", "seafood", "cafe"}
        candidates.sort(key=lambda p: (
            p.canonicalId not in locked, bool(p.openWindows), venue_kind(p) not in price_categories and "explore" not in p.tags,
        ))
        matches = await asyncio.gather(*(self.lookup(place, region, prefs=prefs) for place in candidates[:SEARCH_LIMIT]))
        return [*already_matched, *(match for match in matches if match is not None)]

    async def add_reviews(self, place, google_id):
        payload = await self.request(engine="google_maps_reviews", place_id=google_id, sort_by="newestFirst")
        rows = payload.get("reviews")
        if not isinstance(rows, list):
            return
        reviews = {}
        for row in rows[:REVIEW_PAGE_SIZE]:
            if isinstance(row, dict) and isinstance(identifier := row.get("review_id"), str) and identifier:
                reviews.setdefault(identifier, row)
        now = datetime.now(VN)
        entries = list(reviews.values())
        highlights = [] if place.reviewHighlights else review_highlights(entries)
        reported = recent_spend(entries, now, source=self.review_source) if place.price.maxVnd is None else None
        if highlights:
            place.reviewHighlights = highlights
        if reported:
            place.reportedSpend = reported
        if highlights or reported:
            place.sources.append(Source(
                provider=self.review_source, status="live", fetchedAt=now, attribution=self.attribution,
                url=maps_link(place, google_id),
            ))

    async def reviews(self, matches):
        candidates = [(place, pid) for place, pid in matches if place.price.maxVnd is None or not place.reviewHighlights]
        await asyncio.gather(*(self.add_reviews(place, pid) for place, pid in candidates[:self.review_limit]))
