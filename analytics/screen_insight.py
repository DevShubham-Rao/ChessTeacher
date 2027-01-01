"""Everything the Screen Practice overlay shows, computed from one analysis (Qt-free).

* every scored move graded with the same scale as played moves (Best ... Blunder)
* the recommended move for the player's target accuracy
* one representative move per grade (these become the coloured arrows)
* win chance / eval for the side to move and for the player
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import chess

from analytics.accuracy import move_accuracy, target_win_loss
from analytics.classify import MoveJudgement, Quality, is_sacrifice, line_win, quality_from_loss
from analytics.style import BALANCED, get_style, pick, pick_human
from engine.types import AnalysisResult, Line

# Arrow / label colours. Recommended has its own colour on top of the grade colours.
RECOMMENDED = "recommended"
COLORS = {
    RECOMMENDED: "#3ea6ff",
    Quality.BRILLIANT: "#1fc7c1",
    Quality.BEST: "#35c759",
    Quality.EXCELLENT: "#9bdc4b",
    Quality.GOOD: "#f2d13a",
    Quality.INACCURACY: "#f59b23",
    Quality.MISTAKE: "#ec5f27",
    Quality.BLUNDER: "#d61f1f",
}
LABELS = {RECOMMENDED: "Recommended for your %", **{q: q.value for q in Quality}}


@dataclass(frozen=True)
class MoveInfo:
    line: Line
    quality: Quality
    win_loss: float            # win% points lost vs the best move
    win_after: float           # mover's win% after this move
    accuracy: float            # per-move accuracy if played
    recommended: bool = False

    @property
    def move(self) -> chess.Move:
        return self.line.move

    @property
    def san(self) -> str:
        return self.line.san


@dataclass(frozen=True)
class Insight:
    fen: str
    turn: chess.Color
    depth: int
    nodes: int
    seconds: float
    final: bool
    moves: tuple[MoveInfo, ...]                     # best first
    recommended: MoveInfo | None
    target_accuracy: float
    target_loss: float
    per_grade: dict[Quality, MoveInfo] = field(default_factory=dict)
    source: str = "accuracy"      # what picked the recommended move: accuracy | elo | style | opening
    source_name: str = ""         # the style's or opening's name
    source_why: str = ""          # what the style liked about the move
    elo: int = 0                  # rating the human moves are for (0 = Maia not available)
    human: tuple[tuple[str, float], ...] = ()      # (SAN, share of players), most popular first

    @property
    def recommended_title(self) -> str:
        if self.source == "opening":
            return f"Your opening: {self.source_name}"
        if self.source == "elo":
            return f"Natural move at {self.elo} Elo"
        if self.source == "style":
            return f"{self.source_name} move" + (f" at {self.elo} Elo" if self.elo else "")
        return f"Recommended for your {self.target_accuracy:.0f}%"

    def share_of(self, san: str) -> float:
        """How many players of your rating play this move here (0..1)."""
        return dict(self.human).get(san, 0.0)

    @property
    def best(self) -> MoveInfo | None:
        return self.moves[0] if self.moves else None

    @property
    def win_chance(self) -> float:
        """Side to move's winning chances (0-100)."""
        return self.best.win_after if self.best else 50.0

    def win_chance_for(self, color: chess.Color) -> float:
        return self.win_chance if color == self.turn else 100.0 - self.win_chance

    def eval_text(self) -> str:
        """White-POV evaluation, e.g. +0.42 / #-3."""
        if not self.best:
            return "—"
        return white_pov(self.best.line, self.turn)


def white_pov(line: Line, turn: chess.Color) -> str:
    sign = 1 if turn == chess.WHITE else -1
    if line.mate is not None:
        return f"#{line.mate * sign}"
    return f"{line.cp * sign / 100:+.2f}"


def build_insight(board: chess.Board, result: AnalysisResult, target_accuracy: float,
                  style: str = BALANCED, book: tuple[chess.Move, str] | None = None, *,
                  elo: int = 0, human: dict[chess.Move, float] | None = None) -> Insight:
    """``book`` is (move, opening name) when a chosen opening covers this position. ``human``
    is how often players rated ``elo`` play each move; ``elo`` without it = still on its way."""
    lines = result.lines
    target = target_win_loss(target_accuracy)
    if not lines:
        return Insight(board.fen(), board.turn, result.depth, result.nodes, result.seconds,
                       result.final, (), None, target_accuracy, target)
    best_win = line_win(lines[0])
    moves = []
    for i, line in enumerate(lines):
        loss = max(0.0, best_win - line_win(line))
        brilliant = (i == 0 and best_win < 97 and is_sacrifice(board, line.move))
        moves.append(MoveInfo(line, quality_from_loss(loss, i == 0, brilliant), loss,
                              line_win(line), move_accuracy(loss)))
    book_idx = next((i for i, m in enumerate(moves) if book and m.move == book[0]), None)
    source, name, why = "accuracy", "", ""
    if book_idx is not None:
        rec_idx, source, name = book_idx, "opening", book[1]
    elif book and not result.final:
        rec_idx, source, name = None, "opening", book[1]      # not scored yet: don't flash another move
    elif elo and human is None:
        rec_idx, source, name = None, "elo", f"{elo} Elo"
    elif human:
        chosen = get_style(style)
        rec_idx, why = pick_human(board, chosen, [(m.line, m.win_loss) for m in moves], target, human)
        source, name = ("elo", f"{elo} Elo") if style == BALANCED else ("style", chosen.name)
    elif style != BALANCED:
        chosen = get_style(style)
        rec_idx, why = pick(board, chosen, [(m.line, m.win_loss) for m in moves], target)
        source, name = "style", chosen.name
    else:
        # The move whose loss is closest to what the target accuracy allows per move;
        # ties go to the stronger move.
        rec_idx = min(range(len(moves)), key=lambda i: (abs(moves[i].win_loss - target), i))
    if rec_idx is not None:
        moves[rec_idx] = replace(moves[rec_idx], recommended=True)
    per_grade: dict[Quality, MoveInfo] = {}
    for info in moves:                       # first (= strongest) move of each grade
        per_grade.setdefault(info.quality, info)
    return Insight(board.fen(), board.turn, result.depth, result.nodes, result.seconds,
                   result.final, tuple(moves), None if rec_idx is None else moves[rec_idx],
                   target_accuracy, target, per_grade, source, name, why, elo if human else 0,
                   tuple((board.san(m), p) for m, p in sorted((human or {}).items(), key=lambda kv: -kv[1])[:8]
                         if board.is_legal(m)))


@dataclass(frozen=True)
class Arrow:
    move: chess.Move
    color: str
    kind: object                  # Quality or RECOMMENDED
    width: float                  # relative to the square size
    label: str = ""               # short text in a dot on the arrow, e.g. its order


def arrows_for(insight: Insight, enabled: dict) -> list[Arrow]:
    """Arrows to draw, back to front. `enabled` maps Quality/RECOMMENDED -> bool.

    When the recommended move is also the best (or another graded) move, both are
    drawn: the grade colour underneath, a narrower recommended arrow on top."""
    out: list[Arrow] = []
    for quality in reversed(list(Quality)):            # worst grades at the back
        info = insight.per_grade.get(quality)
        if info is None or not enabled.get(quality, False):
            continue
        out.append(Arrow(info.move, COLORS[quality], quality,
                         0.20 if quality in (Quality.BEST, Quality.BRILLIANT) else 0.14))
    # Longer arrows first: a shorter arrow along the same path (d2-d3 under d2-d4)
    # is then drawn on top and stays visible. The sort is stable, so equal lengths
    # keep worst-at-the-back.
    out.sort(key=lambda a: -chess.square_distance(a.move.from_square, a.move.to_square))
    rec = insight.recommended
    if rec is not None and enabled.get(RECOMMENDED, False):
        shares = any(a.move == rec.move for a in out)
        out.append(Arrow(rec.move, COLORS[RECOMMENDED], RECOMMENDED, 0.10 if shares else 0.16))
    return out


# ------------------------------------------------------------------ setup preview
DEMO_FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
# (uci, centipawns) chosen so every grade appears once for an 80% target.
_DEMO_MOVES = [("f1b5", 45), ("d2d4", 30), ("b1c3", 5), ("a2a3", -35),
               ("h2h3", -110), ("f3g5", -400)]


def demo_insight(target_accuracy: float = 80) -> Insight:
    """A fixed, plausible analysis used to preview the arrows in the setup screen."""
    board = chess.Board(DEMO_FEN)
    lines = []
    for rank, (uci, cp) in enumerate(_DEMO_MOVES, 1):
        move = chess.Move.from_uci(uci)
        lines.append(Line(rank, move, board.san(move), cp, None, (move,), board.san(move), 20))
    result = AnalysisResult(0, DEMO_FEN, board.turn, tuple(lines), 20, True)
    return build_insight(board, result, target_accuracy)


# ------------------------------------------------------------------ game accuracy
def game_accuracy(judgements: list[MoveJudgement]) -> float | None:
    """Average per-move accuracy (None before the first graded move)."""
    if not judgements:
        return None
    return sum(j.accuracy for j in judgements) / len(judgements)
