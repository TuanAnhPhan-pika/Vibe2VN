from app.schemas import RouteLeg

MATRIX_MASK = "originIndex,destinationIndex,status,condition,distanceMeters,duration,staticDuration,fallbackInfo"


def waypoint(place_id):
    return {"waypoint": {"placeId": place_id.removeprefix("google:")}}


def parse_matrix(rows, origins, destinations, mode, departure):
    # Prepopulate missing elements as NO_ROUTE. Response order is not guaranteed.
    result = {(a, b): RouteLeg(fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure, source="google_routes") for a in origins for b in destinations}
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
            routeStatus="OK", source="google_routes", trafficAware=False, fallbackInfo=row.get("fallbackInfo"),
        )
    return result


class GoogleRoutesProvider:
    def __init__(self, http):
        self.http = http

    async def matrix(self, origins, destinations, mode, departure):
        # Each request <= configured billable element cap, also below the address/ID limit.
        max_elements = self.http.settings.max_matrix_elements
        result = {}
        for oi in range(0, len(origins), 10):
            origin_batch = origins[oi:oi + 10]
            width = max(1, min(20, max_elements // len(origin_batch)))
            for di in range(0, len(destinations), width):
                dest_batch = destinations[di:di + width]
                body = {"origins": [waypoint(p) for p in origin_batch], "destinations": [waypoint(p) for p in dest_batch], "travelMode": mode}
                # Traffic-unaware matrix guides ordering; final legs are quoted at actual departure.
                if mode in ("DRIVE", "TWO_WHEELER"):
                    body["routingPreference"] = "TRAFFIC_UNAWARE"
                rows = await self.http.request("POST", "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix", json=body, headers={"X-Goog-Api-Key": self.http.settings.google_maps_api_key, "X-Goog-FieldMask": MATRIX_MASK})
                result.update(parse_matrix(rows, origin_batch, dest_batch, mode, departure))
        return result

    async def quote(self, origin, destination, mode, departure):
        body = {"origin": waypoint(origin)["waypoint"], "destination": waypoint(destination)["waypoint"], "travelMode": mode, "computeAlternativeRoutes": False}
        if mode in ("DRIVE", "TWO_WHEELER"):
            body.update(routingPreference="TRAFFIC_AWARE", departureTime=departure.isoformat())
        raw = await self.http.request("POST", "https://routes.googleapis.com/directions/v2:computeRoutes", json=body, headers={"X-Goog-Api-Key": self.http.settings.google_maps_api_key, "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.legs.duration,routes.legs.distanceMeters,fallbackInfo"})
        routes = raw.get("routes", [])
        if not routes:
            return RouteLeg(fromPlaceId=origin, toPlaceId=destination, mode=mode, departureTime=departure, source="google_routes")
        route = routes[0]
        if "duration" not in route or "distanceMeters" not in route:
            return RouteLeg(fromPlaceId=origin, toPlaceId=destination, mode=mode, departureTime=departure, source="google_routes")
        return RouteLeg(fromPlaceId=origin, toPlaceId=destination, mode=mode, departureTime=departure, distanceMeters=route["distanceMeters"], durationSeconds=float(route["duration"].removesuffix("s")), routeStatus="OK", source="google_routes", trafficAware=mode in ("DRIVE", "TWO_WHEELER") and not raw.get("fallbackInfo"), fallbackInfo=raw.get("fallbackInfo"))
