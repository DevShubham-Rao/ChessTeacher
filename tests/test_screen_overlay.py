"""Screen overlay: move grading, recommended move, arrows, settings and the setup card."""
import json

import chess

from analytics.classify import Quality
from analytics.screen_insight import (COLORS, RECOMMENDED, arrows_for, build_insight,
                                      demo_insight, game_accuracy)
from core.settings import InfoPlacement, OverlaySettings, SessionConfig
from engine.types import AnalysisResult, Line

ALL_ON = {RECOMMENDED: True, **{q: True for q in Quality}}


def _result(board, scored):
    lines = []
    for rank, (uci, cp) in enumerate(scored, 1):
        move = chess.Move.from_uci(uci)
        lines.append(Line(rank, move, board.san(move), cp, None, (move,), board.san(move), 18))
    return AnalysisResult(1, board.fen(), board.turn, tuple(lines), 18, True, nodes=2_000_000, seconds=1.5)


def test_every_move_gets_a_grade_and_best_comes_first():
    insight = demo_insight(80)
    assert [m.quality for m in insight.moves] == [
        Quality.BEST, Quality.EXCELLENT, Quality.GOOD, Quality.INACCURACY,
        Quality.MISTAKE, Quality.BLUNDER]
    assert insight.best.san == "Bb5"
    assert all(a.win_loss <= b.win_loss for a, b in zip(insight.moves, insight.moves[1:]))


def test_recommended_move_follows_target_accuracy():
    assert demo_insight(99).recommended.quality is Quality.BEST
    assert demo_insight(95).recommended.quality is Quality.EXCELLENT
    assert demo_insight(80).recommended.quality is Quality.GOOD
    assert demo_insight(60).recommended.quality is Quality.MISTAKE
    assert sum(m.recommended for m in demo_insight(80).moves) == 1


def test_win_chance_and_eval_are_from_the_right_side():
    board = chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
    insight = build_insight(board, _result(board, [("e7e5", -40)]), 80)
    assert insight.eval_text() == "+0.40"                 # white POV
    assert insight.win_chance < 50                         # black (to move) is worse
    assert insight.win_chance_for(chess.WHITE) > 50


def test_one_arrow_per_grade_and_recommended_on_top():
    insight = demo_insight(80)
    arrows = arrows_for(insight, ALL_ON)
    kinds = [a.kind for a in arrows]
    assert kinds[-1] == RECOMMENDED                         # drawn last = on top
    assert set(kinds) == {RECOMMENDED, *[q for q in Quality if q is not Quality.BRILLIANT]}
    rec = arrows[-1]
    shared = next(a for a in arrows if a.kind is Quality.GOOD)
    assert rec.move == shared.move and rec.width < shared.width   # both colours stay visible
    assert rec.color == COLORS[RECOMMENDED]


def test_arrow_switches_turn_kinds_off():
    insight = demo_insight(80)
    only_best = arrows_for(insight, {Quality.BEST: True})
    assert [a.kind for a in only_best] == [Quality.BEST]
    assert arrows_for(insight, {}) == []


def test_game_accuracy_average():
    from analytics.classify import MoveJudgement
    j = lambda acc: MoveJudgement(1, chess.WHITE, "e4", Quality.GOOD, 50, 48, 2, acc, 10,  # noqa: E731
                                  "e4", chess.Move.from_uci("e2e4"))
    assert game_accuracy([]) is None
    assert game_accuracy([j(90), j(70)]) == 80


def test_overlay_settings_round_trip_and_defaults():
    cfg = SessionConfig(overlay=OverlaySettings(info_placement=InfoPlacement.BOTH, arrow_blunder=True,
                                                show_depth=False))
    loaded = SessionConfig.from_dict(json.loads(json.dumps(cfg.to_dict())))
    assert loaded.overlay == cfg.overlay.validated()
    assert loaded.overlay.info_placement is InfoPlacement.BOTH
    old = SessionConfig.from_dict({"bot_elo": 1500})              # settings from before this feature
    assert old.overlay == OverlaySettings()
    bad = SessionConfig.from_dict({"overlay": {"info_placement": "nowhere"}})
    assert bad.overlay.info_placement is InfoPlacement.OVERLAY


def test_panel_html_shows_everything_and_respects_switches():
    from ui.screen_overlay import PanelContext, render_panel_html

    insight = demo_insight(80)
    full = render_panel_html(insight, OverlaySettings(), PanelContext(note="Move detected",
                                                                      engine_state="deepening",
                                                                      accuracy=91.4, accuracy_moves=3))
    for text in ("Win chance", "Depth", "Recommended", "Nc3", "Bb5", "All moves", "91.4%",
                 "Blunder", "searching deeper"):
        assert text in full
    lean = render_panel_html(insight, OverlaySettings(show_all_moves=False, show_depth=False,
                                                      show_legend=False), PanelContext())
    assert "All moves" not in lean and "Depth" not in lean and "Recommended" in lean


def test_setup_card_round_trips_and_previews(qapp):
    from ui.setup_screen import SetupScreen

    cfg = SessionConfig(screen_practice=True, overlay=OverlaySettings(
        info_placement=InfoPlacement.APP, arrow_good=False, show_eval=False))
    screen = SetupScreen(cfg)
    assert screen.config().overlay == cfg.validated().overlay
    assert not screen.ov_preview.pixmap().isNull()
    screen.ov_all_btn.click()
    overlay = screen.config().overlay
    assert overlay.arrow_blunder and overlay.arrow_good and overlay.show_eval
    screen.ov_arrows.setChecked(False)
    assert not screen.ov_arrow_boxes["arrow_best"].isEnabled()


def test_overlay_preview_draws_arrows_only_when_enabled(qapp):
    from ui.screen_overlay import overlay_preview

    with_arrows = overlay_preview(OverlaySettings(), 80)
    without = overlay_preview(OverlaySettings(show_arrows=False), 80)
    assert with_arrows.size() == without.size()
    assert with_arrows != without
