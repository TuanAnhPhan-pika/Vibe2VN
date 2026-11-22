from datetime import datetime
from unittest.mock import AsyncMock
import httpx
import pytest
from app.config import Settings
from app.errors import PlannerError
from app.providers.http import ProviderHTTP
from app.providers.google_places import VN, opening_windows
from app.schemas import Preferences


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


def test_current_week_closed_does_not_fall_back_to_regular_hours():
    start = datetime(2026, 11, 23, 7, tzinfo=VN)
    prefs = Preferences(origin='TP.HCM', region='Vũng Tàu', startAt=start)
    raw = {'currentOpeningHours': {'periods': [], 'openNow': False}, 'regularOpeningHours': {'periods': [{'open': {'day': 1, 'hour': 7}, 'close': {'day': 1, 'hour': 20}}]}}
    windows, quality = opening_windows(raw, prefs, start)
    assert windows == [] and quality == 'CURRENT_NEXT_7_DAYS'
