"""Forced mates as a plan you can premove (Qt-free).

A premove is entered before the opponent replies, so it is only safe when it works whatever
they play. ``mate_plan`` turns the engine's mating line into the move to play now plus the
premoves after it, and checks each premove against every legal reply.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import chess

from analytics.screen_insight import COLORS, Arrow
from engine.types import Line

PREMOVE = "premove"
PREMOVE_COLOR = "#c56bff"
COLORS[PREMOVE] = PREMOVE_COLOR
NODE_BUDGET = 4000                   # positions looked at to prove a premove safe


@dataclass(frozen=True)
class Step:
    move: chess.Move
    san: str
    sure: bool                       # works against every reply
    expects: chess.Move              # the reply the engine expects before it
    expects_san: str


@dataclass(frozen=True)
class MatePlan:
    mate_in: int                     # your moves until mate
    play: chess.Move | None          # your move right now (None while the opponent is to move)
    play_san: str
    steps: tuple[Step, ...]          # premoves after it, in order

    @property
    def sure(self) -> int:
        return sum(s.sure for s in self.steps)

    def describe(self) -> str:
        parts = [f"Play {self.play_san} now."] if self.play else []
        safe = [s.san for s in self.steps if s.sure]
        if safe:
            parts.append(f"Premove {', then '.join(safe)}: works against every reply.")
        elif self.steps:
            s = self.steps[0]
            parts.append(f"Next would be {s.san}, but only if they play {s.expects_san}. "
                         "Not safe to premove: wait for their move.")
        elif self.mate_in > 1 or not self.play:
            parts.append("Nothing safe to premove yet: wait for their move.")
        return " ".join(parts)


def _always_mates(board: chess.Board, chain: list[chess.Move], budget: list[int]) -> bool:
    """Opponent to move: do these premoves, played one after another, mate against every reply?"""
    if not chain:
        return False
    replies = list(board.legal_moves)
    if not replies:
        return False                                          # stalemate
    for reply in replies:
        budget[0] -= 1
        if budget[0] < 0:
            return False
        board.push(reply)
        ok = board.is_legal(chain[0])
        if ok:
            board.push(chain[0])
            ok = board.is_checkmate() or _always_mates(board, chain[1:], budget)
            board.pop()
        board.pop()
        if not ok:
            return False
    return True


def _mate_against_all(board: chess.Board) -> chess.Move | None:
    """One move that is checkmate after every legal reply, if there is one."""
    common: set[chess.Move] | None = None
    for reply in board.legal_moves:
        board.push(reply)
        candidates = list(board.legal_moves) if common is None else [m for m in common if board.is_legal(m)]
        mates = set()
        for move in candidates:
            board.push(move)
            if board.is_checkmate():
                mates.add(move)
            board.pop()
        board.pop()
        common = mates
        if not common:
            return None
    return min(common, key=chess.Move.uci) if common else None


def _steps(board: chess.Board, pv: list[chess.Move]) -> tuple[Step, ...]:
    """Premoves from a position where the opponent is to move; pv starts with their reply."""
    board = board.copy(stack=False)
    steps: list[Step] = []

    def add(move: chess.Move, reply: chess.Move, sure: bool) -> None:
        reply_san = board.san(reply)
        board.push(reply)
        steps.append(Step(move, board.san(move), sure, reply, reply_san))
        board.push(move)

    while len(pv) >= 2 and board.is_legal(pv[0]) and not board.is_game_over():
        if _always_mates(board, pv[1::2], [NODE_BUDGET]):
            while len(pv) >= 2:
                add(pv[1], pv[0], True)
                pv = pv[2:]
            break
        final = _mate_against_all(board)
        if final is not None:
            add(final, pv[0], True)
            break
        forced = board.legal_moves.count() == 1
        if not forced and steps:
            break
        probe = board.copy(stack=False)
        probe.push(pv[0])
        if not probe.is_legal(pv[1]):
            break
        add(pv[1], pv[0], forced)
        if not forced:
            break
        pv = pv[2:]
    return tuple(steps)


def mate_plan(board: chess.Board, line: Line | None, me: chess.Color) -> MatePlan | None:
    """The plan when ``line`` (the engine's best) is a forced mate for ``me``, else None."""
    if line is None or not line.mate or not line.pv or not board.is_legal(line.pv[0]):
        return None
    mine = board.turn == me
    if (line.mate > 0) != mine:
        return None
    if not mine:
        return MatePlan(-line.mate, None, "", _steps(board, list(line.pv)))
    after = board.copy(stack=False)
    after.push(line.move)
    return MatePlan(line.mate, line.move, board.san(line.move), _steps(after, list(line.pv[1:])))


def advance(plan: MatePlan | None, board: chess.Board, move: chess.Move, me: chess.Color) -> MatePlan | None:
    """The plan after ``move`` was played in ``board``; None when it no longer applies."""
    if plan is None:
        return None
    if board.turn == me:
        if move != plan.play or plan.mate_in <= 1:
            return None
        return replace(plan, mate_in=plan.mate_in - 1, play=None, play_san="")
    if plan.play is not None or not plan.steps:
        return None
    step = plan.steps[0]
    after = board.copy(stack=False)
    after.push(move)
    if not (step.sure or move == step.expects) or not after.is_legal(step.move):
        return None
    return replace(plan, play=step.move, play_san=after.san(step.move), steps=plan.steps[1:])


def plan_arrows(plan: MatePlan, already_set: int = 0) -> list[Arrow]:
    """Numbered arrows: your move now, then the premoves ('?' = not safe to premove).
    Premoves you have already entered are left out."""
    moves = [(plan.play, True)] if plan.play else []
    moves += [(s.move, s.sure) for s in plan.steps]
    return [Arrow(move, PREMOVE_COLOR, PREMOVE, 0.17 if sure else 0.10, f"{i}" if sure else f"{i}?")
            for i, (move, sure) in enumerate(moves, 1) if i > already_set]
