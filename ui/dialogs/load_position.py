"""Paste a FEN or PGN (auto-detected) to load a drill mid-session."""
from __future__ import annotations

import chess
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from core.positions import PositionError, describe, parse_any
from ui.widgets import set_status


class LoadPositionDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Load position")
        self.resize(520, 300)
        self._board: chess.Board | None = None

        layout = QVBoxLayout(self)
        intro = QLabel("Paste a FEN (one line) or a PGN. Play continues from the final position.")
        intro.setObjectName("hint")
        intro.setWordWrap(True)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(
            "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3\n\n"
            "or\n\n1. e4 e5 2. Nf3 Nc6"
        )
        self.status = QLabel()
        self.status.setWordWrap(True)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        paste = QPushButton("Paste")
        self.buttons.addButton(paste, QDialogButtonBox.ActionRole)
        paste.clicked.connect(lambda: self.edit.setPlainText(QGuiApplication.clipboard().text()))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout.addWidget(intro)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)

        self.edit.textChanged.connect(self._validate)
        self._validate()

    def _validate(self) -> None:
        text = self.edit.toPlainText()
        ok_button = self.buttons.button(QDialogButtonBox.Ok)
        if not text.strip():
            self._board = None
            set_status(self.status, "hint", "Waiting for input…")
            ok_button.setEnabled(False)
            return
        try:
            board, kind = parse_any(text)
        except PositionError as exc:
            self._board = None
            set_status(self.status, "error", f"✗ {exc}")
            ok_button.setEnabled(False)
            return
        self._board = board
        set_status(self.status, "ok", f"✓ {kind}: {describe(board)}")
        ok_button.setEnabled(True)

    def board(self) -> chess.Board | None:
        return self._board
