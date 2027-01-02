"""Checkmates you can premove with 100% certainty (Qt-free).

A premove is entered before the opponent replies, so a plan only counts when the same moves,
in the same order, are legal and end in mate against every possible reply. Any such plan is
shown, even when it isn't the engine's favourite mate.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import chess

from analytics.screen_insight import COLORS, Arrow
from engine.types import Line

PREMOVE = "premove"
PREMOVE_COLOR = "#c56bff"
COLORS[PREMOVE] = PREMOVE_COLOR
# shortcut: mates longer than MAX_MOVES, or needing more than NODE_BUDGET positions (a few
# seconds), are not found; raise both if longer premove chains are wanted.
MAX_MOVES = 5
NODE_BUDGET = 20_000


@dataclass(frozen=True)
class MatePlan:
    """Your moves until mate. The first is played now if it is your turn; the rest are premoves."""
    moves: tuple[chess.Move, ...]
    sans: tuple[str, ...]
    your_turn: bool

    @property
    def mate_in(self) -> int:
        return len(self.moves)

    @property
    def play(self) -> chess.Move | None:
        return self.moves[0] if self.your_turn else None

    @property
    def premoves(self) -> tuple[chess.Move, ...]:
        return self.moves[1:] if self.your_turn else self.moves

    def describe(self) -> str:
        premoves = self.sans[1:] if self.your_turn else self.sans
        parts = [f"Play {self.sans[0]} now."] if self.your_turn else []
        if premoves:
            parts.append(f"Premove {', then '.join(premoves)}. It's mate whatever they play.")
        return " ".join(parts)


class _TooHard(Exception):
    pass


class _Stalemate(Exception):
    pass


def _replies(positions, budget: list[int]):
    """Every position the opponent can reach, one at a time, so dead ends stop early."""
    seen = set()
    for board in positions:
        stuck = True
        for reply in board.legal_moves:
            stuck = False
            _spend(budget)
            after = board.copy(stack=False)
            after.push(reply)
            key = after._transposition_key()
            if key not in seen:
                seen.add(key)
                yield after
        if stuck:
            raise _Stalemate


def _spend(budget: list[int]) -> None:
    budget[0] -= 1
    if budget[0] < 0:
        raise _TooHard


def _is_mate(board: chess.Board, move: chess.Move, budget: list[int]) -> bool:
    if not board.gives_check(move):
        return False
    _spend(budget)
    board.push(move)
    mate = board.is_checkmate()
    board.pop()
    return mate


def _play(positions: list[chess.Board], move: chess.Move, budget: list[int]):
    """The positions after ``move`` that aren't checkmate yet."""
    for board in positions:
        _spend(budget)
        after = board.copy(stack=False)
        after.push(move)
        if not after.is_checkmate():
            yield after


def _premoves(positions, depth: int, budget: list[int]) -> list[chess.Move] | None:
    """Opponent to move in every one of ``positions``: up to ``depth`` premoves, the same ones
    whatever they reply, that always end in mate. ``positions`` is never empty."""
    reached: list[chess.Board] = []
    common: list[chess.Move] | None = None
    try:
        for board in _replies(positions, budget):
            if depth == 1:
                common = [m for m in (board.legal_moves if common is None else common)
                          if (common is None or board.is_legal(m)) and _is_mate(board, m, budget)]
            else:
                common = (list(board.legal_moves) if common is None else
                          [m for m in common if board.is_legal(m)])
                reached.append(board)
            if not common:
                return None
    except _Stalemate:
        return None
    if not common:
        return None
    if depth == 1:
        return [min(common, key=chess.Move.uci)]
    common.sort(key=lambda m: (not reached[0].gives_check(m), m.uci()))
    for move in common:
        more = _premoves(_play(reached, move, budget), depth - 1, budget)
        if more is not None:
            return [move, *more]
    return None


def _sans(board: chess.Board, moves: tuple[chess.Move, ...], your_turn: bool) -> tuple[str, ...]:
    """Names of the moves along one possible game that lasts to the end."""
    starts = []
    for reply in [None] if your_turn else list(board.legal_moves):
        starts.append(board.copy(stack=False))
        if reply is not None:
            starts[-1].push(reply)
    for before in starts:
        name = before.san(moves[0])
        if len(moves) == 1:
            return (name,)
        before.push(moves[0])
        rest = () if before.is_checkmate() else _sans(before, moves[1:], False)
        if rest:
            return (name, *rest)
    return ()                                    # every game on this path ends early


def _search(board: chess.Board, first_moves: tuple[chess.Move, ...], your_turn: bool, shortest: int,
            budget: list[int]) -> MatePlan | None:
    starts = []
    for move in first_moves:
        after = board.copy(stack=False)
        after.push(move)
        if after.is_checkmate():
            return MatePlan((move,), (board.san(move),), True)
        starts.append((move, after))
    try:
        for length in range(shortest, MAX_MOVES + 1):                      # shortest plan first
            if not your_turn:
                found = _premoves([board], length, budget)
                if found:
                    return MatePlan(tuple(found), _sans(board, tuple(found), False), False)
                continue
            for move, after in starts if length > 1 else ():
                more = _premoves([after], length - 1, budget)
                if more:
                    return MatePlan((move, *more), _sans(board, (move, *more), True), True)
    except _TooHard:
        pass
    return None


def forced_mates(board: chess.Board, lines: tuple[Line, ...], me: chess.Color) -> list[Line]:
    """The engine's lines that force mate for ``me``. Without one no certain mate exists."""
    mine = board.turn == me
    mates = [line for line in lines if line.mate and (line.mate > 0) == mine and board.is_legal(line.move)]
    if not mine and len(mates) < len(lines):
        return []
    return sorted(mates, key=lambda line: abs(line.mate))


def mate_plan(board: chess.Board, lines: tuple[Line, ...], me: chess.Color,
              budget: list[int] | None = None) -> MatePlan | None:
    """The shortest mate for ``me`` that can be premoved with certainty, starting with any
    move that forces mate. Slow: run it off the GUI thread; set ``budget[0]`` to 0 to stop it."""
    mates = forced_mates(board, lines, me)
    if not mates:
        return None
    mine = board.turn == me
    return _search(board.copy(stack=False), tuple(line.move for line in mates) if mine else (), mine,
                   abs(mates[0].mate if mine else mates[-1].mate), budget or [NODE_BUDGET])


def advance(plan: MatePlan | None, board: chess.Board, move: chess.Move, me: chess.Color) -> MatePlan | None:
    """The plan after ``move`` was played in ``board``; None when it ended or was left."""
    if plan is None or plan.your_turn != (board.turn == me):
        return None
    if not plan.your_turn:
        return replace(plan, your_turn=True)
    if move != plan.moves[0] or len(plan.moves) == 1:
        return None
    return MatePlan(plan.moves[1:], plan.sans[1:], False)


def plan_arrows(plan: MatePlan) -> list[Arrow]:
    """Numbered arrows in playing order."""
    return [Arrow(move, PREMOVE_COLOR, PREMOVE, 0.17, str(i)) for i, move in enumerate(plan.moves, 1)]
