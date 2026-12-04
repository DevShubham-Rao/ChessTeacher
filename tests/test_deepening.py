"""Continuous deepening, re-grading from deeper analysis, post-game review, accuracy badges."""
import dataclasses

import chess
import pytest

from analytics.classify import Quality
from conftest import wait_until
from core.history import HistoryStore
from core.session import SessionLaunch
from core.settings import EngineSettings, SessionConfig
from engine.threads import AnalysisJob, AnalysisThread
from engine.types import position_key
from test_classify import make_result


# ------------------------------------------------------------------ thread
def test_deepen_job_emits_each_new_depth_and_keeps_wide_moves(qapp, fake_engine):
    t = AnalysisThread(fake_engine, threads=1, hash_mb=16)
    results, done = [], []
    t.finished_analysis.connect(results.append)
    t.job_done.connect(done.append)
    t.start()
    try:
        board = chess.Board()
        quick = AnalysisJob(1, board, multipv=3, depth=3, seconds=2, wide=True)
        t.submit(quick)
        assert wait_until(lambda: done == [1])
        base = results[-1]
        assert base.depth == 3 and len(base.lines) == 20          # wide pass: every move
        results.clear()
        t.submit(AnalysisJob(2, board, multipv=3, depth=8, seconds=10, deepen=True,
                             base_lines=base.lines))
        assert wait_until(lambda: done == [1, 2])
        depths = [r.depth for r in results]      # the fake prints instantly, so some coalesce
        assert depths and depths == sorted(set(depths)) and depths[0] > 3 and depths[-1] == 8
        assert all(r.final for r in results)
        deepest = results[-1]
        assert len(deepest.lines) == 20                           # lower tiers survive
        floor = min(line.cp for line in deepest.lines[:3])
        assert all(line.cp < floor for line in deepest.lines[3:])
    finally:
        t.shutdown()


# -------------------------------------------------------------- controller
@pytest.fixture
def session(qapp, fake_engine, tmp_path):
    from ui.game_screen import GameScreen
    from ui.session_controller import SessionController

    cfg = SessionConfig(bot_elo=1500, target_accuracy=80,
                        engine=EngineSettings(multipv=4, analysis_depth=3, analysis_time_ms=1000))
    screen = GameScreen()
    screen.resize(1100, 720)
    screen.show()
    launch = SessionLaunch(cfg, chess.WHITE, chess.Board())
    screen.begin(launch)
    SessionController.MIN_BOT_DELAY = 0.05
    ctrl = SessionController(launch, screen, command=fake_engine, bot_seed=1,
                             history=HistoryStore(tmp_path / "h.jsonl"))
    yield screen, ctrl
    ctrl.shutdown()
    screen.close()


def test_live_position_keeps_deepening(session):
    screen, ctrl = session
    start = position_key(chess.Board())
    assert wait_until(lambda: start in ctrl._deepened)
    assert ctrl.cache[start].depth == 8                    # fake engine caps at 8
    assert "depth 8" in screen.analysis_label.text()
    assert len(ctrl.cache[start].lines) == 20              # wide moves kept for the tiers


def test_label_marks_ongoing_search(session):
    screen, ctrl = session
    assert wait_until(lambda: position_key(chess.Board()) in ctrl.cache)
    screen.set_deepening(position_key(chess.Board()))
    assert "searching deeper" in screen.analysis_label.text()
    screen.set_deepening(None)
    assert "searching deeper" not in screen.analysis_label.text()


def test_deeper_analysis_regrades_moves(session):
    screen, ctrl = session
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: 1 in ctrl.judgements and screen.state.ply_count == 2)
    first = ctrl.judgements[1]
    # A deeper search now says e4 is a clear mistake compared with d4.
    board = chess.Board()
    deeper = make_result(board, [("d2d4", 60), ("g1f3", 59), ("e2e4", 45)])
    deeper = dataclasses.replace(deeper, request_id=999, depth=40)
    ctrl._on_analysis(deeper)
    regraded = ctrl.judgements[1]
    assert regraded != first and regraded.quality is Quality.MISTAKE
    assert regraded.best_san == "d4"
    assert ctrl.report().accuracy < 100
    # a shallower result never replaces the deeper one
    ctrl._on_analysis(dataclasses.replace(make_result(board, [("e2e4", 55)]), request_id=1000,
                                          depth=5))
    assert ctrl.cache[position_key(board)].depth == 40


def test_game_review_runs_after_game_ends(session, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    screen, ctrl = session
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: screen.state.ply_count == 2)
    screen.board.move_requested.emit(chess.Move.from_uci("d2d4"))
    assert wait_until(lambda: screen.state.ply_count == 4)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    screen._resign()
    assert wait_until(lambda: ctrl.review_progress() == (4, 4))
    report = ctrl.report()
    assert not report.reviewing and report.review_progress == (4, 4)
    assert "deep review done" in screen.dashboard.graded_note.text()
    assert ctrl._inflight is None                          # nothing left to analyse


def test_accuracy_badges_on_player_bars(session):
    screen, ctrl = session
    bottom, top = screen.bottom_bar, screen.top_bar        # you (White) at the bottom
    assert wait_until(lambda: bottom.accuracy.isVisible())
    assert bottom.accuracy.text() == "Accuracy —"
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: bottom.accuracy.text().startswith("Accuracy ")
                      and bottom.accuracy.text().endswith("%"))
    acc = ctrl.report().accuracy
    assert bottom.accuracy.text() == f"Accuracy {acc:.1f}%"
    assert "target 80%" in bottom.accuracy.toolTip()
    assert wait_until(lambda: top.accuracy.isVisible())    # bot's accuracy once its move is graded
    assert top.accuracy.text().endswith("%")
    assert screen.tabs.tabText(1) == f"Stats · {acc:.0f}%"
    screen.flip()                                          # badges follow the colours
    assert screen.top_bar.accuracy.text() == f"Accuracy {acc:.1f}%"
