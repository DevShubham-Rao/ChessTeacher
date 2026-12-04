"""Clocks, think-time tracking, flagging and the pacing panel inside GameScreen."""
import chess
import pytest

from core.session import SessionLaunch
from core.settings import SessionConfig, TimeControl
from test_classify import make_result
from test_clock import FakeTime


@pytest.fixture
def screen(qapp):
    from ui.game_screen import GameScreen

    s = GameScreen()
    s.resize(1200, 860)
    s.show()
    yield s
    s.close()


def begin(screen, tc=TimeControl(3, 2), color=chess.WHITE):
    screen.begin(SessionLaunch(SessionConfig(time_control=tc), color, chess.Board()))
    ft = FakeTime()
    screen.clock._now = ft
    screen.clock._started = ft()
    return ft


def test_timed_game_shows_running_clock_and_records_think_time(screen):
    ft = begin(screen)
    assert screen.bottom_bar.clock.isVisible() and screen.bottom_bar.clock.text() == "3:00"
    assert screen.bottom_bar.clock.objectName() == "clockRunning"
    ft.advance(4.2)
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    timing = screen.timings[1]
    assert timing.think_ms == 4_200
    assert timing.remaining_before_ms == 180_000 and timing.remaining_after_ms == 177_800
    assert screen.bottom_bar.clock.text() == "2:57"          # 180 - 4.2 + 2 inc
    assert screen.top_bar.clock.objectName() == "clockRunning"


def test_untimed_game_hides_clocks_but_tracks_time(screen):
    ft = begin(screen, TimeControl(0, 0, untimed=True))
    assert not screen.bottom_bar.clock.isVisible()
    ft.advance(7)
    screen.board.move_requested.emit(chess.Move.from_uci("d2d4"))
    assert screen.timings[1].think_ms == 7_000 and screen.timings[1].remaining_before_ms is None


def test_takeback_restores_clock(screen):
    ft = begin(screen)
    ft.advance(10)
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    ft.advance(3)
    screen.board.move_requested.emit(chess.Move.from_uci("e7e5"))
    screen.takeback()                      # free play: undoes one ply
    assert screen.state.ply_count == 1 and 2 not in screen.timings
    assert screen.clock.remaining_ms(chess.BLACK) == 180_000


def test_flag_ends_game(screen):
    ft = begin(screen, TimeControl(1, 0))
    ft.advance(61)
    screen._on_tick()
    assert screen.state.is_over and "wins on time" in screen.status.text()
    assert screen.board._interactive == set()


def test_pacing_panel_shows_complexity_and_live_cue(screen):
    ft = begin(screen, TimeControl(5, 0))
    board = chess.Board()
    result = make_result(board, [("e2e4", 55), ("d2d4", 54.8), ("g1f3", 54.6),
                                 ("c2c4", 54.5), ("e2e3", 54), ("b1c3", 53.5)])
    screen.analysis_lookup = lambda b: result if b.fen() == board.fen() else None
    screen.refresh()
    assert screen.pacing.level.text().startswith("Low")
    assert "Routine move" in screen.pacing.cue.text()
    ft.advance(12)                         # far beyond the routine budget
    screen._on_tick()
    assert "don't burn the clock" in screen.pacing.cue.text()
    assert screen.pacing.timer.text().startswith("12.0s")


def test_pacing_disabled_hides_panel(qapp):
    from ui.game_screen import GameScreen

    s = GameScreen()
    s.begin(SessionLaunch(SessionConfig(pacing_cues_enabled=False), chess.WHITE, chess.Board()))
    assert not s.pacing.isVisibleTo(s)
