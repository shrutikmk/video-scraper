#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

# Latest yt-dlp requires Python 3.10+; prefer the newest python available.
pick_python() {
  for candidate in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
        echo "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

if [[ ! -d .venv ]]; then
  PYTHON_BIN="$(pick_python)" || {
    echo "Python 3.10+ is required (yt-dlp dropped 3.9 support). Install with: brew install python"
    exit 1
  }
  "$PYTHON_BIN" -m venv .venv
fi

source .venv/bin/activate
pip install -q -r requirements.txt

if ! command -v yt-dlp >/dev/null 2>&1; then
  echo "Warning: yt-dlp not found. Install with: brew install yt-dlp"
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Warning: ffmpeg not found. Install with: brew install ffmpeg"
fi

WHISPER_MODEL_FILE="$HOME/models/whisper/${WHISPER_MODEL:-small}.pt"
if [[ ! -f "$WHISPER_MODEL_FILE" ]]; then
  echo "Warning: Whisper model not found at $WHISPER_MODEL_FILE."
  echo "         Transcription won't work until you run: python scripts/download_whisper_model.py"
fi

port_in_use() {
  python3 - "$1" <<'PY'
import socket, sys
port = int(sys.argv[1])
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("127.0.0.1", port))
except OSError:
    sys.exit(0)
else:
    sys.exit(1)
finally:
    s.close()
PY
}

USER_PORT="${PORT:-}"
PORT="${PORT:-8765}"

if port_in_use "$PORT"; then
  if [[ -n "$USER_PORT" ]]; then
    echo "Port $PORT is already in use. Try another: PORT=8777 ./scripts/dev.sh"
    exit 1
  fi
  found=""
  for candidate in 8766 8767 8768 8777 8787; do
    if ! port_in_use "$candidate"; then
      echo "Port 8765 is in use; using $candidate instead."
      PORT="$candidate"
      found=1
      break
    fi
  done
  if [[ -z "$found" ]]; then
    echo "Could not find a free port. Set one manually: PORT=9000 ./scripts/dev.sh"
    exit 1
  fi
fi

if [[ -f "$ROOT/www.youtube.com_cookies.txt" && -z "${YOUTUBE_COOKIES_FILE:-}" ]]; then
  export YOUTUBE_COOKIES_FILE="$ROOT/www.youtube.com_cookies.txt"
fi

echo "Starting Video Segmenter at http://127.0.0.1:$PORT"
open "http://127.0.0.1:$PORT" 2>/dev/null || true
# Short graceful shutdown so --reload is not blocked forever by open SSE
# progress streams ("Waiting for connections to close").
exec uvicorn app.main:app --reload --port "$PORT" --timeout-graceful-shutdown 2
