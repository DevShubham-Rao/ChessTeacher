import random

import chess
import pytest

from analytics.winprob import win_percent, win_percent_from
from core.settings import TimeControl
from engine.strength import bot_strength, think_time
from engine.types import AnalysisResult, Line, lines_from_infos, position_key


def test_native_strength_above_floor():
    s = bot_strength(1600, TimeControl(10, 5))
    assert s.native and s.options == {"UCI_LimitStrength": True, "UCI_Elo": 1600}
    assert "UCI_Elo 1600" in s.describe()


def test_weak_mode_scales_with_elo():
    low, high = bot_strength(600, TimeControl(5, 0)), bot_strength(1300, TimeControl(5, 0))
    assert not low.native and not high.native
    assert low.depth < high.depth
    assert low.blunder_rate > high.blunder_rate
    assert low.temperature_cp > high.temperature_cp


def test_engine_specific_floor_respected():
    assert not bot_strength(1340, TimeControl(5, 0), elo_floor=1350).native
    assert bot_strength(3500, TimeControl(5, 0)).options["UCI_Elo"] == 3190


def test_think_time_bounds():
    assert think_time(TimeControl(1, 0)) == pytest.approx(0.5)     # bullet: 40 moves = 20 s
    assert think_time(TimeControl(0.5, 0)) == 0.25
    assert think_time(TimeControl(0, 0, untimed=True)) == 0.8
    assert think_time(TimeControl(180, 60)) == 2.0


def test_choose_prefers_better_moves_but_varies():
    s = bot_strength(1000, TimeControl(5, 0))
    e4, d4, a3 = (chess.Move.from_uci(u) for u in ("e2e4", "d2d4", "a2a3"))
    lines = [(e4, 40), (d4, 30), (a3, -300)]
    rng = random.Random(7)
    picks = [s.choose(lines, [e4, d4, a3], rng) for _ in range(400)]
    assert picks.count(e4) > picks.count(a3)
    assert len(set(picks)) >= 2            # not deterministic: it's a sparring bot


def test_lines_and_eval_text():
    board = chess.Board()
    e4 = chess.Move.from_uci("e2e4")
    infos = [{"multipv": 1, "depth": 12, "pv": [e4],
              "score": chess.engine.PovScore(chess.engine.Cp(35), chess.WHITE)}]
    lines = lines_from_infos(board, infos)
    assert lines[0].san == "e4" and lines[0].cp == 35
    result = AnalysisResult(1, board.fen(), board.turn, lines, 12, True)
    assert result.eval_text() == "+0.35"
    assert result.key == position_key(board)


def test_eval_text_black_to_move_and_mate():
    board = chess.Board("4k3/8/8/8/8/8/8/R3K3 b - - 0 1")
    line = Line(1, chess.Move.from_uci("e8d8"), "Kd8", -500, None, (), "", 10)
    assert AnalysisResult(1, board.fen(), chess.BLACK, (line,), 10, True).eval_text() == "+5.00"
    mate_line = Line(1, chess.Move.from_uci("e8d8"), "Kd8", -9998, -2, (), "", 10)
    assert AnalysisResult(1, board.fen(), chess.BLACK, (mate_line,), 10, True).eval_text() == "#2"


def test_win_percent():
    assert win_percent(0) == 50
    assert 70 < win_percent(300) < 80
    assert win_percent_from(None, 3) == 100 and win_percent_from(None, -1) == 0
