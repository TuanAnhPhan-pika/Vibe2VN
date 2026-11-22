import asyncio
import json
from datetime import datetime
from contextlib import asynccontextmanager
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from app.config import get_settings
from app.domain.replan import replan
from app.errors import PlannerError
from app.providers.foody import FoodyProvider
from app.schemas import ChatRequest, MatrixRequest, Preferences, ReplanRequest, SearchRequest
from app.services.chat import chat
from app.services.pipeline import Pipeline

settings = get_settings()
pipeline_slots = asyncio.Semaphore(3)


@asynccontextmanager
async def lifespan(app):
    yield


app = FastAPI(title="VIBE2VN", version="0.1.0", lifespan=lifespan, description="Chat + operational trip planner. Stateless, no database.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


@app.exception_handler(PlannerError)
async def planner_error(request, exc):
    return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": {"code": "INVALID_REQUEST", "message": "Điều kiện đầu vào chưa hợp lệ.", "details": [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]}}, status_code=422)


@app.middleware("http")
async def no_store(request: Request, call_next):
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or int(length) > 51 * 1024 * 1024:
        return JSONResponse({"error": {"code": "REQUEST_TOO_LARGE", "message": "Request vượt giới hạn 51 MB.", "details": []}}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "vibe2vn", "database": False}


@app.get("/api/providers/status")
def provider_status():
    return {"demo": settings.demo_provider, "providers": [
        {"provider": "google_places", "status": "fixture" if settings.demo_provider else "configured_unverified" if settings.google_maps_api_key else "missing_key", "message": "Google Places API (New)"},
        {"provider": "google_routes", "status": "fixture" if settings.demo_provider else "configured_unverified" if settings.google_maps_api_key else "missing_key", "message": "Google Routes API"},
        {"provider": "vision", "status": "fixture" if settings.demo_provider else "configured_unverified" if settings.openai_api_key else "missing_key", "message": "DNA minh họa" if settings.demo_provider else settings.vision_model},
        FoodyProvider(settings).status(),
    ]}


@app.post("/api/chat")
def chat_message(request: ChatRequest):
    return chat(request)


@app.post("/api/analyze-and-plan")
@app.post("/api/trips/generate", include_in_schema=False)
async def analyze_and_plan(preferences: str = Form(..., max_length=16000), video: UploadFile | None = File(None)):
    try:
        prefs = Preferences.model_validate_json(preferences)
    except ValidationError as exc:
        raise PlannerError("INVALID_PREFERENCES", "Kiểm tra lại điều kiện chuyến đi, ngày giờ và trọng số.", 422, [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()]) from exc
    if video:
        if video.content_type not in ("video/mp4", "video/webm", "video/quicktime"):
            raise PlannerError("VIDEO_TYPE", "Chỉ hỗ trợ MP4, MOV và WebM.", 422)
        if video.size is not None and (video.size == 0 or video.size > 50 * 1024 * 1024):
            raise PlannerError("VIDEO_SIZE", "Video cần có dữ liệu và không quá 50 MB.", 413)
    async with pipeline_slots:
        pipeline = Pipeline(settings)
        try:
            return await asyncio.wait_for(pipeline.generate(prefs, video), timeout=240)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Nguồn dữ liệu phản hồi quá chậm. Hãy thử lại.", 504) from exc
        finally:
            await pipeline.close()
            if video:
                await video.close()


@app.post("/api/replan")
@app.post("/api/trips/replan", include_in_schema=False)
async def replan_trip(request: ReplanRequest):
    async with pipeline_slots:
        pipeline = Pipeline(settings)
        try:
            return await asyncio.wait_for(replan(request, pipeline), timeout=180)
        except asyncio.TimeoutError as exc:
            raise PlannerError("PIPELINE_TIMEOUT", "Chưa tính lại được lịch trong thời gian cho phép.", 504) from exc
        finally:
            await pipeline.close()


@app.post("/api/places/search")
async def search_places(request: SearchRequest):
    pipeline = Pipeline(settings)
    try:
        from app.domain.geo_filter import filter_by_road
        if settings.demo_provider:
            candidates = await pipeline.demo.search(request.preferences)
            origin = pipeline.demo.origin_id
        else:
            if not settings.google_maps_api_key:
                raise PlannerError("GOOGLE_NOT_CONFIGURED", "Chưa có Google API key.", 503)
            resolved = await pipeline.places.resolve(request.preferences.origin, request.preferences)
            origin = resolved[0].canonicalId
            candidates = await pipeline.places.search(f"{request.query} {request.preferences.region}", request.preferences, resolved[0].location)
        matrix = await pipeline.routes.matrix([origin], [p.canonicalId for p in candidates], request.preferences.travelMode, request.preferences.startAt)
        valid, warnings = filter_by_road(candidates, origin, matrix, request.preferences, set())
        return {"places": valid, "warnings": warnings}
    finally:
        await pipeline.close()


@app.post("/api/routes/matrix")
async def route_matrix(request: MatrixRequest):
    pipeline = Pipeline(settings)
    try:
        if not settings.demo_provider and (not settings.google_maps_api_key or any(not p.startswith('google:') or '/' in p for p in request.origins + request.destinations)):
            raise PlannerError("INVALID_ROUTE_REQUEST", "Cần Google API key và các Google place ID hợp lệ.", 422)
        matrix = await pipeline.routes.matrix(request.origins, request.destinations, request.mode, request.departureAt)
        return {"elements": list(matrix.values()), "mode": request.mode, "dataStatus": "fixture" if settings.demo_provider else "live"}
    finally:
        await pipeline.close()


@app.get("/api/places/{place_id}/operational")
async def operational_place(place_id: str, visitAt: datetime = Query(...)):
    prefs = Preferences(origin="TP.HCM", region="Vũng Tàu", startAt=visitAt)
    pipeline = Pipeline(settings)
    try:
        if settings.demo_provider:
            matches = [p for p in await pipeline.demo.search(prefs) if p.canonicalId == place_id]
            if not matches:
                raise PlannerError("PLACE_NOT_FOUND", "Không có địa điểm trong bộ mẫu.", 404)
            return matches[0]
        if not settings.google_maps_api_key:
            raise PlannerError("GOOGLE_NOT_CONFIGURED", "Chưa có Google API key.", 503)
        return await pipeline.places.details(place_id, prefs)
    finally:
        await pipeline.close()


@app.get("/api/photos")
async def photo_url(ref: str = Query(..., max_length=1000)):
    if settings.demo_provider or not settings.google_maps_api_key:
        raise PlannerError("PHOTO_UNAVAILABLE", "Không có ảnh live trong chế độ hiện tại.", 404)
    pipeline = Pipeline(settings)
    try:
        raw = await pipeline.places.photo(ref)
        return {"url": raw.get("photoUri")}
    finally:
        await pipeline.close()
