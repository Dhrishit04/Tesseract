"""Train the "Hi Tessa" wake word and copy it to sidecar/voice/models, where Settings offers it.

Follows openWakeWord's automatic training: synthetic Piper voices say the phrase, and they are mixed
with room noise and tested against hours of ordinary speech. A GPU helps; on a CPU expect many hours,
plus about 30 GB of downloads. Tesseract keeps using hey_jarvis until the model exists.

    pip install "openwakeword[full]" torch torchaudio torchinfo torchmetrics speechbrain audiomentations \
        torch-audiomentations acoustics pronouncing datasets deep-phonemizer mutagen
    python tools/wakeword/train.py
"""

import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
MODELS = HERE.parent.parent / "sidecar" / "voice" / "models"
GENERATOR = "https://github.com/rhasspy/piper-sample-generator"
GENERATOR_VOICE = f"{GENERATOR}/releases/download/v2.0.0/en_US-libritts_r-medium.pt"
FEATURES = "https://huggingface.co/davidscripka/openwakeword_features/resolve/main"
DOWNLOADS = (f"{FEATURES}/openwakeword_features_ACAV100M_2000_hrs_16bit.npy", f"{FEATURES}/validation_set_features.npy")


def fetch(url: str, target: Path) -> None:
    if not target.exists():
        print(f"Downloading {url}")
        urllib.request.urlretrieve(url, target)


def noise_samples() -> None:
    """Room echoes and background sound, written as the 16 kHz wav files the trainer reads."""
    import datasets
    import numpy as np
    import scipy.io.wavfile

    for name, source, split in (("mit_rirs", "davidscripka/MIT_environmental_impulse_responses", "train"),
                                ("background", "agkphysics/AudioSet", "test")):
        folder = WORK / name
        if folder.exists():
            continue
        folder.mkdir()
        samples = datasets.load_dataset(source, split=split, streaming=True).cast_column("audio", datasets.Audio(sampling_rate=16000))
        for index, sample in enumerate(samples.take(3000)):
            scipy.io.wavfile.write(folder / f"{index}.wav", 16000, (np.array(sample["audio"]["array"]) * 32767).astype(np.int16))


def main() -> None:
    WORK.mkdir(exist_ok=True)
    generator = WORK / "piper-sample-generator"
    if not generator.exists():
        subprocess.run(["git", "clone", GENERATOR, str(generator)], check=True)
    (generator / "models").mkdir(exist_ok=True)
    fetch(GENERATOR_VOICE, generator / "models" / Path(GENERATOR_VOICE).name)
    for url in DOWNLOADS:
        fetch(url, WORK / Path(url).name)
    noise_samples()

    config = WORK / "hi_tessa.yml"
    shutil.copy(HERE / "hi_tessa.yml", config)
    subprocess.run([sys.executable, "-m", "openwakeword.train", "--training_config", config.name,
                    "--generate_clips", "--augment_clips", "--train_model"], cwd=WORK, check=True)

    MODELS.mkdir(exist_ok=True)
    shutil.copy(WORK / "output" / "hi_tessa.onnx", MODELS / "hi_tessa.onnx")
    print(f"Saved {MODELS / 'hi_tessa.onnx'}. Pick Hi Tessa in Settings > Voice.")


if __name__ == "__main__":
    main()
