# Video Segmenter

Paste a Twitch VOD or YouTube video URL, preview it, define timestamp ranges with custom titles, and download each clip to your Downloads folder.

## Prerequisites

Install system dependencies:

```bash
brew install yt-dlp ffmpeg
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
./scripts/dev.sh
```

Or manually:

```bash
./scripts/dev.sh
```

The dev script creates/activates the virtualenv for you — you do not need to run `source .venv/bin/activate` unless you start the server by hand:

```bash
source .venv/bin/activate
uvicorn app.main:app --reload --port 8777
```

By default the app tries port **8765**. If that port is busy, `dev.sh` automatically picks the next free port (8766, 8767, …). To force a port:

```bash
PORT=8777 ./scripts/dev.sh
```

## Usage

1. Paste a video URL and click **Search**:
   - Twitch VOD: `https://www.twitch.tv/videos/2782507634`
   - YouTube: `https://www.youtube.com/watch?v=dQw4w9WgXcQ`, `https://youtu.be/dQw4w9WgXcQ`, or `https://www.youtube.com/shorts/...`
2. Add segment rows with title, start/end timestamps, and format (`.mp4` or `.mov`).
3. Click **Download All** — clips save to `~/Downloads`.

## Subscriber-only VODs

If a Twitch VOD requires login, export Twitch cookies and set:

```bash
export TWITCH_COOKIES_FILE=/path/to/cookies.txt
```

## Age-restricted or sign-in-required YouTube videos

Export YouTube cookies to a Netscape-format `cookies.txt` file (same format as for Twitch).

If the file is at the project root as `www.youtube.com_cookies.txt`, the app picks it up automatically when you run `./scripts/dev.sh`. Otherwise set:

```bash
export YOUTUBE_COOKIES_FILE=/path/to/cookies.txt
```

## Timestamp formats

Accepted: `H:MM:SS`, `MM:SS`, or plain seconds (e.g. `90`).
