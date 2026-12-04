"""Filesystem locations that work both from source and from a PyInstaller bundle."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "ChessTrainingStudio"
APP_DISPLAY_NAME = "Chess Training Studio"
APP_VERSION = "1.1.0"


def app_root() -> Path:
    """Directory containing main.py (source) or the unpacked bundle (frozen)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def asset_path(*parts: str) -> Path:
    return app_root().joinpath("assets", *parts)


def user_data_dir() -> Path:
    """Per-user writable directory (%APPDATA%\\ChessTrainingStudio on Windows)."""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _engine_dir_candidates() -> list[Path]:
    engine_dir = asset_path("engine")
    if not engine_dir.is_dir():
        return []
    exe_suffixes = {".exe"} if os.name == "nt" else {"", ".exe"}
    found = [
        p for p in engine_dir.rglob("stockfish*")
        if p.is_file() and p.suffix.lower() in exe_suffixes
    ]
    # Prefer shorter names ("stockfish.exe") over long build-specific names.
    return sorted(found, key=lambda p: (len(p.name), p.name))


def find_stockfish(explicit: str | os.PathLike[str] | None = None) -> Path | None:
    """Locate a Stockfish binary.

    Search order: explicit path -> STOCKFISH_PATH env var -> assets/engine/** -> PATH.
    Returns None if nothing usable is found. Does not launch the process.
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("STOCKFISH_PATH")
    if env:
        candidates.append(Path(env))
    candidates.extend(_engine_dir_candidates())
    on_path = shutil.which("stockfish")
    if on_path:
        candidates.append(Path(on_path))

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None
