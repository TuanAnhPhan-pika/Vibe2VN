import base64
import math
import re
import time
import unicodedata
import urllib.parse

from app.config import Settings
from app.domain.geo_filter import is_airport_island, is_island_destination
from app.providers.serpapi_places import SerpApiPlaces
from app.schemas import (
    AffiliateOffer,
    BookingLink,
    Location,
    LuxuryTier,
    Preferences,
    StaySuggestion,
    TimelineBookingMilestone,
)

_ISLAND_HINTS = ("phu quoc", "con dao", "ly son", "phu quy", "cat ba", "nam du")
_HAIVAN_CORRIDORS = ("vung tau", "dien bien", "son la", "moc chau", "lai chau", "sapa", "sa pa")
_OTA_PATTERN = re.compile(r"\b(traveloka|agoda|booking|trip\.com|expedia|klook|mytour|ivivu)\b")
_STAY_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_STAY_CACHE_TTL_SECONDS = 3600.0


def _plain(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "").replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def _title_place(text: str) -> str:
    words = (text or "").strip().split()
    return " ".join(w if w.isupper() and len(w) >= 2 else (w[0].upper() + w[1:] if w else "") for w in words)


def accesstrade_deeplink(pub_id: str, campaign_id: str, target_url: str) -> str:
    """Build an ACCESSTRADE Deep Link v6 URL using Base64-encoded target URL."""
    encoded = base64.b64encode(target_url.encode("utf-8")).decode("ascii")
    url_enc = urllib.parse.quote(encoded, safe="")
    return f"https://go.isclix.com/deep_link/v6/{pub_id}/{campaign_id}?sub4=oneatweb&url_enc={url_enc}"


def classify_luxury_tier(prefs: Preferences) -> tuple[LuxuryTier, str]:
    """Map trip budget per person per day into a qualitative luxury tier without inventing prices."""
    per_person_day = prefs.budgetVnd / max(1, prefs.days * prefs.travelers)
    if per_person_day < 700_000:
        return "Tiết kiệm", "homestay nhà nghỉ"
    if per_person_day < 1_500_000:
        return "Cân bằng", "khách sạn 3 sao homestay đẹp"
    if per_person_day < 3_000_000:
        return "Thoải mái", "khách sạn 4 sao resort"
    return "Xa hoa", "khách sạn 5 sao resort cao cấp"


def _build_intercity_links(
    settings: Settings,
    mode: str,
    origin_plain: str,
    region_plain: str,
) -> list[BookingLink]:
    pub_id = settings.accesstrade_pub_id.strip()
    links: list[BookingLink] = []
    if mode == "flight":
        if pub_id and settings.accesstrade_traveloka_campaign_id:
            links.append(BookingLink(
                partner="Traveloka",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_traveloka_campaign_id, "https://www.traveloka.com/vi-vn/flight"),
            ))
        if pub_id and settings.accesstrade_trip_campaign_id:
            links.append(BookingLink(
                partner="Trip.com",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_trip_campaign_id, "https://vn.trip.com/flights/?locale=vi-vn"),
            ))
        if pub_id and settings.accesstrade_gotadi_campaign_id:
            links.append(BookingLink(
                partner="Gotadi",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_gotadi_campaign_id, "https://www.gotadi.com/du-lich/"),
            ))
        if pub_id and settings.accesstrade_bestprice_campaign_id:
            links.append(BookingLink(
                partner="BestPrice",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_bestprice_campaign_id, "https://www.bestprice.vn/ve-may-bay"),
            ))
    elif mode == "bus":
        if pub_id and settings.accesstrade_haivan_campaign_id and any(
            corridor in f"{origin_plain} {region_plain}" for corridor in _HAIVAN_CORRIDORS
        ):
            haivan_target = (
                "https://haivan.com/xe-khach/vung-tau/tan-son-nhat"
                if "vung tau" in f"{origin_plain} {region_plain}"
                else "https://haivan.com/"
            )
            links.append(BookingLink(
                partner="Hải Vân",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_haivan_campaign_id, haivan_target),
            ))
        if pub_id and settings.accesstrade_traveloka_campaign_id:
            links.append(BookingLink(
                partner="Traveloka",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_traveloka_campaign_id, "https://www.traveloka.com/vi-vn/bus-and-shuttle"),
            ))
    elif mode == "train":
        if pub_id and settings.accesstrade_trip_campaign_id:
            links.append(BookingLink(
                partner="Trip.com",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_trip_campaign_id, "https://vn.trip.com/trains/?locale=vi-vn"),
            ))
        if pub_id and settings.accesstrade_traveloka_campaign_id:
            links.append(BookingLink(
                partner="Traveloka",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_traveloka_campaign_id, "https://www.traveloka.com/vi-vn/"),
            ))
        if settings.klook_affiliate_url.strip():
            links.append(BookingLink(partner="Klook", label="Đặt vé", url=settings.klook_affiliate_url.strip()))
    elif mode == "ferry":
        if settings.klook_affiliate_url.strip():
            links.append(BookingLink(partner="Klook", label="Đặt vé", url=settings.klook_affiliate_url.strip()))
        if pub_id and settings.accesstrade_bestprice_campaign_id:
            links.append(BookingLink(
                partner="BestPrice",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_bestprice_campaign_id, "https://www.bestprice.vn/"),
            ))
        if pub_id and settings.accesstrade_traveloka_campaign_id:
            links.append(BookingLink(
                partner="Traveloka",
                label="Đặt vé",
                url=accesstrade_deeplink(pub_id, settings.accesstrade_traveloka_campaign_id, "https://www.traveloka.com/vi-vn/activities"),
            ))
    return links


def build_timeline_milestones(
    settings: Settings,
    prefs: Preferences,
    trip_distance_km: float | None = None,
) -> list[TimelineBookingMilestone]:
    """Build inline departure & arrival rental milestones; empty when self-driving."""
    transport_method = prefs.transport.method if prefs.transport else "self"
    intercity_mode = prefs.intercityTransport
    if intercity_mode == "self_drive":
        return []
    if intercity_mode is None and transport_method == "self":
        return []

    pub_id = settings.accesstrade_pub_id.strip()
    origin_plain = _plain(prefs.origin)
    region_plain = _plain(prefs.region)
    intercity = origin_plain != region_plain or (trip_distance_km or 0) > 25
    is_island = is_island_destination(prefs.region)
    milestones: list[TimelineBookingMilestone] = []

    origin_label = _title_place(prefs.origin)
    region_label = _title_place(prefs.region)
    if intercity:
        if intercity_mode in ("flight", "train", "bus", "ferry"):
            dep_links = _build_intercity_links(settings, intercity_mode, origin_plain, region_plain)
            if dep_links:
                if intercity_mode == "flight":
                    title = f"Đặt vé máy bay {origin_label} → {region_label}"
                    subtitle = "Chọn chuyến bay nội địa phù hợp khung giờ khởi hành"
                elif intercity_mode == "bus":
                    title = f"Đặt vé xe khách {origin_label} → {region_label}"
                    subtitle = "Xe ghế ngồi, giường nằm hoặc limousine khởi hành từ điểm đi"
                elif intercity_mode == "train":
                    title = f"Đặt vé tàu hỏa {origin_label} → {region_label}"
                    subtitle = "Kiểm tra giờ tàu Bắc–Nam hoặc tuyến địa phương phù hợp ngày khởi hành"
                else:
                    title = f"Vé tàu cao tốc / phà ra {region_label}"
                    subtitle = (
                        "Kiểm tra lịch tàu theo thời tiết/thủy triều tại cảng (Superdong, Phú Quốc Express…) hoặc đặt combo đưa đón"
                        if is_island and not is_airport_island(prefs.region)
                        else "Đặt vé tàu cao tốc / phà hoặc combo trung chuyển ra đảo"
                    )
                milestones.append(
                    TimelineBookingMilestone(
                        stage="departure",
                        category=intercity_mode,
                        title=title,
                        subtitle=subtitle,
                        links=dep_links,
                    )
                )
        elif transport_method != "self":
            dep_links: list[BookingLink] = []
            use_flight = (trip_distance_km or 0) >= 250 or is_island
            if use_flight and pub_id and settings.accesstrade_gotadi_campaign_id:
                dep_links.append(
                    BookingLink(
                        partner="Gotadi",
                        label="Đặt lịch",
                        url=accesstrade_deeplink(
                            pub_id,
                            settings.accesstrade_gotadi_campaign_id,
                            "https://www.gotadi.com/du-lich/",
                        ),
                    )
                )
            if pub_id and settings.accesstrade_haivan_campaign_id and any(
                corridor in f"{origin_plain} {region_plain}" for corridor in _HAIVAN_CORRIDORS
            ):
                haivan_target = (
                    "https://haivan.com/xe-khach/vung-tau/tan-son-nhat"
                    if "vung tau" in f"{origin_plain} {region_plain}"
                    else "https://haivan.com/"
                )
                dep_links.append(
                    BookingLink(
                        partner="Hải Vân",
                        label="Đặt lịch",
                        url=accesstrade_deeplink(pub_id, settings.accesstrade_haivan_campaign_id, haivan_target),
                    )
                )
            if pub_id and settings.accesstrade_traveloka_campaign_id:
                dep_links.append(
                    BookingLink(
                        partner="Traveloka",
                        label="Đặt lịch",
                        url=accesstrade_deeplink(
                            pub_id,
                            settings.accesstrade_traveloka_campaign_id,
                            "https://www.traveloka.com/vi-vn/bus-and-shuttle",
                        ),
                    )
                )
            if dep_links:
                milestones.append(
                    TimelineBookingMilestone(
                        stage="departure",
                        category="flight" if use_flight else "bus",
                        title=(
                            f"Vé máy bay / xe khách {origin_label} → {region_label}"
                            if use_flight
                            else f"Đặt vé xe khách {origin_label} → {region_label}"
                        ),
                        subtitle=(
                            "Chọn chuyến bay nội địa hoặc xe đường dài phù hợp giờ khởi hành"
                            if use_flight
                            else "Xe ghế ngồi, giường nằm hoặc limousine khởi hành từ điểm đi"
                        ),
                        links=dep_links,
                    )
                )

    if transport_method == "rental":
        rental_links: list[BookingLink] = []
        if pub_id and settings.accesstrade_traveloka_campaign_id:
            rental_links.append(
                BookingLink(
                    partner="Traveloka",
                    label="Đặt lịch",
                    url=accesstrade_deeplink(
                        pub_id,
                        settings.accesstrade_traveloka_campaign_id,
                        "https://www.traveloka.com/vi-vn/car-rental",
                    ),
                )
            )
        if settings.klook_affiliate_url.strip():
            rental_links.append(
                BookingLink(
                    partner="Klook",
                    label="Đặt lịch",
                    url=settings.klook_affiliate_url.strip(),
                )
            )
        if rental_links:
            is_bike = prefs.travelMode == "TWO_WHEELER"
            milestones.append(
                TimelineBookingMilestone(
                    stage="arrival_rental",
                    category="car_rental",
                    title=f"Thuê xe máy tại {prefs.region}" if is_bike else f"Thuê ô tô tại {prefs.region}",
                    subtitle=(
                        "Nhận xe máy (Honda / tay ga) ngay khi tới nơi để di chuyển theo lịch"
                        if is_bike
                        else "Nhận ô tô tự lái hoặc xe có tài xế theo ngày khi đến nơi"
                    ),
                    links=rental_links,
                )
            )

    return milestones


def _stay_booking_links(settings: Settings) -> list[BookingLink]:
    pub_id = settings.accesstrade_pub_id.strip()
    links: list[BookingLink] = []
    if pub_id and settings.accesstrade_traveloka_campaign_id:
        links.append(
            BookingLink(
                partner="Traveloka",
                label="Đặt lịch",
                url=accesstrade_deeplink(
                    pub_id,
                    settings.accesstrade_traveloka_campaign_id,
                    "https://www.traveloka.com/vi-vn/hotel",
                ),
            )
        )
    if pub_id and settings.accesstrade_trip_campaign_id:
        links.append(
            BookingLink(
                partner="Trip.com",
                label="Đặt lịch",
                url=accesstrade_deeplink(
                    pub_id,
                    settings.accesstrade_trip_campaign_id,
                    "https://vn.trip.com/hotels/?locale=vi-vn",
                ),
            )
        )
    if pub_id and settings.accesstrade_bestprice_campaign_id:
        links.append(
            BookingLink(
                partner="BestPrice",
                label="Đặt lịch",
                url=accesstrade_deeplink(
                    pub_id,
                    settings.accesstrade_bestprice_campaign_id,
                    "https://www.bestprice.vn/",
                ),
            )
        )
    return links


def _row_location(row: dict) -> Location | None:
    gps = row.get("gps_coordinates")
    if isinstance(gps, dict) and gps.get("latitude") is not None and gps.get("longitude") is not None:
        return Location(lat=float(gps["latitude"]), lng=float(gps["longitude"]))
    return None


def _approx_km(a: Location, b: Location) -> float:
    lat_km = (a.lat - b.lat) * 111.0
    lng_km = (a.lng - b.lng) * 111.0 * math.cos(math.radians((a.lat + b.lat) / 2))
    return math.hypot(lat_km, lng_km)


def _score_stay_row(row: dict, anchor: Location | None = None) -> tuple[float, list[str]]:
    rating = float(row.get("rating") or 0.0)
    reviews = int(row.get("reviews") or 0)
    haystack = _plain(f"{row.get('website', '')} {row.get('type', '')} {row.get('description', '')}")
    ota_hits = sorted({m.group(1).upper() if m.group(1) == "ota" else m.group(1).title() for m in _OTA_PATTERN.finditer(haystack)})
    ota_bonus = 0.6 if ota_hits else 0.0
    prox_bonus = 0.0
    if anchor is not None and (loc := _row_location(row)) is not None:
        prox_bonus = max(0.0, 1.5 - _approx_km(anchor, loc) / 8.0)
    score = rating * 2.0 + min(3.0, math.log1p(reviews) / math.log1p(1000) * 3.0) + ota_bonus + prox_bonus
    return score, ota_hits


def _build_stay_item(row: dict, prefs: Preferences, tier: LuxuryTier, booking_links: list[BookingLink], night_day: int) -> StaySuggestion:
    _, ota_hits = _score_stay_row(row)
    pid = row.get("place_id")
    maps_url = (
        f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(str(row.get('title')))}&query_place_id={pid}"
        if pid
        else row.get("link")
    )
    rating_val = row.get("rating")
    reviews_val = row.get("reviews")
    return StaySuggestion(
        name=str(row["title"]),
        address=str(row.get("address") or prefs.region),
        luxuryTier=tier,
        nightDay=night_day,
        rating=float(rating_val) if rating_val is not None else None,
        ratingCount=int(reviews_val) if reviews_val is not None else None,
        thumbnailUrl=row.get("thumbnail"),
        mapsUrl=maps_url,
        otaSignals=ota_hits,
        dataStatus="live",
        links=booking_links,
    )


async def search_stay_suggestions(
    settings: Settings,
    prefs: Preferences,
    serpapi: SerpApiPlaces | None,
    destination: Location | None = None,
    days: list | None = None,
) -> list[StaySuggestion]:
    """Search real accommodations matching the trip's luxury tier, varying per overnight night."""
    if prefs.days <= 1 and prefs.tripEnd != "destination":
        return []

    if days:
        overnight_days = [
            d.day for idx, d in enumerate(days)
            if idx < len(days) - 1 or prefs.tripEnd == "destination"
        ]
    else:
        total_nights = prefs.days if prefs.tripEnd == "destination" else max(1, prefs.days - 1)
        overnight_days = list(range(1, total_nights + 1))
    if not overnight_days:
        return []

    day_anchors: dict[int, Location | None] = {}
    if days:
        for d in days:
            day_anchors[d.day] = d.stops[-1].place.location if d.stops else destination

    tier, tier_query = classify_luxury_tier(prefs)
    booking_links = _stay_booking_links(settings)

    if settings.demo_provider:
        return [
            StaySuggestion(
                name=f"MOCK · Lưu trú hạng {tier} {prefs.region} (Đêm {day_num})",
                address=f"Trung tâm {prefs.region} (dữ liệu mẫu)",
                luxuryTier=tier,
                nightDay=day_num,
                rating=4.6,
                ratingCount=240,
                otaSignals=["Traveloka", "Trip.com"],
                dataStatus="fixture",
                links=booking_links,
            )
            for day_num in overnight_days
        ]

    cache_key = (settings.serp_provider, _plain(prefs.region), tier)
    now = time.monotonic()
    cached = _STAY_CACHE.get(cache_key)
    rows: list[dict] = []
    if cached and now - cached[0] < _STAY_CACHE_TTL_SECONDS:
        rows = cached[1]
    elif serpapi is not None and settings.active_serp_keys:
        params: dict = {
            "engine": "google_maps",
            "type": "search",
            "q": f"{tier_query} {prefs.region}",
        }
        if destination is not None:
            params["ll"] = f"@{destination.lat:.4f},{destination.lng:.4f},13z"
        data = await serpapi.request(**params)
        raw = [r for r in (data.get("local_results") or []) if isinstance(r, dict) and r.get("title")]
        if raw:
            _STAY_CACHE[cache_key] = (now, raw)
            rows = raw

    if rows:
        preferred = [r for r in rows if float(r.get("rating") or 0.0) >= 4.0]
        if len(preferred) < len(overnight_days) * 2:
            preferred = rows
        unused = list(preferred)
        suggestions: list[StaySuggestion] = []
        for day_num in overnight_days:
            anchor = day_anchors.get(day_num, destination)
            pool = unused if unused else preferred
            picked = sorted(pool, key=lambda r: _score_stay_row(r, anchor)[0], reverse=True)[:2]
            for row in picked:
                suggestions.append(_build_stay_item(row, prefs, tier, booking_links, day_num))
                if row in unused:
                    unused.remove(row)
        return suggestions

    if booking_links:
        return [
            StaySuggestion(
                name=f"Chỗ nghỉ hạng {tier} tại {prefs.region}",
                address=prefs.region,
                luxuryTier=tier,
                nightDay=day_num,
                dataStatus="partial",
                links=booking_links,
            )
            for day_num in overnight_days
        ]
    return []


def build_affiliate_offers(
    settings: Settings,
    prefs: Preferences,
    trip_distance_km: float | None = None,
) -> list[AffiliateOffer]:
    """Generate ticket & combo affiliate offers (transport & stays are placed inline on timeline)."""
    offers: list[AffiliateOffer] = []
    pub_id = settings.accesstrade_pub_id.strip()

    region_label = _title_place(prefs.region)
    if settings.klook_affiliate_url.strip():
        offers.append(
            AffiliateOffer(
                category="ticket",
                partner="Klook",
                title=f"Vé tham quan & tour {region_label}",
                subtitle="Vé tham quan, tour & trải nghiệm",
                url=settings.klook_affiliate_url.strip(),
            )
        )

    if pub_id and settings.accesstrade_bestprice_campaign_id:
        offers.append(
            AffiliateOffer(
                category="ticket",
                partner="BestPrice",
                title=f"Combo du lịch {region_label}",
                subtitle="Combo vé + khách sạn & tour trọn gói",
                url=accesstrade_deeplink(
                    pub_id,
                    settings.accesstrade_bestprice_campaign_id,
                    "https://www.bestprice.vn/",
                ),
            )
        )

    return offers
