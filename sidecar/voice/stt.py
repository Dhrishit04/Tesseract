"""Speech-to-Text using faster-whisper, which has prebuilt wheels and runs on the CPU."""

import asyncio
import importlib.util
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from skills.skill_base import SkillResult
from voice.microphones import input_device
from voice.model_store import model_dir

logger = logging.getLogger(__name__)

# Heavy to load, so the libraries are imported when first used, not when the app starts.
VOICE_DEPS_AVAILABLE = all(importlib.util.find_spec(name) for name in ("faster_whisper", "sounddevice"))
INSTALL_HINT = "Voice packages aren't installed. Run: uv pip install -e \".[voice]\""


# Settings that are baked into the engine when it is created.
ENGINE_SETTINGS = ("stt_model", "stt_language", "input_device")

# Installed by the voice-gpu extra. Without them Whisper would load on the GPU, then fail on the first sentence.
GPU_LIBRARIES = Path(sys.prefix, "Lib", "site-packages", "nvidia")
GPU_RUNTIMES = (("cuda", "float16"), ("cuda", "int8_float16"))  # the second for when less than 5 GB is free
CPU_RUNTIME = ("cpu", "int8")

# Names Whisper would otherwise guess at.
SPEECH_HINT = "Tesseract, Calculator, Notepad, Microsoft Word, Excel, PowerPoint, Outlook, Google Calendar, Gmail, Spotify, Chrome, VS Code."
TARGET_PEAK = 0.7
MAX_BOOST = 30


def _runtimes() -> tuple:
    if not (GPU_LIBRARIES / "cublas" / "bin" / "cublas64_12.dll").is_file():
        return (CPU_RUNTIME,)
    # These load by name when first used, so they have to be on the PATH.
    os.environ["PATH"] = os.pathsep.join([str(GPU_LIBRARIES / "cublas" / "bin"), str(GPU_LIBRARIES / "cudnn" / "bin"), os.environ["PATH"]])
    return (*GPU_RUNTIMES, CPU_RUNTIME)


def _boosted(audio: np.ndarray) -> np.ndarray:
    """A quiet microphone raised to a normal level. Silence stays silence."""
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    return audio * min(MAX_BOOST, TARGET_PEAK / peak) if 0 < peak < TARGET_PEAK else audio


class WhisperSTT:
    """Speech-to-Text using faster-whisper."""

    def __init__(
        self,
        model_name: str = "tiny",
        language: str = "en",
        on_transcription: Callable[[str], None] = None,
        microphone: str = "",
    ):
        """
        Initialize Whisper STT.

        Args:
            model_name: Whisper model size (tiny, base, small, medium, large-v3)
            language: Language code (e.g., 'en', 'es', 'fr'), or 'auto' to detect it
            on_transcription: Callback when transcription is complete
            microphone: Saved microphone name, or empty for the system default
        """
        self.model_name = model_name
        self.language = None if language == "auto" else language
        self.on_transcription = on_transcription
        self.microphone = microphone

        self._model = None
        self._device = "cpu"
        self._sample_rate = 16000  # Whisper expects 16kHz
        self._recording = False
        self._audio_buffer = []
        self._record_thread = None
        self._silence_threshold = 0.002  # low, because an earphone mic can peak well under 0.01
        self._silence_duration = 1.5  # seconds of silence to stop recording
        self._speech_wait = 6  # seconds to wait for the owner to start talking
        self._max_duration = 30  # max recording duration in seconds
        self._auto_stop = True

    def initialize(self) -> SkillResult:
        """Load the Whisper model, downloading it the first time."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)

        problem = None
        for device, compute_type in _runtimes():
            try:
                self._load(device, compute_type)
                return SkillResult.success({
                    "model": self.model_name,
                    "device": device,
                    "sample_rate": self._sample_rate,
                })
            except Exception as e:
                logger.warning("Whisper could not load on %s %s: %s", device, compute_type, e)
                problem = e
        return SkillResult.failure(f"Failed to load Whisper model: {problem}")

    def _load(self, device: str, compute_type: str) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(self.model_name, device=device, compute_type=compute_type, download_root=str(model_dir("whisper")))
        self._device = device

    def transcribe_file(self, audio_path: str) -> SkillResult:
        """Transcribe an audio file."""
        if self._model is None:
            init_result = self.initialize()
            if not init_result.success:
                return init_result

        return self._transcribe(audio_path)

    def _transcribe(self, audio) -> SkillResult:
        try:
            # The filter drops silence, which Whisper otherwise fills with invented words.
            segments, _ = self._model.transcribe(audio, language=self.language, vad_filter=True, condition_on_previous_text=False,
                                                 initial_prompt=SPEECH_HINT if self.language == "en" else None)
            return SkillResult.success({"text": " ".join(segment.text.strip() for segment in segments).strip()})
        except Exception as e:
            if self._device == "cuda":  # another app may have taken the GPU memory, and the owner shouldn't have to repeat themselves
                logger.warning("Whisper failed on the GPU, using the CPU: %s", e)
                self._load(*CPU_RUNTIME)
                return self._transcribe(audio)
            logger.exception("Transcription failed")
            return SkillResult.failure(f"Transcription failed: {e}")

    def transcribe_audio(self, audio_data: np.ndarray) -> SkillResult:
        """Transcribe raw audio data (16kHz, mono, int16 or float32)."""
        if self._model is None:
            init_result = self.initialize()
            if not init_result.success:
                return init_result

        # Ensure audio is float32 in range [-1, 1]
        if audio_data.dtype == np.int16:
            audio_data = audio_data.astype(np.float32) / 32768.0
        return self._transcribe(_boosted(audio_data.astype(np.float32).flatten()))

    def start_recording(self, auto_stop: bool = True, max_seconds: Optional[float] = None) -> SkillResult:
        """Start recording. With auto_stop it ends after the owner stops talking; otherwise when stop_recording says."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)

        if self._recording:
            return SkillResult.success({"status": "already_recording"})

        if self._model is None:
            init_result = self.initialize()
            if not init_result.success:
                return init_result

        try:
            import sounddevice as sd

            # Opened here so a missing or blocked microphone is reported, not lost on the thread.
            stream = sd.InputStream(device=input_device(self.microphone), samplerate=self._sample_rate, blocksize=1024, dtype="float32", channels=1)
            stream.start()
            self._recording = True
            self._auto_stop = auto_stop
            self._audio_buffer = []
            self._record_thread = threading.Thread(target=self._record_loop, args=(stream, max_seconds or self._max_duration), daemon=True)
            self._record_thread.start()
            return SkillResult.success({"status": "recording"})
        except Exception as e:
            self._recording = False
            return SkillResult.failure(f"Failed to start recording: {e}")

    def stop_recording(self) -> SkillResult:
        """Stop recording and transcribe. The recording may already have ended on silence."""
        if not self._recording and not self._audio_buffer:
            return SkillResult.success({"status": "not_recording"})

        self._recording = False
        if self._record_thread:
            self._record_thread.join(timeout=2.0)
            self._record_thread = None

        if not self._audio_buffer:
            return SkillResult.failure("No audio recorded")

        # Concatenate audio chunks
        audio_data = np.concatenate(self._audio_buffer)
        self._audio_buffer = []

        # Transcribe
        return self.transcribe_audio(audio_data)

    def _record_loop(self, stream, max_seconds: float):
        """Record until stopped, and with auto_stop until the owner has spoken and gone quiet."""
        chunks_per_second = self._sample_rate / 1024
        max_chunks = int(max_seconds * chunks_per_second)
        quiet_needed = int(self._silence_duration * chunks_per_second)
        wait_for_speech = int(self._speech_wait * chunks_per_second)
        quiet = 0
        spoke = False
        room = float("inf")  # the quietest moment so far, because a noisy room never reaches a fixed threshold
        try:
            for chunk_number in range(max_chunks):
                if not self._recording:
                    break
                chunk, _overflowed = stream.read(1024)
                self._audio_buffer.append(chunk.copy())
                level = float(np.sqrt(np.mean(chunk**2)))
                room = min(room, level)
                if level >= max(self._silence_threshold, room * 3):
                    spoke = True
                    quiet = 0
                else:
                    quiet += 1
                if self._auto_stop and ((spoke and quiet >= quiet_needed) or (not spoke and chunk_number >= wait_for_speech)):
                    break
        except Exception:
            logger.exception("Recording stopped")
        finally:
            stream.stop()
            stream.close()
            if self._auto_stop:
                self._recording = False


class STTSkill:
    """Skill for speech-to-text operations."""

    def __init__(self):
        self.stt: Optional[WhisperSTT] = None
        self._settings = {}
        self._rebuild_pending = False

    def load_settings(self, settings: dict):
        """Load voice settings; rebuild an idle engine when its own settings changed."""
        new = dict(settings.get("voice", {}))
        new.setdefault("stt_model", "tiny")
        new.setdefault("stt_language", "en")
        engine = self.stt
        changed = any(new.get(k) != self._settings.get(k) for k in ENGINE_SETTINGS)
        if engine is not None and (changed or self._rebuild_pending):
            # A busy engine is rebuilt the next time settings load while it is idle.
            self._rebuild_pending = engine._recording
            if not self._rebuild_pending:
                self.stt = None
        self._settings = new

    async def transcribe(self, audio_path: str = None) -> SkillResult:
        """Transcribe audio file or start/stop recording."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)

        if self.stt is None:
            self.stt = self._new_engine()

        if audio_path:
            # Transcribe file
            return await asyncio.to_thread(self.stt.transcribe_file, audio_path)
        else:
            # Start/stop recording based on current state
            if self.stt._recording:
                return await asyncio.to_thread(self.stt.stop_recording)
            else:
                return await asyncio.to_thread(self.stt.start_recording)

    async def initialize(self) -> SkillResult:
        """Load the model, off the event loop because the first call downloads it."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)
        if self.stt is None:
            self.stt = self._new_engine()
        if self.stt._model is not None:
            return SkillResult.success({"model": self.stt.model_name})
        return await asyncio.to_thread(self.stt.initialize)

    def _new_engine(self) -> WhisperSTT:
        return WhisperSTT(model_name=self._settings.get("stt_model", "tiny"), language=self._settings.get("stt_language", "en"),
                          microphone=self._settings.get("input_device", ""))

    async def start_recording(self, auto_stop: bool = True, max_seconds: Optional[float] = None) -> SkillResult:
        """Start recording for STT."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)

        if self.stt is None:
            self.stt = self._new_engine()
        # Off the event loop: the first call downloads the model.
        return await asyncio.to_thread(self.stt.start_recording, auto_stop, max_seconds)

    async def stop_recording(self) -> SkillResult:
        """Stop recording and transcribe."""
        if not VOICE_DEPS_AVAILABLE:
            return SkillResult.failure(INSTALL_HINT)

        if self.stt is None:
            return SkillResult.failure("STT not initialized")
        return await asyncio.to_thread(self.stt.stop_recording)

    def get_status(self) -> dict:
        """Get STT status."""
        return {
            "model": self._settings.get("stt_model", "tiny"),
            "language": self._settings.get("stt_language", "en"),
            "recording": self.stt._recording if self.stt else False,
            "initialized": self.stt is not None and self.stt._model is not None,
            "dependencies_available": VOICE_DEPS_AVAILABLE,
        }


# Global instance
_stt_skill: Optional[STTSkill] = None


def get_stt_skill() -> STTSkill:
    """Get the global STT skill instance."""
    global _stt_skill
    if _stt_skill is None:
        _stt_skill = STTSkill()
    return _stt_skill