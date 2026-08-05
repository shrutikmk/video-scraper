"""FastAPI application for Video Segmenter (Twitch, YouTube, Twitter/X)."""

from __future__ import annotations

import asyncio
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.downloader import (
    VodError,
    YouTubeCookiesError,
    fetch_video_info,
    fetch_video_infos,
    get_youtube_cookies_file,
    parse_video_url,
    save_youtube_cookies,
    start_download_job,
)
from app.jobs import JobStatus, job_store
from app.timestamps import TimeRange, TimestampError, parse_range
from app.transcriber import (
    ALLOWED_EXTENSIONS,
    start_transcribe_job,
    transcribe_job_store,
)

app = FastAPI(title="Video Segmenter")


@dataclass
class CachedVod:
    duration_seconds: float
    is_live: bool = False


# Cache last fetched video metadata per canonical URL for duration validation
_vod_cache: dict[str, CachedVod] = {}


def _http_error(exc: VodError) -> HTTPException:
    detail: dict[str, object] = {"message": str(exc)}
    if isinstance(exc, YouTubeCookiesError):
        detail["cookies_required"] = True
    return HTTPException(status_code=400, detail=detail)


class VodInfoRequest(BaseModel):
    url: str


class SegmentRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    start: str
    end: str
    format: Literal["mp4", "mov"] = "mp4"


class DownloadRequest(BaseModel):
    url: str
    segments: list[SegmentRequest] = Field(min_length=1)


@app.get("/")
async def index():
    index_path = Path(__file__).resolve().parent.parent / "static" / "index.html"
    return FileResponse(index_path)


app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent.parent / "static")), name="static")


# Sync endpoints run in FastAPI's threadpool so slow yt-dlp metadata
# extraction never blocks the event loop (critical for bulk lookups).
def _vod_payload(info, *, is_clip: bool) -> dict:
    return {
        "id": info.id,
        "title": info.title,
        "thumbnail": info.thumbnail,
        "duration_seconds": info.duration_seconds,
        "duration_label": info.duration_label,
        "embed_url": info.embed_url,
        "url": info.url,
        "platform": info.platform,
        "is_clip": is_clip,
        "is_live": info.is_live,
        "live_status": info.live_status,
        "start_seconds": info.start_seconds,
        "playlist_index": info.playlist_index,
        "playlist_count": info.playlist_count,
    }


def _cache_vod(url: str, *, duration_seconds: float, is_live: bool) -> None:
    _vod_cache[url] = CachedVod(duration_seconds=duration_seconds, is_live=is_live)


def _cached_vod(*urls: str) -> CachedVod | None:
    for url in urls:
        cached = _vod_cache.get(url)
        if cached is not None:
            return cached
    return None


@app.post("/api/vod/info")
def vod_info(body: VodInfoRequest):
    try:
        source = parse_video_url(body.url)
        infos = fetch_video_infos(source)
        for info in infos:
            _cache_vod(
                info.url,
                duration_seconds=info.duration_seconds,
                is_live=info.is_live,
            )
        videos = [_vod_payload(info, is_clip=source.is_clip) for info in infos]
        # Keep a flat first-video payload for older clients, plus `videos` for multi.
        payload = {**videos[0], "videos": videos}
        return payload
    except VodError as exc:
        raise _http_error(exc) from exc


@app.post("/api/youtube/cookies")
async def upload_youtube_cookies(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail={"message": "No file selected."})

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail={"message": "Uploaded file is empty."})

    try:
        path, message = await asyncio.to_thread(save_youtube_cookies, content)
    except YouTubeCookiesError as exc:
        raise _http_error(exc) from exc

    return {
        "ok": True,
        "message": message,
        "path": str(path),
    }


@app.get("/api/youtube/cookies/status")
async def youtube_cookies_status():
    cookies_file = get_youtube_cookies_file()
    return {
        "configured": bool(cookies_file),
        "path": cookies_file,
    }


@app.post("/api/download")
def start_download(body: DownloadRequest):
    try:
        source = parse_video_url(body.url)
    except VodError as exc:
        raise _http_error(exc) from exc

    # Prefer the request URL (includes /video/N for multi-video Twitter posts).
    canonical_url = body.url.strip() or source.url
    cached = _cached_vod(canonical_url, source.url)
    max_duration = cached.duration_seconds if cached else None
    is_live = cached.is_live if cached else False

    if cached is None:
        try:
            info = fetch_video_info(source)
            max_duration = info.duration_seconds
            is_live = info.is_live
            _cache_vod(info.url, duration_seconds=max_duration, is_live=is_live)
            _cache_vod(canonical_url, duration_seconds=max_duration, is_live=is_live)
        except VodError as exc:
            raise _http_error(exc) from exc

    parsed_segments: list[tuple[str, TimeRange, str]] = []
    errors: list[str] = []

    for i, seg in enumerate(body.segments):
        try:
            # Live streams often report duration 0; don't treat that as a bound.
            effective_max = (
                None
                if is_live
                else (max_duration if max_duration and max_duration > 0 else None)
            )
            time_range = parse_range(seg.start, seg.end, max_duration=effective_max)
            if is_live and time_range.is_full_video:
                raise TimestampError(
                    "Live streams need an explicit start and end "
                    "(capture window from the live/DVR timeline)"
                )
            title = seg.title.strip() or f"Video {i + 1}"
            parsed_segments.append((title, time_range, seg.format))
        except TimestampError as exc:
            errors.append(f"Segment {i + 1}: {exc}")

    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    job = start_download_job(
        canonical_url,
        source.platform,
        parsed_segments,
        is_clip=source.is_clip,
        playlist_index=source.playlist_index,
        is_live=is_live,
    )
    return {"job_id": job.job_id}


@app.post("/api/transcribe")
async def start_transcribe(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail={"message": "No file selected."})

    suffix = Path(file.filename).suffix.lower()
    content_type = file.content_type or ""
    if suffix not in ALLOWED_EXTENSIONS and not content_type.startswith(
        ("video/", "audio/")
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "message": (
                    "Unsupported file type. Upload a video or audio file "
                    "(mp4, mov, mkv, webm, mp3, wav, m4a, flac, ogg, …)."
                )
            },
        )

    work_dir = Path(tempfile.mkdtemp(prefix="transcribe-"))
    upload_path = work_dir / f"upload{suffix or '.bin'}"

    def save_upload() -> int:
        size = 0
        with upload_path.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                out.write(chunk)
                size += len(chunk)
        return size

    size = await asyncio.to_thread(save_upload)
    if size == 0:
        upload_path.unlink(missing_ok=True)
        work_dir.rmdir()
        raise HTTPException(status_code=400, detail={"message": "Uploaded file is empty."})

    job = start_transcribe_job(upload_path, work_dir, file.filename)
    return {"job_id": job.job_id}


@app.get("/api/transcribe/{job_id}/events")
async def transcribe_events(job_id: str, request: Request):
    job = transcribe_job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_stream():
        cursor = 0
        while True:
            if await request.is_disconnected():
                break

            events, cursor = job.drain_events(cursor)
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"

            if job.status in ("done", "error"):
                await asyncio.sleep(0.3)
                events, cursor = job.drain_events(cursor)
                for event in events:
                    yield f"data: {json.dumps(event)}\n\n"
                break

            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/download/{job_id}/events")
async def download_events(job_id: str, request: Request):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_stream():
        cursor = 0
        while True:
            if await request.is_disconnected():
                break

            events, cursor = job.drain_events(cursor)
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"

            if job.status in (JobStatus.DONE, JobStatus.ERROR):
                await asyncio.sleep(0.3)
                events, cursor = job.drain_events(cursor)
                for event in events:
                    yield f"data: {json.dumps(event)}\n\n"
                break

            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
