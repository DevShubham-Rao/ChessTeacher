"""Session performance report (Qt-free): accuracy vs target, a projected
performance rating (an *estimate*), move-quality distribution, ACPL,
time-management efficiency, and an opening / middlegame / endgame breakdown
of accuracy and clock usage.

Everything here is computed from plain data (move records, judgements,
pacing verdicts, timings) so it can be tested without Qt or an engine.
"""
from __future__ import annotations

import bisect
from dataclasses import asdict, dataclass, field
from enum import Enum

import chess

from analytics.classify import MoveJudgement, Quality
from analytics.pacing import PacingVerdict, efficiency_score
from core.clock import MoveTiming
from core.game import GameResult, MoveRecord


# ----------------------------------------------------------------- phases
class Phase(str, Enum):
    OPENING = "Opening"
    MIDDLEGAME = "Middlegame"
    ENDGAME = "Endgame"


_PHASE_VALUES = {chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
OPENING_MOVES = 10           # full moves
ENDGAME_MATERIAL = 26        # both sides' non-pawn material (pawn units); start = 62


def non_pawn_material(board: chess.Board) -> int:
    return sum(v * len(board.pieces(pt, color))
               for pt, v in _PHASE_VALUES.items() for color in chess.COLORS)


def _developed_minors(board: chess.Board, color: chess.Color) -> int:
    home = chess.BB_RANK_1 if color == chess.WHITE else chess.BB_RANK_8
    minors = board.pieces_mask(chess.KNIGHT, color) | board.pieces_mask(chess.BISHOP, color)
    return chess.popcount(minors & ~home)


def phase_of(board: chess.Board) -> Phase:
    """Endgame once most pieces are traded (or queens are off and little is left);
    opening for the first OPENING_MOVES moves while development is incomplete."""
    material = non_pawn_material(board)
    queens = len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK))
    if material <= ENDGAME_MATERIAL or (queens == 0 and material <= 32):
        return Phase.ENDGAME
    if board.fullmove_number <= OPENING_MOVES and material >= 54:
        developed = min(_developed_minors(board, chess.WHITE), _developed_minors(board, chess.BLACK))
        both_castled = all(not board.has_castling_rights(c) and _king_left_home(board, c)
                           for c in chess.COLORS)
        if developed < 4 and not both_castled:
            return Phase.OPENING
        if board.fullmove_number <= 6:
            return Phase.OPENING
    return Phase.MIDDLEGAME


def _king_left_home(board: chess.Board, color: chess.Color) -> bool:
    king = board.king(color)
    return king is not None and king != (chess.E1 if color == chess.WHITE else chess.E8)


# ------------------------------------------------------- rating estimate
# Rough accuracy -> rating curve for club-level play vs. engine-graded moves.
# It is a heuristic, not a measured calibration — the UI labels it "estimate".
_CURVE = [(40, 400), (55, 800), (65, 1100), (75, 1450), (82, 1750),
          (87, 2000), (91, 2250), (94, 2500), (97, 2800), (99, 3000)]
RESULT_SWING = 300           # performance vs. the bot: win = bot+300, loss = bot-300


def elo_from_accuracy(accuracy: float) -> int:
    xs = [a for a, _ in _CURVE]
    if accuracy <= xs[0]:
        return _CURVE[0][1]
    if accuracy >= xs[-1]:
        return _CURVE[-1][1]
    i = bisect.bisect_right(xs, accuracy)
    (a0, e0), (a1, e1) = _CURVE[i - 1], _CURVE[i]
    return round(e0 + (e1 - e0) * (accuracy - a0) / (a1 - a0))


def accuracy_for_elo(elo: int) -> float:
    """Inverse of elo_from_accuracy: accuracy that 'looks like' a given rating."""
    es = [e for _, e in _CURVE]
    if elo <= es[0]:
        return float(_CURVE[0][0])
    if elo >= es[-1]:
        return float(_CURVE[-1][0])
    i = bisect.bisect_right(es, elo)
    (a0, e0), (a1, e1) = _CURVE[i - 1], _CURVE[i]
    return round(a0 + (a1 - a0) * (elo - e0) / (e1 - e0), 1)


def _round25(x: float) -> int:
    return int(round(x / 25.0) * 25)


@dataclass(frozen=True)
class EloEstimate:
    value: int
    confidence: str            # "low" | "medium" | "high"
    from_accuracy: int
    from_result: int | None

    def text(self) -> str:
        return f"≈{self.value}"


def estimate_elo(accuracy: float | None, moves: int, bot_elo: int,
                 score: float | None) -> EloEstimate | None:
    """Blend the accuracy curve (75%) with result-vs-bot performance (25%, only
    once the game is decided). `score` is 1 / 0.5 / 0 from the player's side."""
    if accuracy is None or moves == 0:
        return None
    acc_elo = elo_from_accuracy(accuracy)
    perf = None if score is None else round(bot_elo + RESULT_SWING * (2 * score - 1))
    value = acc_elo if perf is None else 0.75 * acc_elo + 0.25 * perf
    confidence = "low" if moves < 10 else "medium" if moves < 25 else "high"
    return EloEstimate(max(400, min(3000, _round25(value))), confidence, acc_elo, perf)


# --------------------------------------------------------------- report
def game_accuracy(accuracies: list[float]) -> float | None:
    """Mean of the arithmetic and harmonic means (the harmonic part makes a few
    blunders weigh in, as in Lichess' game accuracy)."""
    if not accuracies:
        return None
    arith = sum(accuracies) / len(accuracies)
    harmonic = len(accuracies) / sum(1.0 / max(1.0, a) for a in accuracies)
    return round((arith + harmonic) / 2, 1)


@dataclass(frozen=True)
class PhaseStats:
    phase: Phase
    moves: int
    graded: int
    accuracy: float | None
    acpl: float | None
    think_ms: int
    time_share: float          # 0..1 of the player's total thinking time
    avg_think_ms: int
    efficiency: float | None


@dataclass(frozen=True)
class KeyMoment:
    ply: int
    move_number: str           # "14." / "14…"
    san: str
    quality: Quality
    win_loss: float
    best_san: str


@dataclass(frozen=True)
class GameReport:
    player_color: chess.Color
    moves: int                 # player's moves this session
    graded: int
    accuracy: float | None
    target_accuracy: int
    acpl: float | None
    elo: EloEstimate | None
    target_elo: int
    bot_elo: int
    efficiency: float | None
    quality_counts: dict[Quality, int]
    phases: list[PhaseStats]
    key_moments: list[KeyMoment]
    total_think_ms: int
    result: GameResult | None
    score: float | None
    pacing_counts: dict[str, int] = field(default_factory=dict)
    opponent_accuracy: float | None = None
    review_progress: tuple[int, int] | None = None     # post-game deep review (done, total)

    @property
    def complete(self) -> bool:
        return self.graded >= self.moves

    @property
    def reviewing(self) -> bool:
        return self.review_progress is not None and self.review_progress[0] < self.review_progress[1]

    @property
    def accuracy_delta(self) -> float | None:
        return None if self.accuracy is None else round(self.accuracy - self.target_accuracy, 1)

    @property
    def accuracy_for_target_elo(self) -> float:
        return accuracy_for_elo(self.target_elo)

    def outcome_text(self) -> str:
        if self.result is None:
            return "In progress"
        if self.score == 1:
            return "Win"
        if self.score == 0:
            return "Loss"
        return "Draw"

    def to_dict(self) -> dict:
        """JSON-friendly representation (enums -> values)."""
        return {
            "player_color": "white" if self.player_color == chess.WHITE else "black",
            "moves": self.moves, "graded": self.graded,
            "accuracy": self.accuracy, "target_accuracy": self.target_accuracy,
            "accuracy_delta": self.accuracy_delta, "acpl": self.acpl,
            "opponent_accuracy": self.opponent_accuracy,
            "projected_elo_estimate": self.elo.value if self.elo else None,
            "elo_confidence": self.elo.confidence if self.elo else None,
            "target_elo": self.target_elo, "bot_elo": self.bot_elo,
            "time_management_efficiency": self.efficiency,
            "total_think_seconds": round(self.total_think_ms / 1000, 1),
            "quality_counts": {q.value: n for q, n in self.quality_counts.items()},
            "pacing_counts": dict(self.pacing_counts),
            "phases": [{**{k: v for k, v in asdict(p).items() if k != "phase"},
                        "phase": p.phase.value, "time_share": round(p.time_share, 3)}
                       for p in self.phases],
            "key_moments": [{**asdict(m), "quality": m.quality.value} for m in self.key_moments],
            "result": self.result.result if self.result else "*",
            "result_reason": self.result.reason if self.result else None,
            "outcome": self.outcome_text(),
        }


def _player_score(result: GameResult | None, color: chess.Color) -> float | None:
    if result is None:
        return None
    if result.winner is None:
        return 0.5
    return 1.0 if result.winner == color else 0.0


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def build_report(records: list[MoveRecord], prefix_plies: int, player_color: chess.Color,
                 judgements: dict[int, MoveJudgement], pacing: dict[int, PacingVerdict],
                 timings: dict[int, MoveTiming], target_accuracy: int, target_elo: int,
                 bot_elo: int, result: GameResult | None) -> GameReport:
    mine = [r for r in records[prefix_plies:] if r.color == player_color]
    graded = [judgements[r.ply] for r in mine if r.ply in judgements]
    accuracy = game_accuracy([j.accuracy for j in graded])
    acpl = _mean([j.cp_loss for j in graded])

    counts = {q: 0 for q in Quality}
    for j in graded:
        counts[j.quality] += 1

    verdicts = [pacing[r.ply] for r in mine if r.ply in pacing]
    pacing_counts = {"well paced": 0, "impulsive": 0, "overthought": 0}
    for v in verdicts:
        pacing_counts[v.kind] = pacing_counts.get(v.kind, 0) + 1

    think = {r.ply: timings[r.ply].think_ms for r in mine if r.ply in timings}
    total_think = sum(think.values())

    by_phase: dict[Phase, list[MoveRecord]] = {p: [] for p in Phase}
    for r in mine:
        by_phase[phase_of(chess.Board(r.fen_before))].append(r)
    phases = []
    for phase, rs in by_phase.items():
        js = [judgements[r.ply] for r in rs if r.ply in judgements]
        t = sum(think.get(r.ply, 0) for r in rs)
        timed = [r for r in rs if r.ply in think]
        phases.append(PhaseStats(
            phase=phase, moves=len(rs), graded=len(js),
            accuracy=game_accuracy([j.accuracy for j in js]),
            acpl=_mean([j.cp_loss for j in js]),
            think_ms=t, time_share=(t / total_think) if total_think else 0.0,
            avg_think_ms=round(t / len(timed)) if timed else 0,
            efficiency=efficiency_score([pacing[r.ply] for r in rs if r.ply in pacing]),
        ))

    bad = sorted((j for j in graded if j.quality in (Quality.BLUNDER, Quality.MISTAKE,
                                                       Quality.INACCURACY)),
                 key=lambda j: -j.win_loss)[:3]
    moments = [KeyMoment(j.ply, _move_number(j.ply, j.color, records), j.san,
                         j.quality, round(j.win_loss, 1), j.best_san)
               for j in sorted(bad, key=lambda j: j.ply)]

    score = _player_score(result, player_color)
    theirs = [judgements[r.ply] for r in records[prefix_plies:]
              if r.color != player_color and r.ply in judgements]
    return GameReport(
        opponent_accuracy=game_accuracy([j.accuracy for j in theirs]),
        player_color=player_color, moves=len(mine), graded=len(graded),
        accuracy=accuracy, target_accuracy=target_accuracy, acpl=acpl,
        elo=estimate_elo(accuracy, len(graded), bot_elo, score),
        target_elo=target_elo, bot_elo=bot_elo,
        efficiency=efficiency_score(verdicts), quality_counts=counts, phases=phases,
        key_moments=moments, total_think_ms=total_think, result=result, score=score,
        pacing_counts=pacing_counts,
    )


def _move_number(ply: int, color: chess.Color, records: list[MoveRecord]) -> str:
    for r in records:
        if r.ply == ply:
            n = chess.Board(r.fen_before).fullmove_number
            return f"{n}." if color == chess.WHITE else f"{n}…"
    return ""


def takeaways(report: GameReport) -> list[str]:
    """A few plain-language observations for the report dialog."""
    notes: list[str] = []
    if report.accuracy is not None:
        d = report.accuracy_delta or 0.0
        if d >= 0:
            notes.append(f"You beat your {report.target_accuracy}% accuracy target by {d:.1f} points.")
        else:
            notes.append(f"You were {-d:.1f} points short of your {report.target_accuracy}% "
                         "accuracy target.")
    played = [p for p in report.phases if p.graded >= 2 and p.accuracy is not None]
    if len(played) >= 2:
        worst = min(played, key=lambda p: p.accuracy)
        best = max(played, key=lambda p: p.accuracy)
        if best.accuracy - worst.accuracy >= 8:
            notes.append(f"Your {worst.phase.value.lower()} ({worst.accuracy:.0f}%) was weaker than "
                         f"your {best.phase.value.lower()} ({best.accuracy:.0f}%).")
    if report.total_think_ms > 0:
        heavy = max(report.phases, key=lambda p: p.time_share)
        if heavy.moves and heavy.time_share >= 0.55 and heavy.time_share > heavy.moves / max(1, report.moves) + 0.15:
            notes.append(f"{heavy.time_share * 100:.0f}% of your thinking time went into the "
                         f"{heavy.phase.value.lower()} ({heavy.moves} of {report.moves} moves).")
    rushed = report.pacing_counts.get("impulsive", 0)
    if rushed:
        notes.append(f"{rushed} move{'s' if rushed != 1 else ''} played too fast for the position — "
                     "slow down when the complexity badge turns red.")
    slow = report.pacing_counts.get("overthought", 0)
    if slow >= 2:
        notes.append(f"{slow} routine moves took much longer than needed — bank that time.")
    blunders = report.quality_counts.get(Quality.BLUNDER, 0)
    if blunders:
        notes.append(f"{blunders} blunder{'s' if blunders != 1 else ''}: check what your opponent "
                     "threatens before each move.")
    if not notes:
        notes.append("Play a few moves to build up a report.")
    return notes
