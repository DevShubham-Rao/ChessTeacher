"""Vertical evaluation bar (White's winning chances), orientation-aware."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Property
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from analytics.winprob import win_percent_from
from engine.types import AnalysisResult

WHITE_SIDE = QColor("#f2f0ea")
BLACK_SIDE = QColor("#2a2d33")
MID_LINE = QColor(200, 60, 60, 150)


class EvalBar(QWidget):
    WIDTH = 20

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(self.WIDTH)
        self._white_pct = 50.0
        self._text = ""
        self._flipped = False
        self._anim = QPropertyAnimation(self, b"whitePct", self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.WIDTH, 400)

    # Animatable property -------------------------------------------------
    def _get_pct(self) -> float:
        return self._white_pct

    def _set_pct(self, value: float) -> None:
        self._white_pct = value
        self.update()

    whitePct = Property(float, _get_pct, _set_pct)

    # API -------------------------------------------------------------------
    def set_flipped(self, flipped: bool) -> None:
        self._flipped = flipped
        self.update()

    def set_result(self, result: AnalysisResult | None) -> None:
        if result is None or result.best is None:
            self._text = ""
            self.update()
            return
        pct = win_percent_from(result.white_cp, result.white_mate)
        if result.white_mate is not None:
            self._text = f"M{abs(result.white_mate)}"
        else:
            pawns = abs(result.white_cp or 0) / 100
            self._text = f"{pawns:.1f}" if pawns < 10 else f"{pawns:.0f}"
        self._anim.stop()
        self._anim.setStartValue(self._white_pct)
        self._anim.setEndValue(pct)
        self._anim.start()
        self.setToolTip(f"Evaluation {result.eval_text()} · depth {result.depth}")

    def white_percent(self) -> float:
        return self._white_pct

    # Paint -----------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        r = QRectF(self.rect())
        white_h = r.height() * self._white_pct / 100
        p.fillRect(r, BLACK_SIDE)
        if self._flipped:   # White at the top
            white_rect = QRectF(r.left(), r.top(), r.width(), white_h)
        else:
            white_rect = QRectF(r.left(), r.bottom() - white_h, r.width(), white_h)
        p.fillRect(white_rect, WHITE_SIDE)
        p.fillRect(QRectF(r.left(), r.center().y() - 0.5, r.width(), 1), MID_LINE)

        if self._text:
            font = QFont(self.font())
            font.setPixelSize(9)
            font.setBold(True)
            p.setFont(font)
            white_ahead = self._white_pct >= 50
            # Draw the number on the leading side's end of the bar.
            at_bottom = white_ahead != self._flipped
            text_rect = (QRectF(r.left(), r.bottom() - 16, r.width(), 14) if at_bottom
                         else QRectF(r.left(), r.top() + 2, r.width(), 14))
            p.setPen(BLACK_SIDE if white_ahead else WHITE_SIDE)
            p.drawText(text_rect, Qt.AlignCenter, self._text)
        p.end()
