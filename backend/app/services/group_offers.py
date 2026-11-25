import asyncio
import math
from datetime import datetime, time, timedelta

from app.domain.group_matching import match_package, viator_term
from app.errors import PlannerError
from app.providers.place_evidence import number, words
from app.providers.viator import product_url, summary_fields
from app.schemas import GroupOffer, Location, OpenWindow, Place, Source
from app.timezones import VN


def leashed_distance(place, location):
    center = location.get("center") or {}
    lat, lng = number(center.get("latitude")), number(center.get("longitude"))
    if lat is None or lng is None:
        return math.inf
    return 111_320 * math.hypot(place.location.lat - lat,
                               (place.location.lng - lng) * math.cos(math.radians(lat)))


def package_duration(detail, *, timed_only):
    itinerary = detail.get("itinerary") or {}
    duration = itinerary.get("duration") or {}
    value = duration.get("fixedDurationInMinutes")
    if not value:
        lower, upper = duration.get("variableDurationFromMinutes"), duration.get("variableDurationToMinutes")
        if timed_only:
            value = upper
        elif isinstance(lower, int) and isinstance(upper, int):
            steps = [(item.get("duration") or {}).get("fixedDurationInMinutes") for item in itinerary.get("itineraryItems") or []
                     if not item.get("passByWithoutStopping") and item.get("admissionIncluded") == "YES"]
            value = min(upper, max(lower, sum(step for step in steps if isinstance(step, int))))
    return value if isinstance(value, int) and 10 <= value <= 720 else None


def open_from_schedule(schedule, option, duration, prefs, *, timed_only=False):
    windows = set()
    for offset in range(prefs.days):
        day = prefs.startAt.astimezone(VN).date() + timedelta(days=offset)
        date = day.isoformat()
        weekday = day.strftime("%A").upper()
        for item in schedule.get("bookableItems") or []:
            if item.get("productOptionCode") != option:
                continue
            for season in item.get("seasons") or []:
                if not season.get("startDate") or date < season["startDate"] or date > (season.get("endDate") or "9999-12-31"):
                    continue
                records = [row for row in season.get("pricingRecords") or [] if weekday in (row.get("daysOfWeek") or [])]
                if not records:
                    continue
                for record in records:
                    if date in {x.get("date") for x in record.get("unavailableDates") or []}:
                        continue
                    for entry in record.get("timedEntries") or []:
                        if date not in {x.get("date") for x in entry.get("unavailableDates") or []}:
                            start = datetime.combine(day, time.fromisoformat(entry["startTime"]), VN)
                            windows.add((start, start + timedelta(minutes=duration)))
                if timed_only or any(row.get("timedEntries") for row in records):
                    continue
                if any(date in {x.get("date") for x in row.get("unavailableDates") or []} for row in records):
                    continue
                for row in season.get("operatingHours") or []:
                    if row.get("dayOfWeek") == weekday:
                        for hours in row.get("operatingHours") or []:
                            start = datetime.combine(day, time.fromisoformat(hours["opensAt"]), VN)
                            end = datetime.combine(day, time.fromisoformat(hours["closesAt"]), VN)
                            if end - start >= timedelta(minutes=duration):
                                windows.add((start, end))
    return [OpenWindow(start=start, end=end) for start, end in sorted(windows)]


async def gather_group_offers(viator, dna, prefs, selected):
    if not dna.groups or not viator.configured or not selected:
        return [], []
    offers, packages = [], []
    try:
        async with asyncio.timeout(20):
            region = words(prefs.region).removeprefix("thanh pho ").removeprefix("tinh ")
            destinations = await viator.search(region, "DESTINATIONS", 6)
            destination = next((row.get("id") for row in destinations
                                if words(row.get("name")) == region), None)
            if destination is None:
                return offers, packages
            for index, group in enumerate(dna.groups[:4]):
                try:
                    found = await viator.search(viator_term(group, dna), "PRODUCTS", 4, destination)
                    details = await asyncio.gather(
                        *(viator.details(row["productCode"]) for row in found if row.get("productCode")),
                        return_exceptions=True,
                    )
                    summaries = {str(row.get("productCode")): row for row in found}
                    for detail in details:
                        if not isinstance(detail, dict):
                            continue
                        matched, verified, meeting = match_package(detail, group, dna, prefs.wishes)
                        url = product_url(detail.get("productUrl"))
                        code = detail.get("productCode")
                        if not matched or not url or not code or not detail.get("title"):
                            continue
                        locations = await viator.locations([meeting]) if meeting else {}
                        location = locations.get(meeting) or {}
                        if not location or min(leashed_distance(place, location) for place in selected) > 15_000:
                            # A product returned for a port can actually run in a different city.
                            continue
                        price_type = (detail.get("pricingInfo") or {}).get("type")
                        offer = GroupOffer(groupIndex=index, title=detail["title"], url=url, source="Viator",
                                           matchedIndices=matched, status="verified" if verified else "partial",
                                           priceUnit={"PER_PERSON": "person", "UNIT": "group", "PER_GROUP": "group"}.get(price_type, "unknown"),
                                           note="Có bằng chứng cho các bước bắt buộc trong cùng gói." if verified else
                                           "Gói này chỉ có bằng chứng cho một phần hoặc chưa xác nhận được bối cảnh chung.",
                                           **summary_fields(summaries.get(str(code), {})))
                        offers.append(offer)
                        if not verified or any(package.groupOffer.groupIndex == index for package in packages):
                            continue
                        package = await build_package(viator, detail, code, offer, location, prefs,
                                                      timed_only=group.scope == "same_service")
                        if package is not None:
                            packages.append(package)
                except (PlannerError, ValueError, KeyError):
                    continue
    except (PlannerError, TimeoutError):
        pass
    return offers, packages


async def build_package(viator, detail, code, offer, location, prefs, *, timed_only=False):
    center, address = location.get("center") or {}, location.get("address") or {}
    lat, lng = number(center.get("latitude")), number(center.get("longitude"))
    duration = package_duration(detail, timed_only=timed_only)
    options = detail.get("productOptions") or []
    booking = detail.get("bookingRequirements") or {}
    if (lat is None or lng is None or address.get("countryCode") != "VN" or
            not duration or len(options) != 1 or prefs.budgetHard or
            not booking.get("minTravelersPerBooking", 1) <= prefs.travelers <= booking.get("maxTravelersPerBooking", 0)):
        offer.note += " Cần kiểm tra điểm hẹn, khung giờ hoặc giá trước khi xếp vào lịch."
        return
    schedule = await viator.schedule(code)
    windows = open_from_schedule(schedule, options[0]["productOptionCode"], duration, prefs, timed_only=timed_only)
    if not windows:
        offer.note += " Chưa có khung giờ phù hợp từ nhà cung cấp."
        return
    now = datetime.now(VN)
    return Place(
        canonicalId=f"viator:{code}:{offer.groupIndex}", name=location.get("name") or offer.title,
        category="experience_package", location=Location(lat=lat, lng=lng),
        address=", ".join(str(address[key]) for key in ("street", "administrativeArea") if address.get(key)),
        openWindows=windows, openingHoursQuality="REGULAR_ONLY", hoursFetchedAt=now,
        businessStatus="OPERATIONAL", visitDurationMinutes=duration, groupOffer=offer, dataStatus="live",
        sources=[Source(provider="viator", status="live", fetchedAt=now,
                        attribution="Viator · lịch gói tham khảo", url=offer.url)],
    )
