"""The resolved, immutable description of a session that is about to start."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import chess

from core.settings import SessionConfig


@dataclass(frozen=True)
class SessionLaunch:
    config: SessionConfig
    player_color: chess.Color          # resolved (Random already decided)
    start_board: chess.Board           # copy of the starting position (with any PGN history)
    started_at: datetime = field(default_factory=datetime.now)

    @property
    def bot_color(self) -> chess.Color:
        return not self.player_color

    @property
    def player_color_name(self) -> str:
        return "White" if self.player_color == chess.WHITE else "Black"

    @property
    def bot_moves_first(self) -> bool:
        return self.start_board.turn == self.bot_color
