"""Pre-game configuration screen."""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core import openings
from core.paths import find_stockfish
from core.positions import PositionError, describe, parse_fen, parse_pgn
from core.settings import (
    ACCURACY_MAX,
    ACCURACY_MIN,
    ELO_MAX,
    ELO_MIN,
    ELO_STEP,
    STOCKFISH_UCI_ELO_FLOOR,
    TIME_CONTROL_PRESETS,
    EngineSettings,
    HOTKEYS,
    InfoPlacement,
    OverlaySettings,
    PlayerColor,
    SessionConfig,
    StartMode,
    TimeControl,
    elo_band,
)
from analytics.classify import Quality
from analytics.screen_insight import COLORS as INSIGHT_COLORS
from analytics.screen_insight import RECOMMENDED
from engine.probe import EngineInfo, probe_engine
from ui.screen_overlay import PREVIEW_SIZE, overlay_preview
from ui.widgets import Card, LabeledSlider, SegmentedControl, set_status
from ui.workers import FunctionWorker

CUSTOM_TC = "Custom"


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setWordWrap(True)
    return lbl


def _field_title(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("fieldTitle")
    return lbl


class SetupScreen(QWidget):
    start_requested = Signal(object)       # SessionConfig
    engine_status = Signal(str, str)       # (level, message) for the status bar

    def __init__(self, initial: SessionConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fen_text = ""
        self._pgn_text = ""
        self._syncing_tc = False
        self._probe_worker: FunctionWorker | None = None

        self._validate_timer = QTimer(self, singleShot=True, interval=250)
        self._validate_timer.timeout.connect(self._validate_position)

        self._overlay_base = initial.overlay
        self._build()
        self.set_config(initial)
        # Re-detect when unset or stale (the packaged .exe unpacks the bundled
        # engine to a new temp folder on every launch).
        saved = self.engine_path.text().strip()
        if not saved or not Path(saved).is_file():
            self._auto_detect_engine(quiet=True)

    # ================================================================ build
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(18)

        title = QLabel("New Sparring Session")
        title.setObjectName("pageTitle")
        subtitle = QLabel(
            "Play a local training game against a strength-limited Stockfish bot. "
            "Your benchmarks are used to grade your play and drive coaching."
        )
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        columns = QHBoxLayout()
        columns.setSpacing(18)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(18)
        right.setSpacing(18)
        left.addWidget(self._build_opponent_card())
        left.addWidget(self._build_benchmark_card())
        left.addWidget(self._build_game_card())
        left.addStretch(1)
        right.addWidget(self._build_coaching_card())
        right.addWidget(self._build_overlay_card())
        right.addWidget(self._build_position_card())
        right.addWidget(self._build_engine_card())
        right.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        root.addLayout(columns, 1)

        footer = QHBoxLayout()
        self.reset_btn = QPushButton("Reset to defaults")
        self.reset_btn.clicked.connect(self._reset_defaults)
        self.start_btn = QPushButton("Start Session  ▶")
        self.start_btn.setObjectName("primary")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._on_start)
        footer.addWidget(self.reset_btn)
        footer.addStretch(1)
        footer.addWidget(self.start_btn)
        root.addLayout(footer)

    def _build_opponent_card(self) -> Card:
        card = Card("Opponent", "How strong the sparring bot plays.")
        self.bot_elo = LabeledSlider(
            "Bot strength", ELO_MIN, ELO_MAX, ELO_STEP, " Elo", describe=self._describe_bot
        )
        card.body.addWidget(self.bot_elo)
        return card

    def _build_benchmark_card(self) -> Card:
        card = Card("Your Benchmarks", "Targets your live performance is measured against.")
        self.target_elo = LabeledSlider(
            "Target Elo", ELO_MIN, ELO_MAX, ELO_STEP, " Elo", describe=elo_band
        )
        self.target_accuracy = LabeledSlider(
            "Target accuracy", ACCURACY_MIN, ACCURACY_MAX, 1, " %",
            describe=lambda v: f"Coaching marks the candidate tier that matches ~{v}% accuracy",
        )
        card.body.addWidget(self.target_elo)
        card.body.addWidget(self.target_accuracy)
        return card

    def _build_game_card(self) -> Card:
        card = Card("Game")
        card.body.addWidget(_field_title("Play as"))
        self.color = SegmentedControl(
            [(PlayerColor.WHITE.value, "♔  White"),
             (PlayerColor.BLACK.value, "♚  Black"),
             (PlayerColor.RANDOM.value, "⚄  Random")]
        )
        card.body.addWidget(self.color)

        card.body.addWidget(_field_title("Time control"))
        tc_row = QHBoxLayout()
        self.tc_combo = QComboBox()
        for label, _ in TIME_CONTROL_PRESETS:
            self.tc_combo.addItem(label)
        self.tc_combo.addItem(CUSTOM_TC)
        self.tc_base = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=180.0, singleStep=0.5)
        self.tc_base.setSuffix(" min")
        self.tc_inc = QSpinBox(minimum=0, maximum=60)
        self.tc_inc.setSuffix(" s inc")
        tc_row.addWidget(self.tc_combo, 1)
        tc_row.addWidget(self.tc_base)
        tc_row.addWidget(self.tc_inc)
        card.body.addLayout(tc_row)
        card.body.addWidget(_hint("Your clock usage per move feeds the time-management coach."))

        self.tc_combo.currentIndexChanged.connect(self._on_tc_preset)
        self.tc_base.valueChanged.connect(self._on_tc_custom)
        self.tc_inc.valueChanged.connect(self._on_tc_custom)
        return card

    def _build_coaching_card(self) -> Card:
        card = Card("Coaching", "Training aids shown during your own practice game.")
        self.screen_practice = QCheckBox("Screen practice with live engine overlay")
        self.screen_practice.setToolTip("Scan a selected chessboard on your screen and show the current best move.")
        self.screen_practice.toggled.connect(lambda on: self.start_btn.setText("Start Screen Practice  ▶" if on else "Start Session  ▶"))
        card.body.addWidget(self.screen_practice)
        card.body.addWidget(_hint("Works with any site's pieces: the scanner learns them from the starting "
                                  "position. Start lets you drag a rectangle around the board."))
        self.coaching = QCheckBox("Live coaching panel")
        card.body.addWidget(self.coaching)
        card.body.addWidget(_hint(
            "Shows one move per tier — Best, Good, OK, Inaccuracy — with a short "
            "explanation, so you can compare choices on your turn."
        ))
        self.pacing = QCheckBox("Pacing cues")
        card.body.addWidget(self.pacing)
        card.body.addWidget(_hint(
            "“Routine move — play quickly” on forced/simple positions; "
            "“Critical position — take your time” when the position is sharp."
        ))
        return card

    # Arrow toggles: (settings field, colour key, label)
    ARROW_ROWS = [
        ("arrow_recommended", RECOMMENDED, "Recommended for your accuracy %"),
        ("arrow_best", Quality.BEST, "Best move"),
        ("arrow_excellent", Quality.EXCELLENT, "Excellent"),
        ("arrow_good", Quality.GOOD, "Good"),
        ("arrow_inaccuracy", Quality.INACCURACY, "Inaccuracy"),
        ("arrow_mistake", Quality.MISTAKE, "Mistake"),
        ("arrow_blunder", Quality.BLUNDER, "Blunder"),
    ]
    INFO_ROWS = [
        ("show_eval", "Evaluation and win chance"),
        ("show_depth", "Search depth, nodes and time"),
        ("show_recommended", "Recommended move and its grade"),
        ("show_best_line", "Best move and its line"),
        ("show_all_moves", "Every move, graded, with its line"),
        ("show_accuracy", "Your accuracy % (and opponent's)"),
        ("show_last_moves", "Grades of the last moves played"),
        ("show_legend", "Arrow colour legend"),
        ("show_timer", "Move timer: target time + range"),
        ("hud_enabled", "Big display in a screen area you pick"),
        ("show_explanations", "Explain moves in plain words (why it's good)"),
        ("show_status_frame", "Steady frame + label: \"position read\" on the board"),
        ("show_seen_board", "Mini board of the position the app sees"),
    ]

    def _build_overlay_card(self) -> Card:
        card = Card("Screen Overlay", "Arrows drawn on the board and the info panel for Screen Practice.")
        top = QHBoxLayout()
        left = QVBoxLayout()
        self.ov_arrows = QCheckBox("Coloured arrows on the board")
        left.addWidget(self.ov_arrows)
        self.ov_arrow_boxes: dict[str, QCheckBox] = {}
        for name, kind, label in self.ARROW_ROWS:
            row = QHBoxLayout()
            swatch = QLabel()
            swatch.setFixedSize(26, 12)
            swatch.setStyleSheet(f"background:{INSIGHT_COLORS[kind]}; border-radius:3px;")
            box = QCheckBox(label)
            self.ov_arrow_boxes[name] = box
            row.addSpacing(18)
            row.addWidget(swatch)
            row.addWidget(box, 1)
            left.addLayout(row)
            box.toggled.connect(self._refresh_overlay_preview)
        self.ov_opponent = QCheckBox("Also show arrows on the opponent's turn")
        left.addWidget(self.ov_opponent)
        top.addLayout(left, 1)
        self.ov_preview = QLabel()
        self.ov_preview.setFixedSize(PREVIEW_SIZE, PREVIEW_SIZE)
        self.ov_preview.setToolTip("Preview: one arrow per move grade in an example position")
        top.addWidget(self.ov_preview, 0, Qt.AlignTop)
        card.body.addLayout(top)

        card.body.addWidget(_field_title("Info panel"))
        place = QHBoxLayout()
        place.addWidget(QLabel("Show it"))
        self.ov_placement = QComboBox()
        self.ov_placement.addItem("Floating next to the board", InfoPlacement.OVERLAY.value)
        self.ov_placement.addItem("In the app window", InfoPlacement.APP.value)
        self.ov_placement.addItem("Both", InfoPlacement.BOTH.value)
        place.addWidget(self.ov_placement, 1)
        self.ov_all_btn = QPushButton("Show everything")
        self.ov_all_btn.setToolTip("Turn on every info section and every arrow")
        self.ov_all_btn.clicked.connect(self._overlay_show_everything)
        place.addWidget(self.ov_all_btn)
        card.body.addLayout(place)
        self.ov_info_boxes: dict[str, QCheckBox] = {}
        cols = QHBoxLayout()
        halves = (QVBoxLayout(), QVBoxLayout())
        for i, (name, label) in enumerate(self.INFO_ROWS):
            box = QCheckBox(label)
            self.ov_info_boxes[name] = box
            halves[i % 2].addWidget(box)
        cols.addLayout(halves[0], 1)
        cols.addLayout(halves[1], 1)
        card.body.addLayout(cols)
        extra = QHBoxLayout()
        extra.addWidget(QLabel("Show/hide all overlays hotkey"))
        self.ov_hotkey = QComboBox()
        for key in HOTKEYS:
            self.ov_hotkey.addItem(key, key)
        self.ov_hotkey.setToolTip("Works from anywhere, even while the browser has focus")
        extra.addWidget(self.ov_hotkey)
        extra.addSpacing(16)
        extra.addWidget(QLabel("Panel text size"))
        self.ov_text_size = QComboBox()
        for label, value in (("Normal", "normal"), ("Large", "large"), ("Extra large", "xlarge")):
            self.ov_text_size.addItem(label, value)
        extra.addWidget(self.ov_text_size)
        extra.addStretch(1)
        card.body.addLayout(extra)
        card.body.addWidget(_hint(
            "The recommended move is one that players at your Target Elo really play, and your target "
            "accuracy limits how much it may give up (Your Benchmarks). Arrows stay on the board wherever the info panel is shown. "
            "The move timer budgets each move from the position (trades instant, closed "
            "positions longest) and the Time control above; your clock is estimated from "
            "your detected moves. Pick the big display's area from the Screen Practice page. "
            "The hotkey hides or shows every overlay at once, even while the browser is focused. "
            "Playing style and openings are picked in Screen Practice, where you can also change "
            "the arrows during a game."))
        self.ov_arrows.toggled.connect(self._refresh_overlay_preview)
        self.target_accuracy.valueChanged.connect(lambda _v: self._refresh_overlay_preview())
        return card

    def _overlay_settings(self) -> OverlaySettings:
        return replace(
            self._overlay_base,            # keeps the style and openings, which are picked during a game
            show_arrows=self.ov_arrows.isChecked(),
            arrows_on_opponent_turn=self.ov_opponent.isChecked(),
            info_placement=InfoPlacement(self.ov_placement.currentData()),
            toggle_hotkey=self.ov_hotkey.currentData() if hasattr(self, "ov_hotkey") else "F8",
            text_size=self.ov_text_size.currentData() if hasattr(self, "ov_text_size") else "large",
            **{name: box.isChecked() for name, box in self.ov_arrow_boxes.items()},
            **{name: box.isChecked() for name, box in self.ov_info_boxes.items()},
        ).validated()

    def set_overlay_settings(self, s: OverlaySettings) -> None:
        self._overlay_base = s
        self.ov_arrows.setChecked(s.show_arrows)
        self.ov_opponent.setChecked(s.arrows_on_opponent_turn)
        self.ov_placement.setCurrentIndex(self.ov_placement.findData(s.info_placement.value))
        self.ov_hotkey.setCurrentIndex(max(0, self.ov_hotkey.findData(s.toggle_hotkey)))
        self.ov_text_size.setCurrentIndex(max(0, self.ov_text_size.findData(s.text_size)))
        for name, box in {**self.ov_arrow_boxes, **self.ov_info_boxes}.items():
            box.setChecked(bool(getattr(s, name)))
        self._refresh_overlay_preview()

    def _overlay_show_everything(self) -> None:
        self.ov_arrows.setChecked(True)
        for box in {**self.ov_arrow_boxes, **self.ov_info_boxes}.values():
            box.setChecked(True)

    def _refresh_overlay_preview(self, *_args) -> None:
        if not hasattr(self, "ov_preview"):
            return
        for box in self.ov_arrow_boxes.values():
            box.setEnabled(self.ov_arrows.isChecked())
        self.ov_preview.setPixmap(QPixmap.fromImage(overlay_preview(self._overlay_settings(),
                                                                    self.target_accuracy.value())))

    def _build_position_card(self) -> Card:
        card = Card("Starting Position", "Standard game, a practice preset, or your own FEN / PGN.")
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("Practice positions…", None)
        for group in openings.groups():
            self.preset_combo.insertSeparator(self.preset_combo.count())
            for p in (p for p in openings.PRESETS if p.group == group):
                self.preset_combo.addItem(f"{group[:-1] if group.endswith('s') else group}: {p.name}",
                                          p.name)
        self.preset_combo.setToolTip("Load a meme opening, mainline opening or endgame drill")
        self.preset_combo.activated.connect(self._on_preset)
        card.body.addWidget(self.preset_combo)
        self.start_mode = QComboBox()
        self.start_mode.addItem("Standard starting position", StartMode.STANDARD.value)
        self.start_mode.addItem("Custom FEN", StartMode.FEN.value)
        self.start_mode.addItem("Continue from PGN", StartMode.PGN.value)
        self.position_edit = QPlainTextEdit()
        self.position_edit.setFixedHeight(84)
        self.position_status = QLabel()
        self.position_status.setWordWrap(True)
        card.body.addWidget(self.start_mode)
        card.body.addWidget(self.position_edit)
        card.body.addWidget(self.position_status)

        self.start_mode.currentIndexChanged.connect(self._on_start_mode)
        self.position_edit.textChanged.connect(self._on_position_text)
        return card

    def _build_engine_card(self) -> Card:
        card = Card("Engine", "Stockfish powers both the bot and the coach.")
        path_row = QHBoxLayout()
        self.engine_path = QLineEdit()
        self.engine_path.setPlaceholderText("Path to stockfish.exe")
        browse = QPushButton("Browse…")
        detect = QPushButton("Auto-detect")
        self.test_btn = QPushButton("Test")
        browse.clicked.connect(self._browse_engine)
        detect.clicked.connect(lambda: self._auto_detect_engine(quiet=False))
        self.test_btn.clicked.connect(self._test_engine)
        path_row.addWidget(self.engine_path, 1)
        path_row.addWidget(browse)
        path_row.addWidget(detect)
        path_row.addWidget(self.test_btn)
        card.body.addLayout(path_row)

        self.engine_status_label = QLabel()
        self.engine_status_label.setWordWrap(True)
        card.body.addWidget(self.engine_status_label)
        self.engine_path.editingFinished.connect(self._check_engine_path)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        cpu = os.cpu_count() or 4
        self.threads = QSpinBox(minimum=1, maximum=cpu)
        self.hash_mb = QSpinBox(minimum=16, maximum=4096, singleStep=16)
        self.hash_mb.setSuffix(" MB")
        self.depth = QSpinBox(minimum=6, maximum=30)
        self.time_ms = QSpinBox(minimum=100, maximum=10_000, singleStep=100)
        self.time_ms.setSuffix(" ms")
        self.multipv = QSpinBox(minimum=4, maximum=10)
        form.addRow("Threads", self.threads)
        form.addRow("Hash", self.hash_mb)
        form.addRow("Coach depth limit", self.depth)
        form.addRow("Coach time per position", self.time_ms)
        form.addRow("MultiPV lines", self.multipv)
        card.body.addLayout(form)
        return card

    # ============================================================ config I/O
    def config(self) -> SessionConfig:
        preset_label = self.tc_combo.currentText()
        untimed = preset_label == "Untimed"
        return SessionConfig(
            bot_elo=self.bot_elo.value(),
            target_elo=self.target_elo.value(),
            target_accuracy=self.target_accuracy.value(),
            player_color=PlayerColor(self.color.value()),
            coaching_enabled=self.coaching.isChecked(),
            pacing_cues_enabled=self.pacing.isChecked(),
            screen_practice=self.screen_practice.isChecked(),
            time_control=TimeControl(self.tc_base.value(), self.tc_inc.value(), untimed),
            start_mode=StartMode(self.start_mode.currentData()),
            start_fen=self._fen_text,
            start_pgn=self._pgn_text,
            engine=EngineSettings(
                stockfish_path=self.engine_path.text().strip(),
                threads=self.threads.value(),
                hash_mb=self.hash_mb.value(),
                analysis_depth=self.depth.value(),
                analysis_time_ms=self.time_ms.value(),
                multipv=self.multipv.value(),
            ),
            overlay=self._overlay_settings(),
        ).validated()

    def set_config(self, cfg: SessionConfig) -> None:
        cfg = cfg.validated()
        self.bot_elo.setValue(cfg.bot_elo)
        self.target_elo.setValue(cfg.target_elo)
        self.target_accuracy.setValue(cfg.target_accuracy)
        self.color.setValue(cfg.player_color.value)
        self.coaching.setChecked(cfg.coaching_enabled)
        self.pacing.setChecked(cfg.pacing_cues_enabled)
        self.screen_practice.setChecked(cfg.screen_practice)
        self.start_btn.setText("Start Screen Practice  ▶" if cfg.screen_practice else "Start Session  ▶")
        self._apply_time_control(cfg.time_control)

        self._fen_text, self._pgn_text = cfg.start_fen, cfg.start_pgn
        idx = self.start_mode.findData(cfg.start_mode.value)
        self.start_mode.setCurrentIndex(idx)
        self._on_start_mode()  # refresh editor even if the index didn't change

        e = cfg.engine
        self.engine_path.setText(e.stockfish_path)
        self.threads.setValue(e.threads)
        self.hash_mb.setValue(e.hash_mb)
        self.depth.setValue(e.analysis_depth)
        self.time_ms.setValue(e.analysis_time_ms)
        self.multipv.setValue(e.multipv)
        self.set_overlay_settings(cfg.overlay)
        self._check_engine_path()

    # ======================================================== time control
    def _apply_time_control(self, tc: TimeControl) -> None:
        self._syncing_tc = True
        self.tc_base.setValue(tc.base_minutes if not tc.untimed else 10.0)
        self.tc_inc.setValue(tc.increment_seconds)
        label = CUSTOM_TC
        for preset_label, preset in TIME_CONTROL_PRESETS:
            if preset.untimed == tc.untimed and (tc.untimed or (
                preset.base_minutes == tc.base_minutes
                and preset.increment_seconds == tc.increment_seconds
            )):
                label = preset_label
                break
        self.tc_combo.setCurrentText(label)
        self._syncing_tc = False
        self._refresh_tc_enabled()

    def _on_tc_preset(self, _index: int) -> None:
        if self._syncing_tc:
            return
        label = self.tc_combo.currentText()
        for preset_label, preset in TIME_CONTROL_PRESETS:
            if preset_label == label and not preset.untimed:
                self._syncing_tc = True
                self.tc_base.setValue(preset.base_minutes)
                self.tc_inc.setValue(preset.increment_seconds)
                self._syncing_tc = False
        self._refresh_tc_enabled()

    def _on_tc_custom(self, *_args) -> None:
        if not self._syncing_tc:
            self._apply_time_control(TimeControl(self.tc_base.value(), self.tc_inc.value()))

    def _refresh_tc_enabled(self) -> None:
        timed = self.tc_combo.currentText() != "Untimed"
        self.tc_base.setEnabled(timed)
        self.tc_inc.setEnabled(timed)

    # ===================================================== start position
    def _current_mode(self) -> StartMode:
        return StartMode(self.start_mode.currentData())

    def _on_preset(self, *_args) -> None:
        preset = openings.find(self.preset_combo.currentData() or "")
        self.preset_combo.setCurrentIndex(0)          # it's a loader, not a setting
        if preset is None:
            return
        if preset.mode is StartMode.FEN:
            self._fen_text = preset.text
        else:
            self._pgn_text = preset.text
        idx = self.start_mode.findData(preset.mode.value)
        self.start_mode.setCurrentIndex(idx)
        self._on_start_mode()
        if preset.note and self._validate_position():
            set_status(self.position_status, "ok",
                       f"✓ {preset.name} — {preset.note}  ({self.position_status.text().lstrip('✓ ')})")

    def _on_start_mode(self, *_args) -> None:
        mode = self._current_mode()
        self.position_edit.blockSignals(True)
        if mode is StartMode.FEN:
            self.position_edit.setPlaceholderText(
                "e.g. 8/8/8/4k3/8/8/4P3/4K3 w - - 0 1   (K+P vs K drill)"
            )
            self.position_edit.setPlainText(self._fen_text)
        elif mode is StartMode.PGN:
            self.position_edit.setPlaceholderText(
                "Paste a PGN — the game continues from the final position, e.g.\n"
                "1. e4 e5 2. Ke2 Ke7"
            )
            self.position_edit.setPlainText(self._pgn_text)
        self.position_edit.blockSignals(False)
        self.position_edit.setVisible(mode is not StartMode.STANDARD)
        self._validate_position()

    def _on_position_text(self) -> None:
        text = self.position_edit.toPlainText()
        if self._current_mode() is StartMode.FEN:
            self._fen_text = text
        else:
            self._pgn_text = text
        self._validate_timer.start()

    def _validate_position(self) -> bool:
        mode = self._current_mode()
        if mode is StartMode.STANDARD:
            set_status(self.position_status, "hint", "Full game from move 1 — any opening goes.")
            return True
        try:
            board = parse_fen(self._fen_text) if mode is StartMode.FEN else parse_pgn(self._pgn_text)
        except PositionError as exc:
            set_status(self.position_status, "error", f"✗ {exc}")
            return False
        set_status(self.position_status, "ok", f"✓ {describe(board)}")
        return True

    # ============================================================= engine
    def _describe_bot(self, elo: int) -> str:
        if elo < STOCKFISH_UCI_ELO_FLOOR:
            return f"{elo_band(elo)} · emulated with Skill Level (below Stockfish's UCI_Elo floor)"
        return f"{elo_band(elo)} · Stockfish UCI_LimitStrength"

    def refresh_engine_status(self) -> None:
        self._check_engine_path()

    def _check_engine_path(self) -> None:
        path = self.engine_path.text().strip()
        if not path:
            self._report_engine("warn", "Stockfish not set — click Auto-detect or Browse.")
        elif not Path(path).is_file():
            self._report_engine("error", f"✗ No file at {path}")
        else:
            self._report_engine("hint", "Engine found. Click Test to verify it speaks UCI.")

    def _report_engine(self, level: str, message: str) -> None:
        set_status(self.engine_status_label, level, message)
        self.engine_status.emit(level, message)

    def _auto_detect_engine(self, quiet: bool) -> None:
        found = find_stockfish()
        if found:
            self.engine_path.setText(str(found))
            self._check_engine_path()
        elif not quiet:
            self._report_engine(
                "warn",
                "No Stockfish found in assets/engine/, STOCKFISH_PATH, or PATH.",
            )

    def _browse_engine(self) -> None:
        start_dir = str(Path(self.engine_path.text()).parent) if self.engine_path.text() else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Locate Stockfish", start_dir, "Executables (*.exe);;All files (*)"
        )
        if path:
            self.engine_path.setText(path)
            self._check_engine_path()

    def _test_engine(self) -> None:
        path = self.engine_path.text().strip()
        if not Path(path).is_file():
            self._check_engine_path()
            return
        self.test_btn.setEnabled(False)
        self._report_engine("hint", "Testing engine…")
        worker = FunctionWorker(probe_engine, path)
        worker.signals.finished.connect(self._on_probe_ok)
        worker.signals.failed.connect(self._on_probe_failed)
        self._probe_worker = worker
        worker.start()

    def _on_probe_ok(self, info: EngineInfo) -> None:
        self.test_btn.setEnabled(True)
        self._probe_worker = None
        if info.max_threads:
            self.threads.setMaximum(min(info.max_threads, os.cpu_count() or info.max_threads))
        if not info.supports_limit_strength:
            self._report_engine(
                "warn", f"⚠ {info.summary()} — no UCI_LimitStrength; bot will use Skill Level."
            )
        else:
            self._report_engine("ok", f"✓ {info.summary()}")

    def _on_probe_failed(self, message: str) -> None:
        self.test_btn.setEnabled(True)
        self._probe_worker = None
        self._report_engine("error", f"✗ Engine test failed: {message}")

    # ============================================================== footer
    def _reset_defaults(self) -> None:
        keep_path = self.engine_path.text()
        self.set_config(SessionConfig(engine=EngineSettings(stockfish_path=keep_path)))

    def _on_start(self) -> None:
        if not self._validate_position():
            QMessageBox.warning(
                self, "Starting position", f"Fix the starting position first:\n\n"
                f"{self.position_status.text().lstrip('✗ ')}",
            )
            return
        cfg = self.config()
        if not Path(cfg.engine.stockfish_path).is_file():
            answer = QMessageBox.question(
                self,
                "Stockfish not found",
                "The sparring bot and coaching need Stockfish.\n\n"
                "Start anyway? (You can only move pieces manually until an engine is set.)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self.start_requested.emit(cfg)
