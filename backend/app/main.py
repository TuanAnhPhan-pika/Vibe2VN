import asyncio
import hmac
import logging
import weakref
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path as FilePath
from typing import Literal
from fastapi import FastAPI, File, Form, Path, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from app.config import Settings, get_settings
from app.domain.geo_filter import require_maps, validate_place_id
from app.domain.replan import replan
from app.errors import PlannerError
from app.providers.cache import BoundedTTLCache
from app.providers.foody import FoodyProvider
from app.schemas import (
    ChatRequest, EnrichRequest, ExperienceDNA, MatrixRequest, MatrixResult, Photo, PhotoResult, Place,
    PlaceEnrichmentResult, PlaceSearchResult, Plan, Preferences, PreviewRequest, ReplanRequest,
    SearchRequest, TripDistance, TripDistanceRequest, VideoAnalysis,
)
from app.services.chat import chat
from app.services.chat_llm import chat_with_llm
from app.services.intent_parser import TripIntent, parse_wishes
from app.services.pipeline import Pipeline
from app.services.video_understanding import understand_video
from app.timezones import VN

settings = get_settings()
_PIPELINE_SLOTS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _get_pipeline_slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _PIPELINE_SLOTS.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(3)
        _PIPELINE_SLOTS[loop] = sem
    return sem


@asynccontextmanager
async def _acquire_pipeline_slot(timeout: float = 15.0):
    sem = _get_pipeline_slots()
    try:
        await asyncio.wait_for(sem.acquire(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise PlannerError(
            "SERVER_BUSY",
            "Hệ thống đang xử lý nhiều yêu cầu. Hãy thử lại sau vài giây.",
            503,
        ) from exc
    try:
        yield
    finally:
        sem.release()


@asynccontextmanager
async def lifespan(app):
    yield


_DEFAULT_PROD_ORIGINS = [
    "https://vibe2vn.vercel.app",
    "https://vibe2vn.ggff.net",
    "https://www.vibe2vn.ggff.net",
]
app = FastAPI(title="VIBE2VN", version="0.1.0", lifespan=lifespan, description="Chat + operational trip planner. Stateless, no database.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys([*settings.cors_origins, *_DEFAULT_PROD_ORIGINS])),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(PlannerError)
async def planner_error(request, exc):
    logging.getLogger("uvicorn.error").warning(
        "PlannerError %s (%s): %s | cause=%r", exc.code, exc.status, exc.message, exc.__cause__,
    )
    return JSONResponse(
        {
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
                "retryable": exc.retryable,
                "actionHint": exc.action_hint,
            }
        },
        status_code=exc.status,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(
        {
            "error": {
                "code": "INVALID_REQUEST",
                "message": "Điều kiện đầu vào chưa hợp lệ.",
                "details": [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()],
                "retryable": False,
                "actionHint": "Kiểm tra lại thông tin chuyến đi rồi gửi lại.",
            }
        },
        status_code=422,
    )


@app.exception_handler(Exception)
async def unhandled_error(request, exc):
    logging.getLogger("uvicorn.error").exception("Unhandled server error on %s", request.url.path)
    return JSONResponse(
        {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "Máy chủ gặp sự cố tạm thời khi xử lý yêu cầu.",
                "details": [],
                "retryable": True,
                "actionHint": "Bấm Thử lại sau vài giây.",
            }
        },
        status_code=500,
    )


@app.middleware("http")
async def no_store(request: Request, call_next):
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or int(length) > 51 * 1024 * 1024:
        response = JSONResponse({"error": {"code": "REQUEST_TOO_LARGE", "message": "Request vượt giới hạn 51 MB.", "details": []}}, status_code=413)
    else:
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/", include_in_schema=False)
def root_health():
    return {"status": "ok", "service": "vibe2vn"}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "vibe2vn", "database": False}


@app.get("/api/providers/status")
def provider_status():
    map_status = "fixture" if settings.demo_provider else "configured_unverified" if settings.maps_configured else "missing_key"
    map_name = "Geoapify" if settings.map_provider == "geoapify" else "Goong" if settings.map_provider == "goong" else "Google"
    serp_active = (
        settings.serp_configured
        and not settings.demo_provider
        and (settings.map_provider == "geoapify" or (settings.map_provider == "goong" and settings.goong_use_serp_enrich))
    )
    serp_message = (
        "Serper.dev · bổ sung ảnh bìa, đánh giá, giờ mở cửa và chi tiêu do khách báo."
        if settings.serp_provider == "serper"
        else "SerpApi · bổ sung đánh giá, ảnh và chi tiêu do khách báo sau khi xác minh địa chỉ."
    )
    return {"demo": settings.demo_provider, "providers": [
        {"provider": f"{settings.map_provider}_places", "status": map_status, "message": f"{map_name} Places"},
        {"provider": f"{settings.map_provider}_routes", "status": map_status, "message": f"{map_name} Routing và Route Matrix"},
        {"provider": "place_website", "status": "available" if not settings.demo_provider else "unavailable", "message": "Tra giá và điểm đánh giá có cấu trúc trên website của các điểm đã chọn."},
        {"provider": "brave_place_rating", "status": "configured_unverified" if settings.brave_search_api_key and not settings.demo_provider else "unavailable", "message": "Tra đánh giá theo tên và tọa độ của điểm đã chọn."},
        {"provider": settings.serp_provider, "status": "configured_unverified" if serp_active else "unavailable", "message": serp_message},
        {"provider": "viator", "status": "configured_unverified" if settings.viator_api_key and not settings.demo_provider else "unavailable", "message": "Tìm gói theo nhóm hoạt động, phần bao gồm, lịch, giá từ và điểm đánh giá."},
        {"provider": "vision", "status": "fixture" if settings.demo_provider else "configured_unverified" if settings.vision_configured else "missing_key", "message": "DNA minh họa" if settings.demo_provider else settings.active_vision_model},
        {"provider": "groq_vision", "status": "fixture" if settings.demo_provider else "configured_unverified" if settings.groq_api_key and settings.frame_provider == "groq" else "unavailable", "message": f"{settings.groq_model} · đọc khung hình từ tệp hoặc link video trực tiếp."},
        {"provider": "youtube", "status": "available" if not settings.demo_provider and settings.vision_provider == "gemini" and settings.vision_configured else "unavailable", "message": "Gemini đọc trực tiếp link video YouTube công khai khi được cấu hình."},
        {"provider": "video_url", "status": "fixture" if settings.demo_provider else "available", "message": "Link HTTPS trực tiếp tới MP4, MOV hoặc WebM"},
        {"provider": "video_connector", "status": "configured_unverified" if settings.video_connector_url else "unavailable", "message": "Connector được cấp quyền cho YouTube, TikTok, Instagram hoặc Facebook"},
        FoodyProvider(settings).status(),
    ]}


@app.post("/api/chat")
async def chat_message(request: ChatRequest, raw_request: Request):
    client_ip = raw_request.client.host if raw_request.client else "local"
    return await chat_with_llm(request, settings, client_ip=client_ip)


@app.post("/api/trips/distance", response_model=TripDistance, tags=["Trips"])
async def trip_distance(request: TripDistanceRequest):
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            prefs = Preferences(**request.model_dump(), startAt=datetime.now(VN))
            return (
                await asyncio.wait_for(
                    pipeline.geo.resolve_trip(prefs, require_road_distance=True),
                    timeout=30,
                )
            ).distance
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Tính khoảng cách quá thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()


@app.post("/api/video/analyze", response_model=VideoAnalysis, tags=["Video"], summary="A · Phân tích tệp hoặc URL video")
async def analyze_video(
    video: UploadFile | None = File(None),
    videoUrl: str | None = Form(None, max_length=2048),
    useDemoVideo: bool = Form(False),
):
    if video is None and not (videoUrl and videoUrl.strip()) and not useDemoVideo:
        raise PlannerError("VIDEO_REQUIRED", "Cần gửi tệp video hoặc đường dẫn video để phân tích.", 422)
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            dna, source = await asyncio.wait_for(
                understand_video(video, pipeline.http, video_url=videoUrl, use_demo=useDemoVideo), timeout=240
            )
            return VideoAnalysis(dna=dna, videoSource=source)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Phân tích video quá thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()
            if video:
                await video.close()


@app.post("/api/intents/parse", response_model=TripIntent, tags=["Intent"], summary="B · Tách ràng buộc và sở thích")
def parse_trip_intent(preferences: Preferences):
    return parse_wishes(preferences)


@app.post("/api/analyze-and-plan", response_model=Plan, tags=["Trips"], summary="Tạo lịch từ tệp hoặc URL video")
@app.post("/api/trips/generate", include_in_schema=False)
async def analyze_and_plan(
    preferences: str = Form(..., max_length=16000),
    video: UploadFile | None = File(None),
    videoUrl: str | None = Form(None, max_length=2048),
):
    try:
        prefs = Preferences.model_validate_json(preferences)
    except ValidationError as exc:
        raise PlannerError("INVALID_PREFERENCES", "Kiểm tra lại điều kiện chuyến đi, ngày giờ và trọng số.", 422, [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]) from exc
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            return await asyncio.wait_for(pipeline.generate(prefs, video, video_url=videoUrl), timeout=240)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Nguồn dữ liệu phản hồi quá chậm. Hãy thử lại.", 504) from exc
        finally:
            await pipeline.close()
            if video:
                await video.close()


@app.post("/api/replan", response_model=Plan, tags=["Trips"], summary="Tính lại lịch và trả phiên bản mới")
@app.post("/api/trips/replan", include_in_schema=False)
async def replan_trip(request: ReplanRequest):
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            return await asyncio.wait_for(replan(request, pipeline), timeout=180)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Chưa tính lại được lịch trong thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()


@app.post("/api/places/search", response_model=PlaceSearchResult, tags=["Places"], summary="C/D · Tìm và lọc theo km đường bộ")
async def search_places(request: SearchRequest):
    pipeline = Pipeline(settings)
    try:
        valid, warnings = await asyncio.wait_for(
            pipeline.search_places(request.query, request.preferences), timeout=45,
        )
        return {"places": valid, "warnings": warnings}
    except asyncio.TimeoutError as exc:
        raise PlannerError("PIPELINE_TIMEOUT", "Tìm kiếm địa điểm quá thời gian cho phép.", 504) from exc
    finally:
        await pipeline.close()


@app.post("/api/places/enrich", response_model=PlaceEnrichmentResult, tags=["Places"], summary="D · Lấy chi tiết các Place ID")
async def enrich_places(request: EnrichRequest):
    pipeline = Pipeline(settings)
    try:
        places, missing = await asyncio.wait_for(
            pipeline.place_pool.enrich(list(dict.fromkeys(request.placeIds)), request.preferences),
            timeout=45,
        )
        warnings = pipeline.place_pool.evidence_warnings
        return {
            "places": places,
            "unavailablePlaceIds": missing,
            "dataStatus": "fixture" if settings.demo_provider else "partial" if missing or warnings else "live",
            "warnings": warnings,
        }
    except asyncio.TimeoutError as exc:
        raise PlannerError("PIPELINE_TIMEOUT", "Lấy chi tiết địa điểm quá thời gian cho phép.", 504) from exc
    finally:
        await pipeline.close()


@app.post("/api/trips/preview", response_model=Plan, tags=["Trips"])
@app.post("/api/itinerary/optimize", response_model=Plan, tags=["Trips"], summary="G · Tính lịch từ các Place ID")
async def preview_trip(request: PreviewRequest):
    # Without video evidence, preview scores only the preferences and provider data.
    dna = request.dna or ExperienceDNA(scenes=[], mood=[], activityTags=[], aestheticTags=[], unknowns=["Yêu cầu kiểm tra lịch chưa cung cấp đặc trưng video."], confidence=0)
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            return await asyncio.wait_for(
                pipeline.build_plan(request.preferences, dna, place_ids=list(dict.fromkeys(request.placeIds))),
                timeout=180,
            )
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Chưa kiểm tra được lịch trong thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()


@app.post("/api/routes/matrix", response_model=MatrixResult, tags=["Routes"], summary="F · Tra ma trận tuyến theo phương tiện")
@app.post("/api/routes/estimate", include_in_schema=False)
async def route_matrix(request: MatrixRequest):
    pipeline = Pipeline(settings)
    try:
        if not settings.demo_provider:
            require_maps(settings)
            for place_id in request.origins + request.destinations:
                validate_place_id(place_id, settings)
        matrix = await asyncio.wait_for(
            pipeline.routes.matrix(request.origins, request.destinations, request.mode, request.departureAt),
            timeout=30,
        )
        partial = any(leg.routeStatus != "OK" for leg in matrix.values())
        return {"elements": list(matrix.values()), "mode": request.mode, "dataStatus": "fixture" if settings.demo_provider else "partial" if partial else "live"}
    except asyncio.TimeoutError as exc:
        raise PlannerError("PIPELINE_TIMEOUT", "Tra ma trận tuyến quá thời gian cho phép.", 504) from exc
    finally:
        await pipeline.close()


@app.get("/api/places/{place_id}/operational", response_model=Place, tags=["Places"])
async def operational_place(place_id: str, visitAt: AwareDatetime = Query(...)):
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=visitAt)
    pipeline = Pipeline(settings)
    try:
        return await asyncio.wait_for(pipeline.place_pool.operational_place(place_id, prefs), timeout=30)
    except asyncio.TimeoutError as exc:
        raise PlannerError("PIPELINE_TIMEOUT", "Lấy dữ liệu địa điểm quá thời gian cho phép.", 504) from exc
    finally:
        await pipeline.close()


@app.get("/api/places/{place_id}/photos", response_model=list[Photo], tags=["Places"])
async def place_photos(
    place_id: str,
    region: str = Query(..., min_length=2, max_length=200),
    visitAt: AwareDatetime = Query(...),
):
    if settings.demo_provider or settings.map_provider not in ("geoapify", "goong") or not settings.serp_configured:
        raise PlannerError("PHOTO_UNAVAILABLE", "Nguồn ảnh Google Maps chưa được cấu hình.", 503)
    prefs = Preferences(origin=region, region=region, startAt=visitAt)
    async with _acquire_pipeline_slot():
        pipeline = Pipeline(settings)
        try:
            async def _load_photos():
                place = await pipeline.place_pool.operational_place(place_id, prefs)
                await pipeline.place_pool.serpapi.photos([place], region)
                return place.photos
            return await asyncio.wait_for(_load_photos(), timeout=30)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Lấy ảnh địa điểm quá thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()


@app.get("/api/places/{provider}/{provider_id}", include_in_schema=False)
async def provider_place(visitAt: AwareDatetime = Query(...), provider: str = Path(..., pattern="^(geoapify|google|goong|fixture)$"), provider_id: str = Path(...)):
    return await operational_place(f"{provider}:{provider_id}", visitAt)


@app.get("/api/photos", response_model=PhotoResult, tags=["Places"])
async def photo_url(ref: str = Query(..., max_length=1000)):
    pipeline = Pipeline(settings)
    try:
        return {"url": await asyncio.wait_for(pipeline.place_pool.photo(ref), timeout=30)}
    except asyncio.TimeoutError as exc:
        raise PlannerError("PIPELINE_TIMEOUT", "Lấy URL ảnh quá thời gian cho phép.", 504) from exc
    finally:
        await pipeline.close()


class AdminConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    demo_provider: bool | None = None
    map_provider: Literal["google", "geoapify", "goong"] | None = None
    require_opening_hours: bool | None = None
    serp_provider: Literal["serpapi", "serper"] | None = None
    goong_use_serp_enrich: bool | None = None
    vision_provider: Literal["openai", "gemini"] | None = None
    file_vision_provider: Literal["openai", "gemini", "groq"] | None = None
    chat_provider: Literal["gemini", "groq", "rules"] | None = None
    top_n: int | None = Field(default=None, ge=4, le=20)


def _admin_config_payload() -> dict:
    return {
        "demo_provider": settings.demo_provider,
        "map_provider": settings.map_provider,
        "require_opening_hours": settings.require_opening_hours,
        "serp_provider": settings.serp_provider,
        "goong_use_serp_enrich": settings.goong_use_serp_enrich,
        "vision_provider": settings.vision_provider,
        "file_vision_provider": settings.file_vision_provider or settings.vision_provider,
        "chat_provider": settings.chat_provider,
        "top_n": settings.top_n,
        "keys": {
            "goong": len(settings.goong_api_keys),
            "geoapify": bool(settings.geoapify_api_key),
            "google_maps": bool(settings.google_maps_api_key),
            "serpapi": len(settings.serpapi_api_keys),
            "serper": len(settings.serper_api_keys),
            "gemini": len(settings.gemini_api_keys),
            "groq": bool(settings.groq_api_key),
            "openai": bool(settings.openai_api_key),
        },
    }


def _persist_env_updates(updates: dict[str, str]) -> None:
    env_path = FilePath(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    output: list[str] = []
    for line in lines:
        if "=" in line and not line.strip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        output.append(line)
    for key, value in updates.items():
        if key not in seen:
            output.append(f"{key}={value}")
    env_path.write_text("\n".join(output) + "\n", encoding="utf-8")


def _require_admin(raw_request: Request) -> None:
    secret = settings.admin_secret.strip()
    if secret:
        token = raw_request.headers.get("x-admin-token", "").strip()
        if not token or not hmac.compare_digest(token, secret):
            raise PlannerError("ADMIN_UNAUTHORIZED", "Cần mật khẩu Admin hợp lệ để truy cập cấu hình.", 401)
        return
    host = raw_request.client.host if raw_request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise PlannerError("ADMIN_DISABLED", "ADMIN_SECRET chưa được cấu hình trên máy chủ.", 403)


@app.get("/api/admin/config", tags=["Admin"])
def get_admin_config(raw_request: Request):
    _require_admin(raw_request)
    return _admin_config_payload()


@app.post("/api/admin/config", tags=["Admin"])
def update_admin_config(patch: AdminConfigUpdate, raw_request: Request):
    global settings
    _require_admin(raw_request)
    env_updates: dict[str, str] = {}
    field_updates: dict[str, object] = {}
    mapping = {
        "demo_provider": ("DEMO_PROVIDER", lambda v: "1" if v else "0"),
        "map_provider": ("MAP_PROVIDER", str),
        "require_opening_hours": ("REQUIRE_OPENING_HOURS", lambda v: "true" if v else "false"),
        "serp_provider": ("SERP_PROVIDER", str),
        "goong_use_serp_enrich": ("GOONG_USE_SERP_ENRICH", lambda v: "true" if v else "false"),
        "vision_provider": ("VISION_PROVIDER", str),
        "file_vision_provider": ("FILE_VISION_PROVIDER", str),
        "chat_provider": ("CHAT_PROVIDER", str),
        "top_n": ("TOP_N", str),
    }
    for attr, value in patch.model_dump(exclude_none=True).items():
        env_key, formatter = mapping[attr]
        env_updates[env_key] = formatter(value)
        field_updates[attr] = value
    if env_updates:
        _persist_env_updates(env_updates)
        get_settings.cache_clear()
        settings = settings.model_copy(update=field_updates)
    return _admin_config_payload()


_GOONG_STYLE_CACHE = BoundedTTLCache(maxsize=16, ttl_seconds=3600)


@app.get("/api/map/goong-style", tags=["Map"])
async def get_goong_map_style():
    keys = settings.goong_maptiles_keys
    if not keys:
        raise PlannerError("MAP_STYLE_UNAVAILABLE", "Chưa cấu hình Goong Map Tiles key.", 404)
    for key in keys:
        if cached := _GOONG_STYLE_CACHE.get(key):
            return cached
    import httpx
    async with httpx.AsyncClient(timeout=10.0) as client:
        for key in keys:
            try:
                res = await client.get("https://tiles.goong.io/assets/goong_map_web.json", params={"api_key": key})
                if res.is_success:
                    style = res.json()
                    _GOONG_STYLE_CACHE[key] = style
                    return style
            except (httpx.RequestError, ValueError):
                continue
    raise PlannerError("MAP_STYLE_UNAVAILABLE", "Không tải được style bản đồ Goong.", 502)
