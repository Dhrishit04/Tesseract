"""One-time downloads the app needs before some features work: voice models and the web browser.

Each runs in the background once asked for; the UI polls the state to draw a progress bar.
"""

import asyncio
import logging
import re
import subprocess
from pathlib import Path
from typing import Callable

from settings_store import load_settings

logger = logging.getLogger(__name__)

PERCENT = re.compile(rb"(\d{1,3})% of")


def _folder_bytes(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file()) if folder.is_dir() else 0


class Download:
    def __init__(self, item_id: str, label: str, size_hint: str):
        self.id, self.label, self.size_hint = item_id, label, size_hint
        self.state = "missing"  # missing | downloading | ready | failed | unavailable
        self.progress: int | None = None
        self.detail = ""
        self.error = ""
        self.task: asyncio.Task | None = None

    def public(self) -> dict:
        return {"id": self.id, "label": self.label, "size": self.size_hint, "state": self.state,
                "progress": self.progress, "detail": self.detail, "error": self.error}


# --- Voice: Whisper, the Piper voice and the wake word, each downloaded by its own library ----

def _voice_settings() -> dict:
    return load_settings().get("voice", {})


def voice_ready() -> bool:
    from voice.model_store import model_dir

    voice = _voice_settings()
    whisper = model_dir("whisper")
    piper = model_dir("piper") / f"{voice.get('tts_voice', 'en_US-lessac-medium')}.onnx"
    return (any(whisper.rglob("model.bin")) and (voice.get("tts_engine", "piper") != "piper" or piper.is_file())
            and (model_dir("wakeword") / "melspectrogram.onnx").is_file())


async def _download_voice(item: Download) -> None:
    from voice import get_stt_skill, get_tts_skill
    from voice.model_store import model_dir
    from voice.wake_word import DEFAULT_WAKE_WORD, _load_model

    settings = load_settings()
    stt, tts = get_stt_skill(), get_tts_skill()
    stt.load_settings(settings)
    tts.load_settings(settings)
    wake_word = settings.get("voice", {}).get("wake_word", DEFAULT_WAKE_WORD)
    steps: list[tuple[str, Callable]] = [
        ("Speech recognition", stt.initialize),
        ("Speaking voice", tts.initialize),
        ("Wake word", lambda: asyncio.to_thread(_load_model, wake_word)),
    ]
    models = model_dir("whisper").parent
    for index, (label, run) in enumerate(steps):
        item.progress = round(index / len(steps) * 100)
        item.detail = f"{label} ({index + 1} of {len(steps)})"
        result = await run()
        if getattr(result, "success", True) is False:
            raise RuntimeError(result.error)
        item.detail = f"{_folder_bytes(models) // 1_000_000} MB downloaded"


# --- Browser: Playwright's own installer, whose output carries a percentage -------------------

def browser_ready() -> bool:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        path = Path(playwright.chromium.executable_path)
    if not path.exists():
        logger.info("No automation browser at %s", path)
    return path.exists()


async def _download_browser(item: Download) -> None:
    from playwright._impl._driver import compute_driver_executable, get_driver_env

    node, cli = compute_driver_executable()
    process = await asyncio.create_subprocess_exec(
        node, cli, "install", "chromium", env=get_driver_env(),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    tail = b""
    while chunk := await process.stdout.read(4096):
        tail = (tail + chunk)[-4000:]
        found = PERCENT.findall(chunk)
        if found:
            item.progress = min(99, int(found[-1]))
            item.detail = f"{item.progress}%"
    if await process.wait() != 0:
        raise RuntimeError(tail.decode(errors="replace").strip().splitlines()[-1] if tail.strip() else "The installer failed.")


# --- The registry the endpoints use --------------------------------------------------------

DOWNLOADERS = {"voice": _download_voice, "browser": _download_browser}
CHECKS = {"voice": voice_ready, "browser": browser_ready}


def _available(item_id: str) -> str:
    """Why a download can't run here, or '' when it can."""
    if item_id == "voice":
        from voice.wake_word import VOICE_DEPS_AVAILABLE

        return "" if VOICE_DEPS_AVAILABLE else 'Voice support is not installed. Run: pip install -e ".[voice]"'
    try:
        import playwright  # noqa: F401
    except ImportError:
        return 'Web automation is not installed. Run: pip install -e ".[automation]"'
    return ""


class Downloads:
    def __init__(self):
        self.items = {
            "voice": Download("voice", "Voice models", "about 150 MB"),
            "browser": Download("browser", "Web browser for automation", "about 170 MB"),
        }

    async def refresh(self) -> list[dict]:
        for item in self.items.values():
            if item.state in ("downloading", "ready"):  # checking the browser starts a process: not on every poll
                continue
            reason = _available(item.id)
            if reason:
                item.state, item.error = "unavailable", reason
                continue
            try:
                ready = await asyncio.to_thread(CHECKS[item.id])
            except Exception:
                logger.exception("Could not check %s", item.id)
                ready = False
            if ready:
                item.state, item.progress, item.error = "ready", 100, ""
            elif item.state != "failed":
                item.state = "missing"
        return [item.public() for item in self.items.values()]

    def start(self, item_id: str) -> dict:
        item = self.items[item_id]
        if item.state in ("downloading", "ready", "unavailable"):
            return item.public()
        item.state, item.progress, item.detail, item.error = "downloading", 0, "Starting", ""
        item.task = asyncio.create_task(self._run(item))
        return item.public()

    async def _run(self, item: Download) -> None:
        try:
            await DOWNLOADERS[item.id](item)
            item.state, item.progress, item.detail = "ready", 100, ""
        except Exception as error:
            logger.exception("Download of %s failed", item.id)
            item.state, item.error = "failed", f"{error}. Check your connection and try again."


_downloads: Downloads | None = None


def get_downloads() -> Downloads:
    global _downloads
    if _downloads is None:
        _downloads = Downloads()
    return _downloads
