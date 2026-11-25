import asyncio
import base64
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.errors import PlannerError
from app.providers.video_source import MAX_VIDEO_BYTES, VIDEO_TYPES
from app.schemas import MAX_VIDEO_SECONDS

INPUT_OPTIONS = ("-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm")


@dataclass(frozen=True)
class VideoFrame:
    at_seconds: float
    base64_jpeg: str


@dataclass(frozen=True)
class VideoFrames:
    duration_seconds: float
    samples: list[VideoFrame]


async def run_process(*args):
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError as exc:
        raise PlannerError("FFMPEG_MISSING", "Backend cần FFmpeg và FFprobe để phân tích video thật.", 503) from exc
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=35)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.communicate()
        raise
    if proc.returncode:
        raise PlannerError("INVALID_VIDEO", "Không đọc được video. Hãy dùng MP4, WebM hoặc MOV hợp lệ.", 422)
    return stdout


async def save_upload(upload, path: Path):
    if upload.content_type not in VIDEO_TYPES:
        raise PlannerError("VIDEO_TYPE", "Chỉ hỗ trợ MP4, MOV và WebM, tối đa 50 MB.", 422)
    size = 0
    with path.open("wb") as stream:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_VIDEO_BYTES:
                raise PlannerError("VIDEO_SIZE", "Video vượt giới hạn 50 MB.", 413)
            stream.write(chunk)
    if size == 0:
        raise PlannerError("EMPTY_VIDEO", "Video rỗng.", 422)


async def extract_scene(path: Path, settings, start: int, end: int) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="vibe2vn-scene-") as folder:
        target = Path(folder) / "scene-%03d.jpg"
        await run_process(
            settings.ffmpeg_bin, "-v", "error", *INPUT_OPTIONS, "-ss", str(start), "-i", str(path),
            "-t", str(end - start), "-vf", "fps=1,scale=640:640:force_original_aspect_ratio=decrease",
            "-q:v", "5", str(target),
        )
        parts = []
        for index, image in enumerate(sorted(Path(folder).glob("scene-*.jpg"))):
            parts.extend([
                {"text": f"Mốc video khoảng {start + index} giây."},
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image.read_bytes()).decode()}},
            ])
        return parts


async def extract_local_frames(path: Path, settings) -> VideoFrames:
    try:
        metadata = json.loads(await run_process(settings.ffprobe_bin, "-v", "error", *INPUT_OPTIONS, "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)))
        duration = float(metadata["format"]["duration"])
    except (KeyError, ValueError) as exc:
        raise PlannerError("INVALID_VIDEO", "Không xác minh được thời lượng video.", 422) from exc
    if not 0 < duration <= MAX_VIDEO_SECONDS or not any(s.get("codec_type") == "video" for s in metadata.get("streams", [])):
        raise PlannerError("VIDEO_DURATION", "Video cần có hình ảnh và dài không quá 3 giờ.", 422)
    sample_count = min(36, max(8, math.ceil(duration / 30)))
    slots = asyncio.Semaphore(4)

    async def sample_at(index: int) -> VideoFrame | None:
        timestamp = duration * (index + .5) / sample_count
        async with slots:
            return await extract_frame(path, settings, timestamp, path.with_name(f"frame-{index}.jpg"))

    extracted = await asyncio.gather(*(sample_at(index) for index in range(sample_count)))
    frames = [frame for frame in extracted if frame is not None]
    if len(frames) < 6:
        raise PlannerError("VIDEO_FRAMES", "Không trích được ít nhất 6 khung hình rõ ràng.", 422)
    return VideoFrames(duration, frames)


async def extract_frame(path: Path, settings, timestamp: float, output: Path) -> VideoFrame | None:
    await run_process(settings.ffmpeg_bin, "-v", "error", *INPUT_OPTIONS, "-ss", str(timestamp), "-i", str(path),
                      "-frames:v", "1", "-vf", "scale=768:768:force_original_aspect_ratio=decrease", "-q:v", "4", "-y", str(output))
    return VideoFrame(timestamp, base64.b64encode(output.read_bytes()).decode()) if output.exists() else None
