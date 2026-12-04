"""Post-game performance report (updates live while late moves are still being graded)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from analytics.report import GameReport, takeaways
from ui.dashboard_panel import fmt
from ui.widgets.stats import QUALITY_COLORS, QualityBars, TargetBar, delta_color

PHASE_COLUMNS = ["Phase", "Moves", "Accuracy", "ACPL", "Clock used", "Avg think", "Pacing"]


def _secs(ms: int) -> str:
    return f"{ms / 1000:.1f}s" if ms else "—"


class ReportDialog(QDialog):
    history_requested = Signal()

    def __init__(self, subtitle: str, pgn_provider, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Game report")
        self.setMinimumWidth(720)
        self._pgn = pgn_provider
        self._report: GameReport | None = None
        self._extra: dict = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)

        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        self.progress = QLabel()
        self.progress.setObjectName("statusWarn")
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addWidget(self.progress)

        # ---- headline numbers -------------------------------------------
        tiles = QGridLayout()
        tiles.setSpacing(10)
        self.values: dict[str, tuple[QLabel, QLabel]] = {}
        for i, key in enumerate(("Accuracy", "Performance rating (estimate)",
                                 "Avg centipawn loss", "Time management")):
            frame = QFrame()
            frame.setObjectName("statTile")
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(10, 8, 10, 8)
            cap = QLabel(key)
            cap.setObjectName("statCaption")
            val = QLabel("—")
            val.setObjectName("statBig")
            note = QLabel()
            note.setObjectName("statNote")
            note.setWordWrap(True)
            fl.addWidget(cap)
            fl.addWidget(val)
            fl.addWidget(note)
            tiles.addWidget(frame, 0, i)
            self.values[key] = (val, note)
        lay.addLayout(tiles)
        self.target_bar = TargetBar()
        lay.addWidget(self.target_bar)

        # ---- quality + takeaways ----------------------------------------
        mid = QHBoxLayout()
        mid.setSpacing(18)
        qcol = QVBoxLayout()
        qtitle = QLabel("Move quality")
        qtitle.setObjectName("fieldTitle")
        self.quality = QualityBars()
        qcol.addWidget(qtitle)
        qcol.addWidget(self.quality)
        qcol.addStretch(1)
        mid.addLayout(qcol, 1)
        tcol = QVBoxLayout()
        ttitle = QLabel("Takeaways")
        ttitle.setObjectName("fieldTitle")
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.RichText)
        self.notes.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        tcol.addWidget(ttitle)
        tcol.addWidget(self.notes, 1)
        mid.addLayout(tcol, 1)
        lay.addLayout(mid)

        # ---- phase table ------------------------------------------------
        ptitle = QLabel("By game phase")
        ptitle.setObjectName("fieldTitle")
        lay.addWidget(ptitle)
        self.table = QTableWidget(3, len(PHASE_COLUMNS))
        self.table.setHorizontalHeaderLabels(PHASE_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + 3 * 28 + 4)
        for r in range(3):
            self.table.setRowHeight(r, 28)
        lay.addWidget(self.table)

        mtitle = QLabel("Key moments")
        mtitle.setObjectName("fieldTitle")
        self.moments = QLabel()
        self.moments.setWordWrap(True)
        self.moments.setTextFormat(Qt.RichText)
        lay.addWidget(mtitle)
        lay.addWidget(self.moments)

        # ---- buttons ----------------------------------------------------
        buttons = QHBoxLayout()
        self.export_btn = QPushButton("Export report…")
        self.pgn_btn = QPushButton("Save PGN…")
        self.history_btn = QPushButton("Session history…")
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("primary")
        self.close_btn.setDefault(True)
        for b in (self.export_btn, self.pgn_btn, self.history_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        lay.addLayout(buttons)
        self.export_btn.clicked.connect(self._export)
        self.pgn_btn.clicked.connect(self._save_pgn)
        self.history_btn.clicked.connect(self.history_requested.emit)
        self.close_btn.clicked.connect(self.accept)

    # ---------------------------------------------------------------- API
    def set_report(self, report: GameReport, extra: dict | None = None) -> None:
        self._report = report
        self._extra = extra or {}
        if report.result is not None:
            self.title.setText(f"{report.outcome_text()} — {report.result.describe()}")
        else:
            self.title.setText("Report so far (game in progress)")
        if not report.complete:
            self.progress.setText(f"Grading {report.moves - report.graded} more move(s)…")
        elif report.reviewing:
            done, total = report.review_progress
            self.progress.setText(f"Full game review in progress — re-checking every move "
                                  f"deeper ({done}/{total} positions). The numbers below update "
                                  "as it goes.")
        else:
            self.progress.setText("")
        self.progress.setWordWrap(True)
        self.progress.setVisible(bool(self.progress.text()))

        val, note = self.values["Accuracy"]
        val.setText(fmt(report.accuracy, "%"))
        delta = report.accuracy_delta
        note.setText(f"target {report.target_accuracy}%" if delta is None else
                     f"<span style='color:{delta_color(delta)}'>{delta:+.1f}</span>"
                     f" vs target {report.target_accuracy}%")
        self.target_bar.set_values(report.accuracy, report.target_accuracy)

        val, note = self.values["Performance rating (estimate)"]
        if report.elo is None:
            val.setText("—")
            note.setText("Not enough graded moves yet.")
        else:
            val.setText(report.elo.text())
            parts = [f"{report.elo.confidence} confidence", f"target {report.target_elo}"]
            note.setText(" · ".join(parts) + "<br>Rough estimate from accuracy"
                         + (" and result vs the bot." if report.elo.from_result else ".")
                         + " Not an official rating.")
        val, note = self.values["Avg centipawn loss"]
        val.setText(fmt(report.acpl, digits=0))
        note.setText("per move, lower is better")
        val, note = self.values["Time management"]
        val.setText(fmt(report.efficiency, "/100", digits=0))
        pc = report.pacing_counts
        note.setText(f"{pc.get('well paced', 0)} well paced · {pc.get('impulsive', 0)} rushed · "
                     f"{pc.get('overthought', 0)} slow<br>Thinking time {_secs(report.total_think_ms)}")

        self.quality.set_counts(report.quality_counts)
        self.notes.setText("".join(f"<p style='margin:0 0 6px 0'>• {n}</p>" for n in takeaways(report)))

        for r, p in enumerate(report.phases):
            cells = [p.phase.value, str(p.moves) if p.moves else "—", fmt(p.accuracy, "%"),
                     fmt(p.acpl, digits=0),
                     f"{_secs(p.think_ms)} ({p.time_share * 100:.0f}%)" if p.think_ms else "—",
                     _secs(p.avg_think_ms), fmt(p.efficiency, "/100", digits=0)]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignLeft if c == 0 else Qt.AlignRight))
                self.table.setItem(r, c, item)

        if report.key_moments:
            rows = []
            for m in report.key_moments:
                color = QUALITY_COLORS[m.quality]
                rows.append(f"{m.move_number}{m.san} — <span style='color:{color}'>{m.quality.value}"
                            f"</span> (−{m.win_loss:.0f}% win chance); best was <b>{m.best_san}</b>")
            self.moments.setText("<br>".join(rows))
        else:
            self.moments.setText("<span style='color:#8f98a8'>No inaccuracies, mistakes or "
                                 "blunders — nice.</span>")
        self._fit_height()

    def _fit_height(self) -> None:
        """Word-wrapped labels need height-for-width; never let them squash the charts."""
        lay = self.layout()
        lay.activate()
        needed = lay.totalHeightForWidth(max(self.width(), self.minimumWidth()))
        if needed > 0:
            self.setMinimumHeight(needed)
            if self.height() < needed:
                self.resize(self.width(), needed)

    def report_dict(self) -> dict:
        assert self._report is not None
        return {**self._extra, **self._report.to_dict(), "takeaways": takeaways(self._report)}

    # ------------------------------------------------------------ actions
    def _default_path(self, suffix: str) -> str:
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        return str(Path(docs) / f"training_report_{datetime.now():%Y%m%d_%H%M}{suffix}")

    def _export(self) -> None:
        if self._report is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export report", self._default_path(".json"),
                                              "JSON (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.report_dict(), indent=2, ensure_ascii=False),
                                  encoding="utf-8")

    def _save_pgn(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save PGN", self._default_path(".pgn"),
                                              "PGN (*.pgn)")
        if path:
            Path(path).write_text(self._pgn() + "\n", encoding="utf-8")
