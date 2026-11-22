import asyncio
import random
import httpx
from app.config import Settings
from app.errors import PlannerError


class ProviderHTTP:
    """Request-scoped connection pool and quota bound. No content cache."""
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(timeout=settings.provider_timeout_seconds)
        self.semaphore = asyncio.Semaphore(settings.provider_concurrency)

    async def close(self):
        await self.client.aclose()

    async def request(self, method, url, **kwargs):
        async with self.semaphore:
            for attempt in range(3):
                try:
                    response = await self.client.request(method, url, **kwargs)
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < 2:
                            retry_after = response.headers.get("Retry-After", "")
                            delay = min(float(retry_after), 3) if retry_after.isdigit() else 0.4 * 2 ** attempt
                            await asyncio.sleep(delay + random.uniform(0, 0.1))
                            continue
                    if response.is_error:
                        raise PlannerError("PROVIDER_ERROR", f"Nguồn dữ liệu trả lỗi {response.status_code}; hãy kiểm tra key, quota và quyền API.", 502)
                    return response.json()
                except (httpx.RequestError, ValueError) as exc:
                    if attempt == 2:
                        raise PlannerError("PROVIDER_UNAVAILABLE", "Không truy vấn được nguồn dữ liệu trong thời gian cho phép.", 503) from exc
                    await asyncio.sleep(0.4 * 2 ** attempt)
