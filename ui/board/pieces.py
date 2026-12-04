"""Crisp, cached piece pixmaps rendered from python-chess's built-in SVG set.

python-chess ships the classic "Cburnett" piece SVGs (via `chess.svg.piece`),
so no image assets are needed. To use a custom set later, drop SVGs named
wK.svg, bQ.svg, ... into assets/pieces/ — they take priority automatically.
"""
from __future__ import annotations

import chess
import chess.svg
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from core.paths import asset_path


def _asset_name(piece: chess.Piece) -> str:
    return ("w" if piece.color == chess.WHITE else "b") + piece.symbol().upper()


class PieceRenderer:
    MAX_CACHE = 128

    def __init__(self) -> None:
        self._renderers: dict[str, QSvgRenderer] = {}
        self._cache: dict[tuple[str, int, int], QPixmap] = {}

    def _renderer(self, piece: chess.Piece) -> QSvgRenderer:
        key = piece.symbol()
        renderer = self._renderers.get(key)
        if renderer is None:
            custom = asset_path("pieces", f"{_asset_name(piece)}.svg")
            if custom.is_file():
                renderer = QSvgRenderer(str(custom))
            else:
                renderer = QSvgRenderer(QByteArray(chess.svg.piece(piece).encode("utf-8")))
            self._renderers[key] = renderer
        return renderer

    def pixmap(self, piece: chess.Piece, size: int, dpr: float = 1.0) -> QPixmap:
        """Pixmap whose *logical* size is `size` x `size` at device pixel ratio `dpr`."""
        size = max(1, int(size))
        key = (piece.symbol(), size, int(round(dpr * 100)))
        pixmap = self._cache.get(key)
        if pixmap is None:
            device = max(1, int(round(size * dpr)))
            pixmap = QPixmap(device, device)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            self._renderer(piece).render(painter, QRectF(0, 0, device, device))
            painter.end()
            pixmap.setDevicePixelRatio(dpr)
            if len(self._cache) >= self.MAX_CACHE:
                self._cache.clear()
            self._cache[key] = pixmap
        return pixmap
