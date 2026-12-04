"""Coaching panel: up to four candidate tiers + a verdict on your last move."""
from __future__ import annotations

import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from analytics.classify import Candidate, MoveJudgement, Quality

BADGE_COLORS = {
    "Brilliant": "#3fb8c4", "Best": "#6cbf84", "Good": "#9cc26a",
    "OK": "#d9b44a", "Inaccuracy": "#e3884a",
}
QUALITY_COLORS = {
    Quality.BRILLIANT: "#3fb8c4", Quality.BEST: "#6cbf84", Quality.EXCELLENT: "#7fc77a",
    Quality.GOOD: "#9cc26a", Quality.INACCURACY: "#d9b44a", Quality.MISTAKE: "#e3884a",
    Quality.BLUNDER: "#e05a5a",
}


def white_pov_text(line_cp: int, line_mate: int | None, turn: chess.Color) -> str:
    sign = 1 if turn == chess.WHITE else -1
    if line_mate is not None:
        return f"#{line_mate * sign}"
    return f"{line_cp * sign / 100:+.2f}"


def _pill(text: str, color: str) -> QLabel:
    pill = QLabel(text)
    pill.setAlignment(Qt.AlignCenter)
    pill.setStyleSheet(
        f"background:{color}; color:#101410; border-radius:8px; padding:1px 8px;"
        "font-weight:700; font-size:8.5pt;")
    return pill


class CandidateRow(QFrame):
    hovered = Signal(object)        # Candidate | None

    def __init__(self, candidate: Candidate, turn: chess.Color, target_accuracy: int,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.candidate = candidate
        self.setObjectName("candidateTarget" if candidate.is_target else "candidateRow")
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(_pill(candidate.badge, BADGE_COLORS.get(candidate.badge, "#999")))
        san = QLabel(candidate.line.san)
        san.setObjectName("candidateSan")
        top.addWidget(san)
        if candidate.is_target:
            target = QLabel(f"◎ {target_accuracy}% pace")
            target.setObjectName("targetChip")
            target.setToolTip("A move of this quality keeps you on pace for your "
                              f"{target_accuracy}% accuracy benchmark.")
            top.addWidget(target)
        top.addStretch(1)
        line = candidate.line
        evaluation = QLabel(white_pov_text(line.cp, line.mate, turn))
        evaluation.setObjectName("candidateEval")
        top.addWidget(evaluation)
        lay.addLayout(top)

        why = QLabel(candidate.explanation)
        why.setObjectName("hint")
        why.setWordWrap(True)
        lay.addWidget(why)
        self.setToolTip(f"{line.pv_san}\nWin chance lost vs best: {candidate.win_loss:.1f}%")

    def enterEvent(self, _event) -> None:  # noqa: N802
        self.hovered.emit(self.candidate)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self.hovered.emit(None)


class CoachPanel(QFrame):
    candidate_hovered = Signal(object)     # Candidate | None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("coachPanel")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(6)

        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.RichText)
        self._lay.addWidget(self.verdict)

        header = QLabel("Candidate moves")
        header.setObjectName("fieldTitle")
        self._lay.addWidget(header)
        self.message = QLabel()
        self.message.setObjectName("hint")
        self.message.setWordWrap(True)
        self._lay.addWidget(self.message)

        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(4)
        self._lay.addLayout(self._rows_box)
        self.rows: list[CandidateRow] = []
        self.set_judgement(None)

    def _clear_rows(self) -> None:
        for row in self.rows:
            # Keep the Qt parent: Qt then deletes the row on the GUI thread. Detaching it
            # (setParent(None)) handed it to Python, and if the cyclic GC happened to run
            # on an engine thread the widget was destroyed there -> access violation.
            self._rows_box.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = []
        self.candidate_hovered.emit(None)

    def set_message(self, text: str) -> None:
        self._clear_rows()
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def set_candidates(self, candidates: list[Candidate], turn: chess.Color,
                       target_accuracy: int) -> None:
        self._clear_rows()
        self.message.setVisible(not candidates)
        self.message.setText("" if candidates else "No candidates for this position.")
        for candidate in candidates:
            row = CandidateRow(candidate, turn, target_accuracy)
            row.hovered.connect(self.candidate_hovered.emit)
            self._rows_box.addWidget(row)
            self.rows.append(row)

    def set_judgement(self, judgement: MoveJudgement | None) -> None:
        if judgement is None:
            self.verdict.setVisible(False)
            return
        color = QUALITY_COLORS[judgement.quality]
        text = (f"Your last move <b>{judgement.san}</b>: "
                f"<span style='color:{color}; font-weight:700'>{judgement.quality.value}</span>"
                f" · {judgement.accuracy:.0f}% accuracy")
        if judgement.best_move is not None and judgement.quality not in (
                Quality.BEST, Quality.BRILLIANT):
            text += f"<br><span style='color:#8f98a8'>Best was {judgement.best_san} "\
                    f"(−{judgement.win_loss:.1f}% win chance)</span>"
        self.verdict.setText(text)
        self.verdict.setVisible(True)
