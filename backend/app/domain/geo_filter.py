import asyncio
from dataclasses import dataclass

from app.domain.route_opening_check import usable_leg
from app.config import Settings
from app.errors import PlannerError
from app.schemas import Location, Place, Preferences, RouteMatrix, TripDistance, TripPoint, uses_intercity_transport

ROAD_FILTER_LABELS = {
    "BUSINESS_NOT_OPERATIONAL": "địa điểm đã đóng cửa hoặc ngừng hoạt động",
    "NO_ROUTE": "không tìm được tuyến cho phương tiện đã chọn",
    "OUTSIDE_MAX_KM": "vượt giới hạn quãng đường một chiều",
}


@dataclass(frozen=True)
class GeoOrigin:
    place_id: str
    location: Location | None


@dataclass(frozen=True)
class TripRoute:
    origin: TripPoint
    destination: TripPoint
    distance: TripDistance | None


def require_maps(settings: Settings):
    if settings.demo_provider or settings.maps_configured:
        return
    if settings.map_provider == "geoapify":
        raise PlannerError("GEOAPIFY_NOT_CONFIGURED", "Chưa cấu hình GEOAPIFY_API_KEY.", 503)
    if settings.map_provider == "goong":
        raise PlannerError("GOONG_NOT_CONFIGURED", "Chưa cấu hình GOONG_API_KEY.", 503)
    raise PlannerError("GOOGLE_NOT_CONFIGURED", "Chưa cấu hình GOOGLE_MAPS_API_KEY.", 503)


def validate_place_id(place_id: str, settings: Settings) -> None:
    prefix, separator, identifier = place_id.partition(":")
    if not separator or prefix != settings.map_provider or not identifier or "/" in identifier:
        raise PlannerError("INVALID_PLACE_ID", f"ID địa điểm cần thuộc nguồn {settings.map_provider}.", 422)


class GeoFilter:
    """C. Resolve the point of origin and retrieve road distances for eligibility."""

    def __init__(self, settings: Settings, places, demo, routes):
        self.settings = settings
        self.places = places
        self.demo = demo
        self.routes = routes

    async def resolve_origin(self, prefs: Preferences, *, qualified: bool = True) -> GeoOrigin:
        if uses_intercity_transport(prefs.intercityMode):
            destination = await self.resolve_destination(prefs)
            return GeoOrigin(destination.id, destination.location)
        if self.settings.demo_provider:
            self.demo.validate_context(prefs)
            return GeoOrigin(self.demo.origin_id, None)
        require_maps(self.settings)
        query = f"{prefs.origin}, Việt Nam" if qualified and self.settings.map_provider == "google" else prefs.origin
        origin = (await self.places.resolve(query, prefs))[0]
        return GeoOrigin(origin.canonicalId, origin.location)

    async def resolve_destination(self, prefs: Preferences) -> TripPoint:
        if self.settings.demo_provider:
            self.demo.validate_context(prefs)
            return TripPoint(id=self.demo.destination_id, name=prefs.region, location=Location(lat=10.3459, lng=107.0831))
        require_maps(self.settings)
        query = f"{prefs.region}, Việt Nam" if self.settings.map_provider == "google" else prefs.region
        place = (await self.places.resolve(query, prefs))[0]
        return TripPoint(id=place.canonicalId, name=prefs.region, location=place.location)

    async def resolve_trip(self, prefs: Preferences) -> TripRoute:
        if uses_intercity_transport(prefs.intercityMode):
            destination = await self.resolve_destination(prefs)
            return TripRoute(destination, destination, None)
        if self.settings.demo_provider:
            self.demo.validate_context(prefs)
            origin = TripPoint(id=self.demo.origin_id, name=prefs.origin, location=Location(lat=10.7769, lng=106.7009))
            destination = TripPoint(id=self.demo.destination_id, name=prefs.region,
                                    location=Location(lat=10.3459, lng=107.0831))
        else:
            require_maps(self.settings)
            places = await asyncio.gather(*(
                self.places.resolve(f"{name}, Việt Nam" if self.settings.map_provider == "google" else name, prefs)
                for name in (prefs.origin, prefs.region)
            ))
            origin, destination = (
                TripPoint(id=rows[0].canonicalId, name=name, location=rows[0].location)
                for name, rows in zip((prefs.origin, prefs.region), places, strict=True)
            )
        if origin.id == destination.id:
            source = "fixture" if self.settings.demo_provider else f"{self.settings.map_provider}_routes"
            distance = TripDistance(distanceMeters=0, durationSeconds=0, source=source)
        else:
            matrix = await self.routes.matrix([origin.id], [destination.id], prefs.travelMode, prefs.startAt)
            leg = matrix.get((origin.id, destination.id))
            if not usable_leg(leg, prefs.travelMode):
                raise PlannerError("DESTINATION_ROUTE_UNAVAILABLE",
                                   "Chưa xác minh được tuyến đường tới điểm đến bằng phương tiện này.", 422)
            distance = TripDistance(distanceMeters=leg.distanceMeters, durationSeconds=leg.durationSeconds, source=leg.source)
        return TripRoute(origin, destination, distance)

    async def origin_matrix(self, origin_id: str, candidates: list[Place], prefs: Preferences, *, destination_id: str | None = None) -> RouteMatrix:
        origins = [origin_id]
        if (
            destination_id
            and destination_id != origin_id
            and len(candidates) * 2 <= self.settings.max_matrix_elements
        ):
            origins.append(destination_id)
        return await self.routes.matrix(
            origins, [place.canonicalId for place in candidates], prefs.travelMode, prefs.startAt
        )


def filter_by_road(
    candidates: list[Place], origin_id: str, matrix: RouteMatrix, prefs: Preferences, locked: set[str],
    *, destination_id: str | None = None,
) -> tuple[list[Place], list[str]]:
    valid, warnings = [], []
    intercity = uses_intercity_transport(prefs.intercityMode)
    limit = prefs.road_limit_meters
    for place in candidates:
        leg = matrix.get((origin_id, place.canonicalId))
        reason = None
        has_open_data = place.canonicalId.startswith(("geoapify:", "goong:")) and place.businessStatus == "UNKNOWN"
        if place.businessStatus != "OPERATIONAL" and not has_open_data:
            reason = "BUSINESS_NOT_OPERATIONAL"
        elif not leg or leg.routeStatus != "OK" or leg.distanceMeters is None or leg.durationSeconds is None or leg.mode != prefs.travelMode:
            reason = "NO_ROUTE"
        elif limit is not None and leg.distanceMeters > limit:
            reason = "OUTSIDE_MAX_KM"
        if reason:
            if place.canonicalId in locked:
                hints = {
                    "OUTSIDE_MAX_KM": "Bấm Sửa điều kiện để tăng giới hạn quãng đường một chiều (km) hoặc bỏ khóa điểm này.",
                    "NO_ROUTE": "Bấm Sửa điều kiện để đổi phương tiện tham quan." if intercity else "Bấm Sửa điều kiện để đổi phương tiện (ví dụ sang Ô tô hoặc Xe máy) hoặc đổi điểm xuất phát gần điểm đến hơn.",
                    "BUSINESS_NOT_OPERATIONAL": "Địa điểm này hiện đã đóng cửa hoặc ngừng hoạt động; hãy bấm Sửa điều kiện để bỏ khóa và chọn điểm khác.",
                }
                raise PlannerError(
                    "MUST_VISIT_CONFLICT",
                    f"Điểm bắt buộc “{place.name}” không thể xếp vì {ROAD_FILTER_LABELS[reason]}.",
                    409,
                    [{"placeId": place.canonicalId, "name": place.name, "reason": reason}],
                    action_hint=hints.get(reason),
                )
            warnings.append(f"Bỏ qua {place.name} vì {ROAD_FILTER_LABELS[reason]}.")
        else:
            place.distanceFromOriginMeters = leg.distanceMeters
            if destination_id and usable_leg(dest_leg := matrix.get((destination_id, place.canonicalId)), prefs.travelMode):
                place.distanceFromDestinationMeters = dest_leg.distanceMeters
            valid.append(place)
    return valid, warnings
