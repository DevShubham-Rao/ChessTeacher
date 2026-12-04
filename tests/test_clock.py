import chess
import pytest

from core.clock import ChessClock, format_clock
from core.game import GameState
from core.positions import parse_fen
from core.settings import TimeControl


class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


@pytest.fixture
def ft():
    return FakeTime()


def test_press_deducts_think_time_and_adds_increment(ft):
    clock = ChessClock(TimeControl(3, 2), chess.WHITE, now=ft)
    clock.start()
    ft.advance(5)
    assert clock.remaining_ms(chess.WHITE) == 175_000
    assert clock.press() == 5_000
    assert clock.remaining_ms(chess.WHITE) == 177_000      # 180 - 5 + 2
    assert clock.turn == chess.BLACK
    ft.advance(1.5)
    assert clock.elapsed_ms() == 1_500
    assert clock.remaining_ms(chess.BLACK) == 178_500


def test_flag_and_undo(ft):
    clock = ChessClock(TimeControl(1, 0), chess.WHITE, now=ft)
    clock.start()
    ft.advance(10)
    clock.press()
    ft.advance(61)
    assert clock.check_flag() == chess.BLACK
    assert not clock.running and clock.remaining_ms(chess.BLACK) == 0
    clock.undo(1)                                          # takeback restores White's turn
    assert clock.flagged is None and clock.turn == chess.WHITE
    assert clock.remaining_ms(chess.WHITE) == 60_000 and clock.running


def test_untimed_measures_but_never_flags(ft):
    clock = ChessClock(TimeControl(0, 0, untimed=True), chess.WHITE, now=ft)
    clock.start()
    ft.advance(500)
    assert clock.check_flag() is None
    assert clock.press() == 500_000


def test_stop_freezes_time(ft):
    clock = ChessClock(TimeControl(5, 0), chess.WHITE, now=ft)
    clock.start()
    ft.advance(3)
    clock.stop()
    ft.advance(100)
    assert clock.remaining_ms(chess.WHITE) == 297_000


@pytest.mark.parametrize("ms, text", [(185_000, "3:05"), (19_950, "19.9"), (3_723_000, "1:02:03"),
                                      (-5, "0.0")])
def test_format_clock(ms, text):
    assert format_clock(ms) == text


def test_timeout_results():
    g = GameState(chess.Board())
    g.flag(chess.WHITE)
    assert g.outcome().result == "0-1" and "wins on time" in g.status_text()
    assert '[Termination "time forfeit"]' in g.to_pgn()

    lone_king = GameState(parse_fen("4k3/8/8/8/8/8/8/R3K3 w - - 0 1"))
    lone_king.flag(chess.WHITE)                    # Black has only a king: can't win
    assert lone_king.outcome().result == "1/2-1/2"
