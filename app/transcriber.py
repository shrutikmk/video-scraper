"""Local Whisper transcription with background jobs and progress events."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WHISPER_MODEL_NAME = os.environ.get("WHISPER_MODEL", "small")
WHISPER_MODEL_DIR = Path(
    os.environ.get("WHISPER_MODEL_DIR", str(Path.home() / "models" / "whisper"))
)

# Rough real-time factor for the small model on Apple Silicon; used only to
# estimate transcription progress (elapsed / (duration * RTF)).
TRANSCRIBE_RTF = 0.12

ALLOWED_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v",
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma",
}


class TranscribeError(Exception):
    pass


@dataclass
class TranscribeJob:
    job_id: str
    filename: str
    status: str = "pending"  # pending | running | done | error
    events: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def push_event(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {"type": event_type, **data}
        with self._lock:
            self.events.append(payload)

    def drain_events(self, from_index: int) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            new_events = self.events[from_index:]
            return new_events, len(self.events)


class TranscribeJobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, TranscribeJob] = {}
        self._lock = threading.Lock()

    def create(self, filename: str) -> TranscribeJob:
        job = TranscribeJob(job_id=uuid.uuid4().hex, filename=filename)
        with self._lock:
            self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> TranscribeJob | None:
        with self._lock:
            return self._jobs.get(job_id)


transcribe_job_store = TranscribeJobStore()

_model_lock = threading.Lock()
_model = None


def model_file_path() -> Path:
    return WHISPER_MODEL_DIR / f"{WHISPER_MODEL_NAME}.pt"


def _pick_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _load_model():
    global _model
    with _model_lock:
        if _model is None:
            import whisper

            if not model_file_path().exists():
                raise TranscribeError(
                    f"Whisper model not found at {model_file_path()}. "
                    "Run: python scripts/download_whisper_model.py"
                )
            device = _pick_device()
            try:
                _model = whisper.load_model(
                    WHISPER_MODEL_NAME,
                    download_root=str(WHISPER_MODEL_DIR),
                    device=device,
                )
            except Exception:
                if device == "cpu":
                    raise
                # Whisper's sparse ops are not fully supported on MPS; fall back.
                _model = whisper.load_model(
                    WHISPER_MODEL_NAME,
                    download_root=str(WHISPER_MODEL_DIR),
                    device="cpu",
                )
        return _model


def _extract_audio(source: Path, dest: Path) -> None:
    """Extract 16 kHz mono WAV, which whisper consumes directly."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(source),
        "-vn", "-ac", "1", "-ar", "16000", "-f", "wav",
        str(dest),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not dest.exists():
        stderr = (result.stderr or "").strip().splitlines()
        detail = stderr[-1] if stderr else "unknown ffmpeg error"
        raise TranscribeError(f"Could not extract audio from file: {detail}")


def _probe_duration(path: Path) -> float | None:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return float(result.stdout.strip())
    except (ValueError, AttributeError):
        return None


def _format_ts(seconds: float) -> str:
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total = total_ms // 1000
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}.{ms:03d}"


def _format_transcripts(segments: list[dict[str, Any]]) -> tuple[str, str]:
    plain_parts: list[str] = []
    stamped_lines: list[str] = []
    for seg in segments:
        text = str(seg.get("text", "")).strip()
        if not text:
            continue
        plain_parts.append(text)
        start = _format_ts(float(seg.get("start", 0.0)))
        end = _format_ts(float(seg.get("end", 0.0)))
        stamped_lines.append(f"[{start} --> {end}] {text}")
    return " ".join(plain_parts), "\n".join(stamped_lines)


def _run_transcribe_job(job: TranscribeJob, upload_path: Path, work_dir: Path) -> None:
    started = time.monotonic()

    def progress(percent: float, status_text: str) -> None:
        job.push_event(
            "progress",
            {
                "percent": round(min(100.0, max(0.0, percent)), 1),
                "elapsed_seconds": round(time.monotonic() - started, 1),
                "status_text": status_text,
            },
        )

    try:
        job.status = "running"
        progress(5, "Extracting audio…")
        audio_path = work_dir / "audio.wav"
        _extract_audio(upload_path, audio_path)
        duration = _probe_duration(audio_path)

        progress(15, "Loading Whisper model…")
        model = _load_model()
        progress(25, "Transcribing…")

        # Whisper offers no progress callback, so a ticker thread estimates
        # percent from elapsed time vs expected runtime.
        done_flag = threading.Event()
        transcribe_started = time.monotonic()

        def ticker() -> None:
            expected = max((duration or 60.0) * TRANSCRIBE_RTF, 2.0)
            while not done_flag.wait(0.5):
                elapsed = time.monotonic() - transcribe_started
                est = 25 + min(70.0, (elapsed / expected) * 70.0)
                progress(est, f"Transcribing… ({int(elapsed)}s elapsed)")

        ticker_thread = threading.Thread(target=ticker, daemon=True)
        ticker_thread.start()
        try:
            result = model.transcribe(str(audio_path), verbose=None)
        finally:
            done_flag.set()
            ticker_thread.join(timeout=2)

        progress(95, "Formatting transcript…")
        transcript, transcript_timestamped = _format_transcripts(
            result.get("segments", [])
        )
        progress(100, "Done")

        job.status = "done"
        job.push_event(
            "job_done",
            {
                "transcript": transcript,
                "transcript_timestamped": transcript_timestamped,
                "filename_base": Path(job.filename).stem or "transcript",
                "elapsed_seconds": round(time.monotonic() - started, 1),
            },
        )
    except Exception as exc:  # surface any failure to the client
        job.status = "error"
        job.push_event("job_error", {"message": str(exc)})
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def start_transcribe_job(upload_path: Path, work_dir: Path, filename: str) -> TranscribeJob:
    job = transcribe_job_store.create(filename)
    thread = threading.Thread(
        target=_run_transcribe_job, args=(job, upload_path, work_dir), daemon=True
    )
    thread.start()
    return job
