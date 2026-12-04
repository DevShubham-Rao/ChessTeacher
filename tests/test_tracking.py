"""Following the game from scans: several moves between two scans, whose turn it is
after a re-sync, and grading every move of the game (not just the ones the live
search happened to finish)."""
import chess
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor

from analytics.position_track import find_moves, movers, turn_from_marks
from tests.conftest import wait_until

BOARD = QRect(0, 40, 300, 300)
YELLOW = QColor(247, 247, 105)                     # chess.com style last-move highlight


def _after(*sans, fen=chess.STARTING_FEN):
    board = chess.Board(fen)
    for san in sans:
        board.push_san(san)
    return board


# ------------------------------------------------------------------ pure helpers
def test_find_moves_up_to_three_plies():
    start = chess.Board()
    assert find_moves(start, start.board_fen()) == []
    assert [m.uci() for m in find_moves(start, _after("e4").board_fen())] == ["e2e4"]
    assert [m.uci() for m in find_moves(start, _after("e4", "e5").board_fen())] == ["e2e4", "e7e5"]
    assert len(find_moves(start, _after("e4", "e5", "Nf3").board_fen())) == 3
    assert find_moves(start, _after("e4", "e5", "Nf3", "Nc6").board_fen()) is None   # 4 plies
    castled = _after("e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6")
    assert [m.uci() for m in find_moves(castled, _after("O-O", fen=castled.fen()).board_fen())] == ["e1g1"]


def test_turn_from_highlight_and_movers():
    board = _after("e4")
    assert turn_from_marks(board, {chess.E2, chess.E4}) == chess.BLACK
    assert turn_from_marks(board, set()) is None
    assert turn_from_marks(board, {chess.E4, chess.E7}) is None          # both colours: unclear
    assert movers(chess.Board(), board) == {chess.WHITE}


def test_highlighted_squares_finds_the_last_move(qapp):
    from ui.board_vision import highlighted_squares, read_squares, scaled_scan
    from ui.screen_debug import render_board_image
    from ui.screen_practice import ScreenPracticePage
    from core.settings import EngineSettings

    p = ScreenPracticePage(EngineSettings(), chess.WHITE)
    try:
        image = render_board_image(_after("e4"), chess.WHITE, p._templates, 480,
                                   highlights={chess.E2: YELLOW, chess.E4: YELLOW})
        marks = highlighted_squares(read_squares(scaled_scan(image)))
        assert marks == {(6, 4), (4, 4)}                                    # e2, e4 (row 0 = rank 8)
        plain = render_board_image(_after("e4"), chess.WHITE, p._templates, 480)
        assert highlighted_squares(read_squares(scaled_scan(plain))) == set()
    finally:
        p.stop()
        p.overlay.close()


# ------------------------------------------------------------------ in the page
@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from ui.screen_practice import ScreenPracticePage
    from core.settings import EngineSettings

    pages = []

    def make(color=chess.WHITE, engine=None):
        p = ScreenPracticePage(engine or EngineSettings(), color)
        pages.append(p)
        return p

    yield make
    for p in pages:
        p.stop()
        for w in (p.overlay, p.hud, p.arrow_overlay, p.detection_overlay, p.status_frame):
            w.close()


def _screen(p, monkeypatch, board, engine=False):
    from ui.screen_debug import render_board_image

    screen = {}

    def show(b, highlights=None):
        screen["image"] = render_board_image(b, p.color, p._templates, 480, highlights=highlights)

    show(board)
    monkeypatch.setattr(p, "capture_rect", lambda rect: screen["image"])
    if not engine:
        monkeypatch.setattr(p, "_analyse", lambda note: setattr(p, "note", note))
    return show


def test_two_moves_between_scans_are_both_followed(page, monkeypatch):
    p = page()
    show = _screen(p, monkeypatch, chess.Board())
    p._board_selected(BOARD)
    show(_after("e4", "e5"))                       # your move and a fast reply in one scan
    p._scan()
    assert p.note == "2 moves detected"
    assert [m.uci() for _ply, _b, m in p.moves_seen] == ["e2e4", "e7e5"]
    assert p.board.turn == chess.WHITE and p._turn_known
    assert "last move e5" in p.seen.detail and p.seen.level == "ok"


def test_unexplained_board_waits_to_settle_then_uses_the_highlight(page, monkeypatch):
    p = page()
    show = _screen(p, monkeypatch, chess.Board())
    p._board_selected(BOARD)
    italian = _after("e4", "e5", "Nf3", "Nc6", "Bc4")          # 5 plies: no move path explains it
    show(italian, {chess.F1: YELLOW, chess.C4: YELLOW})
    p._scan()
    assert p.board.board_fen() == chess.Board().board_fen()    # first sighting: wait (animation?)
    p._scan()
    assert p.board.board_fen() == italian.board_fen()
    assert p.board.turn == chess.BLACK and p._turn_known       # White's bishop is highlighted
    assert p.seen.level == "ok" and "Black to move" in p.seen.detail
    assert "last-move highlight" in p.seen.detail


def test_without_a_highlight_the_next_move_fixes_a_wrong_turn(page, monkeypatch):
    p = page()
    show = _screen(p, monkeypatch, chess.Board())
    p._board_selected(BOARD)
    italian = _after("e4", "e5", "Nf3", "Nc6", "Bc4")
    show(italian)
    p._scan()
    p._scan()
    assert p.board.turn == chess.WHITE and not p._turn_known   # guessed: your turn (wrong)
    assert p.seen.level == "warn" and "check it" in p.seen.detail
    show(_after("Nf6", fen=italian.fen()))                    # Black moves: only legal if Black to move
    p._scan()
    assert p.note == "Move detected" and p.board.turn == chess.WHITE and p._turn_known
    assert p.moves_seen[-1][2] == chess.Move.from_uci("g8f6")


def test_pieces_that_moved_decide_the_turn(page, monkeypatch):
    p = page(chess.BLACK)
    show = _screen(p, monkeypatch, chess.Board())
    p._board_selected(BOARD)
    p.board = _after("e4", "e5")
    p._turn_known = True
    # Three white moves we never saw in between: only white pieces moved -> Black to move.
    only_white = _after("e4", "e5")
    for frm, to in ((chess.G1, chess.F3), (chess.F1, chess.C4), (chess.B1, chess.C3)):
        only_white.set_piece_at(to, only_white.remove_piece_at(frm))
    show(only_white)
    p._scan()
    p._scan()
    assert p.board.board_fen() == only_white.board_fen()
    assert p.board.turn == chess.BLACK and not p._turn_known
    assert "guessed from the pieces that moved" in p.seen.detail


def test_every_move_of_the_game_gets_graded(page, fake_engine, monkeypatch):
    """Moves played faster than the live search finishes are graded afterwards."""
    p = page()
    p.engine_path = fake_engine
    show = _screen(p, monkeypatch, chess.Board(), engine=True)
    p._board_selected(BOARD)
    board = chess.Board()
    for san in ("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4", "Nf6"):
        board.push_san(san)
        show(board)
        p._scan()                                  # no waiting: live searches get cut short
    assert len(p.moves_seen) == 8
    assert wait_until(lambda: len(p.judgements) == 8, timeout=60)
    ctx = p.panel_context()
    assert ctx.accuracy_moves == 4 and ctx.my_moves == 4


def test_panel_says_the_accuracy_covers_the_whole_game():
    from analytics.screen_insight import demo_insight
    from core.settings import OverlaySettings
    from ui.screen_overlay import PanelContext, render_panel_html

    insight = demo_insight(80)
    done = render_panel_html(insight, OverlaySettings(), PanelContext(accuracy=88.0, accuracy_moves=12,
                                                                      my_moves=12))
    assert "Your accuracy (whole game): 88.0%" in done and "whole game, 12 moves" in done
    busy = render_panel_html(insight, OverlaySettings(), PanelContext(accuracy=88.0, accuracy_moves=10,
                                                                      my_moves=12))
    assert "10 of 12 moves graded" in busy


def test_switching_sides_on_the_page(page, monkeypatch):
    p = page(chess.WHITE)
    assert p.white_btn.isChecked() and not p.black_btn.isChecked()
    show = _screen(p, monkeypatch, chess.Board())
    p._board_selected(BOARD)
    show(_after("e4", "e5"))
    p._scan()
    assert len(p.moves_seen) == 2
    # Now the game on screen is one where you have Black (black pieces at the bottom).
    p.color = chess.BLACK                          # render the screen from Black's side ...
    show(_after("d4"))
    p.color = chess.WHITE                          # ... while the page still thinks you're White
    p.black_btn.click()
    assert p.color == chess.BLACK and p.black_btn.isChecked() and not p.white_btn.isChecked()
    assert p.moves_seen == [] and p.board.board_fen() == _after("d4").board_fen()
    assert p.board.turn == chess.BLACK                                 # your turn, as Black
    assert "Now playing Black" in p.status.text()
    p.white_btn.click()
    assert p.color == chess.WHITE and p.white_btn.isChecked()
