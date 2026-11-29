import json
from datetime import datetime, time, timedelta
from pathlib import Path
from app.errors import PlannerError
from app.schemas import ExperienceDNA, Location, OpenWindow, Place, Price, RouteLeg, Source, TicketOffer, TicketSearchRequest, VideoActivity
from app.timezones import VN

# Synthetic test data, never reported as measured road distances or live Google data.
DISTANCE_KM = [112, 115, 116, 118, 121, 114]
MODES = {"DRIVE": [112, 116, 118, 121, 125, 114], "TWO_WHEELER": [155, 161, 164, 170, 175, 158], "WALK": [1500, 1550, 1600, 1620, 1670, 1550]}
PAIR_KM = [[0,3,4,6,8,2],[3,0,2,4,6,1],[4,2,0,3,5,2],[6,4,3,0,2,3],[8,6,5,2,0,5],[2,1,2,3,5,0]]
PAIR_MIN = {"DRIVE": 3, "TWO_WHEELER": 4, "WALK": 15}


def demo_tickets(request: TicketSearchRequest) -> list[TicketOffer]:
    rows = json.loads((Path(__file__).parents[1] / "fixtures/tickets.json").read_text(encoding="utf-8"))
    route = next((row for row in rows if (row["origin"], row["destination"], row["mode"]) ==
                  (request.origin, request.destination, request.mode)), None)
    if route is None:
        return []
    offers = []
    for index, hour in enumerate((7, 10)):
        departure = datetime.combine(request.departureDate, time(hour, 15), VN)
        duration = route["minutes"] + index * 10
        offers.append(TicketOffer(
            id=f"mock-{index + 1}", operator=f"Chuyến minh họa {index + 1}",
            departureStation=route["from"], arrivalStation=route["to"],
            departureAt=departure, arrivalAt=departure + timedelta(minutes=duration),
            durationMinutes=duration, legs=1, priceFromVnd=route["priceVnd"] + index * 20000,
        ))
    return offers


class DemoProvider:
    origin_id = "fixture:origin"
    destination_id = "fixture:destination"

    def __init__(self):
        self.rows = json.loads((Path(__file__).parents[1] / "fixtures/places.json").read_text(encoding="utf-8"))
        self.ids = [f"fixture:{p['id']}" for p in self.rows]

    def validate_context(self, prefs):
        import unicodedata
        def plain(s):
            return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c)).replace("đ", "d")
        origin, region = plain(prefs.origin), plain(prefs.region)
        if not any(t in origin for t in ("hcm", "ho chi minh", "sai gon")) or "vung tau" not in region:
            raise PlannerError("DEMO_COVERAGE", "Bộ dữ liệu mẫu chỉ hỗ trợ TP.HCM → Vũng Tàu. Bật Google API để tìm vùng khác.", 422)

    async def search(self, prefs):
        self.validate_context(prefs)
        now, start = datetime.now(VN), prefs.startAt.astimezone(VN)
        result = []
        for row in self.rows:
            windows = [OpenWindow(start=(start + timedelta(days=i)).replace(hour=row["hours"][0], minute=0, second=0, microsecond=0), end=(start + timedelta(days=i)).replace(hour=row["hours"][1], minute=0, second=0, microsecond=0)) for i in range(prefs.days)]
            price = Price(minVnd=row["price"][0], maxVnd=row["price"][1], confidence="fixture", source="fixture", fetchedAt=now) if row["price"] else Price()
            result.append(Place(canonicalId=f"fixture:{row['id']}", name=row["name"], category=row["category"], location=Location(lat=row["lat"], lng=row["lng"]), address="Vũng Tàu · địa điểm giả lập", tags=row["tags"], businessStatus=row.get("businessStatus", "OPERATIONAL"), openingHoursQuality="UNVERIFIED", openWindows=windows, hoursFetchedAt=now, price=price, sources=[Source(provider="fixture", fetchedAt=now, status="fixture", attribution="Dữ liệu giả lập VIBE2VN")], dataStatus="fixture", visitDurationMinutes=row["visit"]))
        return result

    async def matrix(self, origins, destinations, mode, departure):
        return {(a, b): await self.quote(a, b, mode, departure) for a in origins for b in destinations}

    async def quote(self, a, b, mode, departure):
        if a == b:
            km, minutes = 0, 0
        elif {a, b} == {self.origin_id, self.destination_id}:
            km, minutes = 110, MODES[mode][0]
        elif self.destination_id in (a, b) and (place := b if a == self.destination_id else a) in self.ids:
            km = PAIR_KM[0][self.ids.index(place)] + 1
            minutes = km * PAIR_MIN[mode]
        elif a == self.origin_id and b in self.ids:
            idx = self.ids.index(b)
            km, minutes = DISTANCE_KM[idx], MODES[mode][idx]
        elif b == self.origin_id and a in self.ids:
            idx = self.ids.index(a)
            km, minutes = DISTANCE_KM[idx], MODES[mode][idx]
        elif a in self.ids and b in self.ids:
            km = PAIR_KM[self.ids.index(a)][self.ids.index(b)]
            minutes = km * PAIR_MIN[mode]
        else:
            return RouteLeg(fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure, source="fixture")
        return RouteLeg(fromPlaceId=a, toPlaceId=b, mode=mode, departureTime=departure, distanceMeters=km*1000, durationSeconds=minutes*60, routeStatus="OK", source="fixture")


def demo_dna():
    return ExperienceDNA(
        scenes=["Biển", "Cà phê", "Dạo bộ"], mood=["thư giãn", "chậm rãi"],
        activityTags=["sea", "cafe", "nature"], aestheticTags=["quiet", "slow"],
        unknowns=["DNA minh họa, chưa phân tích nội dung video của bạn."], confidence=0.0,
        activities=[
            VideoActivity(name="Ngắm biển", startSeconds=0, endSeconds=8, features=["Bờ biển yên tĩnh"], tags=["sea", "quiet"]),
            VideoActivity(name="Uống cà phê", startSeconds=8, endSeconds=16, features=["Quán ven biển"], tags=["cafe", "sea"]),
            VideoActivity(name="Dạo bộ", startSeconds=16, endSeconds=24, features=["Đường dạo gần thiên nhiên"], tags=["nature", "explore"]),
        ],
    )
