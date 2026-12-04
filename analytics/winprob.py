"""Centipawns -> winning chances. Uses the public Lichess logistic model,
which Stage 7's accuracy formula is built on."""
from __future__ import annotations

import math

_K = 0.00368208


def win_percent(cp: float) -> float:
    """Expected score (0-100) for the side whose POV `cp` is in."""
    cp = max(-2000.0, min(2000.0, cp))
    return 50 + 50 * (2 / (1 + math.exp(-_K * cp)) - 1)


def win_percent_from(cp: int | None, mate: int | None) -> float:
    if mate is not None:
        return 100.0 if mate > 0 else 0.0
    return win_percent(cp or 0)
