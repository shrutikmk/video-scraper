"""Parse and validate timestamp strings for VOD segments."""

from __future__ import annotations

import re
from dataclasses import dataclass


TIMESTAMP_PATTERN = re.compile(
    r"^(?:(\d+):)?(\d{1,2}):(\d{2})$|^(\d+(?:\.\d+)?)$"
)


class TimestampError(ValueError):
    pass


@dataclass(frozen=True)
class TimeRange:
    start_seconds: float
    end_seconds: float
    is_full_video: bool = False

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds


def parse_timestamp(value: str) -> float:
    """Parse H:MM:SS, MM:SS, or seconds into total seconds."""
    raw = value.strip()
    if not raw:
        raise TimestampError("Timestamp cannot be empty")

    match = TIMESTAMP_PATTERN.match(raw)
    if not match:
        raise TimestampError(f"Invalid timestamp: {value!r}")

    if match.group(4) is not None:
        return float(match.group(4))

    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))

    if minutes >= 60 or seconds >= 60:
        raise TimestampError(f"Invalid timestamp: {value!r}")

    return hours * 3600 + minutes * 60 + seconds


def format_timestamp(seconds: float) -> str:
    """Format seconds as H:MM:SS for yt-dlp section strings."""
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def parse_range(start: str, end: str, max_duration: float | None = None) -> TimeRange:
    start_raw = start.strip()
    end_raw = end.strip()

    if not start_raw and not end_raw:
        # Unknown duration is OK for full-file downloads (yt-dlp grabs the whole media).
        end = max_duration if max_duration is not None and max_duration > 0 else 0.0
        return TimeRange(
            start_seconds=0,
            end_seconds=end,
            is_full_video=True,
        )

    if not start_raw or not end_raw:
        raise TimestampError(
            "Provide both start and end, or leave both empty for the full video"
        )

    start_seconds = parse_timestamp(start_raw)
    end_seconds = parse_timestamp(end_raw)

    if start_seconds >= end_seconds:
        raise TimestampError("Start time must be before end time")

    if max_duration is not None:
        if start_seconds >= max_duration:
            raise TimestampError(
                f"Start time exceeds VOD duration ({format_timestamp(max_duration)})"
            )
        if end_seconds > max_duration:
            raise TimestampError(
                f"End time exceeds VOD duration ({format_timestamp(max_duration)})"
            )

    return TimeRange(start_seconds=start_seconds, end_seconds=end_seconds)


def section_spec(time_range: TimeRange) -> str:
    """Build yt-dlp --download-sections spec."""
    start = format_timestamp(time_range.start_seconds)
    end = format_timestamp(time_range.end_seconds)
    return f"*{start}-{end}"
