"""Session history browser with CSV / JSON / PGN export."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.history import HistoryStore, summarize

COLUMNS = [("Date", "date"), ("Result", "outcome"), ("Color", "player_color"),
           ("Bot", "bot_elo"), ("Time", "time_control"), ("Moves", "moves"),
           ("Accuracy", "accuracy"), ("Target", "target_accuracy"), ("ACPL", "acpl"),
           ("Perf. (est.)", "projected_elo_estimate"), ("Time mgmt", "time_management_efficiency")]


def _cell(entry: dict, key: str) -> str:
    value = entry.get(key)
    if value is None:
        return "—"
    if key == "date":
        try:
            return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return str(value)
    if key in ("accuracy", "target_accuracy"):
        return f"{value:.1f}%" if isinstance(value, float) else f"{value}%"
    if key == "projected_elo_estimate":
        return f"≈{value}"
    if key == "player_color":
        return str(value).capitalize()
    if isinstance(value, float):
        return f"{value:.0f}"
    return str(value)


class HistoryDialog(QDialog):
    def __init__(self, store: HistoryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Session history")
        self.resize(940, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        title = QLabel("Session history")
        title.setObjectName("pageTitle")
        self.summary = QLabel()
        self.summary.setObjectName("pageSubtitle")
        lay.addWidget(title)
        lay.addWidget(self.summary)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([c for c, _ in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.csv_btn = QPushButton("Export CSV…")
        self.json_btn = QPushButton("Export JSON…")
        self.pgn_btn = QPushButton("Export PGNs…")
        self.delete_btn = QPushButton("Delete selected")
        close = QPushButton("Close")
        close.setObjectName("primary")
        for b in (self.csv_btn, self.json_btn, self.pgn_btn, self.delete_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(close)
        lay.addLayout(buttons)
        self.csv_btn.clicked.connect(lambda: self._export("CSV (*.csv)", ".csv", HistoryStore.export_csv))
        self.json_btn.clicked.connect(lambda: self._export("JSON (*.json)", ".json", HistoryStore.export_json))
        self.pgn_btn.clicked.connect(lambda: self._export("PGN (*.pgn)", ".pgn", HistoryStore.export_pgn))
        self.delete_btn.clicked.connect(self._delete)
        close.clicked.connect(self.accept)
        self.reload()

    def reload(self) -> None:
        self.entries = list(reversed(self.store.load()))      # newest first
        s = summarize(self.entries)
        if not self.entries:
            self.summary.setText("No games yet — finished games are saved here automatically.")
        else:
            parts = [f"{s['games']} games", f"{s['wins']}W / {s['draws']}D / {s['losses']}L"]
            if s["avg_accuracy"] is not None:
                parts.append(f"avg accuracy {s['avg_accuracy']}%")
            if s["avg_efficiency"] is not None:
                parts.append(f"avg time mgmt {s['avg_efficiency']:.0f}/100")
            if s["recent_elo"] is not None:
                parts.append(f"recent perf. ≈{s['recent_elo']} (estimate)")
            self.summary.setText(" · ".join(parts))
        self.table.setRowCount(len(self.entries))
        for r, entry in enumerate(self.entries):
            for c, (_, key) in enumerate(COLUMNS):
                item = QTableWidgetItem(_cell(entry, key))
                item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignLeft if c < 3 else Qt.AlignRight))
                self.table.setItem(r, c, item)
        for b in (self.csv_btn, self.json_btn, self.pgn_btn, self.delete_btn):
            b.setEnabled(bool(self.entries))

    def _export(self, filt: str, suffix: str, writer) -> None:
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        default = Path(docs) / f"training_history_{datetime.now():%Y%m%d}{suffix}"
        path, _ = QFileDialog.getSaveFileName(self, "Export history", str(default), filt)
        if path:
            writer(list(reversed(self.entries)), Path(path))     # oldest first in files

    def _delete(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            return
        if QMessageBox.question(self, "Delete", f"Delete {len(rows)} game(s) from history?") \
                != QMessageBox.Yes:
            return
        for r in rows:
            self.store.delete(self.entries[r].get("id"))
        self.reload()
