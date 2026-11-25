import asyncio
import json
import socket
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import Settings
from app.errors import PlannerError
from app.providers import video_source
from app.providers.demo import demo_dna
from app.services.ai_vision import analyze_frames
from app.services import gemini_vision, video_frames
from app.services.video_frames import VideoFrame, VideoFrames
from app.services.video_understanding import understand_video


async def test_direct_url_pins_public_address_and_checks_each_redirect(monkeypatch, tmp_path):
    requests = []

    async def resolve(host, port, **_):
        address = "93.184.215.14" if host == "cdn.example.com" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    def handle(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://private.example.com/video.mp4"})

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(video_source.httpx, "AsyncClient", lambda **_: client)
    url = video_source.parse_video_url("https://cdn.example.com/video.mp4")
    with pytest.raises(PlannerError) as failure:
        await video_source.download_video(url, tmp_path / "video.mp4", Settings())
    assert failure.value.code == "VIDEO_URL_PRIVATE"
    assert len(requests) == 1
    assert requests[0].url.host == "93.184.215.14"
    assert requests[0].headers["host"] == requests[0].extensions["sni_hostname"] == "cdn.example.com"


async def test_social_video_requires_connector_and_does_not_claim_mock_is_live():
    http = AsyncMock()
    http.settings = Settings(demo_provider=False, vision_provider="openai", video_connector_url="")
    with pytest.raises(PlannerError) as failure:
        await understand_video(None, http, video_url="https://www.youtube.com/watch?v=example")
    assert failure.value.code == "VIDEO_CONNECTOR_REQUIRED"
    http.request.assert_not_called()


async def test_authorized_connector_streams_media_without_fetching_social_host(monkeypatch, tmp_path):
    captured = []

    def handle(request):
        captured.append(request)
        return httpx.Response(200, headers={"content-type": "video/mp4"}, content=b"mock-media")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(video_source.httpx, "AsyncClient", lambda **_: client)
    settings = Settings(video_connector_url="https://connector.example.com/media", video_connector_token="test")
    path = tmp_path / "video.mp4"
    platform = await video_source.download_video(
        video_source.parse_video_url("https://youtu.be/example"), path, settings
    )
    assert platform == "YouTube" and path.read_bytes() == b"mock-media"
    assert len(captured) == 1 and captured[0].url.host == "connector.example.com"
    assert captured[0].headers["authorization"] == "Bearer test"
    assert json.loads(captured[0].content) == {"url": "https://youtu.be/example", "platform": "YouTube"}


async def test_vision_sends_timestamped_frames_and_validates_activity_bounds():
    http = AsyncMock()
    http.settings = Settings(openai_api_key="test")
    payload = demo_dna().model_dump()
    payload["activities"].reverse()
    http.request.return_value = {
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(payload)}]}],
    }
    video = VideoFrames(24, [VideoFrame(1.5, "sample")])
    dna = await analyze_frames(video, http)
    body = http.request.await_args.kwargs["json"]
    assert "Frame at 1.500 seconds" in body["input"][0]["content"][1]["text"]
    schema = body["text"]["format"]["schema"]
    assert "activities" in schema["required"]
    assert [a.startSeconds for a in dna.activities] == [0, 8, 16]
    with pytest.raises(PlannerError, match="ExperienceDNA"):
        await analyze_frames(VideoFrames(12, video.samples), http)


async def test_gemini_analyzes_public_youtube_directly(monkeypatch):
    monkeypatch.setattr(gemini_vision, "youtube_duration", AsyncMock(return_value=24))
    http = AsyncMock()
    http.settings = Settings(
        demo_provider=False, vision_provider="gemini", gemini_api_key="test", video_connector_url="",
        file_vision_provider="groq", groq_api_key="test-file-key",
    )
    http.request.return_value = {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": demo_dna().model_dump_json()}]}}],
    }
    dna, source = await understand_video(None, http, video_url="https://youtu.be/9hE5-98ZeCg?si=secret")
    assert dna.activities and source.kind == "youtube" and source.status == "live"
    assert http.request.await_count == 2
    assert all("generativelanguage.googleapis.com" in call.args[1] for call in http.request.await_args_list)
    payload = http.request.await_args_list[0].kwargs["json"]
    video = payload["contents"][0]["parts"][0]
    assert video["fileData"]["fileUri"] == "https://www.youtube.com/watch?v=9hE5-98ZeCg"
    assert "endOffset" not in video["videoMetadata"]
    assert payload["generationConfig"]["responseMimeType"] == "application/json"
    with pytest.raises(PlannerError) as failure:
        await understand_video(None, http, video_url="https://www.youtube.com/@creator")
    assert failure.value.code == "VIDEO_URL_INVALID"


async def test_uploaded_frames_use_configured_groq_provider(monkeypatch):
    from app.services import groq_vision, video_understanding

    http = AsyncMock()
    http.settings = Settings(demo_provider=False, vision_provider="gemini", gemini_api_key="",
                             file_vision_provider="groq", groq_api_key="test-groq-key")
    upload = AsyncMock(content_type="video/mp4", size=123)
    frames = VideoFrames(25, [])
    monkeypatch.setattr(video_understanding, "save_upload", AsyncMock())
    monkeypatch.setattr(video_understanding, "extract_local_frames", AsyncMock(return_value=frames))
    monkeypatch.setattr(groq_vision, "frame_sheet", AsyncMock(return_value=[
        {"inlineData": {"mimeType": "image/jpeg", "data": "dGVzdA=="}},
    ]))
    response = {"choices": [{"finish_reason": "stop", "message": {"content": demo_dna().model_dump_json()}}]}
    http.request.side_effect = [response, {"choices": [{"finish_reason": "stop", "message": {"content": '{"groups":[]}'}}]}]

    dna, source = await understand_video(upload, http)

    assert dna.activities and source.kind == "upload" and source.provider == "Groq"
    assert all(call.args[1] == groq_vision.GROQ_COMPLETIONS for call in http.request.await_args_list)
    payload = http.request.await_args_list[0].kwargs["json"]
    assert payload["messages"][1]["content"][0]["image_url"]["url"] == "data:image/jpeg;base64,dGVzdA=="
    assert payload["response_format"]["json_schema"]["strict"] is True


async def test_gemini_offsets_long_youtube_segments(monkeypatch):
    monkeypatch.setattr(gemini_vision, "youtube_duration", AsyncMock(return_value=4148))
    http = AsyncMock()
    http.settings = Settings(vision_provider="gemini", gemini_api_key="test")
    http.request.return_value = {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": demo_dna().model_dump_json()}]}}],
    }
    dna = await gemini_vision.analyze_youtube(httpx.URL("https://youtu.be/9hE5-98ZeCg"), http)
    windows = [
        call.kwargs["json"]["contents"][0]["parts"][0]["videoMetadata"]
        for call in http.request.await_args_list
    ]
    assert len(windows) == 7
    assert windows[0]["startOffset"] == "0s"
    assert windows[-1]["endOffset"] == "4148s"
    assert all(a["endOffset"] == b["startOffset"] for a, b in zip(windows, windows[1:]))
    assert len(dna.activities) == 21
    assert dna.activities[-1].startSeconds > 3500


async def test_gemini_skips_queued_youtube_segments_after_quota_error(monkeypatch):
    monkeypatch.setattr(gemini_vision, "youtube_duration", AsyncMock(return_value=4148))
    http = AsyncMock()
    http.settings = Settings(vision_provider="gemini", gemini_api_key="test")
    http.request.side_effect = PlannerError("PROVIDER_ERROR", "Gemini quota", 502, [{"upstreamStatus": 429}])

    with pytest.raises(PlannerError, match="Gemini quota"):
        await gemini_vision.analyze_youtube(httpx.URL("https://youtu.be/9hE5-98ZeCg"), http)

    http.request.assert_awaited_once()
    assert http.request.await_args.kwargs["retry_rate_limited"] is False


async def test_long_mp4_samples_through_the_end(monkeypatch, tmp_path):
    async def run_process(_command, *args):
        if "-show_entries" in args:
            return b'{"format":{"duration":"3660"},"streams":[{"codec_type":"video"}]}'
        Path(args[-1]).write_bytes(b"frame")
        return b""

    monkeypatch.setattr(video_frames, "run_process", run_process)
    frames = await video_frames.extract_local_frames(tmp_path / "video.mp4", Settings())
    assert frames.duration_seconds == 3660
    assert len(frames.samples) == 36
    assert frames.samples[0].at_seconds < 60
    assert frames.samples[-1].at_seconds > 3600


async def test_youtube_reads_metadata_keeps_audio_and_skips_redundant_grouping(monkeypatch):
    html_page = (
        b'<html><head>'
        b'<meta itemprop="name" content="Phuket Zipline &amp; ATV">'
        b'<meta itemprop="description" content="Choi zipline va lai ATV o Phuket">'
        b'<meta itemprop="duration" content="PT1M30S">'
        b'</head></html>'
    )

    def handle(_request):
        return httpx.Response(200, content=html_page)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    dna_with_group = demo_dna().model_copy(update={
        "groups": [{
            "title": "Khu trò chơi rừng", "scope": "same_venue", "status": "confirmed",
            "context": "Cùng khu zipline", "evidence": "Thấy bảng hiệu và lời thoại",
            "activityIndices": [0, 1], "requiredIndices": [0, 1],
        }]
    })
    http = AsyncMock()
    http.client = client
    http.settings = Settings(demo_provider=False, vision_provider="gemini", gemini_api_key="test")
    http.request.return_value = {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": dna_with_group.model_dump_json()}]}}],
    }
    try:
        dna, _ = await understand_video(None, http, video_url="https://youtu.be/9hE5-98ZeCg")
    finally:
        await client.aclose()

    assert http.request.await_count == 1
    assert dna.groups and dna.groups[0].title == "Khu trò chơi rừng"
    parts = http.request.await_args.kwargs["json"]["contents"][0]["parts"]
    assert "contentLayers" not in parts[0]["videoMetadata"]
    assert "Phuket Zipline & ATV" in parts[1]["text"]


def test_parse_dna_sorts_activities_remaps_groups_and_sanitizes_overlaps():
    from app.services.ai_vision import parse_dna

    raw = json.dumps({
        "scenes": ["rừng", "biển"], "mood": ["sôi động"], "activityTags": ["explore"],
        "aestheticTags": ["nature"], "unknowns": [], "confidence": 0.9,
        "activities": [
            {"name": "Lái xe ATV", "startSeconds": 20, "endSeconds": 40, "features": ["đường rừng"], "tags": ["explore"]},
            {"name": "Trượt Zipline", "startSeconds": 5, "endSeconds": 20, "features": ["trên cao"], "tags": ["explore"]},
            {"name": "Lái mô tô nước Jet Ski", "startSeconds": 50, "endSeconds": 70, "features": ["biển"], "tags": ["sea"]},
        ],
        "groups": [
            {"title": "Khu trò chơi rừng", "scope": "same_service", "status": "confirmed",
             "context": "Cùng khu zipline và ATV", "evidence": "Cùng mặc đồ bảo hộ",
             "activityIndices": [1, 0, 99], "requiredIndices": [1, 0]},
            {"title": "Nhóm trùng không hợp lệ", "scope": "same_venue", "status": "unclear",
             "context": "Trùng index", "evidence": "Thiếu",
             "activityIndices": [0, 2], "requiredIndices": [2]},
        ],
    })
    dna = parse_dna(raw, 100)
    assert [a.name for a in dna.activities] == ["Trượt Zipline", "Lái xe ATV", "Lái mô tô nước Jet Ski"]
    assert len(dna.groups) == 1
    assert dna.groups[0].activityIndices == [0, 1]
    assert dna.groups[0].requiredIndices == [0, 1]


async def test_analyze_youtube_merges_boundary_activity_and_keeps_groups(monkeypatch):
    monkeypatch.setattr(gemini_vision, "youtube_duration", AsyncMock(return_value=1200))
    seg1 = {
        "scenes": ["rừng"], "mood": ["vui"], "activityTags": ["explore"], "aestheticTags": ["nature"],
        "unknowns": [], "confidence": 0.9,
        "activities": [
            {"name": "Lái mô tô nước Jet Ski", "startSeconds": 100, "endSeconds": 200, "features": ["biển"], "tags": ["sea"]},
            {"name": "Trượt Zipline", "startSeconds": 580, "endSeconds": 600, "features": ["phần đầu"], "tags": ["explore"]},
        ],
        "groups": [],
    }
    seg2 = {
        "scenes": ["rừng"], "mood": ["vui"], "activityTags": ["explore"], "aestheticTags": ["nature"],
        "unknowns": [], "confidence": 0.9,
        "activities": [
            {"name": "Trượt Zipline", "startSeconds": 0, "endSeconds": 120, "features": ["tiếp tục"], "tags": ["explore"]},
            {"name": "Lái xe địa hình ATV", "startSeconds": 130, "endSeconds": 240, "features": ["cùng khu"], "tags": ["explore"]},
        ],
        "groups": [{
            "title": "Tổ hợp Zipline & ATV", "scope": "same_service", "status": "confirmed",
            "context": "Cùng khu trò chơi rừng", "evidence": "Đi liền mạch",
            "activityIndices": [0, 1], "requiredIndices": [0, 1],
        }],
    }
    http = AsyncMock()
    http.settings = Settings(vision_provider="gemini", gemini_api_key="test")
    http.request.side_effect = [
        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(seg1)}]}}]},
        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(seg2)}]}}]},
    ]
    dna = await gemini_vision.analyze_youtube(httpx.URL("https://youtu.be/9hE5-98ZeCg"), http)
    assert [a.name for a in dna.activities] == ["Lái mô tô nước Jet Ski", "Trượt Zipline", "Lái xe địa hình ATV"]
    assert (dna.activities[1].startSeconds, dna.activities[1].endSeconds) == (580, 720)
    assert len(dna.groups) == 1
    assert dna.groups[0].activityIndices == [1, 2]


def test_parse_dna_normalizes_equal_times_segment_offsets_and_overruns():
    from app.services.ai_vision import parse_dna

    raw = f"""```json
    {{
        "scenes": ["biển"],
        "mood": ["chill"],
        "activityTags": ["sea"],
        "aestheticTags": ["sea"],
        "unknowns": [],
        "confidence": 85,
        "extraField": "ignored",
        "activities": [
            {{"name": "Ngắm bình minh", "startSeconds": 610, "endSeconds": 610, "features": ["biển"], "tags": ["sea"]}},
            {{"name": "Chèo kayak", "startSeconds": 640, "endSeconds": 625, "features": ["thể thao biển"], "tags": ["sea"]}},
            {{"name": "Ăn sáng", "startSeconds": 680, "endSeconds": 730, "features": ["ăn nhẹ"], "tags": ["food"]}}
        ],
        "groups": [
            {{"title": "Combo biển", "scope": "invalid_scope", "status": "invalid_status",
              "context": "Cùng bãi biển", "evidence": "Đi liền",
              "activityIndices": [0, 1], "requiredIndices": [0]}}
        ]
    }}
    ```"""
    dna = parse_dna(raw, 120, start_offset=600, clamp_tolerance=30)
    assert dna.confidence == 0.85
    assert [(a.startSeconds, a.endSeconds) for a in dna.activities] == [(10.0, 14.0), (25.0, 40.0), (80.0, 120.0)]
    assert dna.groups[0].scope == "same_venue"
    assert dna.groups[0].status == "unclear"


async def test_youtube_falls_back_to_groq_transcript_when_gemini_503(monkeypatch):
    from app.services import video_understanding

    monkeypatch.setattr(video_understanding, "analyze_youtube", AsyncMock(
        side_effect=PlannerError("PROVIDER_ERROR", "Gemini 503", 502, [{"provider": "Gemini", "upstreamStatus": 503}])
    ))
    monkeypatch.setattr(video_understanding, "youtube_duration", AsyncMock(return_value=180))
    monkeypatch.setattr(video_understanding, "fetch_youtube_transcript", AsyncMock(return_value="[10s] Ăn bánh khọt Vũng Tàu"))
    monkeypatch.setitem(gemini_vision._YOUTUBE_META, "https://www.youtube.com/watch?v=9hE5-98ZeCg", "Tiêu đề: Vũng Tàu Vlog")

    http = AsyncMock()
    http.settings = Settings(
        demo_provider=False, vision_provider="gemini", gemini_api_key="test",
        file_vision_provider="groq", groq_api_key="test-groq",
    )
    http.request.return_value = {
        "choices": [{"finish_reason": "stop", "message": {"content": demo_dna().model_dump_json()}}]
    }

    dna, source = await understand_video(None, http, video_url="https://youtu.be/9hE5-98ZeCg")
    assert source.provider == "YouTube · Phụ đề (Groq)"
    assert any("Groq" in note for note in dna.unknowns)
