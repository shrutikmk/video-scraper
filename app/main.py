"""FastAPI application for Video Segmenter (Twitch + YouTube)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.downloader import (
    VodError,
    fetch_video_info,
    parse_video_url,
    start_download_job,
)
from app.jobs import JobStatus, job_store
from app.timestamps import TimeRange, TimestampError, parse_range

app = FastAPI(title="Video Segmenter")

# Cache last fetched video metadata per canonical URL for duration validation
_vod_cache: dict[str, float] = {}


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


@app.post("/api/vod/info")
async def vod_info(body: VodInfoRequest):
    try:
        source = parse_video_url(body.url)
        info = fetch_video_info(source)
        _vod_cache[info.url] = info.duration_seconds
        return {
            "id": info.id,
            "title": info.title,
            "thumbnail": info.thumbnail,
            "duration_seconds": info.duration_seconds,
            "duration_label": info.duration_label,
            "embed_url": info.embed_url,
            "url": info.url,
            "platform": info.platform,
        }
    except VodError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/download")
async def start_download(body: DownloadRequest):
    try:
        source = parse_video_url(body.url)
    except VodError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    canonical_url = source.url
    max_duration = _vod_cache.get(canonical_url)
    if max_duration is None:
        try:
            info = fetch_video_info(source)
            max_duration = info.duration_seconds
            _vod_cache[info.url] = max_duration
        except VodError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed_segments: list[tuple[str, TimeRange, str]] = []
    errors: list[str] = []

    for i, seg in enumerate(body.segments):
        try:
            time_range = parse_range(seg.start, seg.end, max_duration=max_duration or None)
            title = seg.title.strip() or f"Video {i + 1}"
            parsed_segments.append((title, time_range, seg.format))
        except TimestampError as exc:
            errors.append(f"Segment {i + 1}: {exc}")

    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    job = start_download_job(canonical_url, source.platform, parsed_segments)
    return {"job_id": job.job_id}


@app.get("/api/download/{job_id}/events")
async def download_events(job_id: str):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_stream():
        cursor = 0
        while True:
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
