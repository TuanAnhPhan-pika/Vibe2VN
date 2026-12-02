import asyncio
import logging
import random
import httpx
from app.config import Settings
from app.errors import PlannerError

logger = logging.getLogger(__name__)
PROVIDER_NAMES = {
    "generativelanguage.googleapis.com": "Gemini",
    "api.geoapify.com": "Geoapify",
    "rsapi.goong.io": "Goong",
    "places.googleapis.com": "Google Places",
    "routes.googleapis.com": "Google Routes",
    "api.openai.com": "OpenAI",
    "api.groq.com": "Groq",
    "serpapi.com": "SerpApi",
    "google.serper.dev": "Serper",
    "api.search.brave.com": "Brave Search",
    "api.viator.com": "Viator",
}


class ProviderHTTP:
    """Request-scoped connection pool and quota bound. No content cache."""
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(timeout=settings.provider_timeout_seconds)
        self.semaphore = asyncio.Semaphore(settings.provider_concurrency)

    async def close(self):
        await self.client.aclose()

    async def request(self, method, url, *, retry_rate_limited=True, max_attempts=3, **kwargs):
        provider = PROVIDER_NAMES.get(httpx.URL(url).host, "Nguồn dữ liệu")
        attempts = max(1, max_attempts)
        async with self.semaphore:
            for attempt in range(attempts):
                try:
                    response = await self.client.request(method, url, **kwargs)
                    if (retry_rate_limited and response.status_code == 429) or response.status_code >= 500:
                        if attempt + 1 < attempts:
                            retry_after = response.headers.get("Retry-After", "")
                            delay = (2 if response.status_code == 503 else 0.4) * 2 ** attempt
                            if retry_after.isdigit():
                                delay = min(float(retry_after), 3)
                            await asyncio.sleep(delay + random.uniform(0, 0.1))
                            continue
                    if response.is_error:
                        status = response.status_code
                        logger.warning("Provider %s returned HTTP %s", provider, status)
                        if status >= 500:
                            message = f"{provider} tạm thời không phục vụ (HTTP {status}). Hãy thử lại sau ít phút."
                        elif status == 429:
                            message = f"{provider} đang giới hạn lượt gọi (HTTP 429). Hãy chờ rồi thử lại hoặc kiểm tra hạn mức."
                        elif status in (401, 403):
                            message = f"{provider} từ chối quyền truy cập (HTTP {status}). Hãy kiểm tra key và quyền API."
                        else:
                            message = f"{provider} từ chối yêu cầu (HTTP {status})."
                        detail = {"provider": provider, "upstreamStatus": status}
                        if (rem := response.headers.get("x-ratelimit-remaining")) is not None:
                            detail["rateLimitRemaining"] = rem
                        raise PlannerError("PROVIDER_ERROR", message, 502, [detail])
                    return response.json()
                except (httpx.RequestError, ValueError) as exc:
                    if attempt + 1 == attempts:
                        logger.warning("Provider %s request failed (%s)", provider, type(exc).__name__)
                        raise PlannerError("PROVIDER_UNAVAILABLE", f"Không nhận được phản hồi hợp lệ từ {provider}.", 503) from exc
                    await asyncio.sleep(0.4 * 2 ** attempt)
