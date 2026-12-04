"""Move-quality classification and the coaching candidate tiers (Qt-free).

All thresholds are in *win-percentage points lost* from the mover's point of
view (see analytics.winprob), which behaves sensibly in both equal and
lopsided positions, unlike raw centipawns.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import chess

from analytics.accuracy import move_accuracy, target_win_loss
from analytics.winprob import win_percent_from
from core.game import PIECE_VALUES
from engine.types import MATE_CP, AnalysisResult, Line


# ---------------------------------------------------------------- quality
class Quality(str, Enum):
    BRILLIANT = "Brilliant"
    BEST = "Best"
    EXCELLENT = "Excellent"
    GOOD = "Good"
    INACCURACY = "Inaccuracy"
    MISTAKE = "Mistake"
    BLUNDER = "Blunder"


QUALITY_ORDER = list(Quality)

# Upper bound of win% loss for each non-best quality.
QUALITY_LIMITS = [
    (Quality.EXCELLENT, 2.0),
    (Quality.GOOD, 5.0),
    (Quality.INACCURACY, 10.0),
    (Quality.MISTAKE, 20.0),
]


def line_win(line: Line) -> float:
    """Win% for the side to move if it plays this line."""
    return win_percent_from(line.cp, line.mate)


def quality_from_loss(win_loss: float, is_best: bool, brilliant: bool = False) -> Quality:
    if is_best or win_loss <= 0.0:
        return Quality.BRILLIANT if brilliant else Quality.BEST
    if brilliant:
        return Quality.BRILLIANT
    for quality, limit in QUALITY_LIMITS:
        if win_loss <= limit:
            return quality
    return Quality.BLUNDER


# -------------------------------------------------------------- sacrifice
def material_net_after(board: chess.Board, move: chess.Move) -> int:
    """Rough material outcome (pawns) of `move` if the opponent captures back
    on the destination square with their cheapest attacker."""
    piece = board.piece_at(move.from_square)
    if piece is None:
        return 0
    captured = board.piece_at(move.to_square)
    gained = PIECE_VALUES.get(captured.piece_type, 0) if captured else 0
    if board.is_en_passant(move):
        gained = 1
    moved_type = move.promotion or piece.piece_type
    moved_value = PIECE_VALUES.get(moved_type, 0)

    after = board.copy(stack=False)
    after.push(move)
    attackers = [sq for sq in after.attackers(not piece.color, move.to_square)
                 if after.piece_at(sq).piece_type != chess.KING
                 or not after.attackers(piece.color, move.to_square)]
    if not attackers or moved_type == chess.KING:
        return gained
    if not after.attackers(piece.color, move.to_square):
        return gained - moved_value                       # simply hangs
    cheapest = min(PIECE_VALUES.get(after.piece_at(sq).piece_type, 0) for sq in attackers)
    return gained - moved_value + cheapest if cheapest < moved_value else gained


def is_sacrifice(board: chess.Board, move: chess.Move) -> bool:
    piece = board.piece_at(move.from_square)
    if piece is None or piece.piece_type in (chess.PAWN, chess.KING):
        return False
    return material_net_after(board, move) <= -2


# ------------------------------------------------------- played-move verdict
@dataclass(frozen=True)
class MoveJudgement:
    ply: int
    color: chess.Color
    san: str
    quality: Quality
    win_before: float          # mover's win% with best play
    win_after: float           # mover's win% after the move played
    win_loss: float
    accuracy: float            # 0..100 per-move accuracy
    cp_loss: int               # capped at 1000, for ACPL
    best_san: str
    best_move: chess.Move


def judge_move(ply: int, board_before: chess.Board, move: chess.Move,
               before: AnalysisResult, after: AnalysisResult | None) -> MoveJudgement | None:
    """Grade a played move. Prefers the move's own line from the pre-move
    search (same depth as the best line); otherwise uses the post-move eval."""
    best = before.best
    if best is None:
        return None
    win_before = line_win(best)
    own = next((line for line in before.lines if line.move == move), None)

    board_after = board_before.copy(stack=False)
    board_after.push(move)
    if own is not None:
        win_after, cp_after = line_win(own), own.cp
    elif board_after.is_checkmate():
        win_after, cp_after = 100.0, MATE_CP
    elif board_after.is_game_over(claim_draw=False):
        win_after, cp_after = 50.0, 0
    elif after is not None and after.best is not None:
        win_after, cp_after = 100.0 - line_win(after.best), -after.best.cp
    else:
        return None

    win_loss = max(0.0, win_before - win_after)
    is_best = move == best.move
    brilliant = (win_loss <= 1.0 and win_after >= 50.0 and win_before < 97.0
                 and is_sacrifice(board_before, move))
    return MoveJudgement(
        ply=ply,
        color=board_before.turn,
        san=board_before.san(move),
        quality=quality_from_loss(win_loss, is_best, brilliant),
        win_before=win_before,
        win_after=win_after,
        win_loss=win_loss,
        accuracy=move_accuracy(win_loss),
        cp_loss=max(0, min(1000, best.cp - cp_after)),
        best_san=best.san,
        best_move=best.move,
    )


# ---------------------------------------------------------- candidate tiers
class Tier(str, Enum):
    BEST = "Best"
    GOOD = "Good"
    OK = "OK"
    INACCURACY = "Inaccuracy"


TIER_ORDER = list(Tier)
# (min exclusive, max inclusive, ideal) win% loss for the non-best tiers.
# Aligned with QUALITY_LIMITS so a candidate's tier matches the grade it gets
# when played: Good tier = "Excellent", OK = "Good", Inaccuracy = "Inaccuracy".
TIER_RANGES = {
    Tier.GOOD: (-0.01, 2.0, 0.0),
    Tier.OK: (2.0, 5.0, 3.5),
    Tier.INACCURACY: (5.0, 10.0, 7.5),
}


@dataclass(frozen=True)
class Candidate:
    tier: Tier
    badge: str               # "Brilliant" | tier name
    line: Line
    win_loss: float
    explanation: str
    is_target: bool = False


def tier_for_target(target_accuracy: float) -> Tier:
    loss = target_win_loss(target_accuracy)
    if loss <= 0.5:                      # ~98%+ targets: only the top move keeps pace
        return Tier.BEST
    if loss <= TIER_RANGES[Tier.GOOD][1]:
        return Tier.GOOD
    if loss <= TIER_RANGES[Tier.OK][1]:
        return Tier.OK
    return Tier.INACCURACY


def build_candidates(board: chess.Board, result: AnalysisResult,
                     target_accuracy: float) -> list[Candidate]:
    """At most one representative move per tier, best tier first."""
    from analytics.explain import explain_move   # avoid import cycle

    if not result.lines:
        return []
    best_win = line_win(result.lines[0])
    scored = [(line, max(0.0, best_win - line_win(line))) for line in result.lines]

    picks: dict[Tier, tuple[Line, float]] = {Tier.BEST: scored[0]}
    used = {scored[0][0].move}
    for tier, (lo, hi, ideal) in TIER_RANGES.items():
        options = [(l, loss) for l, loss in scored[1:] if lo < loss <= hi and l.move not in used]
        if options:
            choice = min(options, key=lambda item: abs(item[1] - ideal))
            picks[tier] = choice
            used.add(choice[0].move)

    wanted = tier_for_target(target_accuracy)
    if wanted not in picks:   # nearest available tier, preferring the stronger side
        idx = TIER_ORDER.index(wanted)
        order = sorted(picks, key=lambda t: (abs(TIER_ORDER.index(t) - idx),
                                             TIER_ORDER.index(t) > idx))
        wanted = order[0]

    out = []
    for tier in TIER_ORDER:
        if tier not in picks:
            continue
        line, loss = picks[tier]
        badge = tier.value
        if tier is Tier.BEST and is_sacrifice(board, line.move) and best_win < 97:
            badge = "Brilliant"
        out.append(Candidate(tier, badge, line, loss, explain_move(board, line, loss),
                             is_target=tier is wanted))
    return out
