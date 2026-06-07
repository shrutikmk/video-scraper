"""In-memory download job state and progress tracking."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"


@dataclass
class SegmentState:
    index: int
    title: str
    status: str = "pending"
    percent: float = 0.0
    status_text: str = ""
    file_path: str | None = None
    error: str | None = None


@dataclass
class Job:
    job_id: str
    url: str
    segments: list[SegmentState]
    status: JobStatus = JobStatus.PENDING
    events: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def push_event(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, **data}
        with self._lock:
            self.events.append(payload)

    def drain_events(self, from_index: int) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            new_events = self.events[from_index:]
            return new_events, len(self.events)


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self, url: str, segment_titles: list[str]) -> Job:
        job_id = uuid.uuid4().hex
        segments = [
            SegmentState(index=i, title=title)
            for i, title in enumerate(segment_titles)
        ]
        job = Job(job_id=job_id, url=url, segments=segments)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)


job_store = JobStore()
