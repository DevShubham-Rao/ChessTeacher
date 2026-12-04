"""Maps the configured bot Elo to engine settings.

>= UCI_Elo floor (1320 on Stockfish 16+): Stockfish's own calibrated
   UCI_LimitStrength / UCI_Elo.
<  floor: "weak mode": Skill Level 0 + a shallow MultiPV search, then sample
   among the candidate moves with a softmax over centipawn loss, plus an
   occasional random move. Lower Elo -> shallower, noisier, more blunders.
"""
from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, field

import chess

from core.settings import STOCKFISH_UCI_ELO_FLOOR, TimeControl

WEAK_ELO_MIN = 600


def think_time(tc: TimeControl) -> float:
    """Seconds the bot spends per move: ~1/120 of the base time plus 40% of the
    increment, so it can't flag itself even in bullet (1+0 -> 0.5 s/move)."""
    if tc.untimed:
        return 0.8
    budget = tc.base_ms / 1000 / 120 + tc.increment_seconds * 0.4
    return max(0.2, min(2.0, budget))


@dataclass(frozen=True)
class BotStrength:
    elo: int
    native: bool
    options: dict[str, object] = field(default_factory=dict)
    move_time: float = 0.5
    depth: int = 1
    multipv: int = 6
    temperature_cp: float = 100.0
    blunder_rate: float = 0.0

    def describe(self) -> str:
        if self.native:
            return f"UCI_Elo {self.options.get('UCI_Elo')}"
        return (f"≈{self.elo} emulation (Skill 0, depth {self.depth}, "
                f"{self.blunder_rate:.0%} random moves)")

    def choose(self, lines: Sequence[tuple[chess.Move, int]],
               legal_moves: Sequence[chess.Move], rng: random.Random) -> chess.Move:
        """Pick a move for weak mode. `lines` = (move, cp from mover's POV)."""
        if not lines:
            return rng.choice(list(legal_moves))
        if len(legal_moves) > 1 and rng.random() < self.blunder_rate:
            return rng.choice(list(legal_moves))
        best = max(cp for _, cp in lines)
        weights = [math.exp(-(best - cp) / self.temperature_cp) for _, cp in lines]
        return rng.choices([m for m, _ in lines], weights=weights, k=1)[0]


def bot_strength(elo: int, tc: TimeControl, elo_floor: int = STOCKFISH_UCI_ELO_FLOOR,
                 elo_ceiling: int = 3190) -> BotStrength:
    if elo >= elo_floor:
        return BotStrength(
            elo=elo,
            native=True,
            options={"UCI_LimitStrength": True, "UCI_Elo": min(elo, elo_ceiling)},
            move_time=think_time(tc),
        )
    t = max(0.0, min(1.0, (elo - WEAK_ELO_MIN) / max(1, elo_floor - WEAK_ELO_MIN)))
    return BotStrength(
        elo=elo,
        native=False,
        options={"UCI_LimitStrength": False, "Skill Level": 0},
        move_time=think_time(tc),
        depth=1 + round(t * 5),               # 1 .. 6 plies
        multipv=6,
        temperature_cp=220 - 160 * t,         # 220cp (very loose) .. 60cp
        blunder_rate=0.12 - 0.09 * t,         # 12% .. 3%
    )
