import json

import chess
import pytest

from analytics.classify import MoveJudgement, Quality
from analytics.complexity import Level
from analytics.pacing import PacingVerdict
from analytics.report import (
    Phase,
    accuracy_for_elo,
    build_report,
    elo_from_accuracy,
    estimate_elo,
    game_accuracy,
    phase_of,
    takeaways,
)
from core.clock import MoveTiming
from core.game import GameResult, GameState

MOVES = "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+ Nc3 Nxe4 O-O Bxc3".split()


def _game():
    state = GameState(chess.Board())
    for san in MOVES:
        state.push_san(san)
    return state


def _judge(record, quality, accuracy, loss, cp):
    return MoveJudgement(record.ply, record.color, record.san, quality, 50.0, 50.0 - loss,
                         loss, accuracy, cp, "Qd5", chess.Move.from_uci("d1d5"))


def test_phase_detection():
    assert phase_of(chess.Board()) is Phase.OPENING
    assert phase_of(chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 40")) is Phase.ENDGAME
    assert phase_of(chess.Board("r3k3/8/8/8/8/8/8/R2BK3 w - - 0 30")) is Phase.ENDGAME
    middle = chess.Board("r1bq1rk1/pp2bppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R2Q1RK1 w - - 0 11")
    assert phase_of(middle) is Phase.MIDDLEGAME


def test_elo_curve_is_monotonic_and_invertible():
    accs = [30, 50, 60, 70, 80, 85, 90, 95, 100]
    elos = [elo_from_accuracy(a) for a in accs]
    assert elos == sorted(elos) and elos[0] == 400 and elos[-1] == 3000
    for elo in (900, 1500, 2100):
        assert elo_from_accuracy(accuracy_for_elo(elo)) == pytest.approx(elo, abs=10)


def test_estimate_blends_result_and_rounds():
    no_result = estimate_elo(80.0, 30, 1500, None)
    win = estimate_elo(80.0, 30, 1500, 1.0)
    loss = estimate_elo(80.0, 30, 1500, 0.0)
    assert loss.value < no_result.value < win.value
    assert win.value % 25 == 0 and win.confidence == "high"
    assert estimate_elo(80.0, 4, 1500, None).confidence == "low"
    assert estimate_elo(None, 0, 1500, None) is None


def test_game_accuracy_punishes_blunders():
    assert game_accuracy([90, 90, 90]) == pytest.approx(90.0)
    assert game_accuracy([95, 95, 95, 10]) < sum([95, 95, 95, 10]) / 4
    assert game_accuracy([]) is None


def test_build_report_aggregates_everything():
    state = _game()
    mine = [r for r in state.records if r.color == chess.WHITE]
    judgements = {}
    qualities = [Quality.BEST, Quality.EXCELLENT, Quality.GOOD, Quality.BEST,
                 Quality.INACCURACY, Quality.MISTAKE, Quality.BEST, Quality.BLUNDER]
    for r, q in zip(mine, qualities):
        loss = {Quality.BEST: 0, Quality.EXCELLENT: 1.5, Quality.GOOD: 4, Quality.INACCURACY: 8,
                Quality.MISTAKE: 15, Quality.BLUNDER: 30}[q]
        judgements[r.ply] = _judge(r, q, 100 - 2 * loss, loss, int(loss * 10))
    del judgements[mine[-1].ply]                       # last move still being graded
    timings = {r.ply: MoveTiming(2_000 * (i + 1), 300_000, 290_000) for i, r in enumerate(mine)}
    pacing = {mine[0].ply: PacingVerdict(mine[0].ply, 2_000, 4_000, Level.LOW, "well paced",
                                         "ok", 100.0),
              mine[1].ply: PacingVerdict(mine[1].ply, 900, 9_000, Level.HIGH, "impulsive",
                                         "fast", 40.0)}

    report = build_report(state.records, 0, chess.WHITE, judgements, pacing, timings,
                          target_accuracy=80, target_elo=1500, bot_elo=1400, result=None)
    assert report.moves == 8 and report.graded == 7 and not report.complete
    assert report.quality_counts[Quality.BEST] == 3 and report.quality_counts[Quality.BLUNDER] == 0
    assert report.efficiency == 70.0
    assert report.pacing_counts == {"well paced": 1, "impulsive": 1, "overthought": 0}
    assert report.total_think_ms == sum(t.think_ms for t in timings.values())
    assert sum(p.moves for p in report.phases) == 8
    assert sum(p.time_share for p in report.phases) == pytest.approx(1.0)
    assert [m.quality for m in report.key_moments] == [Quality.INACCURACY, Quality.MISTAKE]
    assert report.key_moments[0].move_number.endswith(".")
    assert report.outcome_text() == "In progress" and report.elo is not None

    data = report.to_dict()
    json.dumps(data)                                   # JSON-serialisable
    assert data["quality_counts"]["Best"] == 3 and data["result"] == "*"
    assert {p["phase"] for p in data["phases"]} == {"Opening", "Middlegame", "Endgame"}


def test_report_result_and_takeaways():
    state = _game()
    mine = [r for r in state.records if r.color == chess.BLACK]
    judgements = {r.ply: _judge(r, Quality.BLUNDER if i == 0 else Quality.BEST,
                                40 if i == 0 else 98, 30 if i == 0 else 0, 300 if i == 0 else 0)
                  for i, r in enumerate(mine)}
    result = GameResult("0-1", chess.BLACK, "resignation")
    report = build_report(state.records, 0, chess.BLACK, judgements, {}, {}, 95, 2000, 1500,
                          result)
    assert report.score == 1.0 and report.outcome_text() == "Win"
    assert report.elo.from_result == 1800
    notes = takeaways(report)
    assert any("short of your 95%" in n for n in notes)
    assert any("1 blunder" in n for n in notes)


def test_report_ignores_prefix_moves():
    state = GameState(chess.Board())
    for san in ("e4", "e5"):
        state.push_san(san)
    prefixed = GameState(state.board)        # PGN start: the two moves are history
    prefixed.push_san("Nf3")
    report = build_report(prefixed.records, prefixed.prefix_plies, chess.WHITE, {}, {}, {},
                          80, 1500, 1500, None)
    assert report.moves == 1 and report.accuracy is None and report.elo is None
    assert takeaways(report) == ["Play a few moves to build up a report."]
