import asyncio
import json
import math
import re
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.robotparser import RobotFileParser

import httpx

from app.errors import PlannerError
from app.providers.video_source import parse_video_url, public_addresses
from app.schemas import OpenWindow, Place, Preferences, Price, Source
from app.services.intent_parser import plain
from app.timezones import VN

BUSINESS_TYPES = {"Restaurant", "CafeOrCoffeeShop", "BarOrPub", "Bakery", "FastFoodRestaurant",
                  "FoodEstablishment", "LocalBusiness", "TouristAttraction", "AmusementPark"}
WEB_AGENT = "Vibe2VN"
EXTERNAL_PLATFORMS = ("google.com", "google.com.vn", "goo.gl", "facebook.com", "instagram.com",
                      "tiktok.com", "foody.vn", "shopeefood.vn", "grab.com", "tripadvisor.com",
                      "viator.com", "klook.com", "traveloka.com", "restaurantguru.com")
VND_NUMBER = r"(?:\d{1,3}(?:[., ]\d{3})+|\d{1,9})"
PER_PERSON = re.compile(
    rf"\s*({VND_NUMBER})\s*(?:vnd|₫|đ)?(?:\s*[-–—]\s*({VND_NUMBER}))?"
    r"\s*(?:vnd|₫|đ)\s*(?:/\s*(?:người|person)|mỗi\s+người|per\s+person)\s*",
    re.IGNORECASE,
)


def words(value):
    return " ".join(re.findall(r"[a-z0-9]+", plain(value))) if isinstance(value, str) else ""


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError, OverflowError):
        return None


def same_place(place, name, latitude, longitude, street, locality):
    if not words(name) or words(name) != words(place.name):
        return False
    lat, lng = number(latitude), number(longitude)
    if lat is not None and lng is not None:
        north_m = (lat - place.location.lat) * 111_320
        east_m = (lng - place.location.lng) * 111_320 * math.cos(math.radians(place.location.lat))
        return math.hypot(north_m, east_m) <= 150
    address, street, locality = words(place.address), words(street), words(locality)
    return bool(re.search(r"\b\d+\b", street) and len(street.split()) >= 2 and locality and
                f" {street} " in f" {address} " and f" {locality} " in f" {address} ")


def website(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    if value.startswith("http://"):
        value = "https://" + value.removeprefix("http://")
    try:
        url = parse_video_url(value)
    except PlannerError:
        return None
    if any(url.host == domain or url.host.endswith(f".{domain}") for domain in EXTERNAL_PLATFORMS):
        return None
    return url


class StructuredPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.buffer = None

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self.buffer = []

    def handle_data(self, data):
        if self.buffer is not None:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.buffer is not None:
            self.blocks.append("".join(self.buffer))
            self.buffer = None


def objects(value):
    if isinstance(value, dict):
        yield value
    elif isinstance(value, list):
        yield from (item for item in value if isinstance(item, dict))


def schema_types(item):
    raw = item.get("@type", [])
    return {value.rsplit("/", 1)[-1] for value in ([raw] if isinstance(raw, str) else raw if isinstance(raw, list) else [])
            if isinstance(value, str)}


def menu_offers(business):
    pending = list(objects(business.get("hasMenu")))
    amounts = []
    for _ in range(500):
        if not pending:
            break
        node = pending.pop()
        if "MenuItem" in schema_types(node):
            for offer in objects(node.get("offers")):
                if offer.get("priceCurrency") != "VND":
                    continue
                try:
                    amount = Decimal(str(offer.get("price")))
                    if amount.is_finite() and 0 < amount <= 100_000_000 and amount == amount.to_integral_value():
                        amounts.append(int(amount))
                except InvalidOperation:
                    continue
        for key in ("hasMenuSection", "hasMenuItem"):
            pending.extend(objects(node.get(key)))
    return amounts


def _matched_business(html, place):
    page = StructuredPage()
    page.feed(html)
    matches = []
    for block in page.blocks:
        try:
            nodes = list(objects(json.loads(block)))
        except (ValueError, RecursionError):
            continue
        for node in [*nodes, *(descendant for parent in nodes for descendant in objects(parent.get("@graph")))]:
            if not schema_types(node) & BUSINESS_TYPES:
                continue
            geo = next(objects(node.get("geo")), {})
            addr = next(objects(node.get("address")), {})
            if same_place(place, node.get("name"), geo.get("latitude"), geo.get("longitude"),
                          addr.get("streetAddress"), addr.get("addressLocality")):
                matches.append(node)
    return matches[0] if len(matches) == 1 else None


def site_evidence(html, place):
    business = _matched_business(html, place)
    if business is None:
        return None
    price_range = business.get("priceRange")
    matched = PER_PERSON.fullmatch(price_range) if isinstance(price_range, str) else None
    price = None
    if matched:
        lo, hi = [int(re.sub(r"\D", "", value)) for value in (matched[1], matched[2] or matched[1])]
        if 0 < lo <= hi <= 100_000_000:
            price = lo, hi
    menu = menu_offers(business)
    rating = next(objects(business.get("aggregateRating")), {})
    return price, (min(menu), max(menu)) if menu else None, rating


SCHEMA_DAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def site_opening_windows(html, place, prefs: Preferences) -> list[OpenWindow]:
    business = _matched_business(html, place)
    if business is None:
        return []
    raw_hours = business.get("openingHours")
    expr = "; ".join(h for h in raw_hours if isinstance(h, str)) if isinstance(raw_hours, list) else raw_hours
    if isinstance(expr, str) and expr.strip():
        from app.providers.geoapify_places import opening_windows as osm_opening_windows
        windows, _ = osm_opening_windows(expr, prefs)
        if windows:
            return windows
    specs = business.get("openingHoursSpecification")
    if not isinstance(specs, list):
        return []
    by_day: dict[int, list[tuple[tuple[int, int], tuple[int, int]]]] = {}
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        opens, closes = spec.get("opens"), spec.get("closes")
        if not isinstance(opens, str) or not isinstance(closes, str):
            continue
        m_open = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", opens.strip())
        m_close = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", closes.strip())
        if not m_open or not m_close:
            continue
        days = spec.get("dayOfWeek")
        day_list = days if isinstance(days, list) else [days]
        for day_item in day_list:
            if not isinstance(day_item, str):
                continue
            day_key = day_item.rsplit("/", 1)[-1].strip().lower()
            if (wd := SCHEMA_DAYS.get(day_key)) is not None:
                by_day.setdefault(wd, []).append(((int(m_open[1]), int(m_open[2])), (int(m_close[1]), int(m_close[2]))))
    if not by_day:
        return []
    first_day = prefs.startAt.astimezone(VN).date()
    windows = []
    for offset in range(-1, prefs.days + 1):
        day = first_day + timedelta(days=offset)
        for (oh, om), (ch, cm) in by_day.get(day.weekday(), []):
            if oh >= 24 or om > 59 or ch > 24 or cm > 59:
                continue
            op = datetime.combine(day, time(oh, om), VN)
            extra = 1 if (ch == 24 or (ch, cm) <= (oh, om)) else 0
            cl = datetime.combine(day + timedelta(days=extra), time(0 if ch == 24 else ch, cm), VN)
            windows.append(OpenWindow(start=op, end=cl))
    return windows


def apply_rating(place, rating):
    score = number(rating.get("ratingValue"))
    scale = number(rating.get("bestRating", 5))
    count = number(rating.get("reviewCount", rating.get("ratingCount")))
    if count is None or not count.is_integer() or count <= 0 or scale is None or not 0 < scale <= 100:
        return False
    if score is None or not 0 <= score <= scale:
        return False
    if place.rating is not None and place.ratingCount is not None:
        return False
    place.rating, place.ratingCount = round(5 * score / scale, 2), int(count)
    return True


async def read_small(client, url, accepted, limit):
    hostname = url.host
    for address in (await public_addresses(url))[:2]:
        try:
            async with client.stream("GET", url.copy_with(host=address), headers={"Host": hostname, "Accept": accepted},
                                     extensions={"sni_hostname": hostname}) as response:
                if response.status_code == 404:
                    return 404, ""
                if not response.is_success:
                    return response.status_code, ""
                media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if media_type not in accepted.split(", "):
                    return 415, ""
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    if len(body) + len(chunk) > limit:
                        return 413, ""
                    body.extend(chunk)
                return response.status_code, bytes(body).decode(response.encoding or "utf-8", errors="replace")
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    return 503, ""


class PlaceEvidence:
    def __init__(self, http):
        self.http = http

    async def lookup(self, place, region):
        key = self.http.settings.brave_search_api_key
        if not key:
            return None
        data = await self.http.request(
            "GET", "https://api.search.brave.com/res/v1/local/place_search",
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            params={"q": f"{place.name} {region}", "latitude": place.location.lat, "longitude": place.location.lng,
                    "radius": 750, "count": 5, "search_lang": "vi"},
            timeout=5,
        )
        matches = []
        for row in objects(data.get("results")):
            coords = row.get("coordinates")
            lat, lng = coords if isinstance(coords, list) and len(coords) == 2 else (None, None)
            addr = next(objects(row.get("postal_address")), {})
            if same_place(place, row.get("title"), lat, lng, addr.get("streetAddress"), addr.get("addressLocality")):
                matches.append(row)
        return matches[0] if len(matches) == 1 else None

    async def lookup_menu_page(self, official_url, place, region):
        key = self.http.settings.brave_search_api_key
        if not key:
            return None
        host = official_url.host.removeprefix("www.")
        query_name = place.name.replace('"', " ")
        result = await self.http.request(
            "GET", "https://api.search.brave.com/res/v1/web/search",
            headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=5,
            params={"q": f'site:{host} "{query_name}" {region} menu giá', "count": 3, "search_lang": "vi"},
        )
        for row in objects((result.get("web") or {}).get("results")):
            candidate = website(row.get("url"))
            if candidate and candidate != official_url and candidate.host.removeprefix("www.") == host:
                return candidate
        return None

    async def read_site(self, client, url, place, prefs=None):
        async with asyncio.timeout(7):
            robots_url = url.copy_with(path="/robots.txt", query=None)
            status, rules = await read_small(client, robots_url, "text/plain", 128_000)
            robots = RobotFileParser()
            if status == 200:
                robots.parse(rules.splitlines())
                if not robots.can_fetch(WEB_AGENT, str(url)):
                    return None
            elif status != 404:
                return None
            status, html = await read_small(client, url, "text/html, application/xhtml+xml", 1_500_000)
            if status != 200:
                return None
            if prefs is not None and not place.openWindows:
                if windows := site_opening_windows(html, place, prefs):
                    now = datetime.now(VN)
                    place.openWindows = windows
                    place.openingHoursQuality = "REGULAR_ONLY"
                    place.hoursFetchedAt = now
                    place.sources.append(Source(
                        provider="place_website_hours", status="live", fetchedAt=now,
                        attribution="Website địa điểm · giờ mở cửa", url=str(url),
                    ))
            return site_evidence(html, place)

    async def add_one(self, client, place, region, prefs=None):
        result = None
        if place.rating is None or not website(place.websiteUrl):
            try:
                result = await self.lookup(place, region)
            except (PlannerError, httpx.HTTPError):
                pass
        now = datetime.now(VN)
        if result:
            if apply_rating(place, next(objects(result.get("rating")), {})):
                place.sources.append(Source(provider="brave_place_rating", status="live", fetchedAt=now,
                                            attribution="Brave Search", url=public_link(result.get("provider_url"))))
            level = result.get("price_range")
            if isinstance(level, str) and len(level) <= 20 and not place.priceLevel:
                place.priceLevel = level
        url = website(place.websiteUrl) or website(result.get("url") if result else None)
        if url is None or (place.price.maxVnd is not None and place.rating is not None and place.openWindows):
            return
        try:
            evidence = await self.read_site(client, url, place, prefs=prefs)
        except (PlannerError, httpx.HTTPError, TimeoutError, LookupError, RecursionError):
            evidence = None
        price, menu, rating = evidence or (None, None, {})
        price_url = url
        if price is None and menu is None and place.price.maxVnd is None:
            try:
                menu_page = await self.lookup_menu_page(url, place, region)
                additional = await self.read_site(client, menu_page, place) if menu_page else None
                if additional and (additional[0] is not None or additional[1] is not None):
                    price, menu = additional[:2]
                    price_url = menu_page
            except (PlannerError, httpx.HTTPError, TimeoutError, LookupError, RecursionError):
                pass
        filled_price = price is not None and place.price.maxVnd is None
        rated = apply_rating(place, rating)
        if filled_price:
            place.price = Price(minVnd=price[0], maxVnd=price[1], confidence="reference",
                                source="place_website_price", fetchedAt=now)
        if menu:
            place.menuPrice = Price(minVnd=menu[0], maxVnd=menu[1], unit="item", confidence="reference",
                                    source="place_website_price", fetchedAt=now)
        if filled_price or menu:
            place.sources.append(Source(provider="place_website_price", status="live", fetchedAt=now,
                                        attribution="Website địa điểm · giá", url=str(price_url)))
        if rated:
            place.sources.append(Source(provider="place_website_rating", status="live", fetchedAt=now,
                                        attribution="Website địa điểm · đánh giá", url=str(url)))

    async def enrich(self, places: list[Place], region: str, prefs: Preferences | None = None):
        candidates = [place for place in places if place.canonicalId.startswith("geoapify:") and
                      (not place.openWindows or place.rating is None or place.ratingCount is None or place.price.maxVnd is None)]
        if not candidates:
            return
        limit = asyncio.Semaphore(self.http.settings.provider_concurrency)
        async with httpx.AsyncClient(
            timeout=4, trust_env=False, headers={"User-Agent": WEB_AGENT},
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            async def bounded(place):
                async with limit:
                    await self.add_one(client, place, region, prefs=prefs)

            try:
                async with asyncio.timeout(16):
                    await asyncio.gather(*(bounded(place) for place in candidates))
            except TimeoutError:
                pass  # Keep any facts already retrieved; enrichment is optional for planning.


def public_link(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        return str(parse_video_url(value))
    except PlannerError:
        return None
