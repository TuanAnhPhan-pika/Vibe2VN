import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.main import app
from app.providers.baolau import BaolauProvider
from app.schemas import TicketSearchRequest
from app.timezones import VN


def test_mock_ticket_cards_only_use_matching_fixtures():
    client = TestClient(app)
    payload = {
        "origin": "ho-chi-minh", "destination": "vung-tau", "mode": "bus",
        "departureDate": (datetime.now(VN).date() + timedelta(days=1)).isoformat(),
    }
    response = client.post("/api/trips/tickets", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["source"] == "fixture"
    assert len(result["offers"]) == 2
    assert all(offer["bookingUrl"] is None for offer in result["offers"])
    missing = client.post("/api/trips/tickets", json={**payload, "mode": "train"})
    assert missing.json() == {"source": "fixture", "offers": []}


async def test_baolau_offers_keep_verified_checkout_hosts_and_unknown_prices():
    request = TicketSearchRequest(origin="hanoi", destination="da-nang", mode="flight", departureDate="2026-12-10")
    departure = {
        "result_id": "route-1", "departs": "2026-12-10 06:40", "arrives": "2026-12-10 08:05",
        "duration_minutes": 85, "price_from": 0,
        "legs": [{"operator": "Vietnam Airlines", "from": "Nội Bài", "to": "Đà Nẵng", "service": "VN161"}],
    }

    def rpc(result):
        return {"result": {"content": [{"text": json.dumps(result)}]}}

    http = SimpleNamespace(request=AsyncMock(side_effect=[
        rpc({"departures": [departure, {**departure, "result_id": "route-2", "price_from": 1500000}]}),
        rpc({"booking_url": "https://www.baolau.com/results?departure=route-1"}),
        rpc({"booking_url": "https://www.baolau.com@other.example/results?departure=route-2"}),
    ]))
    offers = await BaolauProvider(http).search(request)
    assert len(offers) == 2
    assert offers[0].priceFromVnd is None
    assert offers[0].departureAt.utcoffset() == timedelta(hours=7)
    assert offers[0].service == "VN161"
    assert offers[0].bookingUrl == "https://www.baolau.com/results?departure=route-1"
    assert offers[1].priceFromVnd == 1500000
    assert offers[1].bookingUrl is None
    sent = [call.kwargs["json"]["params"] for call in http.request.await_args_list]
    assert sent[0]["arguments"]["mode"] == "plane"
    assert sent[1]["arguments"]["result_id"] == "route-1"
