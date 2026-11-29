import json
import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
PREFS = {"origin": "TP.HCM", "region": "Vũng Tàu", "startAt": "2026-11-23T07:00:00+07:00", "useDemoVideo": True}


def test_multipart_generate_and_provider_truth():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps(PREFS)})
    assert result.status_code == 200, result.text
    plan = result.json()
    assert plan['dataStatus'] == 'fixture'
    assert result.headers['cache-control'] == 'no-store'
    assert plan['days'][0]['returnLeg']['routeStatus'] == 'OK'
    assert client.get('/api/providers/status').json()['providers'][-1]['status'] == 'unavailable'


def test_chat_collects_and_validates_fields():
    draft = {}
    answers = [('origin', 'TP.HCM'), ('region', 'Vũng Tàu'), ('startAt', '23/11/2026 07:00'), ('days', '1 ngày'), ('travelMode', 'Ô tô'), ('budgetVnd', '1,5 triệu'), ('travelers', '2 người')]
    for field, answer in answers:
        result = client.post('/api/chat', json={'message': answer, 'draft': draft, 'field': field})
        assert result.status_code == 200, result.text
        data = result.json()
        draft = data['draft']
    assert data['readyToPlan'] and draft['budgetVnd'] == 1500000
    assert draft['startAt'].endswith('+07:00')
    assert draft['maxOneWayKm'] == 1500
    invalid = client.post('/api/chat', json={'message': '8 ngày', 'draft': {}, 'field': 'days'}).json()
    assert invalid['draft']['days'] is None


def test_distance_limit_uses_the_measured_destination_route():
    measured = client.post("/api/trips/distance", json={
        "origin": PREFS["origin"], "region": PREFS["region"], "travelMode": "DRIVE",
    })
    assert measured.status_code == 200, measured.text
    assert measured.json()["source"] == "fixture"
    minimum_meters = measured.json()["distanceMeters"]
    result = client.post("/api/analyze-and-plan", data={
        "preferences": json.dumps({**PREFS, "tripEnd": "destination", "maxOneWayKm": 100}),
    })
    assert result.status_code == 422, result.text
    assert result.json()["error"]["details"][0]["distanceMeters"] == minimum_meters


def test_chat_confirms_intercity_mode_and_local_start_time():
    draft = {"intercityMode": None, "origin": "TP.HCM"}

    def reply(message, field):
        nonlocal draft
        response = client.post("/api/chat", json={"message": message, "draft": draft, "field": field})
        assert response.status_code == 200, response.text
        data = response.json()
        draft = data["draft"]
        return data

    route = reply("Phú Quốc", "region")
    assert route["nextField"] == "intercityMode"
    assert route["readyToPlan"] is False
    assert "Bỏ qua" in route["suggestions"]
    assert draft["intercityMode"] is None
    flight = reply("Máy bay", "intercityMode")
    assert flight["nextField"] == "startAt"
    assert "bắt đầu tham quan" in flight["reply"]
    assert draft["origin"] == "TP.HCM" and draft["region"] == "Phú Quốc"
    assert draft["intercityMode"] == "flight" and draft["travelMode"] is None
    assert reply("Ngày mai", "startAt")["nextField"] == "startAt"
    assert draft["startAt"] is None
    assert reply("Ngày mai 13:30", "startAt")["nextField"] == "days"
    assert draft["startAt"].endswith("T13:30:00+07:00")
    travel = reply("2 ngày", "days")
    assert travel["nextField"] == "travelMode"
    assert "Khi tới nơi" in travel["reply"]
    reply("Xe máy", "travelMode")
    assert draft["intercityMode"] == "flight" and draft["travelMode"] == "TWO_WHEELER"
    assert draft["transport"]["method"] == "self"

    skipped = reply("Chưa chọn", "intercityMode")
    assert skipped["nextField"] == "budgetVnd"
    assert draft["intercityMode"] == "unspecified"
    assert draft["startAt"].endswith("T13:30:00+07:00")
    reply("2 triệu", "budgetVnd")
    assert reply("2 người", "travelers")["readyToPlan"]

    explicit = client.post("/api/chat", json={
        "message": "Phú Quốc bằng máy bay", "field": "region",
        "draft": {"origin": "TP.HCM", "intercityMode": None},
    }).json()
    assert explicit["draft"]["region"] == "Phú Quốc"
    assert explicit["draft"]["intercityMode"] == "flight"
    assert explicit["nextField"] == "startAt"


def test_intercity_answer_can_be_skipped_to_unlock_trip():
    route = client.post("/api/chat", json={
        "message": "Vũng Tàu", "field": "region",
        "draft": {
            "origin": "TP.HCM", "intercityMode": None, "startAt": "2026-11-23T13:30:00+07:00",
            "travelMode": "TWO_WHEELER", "days": 1, "budgetVnd": 2000000, "travelers": 2,
        },
    }).json()
    assert route["nextField"] == "intercityMode" and not route["readyToPlan"]
    skipped = client.post("/api/chat", json={
        "message": "Bỏ qua", "field": route["nextField"], "draft": route["draft"],
    }).json()
    assert skipped["draft"]["intercityMode"] == "unspecified"
    assert skipped["draft"]["startAt"].endswith("T13:30:00+07:00")
    assert skipped["nextField"] is None and skipped["readyToPlan"]
    self_drive = client.post("/api/chat", json={
        "message": "Đi ô tô", "field": route["nextField"], "draft": route["draft"],
    }).json()
    assert self_drive["draft"]["intercityMode"] == "self_drive"
    assert self_drive["draft"]["travelMode"] == "DRIVE"
    assert self_drive["nextField"] == "startAt"


@pytest.mark.parametrize("intercity_mode", ["bus", "unspecified"])
def test_intercity_plan_and_replan_route_only_at_destination(intercity_mode):
    prefs = {
        **PREFS, "intercityMode": intercity_mode, "tripEnd": "destination", "travelMode": "WALK",
        "maxOneWayKm": 0.1, "startAt": "2026-11-23T13:30:00+07:00",
    }
    response = client.post("/api/analyze-and-plan", data={"preferences": json.dumps(prefs)})
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["preferences"]["origin"] == "TP.HCM"
    assert plan["originPoint"]["id"] == plan["destinationPoint"]["id"] == "fixture:destination"
    assert plan["totals"]["distanceKm"] < 110
    day = plan["days"][0]
    assert day["stops"][0]["leg"]["fromPlaceId"] == "fixture:destination"
    assert day["stops"][0]["leg"]["departureTime"] >= prefs["startAt"]
    assert day["returnLeg"]["toPlaceId"] == "fixture:destination"

    revised = client.post("/api/replan", json={"plan": plan, "action": "set_mode", "travelMode": "TWO_WHEELER"})
    assert revised.status_code == 200, revised.text
    new_plan = revised.json()
    assert new_plan["preferences"]["intercityMode"] == intercity_mode
    assert new_plan["originPoint"]["id"] == "fixture:destination"
    assert new_plan["days"][0]["stops"][0]["leg"]["mode"] == "TWO_WHEELER"


def test_one_way_trip_keeps_vehicle_price_in_the_group_budget():
    prefs = {**PREFS, "tripEnd": "destination", "transport": {"method": "booked", "fareVnd": 340000, "extraVnd": 10000}}
    response = client.post("/api/trips/preview", json={"preferences": prefs, "placeIds": ["fixture:coffee"]})
    assert response.status_code == 200, response.text
    plan = response.json()
    day = plan["days"][0]
    assert day["endLeg"]["toPlaceId"] == plan["destinationPoint"]["id"]
    assert day["returnLeg"] is None and day["stops"]
    assert plan["totals"]["transportCostVnd"] == 350000

    response = client.post("/api/trips/preview", json={
        "preferences": {**prefs, "budgetHard": True, "budgetVnd": 300000},
        "placeIds": ["fixture:coffee"],
    })
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "TRANSPORT_ABOVE_BUDGET"


def test_transport_choice_in_chat_defaults_and_skips_kilometer_limit():
    first = client.post("/api/chat", json={
        "message": "Ô tô", "field": "travelMode",
        "draft": {"origin": "TP.HCM", "region": "Vũng Tàu", "startAt": "2026-11-28T07:00:00+07:00", "days": 1, "budgetVnd": 1500000, "travelers": 2},
    }).json()
    assert first["draft"]["transport"]["method"] == "self"
    assert first["nextField"] is None
    assert first["readyToPlan"] is True

    skip = client.post("/api/chat", json={
        "message": "Bỏ qua", "field": "startAt",
        "draft": {"origin": "TP.HCM", "region": "Đà Lạt"},
    }).json()
    assert skip["draft"]["startAt"] is not None
    assert skip["nextField"] == "days"


def test_self_managed_transport_is_outside_the_visit_budget():
    for transport in (
        {"method": "self"},
        {"method": "self", "fuelLitersPer100Km": 8, "fuelVndPerLiter": 25000, "extraVnd": 500000},
    ):
        response = client.post("/api/trips/preview", json={
            "preferences": {**PREFS, "tripEnd": "destination", "budgetHard": True, "budgetVnd": 170000,
                            "transport": transport},
            "placeIds": ["fixture:coffee"],
        })
        assert response.status_code == 200, response.text
        plan = response.json()
        assert plan["days"][0]["stops"]
        assert plan["totals"]["transportCostVnd"] is None
        assert plan["totals"]["costVndRange"] == [90000, 160000]
        assert not any("tiền đi xe" in warning for warning in plan["warnings"])


def test_invalid_preferences_timezone_and_unknown_must_visit():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'startAt': '2026-11-23T07:00:00'})})
    assert result.status_code == 422
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'mustVisit': ['AI invented cafe']})})
    assert result.status_code == 409
    assert result.json()['error']['code'] == 'UNRESOLVED_MUST_VISIT'


def test_required_video_and_demo_coverage():
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'useDemoVideo': False})})
    assert result.status_code == 200
    assert result.json()['videoSource']['kind'] == 'wishes'
    invalid = client.post('/api/chat', json={'message': 'test', 'draft': {'startAt': 'bad-date'}})
    assert invalid.status_code == 422
    result = client.post('/api/analyze-and-plan', data={'preferences': json.dumps({**PREFS, 'region': 'Hà Nội'})})
    assert result.status_code == 422


def test_enrich_and_preview_validate_provider_candidates():
    payload = {"preferences": PREFS, "placeIds": ["fixture:coffee", "fixture:closed", "fixture:missing"]}
    enriched = client.post("/api/places/enrich", json=payload).json()
    assert enriched["dataStatus"] == "fixture"
    assert enriched["unavailablePlaceIds"] == ["fixture:missing"]
    assert enriched["places"][0]["openWindows"]

    for path in ("/api/trips/preview", "/api/itinerary/optimize"):
        result = client.post(path, json=payload)
        assert result.status_code == 200, result.text
        plan = result.json()
        assert [place["canonicalId"] for place in plan["candidates"]] == ["fixture:coffee"]
        assert plan["days"][0]["stops"][0]["place"]["canonicalId"] == "fixture:coffee"
        assert any("fixture:missing" in warning for warning in plan["warnings"])

    invalid = client.get("/api/places/fixture:coffee/operational", params={"visitAt": "2026-11-23T07:00:00"})
    assert invalid.status_code == 422


def test_replan_replace_and_update_preferences_keeps_version_and_locks():
    payload = {"preferences": PREFS, "placeIds": ["fixture:coffee"]}
    plan = client.post("/api/trips/preview", json=payload).json()
    # Candidate present in the old plan but outside the initial schedule.
    candidates = client.post("/api/places/enrich", json={**payload, "placeIds": ["fixture:food"]}).json()["places"]
    plan["candidates"].extend(candidates)
    replaced = client.post("/api/replan", json={
        "plan": plan, "action": "replace", "placeId": "fixture:coffee", "replacementPlaceId": "fixture:food",
    })
    assert replaced.status_code == 200, replaced.text
    plan = replaced.json()
    assert plan["itineraryVersion"] == 2
    assert plan["changes"][-1]["type"] == "replace"
    assert plan["changes"][-1]["toPlaceId"] == "fixture:food"
    new_preferences = {**plan["preferences"], "dayEndHour": 18}
    updated = client.post("/api/replan", json={"plan": plan, "action": "update_preferences", "preferences": new_preferences})
    assert updated.status_code == 200, updated.text
    new_plan = updated.json()
    assert new_plan["itineraryVersion"] == 3
    stops = {stop["place"]["canonicalId"]: stop for day in new_plan["days"] for stop in day["stops"]}
    assert "fixture:coffee" not in stops
    assert stops["fixture:food"]["locked"]


def test_url_video_flows_keep_mock_and_source_metadata():
    url = "https://cdn.example.com/video.mp4?signature=private"
    response = client.post("/api/video/analyze", data={"videoUrl": url})
    assert response.status_code == 200, response.text
    analysis = response.json()
    assert analysis["videoSource"] == {"kind": "direct_url", "status": "fixture", "provider": None}
    assert [a["startSeconds"] for a in analysis["dna"]["activities"]] == [0, 8, 16]

    response = client.post("/api/analyze-and-plan", data={
        "preferences": json.dumps({**PREFS, "useDemoVideo": False}), "videoUrl": url,
    })
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["videoSource"] == analysis["videoSource"]
    assert "signature" not in response.text
    assert any(stop["matchedActivityIndex"] is not None for day in plan["days"] for stop in day["stops"])
    refreshed = client.post("/api/replan", json={"plan": plan, "action": "refresh"}).json()
    assert refreshed["videoSource"] == plan["videoSource"]


def test_video_source_validation_and_intent_contract():
    missing = client.post("/api/video/analyze", data={"videoUrl": "http://example.com/video.mp4"})
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "VIDEO_URL_INVALID"
    conflict = client.post("/api/video/analyze", data={"videoUrl": "https://example.com/video.mp4"},
                           files={"video": ("video.mp4", b"data", "video/mp4")})
    assert conflict.json()["error"]["code"] == "MULTIPLE_VIDEO_SOURCES"
    intent = client.post("/api/intents/parse", json={**PREFS, "wishes": "Ưu tiên biển; nhất định ghé quán A; không đến quán B"})
    assert intent.status_code == 200, intent.text
    assert intent.json() == {"soft_tags": ["sea"], "must_visit": ["quán A"], "avoid": ["quán B"]}
