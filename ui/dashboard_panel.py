"""Live performance dashboard (the "Stats" tab next to the coach)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from analytics.report import GameReport, Phase
from ui.widgets.stats import QualityBars, TargetBar, delta_color


def fmt(value, suffix: str = "", digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}{suffix}" if isinstance(value, float) else f"{value}{suffix}"


def _tile(title: str) -> tuple[QFrame, QLabel, QLabel]:
    frame = QFrame()
    frame.setObjectName("statTile")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(8, 6, 8, 6)
    lay.setSpacing(0)
    caption = QLabel(title)
    caption.setObjectName("statCaption")
    value = QLabel("—")
    value.setObjectName("statValue")
    note = QLabel("")
    note.setObjectName("statNote")
    lay.addWidget(caption)
    lay.addWidget(value)
    lay.addWidget(note)
    return frame, value, note


class DashboardPanel(QWidget):
    report_requested = Signal()
    history_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel("Accuracy")
        title.setObjectName("fieldTitle")
        self.accuracy = QLabel("—")
        self.accuracy.setObjectName("statBig")
        self.delta = QLabel()
        self.delta.setObjectName("hint")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.accuracy)
        head.addWidget(self.delta)
        lay.addLayout(head)
        self.target_bar = TargetBar()
        lay.addWidget(self.target_bar)

        grid = QGridLayout()
        grid.setSpacing(6)
        t1, self.elo, self.elo_note = _tile("Perf. rating (estimate)")
        t2, self.acpl, self.acpl_note = _tile("Avg centipawn loss")
        t3, self.efficiency, self.eff_note = _tile("Time management")
        t4, self.graded, self.graded_note = _tile("Moves graded")
        for i, t in enumerate((t1, t2, t3, t4)):
            grid.addWidget(t, i // 2, i % 2)
        lay.addLayout(grid)

        self.quality = QualityBars(compact=True)
        lay.addWidget(self.quality)

        phase_box = QGridLayout()
        phase_box.setHorizontalSpacing(10)
        phase_box.setVerticalSpacing(2)
        for c, text in enumerate(("Phase", "Moves", "Accuracy", "Clock used")):
            h = QLabel(text)
            h.setObjectName("statCaption")
            phase_box.addWidget(h, 0, c, alignment=Qt.AlignLeft if c == 0 else Qt.AlignRight)
        self.phase_cells: dict[Phase, list[QLabel]] = {}
        for r, phase in enumerate(Phase, start=1):
            cells = [QLabel(phase.value)] + [QLabel("—") for _ in range(3)]
            for c, cell in enumerate(cells):
                phase_box.addWidget(cell, r, c, alignment=Qt.AlignLeft if c == 0 else Qt.AlignRight)
            self.phase_cells[phase] = cells
        lay.addLayout(phase_box)

        buttons = QHBoxLayout()
        self.report_btn = QPushButton("Full report…")
        self.history_btn = QPushButton("History…")
        for b in (self.report_btn, self.history_btn):
            b.setObjectName("compact")
            buttons.addWidget(b)
        self.report_btn.clicked.connect(self.report_requested.emit)
        self.history_btn.clicked.connect(self.history_requested.emit)
        lay.addLayout(buttons)
        lay.addStretch(1)
        self.set_report(None)

    def set_report(self, report: GameReport | None) -> None:
        if report is None:
            self.accuracy.setText("—")
            self.delta.setText("")
            self.target_bar.set_values(None, 80)
            for label in (self.elo, self.acpl, self.efficiency, self.graded):
                label.setText("—")
            for note in (self.elo_note, self.acpl_note, self.eff_note, self.graded_note):
                note.setText("")
            self.quality.set_counts({})
            for cells in self.phase_cells.values():
                for cell in cells[1:]:
                    cell.setText("—")
            self.report_btn.setEnabled(False)
            return

        self.report_btn.setEnabled(report.moves > 0)
        delta = report.accuracy_delta
        self.accuracy.setText(fmt(report.accuracy, "%"))
        if delta is None:
            self.delta.setText(f"target {report.target_accuracy}%")
        else:
            sign = "▲ +" if delta >= 0 else "▼ "
            self.delta.setText(f"<span style='color:{delta_color(delta)}'>{sign}{delta:.1f}</span>"
                               f" vs {report.target_accuracy}%")
        self.target_bar.set_values(report.accuracy, report.target_accuracy)
        self.target_bar.setToolTip(f"Your accuracy vs your {report.target_accuracy}% target")

        if report.elo is None:
            self.elo.setText("—")
            self.elo_note.setText(f"target {report.target_elo}")
        else:
            self.elo.setText(report.elo.text())
            self.elo_note.setText(f"{report.elo.confidence} confidence · target {report.target_elo}")
        self.elo.setToolTip(
            "A rough estimate from your accuracy (and the result vs the bot once the game "
            f"ends). Not an official rating.\nYour {report.target_elo} target ≈ "
            f"{report.accuracy_for_target_elo:.0f}% accuracy on this scale.")
        self.acpl.setText(fmt(report.acpl, digits=0))
        self.acpl_note.setText("lower is better")
        self.efficiency.setText(fmt(report.efficiency, "/100", digits=0))
        pc = report.pacing_counts
        self.eff_note.setText(f"{pc.get('impulsive', 0)} rushed · {pc.get('overthought', 0)} slow"
                              if report.efficiency is not None else "")
        self.graded.setText(f"{report.graded}/{report.moves}")
        if report.reviewing:
            done, total = report.review_progress
            self.graded_note.setText(f"deep review {done}/{total}")
        elif not report.complete:
            self.graded_note.setText("grading…")
        else:
            self.graded_note.setText("deep review done ✓" if report.review_progress else "")
        self.quality.set_counts(report.quality_counts)

        for stats in report.phases:
            cells = self.phase_cells[stats.phase]
            cells[1].setText(str(stats.moves) if stats.moves else "—")
            cells[2].setText(fmt(stats.accuracy, "%"))
            cells[3].setText(f"{stats.time_share * 100:.0f}%" if stats.think_ms else "—")
