"""One-shot UCI handshake used by the setup screen's "Test engine" button."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import chess.engine


def popen_kwargs() -> dict:
    """Stop Windows from flashing a console window for the engine process."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


@dataclass(frozen=True)
class EngineInfo:
    path: str
    name: str
    author: str
    supports_limit_strength: bool
    uci_elo_min: int | None
    uci_elo_max: int | None
    max_threads: int | None

    def summary(self) -> str:
        parts = [self.name]
        if self.uci_elo_min is not None:
            parts.append(f"UCI_Elo {self.uci_elo_min}–{self.uci_elo_max}")
        return " · ".join(parts)


def probe_engine(path: str | os.PathLike[str], timeout: float = 10.0) -> EngineInfo:
    """Start the engine, read its id/options, and quit. Raises on failure."""
    exe = Path(path)
    if not exe.is_file():
        raise FileNotFoundError(f"No file at {exe}")

    engine = chess.engine.SimpleEngine.popen_uci(str(exe), timeout=timeout, **popen_kwargs())
    try:
        opts = engine.options
        elo = opts.get("UCI_Elo")
        threads = opts.get("Threads")
        return EngineInfo(
            path=str(exe.resolve()),
            name=engine.id.get("name", exe.stem),
            author=engine.id.get("author", "unknown"),
            supports_limit_strength="UCI_LimitStrength" in opts,
            uci_elo_min=elo.min if elo else None,
            uci_elo_max=elo.max if elo else None,
            max_threads=threads.max if threads else None,
        )
    finally:
        engine.quit()
