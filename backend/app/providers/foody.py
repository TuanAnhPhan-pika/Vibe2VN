from datetime import datetime

from pydantic import Field, HttpUrl, TypeAdapter, ValidationError, model_validator

from app.errors import PlannerError
from app.schemas import Price, Schema, Source
from app.timezones import VN


class LicensedPrice(Schema):
    googlePlaceId: str
    minVnd: int = Field(ge=0)
    maxVnd: int = Field(ge=0)
    sourceUrl: HttpUrl

    @model_validator(mode="after")
    def valid_range(self):
        if self.minVnd > self.maxVnd:
            raise ValueError("Giá tối thiểu vượt giá tối đa.")
        return self


LICENSED_PRICES = TypeAdapter(list[LicensedPrice])


class FoodyProvider:
    """D. Supplement verified restaurant IDs with licensed per-person price data."""

    def __init__(self, settings, http=None):
        self.settings = settings
        self.http = http

    @property
    def configured(self):
        return bool(self.settings.foody_enabled and self.settings.foody_authorized and self.settings.foody_connector_url)

    def status(self):
        if self.settings.demo_provider or not self.configured:
            status, message = "unavailable", "Chưa bật connector Foody được cấp phép."
        else:
            status, message = "configured_unverified", "Connector Foody đã cấu hình. Giá và nguồn kiểm chứng hiển thị trên từng địa điểm."
        return {
            "provider": "foody", "status": status, "message": message,
            "enabled": self.settings.foody_enabled, "authorized": self.settings.foody_authorized,
        }

    async def enrich_prices(self, places, region) -> str | None:
        if not self.configured or not self.http:
            return None
        candidates = {p.canonicalId.removeprefix("google:"): p for p in places
                      if p.canonicalId.startswith("google:") and "food" in p.tags and p.price.maxVnd is None}
        if not candidates:
            return None
        token = self.settings.foody_connector_token
        try:
            raw = await self.http.request(
                "POST", self.settings.foody_connector_url,
                headers={"Authorization": f"Bearer {token}"} if token else {},
                json={"region": region, "googlePlaceIds": list(candidates)},
            )
            rows = LICENSED_PRICES.validate_python(raw.get("prices") if isinstance(raw, dict) else None)
        except (PlannerError, ValidationError):
            return "Một truy vấn Foody lỗi. Đang dùng dữ liệu giá Google nếu có."
        now = datetime.now(VN)
        for row in rows:
            place = candidates.pop(row.googlePlaceId, None)
            if place is None:
                continue
            url = str(row.sourceUrl)
            place.price = Price(minVnd=row.minVnd, maxVnd=row.maxVnd, confidence="reference", source="foody", fetchedAt=now)
            place.sources.append(Source(provider="foody", fetchedAt=now, status="live", attribution="Foody", url=url))
        return None
