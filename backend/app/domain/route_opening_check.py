from dataclasses import dataclass
from datetime import datetime, timedelta

from app.schemas import Mode, Place, Preferences, RouteLeg, RouteMatrix

BUFFER_MINUTES = 5


async def pair_matrix(routes, origin_id: str, candidates: list[Place], prefs: Preferences, destination_id=None) -> RouteMatrix:
    """F. Fetch routes between shortlisted stops, including departure and return."""
    ids = list(dict.fromkeys([origin_id, destination_id or origin_id, *(place.canonicalId for place in candidates)]))
    return await routes.matrix(ids, ids, prefs.travelMode, prefs.startAt)


def has_provider_failure(*matrices: RouteMatrix) -> bool:
    return any((leg.fallbackInfo or {}).get("providerError") for matrix in matrices for leg in matrix.values())


def visit_window(place: Place, earliest: datetime, day_end: datetime) -> tuple[datetime, datetime] | None:
    duration = timedelta(minutes=place.visitDurationMinutes)
    for window in sorted(place.openWindows, key=lambda w: w.start):
        arrive = max(earliest, window.start)
        closing = min(window.end, day_end)
        if arrive + duration <= closing:
            return arrive, closing
    return None


def covering_slot(place: Place, earliest: datetime, day_end: datetime) -> datetime | None:
    slot = visit_window(place, earliest, day_end)
    return slot[0] if slot else None


def usable_leg(leg: RouteLeg | None, mode: Mode) -> bool:
    return (
        leg is not None and leg.routeStatus == "OK" and leg.mode == mode
        and leg.durationSeconds is not None and leg.distanceMeters is not None
    )


@dataclass
class VerifiedVisit:
    leg: RouteLeg
    return_leg: RouteLeg
    earliest: datetime
    arrive: datetime
    depart: datetime


async def verify_visit(
    routes, place: Place, prefs: Preferences, from_id: str, origin_id: str,
    departure: datetime, day_end: datetime, *, end_id: str | None = None,
    earliest_floor: datetime | None = None, preserve_departure: bool = False,
) -> tuple[VerifiedVisit | None, str | None]:
    """Check the actual route quotes and opening window for the full visit."""
    leg = await routes.quote(from_id, place.canonicalId, prefs.travelMode, departure)
    if not usable_leg(leg, prefs.travelMode):
        return None, None
    if from_id == origin_id and leg.distanceMeters > prefs.maxOneWayKm * 1000:
        return None, None
    earliest = departure + timedelta(seconds=leg.durationSeconds, minutes=BUFFER_MINUTES)
    if earliest_floor is not None and earliest < earliest_floor:
        earliest = earliest_floor
    arrive = covering_slot(place, earliest, day_end)
    if arrive is None:
        return None, f"Không ghé {place.name} ở khung này: không đủ giờ mở cửa cho toàn bộ lượt thăm."
    depart = arrive + timedelta(minutes=place.visitDurationMinutes)
    if not preserve_departure and arrive > earliest + timedelta(minutes=15):
        realistic_departure = max(
            departure,
            arrive - timedelta(seconds=leg.durationSeconds, minutes=BUFFER_MINUTES),
        )
        if realistic_departure > leg.departureTime:
            leg = leg.model_copy(update={"departureTime": realistic_departure})
    return_leg = await routes.quote(place.canonicalId, end_id or origin_id, prefs.travelMode, depart)
    if not usable_leg(return_leg, prefs.travelMode):
        return None, None
    return VerifiedVisit(leg, return_leg, earliest, arrive, depart), None
