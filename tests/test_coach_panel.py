"""Coach panel rendering with synthetic analysis (no engine)."""
import chess
import pytest

from core.session import SessionLaunch
from core.settings import SessionConfig
from test_classify import make_result


@pytest.fixture
def screen(qapp):
    from ui.game_screen import GameScreen

    s = GameScreen()
    s.resize(1200, 820)
    s.show()
    s.begin(SessionLaunch(SessionConfig(target_accuracy=80), chess.WHITE, chess.Board()))
    s.bot_color = chess.BLACK
    yield s
    s.close()


def test_four_tiers_with_target_marker_and_hover_arrow(screen):
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 53.5), ("g1f3", 51.5), ("c2c3", 47.5)])
    screen.analysis_lookup = lambda b: result if b.fen() == board.fen() else None
    screen.refresh()
    rows = screen.coach.rows
    assert [r.candidate.badge for r in rows] == ["Best", "Good", "OK", "Inaccuracy"]
    assert [r.objectName() for r in rows].count("candidateTarget") == 1
    assert rows[2].objectName() == "candidateTarget"         # 80% target -> OK tier

    screen.coach.candidate_hovered.emit(rows[3].candidate)
    assert len(screen.board._arrows) == 1
    assert screen.board._arrows[0].to_square == chess.C3
    screen.coach.candidate_hovered.emit(None)
    assert screen.board._arrows == []


def test_partial_results_keep_existing_candidates(screen):
    board = chess.Board()
    final = make_result(board, [("e2e4", 55), ("d2d4", 53)])
    screen.analysis_lookup = lambda b: final
    screen.refresh()
    assert len(screen.coach.rows) == 2
    from dataclasses import replace
    screen.show_analysis(replace(final, final=False))
    assert len(screen.coach.rows) == 2


def test_waiting_message_on_bot_turn(screen):
    screen.analysis_lookup = lambda b: None
    screen.state.push_san("e4")
    screen.refresh()
    assert screen.coach.rows == []
    assert "your turn" in screen.coach.message.text()


def test_coaching_disabled_hides_panel(qapp):
    from ui.game_screen import GameScreen

    s = GameScreen()
    s.begin(SessionLaunch(SessionConfig(coaching_enabled=False), chess.WHITE, chess.Board()))
    assert not s.coach.isVisibleTo(s)
