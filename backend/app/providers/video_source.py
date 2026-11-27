import asyncio
import ipaddress
import socket
from pathlib import Path

import httpx

from app.config import Settings
from app.errors import PlannerError

MAX_VIDEO_BYTES = 50 * 1024 * 1024
VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}
PLATFORMS = {
    "YouTube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "TikTok": ("tiktok.com",),
    "Instagram": ("instagram.com", "instagr.am"),
    "Facebook": ("facebook.com", "fb.watch", "fb.com"),
}


def parse_video_url(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value.strip())
    except (httpx.InvalidURL, ValueError):
        url = httpx.URL("")
    if url.scheme != "https" or not url.host or url.userinfo or url.port not in (443, None):
        raise PlannerError("VIDEO_URL_INVALID", "Dùng link HTTPS công khai, không kèm tài khoản hoặc cổng tùy chỉnh.", 422)
    if ":" in url.host or url.host.replace(".", "").isdigit() or "." not in url.host:
        raise PlannerError("VIDEO_URL_INVALID", "Link video cần có tên miền công khai.", 422)
    return url.copy_with(fragment=None)


def video_platform(url: httpx.URL) -> str | None:
    host = url.host.lower().rstrip(".")
    return next((name for name, domains in PLATFORMS.items() for domain in domains
                 if host == domain or host.endswith(f".{domain}")), None)


async def public_addresses(url: httpx.URL) -> list[str]:
    try:
        records = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(url.raw_host.decode("ascii"), 443, type=socket.SOCK_STREAM),
            timeout=5,
        )
    except (OSError, TimeoutError) as exc:
        raise PlannerError("VIDEO_URL_UNREACHABLE", "Không tìm được máy chủ video.", 422) from exc
    addresses = list(dict.fromkeys(ipaddress.ip_address(record[4][0]) for record in records))
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise PlannerError("VIDEO_URL_PRIVATE", "Link video phải truy cập từ mạng công khai.", 422)
    return [str(ip) for ip in sorted(addresses, key=lambda ip: ip.version)]


async def save_video(response: httpx.Response, path: Path) -> None:
    if response.status_code != 200:
        raise PlannerError("VIDEO_HTTP_ERROR", f"Nguồn video trả HTTP {response.status_code}. Kiểm tra link còn hiệu lực.", 422)
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in VIDEO_TYPES | {"application/octet-stream"}:
        raise PlannerError("VIDEO_URL_TYPE", "Link cần trả tệp MP4, MOV hoặc WebM. Hãy dùng link tải trực tiếp hoặc tải tệp lên.", 422)
    length = response.headers.get("content-length", "")
    if length.isdecimal() and int(length) > MAX_VIDEO_BYTES:
        raise PlannerError("VIDEO_SIZE", "Video vượt giới hạn 50 MB.", 413)
    size = 0
    with path.open("wb") as output:
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            size += len(chunk)
            if size > MAX_VIDEO_BYTES:
                raise PlannerError("VIDEO_SIZE", "Video vượt giới hạn 50 MB.", 413)
            output.write(chunk)
    if size == 0:
        raise PlannerError("EMPTY_VIDEO", "Video rỗng.", 422)


async def download_video(url: httpx.URL, path: Path, settings: Settings) -> str | None:
    headers = {"Accept": "video/*, application/octet-stream", "Accept-Encoding": "identity"}
    try:
        async with asyncio.timeout(45), httpx.AsyncClient(
            timeout=settings.provider_timeout_seconds, trust_env=False,
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            for _ in range(4):
                platform = video_platform(url)
                if platform:
                    if not settings.video_connector_url:
                        raise PlannerError("VIDEO_CONNECTOR_REQUIRED", f"Cần connector {platform} được cấp quyền hoặc tệp video gốc.", 422)
                    auth_headers = {**headers, "Authorization": f"Bearer {settings.video_connector_token}"} if settings.video_connector_token else headers
                    async with client.stream("POST", settings.video_connector_url, headers=auth_headers,
                                             json={"url": str(url), "platform": platform}) as response:
                        if response.status_code != 200:
                            raise PlannerError("VIDEO_CONNECTOR_ERROR", f"Connector {platform} trả HTTP {response.status_code}.", 502)
                        await save_video(response, path)
                        return platform

                addresses = await public_addresses(url)
                redirect = await download_public_video(client, url, addresses, headers, path)
                if redirect is None:
                    return None
                url = parse_video_url(str(url.join(redirect)))
    except (httpx.HTTPError, TimeoutError) as exc:
        raise PlannerError("VIDEO_URL_UNREACHABLE", "Không tải được video qua mạng trong thời gian cho phép.", 504) from exc
    raise PlannerError("VIDEO_REDIRECT_LIMIT", "Link video chuyển hướng quá nhiều lần.", 422)


async def fetch_social_oembed(url: httpx.URL, platform: str, settings: Settings) -> dict | None:
    """Fetch official public oEmbed metadata for supported social platforms without HTML scraping."""
    if platform != "TikTok":
        return None
    try:
        async with httpx.AsyncClient(
            timeout=min(6.0, settings.provider_timeout_seconds),
            trust_env=False,
            follow_redirects=True,
        ) as client:
            res = await client.get(
                "https://www.tiktok.com/oembed",
                params={"url": str(url)},
                headers={"Accept": "application/json"},
            )
            if res.status_code != 200:
                return None
            payload = res.json()
    except (httpx.HTTPError, ValueError, TimeoutError):
        return None
    if not isinstance(payload, dict):
        return None
    title = str(payload.get("title") or "").strip()
    author = str(payload.get("author_name") or "").strip()
    thumb = str(payload.get("thumbnail_url") or "").strip()
    if not title and not author:
        return None
    return {"title": title, "author": author, "thumbnailUrl": thumb or None}


async def download_public_video(client, url, addresses, headers, path):
    hostname = url.raw_host.decode("ascii")
    for address in addresses[:4]:
        try:
            async with client.stream(
                "GET", url.copy_with(host=address), headers={**headers, "Host": hostname},
                extensions={"sni_hostname": hostname},
            ) as response:
                if response.is_redirect and response.headers.get("location"):
                    return response.headers["location"]
                await save_video(response, path)
                return None
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    raise PlannerError("VIDEO_URL_UNREACHABLE", "Không kết nối được máy chủ video.", 504)
