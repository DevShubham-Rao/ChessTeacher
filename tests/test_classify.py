import math

import chess
import pytest

from analytics.accuracy import move_accuracy, target_win_loss
from analytics.classify import (
    Quality,
    Tier,
    build_candidates,
    is_sacrifice,
    judge_move,
    quality_from_loss,
    tier_for_target,
)
from analytics.winprob import win_percent
from engine.types import AnalysisResult, Line


def cp_for_win(win: float) -> int:
    """Inverse of win_percent, to build lines with exact win% values."""
    p = win / 100
    return round(-math.log(1 / p - 1) / 0.00368208) if 0 < p < 1 else 0


def make_result(board: chess.Board, moves_and_wins: list[tuple[str, float]]) -> AnalysisResult:
    lines = []
    for rank, (uci, win) in enumerate(moves_and_wins, start=1):
        move = chess.Move.from_uci(uci)
        lines.append(Line(rank, move, board.san(move), cp_for_win(win), None, (move,),
                          board.san(move), 16))
    return AnalysisResult(1, board.fen(), board.turn, tuple(lines), 16, True)


def test_accuracy_formula_and_inverse():
    assert move_accuracy(0) == pytest.approx(100, abs=0.01)
    assert move_accuracy(100) == 0
    assert target_win_loss(80) == pytest.approx(4.95, abs=0.05)
    for acc in (60, 75, 90, 97):
        assert move_accuracy(target_win_loss(acc)) == pytest.approx(acc, abs=0.01)


@pytest.mark.parametrize("loss, expected", [
    (0.0, Quality.BEST), (1.5, Quality.EXCELLENT), (4.0, Quality.GOOD),
    (8.0, Quality.INACCURACY), (15.0, Quality.MISTAKE), (35.0, Quality.BLUNDER),
])
def test_quality_thresholds(loss, expected):
    assert quality_from_loss(loss, is_best=False) is expected


def test_tier_for_target():
    assert tier_for_target(99) is Tier.BEST
    assert tier_for_target(97) is Tier.GOOD
    assert tier_for_target(92) is Tier.GOOD
    assert tier_for_target(80) is Tier.OK
    assert tier_for_target(60) is Tier.INACCURACY


def test_candidates_one_per_tier_and_target():
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 53.5), ("g1f3", 51.5),
                                 ("c2c3", 47.5), ("a2a3", 46), ("g2g4", 42), ("f2f3", 30)])
    cands = build_candidates(board, result, target_accuracy=80)
    assert [c.tier for c in cands] == [Tier.BEST, Tier.GOOD, Tier.OK, Tier.INACCURACY]
    assert [c.line.san for c in cands] == ["e4", "d4", "Nf3", "c3"]
    assert [c.tier for c in cands if c.is_target] == [Tier.OK]
    assert all(c.explanation for c in cands)


def test_tier_matches_grade_when_played():
    """A move offered in a tier must receive the matching grade once played."""
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 53.5), ("g1f3", 51.5), ("c2c3", 47.5)])
    expected = {Tier.BEST: Quality.BEST, Tier.GOOD: Quality.EXCELLENT,
                Tier.OK: Quality.GOOD, Tier.INACCURACY: Quality.INACCURACY}
    for cand in build_candidates(board, result, 80):
        verdict = judge_move(1, board, cand.line.move, result, None)
        assert verdict.quality is expected[cand.tier]


def test_missing_target_tier_falls_back_to_nearest_stronger():
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 54), ("f2f3", 30)])
    cands = build_candidates(board, result, target_accuracy=80)   # wants OK; none exists
    assert [c.tier for c in cands] == [Tier.BEST, Tier.GOOD]
    assert [c.tier for c in cands if c.is_target] == [Tier.GOOD]


def test_judge_uses_own_line_and_grades():
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 54), ("a2a3", 47), ("g2g4", 30)])
    best = judge_move(1, board, chess.Move.from_uci("e2e4"), result, None)
    assert best.quality is Quality.BEST and best.accuracy > 99
    weak = judge_move(1, board, chess.Move.from_uci("g2g4"), result, None)
    assert weak.quality is Quality.BLUNDER and weak.best_san == "e4"
    assert weak.cp_loss > 0 and weak.win_loss == pytest.approx(25, abs=0.5)


def test_judge_falls_back_to_post_move_eval():
    board = chess.Board()
    before = make_result(board, [("e2e4", 55)])
    after_board = board.copy()
    after_board.push_san("h4")
    after = make_result(after_board, [("e7e5", 60)])   # Black now 60% -> White 40%
    verdict = judge_move(1, board, chess.Move.from_uci("h2h4"), before, after)
    assert verdict.win_after == pytest.approx(40, abs=0.5)
    assert verdict.quality is Quality.MISTAKE
    assert judge_move(1, board, chess.Move.from_uci("h2h4"), before, None) is None


def test_judge_checkmate_is_best():
    board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    result = make_result(board, [("a1a8", 99)])
    assert judge_move(1, board, chess.Move.from_uci("a1a8"), result, None).quality is Quality.BEST


def test_sacrifice_detection():
    # Knight jumps to a square covered only by an enemy pawn -> sacrifice.
    assert is_sacrifice(chess.Board("4k3/8/4p3/8/4N3/8/8/4K3 w - - 0 1"),
                        chess.Move.from_uci("e4d5"))
    assert not is_sacrifice(chess.Board(), chess.Move.from_uci("g1f3"))
    # Capturing an undefended queen is not a sacrifice.
    assert not is_sacrifice(chess.Board("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1"),
                            chess.Move.from_uci("d1d5"))


def test_win_percent_helper_consistency():
    assert win_percent(cp_for_win(73.0)) == pytest.approx(73.0, abs=0.1)
