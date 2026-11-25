from datetime import datetime, timezone

from app.errors import PlannerError
from app.schemas import RouteLeg

MATRIX_MASK = "originIndex,destinationIndex,status,condition,distanceMeters,duration,staticDuration,fallbackInfo"


def waypoint(place_id):
    return {"waypoint": {"placeId": place_id.removeprefix("google:")}}


def parse_matrix(rows, origins, destinations, mode, departure, fetched_at=None):
    # Prepopulate missing elements as NO_ROUTE. Response order is not guaranteed.
    result = {(a, b): RouteLeg(fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure, source="google_routes", fetchedAt=fetched_at) for a in origins for b in destinations}
    for row in rows:
        i, j = row.get("originIndex", 0), row.get("destinationIndex", 0)
        if not (0 <= i < len(origins) and 0 <= j < len(destinations)):
            continue
        valid = row.get("condition") == "ROUTE_EXISTS" and row.get("status", {}).get("code", 0) == 0
        if not valid or "duration" not in row or "distanceMeters" not in row:
            continue
        result[origins[i], destinations[j]] = RouteLeg(
            fromPlaceId=origins[i], toPlaceId=destinations[j], mode=mode, departureTime=departure,
            distanceMeters=row["distanceMeters"], durationSeconds=float(row["duration"].removesuffix("s")),
            routeStatus="OK", source="google_routes", trafficAware=False, fallbackInfo=row.get("fallbackInfo"), fetchedAt=fetched_at,
        )
    return result


class GoogleRoutesProvider:
    def __init__(self, http):
        self.http = http
        self._quote_cache = {}

    async def matrix(self, origins, destinations, mode, departure):
        # Each request <= configured billable element cap, also below the address/ID limit.
        max_elements = self.http.settings.max_matrix_elements
        result = {}
        errors = []
        successful_batches = 0
        height = min(10, max_elements)
        for oi in range(0, len(origins), height):
            origin_batch = origins[oi:oi + height]
            width = max(1, min(20, max_elements // len(origin_batch)))
            for di in range(0, len(destinations), width):
                dest_batch = destinations[di:di + width]
                body = {"origins": [waypoint(p) for p in origin_batch], "destinations": [waypoint(p) for p in dest_batch], "travelMode": mode}
                # Traffic-unaware matrix guides ordering; final legs are quoted at actual departure.
                if mode in ("DRIVE", "TWO_WHEELER"):
                    body["routingPreference"] = "TRAFFIC_UNAWARE"
                try:
                    rows = await self.http.request("POST", "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix", json=body, headers={"X-Goog-Api-Key": self.http.settings.google_maps_api_key, "X-Goog-FieldMask": MATRIX_MASK})
                except PlannerError as exc:
                    errors.append(exc)
                    unavailable = parse_matrix([], origin_batch, dest_batch, mode, departure)
                    for leg in unavailable.values():
                        leg.fallbackInfo = {"providerError": exc.code}
                    result.update(unavailable)
                else:
                    successful_batches += 1
                    result.update(parse_matrix(rows, origin_batch, dest_batch, mode, departure, datetime.now(timezone.utc)))
        if errors and not successful_batches:
            raise errors[0]
        return result

    async def quote(self, origin, destination, mode, departure):
        now = datetime.now(timezone.utc)
        traffic_aware = mode in ("DRIVE", "TWO_WHEELER") and departure > now
        key = (origin, destination, mode, departure if traffic_aware else None)
        if cached := self._quote_cache.get(key):
            return cached.model_copy(update={"departureTime": departure})
        body = {"origin": waypoint(origin)["waypoint"], "destination": waypoint(destination)["waypoint"], "travelMode": mode, "computeAlternativeRoutes": False}
        if traffic_aware:
            body.update(routingPreference="TRAFFIC_AWARE", departureTime=departure.isoformat())
        raw = await self.http.request("POST", "https://routes.googleapis.com/directions/v2:computeRoutes", json=body, headers={"X-Goog-Api-Key": self.http.settings.google_maps_api_key, "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline,fallbackInfo"})
        fetched_at = datetime.now(timezone.utc)
        routes = raw.get("routes", [])
        if not routes or "duration" not in routes[0] or "distanceMeters" not in routes[0]:
            leg = RouteLeg(fromPlaceId=origin, toPlaceId=destination, mode=mode, departureTime=departure, source="google_routes", fetchedAt=fetched_at)
        else:
            route = routes[0]
            leg = RouteLeg(
                fromPlaceId=origin, toPlaceId=destination, mode=mode, departureTime=departure,
                distanceMeters=route["distanceMeters"], durationSeconds=float(route["duration"].removesuffix("s")),
                routeStatus="OK", source="google_routes", trafficAware=traffic_aware and not raw.get("fallbackInfo"),
                fallbackInfo=raw.get("fallbackInfo"), fetchedAt=fetched_at,
                encodedPolyline=route.get("polyline", {}).get("encodedPolyline"),
            )
        self._quote_cache[key] = leg
        return leg
