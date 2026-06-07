"""Video metadata extraction and segment downloads via yt-dlp (Twitch + YouTube)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlparse

import yt_dlp
from yt_dlp.utils import download_range_func

from app.jobs import Job, JobStatus, job_store
from app.timestamps import TimeRange, format_timestamp


TWITCH_VOD_PATTERN = re.compile(
    r"https?://(?:www\.)?twitch\.tv/videos/(\d+)",
    re.IGNORECASE,
)

YOUTUBE_ID_PATTERN = re.compile(r"^[\w-]{11}$")

DOWNLOADS_DIR = Path.home() / "Downloads"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

YOUTUBE_MUXED_FORMAT = (
    "best[acodec!=none][vcodec!=none][ext=mp4]/"
    "best[acodec!=none][vcodec!=none]/best"
)

INVALID_URL_MESSAGE = (
    "Invalid video URL. Expected a Twitch VOD "
    "(https://www.twitch.tv/videos/<id>) or YouTube video "
    "(https://www.youtube.com/watch?v=<id>, https://youtu.be/<id>, etc.)."
)


class VodError(Exception):
    pass


@dataclass(frozen=True)
class VideoSource:
    platform: Literal["twitch", "youtube"]
    id: str
    url: str


@dataclass
class VodInfo:
    id: str
    title: str
    thumbnail: str
    duration_seconds: float
    duration_label: str
    embed_url: str
    url: str
    platform: Literal["twitch", "youtube"]


def _parse_youtube_id(url: str) -> str | None:
    stripped = url.strip()

    if re.search(r"youtube\.com/playlist\b", stripped, re.IGNORECASE):
        raise VodError("Playlist URLs are not supported. Paste a single video link.")

    if re.search(
        r"youtube\.com/(?:channel/|c/|@|user/)",
        stripped,
        re.IGNORECASE,
    ):
        raise VodError("Channel URLs are not supported. Paste a single video link.")

    for pattern in (
        r"https?://youtu\.be/([\w-]{11})",
        r"https?://(?:www\.)?youtube\.com/shorts/([\w-]{11})",
        r"https?://(?:www\.)?youtube\.com/embed/([\w-]{11})",
        r"https?://(?:www\.)?youtube\.com/live/([\w-]{11})",
    ):
        match = re.search(pattern, stripped, re.IGNORECASE)
        if match:
            return match.group(1)

    parsed = urlparse(stripped)
    host = parsed.netloc.lower().split(":", 1)[0]
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        video_ids = parse_qs(parsed.query).get("v", [])
        if video_ids and YOUTUBE_ID_PATTERN.match(video_ids[0]):
            return video_ids[0]

    return None


def parse_video_url(url: str) -> VideoSource:
    stripped = url.strip()
    if not stripped:
        raise VodError(INVALID_URL_MESSAGE)

    twitch_match = TWITCH_VOD_PATTERN.search(stripped)
    if twitch_match:
        vod_id = twitch_match.group(1)
        return VideoSource(
            platform="twitch",
            id=vod_id,
            url=f"https://www.twitch.tv/videos/{vod_id}",
        )

    youtube_id = _parse_youtube_id(stripped)
    if youtube_id:
        return VideoSource(
            platform="youtube",
            id=youtube_id,
            url=f"https://www.youtube.com/watch?v={youtube_id}",
        )

    raise VodError(INVALID_URL_MESSAGE)


def _resolve_cookies_file(env_var: str, default_filenames: tuple[str, ...]) -> str | None:
    explicit = os.environ.get(env_var)
    if explicit:
        return explicit
    for name in default_filenames:
        candidate = PROJECT_ROOT / name
        if candidate.is_file():
            return str(candidate)
    return None


def _base_ydl_opts(platform: Literal["twitch", "youtube"]) -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }

    if platform == "youtube":
        opts["format"] = YOUTUBE_MUXED_FORMAT
        cookies_file = _resolve_cookies_file(
            "YOUTUBE_COOKIES_FILE",
            ("www.youtube.com_cookies.txt",),
        )
    else:
        cookies_file = _resolve_cookies_file(
            "TWITCH_COOKIES_FILE",
            ("www.twitch.tv_cookies.txt",),
        )

    if cookies_file:
        opts["cookiefile"] = cookies_file

    return opts


def _friendly_download_error(
    exc: Exception,
    platform: Literal["twitch", "youtube"] | None = None,
) -> str:
    msg = str(exc)
    if "login" in msg.lower() or "401" in msg or "403" in msg:
        if platform == "youtube":
            return (
                "This video may require login. "
                "Set YOUTUBE_COOKIES_FILE to a cookies.txt export."
            )
        return (
            "This VOD may require login. "
            "Set TWITCH_COOKIES_FILE to a cookies.txt export."
        )
    if "ffmpeg" in msg.lower() or "ffprobe" in msg.lower():
        return "ffmpeg is required. Install with: brew install ffmpeg"
    return msg or "Download failed"


def sanitize_filename(title: str) -> str:
    cleaned = INVALID_FILENAME_CHARS.sub("", title.strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "clip"


def resolve_output_path(title: str, ext: str) -> Path:
    base = sanitize_filename(title)
    candidate = DOWNLOADS_DIR / f"{base}.{ext}"
    if not candidate.exists():
        return candidate

    counter = 2
    while True:
        candidate = DOWNLOADS_DIR / f"{base}-{counter}.{ext}"
        if not candidate.exists():
            return candidate
        counter += 1


def _extract_info(url: str, platform: Literal["twitch", "youtube"]) -> dict:
    ydl_opts = _base_ydl_opts(platform)
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise VodError(_friendly_download_error(exc, platform)) from exc

    if not info:
        raise VodError("Could not fetch video metadata")
    return info


def _get_stream_url(url: str, platform: Literal["twitch", "youtube"]) -> str:
    info = _extract_info(url, platform)
    stream_url = info.get("url")
    if not stream_url:
        raise VodError("Could not resolve video stream URL")
    return stream_url


def _probe_duration(stream_url: str) -> float:
    if not shutil.which("ffprobe"):
        return 0.0

    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                stream_url,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        return 0.0

    if result.returncode != 0:
        return 0.0

    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def _embed_url(source: VideoSource) -> str:
    if source.platform == "youtube":
        return f"https://www.youtube.com/embed/{source.id}"
    return (
        f"https://player.twitch.tv/?video=v{source.id}"
        "&parent=localhost&parent=127.0.0.1"
    )


def fetch_video_info(source: VideoSource) -> VodInfo:
    info = _extract_info(source.url, source.platform)

    title = info.get("title") or f"{source.platform.title()} video {source.id}"
    thumbnail = info.get("thumbnail") or ""
    duration = float(info.get("duration") or 0)

    if duration <= 0:
        try:
            stream_url = info.get("url") or _get_stream_url(source.url, source.platform)
            duration = _probe_duration(stream_url)
        except VodError:
            duration = 0.0

    return VodInfo(
        id=source.id,
        title=title,
        thumbnail=thumbnail,
        duration_seconds=duration,
        duration_label=format_timestamp(duration) if duration else "0:00:00",
        embed_url=_embed_url(source),
        url=source.url,
        platform=source.platform,
    )


def _emit_progress(job: Job, segment_index: int, percent: float, status_text: str) -> None:
    seg = job.segments[segment_index]
    seg.percent = round(min(100.0, max(0.0, percent)), 1)
    seg.status = "downloading"
    seg.status_text = status_text
    job.push_event(
        "progress",
        {
            "index": segment_index,
            "percent": seg.percent,
            "status_text": status_text,
        },
    )


def _remux_to_mov(source: Path, dest: Path) -> None:
    if not shutil.which("ffmpeg"):
        raise VodError("ffmpeg is required for .mov output. Install with: brew install ffmpeg")

    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise VodError(result.stderr.strip() or "ffmpeg remux to .mov failed")
    source.unlink(missing_ok=True)


def _ffmpeg_clip(
    stream_url: str,
    time_range: TimeRange,
    output_path: Path,
    job: Job,
    segment_index: int,
) -> None:
    if not shutil.which("ffmpeg"):
        raise VodError("ffmpeg is required. Install with: brew install ffmpeg")

    clip_duration = time_range.duration_seconds
    if output_path.suffix.lower() == ".mp4":
        temp_mp4 = output_path
    else:
        temp_mp4 = output_path.with_name(f"{output_path.stem}.clip.mp4")
    title = job.segments[segment_index].title

    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        str(time_range.start_seconds),
        "-t",
        str(clip_duration),
        "-i",
        stream_url,
        "-c",
        "copy",
        "-avoid_negative_ts",
        "make_zero",
        "-progress",
        "pipe:1",
        "-nostats",
        str(temp_mp4),
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )

    assert proc.stdout is not None
    for line in proc.stdout:
        if not line.startswith("out_time_ms="):
            continue
        value = line.strip().split("=", 1)[1]
        if value in {"", "N/A"}:
            continue
        try:
            out_seconds = int(value) / 1_000_000
        except ValueError:
            continue
        percent = (out_seconds / clip_duration * 100) if clip_duration else 0.0
        _emit_progress(
            job,
            segment_index,
            percent,
            f"Downloading {title} — {percent:.0f}%",
        )

    return_code = proc.wait()
    if return_code != 0:
        temp_mp4.unlink(missing_ok=True)
        raise VodError("ffmpeg failed to clip this segment")

    if output_path.suffix.lower() == ".mov":
        _remux_to_mov(temp_mp4, output_path)
        if temp_mp4.exists():
            temp_mp4.unlink()
    elif temp_mp4 != output_path:
        temp_mp4.rename(output_path)


def _ytdlp_download_segment(
    url: str,
    platform: Literal["twitch", "youtube"],
    time_range: TimeRange,
    output_path: Path,
    job: Job,
    segment_index: int,
) -> None:
    title = job.segments[segment_index].title
    clip_duration = time_range.duration_seconds

    if output_path.suffix.lower() == ".mp4":
        temp_mp4 = output_path
    else:
        temp_mp4 = output_path.with_name(f"{output_path.stem}.clip.mp4")

    def progress_hook(data: dict) -> None:
        if data.get("status") != "downloading":
            return
        downloaded = data.get("downloaded_bytes") or 0
        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        if total:
            percent = downloaded / total * 100
        else:
            percent = 0.0
        _emit_progress(
            job,
            segment_index,
            percent,
            f"Downloading {title} — {percent:.0f}%",
        )

    ydl_opts = {
        **_base_ydl_opts(platform),
        "format": "bestvideo*+bestaudio/best",
        "merge_output_format": "mp4",
        "outtmpl": str(temp_mp4.with_suffix("")),
        "download_ranges": download_range_func(
            None,
            [(time_range.start_seconds, time_range.end_seconds)],
        ),
        "force_keyframes_at_cuts": True,
        "progress_hooks": [progress_hook],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
    except Exception as exc:
        temp_mp4.unlink(missing_ok=True)
        raise VodError(_friendly_download_error(exc, platform)) from exc

    if not temp_mp4.exists():
        raise VodError("yt-dlp did not produce an output file")

    if output_path.suffix.lower() == ".mov":
        _remux_to_mov(temp_mp4, output_path)
    elif temp_mp4 != output_path:
        temp_mp4.rename(output_path)


def download_segment(
    url: str,
    platform: Literal["twitch", "youtube"],
    time_range: TimeRange,
    output_path: Path,
    job: Job,
    segment_index: int,
) -> Path:
    title = job.segments[segment_index].title
    _emit_progress(job, segment_index, 0.0, f"Downloading {title} — 0%")

    try:
        stream_url = _get_stream_url(url, platform)
        _ffmpeg_clip(stream_url, time_range, output_path, job, segment_index)
    except VodError:
        if platform != "youtube":
            raise
        _ytdlp_download_segment(
            url, platform, time_range, output_path, job, segment_index
        )

    _emit_progress(
        job,
        segment_index,
        100.0,
        f"Processing {title}…",
    )
    return output_path


def run_download_job(
    job_id: str,
    url: str,
    platform: Literal["twitch", "youtube"],
    segments: list[tuple[str, TimeRange, str]],
) -> None:
    job = job_store.get(job_id)
    if not job:
        return

    job.status = JobStatus.RUNNING
    completed: list[str] = []

    try:
        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

        for index, (title, time_range, fmt) in enumerate(segments):
            seg = job.segments[index]
            seg.status = "downloading"
            seg.percent = 0.0
            job.push_event("segment_start", {"index": index, "title": title})

            output_path = resolve_output_path(title, fmt)
            try:
                final_path = download_segment(
                    url, platform, time_range, output_path, job, index
                )
                seg.status = "done"
                seg.percent = 100.0
                seg.file_path = str(final_path)
                seg.status_text = f"Saved {final_path.name}"
                completed.append(str(final_path))
                job.push_event(
                    "segment_done",
                    {"index": index, "file_path": str(final_path)},
                )
            except Exception as exc:
                message = _friendly_download_error(exc, platform)
                seg.status = "error"
                seg.error = message
                seg.status_text = message
                job.push_event(
                    "segment_error",
                    {"index": index, "message": message},
                )

        job.status = JobStatus.DONE
        job.push_event(
            "job_done",
            {"completed": completed, "total": len(segments)},
        )
    except Exception as exc:
        job.status = JobStatus.ERROR
        job.error = str(exc)
        job.push_event("job_done", {"completed": completed, "error": str(exc)})


def start_download_job(
    url: str,
    platform: Literal["twitch", "youtube"],
    segments: list[tuple[str, TimeRange, str]],
) -> Job:
    titles = [title for title, _, _ in segments]
    job = job_store.create(url, titles)
    thread = threading.Thread(
        target=run_download_job,
        args=(job.job_id, url, platform, segments),
        daemon=True,
    )
    thread.start()
    return job
