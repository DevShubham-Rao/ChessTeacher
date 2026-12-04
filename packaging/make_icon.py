"""Render the app icon (a knight on a green tile) to assets/app.ico."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess  # noqa: E402
import chess.svg  # noqa: E402
from PySide6.QtCore import QByteArray, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#6cbf84"))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
    svg = chess.svg.piece(chess.Piece(chess.KNIGHT, chess.WHITE))
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(size * 0.08, size * 0.06,
                                                            size * 0.84, size * 0.84))
    p.end()
    return img


def main(out: Path) -> None:
    QGuiApplication(sys.argv[:1])
    out.parent.mkdir(parents=True, exist_ok=True)
    if not render(256).save(str(out), "ICO"):
        render(256).save(str(out.with_suffix(".png")), "PNG")
        raise SystemExit(f"ICO writer unavailable; wrote {out.with_suffix('.png')} instead")
    print(f"wrote {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "assets" / "app.ico")
