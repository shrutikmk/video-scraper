# Video Segmenter

All-in-one clipper for YouTube, Twitch, and Twitter/X. Paste one or many URLs, preview each video, define timestamp ranges, and download clips straight to your Downloads folder.

Supported sources:

- **YouTube videos** — `https://www.youtube.com/watch?v=<id>`, `https://youtu.be/<id>`, Shorts, live/embed links
- **YouTube live** — currently airing streams (provide start/end to capture a DVR/live window; full-stream download is rejected because lives have no end)
- **YouTube clips** — `https://www.youtube.com/clip/<id>`
- **Twitch VODs** — `https://www.twitch.tv/videos/<id>`
- **Twitch clips** — `https://clips.twitch.tv/<slug>`, `https://www.twitch.tv/<channel>/clip/<slug>`
- **Twitter / X videos** — `https://x.com/<user>/status/<id>`, `https://twitter.com/<user>/status/<id>` (and mobile / `i/status` / `/video/<n>` variants). Multi-video posts expand into one card per video (up to four).

URLs with timestamps (`?t=90s`, `?t=1h2m3s`, `?t=01h30m00s`) are recognized: the preview seeks to that time and the first segment's start field is prefilled.

## Prerequisites

```bash
brew install ffmpeg python
```

Python **3.10+** is required (current yt-dlp dropped 3.9 support).

For local transcription, download the Whisper model once (saved to `~/models/whisper/`):

```bash
source .venv/bin/activate
python scripts/download_whisper_model.py
```

The default model is `small` (~466 MB). Pass another name (`tiny`, `base`, `medium`, `large-v3`) as an argument, and set `WHISPER_MODEL=<name>` when running the app to use it.

## Run

Primary local path (start / stop / restart / logs):

```bash
./scripts/video-scraper-local-stack.sh restart
```

| Command | Behavior |
|---------|----------|
| `start` | Launch the app in the background, wait for health, print URL |
| `stop` | Stop the stack and free the port |
| `restart` | Full stop → start cycle |
| `status` | Show whether the process is running |
| `logs` | `tail -f` the service log |
| `run` | Start + foreground log tail (Ctrl+C stops the stack) |

Foreground reload-friendly alternative for development:

```bash
./scripts/dev.sh
```

Both scripts create/activate `.venv` and install dependencies. Default port is **8765** (`PORT=8777` / `VIDEO_SCRAPER_PORT=8777` to override). Manual start:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8765
```

## Usage

1. Paste one or more video URLs (one per line, or comma-separated) and click **Load Videos**. Each URL gets its own card with a thumbnail, duration, and an expandable preview player.
2. On each card, add segment rows with a title, start/end timestamps, and format (`.mp4` or `.mov`). Leave both timestamps empty to download the full video (or the full clip for clip URLs).
3. Click **Download Clips** on a card, or **Download Everything** to run all cards as a bulk job (two videos at a time). Files save to `~/Downloads`.

Timestamp formats accepted: `H:MM:SS`, `MM:SS`, or plain seconds (e.g. `90`).

## Transcription

The **Transcribe** panel on the homepage runs OpenAI Whisper locally — no account or API key needed. Click **Transcribe** (or drag and drop) to upload any video or audio file (`.mp4`, `.mov`, `.mkv`, `.webm`, `.mp3`, `.wav`, `.m4a`, `.flac`, `.ogg`, …). A progress bar tracks the job; when it finishes you can copy or download the plain transcript and a timestamped version as `.txt` files.

## Speed notes

- Segment downloads pull only the needed fragments (8 in parallel) instead of the whole video, so clipping a short range out of a multi-hour VOD takes seconds.
- YouTube downloads prefer h264 MP4 so clips can be cut by stream copy, without re-encoding.
- Failed downloads fall back through alternate strategies automatically; retries are capped so nothing loops forever.

## Subscriber-only Twitch VODs

If a Twitch VOD requires login, export Twitch cookies and set:

```bash
export TWITCH_COOKIES_FILE=/path/to/cookies.txt
```

## Age-restricted or sign-in-required YouTube videos

Export YouTube cookies to a Netscape-format `cookies.txt` file. When YouTube rejects a request, the app opens an upload dialog and validates the file immediately. Alternatively, place the file at the project root as `www.youtube.com_cookies.txt` (picked up automatically by `./scripts/dev.sh`) or set:

```bash
export YOUTUBE_COOKIES_FILE=/path/to/cookies.txt
```

## Twitter / X cookies

X often withholds video media from unauthenticated requests. If a post fails with “No downloadable video”, export Netscape-format cookies while logged into X and set:

```bash
export TWITTER_COOKIES_FILE=/path/to/cookies.txt
```

Or place `x.com_cookies.txt` / `twitter.com_cookies.txt` in the project root. The important cookies are typically `auth_token` and `ct0`.
