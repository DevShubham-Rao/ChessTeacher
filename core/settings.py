"""Session configuration model + JSON persistence.

Everything the pre-game screen collects lives in `SessionConfig`. It is a plain
dataclass so later stages (engine, analytics, tests) can use it without Qt.
"""
from __future__ import annotations

import json
import logging
import os
import random
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from pathlib import Path
from typing import Any

import chess

from core import repertoire
from core.fileio import replace_with_retry
from core.paths import user_data_dir

log = logging.getLogger(__name__)

ELO_MIN, ELO_MAX, ELO_STEP = 600, 2600, 25
ACCURACY_MIN, ACCURACY_MAX = 50, 99

# Stockfish 16+ accepts UCI_Elo 1320..3190 (older builds: 1350..2850).
# Below this floor, Stage 4 falls back to "Skill Level" + shallow search.
STOCKFISH_UCI_ELO_FLOOR = 1320


class PlayerColor(str, Enum):
    WHITE = "white"
    BLACK = "black"
    RANDOM = "random"


class StartMode(str, Enum):
    STANDARD = "standard"
    FEN = "fen"
    PGN = "pgn"


def _clamp(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class TimeControl:
    base_minutes: float = 10.0
    increment_seconds: int = 5
    untimed: bool = False

    @property
    def base_ms(self) -> int:
        return int(self.base_minutes * 60_000)

    @property
    def increment_ms(self) -> int:
        return self.increment_seconds * 1000

    def label(self) -> str:
        if self.untimed:
            return "Untimed"
        minutes = int(self.base_minutes) if float(self.base_minutes).is_integer() else self.base_minutes
        return f"{minutes}+{self.increment_seconds}"


# (label, TimeControl) presets shown in the setup combo box.
TIME_CONTROL_PRESETS: list[tuple[str, TimeControl]] = [
    ("Bullet 1+0", TimeControl(1, 0)),
    ("Blitz 3+2", TimeControl(3, 2)),
    ("Blitz 5+0", TimeControl(5, 0)),
    ("Rapid 10+5", TimeControl(10, 5)),
    ("Rapid 15+10", TimeControl(15, 10)),
    ("Classical 30+0", TimeControl(30, 0)),
    ("Untimed", TimeControl(0, 0, untimed=True)),
]


@dataclass
class EngineSettings:
    stockfish_path: str = ""
    threads: int = 2
    hash_mb: int = 128
    analysis_depth: int = 16        # coaching analysis depth cap
    analysis_time_ms: int = 800     # coaching analysis time cap per position
    multipv: int = 6                # lines requested for tier classification

    def validated(self) -> EngineSettings:
        cpu = os.cpu_count() or 4
        return EngineSettings(
            stockfish_path=str(self.stockfish_path or ""),
            threads=_clamp(self.threads, 1, cpu, 2),
            hash_mb=_clamp(self.hash_mb, 16, 4096, 128),
            analysis_depth=_clamp(self.analysis_depth, 6, 30, 16),
            analysis_time_ms=_clamp(self.analysis_time_ms, 100, 10_000, 800),
            multipv=_clamp(self.multipv, 4, 10, 6),
        )


class InfoPlacement(str, Enum):
    OVERLAY = "overlay"          # floating panel next to the board
    APP = "app"                  # inside the Screen Practice page
    BOTH = "both"


@dataclass
class OverlaySettings:
    """What Screen Practice draws on the board and shows in its info panel."""
    # Arrows on the board, one per move grade.
    show_arrows: bool = True
    arrow_best: bool = True
    arrow_recommended: bool = True
    arrow_excellent: bool = True
    arrow_good: bool = True
    arrow_inaccuracy: bool = True
    arrow_mistake: bool = False
    arrow_blunder: bool = False
    arrows_on_opponent_turn: bool = False
    # Info panel sections.
    info_placement: InfoPlacement = InfoPlacement.OVERLAY
    show_eval: bool = True
    show_depth: bool = True
    show_recommended: bool = True
    show_best_line: bool = True
    show_all_moves: bool = True
    show_accuracy: bool = True
    show_last_moves: bool = True
    show_legend: bool = True
    # Move timer (target + range from position complexity) and the big display.
    show_timer: bool = True
    hud_enabled: bool = True          # big info display in a screen area you pick
    # "I can see the position": steady frame + label around the board, mini board in the panel.
    show_status_frame: bool = True
    show_seen_board: bool = True
    show_explanations: bool = True    # plain-language "why" for suggested and played moves
    # Show/hide every overlay at once from anywhere (global hotkey, "Off" = none).
    toggle_hotkey: str = "F8"
    text_size: str = "large"          # info panel text: normal | large | xlarge
    # What the recommended move follows; all changed during a game from Screen Practice.
    style: str = "balanced"           # key from analytics.style.STYLES
    opening_white: str = repertoire.ANY        # keys from core.repertoire.OPENINGS
    opening_black_e4: str = repertoire.ANY
    opening_black_d4: str = repertoire.ANY

    def validated(self) -> OverlaySettings:
        from analytics.style import get_style      # analytics imports this module

        openings = {slot: key if repertoire.is_valid(slot, key) else repertoire.ANY
                    for slot in repertoire.SLOTS for key in (getattr(self, slot),)}
        text_fields = {"info_placement", "toggle_hotkey", "text_size", "style", *openings}
        data = {f.name: bool(getattr(self, f.name)) for f in fields(self) if f.name not in text_fields}
        try:
            placement = InfoPlacement(self.info_placement)
        except ValueError:
            placement = InfoPlacement.OVERLAY
        hotkey = self.toggle_hotkey if self.toggle_hotkey in HOTKEYS else "F8"
        size = self.text_size if self.text_size in TEXT_SIZES else "large"
        return OverlaySettings(info_placement=placement, toggle_hotkey=hotkey, text_size=size,
                               style=get_style(self.style).key, **openings, **data)


HOTKEYS = ("Off", "F6", "F7", "F8", "F9", "F10", "Ctrl+Shift+O", "Ctrl+Alt+H")
TEXT_SIZES = {"normal": 10.0, "large": 12.0, "xlarge": 14.0}     # base point size


@dataclass
class SessionConfig:
    bot_elo: int = 1200
    target_elo: int = 1500
    target_accuracy: int = 80
    player_color: PlayerColor = PlayerColor.WHITE
    coaching_enabled: bool = True
    pacing_cues_enabled: bool = True
    screen_practice: bool = False
    time_control: TimeControl = field(default_factory=TimeControl)
    start_mode: StartMode = StartMode.STANDARD
    start_fen: str = ""
    start_pgn: str = ""
    engine: EngineSettings = field(default_factory=EngineSettings)
    overlay: OverlaySettings = field(default_factory=OverlaySettings)

    # ---- behaviour -------------------------------------------------------
    def resolve_color(self, rng: random.Random | None = None) -> chess.Color:
        """Return chess.WHITE / chess.BLACK, picking randomly if requested."""
        if self.player_color is PlayerColor.WHITE:
            return chess.WHITE
        if self.player_color is PlayerColor.BLACK:
            return chess.BLACK
        return (rng or random).choice([chess.WHITE, chess.BLACK])

    @property
    def bot_uses_skill_fallback(self) -> bool:
        return self.bot_elo < STOCKFISH_UCI_ELO_FLOOR

    def validated(self) -> SessionConfig:
        tc = self.time_control
        return SessionConfig(
            bot_elo=_clamp(self.bot_elo, ELO_MIN, ELO_MAX, 1200),
            target_elo=_clamp(self.target_elo, ELO_MIN, ELO_MAX, 1500),
            target_accuracy=_clamp(self.target_accuracy, ACCURACY_MIN, ACCURACY_MAX, 80),
            player_color=PlayerColor(self.player_color),
            coaching_enabled=bool(self.coaching_enabled),
            pacing_cues_enabled=bool(self.pacing_cues_enabled),
            screen_practice=bool(self.screen_practice),
            time_control=TimeControl(
                base_minutes=max(0.5, min(180.0, float(tc.base_minutes or 0.5))),
                increment_seconds=_clamp(tc.increment_seconds, 0, 60, 0),
                untimed=bool(tc.untimed),
            ),
            start_mode=StartMode(self.start_mode),
            start_fen=str(self.start_fen or "").strip(),
            start_pgn=str(self.start_pgn or "").strip(),
            engine=self.engine.validated(),
            overlay=self.overlay.validated(),
        )

    # ---- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["player_color"] = self.player_color.value
        data["start_mode"] = self.start_mode.value
        data["overlay"]["info_placement"] = self.overlay.info_placement.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionConfig:
        """Tolerant loader: unknown keys are ignored, bad values fall back to defaults."""
        default = cls()

        def pick(dc_type, raw):
            raw = raw if isinstance(raw, dict) else {}
            names = {f.name for f in fields(dc_type)}
            return dc_type(**{k: v for k, v in raw.items() if k in names})

        try:
            color = PlayerColor(data.get("player_color", default.player_color))
        except ValueError:
            color = default.player_color
        try:
            mode = StartMode(data.get("start_mode", default.start_mode))
        except ValueError:
            mode = default.start_mode

        cfg = cls(
            bot_elo=data.get("bot_elo", default.bot_elo),
            target_elo=data.get("target_elo", default.target_elo),
            target_accuracy=data.get("target_accuracy", default.target_accuracy),
            player_color=color,
            coaching_enabled=data.get("coaching_enabled", default.coaching_enabled),
            pacing_cues_enabled=data.get("pacing_cues_enabled", default.pacing_cues_enabled),
            screen_practice=bool(data.get("screen_practice", default.screen_practice)),
            time_control=pick(TimeControl, data.get("time_control")),
            start_mode=mode,
            start_fen=data.get("start_fen", ""),
            start_pgn=data.get("start_pgn", ""),
            engine=pick(EngineSettings, data.get("engine")),
            overlay=pick(OverlaySettings, data.get("overlay")),
        )
        return cfg.validated()


class SettingsStore:
    """Loads/saves the last-used SessionConfig as JSON (atomic write)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (user_data_dir() / "settings.json")

    def load(self) -> SessionConfig:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return SessionConfig.from_dict(data)
        except FileNotFoundError:
            return SessionConfig()
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Ignoring unreadable settings file %s: %s", self.path, exc)
            return SessionConfig()

    def save(self, config: SessionConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(config.validated().to_dict(), indent=2), encoding="utf-8")
        replace_with_retry(tmp, self.path)


def elo_band(elo: int) -> str:
    """Human-friendly description of a rating, used as slider captions."""
    bands = [
        (800, "Beginner"),
        (1200, "Casual player"),
        (1600, "Club player"),
        (2000, "Strong club player"),
        (2200, "Expert"),
        (2400, "Master level"),
    ]
    for ceiling, label in bands:
        if elo < ceiling:
            return label
    return "Titled-player level"
