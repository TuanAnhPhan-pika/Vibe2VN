import asyncio
import math
from datetime import datetime

from app.errors import PlannerError
from app.providers.geoapify_places import API
from app.schemas import Location, RouteLeg
from app.timezones import VN

MODES = {"DRIVE": "drive", "TWO_WHEELER": "motorcycle", "WALK": "walk"}


def route_leg(origin, target, mode, departure, data=None):
    distance = data.get("distance") if data else None
    duration = data.get("time") if data else None
    valid = all(isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value >= 0 for value in (distance, duration))
    return RouteLeg(
        fromPlaceId=origin, toPlaceId=target, mode=mode, departureTime=departure,
        distanceMeters=math.ceil(distance) if valid else None, durationSeconds=duration if valid else None,
        routeStatus="OK" if valid else "NO_ROUTE", source="geoapify_routes", fetchedAt=datetime.now(VN),
    )


def route_geometry(feature):
    geometry = feature.get("geometry") or {}
    if geometry.get("type") != "MultiLineString":
        return None
    lines = []
    for line in geometry.get("coordinates") or []:
        points = []
        for point in line:
            if not isinstance(point, list) or len(point) < 2:
                return None
            lng, lat = point[:2]
            if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)) or not (-90 <= lat <= 90 and -180 <= lng <= 180):
                return None
            points.append(Location(lat=lat, lng=lng))
        if len(points) >= 2:
            lines.append(points)
    return lines or None


class GeoapifyRoutesProvider:
    def __init__(self, http, places):
        self.http = http
        self.places = places
        self._quote_cache = {}

    async def matrix(self, origins, destinations, mode, departure):
        matrix = {(a, b): route_leg(a, b, mode, departure) for a in origins for b in destinations}
        if not matrix:
            return matrix
        needed = list(dict.fromkeys([*origins, *destinations]))
        resolved = await asyncio.gather(*(self.places.coordinate(pid) for pid in needed), return_exceptions=True)
        coordinates = {pid: position for pid, position in zip(needed, resolved, strict=True)
                       if position is not None and not isinstance(position, Exception)}
        source_ids = [pid for pid in origins if pid in coordinates]
        target_ids = [pid for pid in destinations if pid in coordinates]
        if not source_ids or not target_ids:
            error = next((item for item in resolved if isinstance(item, PlannerError)), None)
            if error:
                raise error
            return matrix

        def points(ids):
            return [{"location": [coordinates[pid].lng, coordinates[pid].lat]} for pid in ids]

        raw = await self.http.request("POST", API + "/v1/routematrix",
            params={"apiKey": self.http.settings.geoapify_api_key},
            json={"mode": MODES[mode], "sources": points(source_ids), "targets": points(target_ids)},
        )
        for i, row in enumerate(raw.get("sources_to_targets") or []):
            for j, cell in enumerate(row):
                if cell is None:
                    continue
                start, end = cell.get("source_index", i), cell.get("target_index", j)
                if 0 <= start < len(source_ids) and 0 <= end < len(target_ids):
                    a, b = source_ids[start], target_ids[end]
                    matrix[a, b] = route_leg(a, b, mode, departure, cell)
        return matrix

    async def quote(self, origin, destination, mode, departure):
        key = (origin, destination, mode)
        if cached := self._quote_cache.get(key):
            return cached.model_copy(update={"departureTime": departure})
        start, end = await asyncio.gather(self.places.coordinate(origin), self.places.coordinate(destination))
        if start is None or end is None:
            return route_leg(origin, destination, mode, departure)
        raw = await self.http.request("GET", API + "/v1/routing", params={
            "apiKey": self.http.settings.geoapify_api_key,
            "waypoints": f"{start.lat},{start.lng}|{end.lat},{end.lng}",
            "mode": MODES[mode], "units": "metric",
        })
        features = raw.get("features") or []
        feature = features[0] if features else {}
        leg = route_leg(origin, destination, mode, departure, feature.get("properties"))
        if leg.routeStatus == "OK":
            leg.geometry = route_geometry(feature)
        self._quote_cache[key] = leg
        return leg
