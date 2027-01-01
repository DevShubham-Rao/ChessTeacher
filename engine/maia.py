"""Maia: how likely players of a given rating are to play each move.

Maia's networks are trained on real human games, one network per rating (1100-1900, Lichess
ratings). lc0 runs them without any search: one look at the position gives the share of
players expected to choose each move. Files: see assets/engine/README.md.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine
from PySide6.QtCore import Signal

from core.paths import asset_path
from engine.threads import EngineThread
from engine.types import position_key

NETS = tuple(range(1100, 2000, 100))
_MOVE_STATS = re.compile(r"(\w{4,5})\s.*?\(P:\s*([\d.]+)%\)")


def net_for(elo: int) -> int:
    """Closest network; below 1100 and above 1900 there is none, so the nearest is used."""
    return max(NETS[0], min(NETS[-1], int(elo / 100 + 0.5) * 100))


def find_maia() -> Path | None:
    """Folder with lc0.exe and every maia-*.pb.gz (MAIA_DIR overrides it), or None."""
    folder = Path(os.environ["MAIA_DIR"]) if "MAIA_DIR" in os.environ else asset_path("engine", "maia")
    complete = (folder / "lc0.exe").is_file() and all((folder / f"maia-{n}.pb.gz").is_file() for n in NETS)
    return folder if complete else None


@dataclass(frozen=True)
class HumanMoves:
    key: str                          # position_key
    net: int                          # rating of the network
    share: dict[chess.Move, float]    # move -> 0..1


@dataclass(frozen=True)
class MaiaJob:
    board: chess.Board                # with its move history: Maia looks at the last moves too
    net: int


class MaiaThread(EngineThread):
    human_moves = Signal(object)      # HumanMoves

    def __init__(self, command, folder: Path, parent=None) -> None:
        super().__init__(command, parent)
        self._folder = folder
        self._net = 0

    def configure(self, engine: chess.engine.SimpleEngine) -> str:
        self._set_options(engine, {"VerboseMoveStats": True, "PolicyTemperature": "1.0", "Threads": 1})
        return "human moves by rating"

    def handle(self, job: MaiaJob) -> None:
        assert self.engine is not None
        if job.net != self._net:
            self._set_options(self.engine, {"WeightsFile": str(self._folder / f"maia-{job.net}.pb.gz")})
            self._net = job.net
        share: dict[chess.Move, float] = {}
        # game=net: a "new game" per network, otherwise lc0 answers from the previous network's cache.
        with self.engine.analysis(job.board, chess.engine.Limit(nodes=1), game=job.net) as analysis:
            for info in analysis:
                found = _MOVE_STATS.match(info.get("string", ""))
                if found and found[1] != "node":
                    try:                                     # castling is reported as king takes rook
                        share[job.board.parse_uci(found[1])] = float(found[2]) / 100
                    except ValueError:
                        continue
        if not self._cancel.is_set():                        # empty = fall back to the accuracy target
            self.human_moves.emit(HumanMoves(position_key(job.board), job.net, share))
