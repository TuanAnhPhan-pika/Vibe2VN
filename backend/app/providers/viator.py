from urllib.parse import quote

import httpx

from app.providers.place_evidence import number


class ViatorProvider:
    """Read public-facing package content using the account's affiliate access."""

    def __init__(self, http):
        self.http = http

    @property
    def configured(self):
        return bool(self.http.settings.viator_api_key and not self.http.settings.demo_provider)

    async def request(self, path, body=None):
        headers = {"exp-api-key": self.http.settings.viator_api_key,
                   "Accept": "application/json;version=2.0", "Accept-Language": "en-US"}
        return await self.http.request(
            "POST" if body is not None else "GET", f"https://api.viator.com/partner/{path}",
            headers=headers, timeout=6, **({"json": body} if body is not None else {}),
        )

    async def search(self, term, kind, count, destination=None):
        body = {"searchTerm": term, "currency": "VND", "searchTypes": [
            {"searchType": kind, "pagination": {"start": 1, "count": count}},
        ]}
        if destination:
            body["productFiltering"] = {"destination": str(destination)}
        result = await self.request("search/freetext", body)
        return result.get(kind.lower(), {}).get("results", [])

    async def details(self, code):
        return await self.request(f"products/{quote(code, safe='')}")

    async def schedule(self, code):
        return await self.request(f"availability/schedules/{quote(code, safe='')}")

    async def locations(self, refs):
        result = await self.request("locations/bulk", {"locations": list(dict.fromkeys(refs))})
        return {row["reference"]: row for row in result.get("locations", []) if row.get("reference")}


def summary_fields(summary):
    pricing = summary.get("pricing") or {}
    amount = number((pricing.get("summary") or {}).get("fromPrice"))
    reviews = summary.get("reviews") or {}
    rating, count = number(reviews.get("combinedAverageRating")), number(reviews.get("totalReviews"))
    return {
        "startingPriceVnd": round(amount) if pricing.get("currency") == "VND" and amount is not None and amount >= 0 else None,
        "rating": rating if rating is not None and 0 <= rating <= 5 else None,
        "ratingCount": int(count) if count is not None and count >= 0 and count.is_integer() else None,
    }


def product_url(value):
    try:
        url = httpx.URL(value)
    except (TypeError, httpx.InvalidURL):
        return None
    return str(url) if url.scheme == "https" and url.host in {"www.viator.com", "viator.com"} else None
