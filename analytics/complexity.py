"""Position complexity (Low / Medium / High) from engine lines + board tension.

Inputs, per the spec:
  * viable moves  — main lines within 50 cp of the best move
  * spread        — win% gap between the best and the 3rd-best move
                    (a big gap means only one or two moves hold the position)
  * tension       — hanging pieces (both sides), available captures/checks, check

score = 100 * (0.40 * spread + 0.30 * scarcity + 0.30 * tension), each in 0..1.
Overrides: a single legal move is "forced" (score 0); an obvious recapture
(best move retakes on the square just captured on, clearly best) caps at 20.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import chess

from analytics.classify import line_win
from analytics.explain import NAMES, is_hanging
from engine.types import AnalysisResult

VIABLE_CP = 50


class Level(str, Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"


@dataclass(frozen=True)
class Complexity:
    score: int
    level: Level
    viable: int
    spread: float              # win% points between best and 3rd-best
    hanging: int
    captures: int
    checks: int
    forced: bool
    recapture: bool
    reasons: tuple[str, ...]


def _level(score: int) -> Level:
    if score < 35:
        return Level.LOW
    if score < 65:
        return Level.MEDIUM
    return Level.HIGH


def assess(board: chess.Board, result: AnalysisResult, multipv: int,
           last_capture_square: int | None = None) -> Complexity:
    legal = list(board.legal_moves)
    main = [line for line in result.lines if line.rank <= multipv] or list(result.lines)
    if len(legal) == 1:
        return Complexity(0, Level.LOW, 1, 0.0, 0, 0, 0, True, False,
                          ("Only one legal move",))

    best = main[0]
    viable = sum(1 for line in main if best.cp - line.cp <= VIABLE_CP)
    third = main[min(2, len(main) - 1)]
    spread = max(0.0, line_win(best) - line_win(third)) if len(main) > 1 else 0.0

    hanging_squares = [sq for sq in chess.SquareSet(board.occupied)
                       if board.piece_at(sq).piece_type != chess.KING and is_hanging(board, sq)]
    captures = sum(1 for m in legal if board.is_capture(m))
    checks = sum(1 for m in legal if board.gives_check(m))

    s_spread = min(1.0, spread / 25.0)
    s_scarcity = {1: 1.0, 2: 0.7, 3: 0.45}.get(viable, 0.2)
    s_tension = min(1.0, 0.25 * len(hanging_squares) + 0.05 * captures + 0.06 * checks
                    + (0.2 if board.is_check() else 0.0))
    score = round(100 * (0.40 * s_spread + 0.30 * s_scarcity + 0.30 * s_tension))

    recapture = (last_capture_square is not None and best.move.to_square == last_capture_square
                 and board.is_capture(best.move) and spread >= 10.0)
    if recapture:
        score = min(score, 20)

    reasons: list[str] = []
    if recapture:
        reasons.append("Straightforward recapture")
    elif viable == 1 and spread >= 10:
        reasons.append("Only one move keeps the balance")
    elif viable >= 4 and spread < 5:
        reasons.append("Many good options")
    if hanging_squares:
        names = ", ".join(f"{NAMES[board.piece_at(sq).piece_type]} {chess.square_name(sq)}"
                          for sq in hanging_squares[:3])
        reasons.append(f"Loose pieces: {names}")
    if board.is_check():
        reasons.append("You are in check")
    if captures >= 4:
        reasons.append(f"{captures} captures available")
    if not reasons:
        reasons.append("Quiet position")

    return Complexity(score, _level(score), viable, round(spread, 1), len(hanging_squares),
                      captures, checks, False, recapture, tuple(reasons))
