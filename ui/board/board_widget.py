"""Interactive 2D chessboard.

Responsibilities
  * Render squares, coordinates, pieces, highlights, legal-move hints, arrows.
  * Click-click and drag-and-drop input, promotion picker, castling by dropping
    the king on its rook.
  * Right-click marks a square, right-drag draws an arrow (study annotations).

It never mutates game state: completed moves are emitted via `move_requested`,
and the owner calls `set_board()` with the authoritative position.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import chess
from PySide6.QtCore import (
    QEasingCurve,
    QLineF,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui.board.pieces import PieceRenderer

# --- palette ----------------------------------------------------------------
LIGHT_SQ = QColor("#e4dcc8")
DARK_SQ = QColor("#7d9870")
LAST_MOVE = QColor(240, 206, 80, 115)
SELECTED = QColor(240, 206, 80, 175)
MARKED = QColor(220, 85, 75, 150)
HINT = QColor(25, 35, 25, 75)
HOVER = QColor(255, 255, 255, 190)
CHECK = QColor(230, 40, 40)
PROMO_BG = QColor("#f4f1ea")
USER_ARROW = "#4caf50"

PROMOTION_ORDER = (chess.QUEEN, chess.KNIGHT, chess.ROOK, chess.BISHOP)


@dataclass(frozen=True)
class Arrow:
    from_square: int
    to_square: int
    color: str = "#f0a020"
    opacity: float = 0.8


class BoardWidget(QWidget):
    move_requested = Signal(object)   # chess.Move

    DRAG_THRESHOLD = 4

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(280, 280)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._pieces = PieceRenderer()
        self._board = chess.Board()
        self._flipped = False
        self._interactive: set[chess.Color] = {chess.WHITE, chess.BLACK}
        self._show_coords = True
        self._last_move: chess.Move | None = None
        self._arrows: list[Arrow] = []          # set by the app (coaching, Stage 5)

        # interaction state
        self._selected: int | None = None
        self._targets: dict[int, bool] = {}     # target square -> is capture
        self._press_pos: QPointF | None = None
        self._drag_pos: QPointF | None = None
        self._dragging = False
        self._toggle_on_release = False
        self._hover: int | None = None
        self._suppress_next_anim = False
        self._promotion: tuple[int, int, chess.Color] | None = None
        self._right_from: int | None = None
        self._user_arrows: list[Arrow] = []
        self._marks: set[int] = set()

        # move animation
        self._anim_move: chess.Move | None = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda _v: self.update())
        self._anim.finished.connect(self._end_animation)

    # ================================================================ API
    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(560, 560)

    def board(self) -> chess.Board:
        return self._board.copy(stack=False)

    def set_board(self, board: chess.Board, last_move: chess.Move | None = None,
                  animate: bool = False) -> None:
        suppress = self._suppress_next_anim
        self._suppress_next_anim = False
        self._anim.stop()
        self._anim_move = None
        self._board = board.copy(stack=False)
        self._last_move = last_move
        self._promotion = None
        self._clear_selection()
        self._cancel_drag()
        self._user_arrows.clear()
        self._marks.clear()
        if animate and last_move is not None and not suppress:
            self._anim_move = last_move
            self._anim.start()
        self.update()

    def set_flipped(self, flipped: bool) -> None:
        self._flipped = bool(flipped)
        self.update()

    def is_flipped(self) -> bool:
        return self._flipped

    def set_interactive(self, colors: Iterable[chess.Color]) -> None:
        """Which colours the user may move. Empty = view-only."""
        self._interactive = set(colors)
        if self._board.turn not in self._interactive:
            self._clear_selection()
            self._cancel_drag()
            self._promotion = None
        self.update()

    def set_arrows(self, arrows: Iterable[Arrow]) -> None:
        self._arrows = list(arrows)
        self.update()

    def set_show_coordinates(self, show: bool) -> None:
        self._show_coords = show
        self.update()

    def promotion_pending(self) -> bool:
        return self._promotion is not None

    # ========================================================== geometry
    def _geometry(self) -> tuple[QRectF, float]:
        side = max(8, (min(self.width(), self.height()) // 8) * 8)
        x = (self.width() - side) // 2
        y = (self.height() - side) // 2
        return QRectF(x, y, side, side), side / 8

    def square_rect(self, square: int) -> QRectF:
        rect, s = self._geometry()
        file, rank = chess.square_file(square), chess.square_rank(square)
        col, row = (7 - file, rank) if self._flipped else (file, 7 - rank)
        return QRectF(rect.x() + col * s, rect.y() + row * s, s, s)

    def square_at(self, pos: QPointF) -> int | None:
        rect, s = self._geometry()
        if not rect.contains(pos):
            return None
        col = min(7, int((pos.x() - rect.x()) // s))
        row = min(7, int((pos.y() - rect.y()) // s))
        file, rank = (7 - col, row) if self._flipped else (col, 7 - row)
        return chess.square(file, rank)

    def _promotion_choices(self) -> list[tuple[QRectF, int]]:
        if self._promotion is None:
            return []
        _frm, to, _color = self._promotion
        rect, s = self._geometry()
        first = self.square_rect(to)
        direction = 1 if first.center().y() < rect.center().y() else -1
        return [
            (QRectF(first.x(), first.y() + direction * i * s, s, s), piece_type)
            for i, piece_type in enumerate(PROMOTION_ORDER)
        ]

    # ======================================================= move logic
    def _can_move_from(self, square: int) -> bool:
        piece = self._board.piece_at(square)
        return (
            piece is not None
            and piece.color == self._board.turn
            and self._board.turn in self._interactive
            and not self._board.is_game_over()
        )

    def _select(self, square: int) -> None:
        self._selected = square
        self._targets = {
            m.to_square: self._board.is_capture(m)
            for m in self._board.legal_moves
            if m.from_square == square
        }

    def _clear_selection(self) -> None:
        self._selected = None
        self._targets = {}

    def _cancel_drag(self) -> None:
        self._press_pos = None
        self._drag_pos = None
        self._dragging = False
        self._hover = None

    def _resolve_moves(self, frm: int, to: int) -> list[chess.Move]:
        board = self._board
        moves = [m for m in board.legal_moves if m.from_square == frm and m.to_square == to]
        if moves:
            return moves
        # Castling by dropping the king onto its own rook.
        piece, target = board.piece_at(frm), board.piece_at(to)
        if (piece and target and piece.piece_type == chess.KING
                and target.piece_type == chess.ROOK and target.color == piece.color):
            kingside = chess.square_file(to) > chess.square_file(frm)
            return [
                m for m in board.legal_moves
                if m.from_square == frm and board.is_castling(m)
                and board.is_kingside_castling(m) == kingside
            ]
        return []

    def _try_move(self, frm: int, to: int) -> bool:
        moves = self._resolve_moves(frm, to)
        if not moves:
            return False
        self._clear_selection()
        if any(m.promotion for m in moves):
            self._promotion = (frm, to, self._board.turn)
            self.update()
        else:
            self.move_requested.emit(moves[0])
        return True

    def _handle_promotion_click(self, pos: QPointF) -> None:
        assert self._promotion is not None
        frm, to, _color = self._promotion
        for rect, piece_type in self._promotion_choices():
            if rect.contains(pos):
                self._promotion = None
                self.move_requested.emit(chess.Move(frm, to, promotion=piece_type))
                self.update()
                return
        self._promotion = None        # click elsewhere cancels
        self._suppress_next_anim = False
        self.update()

    # ============================================================ mouse
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if event.button() == Qt.LeftButton:
            if self._promotion is not None:
                self._handle_promotion_click(pos)
                return
            self._user_arrows.clear()
            self._marks.clear()
            square = self.square_at(pos)
            if square is None:
                self._clear_selection()
            elif (self._selected is not None and square != self._selected
                  and self._resolve_moves(self._selected, square)):
                self._try_move(self._selected, square)
            elif self._can_move_from(square):
                self._toggle_on_release = square == self._selected
                self._select(square)
                self._press_pos = pos
                self._drag_pos = pos
                self._dragging = False
            else:
                self._clear_selection()
            self.update()
        elif event.button() == Qt.RightButton:
            self._clear_selection()
            self._cancel_drag()
            self._promotion = None
            self._right_from = self.square_at(pos)
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_pos is None or not (event.buttons() & Qt.LeftButton):
            return
        pos = event.position()
        if not self._dragging and (pos - self._press_pos).manhattanLength() > self.DRAG_THRESHOLD:
            self._dragging = True
        if self._dragging:
            self._drag_pos = pos
            self._hover = self.square_at(pos)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if event.button() == Qt.LeftButton and self._press_pos is not None:
            frm = self._selected
            if self._dragging:
                to = self.square_at(pos)
                self._cancel_drag()
                if frm is not None and to is not None and to != frm:
                    self._suppress_next_anim = True        # piece is already there
                    if not self._try_move(frm, to):
                        self._suppress_next_anim = False   # illegal drop: snap back
            else:
                self._cancel_drag()
                if self._toggle_on_release:
                    self._clear_selection()
            self.update()
        elif event.button() == Qt.RightButton and self._right_from is not None:
            to = self.square_at(pos)
            if to is not None:
                if to == self._right_from:
                    self._marks ^= {to}
                else:
                    arrow = Arrow(self._right_from, to, USER_ARROW, 0.8)
                    if arrow in self._user_arrows:
                        self._user_arrows.remove(arrow)
                    else:
                        self._user_arrows.append(arrow)
            self._right_from = None
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        if not self._dragging:
            self._hover = None

    # =========================================================== paint
    def _end_animation(self) -> None:
        self._anim_move = None
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect, s = self._geometry()
        board = self._board
        dpr = self.devicePixelRatioF()
        piece_px = int(round(s))

        # 1. squares + square highlights
        for square in chess.SQUARES:
            r = self.square_rect(square)
            light = (chess.square_file(square) + chess.square_rank(square)) % 2 == 1
            p.fillRect(r, LIGHT_SQ if light else DARK_SQ)
        if self._last_move is not None:
            for sq in (self._last_move.from_square, self._last_move.to_square):
                p.fillRect(self.square_rect(sq), LAST_MOVE)
        if self._selected is not None:
            p.fillRect(self.square_rect(self._selected), SELECTED)
        for sq in self._marks:
            p.fillRect(self.square_rect(sq), MARKED)
        if board.is_check():
            king = board.king(board.turn)
            if king is not None:
                r = self.square_rect(king)
                grad = QRadialGradient(r.center(), s * 0.7)
                grad.setColorAt(0.0, CHECK)
                grad.setColorAt(0.45, QColor(CHECK.red(), CHECK.green(), CHECK.blue(), 160))
                grad.setColorAt(1.0, QColor(CHECK.red(), CHECK.green(), CHECK.blue(), 0))
                p.fillRect(r, grad)

        # 2. coordinates
        if self._show_coords:
            self._paint_coordinates(p, s)

        # 3. pieces
        anim_to = self._anim_move.to_square if self._anim_move else None
        for square, piece in board.piece_map().items():
            if square == anim_to:
                continue
            r = self.square_rect(square)
            if self._dragging and square == self._selected:
                p.setOpacity(0.35)                    # ghost at origin while dragging
                p.drawPixmap(r.topLeft(), self._pieces.pixmap(piece, piece_px, dpr))
                p.setOpacity(1.0)
                continue
            p.drawPixmap(r.topLeft(), self._pieces.pixmap(piece, piece_px, dpr))

        # 4. legal-move hints
        if self._selected is not None and self._promotion is None:
            p.setPen(Qt.NoPen)
            for target, is_capture in self._targets.items():
                c = self.square_rect(target).center()
                if is_capture:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(HINT, s * 0.08))
                    p.drawEllipse(c, s * 0.44, s * 0.44)
                    p.setPen(Qt.NoPen)
                else:
                    p.setBrush(HINT)
                    p.drawEllipse(c, s * 0.16, s * 0.16)

        # 5. drag hover outline
        if self._dragging and self._hover is not None:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(HOVER, max(2.0, s * 0.05)))
            p.drawRect(self.square_rect(self._hover).adjusted(s * 0.025, s * 0.025,
                                                              -s * 0.025, -s * 0.025))

        # 6. arrows (app-provided first, user annotations on top)
        for arrow in [*self._arrows, *self._user_arrows]:
            self._paint_arrow(p, arrow, s)

        # 7. animated piece
        if self._anim_move is not None:
            piece = board.piece_at(self._anim_move.to_square)
            if piece is not None:
                t = float(self._anim.currentValue() or 0.0)
                a = self.square_rect(self._anim_move.from_square).topLeft()
                b = self.square_rect(self._anim_move.to_square).topLeft()
                p.drawPixmap(QPointF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t),
                             self._pieces.pixmap(piece, piece_px, dpr))

        # 8. dragged piece follows the cursor
        if self._dragging and self._selected is not None and self._drag_pos is not None:
            piece = board.piece_at(self._selected)
            if piece is not None:
                big = int(round(s * 1.08))
                p.drawPixmap(QPointF(self._drag_pos.x() - big / 2, self._drag_pos.y() - big / 2),
                             self._pieces.pixmap(piece, big, dpr))

        # 9. promotion picker
        if self._promotion is not None:
            p.fillRect(rect, QColor(0, 0, 0, 120))
            color = self._promotion[2]
            for r, piece_type in self._promotion_choices():
                p.setPen(Qt.NoPen)
                p.setBrush(PROMO_BG)
                p.drawRoundedRect(r.adjusted(2, 2, -2, -2), s * 0.12, s * 0.12)
                p.drawPixmap(r.topLeft(),
                             self._pieces.pixmap(chess.Piece(piece_type, color), piece_px, dpr))
        p.end()

    def _paint_coordinates(self, p: QPainter, s: float) -> None:
        font = QFont(self.font())
        font.setPixelSize(max(9, int(s * 0.17)))
        font.setBold(True)
        p.setFont(font)
        pad = s * 0.05
        for i in range(8):
            # file letters along the bottom row
            file = 7 - i if self._flipped else i
            bottom_rank = 7 if self._flipped else 0
            sq = chess.square(file, bottom_rank)
            r = self.square_rect(sq)
            light = (file + bottom_rank) % 2 == 1
            p.setPen(DARK_SQ if light else LIGHT_SQ)
            p.drawText(r.adjusted(pad, pad, -pad, -pad * 0.6), Qt.AlignRight | Qt.AlignBottom,
                       chess.FILE_NAMES[file])
            # rank numbers along the left column
            rank = i
            left_file = 7 if self._flipped else 0
            sq = chess.square(left_file, rank)
            r = self.square_rect(sq)
            light = (left_file + rank) % 2 == 1
            p.setPen(DARK_SQ if light else LIGHT_SQ)
            p.drawText(r.adjusted(pad, pad * 0.6, -pad, -pad), Qt.AlignLeft | Qt.AlignTop,
                       chess.RANK_NAMES[rank])

    def _paint_arrow(self, p: QPainter, arrow: Arrow, s: float) -> None:
        a = self.square_rect(arrow.from_square).center()
        b = self.square_rect(arrow.to_square).center()
        length = QLineF(a, b).length()
        if length < 1:
            return
        ux, uy = (b.x() - a.x()) / length, (b.y() - a.y()) / length
        nx, ny = -uy, ux
        color = QColor(arrow.color)
        color.setAlphaF(arrow.opacity)
        head_len, head_w, width = s * 0.42, s * 0.42, s * 0.16
        start = QPointF(a.x() + ux * s * 0.22, a.y() + uy * s * 0.22)
        tip = QPointF(b.x() - ux * s * 0.10, b.y() - uy * s * 0.10)
        base = QPointF(tip.x() - ux * head_len, tip.y() - uy * head_len)
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(start, base)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([
            tip,
            QPointF(base.x() + nx * head_w / 2, base.y() + ny * head_w / 2),
            QPointF(base.x() - nx * head_w / 2, base.y() - ny * head_w / 2),
        ]))
