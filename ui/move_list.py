"""Two-column SAN move list. Clicking a move emits the ply to review."""
from __future__ import annotations

from collections.abc import Sequence

import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from core.game import MoveRecord
from ui.theme import TOKENS


class MoveListWidget(QTableWidget):
    ply_selected = Signal(int)      # 1-based ply

    def __init__(self, parent=None) -> None:
        super().__init__(0, 3, parent)
        self.setHorizontalHeaderLabels(["#", "White", "Black"])
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setFocusPolicy(Qt.NoFocus)     # arrow keys belong to game navigation
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.setColumnWidth(0, 44)
        self._ply_cells: dict[tuple[int, int], int] = {}
        self._offset = 0
        self.cellClicked.connect(self._on_click)

    def set_moves(self, records: Sequence[MoveRecord], root: chess.Board,
                  prefix_plies: int = 0) -> None:
        self._offset = 0 if root.turn == chess.WHITE else 1
        total = len(records) + self._offset
        self.setRowCount((total + 1) // 2)
        self._ply_cells.clear()
        muted = QColor(TOKENS["muted"])

        for row in range(self.rowCount()):
            num = QTableWidgetItem(f"{root.fullmove_number + row}.")
            num.setForeground(muted)
            num.setFlags(Qt.ItemIsEnabled)
            self.setItem(row, 0, num)
            for col in (1, 2):
                self.setItem(row, col, QTableWidgetItem(""))
        if self._offset:
            self.item(0, 1).setText("…")
            self.item(0, 1).setFlags(Qt.ItemIsEnabled)

        for i, record in enumerate(records):
            pos = i + self._offset
            row, col = pos // 2, 1 + pos % 2
            item = self.item(row, col)
            item.setText(record.san)
            if record.ply <= prefix_plies:
                item.setForeground(muted)       # history loaded from PGN
                item.setToolTip("From loaded PGN")
            self._ply_cells[(row, col)] = record.ply

    def set_current(self, ply: int) -> None:
        self.clearSelection()
        if ply <= 0:
            self.scrollToTop()
            return
        pos = ply - 1 + self._offset
        item = self.item(pos // 2, 1 + pos % 2)
        if item is not None:
            item.setSelected(True)
            self.scrollToItem(item)

    def _on_click(self, row: int, col: int) -> None:
        ply = self._ply_cells.get((row, col))
        if ply is not None:
            self.ply_selected.emit(ply)
