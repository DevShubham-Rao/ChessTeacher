"""Qt-free engine result types shared by the analyzer, coach and analytics."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import chess
import chess.engine

MATE_CP = 10_000   # mate-in-n is mapped to ±(MATE_CP - n) centipawns


def position_key(board_or_fen: chess.Board | str) -> str:
    """FEN without move counters, so transpositions share cached analysis."""
    fen = board_or_fen.fen() if isinstance(board_or_fen, chess.Board) else board_or_fen
    return " ".join(fen.split()[:4])


@dataclass(frozen=True)
class Line:
    rank: int                      # 1 = engine's top choice
    move: chess.Move
    san: str
    cp: int                        # side-to-move point of view
    mate: int | None               # side-to-move POV: +n = side to move mates in n
    pv: tuple[chess.Move, ...]
    pv_san: str
    depth: int


@dataclass(frozen=True)
class AnalysisResult:
    request_id: int
    fen: str
    turn: chess.Color
    lines: tuple[Line, ...]
    depth: int
    final: bool
    nodes: int = 0
    seconds: float = 0.0

    @property
    def key(self) -> str:
        return position_key(self.fen)

    @property
    def best(self) -> Line | None:
        return self.lines[0] if self.lines else None

    @property
    def white_cp(self) -> int | None:
        if not self.best:
            return None
        return self.best.cp if self.turn == chess.WHITE else -self.best.cp

    @property
    def white_mate(self) -> int | None:
        if not self.best or self.best.mate is None:
            return None
        return self.best.mate if self.turn == chess.WHITE else -self.best.mate

    def eval_text(self) -> str:
        """White-POV evaluation, e.g. '+0.42', '-1.30', '#3', '#-2'."""
        if not self.best:
            return "—"
        if self.white_mate is not None:
            return f"#{self.white_mate}"
        return f"{self.white_cp / 100:+.2f}"


def lines_from_infos(board: chess.Board, infos: Iterable[chess.engine.InfoDict]) -> tuple[Line, ...]:
    lines: list[Line] = []
    for i, info in enumerate(infos):
        pv = info.get("pv")
        score = info.get("score")
        if not pv or score is None:
            continue
        pov = score.pov(board.turn)
        try:
            san = board.san(pv[0])
            pv_san = board.variation_san(pv[:8])
        except (ValueError, AssertionError):
            continue    # stale/garbled line from the engine
        lines.append(Line(
            rank=int(info.get("multipv", i + 1)),
            move=pv[0],
            san=san,
            cp=int(pov.score(mate_score=MATE_CP)),
            mate=pov.mate(),
            pv=tuple(pv),
            pv_san=pv_san,
            depth=int(info.get("depth", 0)),
        ))
    lines.sort(key=lambda line: (-line.cp, line.rank))
    return tuple(lines)
