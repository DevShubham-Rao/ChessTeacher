import chess
import pytest

from analytics.complexity import Level, assess
from analytics.pacing import (
    CueKind,
    base_cue,
    efficiency_score,
    judge_pacing,
    live_cue,
    move_budget_ms,
)
from core.settings import TimeControl
from test_classify import make_result

TC = TimeControl(5, 0)


def test_forced_single_legal_move():
    board = chess.Board("7k/8/8/8/8/8/6q1/7K w - - 0 1")    # Qg2+: only Kxg2
    assert board.legal_moves.count() == 1
    result = make_result(board, [("h1g2", 90)])
    c = assess(board, result, multipv=6)
    assert c.forced and c.level is Level.LOW and base_cue(c).kind is CueKind.FORCED


def test_quiet_position_with_many_good_moves_is_low():
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 54.8), ("g1f3", 54.6),
                                 ("c2c4", 54.5), ("e2e3", 54), ("b1c3", 53.5)])
    c = assess(board, result, multipv=6)
    assert c.level is Level.LOW and c.viable >= 4
    assert "Many good options" in c.reasons
    assert base_cue(c).text == "Routine move — play quickly"


def test_only_move_with_tension_is_high():
    # Black queen d5 and white bishop c4 both loose, many captures; only one move holds.
    board = chess.Board("r3k2r/ppp2ppp/2n5/3qp3/2B1n3/2N2Q2/PPPP1PPP/R1B2RK1 w kq - 0 9")
    moves = [m.uci() for m in list(board.legal_moves)[:4]]
    result = make_result(board, [(moves[0], 60), (moves[1], 30), (moves[2], 25), (moves[3], 20)])
    c = assess(board, result, multipv=6)
    assert c.level is Level.HIGH and c.viable == 1
    assert c.hanging >= 1
    assert base_cue(c).text == "Critical position — take your time"


def test_obvious_recapture_is_routine():
    board = chess.Board("4k3/8/8/8/3pB3/8/8/3RK3 w - - 0 1")   # Black just took on d4
    result = make_result(board, [("d1d4", 70), ("e4b7", 40), ("e1e2", 39)])
    c = assess(board, result, multipv=6, last_capture_square=chess.D4)
    assert c.recapture and c.score <= 20 and c.level is Level.LOW
    assert c.reasons[0] == "Straightforward recapture"


def test_budget_scales_with_complexity_and_clock():
    low = move_budget_ms(TC, 300_000, 0, Level.LOW)
    mid = move_budget_ms(TC, 300_000, 0, Level.MEDIUM)
    high = move_budget_ms(TC, 300_000, 0, Level.HIGH)
    assert low < mid < high
    assert mid == 300_000 // 40
    assert move_budget_ms(TC, 20_000, 30, Level.HIGH) <= 5_000          # <=25% of what's left
    assert move_budget_ms(TimeControl(0, 0, True), None, 0, Level.HIGH) == 45_000


def _cx(level, forced=False, recapture=False):
    from analytics.complexity import Complexity
    return Complexity(50, level, 2, 5.0, 0, 0, 0, forced, recapture, ("x",))


def test_live_cue_escalates():
    low = _cx(Level.LOW)
    assert live_cue(low, 1_000, 2_000, TC, 200_000).kind is CueKind.QUICK
    assert live_cue(low, 9_000, 2_000, TC, 200_000).text.startswith("Routine position")
    assert live_cue(_cx(Level.HIGH), 500, 9_000, TC, 8_000).kind is CueKind.WARNING  # time trouble


def test_judge_pacing_kinds():
    impulsive = judge_pacing(5, 1_200, 15_000, _cx(Level.HIGH), 12.0, TC, 200_000)
    assert impulsive.kind == "impulsive" and "cost you" in impulsive.text
    assert impulsive.efficiency < 30
    over = judge_pacing(7, 20_000, 2_500, _cx(Level.LOW), 0.0, TC, 150_000)
    assert over.kind == "overthought" and over.efficiency < 100
    fine = judge_pacing(9, 6_000, 7_500, _cx(Level.MEDIUM), 1.0, TC, 150_000)
    assert fine.kind == "well paced" and fine.efficiency == 100
    trouble = judge_pacing(11, 6_000, 7_500, _cx(Level.MEDIUM), 1.0, TC, 5_000)
    assert trouble.time_trouble and trouble.efficiency <= 60
    assert efficiency_score([impulsive, fine]) == pytest.approx((impulsive.efficiency + 100) / 2)
    assert efficiency_score([]) is None


def test_native_limit_uses_scaled_clocks():
    from engine.strength import bot_strength
    from engine.threads import BotJob, BotThread

    strength = bot_strength(1600, TC)
    timed = BotThread.native_limit(BotJob(1, chess.Board(), (200_000, 100_000, 2_000)), strength)
    assert timed.white_clock == pytest.approx(120.0) and timed.black_clock == pytest.approx(60.0)
    assert timed.white_inc == 2.0 and timed.time is None
    untimed = BotThread.native_limit(BotJob(1, chess.Board()), strength)
    assert untimed.time == strength.move_time and untimed.white_clock is None


def test_think_cap():
    from engine.threads import BotJob, BotThread

    opening = BotJob(1, chess.Board(), (300_000, 300_000, 0))
    assert BotThread.think_cap(opening) == 1.5                  # opening: brisk
    middlegame = chess.Board()
    middlegame.fullmove_number = 20
    assert BotThread.think_cap(BotJob(1, middlegame, (300_000, 300_000, 0))) == 7.5
    assert BotThread.think_cap(BotJob(1, middlegame, (300_000, 4_000, 0))) == 7.5   # own clock
    assert BotThread.think_cap(BotJob(1, chess.Board())) is None
