"""Per-move accuracy from win-percentage loss (the public Lichess formula).

    accuracy = 103.1668 * exp(-0.04354 * win_loss) - 3.1669     (clamped 0..100)

`target_win_loss()` inverts it: the average per-move win% loss that
corresponds to a given accuracy target (80% ≈ 5.0%, 90% ≈ 2.3%).
"""
from __future__ import annotations

import math

_A, _B, _C = 103.1668, 0.04354, 3.1669


def move_accuracy(win_loss: float) -> float:
    return max(0.0, min(100.0, _A * math.exp(-_B * max(0.0, win_loss)) - _C))


def target_win_loss(accuracy: float) -> float:
    accuracy = max(1.0, min(99.9, accuracy))
    return max(0.0, -math.log((accuracy + _C) / _A) / _B)
