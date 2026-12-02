import asyncio
import math
from datetime import datetime

from app.errors import PlannerError
from app.providers.cache import BoundedTTLCache
from app.providers.goong_places import goong_request
from app.schemas import Location, RouteLeg
from app.timezones import VN

MODES = {"DRIVE": "car", "TWO_WHEELER": "bike", "WALK": "bike"}
WALK_MAX_LEG_METERS = 15_000
WALK_SPEED_MPS = 1.25  # 4.5 km/h
_MATRIX_CACHE = BoundedTTLCache(maxsize=1024, ttl_seconds=1800)
_QUOTE_CACHE = BoundedTTLCache(maxsize=1024, ttl_seconds=1800)


def _haversine_road_estimate(a: Location, b: Location, mode: str = "DRIVE") -> tuple[int, float]:
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lng, b.lat, b.lng))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    meters = max(100, math.ceil(2 * 6_371_000 * math.asin(min(1.0, math.sqrt(h))) * 1.3))
    speed_mps = WALK_SPEED_MPS if mode == "WALK" else (30_000 / 3600)
    seconds = max(60.0, round(meters / speed_mps, 1))
    return meters, seconds


def decode_polyline(encoded: str) -> list[Location] | None:
    if not isinstance(encoded, str) or not encoded:
        return None
    points: list[Location] = []
    index = lat = lng = 0
    length = len(encoded)
    try:
        while index < length:
            for coord in (0, 1):
                shift = result = 0
                while True:
                    b = ord(encoded[index]) - 63
                    index += 1
                    result |= (b & 0x1F) << shift
                    shift += 5
                    if b < 0x20:
                        break
                delta = ~(result >> 1) if (result & 1) else (result >> 1)
                if coord == 0:
                    lat += delta
                else:
                    lng += delta
            points.append(Location(lat=lat / 1e5, lng=lng / 1e5))
    except IndexError:
        return None
    return points if len(points) >= 2 else None


def route_leg(origin: str, target: str, mode: str, departure: datetime, element: dict | None = None) -> RouteLeg:
    ok = isinstance(element, dict) and element.get("status") == "OK"
    distance = (element.get("distance") or {}).get("value") if ok else None
    duration = (element.get("duration") or {}).get("value") if ok else None
    valid = all(
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
        for value in (distance, duration)
    )
    if valid and mode == "WALK":
        if distance > WALK_MAX_LEG_METERS:
            valid = False
        elif distance > 0:
            duration = max(60.0, round(float(distance) / WALK_SPEED_MPS, 1))
    elif valid and mode == "TWO_WHEELER" and distance > 30_000 and duration > 0:
        speed_kmh = (distance / duration) * 3.6
        if speed_kmh < 40.0:
            duration = min(float(duration), round(distance / (42_000 / 3600), 1))
    return RouteLeg(
        fromPlaceId=origin,
        toPlaceId=target,
        mode=mode,
        departureTime=departure,
        distanceMeters=math.ceil(distance) if valid else None,
        durationSeconds=float(duration) if valid else None,
        routeStatus="OK" if valid else "NO_ROUTE",
        source="goong_routes",
        fetchedAt=datetime.now(VN),
    )


class GoongRoutesProvider:
    def __init__(self, http, places):
        self.http = http
        self.places = places
        self._quote_cache: dict[tuple[str, str, str], RouteLeg] = {}

    def _scope(self) -> str:
        return getattr(self.http.settings, "goong_api_key", "") or "default"

    async def matrix(self, origins: list[str], destinations: list[str], mode: str, departure: datetime) -> dict[tuple[str, str], RouteLeg]:
        matrix = {(a, b): route_leg(a, b, mode, departure) for a in origins for b in destinations}
        vehicle = MODES.get(mode)
        if not matrix or not vehicle:
            return matrix
        scope = self._scope()
        now = datetime.now(VN)
        uncached_pairs = False
        for a in origins:
            for b in destinations:
                if a == b:
                    matrix[a, b] = RouteLeg(
                        fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure,
                        distanceMeters=0, durationSeconds=0.0, routeStatus="OK", source="goong_routes", fetchedAt=now,
                    )
                elif cached := _MATRIX_CACHE.get((scope, a, b, mode)):
                    matrix[a, b] = RouteLeg(
                        fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure,
                        distanceMeters=cached[0], durationSeconds=cached[1], routeStatus="OK",
                        source="goong_routes", fetchedAt=now,
                    )
                else:
                    uncached_pairs = True
        if not uncached_pairs:
            return matrix

        needed = list(dict.fromkeys([*origins, *destinations]))
        resolved = await asyncio.gather(*(self.places.coordinate(pid) for pid in needed), return_exceptions=True)
        coordinates = {
            pid: pos
            for pid, pos in zip(needed, resolved, strict=True)
            if pos is not None and not isinstance(pos, Exception)
        }
        source_ids = [pid for pid in origins if pid in coordinates]
        target_ids = [pid for pid in destinations if pid in coordinates]
        if not source_ids or not target_ids:
            error = next((item for item in resolved if isinstance(item, PlannerError)), None)
            if error:
                raise error
            return matrix

        # All-pairs matrix (pair_matrix) is only used for ordering; use local road-adjusted estimates
        # instead of firing N×N DistanceMatrix calls, while keeping Direction quotes real.
        if len(origins) == len(destinations) > 2 and set(origins) == set(destinations):
            for a in source_ids:
                for b in target_ids:
                    if a != b and matrix[a, b].routeStatus != "OK":
                        meters, seconds = _haversine_road_estimate(coordinates[a], coordinates[b], mode=mode)
                        ok_walk = mode != "WALK" or meters <= WALK_MAX_LEG_METERS
                        matrix[a, b] = RouteLeg(
                            fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure,
                            distanceMeters=meters if ok_walk else None,
                            durationSeconds=seconds if ok_walk else None,
                            routeStatus="OK" if ok_walk else "NO_ROUTE",
                            source="goong_routes", fetchedAt=now,
                        )
            return matrix

        # Goong DistanceMatrix only supports a single origin per request (pipe-separated origins return HTTP 400).
        # Also, if even one destination in a batch cannot be snapped to a road, Goong returns HTTP 400 NOT_FOUND
        # for the entire batch; binary-splitting isolates the unroutable POI so valid POIs still succeed.
        async def _query_batch(src: str, targets: list[str]) -> None:
            if not targets:
                return
            try:
                raw = await goong_request(
                    self.http,
                    "/DistanceMatrix",
                    {
                        "origins": f"{coordinates[src].lat},{coordinates[src].lng}",
                        "destinations": "|".join(f"{coordinates[pid].lat},{coordinates[pid].lng}" for pid in targets),
                        "vehicle": vehicle,
                    },
                )
            except PlannerError as exc:
                status = exc.details[0].get("upstreamStatus") if exc.details else None
                if status == 400:
                    if len(targets) == 1:
                        # Single destination is unroutable on Goong (NOT_FOUND); keep it as NO_ROUTE.
                        return
                    mid = len(targets) // 2
                    await _query_batch(src, targets[:mid])
                    await _query_batch(src, targets[mid:])
                    return
                raise
            rows = raw.get("rows") or []
            elements = (rows[0].get("elements") or []) if rows else []
            for j, element in enumerate(elements):
                if j >= len(targets):
                    break
                leg = route_leg(src, targets[j], mode, departure, element)
                matrix[src, targets[j]] = leg
                if leg.routeStatus == "OK" and leg.distanceMeters is not None and leg.durationSeconds is not None:
                    _MATRIX_CACHE[(scope, src, targets[j], mode)] = (leg.distanceMeters, leg.durationSeconds)
                    _MATRIX_CACHE.setdefault((scope, targets[j], src, mode), (leg.distanceMeters, leg.durationSeconds))

        batches: list[tuple[str, list[str]]] = []
        for src in source_ids:
            uncached_targets = [
                b for b in target_ids
                if src != b and matrix[src, b].routeStatus != "OK"
            ]
            for start in range(0, len(uncached_targets), 25):
                batches.append((src, uncached_targets[start:start + 25]))
        if batches:
            await asyncio.gather(*(_query_batch(src, batch) for src, batch in batches))
        return matrix

    async def quote(self, origin: str, destination: str, mode: str, departure: datetime) -> RouteLeg:
        key = (origin, destination, mode)
        scope_key = (self._scope(), origin, destination, mode)
        if cached := (self._quote_cache.get(key) or _QUOTE_CACHE.get(scope_key)):
            return cached.model_copy(update={"departureTime": departure})
        vehicle = MODES.get(mode)
        if not vehicle:
            return route_leg(origin, destination, mode, departure)
        start, end = await asyncio.gather(self.places.coordinate(origin), self.places.coordinate(destination))
        if start is None or end is None:
            return route_leg(origin, destination, mode, departure)
        raw = await goong_request(
            self.http,
            "/Direction",
            {
                "origin": f"{start.lat},{start.lng}",
                "destination": f"{end.lat},{end.lng}",
                "vehicle": vehicle,
            },
        )
        routes = raw.get("routes") or []
        route = routes[0] if routes else {}
        legs = route.get("legs") or []
        first_leg = legs[0] if legs else None
        element = {"status": "OK", **first_leg} if isinstance(first_leg, dict) else None
        leg = route_leg(origin, destination, mode, departure, element)
        if leg.routeStatus == "OK":
            points_str = (route.get("overview_polyline") or {}).get("points")
            if isinstance(points_str, str) and points_str:
                leg.encodedPolyline = points_str
                if decoded := decode_polyline(points_str):
                    leg.geometry = [decoded]
        self._quote_cache[key] = leg
        if leg.routeStatus == "OK":
            _QUOTE_CACHE[scope_key] = leg
        return leg
