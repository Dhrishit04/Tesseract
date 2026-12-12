"""Tesseract sidecar entry point - runs the FastAPI server."""

import logging

import uvicorn
from parent_link import exit_with_app
from server import app
from settings_store import load_settings


def load_voice_libraries():
    """Import native voice libraries before any other thread exists: a sidecar froze for good loading them on a worker."""
    if not load_settings().get("voice", {}).get("voice_enabled"):
        return
    try:
        import faster_whisper  # noqa: F401
        import openwakeword.model  # noqa: F401
        import sounddevice  # noqa: F401
    except Exception:
        logging.getLogger(__name__).exception("Could not load the voice libraries")


def main():
    load_voice_libraries()
    exit_with_app()
    # The access log would print the code from the OAuth redirect.
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info", access_log=False)


if __name__ == "__main__":
    main()