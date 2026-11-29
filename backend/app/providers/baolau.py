import asyncio
import json
from datetime import datetime
from urllib.parse import urlsplit

from app.errors import PlannerError
from app.providers.http import ProviderHTTP
from app.schemas import TicketOffer, TicketSearchRequest
from app.timezones import VN

BAOLAU_MCP = "https://www.baolau.com/mcp"
MODES = {"flight": "plane", "train": "train", "bus": "bus", "ferry": "ferry"}
MAX_OFFERS = 3


def _normalize_offer(row: dict) -> TicketOffer | None:
    try:
        legs = row["legs"]
        operators = list(dict.fromkeys(leg["operator"].strip() for leg in legs))
        prices = row.get("price_from")
        price = prices if type(prices) is int and prices > 0 else None
        departure = datetime.fromisoformat(row["departs"])
        arrival = datetime.fromisoformat(row["arrives"])
        if not all(operators) or arrival <= departure:
            return None
        return TicketOffer(
            id=row["result_id"],
            operator=" · ".join(operators),
            service=legs[0].get("service") if len(legs) == 1 else None,
            departureStation=legs[0]["from"],
            arrivalStation=legs[-1]["to"],
            departureAt=departure if departure.tzinfo else departure.replace(tzinfo=VN),
            arrivalAt=arrival if arrival.tzinfo else arrival.replace(tzinfo=VN),
            durationMinutes=row["duration_minutes"],
            legs=len(legs),
            priceFromVnd=price,
        )
    except (KeyError, IndexError, AttributeError, TypeError, ValueError):
        return None


class BaolauProvider:
    def __init__(self, http: ProviderHTTP):
        self.http = http

    async def _call(self, name: str, arguments: dict) -> dict:
        response = await self.http.request(
            "POST", BAOLAU_MCP,
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": name, "arguments": arguments,
            }},
            retry_rate_limited=False, max_attempts=1,
        )
        try:
            result = response["result"]
            if result.get("isError"):
                raise ValueError()
            content = json.loads(result["content"][0]["text"])
            if not isinstance(content, dict):
                raise ValueError()
            return content
        except (KeyError, IndexError, AttributeError, TypeError, ValueError) as exc:
            raise PlannerError("TICKET_PROVIDER_UNAVAILABLE", "Baolau chưa trả kết quả tra vé cho yêu cầu này.", 502) from exc

    async def _add_booking_link(self, offer: TicketOffer, arguments: dict) -> None:
        try:
            response = await self._call("get_booking_link", {
                **arguments, "result_id": offer.id, "language": "vi",
            })
            url = response.get("booking_url")
            if isinstance(url, str):
                parsed = urlsplit(url)
                if parsed.scheme == "https" and parsed.netloc == "www.baolau.com":
                    offer.bookingUrl = url
        except (PlannerError, ValueError):
            return  # The search still returns the trip if a checkout link is unavailable.

    async def search(self, request: TicketSearchRequest) -> list[TicketOffer]:
        arguments = {
            "origin": request.origin, "destination": request.destination,
            "date": request.departureDate.isoformat(), "passengers": request.passengers,
        }
        result = await self._call("search_routes", {**arguments, "mode": MODES[request.mode], "currency": "VND"})
        departures = result.get("departures")
        if not isinstance(departures, list):
            raise PlannerError("TICKET_PROVIDER_UNAVAILABLE", "Baolau chưa trả danh sách chuyến hợp lệ.", 502)
        offers = []
        for item in departures:
            if offer := _normalize_offer(item):
                offers.append(offer)
                if len(offers) == MAX_OFFERS:
                    break
        await asyncio.gather(*(self._add_booking_link(offer, arguments) for offer in offers))
        return offers
