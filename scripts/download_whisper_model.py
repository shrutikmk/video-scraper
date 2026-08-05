#!/usr/bin/env python3
"""One-time downloader for a Whisper model into ~/models/whisper/.

Usage:
    source .venv/bin/activate
    python scripts/download_whisper_model.py [model-name]

Defaults to the "small" model (~466 MB). Other options: tiny, base,
medium, large-v3 — see https://github.com/openai/whisper for the list.
"""

from __future__ import annotations

import sys
from pathlib import Path

MODEL_DIR = Path.home() / "models" / "whisper"


def main() -> int:
    model_name = sys.argv[1] if len(sys.argv) > 1 else "small"
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    expected = MODEL_DIR / f"{model_name}.pt"
    if expected.exists():
        print(f"Model already present: {expected}")
        return 0

    try:
        import whisper
    except ImportError:
        print(
            "openai-whisper is not installed. Run:\n"
            "  source .venv/bin/activate && pip install -r requirements.txt"
        )
        return 1

    print(f"Downloading Whisper '{model_name}' model to {MODEL_DIR} …")
    whisper.load_model(model_name, download_root=str(MODEL_DIR), device="cpu")
    print(f"Done: {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
