"""Tesseract sidecar entry point - runs the FastAPI server."""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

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


def playwright_browsers_folder() -> str:
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local"), "ms-playwright")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Caches/ms-playwright")
    return os.path.expanduser("~/.cache/ms-playwright")


def setup_logging():
    """Everything the sidecar logs also goes to ~/.tesseract/logs/sidecar.log, which Settings > Logs shows."""
    folder = os.path.join(os.path.expanduser("~"), ".tesseract", "logs")
    os.makedirs(folder, exist_ok=True)
    file = RotatingFileHandler(os.path.join(folder, "sidecar.log"), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[file, logging.StreamHandler()])


def main():
    # A frozen Playwright looks for the browser in the app's temporary unpack folder, deleted on exit;
    # point it at Playwright's usual per-user folder so the browser downloaded once stays.
    if getattr(sys, "frozen", False):
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", playwright_browsers_folder())
    setup_logging()
    load_voice_libraries()
    exit_with_app()
    # The access log would print the code from the OAuth redirect.
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info", access_log=False, log_config=None)


if __name__ == "__main__":
    main()