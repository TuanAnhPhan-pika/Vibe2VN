from datetime import datetime
from unittest.mock import AsyncMock
import httpx
import pytest
from app.config import Settings
from app.errors import PlannerError
from app.providers.demo import DemoProvider
from app.providers.foody import FoodyProvider
from app.providers.http import ProviderHTTP
from app.providers.google_places import VN, opening_windows
from app.providers.google_routes import GoogleRoutesProvider
from app.schemas import Preferences, Price


async def test_429_retries_are_bounded_and_fail_truthfully():
    provider = ProviderHTTP(Settings())
    calls = 0
    async def handle(request):
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={'Retry-After': '0'}, json={'error': 'quota'})
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    try:
        with pytest.raises(PlannerError) as error:
            await provider.request('POST', 'https://example.com/api', json={})
        assert calls == 3 and error.value.code == 'PROVIDER_ERROR'
    finally:
        await provider.close()


async def test_503_names_provider_and_uses_bounded_backoff(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr("app.providers.http.asyncio.sleep", sleep)
    provider = ProviderHTTP(Settings())
    await provider.client.aclose()
    provider.client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(503, json={"error": "overloaded"})
    ))
    try:
        with pytest.raises(PlannerError, match="Gemini.*HTTP 503") as error:
            await provider.request("POST", "https://generativelanguage.googleapis.com/test")
        assert error.value.details == [{"provider": "Gemini", "upstreamStatus": 503}]
        assert [int(call.args[0]) for call in sleep.await_args_list] == [2, 4]
    finally:
        await provider.close()


def test_current_week_closed_does_not_fall_back_to_regular_hours():
    start = datetime(2026, 11, 23, 7, tzinfo=VN)
    prefs = Preferences(origin='TP.HCM', region='Vũng Tàu', startAt=start)
    raw = {'currentOpeningHours': {'periods': [], 'openNow': False}, 'regularOpeningHours': {'periods': [{'open': {'day': 1, 'hour': 7}, 'close': {'day': 1, 'hour': 20}}]}}
    windows, quality = opening_windows(raw, prefs, start)
    assert windows == [] and quality == 'CURRENT_NEXT_7_DAYS'


async def test_matrix_retains_success_when_a_bounded_batch_fails():
    class StubHTTP:
        settings = Settings(max_matrix_elements=1)
        request = AsyncMock(side_effect=[
            [{"condition": "ROUTE_EXISTS", "duration": "120s", "distanceMeters": 300}],
            PlannerError("PROVIDER_ERROR", "Quota", 502),
        ])

    provider = GoogleRoutesProvider(StubHTTP())
    start = datetime(2026, 11, 23, 7, tzinfo=VN)
    matrix = await provider.matrix(["google:a", "google:b"], ["google:c"], "TWO_WHEELER", start)
    assert matrix["google:a", "google:c"].fetchedAt is not None
    missing = matrix["google:b", "google:c"]
    assert missing.routeStatus == "NO_ROUTE" and missing.durationSeconds is None
    assert missing.fallbackInfo == {"providerError": "PROVIDER_ERROR"}
    for request in provider.http.request.await_args_list:
        payload = request.kwargs["json"]
        assert payload["travelMode"] == "TWO_WHEELER"
        assert len(payload["origins"]) * len(payload["destinations"]) == 1


async def test_licensed_foody_enriches_only_verified_google_ids_with_missing_prices():
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=datetime(2026, 11, 23, 7, tzinfo=VN))
    restaurant = (await DemoProvider().search(prefs))[2]
    restaurant.canonicalId = "google:restaurant"
    restaurant.price = Price()
    http = AsyncMock()
    http.request.return_value = {"prices": [
        {"googlePlaceId": "unrelated", "minVnd": 1, "maxVnd": 10, "sourceUrl": "https://example.com/unrelated"},
        {"googlePlaceId": "restaurant", "minVnd": 80_000, "maxVnd": 150_000, "sourceUrl": "https://example.com/restaurant"},
    ]}
    settings = Settings(demo_provider=False, foody_enabled=True, foody_connector_url="https://example.com/connector")
    assert await FoodyProvider(settings, http).enrich_prices([restaurant], prefs.region) is None
    http.request.assert_not_called()
    provider = FoodyProvider(settings.model_copy(update={"foody_authorized": True}), http)
    assert await provider.enrich_prices([restaurant], prefs.region) is None
    assert restaurant.price.maxVnd == 150_000 and restaurant.price.source == "foody"
    assert restaurant.sources[-1].provider == "foody"
