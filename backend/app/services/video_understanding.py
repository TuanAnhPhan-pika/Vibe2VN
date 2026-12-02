import tempfile
from pathlib import Path

from app.errors import PlannerError
from app.providers.demo import demo_dna
from app.providers.http import ProviderHTTP
from app.providers.video_source import MAX_VIDEO_BYTES, VIDEO_TYPES, download_video, fetch_social_oembed, parse_video_url, video_platform
from app.schemas import MAX_VIDEO_SECONDS, ExperienceDNA, VideoActivity, VideoSource
from app.services.ai_vision import VISION_INSTRUCTIONS, analyze_frames, dna_schema, parse_dna
from app.services.experience_grouping import add_groups
from app.services.gemini_vision import (
    _YOUTUBE_DNA_CACHE,
    _YOUTUBE_META,
    analyze_gemini_frames,
    analyze_youtube,
    canonical_youtube_url,
    fetch_youtube_transcript,
    request_gemini_json,
    youtube_duration,
)
from app.services.groq_vision import (
    analyze_groq_frames,
    analyze_youtube_transcript_with_groq,
    request_groq_json,
    verify_groq_group,
)
from app.services.intent_parser import plain
from app.services.video_frames import extract_local_frames, extract_scene, save_upload


def _fallback_dna_from_wishes(
    wishes: str,
    region: str,
    day_end_hour: int,
    *,
    dietary_constraints: list[str] | None = None,
) -> ExperienceDNA:
    norm = plain(wishes)
    diet_norm = {plain(d) for d in (dietary_constraints or []) if d}
    skip_all_meals = "skip_all_meals" in diet_norm
    vegetarian = any(k in item for item in diet_norm for k in ("vegetarian", "vegan", "an chay", "chay"))
    activities: list[VideoActivity] = []
    t = 0.0
    def add_act(name: str, features: list[str], tags: list[str]):
        nonlocal t
        activities.append(VideoActivity(name=name, startSeconds=t, endSeconds=t + 60.0, features=features, tags=tags))
        t += 60.0

    if any(k in norm for k in ("ca phe", "cafe", "coffee", "tra")):
        add_act(f"Thưởng thức cà phê tại {region or 'điểm đến'}", ["dining.cafe_dessert.coffee_drinking", "mood:relaxed", "purpose:relaxation"], ["cafe", "relax"])
    if any(k in norm for k in ("bien", "tam bien", "bai bien")):
        add_act(f"Ngắm biển và dạo biển {region or ''}".strip(), ["water_recreation.swimming.beach_visit", "view:sea_view", "setting:outdoor"], ["sea", "nature", "explore"])
    if not skip_all_meals and any(k in norm for k in ("an", "am thuc", "dac san", "hai san", "lau", "nuong", "chay")):
        food_label = f"Thưởng thức ẩm thực chay tại {region or 'điểm đến'}" if vegetarian else f"Thưởng thức ẩm thực địa phương tại {region or 'điểm đến'}"
        add_act(food_label, ["dining.main_meal.local_specialty", "purpose:food_discovery"], ["food", "local"])
    if any(k in norm for k in ("choi", "tham quan", "kham pha", "checkin", "check in", "canh dep", "chua", "lang")):
        add_act(f"Tham quan điểm nổi bật tại {region or 'điểm đến'}", ["nature_sightseeing.scenic_viewing.landmark_visit", "purpose:exploration"], ["explore", "aesthetic"])
    if day_end_hour >= 22 or any(k in norm for k in ("dem", "khuya", "bar", "pub", "lounge", "nhac song", "cho dem")):
        add_act(f"Khám phá không khí đêm tại {region or 'điểm đến'}", ["dining.beverage_social.night_chill", "time_context:night", "time_context:evening"], ["music", "explore", "relax"])
    if not activities:
        add_act(f"Khám phá {region or 'điểm đến'} theo mong muốn", ["nature_sightseeing.scenic_viewing.city_exploration", "purpose:exploration"], ["explore", "local", "aesthetic"])
    return ExperienceDNA(
        scenes=[region] if region else ["Du lịch tự do"],
        mood=["linh hoạt", "khám phá"],
        activityTags=list(dict.fromkeys(tag for act in activities for tag in act.tags)),
        aestheticTags=["local", "aesthetic"],
        unknowns=["Lịch trình được tạo trực tiếp từ yêu cầu chat (không dùng video)."],
        confidence=0.85,
        activities=activities,
        groups=[],
    )


WISHES_DNA_INSTRUCTIONS = (
    "Bạn là chuyên gia phân tích ý định du lịch VIBE2VN. Người dùng KHÔNG tải video lên — hãy chuyển trực tiếp "
    "yêu cầu văn bản thành JSON ExperienceDNA. TUYỆT ĐỐI KHÔNG nhắc từ 'video', 'khung hình' hay 'cảnh quay'. "
    "Tuân thủ nghiêm ngặt ràng buộc ăn uống (nếu ăn chay thì chỉ gợi ý món chay/quán chay, cấm tuyệt đối thịt/hải sản/mì Quảng mặn; "
    "nếu không xếp quán ăn thì KHÔNG sinh hoạt động ăn uống) và danh sách tránh."
)


async def analyze_wishes_to_dna(
    wishes: str,
    region: str,
    day_end_hour: int,
    http,
    *,
    dietary_constraints: list[str] | None = None,
    avoid: list[str] | None = None,
) -> ExperienceDNA:
    if isinstance(http, ProviderHTTP):
        schema = dna_schema()
        end_label = f"{day_end_hour - 24:02d}:00 sáng hôm sau" if day_end_hour >= 24 else f"{day_end_hour:02d}:00"
        diet_line = f" Ràng buộc ăn uống: {', '.join(dietary_constraints)}." if dietary_constraints else ""
        avoid_line = f" Cần tránh: {', '.join(avoid)}." if avoid else ""
        prompt = (
            f"Tạo danh sách trải nghiệm du lịch (ExperienceDNA) cho chuyến đi tới {region or 'điểm đến'} "
            f"(hoạt động đến {end_label}) dựa trên yêu cầu của người dùng: {wishes}.{diet_line}{avoid_line}\n"
            "Hãy sinh 4-8 hoạt động cụ thể phù hợp điểm đến và khung giờ (nếu đi đêm muộn thì nhớ có hoạt động buổi tối/đêm như chợ đêm, acoustic bar, ăn khuya — trừ khi nằm trong mục tránh). "
            "Tên mỗi hoạt động (name) nên ngắn gọn 2-4 từ tiếng Việt có dấu, sát cụm tìm được trên Google Maps (vd 'Đồi săn mây', 'Nhà hàng chay', 'Nông trại tham quan', 'Chợ đêm ăn vặt'). "
            "Đánh đầy đủ tag '<category>.<subcategory>.<specific>' và facets ('mood:', 'view:', 'setting:', 'aesthetic:', 'time_context:')."
        )
        raw: str | None = None
        prefer_groq = getattr(http.settings, "chat_provider", "gemini") == "groq"
        order = ("groq", "gemini") if prefer_groq else ("gemini", "groq")
        for provider in order:
            if raw is not None:
                break
            if provider == "gemini" and getattr(http.settings, "gemini_api_key", ""):
                try:
                    raw = await request_gemini_json([{"text": prompt}], http, schema, WISHES_DNA_INSTRUCTIONS, timeout=15)
                except Exception:
                    raw = None
            elif provider == "groq" and getattr(http.settings, "groq_api_key", ""):
                try:
                    raw = await request_groq_json([{"text": prompt}], http, schema, WISHES_DNA_INSTRUCTIONS, timeout=15, max_tokens=2000)
                except Exception:
                    raw = None
        if raw:
            try:
                return parse_dna(raw, 600.0, clamp_tolerance=60.0)
            except Exception:
                pass
    return _fallback_dna_from_wishes(wishes, region, day_end_hour, dietary_constraints=dietary_constraints)


async def understand_video(
    upload, http, *, video_url: str | None = None, use_demo: bool = False,
    wishes: str = "", region: str = "", day_end_hour: int = 22,
    dietary_constraints: list[str] | None = None, avoid: list[str] | None = None,
) -> tuple[ExperienceDNA, VideoSource]:
    """A. Convert a video to ExperienceDNA using frame extraction and Vision."""
    settings = http.settings
    if upload is not None and video_url is not None:
        raise PlannerError("MULTIPLE_VIDEO_SOURCES", "Chọn một tệp hoặc một link video.", 422)
    if upload is not None:
        if upload.content_type not in VIDEO_TYPES:
            raise PlannerError("VIDEO_TYPE", "Chỉ hỗ trợ MP4, MOV và WebM.", 422)
        if upload.size is not None and (upload.size == 0 or upload.size > MAX_VIDEO_BYTES):
            raise PlannerError("VIDEO_SIZE", "Video cần có dữ liệu và không quá 50 MB.", 413)
    url = parse_video_url(video_url) if video_url is not None else None
    platform = video_platform(url) if url else None
    kind = "connector" if platform else "direct_url" if url else "upload" if upload else "demo"
    if settings.demo_provider:
        if not use_demo and upload is None and url is None:
            effective_wishes = wishes.strip() or f"Tham quan các địa điểm lớn nổi bật, di tích lịch sử văn hóa và ẩm thực địa phương tại {region or 'điểm đến'}"
            status = "live" if wishes.strip() else "fixture"
            return _fallback_dna_from_wishes(effective_wishes, region, day_end_hour, dietary_constraints=dietary_constraints), VideoSource(kind="wishes", status=status, provider="Yêu cầu chat")
        return demo_dna(), VideoSource(kind=kind, status="fixture", provider=platform)
    if upload is None and url is None:
        effective_wishes = wishes.strip() or f"Tham quan các địa điểm lớn nổi bật, di tích lịch sử văn hóa và ẩm thực địa phương tại {region or 'điểm đến'}"
        dna = await analyze_wishes_to_dna(effective_wishes, region, day_end_hour, http, dietary_constraints=dietary_constraints, avoid=avoid)
        return dna, VideoSource(kind="wishes", status="live", provider="Yêu cầu chat")
    youtube_direct = settings.vision_provider == "gemini" and platform == "YouTube"
    if platform and not youtube_direct and not settings.video_connector_url:
        meta = await fetch_social_oembed(url, platform, settings)
        if meta:
            parts = [
                f"Nguồn video {platform} công khai:",
                f"Tiêu đề/caption: {meta['title']}" if meta.get("title") else "",
                f"Tác giả: {meta['author']}" if meta.get("author") else "",
                f"Mong muốn thêm của khách: {wishes.strip()}" if wishes.strip() else "",
            ]
            combined = " · ".join(p for p in parts if p)
            dna = await analyze_wishes_to_dna(combined, region, day_end_hour, http)
            note = f"Phân tích từ metadata công khai (oEmbed) của {platform} — tải tệp MP4 lên nếu muốn AI xem từng khung hình."
            dna = dna.model_copy(update={"unknowns": [note, *(u for u in dna.unknowns if u != note)]})
            return dna, VideoSource(kind="social_oembed", status="live", provider=f"{platform} · Metadata công khai")
        raise PlannerError(
            "VIDEO_CONNECTOR_REQUIRED",
            f"Chưa có connector được cấp quyền cho link {platform}.",
            422,
            action_hint=f"Bạn có thể tải tệp video {platform} (MP4/MOV) lên trực tiếp hoặc mô tả ngắn điều bạn thích trong khung chat.",
        )
    vision = "gemini" if youtube_direct else settings.frame_provider
    variable = f"{vision.upper()}_API_KEY"
    if not getattr(settings, variable.lower()):
        raise PlannerError("AI_NOT_CONFIGURED", f"Chưa cấu hình {variable} cho phân tích video thật.", 503)
    if youtube_direct:
        uri = canonical_youtube_url(url)
        if isinstance(http, ProviderHTTP) and (cached_dna := _YOUTUBE_DNA_CACHE.get(uri)):
            return cached_dna, VideoSource(kind="youtube", status="live", provider="YouTube")
        try:
            dna = await analyze_youtube(url, http)
        except PlannerError as error:
            is_transient = error.code == "PROVIDER_UNAVAILABLE" or any(
                detail.get("upstreamStatus") in (429, 503) for detail in error.details
            )
            is_bad_request = any(detail.get("upstreamStatus") == 400 for detail in error.details)
            if (is_transient or is_bad_request) and settings.groq_api_key:
                duration_s = await youtube_duration(uri, http) or MAX_VIDEO_SECONDS
                transcript = await fetch_youtube_transcript(uri, http)
                meta = _YOUTUBE_META.get(uri, "")
                if meta or transcript:
                    dna = await analyze_youtube_transcript_with_groq(uri, float(duration_s), meta, transcript, http)
                    if is_bad_request:
                        note = "Gemini chưa đọc trực tiếp được video YouTube này (mã 400); đã phân tích từ tiêu đề, mô tả và phụ đề công khai bằng Groq."
                        dna = dna.model_copy(update={"unknowns": [note, *(u for u in dna.unknowns if u != note)]})
                    if isinstance(http, ProviderHTTP):
                        _YOUTUBE_DNA_CACHE[uri] = dna
                    return dna, VideoSource(kind="youtube", status="live", provider="YouTube · Phụ đề (Groq)")
            if settings.frame_provider == "groq" and settings.groq_api_key and is_transient:
                raise PlannerError(error.code, f"{error.message} Nếu có tệp video gốc, hãy tải lên để dùng Groq.",
                                   error.status, error.details) from error
            raise

        async def youtube_scene(start, end):
            return [{"fileData": {"fileUri": uri}, "videoMetadata": {
                "startOffset": f"{start}s", "endOffset": f"{end}s", "fps": 1,
            }}]

        duration_bound = max((item.endSeconds for item in dna.activities), default=0)
        if not (isinstance(http, ProviderHTTP) and (dna.groups or duration_bound > 600)):
            dna = await add_groups(dna, http, duration_bound, youtube_scene)
        if isinstance(http, ProviderHTTP) and not any(u.startswith("Chưa đọc được ") for u in dna.unknowns):
            _YOUTUBE_DNA_CACHE[uri] = dna
        return dna, VideoSource(kind="youtube", status="live", provider="YouTube")
    with tempfile.TemporaryDirectory(prefix="vibe2vn-") as folder:
        path = Path(folder) / "input.video"
        if url:
            provider = await download_video(url, path, settings)
            if provider:
                kind, platform = "connector", provider
        else:
            await save_upload(upload, path)
        frames = await extract_local_frames(path, settings)
        analyze = {"groq": analyze_groq_frames, "gemini": analyze_gemini_frames, "openai": analyze_frames}[vision]
        dna = await analyze(frames, http)
        if vision == "gemini":
            async def local_scene(start, end):
                return await extract_scene(path, settings, start, end)

            dna = await add_groups(dna, http, frames.duration_seconds, local_scene)
        if vision == "groq":
            async def review(group, current_dna):
                return await verify_groq_group(group, current_dna, path, frames.duration_seconds, http)

            dna = await add_groups(dna, http, frames.duration_seconds, request_json=request_groq_json, review_group=review)
            platform = platform or "Groq"
    return dna, VideoSource(kind=kind, status="live", provider=platform)
