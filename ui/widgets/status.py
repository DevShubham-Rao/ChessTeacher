from __future__ import annotations

from PySide6.QtWidgets import QLabel

_NAMES = {"ok": "statusOk", "warn": "statusWarn", "error": "statusError", "hint": "hint"}


def set_status(label: QLabel, level: str, text: str) -> None:
    """level: ok | warn | error | hint. Re-polishes so the QSS object-name rule applies."""
    label.setObjectName(_NAMES.get(level, "hint"))
    label.setText(text)
    label.style().unpolish(label)
    label.style().polish(label)
