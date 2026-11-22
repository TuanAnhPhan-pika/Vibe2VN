import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from app.errors import PlannerError
from app.schemas import Location, OpenWindow, Photo, Place, Preferences, Price, Source

VN = timezone(timedelta(hours=7))
SEARCH_MASK = "places.id,places.displayName,places.location,places.formattedAddress,places.primaryType,places.businessStatus,places.googleMapsUri"
DETAIL_MASK = "id,displayName,location,formattedAddress,primaryType,businessStatus,currentOpeningHours,regularOpeningHours,rating,userRatingCount,reviews,photos,priceRange,googleMapsUri,attributions,utcOffsetMinutes"
TYPE_TAGS = {
    "cafe": ["cafe", "slow", "aesthetic"], "restaurant": ["food", "local"],
    "seafood_restaurant": ["food", "sea"], "beach": ["sea", "nature"],
    "tourist_attraction": ["explore"], "park": ["nature", "quiet"],
    "lodging": ["stay", "relax"],
}


def opening_windows(raw: dict, prefs: Preferences, fetched_at: datetime):
    """Expand provider periods, including overnight/week boundaries, never openNow."""
    start = prefs.startAt.astimezone(VN).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=prefs.days)
    today = fetched_at.astimezone(VN).replace(hour=0, minute=0, second=0, microsecond=0)
    current = raw.get("currentOpeningHours", {})
    use_current = start >= today and end <= today + timedelta(days=7) and "periods" in current
    hours = current if use_current else raw.get("regularOpeningHours", {})
    periods = hours.get("periods", [])
    if not periods:
        return [], "CURRENT_NEXT_7_DAYS" if use_current else "MISSING"
    windows = []
    for period in periods:
        opened, closed = period.get("open", {}), period.get("close")
        if not closed and opened.get("day") == 0 and opened.get("hour", 0) == 0 and opened.get("minute", 0) == 0:
            windows.append(OpenWindow(start=start, end=end + timedelta(days=1)))
            continue
        if not closed:
            continue  # A truncated or incomplete interval is not proof of 24h opening.
        for offset in range(-7, prefs.days + 1):
            day = start + timedelta(days=offset)
            if "date" in opened:
                d = opened["date"]
                if (day.year, day.month, day.day) != (d.get("year"), d.get("month"), d.get("day")):
                    continue
            elif (day.weekday() + 1) % 7 != opened.get("day"):
                continue
            op = day.replace(hour=opened.get("hour", 0), minute=opened.get("minute", 0))
            if "date" in closed:
                d = closed["date"]
                cl = datetime(d["year"], d["month"], d["day"], closed.get("hour", 0), closed.get("minute", 0), tzinfo=VN)
            else:
                delta = (closed.get("day", opened.get("day", 0)) - opened.get("day", 0)) % 7
                cl = (day + timedelta(days=delta)).replace(hour=closed.get("hour", 0), minute=closed.get("minute", 0))
                if cl <= op:
                    cl += timedelta(days=1)
            if cl > start and op < end:
                windows.append(OpenWindow(start=op, end=cl))
    return windows, "CURRENT_NEXT_7_DAYS" if use_current else "REGULAR_ONLY"


def normalize(raw: dict, prefs: Preferences, *, details=False):
    if not raw.get("id") or not raw.get("location"):
        return None
    now = datetime.now(VN)
    windows, quality = opening_windows(raw, prefs, now) if details else ([], "MISSING")
    loc = raw["location"]
    raw_price = raw.get("priceRange", {})
    lo, hi = raw_price.get("startPrice", {}), raw_price.get("endPrice", {})
    price = Price()
    if lo.get("currencyCode") == hi.get("currencyCode") == "VND" and "units" in lo and "units" in hi:
        price = Price(minVnd=int(lo["units"]), maxVnd=int(hi["units"]), confidence="reference", source="google_places", fetchedAt=now)
    category = raw.get("primaryType", "attraction")
    attribution = "; ".join(a.get("provider", "") for a in raw.get("attributions", []))
    return Place(
        canonicalId=f"google:{raw['id']}", name=raw.get("displayName", {}).get("text", raw["id"]),
        category=category, location=Location(lat=loc["latitude"], lng=loc["longitude"]),
        address=raw.get("formattedAddress", ""), tags=TYPE_TAGS.get(category, ["explore"]),
        businessStatus=raw.get("businessStatus", "UNKNOWN"),
        openNow=raw.get("currentOpeningHours", {}).get("openNow"), openWindows=windows,
        openingHoursQuality=quality, hoursFetchedAt=now if details else None,
        rating=raw.get("rating"), ratingCount=raw.get("userRatingCount"), price=price,
        photos=[Photo(ref=p["name"], attributions=[a.get("displayName", "") for a in p.get("authorAttributions", [])]) for p in raw.get("photos", [])[:3]],
        reviewHighlights=[{"text": r.get("text", {}).get("text", ""), "author": r.get("authorAttribution", {}).get("displayName", ""), "sourceUrl": r.get("googleMapsUri")} for r in raw.get("reviews", [])[:5]],
        mapsUrl=raw.get("googleMapsUri"), dataStatus="live",
        sources=[Source(provider="google_places", fetchedAt=now, status="live", attribution="Google Maps" + (f"; {attribution}" if attribution else ""), url=raw.get("googleMapsUri"))],
    )


class GooglePlacesProvider:
    def __init__(self, http):
        self.http = http

    def headers(self, mask):
        return {"X-Goog-Api-Key": self.http.settings.google_maps_api_key, "X-Goog-FieldMask": mask}

    async def search(self, query: str, prefs: Preferences, center: Location | None = None):
        body = {"textQuery": query, "languageCode": "vi", "regionCode": "VN", "pageSize": 10}
        if center:
            body["locationBias"] = {"circle": {"center": {"latitude": center.lat, "longitude": center.lng}, "radius": min(50000, prefs.maxOneWayKm * 1000)}}
        raw = await self.http.request("POST", "https://places.googleapis.com/v1/places:searchText", headers=self.headers(SEARCH_MASK), json=body)
        return [p for row in raw.get("places", []) if (p := normalize(row, prefs))]

    async def resolve(self, text, prefs):
        choices = await self.search(text, prefs)
        if not choices:
            raise PlannerError("PLACE_NOT_FOUND", f"Không tìm thấy địa điểm: {text}.")
        # Never silently pick a similarly named POI for a hard must-visit constraint.
        return choices

    async def details(self, canonical_id: str, prefs: Preferences):
        if not canonical_id.startswith("google:") or not canonical_id[7:] or "/" in canonical_id[7:]:
            raise PlannerError("INVALID_PLACE_ID", "ID địa điểm Google không hợp lệ.", 422)
        raw = await self.http.request("GET", f"https://places.googleapis.com/v1/places/{quote(canonical_id[7:], safe='')}", headers=self.headers(DETAIL_MASK))
        return normalize(raw, prefs, details=True)

    async def hydrate(self, candidates, prefs):
        results = await asyncio.gather(*(self.details(p.canonicalId, prefs) for p in candidates), return_exceptions=True)
        return [p for p in results if isinstance(p, Place)], [str(p) for p in results if isinstance(p, Exception)]

    async def photo(self, ref):
        parts = ref.split("/")
        if len(parts) != 4 or parts[0] != "places" or parts[2] != "photos" or not all(parts):
            raise PlannerError("INVALID_PHOTO", "Photo resource không hợp lệ.", 422)
        return await self.http.request("GET", f"https://places.googleapis.com/v1/{quote(ref, safe='/')}/media", headers={"X-Goog-Api-Key": self.http.settings.google_maps_api_key}, params={"maxWidthPx": 900, "skipHttpRedirect": "true"})
