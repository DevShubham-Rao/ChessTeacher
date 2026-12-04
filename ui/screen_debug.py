"""Debug helpers for Screen Practice.

* ``inspect_capture`` - tells a real screenshot apart from a blank/black one
  (what you get when capture is blocked or the wrong monitor is grabbed).
* ``render_board_image`` - draws a known position with the same piece PNGs the
  scanner matches against, used by the end-to-end screen test.
* ``annotate_scan`` - the scanned image with the 8x8 grid and what each square
  was recognised as, saved next to the raw capture for inspection.
* ``DetectionOverlay`` - click-through grid drawn on top of the real board.
* ``TestBoardWindow`` - frameless window that shows a known board on screen.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import chess
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from core.paths import user_data_dir

LIGHT_SQUARE = QColor("#f0d9b5")
DARK_SQUARE = QColor("#b58863")
# Match error (mean per-channel difference, 0-255) at or below this is confident.
CONFIDENT_ERROR = 6


def debug_dir() -> Path:
    path = user_data_dir() / "screen_debug"
    path.mkdir(parents=True, exist_ok=True)
    return path


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ------------------------------------------------------------------ capture check
@dataclass(frozen=True)
class CaptureReport:
    width: int
    height: int
    mean_luma: float          # 0-255
    dark_fraction: float      # share of sampled pixels that are (near) black
    distinct_colors: int      # distinct colours among the samples (capped by sampling)

    @property
    def blank(self) -> bool:
        return self.width == 0 or self.distinct_colors <= 2 or self.dark_fraction >= 0.98

    def verdict(self) -> str:
        if self.width == 0:
            return "FAILED - capture returned an empty image"
        if self.blank:
            return ("FAILED - capture is blank/black. Screen capture may be blocked "
                    "(protected content, a full-screen exclusive app) or the board is "
                    "on a monitor other than the primary one")
        return "OK - the screen is visible to the app"

    def summary(self) -> str:
        return (f"{self.width}x{self.height}px, mean brightness {self.mean_luma:.0f}/255, "
                f"{self.dark_fraction:.0%} black, {self.distinct_colors} distinct colours "
                f"-> {self.verdict()}")


def inspect_capture(image: QImage | None, grid: int = 48) -> CaptureReport:
    if image is None or image.isNull() or image.width() == 0 or image.height() == 0:
        return CaptureReport(0, 0, 0.0, 1.0, 0)
    w, h = image.width(), image.height()
    total = dark = 0
    luma_sum = 0.0
    colours: set[int] = set()
    for gy in range(grid):
        y = min(h - 1, int((gy + 0.5) * h / grid))
        for gx in range(grid):
            x = min(w - 1, int((gx + 0.5) * w / grid))
            v = image.pixel(x, y)
            r, g, b = (v >> 16) & 255, (v >> 8) & 255, v & 255
            luma = 0.299 * r + 0.587 * g + 0.114 * b
            luma_sum += luma
            dark += luma < 8
            total += 1
            colours.add(v & 0xFFFFFF)
    return CaptureReport(w, h, luma_sum / total, dark / total, len(colours))


# ------------------------------------------------------------------ rendering
def render_board_image(board: chess.Board, orientation: chess.Color,
                       templates: list[tuple[chess.Piece, QImage]], size: int = 480,
                       light: QColor = LIGHT_SQUARE, dark: QColor = DARK_SQUARE,
                       highlights: dict[chess.Square, QColor] | None = None) -> QImage:
    """Draw ``board`` the way a site would: top-left is a8 for White, h1 for Black."""
    sprites = {piece: image for piece, image in templates}
    highlights = highlights or {}
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(light)
    p = QPainter(image)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for row in range(8):
        for col in range(8):
            rect = _cell_rect(size, size, col, row)
            file_idx = col if orientation == chess.WHITE else 7 - col
            rank_idx = 7 - row if orientation == chess.WHITE else row
            if (file_idx + rank_idx) % 2 == 0:
                p.fillRect(rect, dark)              # a1 is a dark square
            if chess.square(file_idx, rank_idx) in highlights:
                p.fillRect(rect, highlights[chess.square(file_idx, rank_idx)])
            piece = board.piece_at(chess.square(file_idx, rank_idx))
            if piece is not None and piece in sprites:
                p.drawImage(rect, sprites[piece])
    p.end()
    return image


def _cell_rect(width: float, height: float, col: int, row: int) -> QRectF:
    cw, ch = width / 8, height / 8
    return QRectF(col * cw, row * ch, cw, ch)


def _paint_cells(p: QPainter, width: float, height: float, cells) -> None:
    """Grid + per-square label. cells[row][col] = (piece|None, error, best_candidate)."""
    p.setPen(QPen(QColor(0, 220, 255, 220), 1))
    for i in range(9):
        p.drawLine(int(i * width / 8), 0, int(i * width / 8), int(height))
        p.drawLine(0, int(i * height / 8), int(width), int(i * height / 8))
    if not cells:
        return
    font = QFont("Segoe UI")
    font.setPixelSize(max(9, int(min(width, height) / 8 / 5)))
    font.setBold(True)
    p.setFont(font)
    for row in range(8):
        for col in range(8):
            piece, error, candidate = cells[row][col]
            rect = _cell_rect(width, height, col, row)
            if piece is None:
                text = f"· {error:.0f}"
                colour = QColor(200, 200, 200)
            else:
                text = f"{piece.symbol()} {error:.0f}"
                colour = QColor(60, 230, 90) if error <= CONFIDENT_ERROR else QColor(255, 190, 40)
            label = QRectF(rect.x() + 1, rect.y() + 1, rect.width() - 2, font.pixelSize() + 4)
            p.fillRect(label, QColor(0, 0, 0, 170))
            p.setPen(colour)
            p.drawText(label, Qt.AlignCenter, text)


def annotate_scan(image: QImage, cells) -> QImage:
    out = image.convertToFormat(QImage.Format_ARGB32)
    p = QPainter(out)
    _paint_cells(p, out.width(), out.height(), cells)
    p.end()
    return out


# ------------------------------------------------------------------ windows
class DetectionOverlay(QWidget):
    """Transparent, click-through grid drawn exactly over the selected board."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.cells = None

    def set_cells(self, cells) -> None:
        self.cells = cells
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setPen(QPen(QColor(255, 60, 200), 3))
        p.drawRect(self.rect().adjusted(1, 1, -2, -2))
        _paint_cells(p, self.width(), self.height(), self.cells)
        p.end()


class TestBoardWindow(QWidget):
    """Shows a rendered board at a fixed screen rectangle for the end-to-end test."""

    def __init__(self, image: QImage, rect: QRect):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Screen practice test board")
        self.image = image
        self.setGeometry(rect)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.drawImage(self.rect(), self.image)
        p.end()
