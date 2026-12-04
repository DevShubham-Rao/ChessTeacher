"""Mouse-driven tests for the interactive board (headless)."""
import chess
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def board_widget(qapp):
    from ui.board import BoardWidget

    w = BoardWidget()
    w.resize(400, 400)
    w.show()
    w.emitted = []
    w.move_requested.connect(w.emitted.append)
    yield w
    w.close()


def center(w, name):
    return w.square_rect(chess.parse_square(name)).center()


def click(w, name, button=Qt.LeftButton):
    QTest.mouseClick(w, button, Qt.NoModifier, center(w, name).toPoint())


def send(w, etype, pos, button, buttons):
    ev = QMouseEvent(etype, QPointF(pos), w.mapToGlobal(QPointF(pos)), button, buttons,
                     Qt.NoModifier)
    QApplication.sendEvent(w, ev)


def drag(w, frm, to, button=Qt.LeftButton):
    a, b = center(w, frm), center(w, to)
    send(w, QEvent.MouseButtonPress, a, button, button)
    mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
    send(w, QEvent.MouseMove, mid, Qt.NoButton, button)
    send(w, QEvent.MouseMove, b, Qt.NoButton, button)
    send(w, QEvent.MouseButtonRelease, b, button, Qt.NoButton)


def test_click_click_move(board_widget):
    click(board_widget, "e2")
    click(board_widget, "e4")
    assert board_widget.emitted == [chess.Move.from_uci("e2e4")]


def test_cannot_pick_up_opponent_piece(board_widget):
    click(board_widget, "e7")
    click(board_widget, "e5")
    assert board_widget.emitted == []


def test_drag_and_drop_move(board_widget):
    drag(board_widget, "g1", "f3")
    assert board_widget.emitted == [chess.Move.from_uci("g1f3")]


def test_illegal_drop_snaps_back(board_widget):
    drag(board_widget, "e2", "e5")
    assert board_widget.emitted == []


def test_promotion_picker(board_widget):
    board_widget.set_board(chess.Board("8/P7/8/8/8/8/8/k6K w - - 0 1"))
    click(board_widget, "a7")
    click(board_widget, "a8")
    assert board_widget.promotion_pending() and board_widget.emitted == []
    # Choices stack downward from a8: Queen(a8), Knight(a7), Rook(a6), Bishop(a5).
    click(board_widget, "a7")
    assert board_widget.emitted == [chess.Move.from_uci("a7a8n")]


def test_promotion_cancel(board_widget):
    board_widget.set_board(chess.Board("8/P7/8/8/8/8/8/k6K w - - 0 1"))
    click(board_widget, "a7")
    click(board_widget, "a8")
    click(board_widget, "h4")
    assert not board_widget.promotion_pending() and board_widget.emitted == []


def test_castle_by_dropping_king_on_rook(board_widget):
    board_widget.set_board(chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"))
    click(board_widget, "e1")
    click(board_widget, "h1")
    click(board_widget, "e1")   # re-select after the (unapplied) first request
    click(board_widget, "a1")
    assert board_widget.emitted == [chess.Move.from_uci("e1g1"), chess.Move.from_uci("e1c1")]


def test_flipped_orientation(board_widget):
    top_left = QPointF(10, 10)
    assert board_widget.square_at(top_left) == chess.A8
    board_widget.set_flipped(True)
    assert board_widget.square_at(top_left) == chess.H1


def test_view_only_blocks_input(board_widget):
    board_widget.set_interactive(set())
    click(board_widget, "e2")
    click(board_widget, "e4")
    assert board_widget.emitted == []


def test_right_drag_draws_arrow_and_left_click_clears(board_widget):
    drag(board_widget, "e2", "e4", button=Qt.RightButton)
    assert len(board_widget._user_arrows) == 1
    click(board_widget, "d5", Qt.RightButton)
    assert board_widget._marks == {chess.D5}
    click(board_widget, "a4")
    assert board_widget._user_arrows == [] and board_widget._marks == set()


def test_paint_with_all_overlays(board_widget):
    from ui.board import Arrow

    board_widget.set_board(chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"))
    board_widget.set_arrows([Arrow(chess.D8, chess.H4)])
    image = board_widget.grab()
    assert not image.isNull() and image.width() >= 400
