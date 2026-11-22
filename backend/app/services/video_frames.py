import asyncio
import base64
import json
import tempfile
from pathlib import Path
from app.errors import PlannerError

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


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


async def extract_frames(upload, settings):
    if upload.content_type not in ("video/mp4", "video/webm", "video/quicktime"):
        raise PlannerError("VIDEO_TYPE", "Chỉ hỗ trợ MP4, MOV và WebM, tối đa 50 MB, 180 giây.", 422)
    # Filename never becomes a path. TemporaryDirectory removes video and frames on all exits.
    with tempfile.TemporaryDirectory(prefix="vibe2vn-") as folder:
        path = Path(folder) / "input.video"
        size = 0
        with path.open("wb") as stream:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise PlannerError("VIDEO_SIZE", "Video vượt giới hạn 50 MB.", 413)
                stream.write(chunk)
        if size == 0:
            raise PlannerError("EMPTY_VIDEO", "Video rỗng.", 422)
        try:
            metadata = json.loads(await run_process(settings.ffprobe_bin, "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(path)))
            duration = float(metadata["format"]["duration"])
        except (KeyError, ValueError) as exc:
            raise PlannerError("INVALID_VIDEO", "Không xác minh được thời lượng video.", 422) from exc
        if not 0 < duration <= 180 or not any(s.get("codec_type") == "video" for s in metadata.get("streams", [])):
            raise PlannerError("VIDEO_DURATION", "Video cần có hình ảnh và dài không quá 180 giây.", 422)
        frames = []
        for index in range(8):
            output = Path(folder) / f"frame-{index}.jpg"
            await run_process(settings.ffmpeg_bin, "-v", "error", "-protocol_whitelist", "file,pipe", "-ss", str(duration * (index + .5) / 8), "-i", str(path), "-frames:v", "1", "-vf", "scale=768:768:force_original_aspect_ratio=decrease", "-q:v", "4", "-y", str(output))
            if output.exists():
                frames.append(base64.b64encode(output.read_bytes()).decode())
        if len(frames) < 6:
            raise PlannerError("VIDEO_FRAMES", "Không trích được ít nhất 6 khung hình rõ ràng.", 422)
        return frames
