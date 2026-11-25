import asyncio
import re
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from opening_hours import OpeningHours, ParserError, State

from app.errors import PlannerError
from app.schemas import Location, OpenWindow, Place, Preferences, Source
from app.services.intent_parser import plain
from app.timezones import VN

API = "https://api.geoapify.com"
ATTRIBUTION = "Geoapify · © OpenStreetMap contributors"
SEARCH_CATEGORIES = {
    "sea": ("beach",),
    "beach": ("beach",),
    "cafe": ("catering.cafe", "catering.ice_cream"),
    "nature": ("leisure.park", "tourism.attraction.viewpoint", "natural"),
    "food": ("catering.restaurant", "catering.fast_food", "catering.food_court"),
    "restaurant": ("catering.restaurant", "catering.fast_food"),
    "seafood": ("catering.restaurant.seafood",),
    "market": ("commercial.marketplace", "commercial.food_and_drink.seafood"),
    "shopping": ("commercial.marketplace", "commercial.gift_and_souvenir", "commercial.supermarket"),
    "music": ("entertainment.culture", "activity.events_venue"),
    "stay": ("leisure.spa", "leisure.park"),
    "quiet": ("leisure.park",),
    "local": ("commercial.marketplace", "tourism.sights"),
    "aesthetic": ("tourism.sights", "entertainment", "religion.place_of_worship"),
    "explore": ("tourism.sights", "tourism.attraction", "entertainment"),
}


EXCLUDED_CATEGORIES = (
    "commercial.florist", "commercial.chemist", "commercial.medical",
    "commercial.vehicle", "commercial.pet", "commercial.gas", "commercial.agrarian",
    "commercial.houseware_and_hardware", "commercial.elektronics",
    "commercial.convenience", "commercial.discount_store", "commercial.department_store",
    "accommodation", "service.", "office.", "healthcare.", "education.",
)
EXCLUDED_NAME_TERMS = (
    "cua hang hoa", "shop hoa", "tiem hoa", "hoa tuoi", "dien hoa",
    "nha thuoc", "hieu thuoc", "cay xang", "vat lieu xay dung", "sua xe", "rua xe", "cam do",
    "tap hoa", "bach hoa", "cua hang tien loi", "cong ty", "tnhh", "doanh nghiep",
    "van phong", "chi nhanh", "nha nghi", "khach san", "homestay", "hostel", "son kova",
)


def source_values(feature: dict) -> dict:
    return (feature.get("datasource") or {}).get("raw") or {}


def opening_windows(expression: str | None, prefs: Preferences) -> tuple[list[OpenWindow], str]:
    if not isinstance(expression, str) or not expression.strip():
        return [], "MISSING"
    start = datetime.combine(prefs.startAt.astimezone(VN).date(), time.min)
    end = start + timedelta(days=prefs.days)
    try:
        intervals = OpeningHours(expression, country="VN").intervals(start, end)
        windows = [
            OpenWindow(start=lo.replace(tzinfo=VN), end=hi.replace(tzinfo=VN))
            for lo, hi, state, _ in intervals if state == State.OPEN and hi > lo
        ]
    except (ParserError, ValueError, RuntimeError):
        return [], "UNVERIFIED"
    return windows, "REGULAR_ONLY"


def normalize_place(properties: dict, prefs: Preferences, *, requested_id: str | None = None) -> Place | None:
    identifier = requested_id or properties.get("place_id")
    name = properties.get("name") or properties.get("address_line1") or properties.get("formatted")
    lat, lon = properties.get("lat"), properties.get("lon")
    if not identifier or not name or lat is None or lon is None:
        return None
    raw = source_values(properties)
    categories = properties.get("categories") or []
    if requested_id is None and (
        any(str(c).lower().startswith(EXCLUDED_CATEGORIES) for c in categories)
        or any(term in plain(name) for term in EXCLUDED_NAME_TERMS)
        or re.fullmatch(r"[\d.\s,+-]+", str(name).strip())
    ):
        return None
    non_category_prefixes = (
        "building", "access", "fee", "internet_access", "wheelchair", "dogs",
        "smoking", "air_conditioning", "outdoor_seating", "takeaway", "delivery",
        "vegetarian", "vegan",
    )
    meaningful = [c for c in categories if isinstance(c, str) and not c.startswith(non_category_prefixes)]
    category = (meaningful[-1] if meaningful else categories[0] if categories else None) or properties.get("result_type") or "place"
    tags = set()
    for prefix, additions in (
        ("beach", {"sea", "nature", "beach"}), ("catering.cafe", {"cafe"}), ("catering.ice_cream", {"cafe"}),
        ("catering.restaurant", {"food", "restaurant"}), ("catering.fast_food", {"food", "restaurant"}),
        ("catering.food_court", {"food", "restaurant"}), ("leisure.park", {"nature", "relax"}),
        ("natural", {"nature", "explore"}), ("religion", {"explore", "aesthetic"}),
        ("commercial.marketplace", {"market", "shopping"}), ("commercial.supermarket", {"shopping"}),
        ("commercial.gift_and_souvenir", {"shopping"}), ("commercial.food_and_drink.seafood", {"shopping"}),
        ("accommodation", {"stay"}), ("tourism", {"explore"}), ("entertainment", {"explore"}),
    ):
        if any(c == prefix or c.startswith(f"{prefix}.") for c in categories):
            tags.update(additions)
    cuisine = str(raw.get("cuisine") or "").lower().split(";")
    if "restaurant" in tags and (
        "catering.restaurant.seafood" in categories or "seafood" in cuisine or "hai san" in plain(name)
        or re.search(r"\b(oc|cua|ghe|tom|muc|hau)\b", plain(name))
    ):
        tags.add("seafood")
    if raw.get("live_music") == "yes":
        tags.add("music")
    closed = any(
        raw.get(key) == "yes" or any(tag.startswith(f"{key}:") for tag in raw)
        for key in ("abandoned", "disused", "demolished", "was")
    )
    expression = properties.get("opening_hours") or raw.get("opening_hours")
    hours, quality = opening_windows(expression, prefs)
    if quality == "MISSING" and "beach" in tags and ("access.yes" in categories or raw.get("access") == "yes"):
        # Daylight visit window for explicitly public beach access, independent of business hours.
        first_day = prefs.startAt.astimezone(VN).date()
        for offset in range(prefs.days):
            day = first_day + timedelta(days=offset)
            hours.append(OpenWindow(start=datetime.combine(day, time(6), VN), end=datetime.combine(day, time(18), VN)))
        quality = "PUBLIC_ACCESS"
    now = datetime.now(VN)
    map_url = "https://www.openstreetmap.org/?" + urlencode({"mlat": lat, "mlon": lon}) + f"#map=17/{lat}/{lon}"
    website = properties.get("website") or raw.get("contact:website") or raw.get("website")
    return Place(
        canonicalId=f"geoapify:{identifier}", name=name, category=category,
        location=Location(lat=lat, lng=lon), address=properties.get("formatted") or "",
        streetAddress=" ".join(str(properties[key]) for key in ("housenumber", "street") if properties.get(key)),
        tags=sorted(tags), businessStatus="CLOSED_PERMANENTLY" if closed else "UNKNOWN",
        openingHoursQuality=quality, openWindows=hours, hoursFetchedAt=now if expression else None,
        visitDurationMinutes=35 if "shopping" in tags else 45 if "cafe" in tags or "beach" in tags else 60,
        websiteUrl=website if isinstance(website, str) else None,
        sources=[Source(provider="geoapify_places", status="live", fetchedAt=now,
                        attribution=ATTRIBUTION, url=map_url)], mapsUrl=map_url, dataStatus="live",
    )


class GeoapifyPlacesProvider:
    def __init__(self, http):
        self.http = http
        self.locations: dict[str, Location] = {}
        self.cached_places: dict[str, Place] = {}

    async def get(self, path, params):
        return await self.http.request("GET", API + path, params={**params, "apiKey": self.http.settings.geoapify_api_key})

    def normalize(self, payload, prefs, *, requested_id=None):
        places = []
        for feature in payload.get("features", []):
            properties = feature.get("properties", {})
            if requested_id and properties.get("feature_type") not in (None, "details"):
                continue
            place = normalize_place(properties, prefs, requested_id=requested_id)
            if place:
                if not self.http.settings.require_opening_hours and not place.openWindows and place.openingHoursQuality == "MISSING":
                    first_day = prefs.startAt.astimezone(VN).date()
                    name_plain = plain(place.name)
                    evening_only = bool(re.search(r"\b(cho (?:an |hai san )?dem|pho dem|night market|bar|pub|lounge|sky bar|beer club|club)\b", name_plain))
                    start_h = 17 if evening_only else 7
                    end_h = 25 if evening_only else max(22, min(23, prefs.dayEndHour))
                    place.openWindows = [
                        OpenWindow(
                            start=datetime.combine(first_day + timedelta(days=offset), time(start_h), VN),
                            end=datetime.combine(first_day + timedelta(days=offset), time(0), VN) + timedelta(hours=end_h),
                        )
                        for offset in range(prefs.days)
                    ]
                self.locations[place.canonicalId] = place.location
                self.cached_places[place.canonicalId] = place
                places.append(place)
        return places

    async def search(self, query, prefs, center=None):
        params = {"text": query, "filter": "countrycode:vn", "lang": "vi", "limit": 10}
        if center is not None:
            params["bias"] = f"proximity:{center.lng},{center.lat}"
        return self.normalize(await self.get("/v1/geocode/search", params), prefs)

    async def resolve(self, query, prefs):
        places = await self.search(query, prefs)
        if not places:
            raise PlannerError("PLACE_NOT_FOUND", f"Không tìm thấy địa điểm: {query}.")
        return places

    async def discover(self, tags, prefs, dna=None):
        destination = (await self.resolve(prefs.region, prefs))[0].location
        categories = list(dict.fromkeys(category for tag in tags for category in SEARCH_CATEGORIES.get(tag, ())))
        if len(categories) < 2:
            categories.extend(category for category in ("tourism.attraction", "catering.restaurant") if category not in categories)
        categories = categories[:8]
        position = f"{destination.lng},{destination.lat}"

        async def search_category(category):
            payload = await self.get("/v2/places", {
                "categories": category, "filter": f"circle:{position},15000",
                "bias": f"proximity:{position}", "conditions": "named", "lang": "vi",
                "limit": 40 if category in {"catering.restaurant", "catering.cafe"} else 30,
            })
            return self.normalize(payload, prefs)

        async def search_phrase(phrase, category):
            payload = await self.get("/v2/places", {
                "categories": category, "name": phrase, "filter": f"circle:{position},18000",
                "bias": f"proximity:{position}", "conditions": "named", "lang": "vi",
                "limit": 15,
            })
            return self.normalize(payload, prefs)

        tasks = [search_category(category) for category in categories]
        if dna is not None and getattr(dna, "activities", None):
            from app.domain.experience import activity_kind
            from app.services.place_pool import activity_phrases
            kind_category = {
                "cafe": "catering.cafe", "market": "commercial.marketplace",
                "beach": "beach", "seafood": "catering.restaurant",
                "restaurant": "catering.restaurant", "shopping": "commercial.gift_and_souvenir",
            }
            for activity in dna.activities:
                phrases = activity_phrases(type("D", (), {"activities": [activity]})(), limit=1)
                if not phrases:
                    continue
                kind = activity_kind(activity)
                if kind == "transit":
                    continue
                target_cat = kind_category.get(kind, "catering.restaurant,tourism.attraction,leisure.park")
                tasks.append(search_phrase(phrases[0], target_cat))
                if len(tasks) >= len(categories) + 4:
                    break

        return await asyncio.gather(*tasks, return_exceptions=True)

    async def details(self, canonical_id, prefs):
        if cached := self.cached_places.get(canonical_id):
            if canonical_id.startswith("geoapify:gmap_") or cached.openWindows:
                return cached
        identifier = canonical_id.removeprefix("geoapify:")
        payload = await self.get("/v2/place-details", {"id": identifier})
        places = self.normalize(payload, prefs, requested_id=identifier)
        return places[0] if places else None

    async def coordinate(self, place_id):
        if place_id not in self.locations:
            payload = await self.get("/v2/place-details", {"id": place_id.removeprefix("geoapify:")})
            for feature in payload.get("features", []):
                props = feature.get("properties", {})
                if props.get("feature_type") in (None, "details") and props.get("lat") is not None and props.get("lon") is not None:
                    self.locations[place_id] = Location(lat=props["lat"], lng=props["lon"])
                    break
        return self.locations.get(place_id)
