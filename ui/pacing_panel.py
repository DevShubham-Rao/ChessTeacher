"""Complexity badge, live pacing cue with a think-time bar, and last-move pacing verdict."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from analytics.complexity import Complexity, Level
from analytics.pacing import CueKind, PacingCue, PacingVerdict

LEVEL_COLORS = {Level.LOW: "#6cbf84", Level.MEDIUM: "#d9b44a", Level.HIGH: "#e05a5a"}
CUE_STYLE = {
    CueKind.FORCED: ("⚡", "#6cbf84"),
    CueKind.QUICK: ("⚡", "#6cbf84"),
    CueKind.NORMAL: ("◷", "#c9ced8"),
    CueKind.SLOW: ("⏳", "#e3884a"),
    CueKind.WARNING: ("⚠", "#e05a5a"),
}
VERDICT_COLORS = {"impulsive": "#e3884a", "overthought": "#d9b44a", "well paced": "#6cbf84"}


class PacingPanel(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pacingPanel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel("Complexity")
        title.setObjectName("fieldTitle")
        self.level = QLabel()
        self.level.setAlignment(Qt.AlignCenter)
        self.reasons = QLabel()
        self.reasons.setObjectName("hint")
        top.addWidget(title)
        top.addWidget(self.level)
        top.addWidget(self.reasons, 1)
        lay.addLayout(top)

        self.cue = QLabel()
        self.cue.setObjectName("pacingCue")
        lay.addWidget(self.cue)

        bar_row = QHBoxLayout()
        bar_row.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setObjectName("thinkBar")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(6)
        self.timer = QLabel()
        self.timer.setObjectName("hint")
        bar_row.addWidget(self.bar, 1)
        bar_row.addWidget(self.timer)
        lay.addLayout(bar_row)

        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.RichText)
        lay.addWidget(self.verdict)

        self._bar_color = ""
        self.set_complexity(None)
        self.set_verdict(None)
        self.set_waiting("")

    # ---------------------------------------------------------------- API
    def set_complexity(self, c: Complexity | None) -> None:
        if c is None:
            self.level.setText("…")
            self.level.setStyleSheet("color:#8f98a8;")
            self.reasons.setText("")
            self.setToolTip("")
            return
        color = LEVEL_COLORS[c.level]
        self.level.setText(f"{c.level.value} {c.score}")
        self.level.setStyleSheet(
            f"background:{color}; color:#101410; border-radius:8px; padding:1px 8px;"
            "font-weight:700; font-size:8.5pt;")
        self.reasons.setText(c.reasons[0])
        self.setToolTip(
            "\n".join(c.reasons)
            + f"\n\nGood moves within 0.5 pawns: {c.viable}"
              f"\nBest vs 3rd-best: {c.spread:.1f}% win chance"
              f"\nLoose pieces: {c.hanging} · captures: {c.captures} · checks: {c.checks}")

    def set_cue(self, cue: PacingCue | None) -> None:
        if cue is None:
            self.cue.setText("")
            return
        icon, color = CUE_STYLE[cue.kind]
        self.cue.setText(f"<span style='color:{color}; font-weight:700'>{icon}  {cue.text}</span>")

    def set_thinking(self, elapsed_ms: int, budget_ms: int) -> None:
        self.bar.setVisible(True)
        self.timer.setVisible(True)
        ratio = elapsed_ms / max(1, budget_ms)
        self.bar.setValue(int(min(1.0, ratio / 2) * 1000))   # full bar = 2x budget
        color = "#6cbf84" if ratio <= 1 else "#d9b44a" if ratio <= 2 else "#e05a5a"
        if color != self._bar_color:
            self._bar_color = color
            self.bar.setStyleSheet(f"QProgressBar::chunk {{ background:{color}; border-radius:3px; }}")
        self.timer.setText(f"{elapsed_ms / 1000:.1f}s / ~{budget_ms / 1000:.0f}s")

    def set_waiting(self, text: str) -> None:
        self.bar.setVisible(False)
        self.timer.setVisible(False)
        if text:
            self.cue.setText(f"<span style='color:#8f98a8'>{text}</span>")

    def set_verdict(self, verdict: PacingVerdict | None) -> None:
        if verdict is None:
            self.verdict.setVisible(False)
            return
        color = VERDICT_COLORS.get(verdict.kind, "#c9ced8")
        self.verdict.setText(f"<span style='color:#8f98a8'>Last move pacing:</span> "
                             f"<span style='color:{color}'>{verdict.text}</span>")
        self.verdict.setVisible(True)
