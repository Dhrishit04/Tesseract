"""The microphones this computer offers, saved in settings by name because device numbers change."""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def _inputs() -> dict[str, int]:
    import sounddevice as sd

    # shortcut: the default host is MME, which cuts names to 31 characters, but it is the one that resamples to 16 kHz for us.
    return {device["name"]: index for index, device in enumerate(sd.query_devices())
            if device["hostapi"] == sd.default.hostapi and device["max_input_channels"] and "Sound Mapper" not in device["name"]}


def list_microphones() -> list[str]:
    try:
        return list(_inputs())
    except Exception:
        logger.exception("Could not list microphones")
        return []


def input_device(name: str) -> Optional[int]:
    """The device to open, or None for the system default, also when a saved microphone was unplugged."""
    return _inputs().get(name) if name else None
