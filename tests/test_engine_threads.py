"""Engine workers against the fake UCI engine (real processes, real threads)."""
from pathlib import Path
import subprocess
import sys
import chess
import pytest

from conftest import wait_until
from core.settings import TimeControl
from engine.threads import AnalysisJob, AnalysisThread, BotJob, BotThread


@pytest.fixture
def analyzer(qapp, fake_engine):
    t = AnalysisThread(fake_engine, threads=1, hash_mb=16)
    t.results, t.errors = [], []
    t.finished_analysis.connect(t.results.append)
    t.failed.connect(t.errors.append)
    t.start()
    yield t
    t.shutdown()


def test_analysis_returns_multipv_lines(analyzer):
    analyzer.submit(AnalysisJob(1, chess.Board(), multipv=4, depth=3, seconds=2))
    assert wait_until(lambda: analyzer.results), analyzer.errors
    result = analyzer.results[0]
    assert result.final and result.request_id == 1
    assert len(result.lines) == 4
    assert all(line.move in chess.Board().legal_moves for line in result.lines)


def test_analysis_finds_free_queen(analyzer):
    board = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1")
    analyzer.submit(AnalysisJob(7, board, multipv=3, depth=3, seconds=2))
    assert wait_until(lambda: analyzer.results)
    assert analyzer.results[0].best.san == "Rxd5"


def test_wide_analysis_scores_extra_moves(analyzer):
    analyzer.submit(AnalysisJob(3, chess.Board(), multipv=4, depth=3, seconds=2,
                                wide=True, wide_limit=12))
    assert wait_until(lambda: analyzer.results)
    lines = analyzer.results[0].lines
    assert len(lines) == 16                              # 4 main + 12 extra
    assert len({line.move for line in lines}) == 16      # no duplicates
    main_floor = min(line.cp for line in lines if line.rank <= 4)
    assert all(line.cp < main_floor for line in lines if line.rank > 4)


def test_latest_job_wins(analyzer):
    for i in range(1, 6):
        analyzer.submit(AnalysisJob(i, chess.Board(), multipv=2, depth=3, seconds=2))
    assert wait_until(lambda: any(r.request_id == 5 for r in analyzer.results))
    assert len(analyzer.results) <= 2      # intermediate jobs were superseded


def _bot(fake_engine, elo):
    t = BotThread(fake_engine, elo, TimeControl(1, 0), seed=3)
    t.moves, t.descriptions = [], []
    t.move_ready.connect(lambda rid, mv: t.moves.append((rid, mv)))
    t.ready.connect(t.descriptions.append)
    t.start()
    return t


@pytest.mark.parametrize("elo", [800, 1800])
def test_bot_plays_legal_moves_in_both_modes(qapp, fake_engine, elo):
    bot = _bot(fake_engine, elo)
    try:
        board = chess.Board()
        bot.submit(BotJob(42, board))
        assert wait_until(lambda: bot.moves)
        rid, move = bot.moves[0]
        assert rid == 42 and move in board.legal_moves
        assert wait_until(lambda: bot.descriptions)
        expected = "UCI_Elo 1800" if elo >= 1320 else "emulation"
        assert expected in bot.descriptions[0]
    finally:
        bot.shutdown()


def test_bad_engine_path_reports_failure(qapp, tmp_path):
    t = AnalysisThread(str(tmp_path / "missing.exe"))
    errors = []
    t.failed.connect(errors.append)
    t.start()
    assert wait_until(lambda: errors)
    t.shutdown()
    assert "Could not start engine" in errors[0]


@pytest.mark.parametrize("then", ["time.sleep(1.5)", "pass"])
def test_a_thread_that_outlives_shutdown_does_not_crash_the_app(then):
    """Qt aborts the process when a running QThread is deleted (an engine slow to start)."""
    code = f"""
import gc, time
from PySide6.QtCore import QCoreApplication
from engine.threads import EngineThread
app = QCoreApplication([])
class Slow(EngineThread):
    def run(self): time.sleep(1)
t = Slow("x"); t.start(); time.sleep(.2); t.shutdown(20)
del t; gc.collect()
{then}
"""
    root = Path(__file__).resolve().parent.parent
    assert subprocess.run([sys.executable, "-c", code], cwd=root, timeout=30).returncode == 0
