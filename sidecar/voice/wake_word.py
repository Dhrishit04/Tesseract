"""Wake word detection using openWakeWord, which runs on the CPU and needs no account."""

import asyncio
import importlib.util
import logging
import threading
from pathlib import Path
from typing import Callable, Optional

from skills.skill_base import SkillResult
from voice.microphones import input_device
from voice.model_store import model_dir

logger = logging.getLogger(__name__)

# Heavy to load, so the libraries are imported when listening starts, not when the app does.
VOICE_DEPS_AVAILABLE = all(importlib.util.find_spec(name) for name in ("openwakeword", "sounddevice"))
INSTALL_HINT = "Voice packages aren't installed. Run: uv pip install -e \".[voice]\""

DEFAULT_WAKE_WORD = "hey_jarvis"
BUILT_IN_WAKE_WORDS = {"hey_jarvis": "hey_jarvis_v0.1", "alexa": "alexa_v0.1", "hey_mycroft": "hey_mycroft_v0.1", "hey_rhasspy": "hey_rhasspy_v0.1"}
TRAINED_MODELS = Path(__file__).parent / "models"
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # the 80 ms openWakeWord works in
MIN_THRESHOLD = 0.1
MAX_THRESHOLD = 0.9

# Settings that are baked into the engine when it is created.
ENGINE_SETTINGS = ("wake_word", "wake_word_sensitivity", "input_device")


def available_wake_words() -> list[str]:
    """The built-in words, plus any model trained with tools/wakeword."""
    return [*(path.stem for path in sorted(TRAINED_MODELS.glob("*.onnx"))), *BUILT_IN_WAKE_WORDS]


def threshold_for(sensitivity: float) -> float:
    """The score a detection needs: more sensitive means a lower bar."""
    return min(MAX_THRESHOLD, max(MIN_THRESHOLD, 1 - sensitivity))


def _load_model(wake_word: str):
    from openwakeword.model import Model
    from openwakeword.utils import download_models

    folder = model_dir("wakeword")
    trained = TRAINED_MODELS / f"{wake_word}.onnx"
    if trained.is_file():
        download_models([], target_directory=str(folder))
        path = trained
    else:
        name = wake_word if wake_word in BUILT_IN_WAKE_WORDS else DEFAULT_WAKE_WORD
        download_models([name], target_directory=str(folder))
        path = folder / f"{BUILT_IN_WAKE_WORDS[name]}.onnx"
    return Model(wakeword_models=[str(path)], inference_framework="onnx",
                 melspec_model_path=str(folder / "melspectrogram.onnx"), embedding_model_path=str(folder / "embedding_model.onnx"))


class WakeWordDetector:
    """Listens to the microphone on its own thread and reports each detection."""

    def __init__(self, wake_word: str = DEFAULT_WAKE_WORD, sensitivity: float = 0.5, on_detected: Callable[[str], None] = None, microphone: str = ""):
        self.wake_word = wake_word
        self.threshold = threshold_for(sensitivity)
        self.on_detected = on_detected
        self.microphone = microphone
        self._model = None
        self._running = False
        self._thread = None

    def start(self) -> SkillResult:
        """Start listening. Blocks while the model loads, and the first time while it downloads."""
        if self._running:
            return SkillResult.success({"status": "already_running"})
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)
        try:
            import sounddevice as sd

            if self._model is None:
                self._model = _load_model(self.wake_word)
            # Opened here so a missing or blocked microphone is reported, not lost on the thread.
            stream = sd.InputStream(device=input_device(self.microphone), samplerate=SAMPLE_RATE, blocksize=FRAME_SAMPLES, dtype="int16", channels=1)
            stream.start()
        except Exception as e:
            logger.exception("Could not start the wake word")
            return SkillResult.failure(f"Couldn't start listening: {e}")
        self._running = True
        self._thread = threading.Thread(target=self._listen_loop, args=(stream,), daemon=True)
        self._thread.start()
        return SkillResult.success({"status": "started"})

    def stop(self) -> SkillResult:
        """Stop listening."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        return SkillResult.success({"status": "stopped"})

    def _listen_loop(self, stream) -> None:
        try:
            while self._running:
                frame, _overflowed = stream.read(FRAME_SAMPLES)
                if max(self._model.predict(frame.flatten()).values()) >= self.threshold:
                    self._model.reset()  # or the same words count again on the next frames
                    if self.on_detected:
                        self.on_detected(self.wake_word)
        except Exception:
            logger.exception("Wake word listening stopped")
            self._running = False
        finally:
            stream.stop()
            stream.close()


class WakeWordSkill:
    """Skill for controlling wake word detection."""

    def __init__(self):
        self.detector: Optional[WakeWordDetector] = None
        self._settings = {}
        self._rebuild_pending = False
        self._callback: Optional[Callable[[str], None]] = None

    def load_settings(self, settings: dict):
        """Load voice settings; rebuild an idle engine when its own settings changed."""
        new = dict(settings.get("voice", {}))
        new.setdefault("wake_word", DEFAULT_WAKE_WORD)
        new.setdefault("wake_word_enabled", True)
        new.setdefault("wake_word_sensitivity", 0.5)
        engine = self.detector
        changed = any(new.get(k) != self._settings.get(k) for k in ENGINE_SETTINGS)
        if engine is not None and (changed or self._rebuild_pending):
            # A busy engine is rebuilt the next time settings load while it is idle.
            self._rebuild_pending = engine._running
            if not self._rebuild_pending:
                self.detector = None
        self._settings = new

    def set_detection_callback(self, callback: Callable[[str], None]) -> None:
        """Who is told about a detection, including detectors created later."""
        self._callback = callback
        if self.detector is not None:
            self.detector.on_detected = callback

    async def start_listening(self) -> SkillResult:
        """Start wake word detection."""
        if self.detector is None:
            self.detector = WakeWordDetector(self._settings.get("wake_word", DEFAULT_WAKE_WORD),
                                             self._settings.get("wake_word_sensitivity", 0.5), self._callback, self._settings.get("input_device", ""))
        return await asyncio.to_thread(self.detector.start)

    async def stop_listening(self) -> SkillResult:
        """Stop wake word detection."""
        if self.detector:
            return await asyncio.to_thread(self.detector.stop)
        return SkillResult.success({"status": "not_running"})

    def get_status(self) -> dict:
        """Get current wake word status."""
        return {
            "enabled": self._settings.get("wake_word_enabled", False),
            "active": bool(self.detector and self.detector._running),
            "wake_word": self._settings.get("wake_word", DEFAULT_WAKE_WORD),
            "choices": available_wake_words(),
            "dependencies_available": VOICE_DEPS_AVAILABLE,
        }


# Global instance
_wake_word_skill: Optional[WakeWordSkill] = None


def get_wake_word_skill() -> WakeWordSkill:
    """Get the global wake word skill instance."""
    global _wake_word_skill
    if _wake_word_skill is None:
        _wake_word_skill = WakeWordSkill()
    return _wake_word_skill
