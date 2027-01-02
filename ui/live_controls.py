"""Controls you can use during a game: which arrows show, playing style, openings, board reset.

The same widget sits in the floating side panel (compact) and on the Screen Practice page.
"""
from __future__ import annotations

import chess
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from analytics.classify import Quality
from analytics.premove import PREMOVE_COLOR, MatePlan
from analytics.screen_insight import COLORS, RECOMMENDED
from analytics.style import STYLES, get_style
from core import repertoire
from core.settings import OverlaySettings
from engine.maia import NETS, net_for

ARROW_CHIPS = (("arrow_recommended", RECOMMENDED, "Your move"), ("arrow_best", Quality.BEST, "Best"),
               ("arrow_excellent", Quality.EXCELLENT, "Excellent"), ("arrow_good", Quality.GOOD, "Good"),
               ("arrow_inaccuracy", Quality.INACCURACY, "Inaccuracy"),
               ("arrow_mistake", Quality.MISTAKE, "Mistake"), ("arrow_blunder", Quality.BLUNDER, "Blunder"))


def _chip(text: str, color: str, tip: str) -> QPushButton:
    chip = QPushButton(text)
    chip.setCheckable(True)
    chip.setToolTip(tip)
    chip.setCursor(Qt.PointingHandCursor)
    chip.setStyleSheet(
        f"QPushButton{{background:transparent; color:#e7e9ee; border:1px solid {color}; border-radius:5px;"
        " padding:4px 2px; font-size:9pt; font-weight:600}"
        f"QPushButton:checked{{background:{color}; color:#101410}}"
        "QPushButton:focus{border:2px solid #ffffff}"
        "QPushButton:disabled{background:transparent; color:#66707c; border-color:#3a4450}")
    return chip


class _Picker(QComboBox):
    def wheelEvent(self, event):
        event.ignore()                # scrolling the page must not change the style or opening


class LiveControls(QWidget):
    changed = Signal(dict)            # {OverlaySettings field or "target_elo": new value}
    premoves_requested = Signal()     # the "Mate in N" pop-up was clicked
    reset_requested = Signal()
    turn_requested = Signal()

    def __init__(self, parent=None, *, compact: bool = False):
        super().__init__(parent)
        self.compact = compact
        self.color = chess.WHITE
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        self.mate_btn = QPushButton()          # pops up when a mate can be premoved for certain
        self.mate_btn.setCursor(Qt.PointingHandCursor)
        self.mate_btn.setStyleSheet(
            f"QPushButton{{background:{PREMOVE_COLOR}; color:#101410; border:0; border-radius:6px;"
            " padding:9px; font-size:13pt; font-weight:700}"
            "QPushButton:focus{border:2px solid #ffffff}")
        self.mate_btn.clicked.connect(self.premoves_requested)
        self.mate_text = QLabel()
        self.mate_text.setWordWrap(True)
        self.mate_text.setStyleSheet(f"color:#f1f4f7; font-size:11pt; padding:4px 6px;"
                                     f" border-left:4px solid {PREMOVE_COLOR}")
        layout.addWidget(self.mate_btn)
        layout.addWidget(self.mate_text)
        self.rest = QWidget()                  # everything but the pop-up
        layout.addWidget(self.rest)
        layout = QVBoxLayout(self.rest)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.set_mate(None, False)

        grid = QGridLayout()
        grid.setSpacing(4)
        self.chips: dict[str, QPushButton] = {}
        rows = [("show_arrows", "#f1f4f7", "All arrows", "Show or hide every arrow")]
        rows += [(name, COLORS[kind], text, f"Show or hide the {text.lower()} arrow")
                 for name, kind, text in ARROW_CHIPS]
        rows += [("arrows_on_opponent_turn", "#b4bdc9", "Their turn", "Also show arrows on the opponent's turn")]
        for i, (name, color, text, tip) in enumerate(rows):
            chip = _chip(text, color, tip)
            chip.clicked.connect(lambda on, n=name: self.changed.emit({n: on}))
            self.chips[name] = chip
            grid.addWidget(chip, i // 5, i % 5)
        layout.addLayout(grid)

        buttons = QHBoxLayout()
        self.reset_btn = QPushButton("Reset board")
        self.reset_btn.setToolTip("Position wrong? Forget it and read the board from the screen again. "
                                  "Your accuracy and clock are kept.")
        self.turn_btn = QPushButton("Switch turn")
        self.turn_btn.setToolTip("Pieces right but the wrong side to move? This swaps whose turn it is.")
        self.reset_btn.clicked.connect(self.reset_requested)
        self.turn_btn.clicked.connect(self.turn_requested)
        buttons.addWidget(self.reset_btn)
        buttons.addWidget(self.turn_btn)
        layout.addLayout(buttons)

        self.more_btn = QPushButton()          # compact: folds the pickers, shows what is chosen
        self.more_btn.setCheckable(True)
        self.more_btn.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.more_btn.setVisible(compact)
        self.more_btn.clicked.connect(self._refresh_rows)
        layout.addWidget(self.more_btn)

        pickers = QGridLayout()
        pickers.setSpacing(5)
        pickers.setColumnStretch(1, 1)
        self.combos: dict[str, QComboBox] = {}
        self.labels: dict[str, QLabel] = {}
        self._add_picker(pickers, "target_elo", "Your Elo",
                         [(f"{n}" + (" or lower" if n == NETS[0] else " or higher" if n == NETS[-1] else ""), n)
                          for n in NETS])
        self.combos["target_elo"].setToolTip(
            "Suggestions follow what real players of this rating play (Lichess ratings, which usually "
            "run higher than Chess.com's). Suggestions feel too weak? Pick a higher number.")
        self._add_picker(pickers, "style", "Playing style",
                         [(f"{s.name}: {s.summary}", s.key) for s in STYLES])
        for slot, title in repertoire.SLOTS.items():
            self._add_picker(pickers, slot, title, [("Any opening", repertoire.ANY)]
                             + [(f"{o.name} ({o.kind})", o.key) for o in repertoire.for_slot(slot)])
        layout.addLayout(pickers)
        self.set_state(OverlaySettings(), chess.WHITE, 1500)

    def _add_picker(self, grid: QGridLayout, name: str, title: str, items) -> None:
        label, combo = QLabel(title), _Picker()
        combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)      # long names must not widen the panel
        combo.setAccessibleName(title)
        for text, key in items:
            combo.addItem(text, key)
        combo.setMaxVisibleItems(16)
        combo.activated.connect(lambda _i, n=name, c=combo: self.changed.emit({n: c.currentData()}))
        row = len(self.combos)
        grid.addWidget(label, row, 0)
        grid.addWidget(combo, row, 1)
        self.labels[name], self.combos[name] = label, combo

    def set_mate(self, plan: MatePlan | None, shown: bool, note: str = "", mated: bool = False) -> None:
        """Pop up "Mate in N"; ``shown`` = its arrows are on and the rest of the panel is put away."""
        self.mate_btn.setVisible(plan is not None or shown)
        self.mate_text.setVisible(shown)
        self.rest.setVisible(not (shown and self.compact))
        title = f"♛ Mate in {plan.mate_in}" if plan is not None else "♛ Checkmate!" if mated else "♛ Your mate"
        self.mate_btn.setText(f"{title}  ·  {'click to go back' if shown else 'show me'}")
        self.mate_text.setText(" ".join(t for t in (note, plan.describe() if plan else "") if t))

    def set_state(self, s: OverlaySettings, color: chess.Color, elo: int) -> None:
        """Show the current settings (signals only fire for clicks, so this never echoes)."""
        self.color = color
        for name, chip in self.chips.items():
            chip.setChecked(getattr(s, name))
            chip.setEnabled(name == "show_arrows" or s.show_arrows)
        for name, combo in self.combos.items():
            value = net_for(elo) if name == "target_elo" else getattr(s, name)
            combo.setCurrentIndex(max(0, combo.findData(value)))
        slots = [n for n in repertoire.SLOTS if (n == repertoire.WHITE) == (color == chess.WHITE)]
        chosen = [o.name for n in slots for o in repertoire.for_slot(n) if o.key == getattr(s, n)]
        self._summary = f"{net_for(elo)} Elo · {get_style(s.style).name} · {' / '.join(chosen) or 'Any opening'}"
        self._refresh_rows()

    def _refresh_rows(self, *_args) -> None:
        """Compact: pickers only when unfolded, and only the openings for the side you play."""
        is_open = not self.compact or self.more_btn.isChecked()
        self.more_btn.setText(f"{self._summary}  {'▴' if is_open else '▾'}")
        self.more_btn.setToolTip("Your Elo, playing style and openings: " + self._summary)
        for name, combo in self.combos.items():
            mine = name not in repertoire.SLOTS or (name == repertoire.WHITE) == (self.color == chess.WHITE)
            show = is_open and (mine or not self.compact)
            combo.setVisible(show)
            self.labels[name].setVisible(show)
