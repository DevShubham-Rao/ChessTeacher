"""Time-management coaching: per-move time budgets, live cues, post-move verdicts.

Budget: the clock divided over the moves likely left, plus most of the
increment, scaled by complexity (routine 0.35x, normal 1x, critical 2.2x).
Untimed games use fixed reference budgets.

Verdicts (player moves only):
  impulsive   — critical position, < 30% of budget (and under 8 s)
  overthought — routine/forced position, > 3x budget (and over 4 s)
  well paced  — everything else
Efficiency per move is 0..100; the session score (Stage 7) is the mean.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from analytics.complexity import Complexity, Level
from core.settings import TimeControl

UNTIMED_BUDGET_MS = {Level.LOW: 5_000, Level.MEDIUM: 20_000, Level.HIGH: 45_000}
LEVEL_FACTOR = {Level.LOW: 0.35, Level.MEDIUM: 1.0, Level.HIGH: 2.2}


class CueKind(str, Enum):
    FORCED = "forced"
    QUICK = "quick"
    NORMAL = "normal"
    SLOW = "slow"
    WARNING = "warning"


@dataclass(frozen=True)
class PacingCue:
    kind: CueKind
    text: str


def is_time_trouble(tc: TimeControl, remaining_ms: int | None) -> bool:
    if tc.untimed or remaining_ms is None:
        return False
    return remaining_ms < max(10_000, tc.base_ms * 0.08)


def move_budget_ms(tc: TimeControl, remaining_ms: int | None, moves_played: int,
                   level: Level) -> int:
    if tc.untimed or remaining_ms is None:
        return UNTIMED_BUDGET_MS[level]
    moves_left = max(18, 40 - moves_played)
    base = remaining_ms / moves_left + tc.increment_ms * 0.8
    budget = base * LEVEL_FACTOR[level]
    return int(max(500, min(budget, remaining_ms * 0.25)))


def base_cue(c: Complexity) -> PacingCue:
    if c.forced:
        return PacingCue(CueKind.FORCED, "Only move — play it")
    if c.recapture or c.level is Level.LOW:
        return PacingCue(CueKind.QUICK, "Routine move — play quickly")
    if c.level is Level.HIGH:
        return PacingCue(CueKind.SLOW, "Critical position — take your time")
    return PacingCue(CueKind.NORMAL, "Normal position — standard pace")


def live_cue(c: Complexity, elapsed_ms: int, budget_ms: int, tc: TimeControl,
             remaining_ms: int | None) -> PacingCue:
    """Cue to show while the player is thinking (may escalate to a warning)."""
    if is_time_trouble(tc, remaining_ms):
        return PacingCue(CueKind.WARNING, "Low on time — keep it simple")
    cue = base_cue(c)
    if cue.kind in (CueKind.QUICK, CueKind.FORCED) and elapsed_ms > 3 * budget_ms \
            and elapsed_ms > 4_000:
        return PacingCue(CueKind.WARNING, "Routine position — don't burn the clock")
    if cue.kind is CueKind.NORMAL and elapsed_ms > 4 * budget_ms and elapsed_ms > 15_000:
        return PacingCue(CueKind.WARNING, "Long think — trust your plan")
    return cue


@dataclass(frozen=True)
class PacingVerdict:
    ply: int
    think_ms: int
    budget_ms: int
    level: Level
    kind: str                  # "impulsive" | "overthought" | "well paced"
    text: str
    efficiency: float          # 0..100
    time_trouble: bool = False


def judge_pacing(ply: int, think_ms: int, budget_ms: int, c: Complexity,
                 win_loss: float | None, tc: TimeControl,
                 remaining_after_ms: int | None) -> PacingVerdict:
    seconds = think_ms / 1000
    ratio = think_ms / max(1, budget_ms)
    trouble = is_time_trouble(tc, remaining_after_ms)
    routine = c.forced or c.recapture or c.level is Level.LOW

    if c.level is Level.HIGH and not c.forced and ratio < 0.3 and think_ms < 8_000:
        costly = win_loss is not None and win_loss >= 5.0
        text = (f"Rushed: {seconds:.1f}s in a critical position"
                + (" — and it cost you" if costly else ""))
        kind, eff = "impulsive", 15.0 if costly else 45.0
    elif routine and ratio > 3 and think_ms > 4_000:
        text = f"Overthought a routine move ({seconds:.0f}s)"
        kind, eff = "overthought", max(30.0, 100 - (ratio - 3) * 12)
    else:
        kind = "well paced"
        # Mild penalty for extreme deviations in normal positions.
        deviation = abs(math.log2(max(ratio, 0.01)))
        eff = 100.0 if c.level is not Level.MEDIUM else max(70.0, 100 - max(0.0, deviation - 2) * 15)
        text = f"Well paced: {seconds:.1f}s ({c.level.value.lower()} complexity)"
    if trouble:
        text += " · now in time trouble"
        eff = min(eff, 60.0)
    return PacingVerdict(ply, think_ms, budget_ms, c.level, kind, text, round(eff, 1), trouble)


def efficiency_score(verdicts) -> float | None:
    values = [v.efficiency for v in verdicts]
    return round(sum(values) / len(values), 1) if values else None
