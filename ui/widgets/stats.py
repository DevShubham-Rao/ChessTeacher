"""Small painted stat widgets shared by the live dashboard and the report dialog."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from analytics.classify import Quality
from ui.theme import TOKENS

QUALITY_COLORS = {
    Quality.BRILLIANT: "#3fb8c4", Quality.BEST: "#6cbf84", Quality.EXCELLENT: "#7fc77a",
    Quality.GOOD: "#9cc26a", Quality.INACCURACY: "#d9b44a", Quality.MISTAKE: "#e3884a",
    Quality.BLUNDER: "#e05a5a",
}


def delta_color(delta: float | None) -> str:
    if delta is None:
        return TOKENS["muted"]
    return TOKENS["accent"] if delta >= 0 else TOKENS["warn"] if delta >= -5 else TOKENS["danger"]


class TargetBar(QWidget):
    """0–100 bar with the current value filled and a tick at the target."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.value: float | None = None
        self.target: float = 80
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_values(self, value: float | None, target: float) -> None:
        self.value, self.target = value, target
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 2, self.width(), self.height() - 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TOKENS["surface_alt"]))
        p.drawRoundedRect(r, 4, 4)
        if self.value is not None:
            fill = QRectF(r.x(), r.y(), r.width() * max(0.0, min(100.0, self.value)) / 100, r.height())
            p.setBrush(QColor(delta_color(self.value - self.target)))
            p.drawRoundedRect(fill, 4, 4)
        x = r.width() * self.target / 100
        p.setBrush(QColor(TOKENS["text"]))
        p.drawRect(QRectF(x - 1, 0, 2, self.height()))
        p.end()


class QualityBars(QWidget):
    """Horizontal bar chart of move-quality counts (one row per quality)."""

    def __init__(self, compact: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.counts: dict[Quality, int] = {q: 0 for q in Quality}
        self.compact = compact
        self.ROW = 15 if compact else 19
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self.ROW * len(Quality) + 2)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(260, self.height())

    def set_counts(self, counts: dict[Quality, int]) -> None:
        self.counts = dict(counts)
        self.setToolTip("\n".join(f"{q.value}: {n}" for q, n in self.counts.items()))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = QFont(self.font())
        font.setPointSizeF(8.5 if self.compact else 9.5)
        p.setFont(font)
        label_w = 74 if self.compact else 86
        count_w = 26
        bar_w = max(10, self.width() - label_w - count_w - 6)
        peak = max(1, max(self.counts.values(), default=0))
        for i, q in enumerate(Quality):
            y = i * self.ROW
            n = self.counts.get(q, 0)
            p.setPen(QColor(TOKENS["muted"]))
            p.drawText(QRectF(0, y, label_w, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, q.value)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(TOKENS["surface_alt"]))
            track = QRectF(label_w, y + 3, bar_w, self.ROW - 6)
            p.drawRoundedRect(track, 3, 3)  # track
            if n:
                p.setBrush(QColor(QUALITY_COLORS[q]))
                p.drawRoundedRect(QRectF(track.x(), track.y(), max(4.0, bar_w * n / peak),
                                         track.height()), 3, 3)
            p.setPen(QColor(TOKENS["text"] if n else TOKENS["muted"]))
            p.drawText(QRectF(label_w + bar_w + 4, y, count_w, self.ROW),
                       Qt.AlignVCenter | Qt.AlignRight, str(n))
        p.end()
