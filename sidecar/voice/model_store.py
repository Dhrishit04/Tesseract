"""Where downloaded voice models live, out of reach of the file tools."""

from pathlib import Path


def model_dir(kind: str) -> Path:
    """Folder for one kind of model, resolved per call so tests can redirect HOME."""
    folder = Path.home() / ".tesseract" / "models" / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder
