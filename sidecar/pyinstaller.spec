# -*- mode: python ; coding: utf-8 -*-

import os
import subprocess
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules


def target_triple() -> str:
    """Tauri's externalBin expects the Rust target triple in the file name."""
    if os.environ.get("TARGET_TRIPLE"):
        return os.environ["TARGET_TRIPLE"]
    rustc = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    return next(line.split(": ", 1)[1] for line in rustc.splitlines() if line.startswith("host: "))


sidecar_root = Path(SPECPATH)
hiddenimports = []
for package in ("automation", "auth", "extensions", "llm", "skills", "voice"):
    hiddenimports.extend(collect_submodules(package))
# mcp.cli needs typer, which only the mcp[cli] extra installs; the sidecar never uses it.
hiddenimports.extend(collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli")))

# Files these packages load at run time, which imports don't pull in: espeak data and models for voice,
# and Playwright's Node driver, without which web automation can't start a browser.
datas = []
for package in ("piper", "openwakeword", "faster_whisper", "playwright"):
    try:
        datas += collect_data_files(package)
    except Exception:
        pass  # built without voice support

analysis = Analysis(
    [str(sidecar_root / "main.py")],
    pathex=[str(sidecar_root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["mcp.cli"],
    noarchive=False,
)

pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name=f"tesseract-sidecar-{target_triple()}",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
