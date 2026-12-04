"""Integration tests against a real Stockfish binary. Skipped when none is found
(assets/engine/, STOCKFISH_PATH, or PATH)."""
import chess
import pytest

from conftest import wait_until
from core.paths import find_stockfish
from core.settings import TimeControl
from engine.probe import probe_engine
from engine.threads import AnalysisJob, AnalysisThread, BotJob, BotThread

STOCKFISH = find_stockfish()
pytestmark = pytest.mark.skipif(STOCKFISH is None, reason="Stockfish binary not found")


def test_probe_reports_limit_strength():
    info = probe_engine(STOCKFISH)
    assert "Stockfish" in info.name
    assert info.supports_limit_strength and info.uci_elo_min is not None


def test_real_multipv_analysis(qapp):
    t = AnalysisThread(str(STOCKFISH), threads=1, hash_mb=32)
    results = []
    t.finished_analysis.connect(results.append)
    t.start()
    try:
        t.submit(AnalysisJob(1, chess.Board(), multipv=4, depth=10, seconds=3))
        assert wait_until(lambda: results, timeout=20)
        assert len(results[0].lines) == 4 and results[0].depth >= 8
        assert abs(results[0].white_cp) < 100      # opening is roughly equal
    finally:
        t.shutdown()


@pytest.mark.parametrize("elo", [800, 1500])
def test_real_bot_moves(qapp, elo):
    bot = BotThread(str(STOCKFISH), elo, TimeControl(1, 0), seed=1)
    moves = []
    bot.move_ready.connect(lambda rid, mv: moves.append(mv))
    bot.start()
    try:
        board = chess.Board()
        bot.submit(BotJob(1, board))
        assert wait_until(lambda: moves, timeout=20)
        assert moves[0] in board.legal_moves
    finally:
        bot.shutdown()
