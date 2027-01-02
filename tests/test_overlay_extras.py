"""Move explanations, the steady 'position read' indicator, the show/hide-all switch,
and the readable side panel."""
import chess
import pytest
from PySide6.QtCore import QRect

from analytics.classify import Quality
from analytics.move_explain import explain, judgement_text, line_for, recommendation_text
from analytics.screen_insight import demo_insight
from core.settings import OverlaySettings, SessionConfig
from engine.types import Line

ITALIAN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def _line(board, ucis, cp=0, mate=None):
    pv = tuple(chess.Move.from_uci(u) for u in ucis)
    return Line(1, pv[0], board.san(pv[0]), cp, mate, pv, board.variation_san(pv), 20)


# ------------------------------------------------------------------ explanations
def test_explains_development():
    board = chess.Board(ITALIAN)
    why = explain(board, _line(board, ["b1c3"]))
    assert why.reasons[0] == "Logical developing move: gets the knight into the game, aimed at the center"
    assert why.line_text.startswith("3. Nc3")


def test_explains_winning_material_and_mate():
    board = chess.Board("r3k2r/ppp2ppp/2n5/3q4/8/2N5/PPP2PPP/R2QKB1R w KQkq - 0 1")
    why = explain(board, _line(board, ["c3d5"]))
    assert why.reasons[0].startswith("Free piece: the queen") and why.strong
    mate = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
    assert explain(mate, _line(mate, ["a1a8"], mate=1)).term == "Back-rank mate"


def test_a_recapture_is_not_called_winning_a_piece():
    prev = chess.Board("r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4")
    take = chess.Move.from_uci("b5c6")
    board = prev.copy()
    board.push(take)
    without = explain(board, _line(board, ["d7c6", "e1g1"]))
    assert without.reasons[0].startswith(("Wins material: a piece", "Free piece"))          # no context: looks like a win
    with_prev = explain(board, _line(board, ["d7c6", "e1g1"]), (prev, take))
    assert with_prev.reasons[0] == "Recapture: takes back the bishop on c6"


def test_explains_a_fork():
    fork = chess.Board("4k3/8/8/r3q3/1N6/8/8/7K w - - 0 1")
    why = explain(fork, _line(fork, ["b4c6"]))
    assert why.reasons[0] == "Fork: hits the queen on e5 and the rook on a5 at once"


def test_recommendation_text_compares_with_best():
    insight = demo_insight(80)
    text = recommendation_text(insight, chess.WHITE)
    assert insight.recommended.san in text and insight.best.san in text and "target" in text


def test_judgement_text_says_what_a_blunder_allowed():
    from analytics.classify import judge_move
    from engine.types import AnalysisResult

    before = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2")
    blunder = chess.Move.from_uci("d8g5")                 # ...Qg5?? Nxg5
    pre = AnalysisResult(1, before.fen(), before.turn, (
        _line(before, ["b8c6", "f1b5"], cp=-30), _line(before, ["d8g5", "f3g5"], cp=-900)), 20, True)
    after = before.copy()
    after.push(blunder)
    post_lines = (_line(after, ["f3g5"], cp=900),)
    post = AnalysisResult(2, after.fen(), after.turn, post_lines, 20, True)
    j = judge_move(before.ply(), before, blunder, pre, post)
    assert j.quality is Quality.BLUNDER
    text = judgement_text(before, j, pre.lines, post.lines)
    assert "allowed Nxg5" in text and "queen" in text and "better was Nc6" in text


def test_line_for_falls_back_to_a_one_move_line():
    board = chess.Board()
    line = line_for(board, chess.Move.from_uci("e2e4"), ())
    assert line.san == "e4" and line.pv == (chess.Move.from_uci("e2e4"),)


# ------------------------------------------------------------------ panel + settings
def test_panel_shows_why_and_scales_text():
    from ui.screen_overlay import PanelContext, render_panel_html

    insight = demo_insight(80)
    html = render_panel_html(insight, OverlaySettings(), PanelContext())
    assert "Logical developing move" in html and "Recommended for your 80%" in html
    plain = render_panel_html(insight, OverlaySettings(show_explanations=False), PanelContext())
    assert "Logical developing move" not in plain
    big = render_panel_html(insight, OverlaySettings(text_size="xlarge"), PanelContext())
    assert "26.6pt" in big and "26.6pt" not in html                 # 14pt base x 1.9 headline


def test_new_settings_round_trip_and_validate():
    s = OverlaySettings(toggle_hotkey="F9", text_size="xlarge", show_status_frame=False,
                        show_seen_board=False, show_explanations=False)
    back = SessionConfig.from_dict(SessionConfig(overlay=s).to_dict()).overlay
    assert back == s.validated()
    bad = OverlaySettings(toggle_hotkey="Win+Q", text_size="huge").validated()
    assert bad.toggle_hotkey == "F8" and bad.text_size == "large"


def test_parse_hotkey():
    from ui.hotkey import MOD_CONTROL, MOD_SHIFT, parse_hotkey

    assert parse_hotkey("F8") == (0, 0x77)
    assert parse_hotkey("Ctrl+Shift+O") == (MOD_CONTROL | MOD_SHIFT, ord("O"))
    assert parse_hotkey("Off") is None and parse_hotkey("Hyper+?") is None


def test_setup_has_hotkey_text_size_and_indicator_options(qapp):
    from ui.setup_screen import SetupScreen

    screen = SetupScreen(SessionConfig(overlay=OverlaySettings(toggle_hotkey="F10", text_size="normal",
                                                               show_seen_board=False)))
    assert screen.ov_hotkey.currentData() == "F10"
    assert screen.ov_text_size.currentData() == "normal"
    assert not screen.ov_info_boxes["show_seen_board"].isChecked()
    screen.ov_all_btn.click()
    cfg = screen.config().overlay
    assert cfg.show_seen_board and cfg.show_status_frame and cfg.show_explanations
    assert cfg.toggle_hotkey == "F10"


# ------------------------------------------------------------------ in the page
@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from ui.screen_practice import ScreenPracticePage
    from core.settings import EngineSettings

    pages = []

    def make(overlay=None):
        p = ScreenPracticePage(EngineSettings(), chess.WHITE, overlay=overlay)
        pages.append(p)
        return p

    yield make
    for p in pages:
        p.stop()
        for w in (p.overlay, p.hud, p.arrow_overlay, p.detection_overlay, p.status_frame):
            w.close()


def _show_board(p, monkeypatch, board):
    from ui.screen_debug import render_board_image

    screen = {"image": render_board_image(board, chess.WHITE, p._templates, 480)}
    seen_frame = []

    def capture(rect):
        seen_frame.append(p.status_frame.isVisible())
        return screen["image"]

    monkeypatch.setattr(p, "capture_rect", capture)
    monkeypatch.setattr(p, "_analyse", lambda note: setattr(p, "note", note))
    return screen, seen_frame


def test_position_read_indicator_is_steady(page, monkeypatch):
    from ui.screen_debug import render_board_image

    p = page()
    board = chess.Board()
    screen, frame_visible = _show_board(p, monkeypatch, board)
    p._board_selected(QRect(0, 40, 300, 300))
    assert p.seen.level == "ok" and "32 pieces" in p.seen.detail
    assert p.status_frame.isVisible() and p.overlay.seen.state is p.seen
    # The frame sits around the board, and is never hidden for a scan (no flashing).
    assert p.status_frame.geometry().contains(QRect(0, 40, 300, 300))
    board.push_san("e4")
    screen["image"] = render_board_image(board, chess.WHITE, p._templates, 480)
    p._scan()
    assert "last move e4" in p.seen.detail and p.seen.last_move == chess.Move.from_uci("e2e4")
    assert frame_visible and all(frame_visible[1:])
    # An unreadable board turns it red.
    screen["image"] = render_board_image(chess.Board("8/8/8/8/8/8/8/8 w - - 0 1"), chess.WHITE,
                                         p._templates, 480)
    monkeypatch.undo()
    monkeypatch.setattr(p, "capture_rect", lambda rect: screen["image"])
    p._scan()
    assert p.seen.level == "ok"                    # one odd scan (animation?) is ignored ...
    p._scan()
    assert p.seen.level == "bad"                   # ... but a lasting one turns it red


def test_hide_all_overlays_and_bring_them_back(page, monkeypatch):
    p = page()
    _show_board(p, monkeypatch, chess.Board())
    p._board_selected(QRect(0, 40, 300, 300))
    p._hud_area_selected(QRect(500, 60, 280, 160))
    p.insight = demo_insight(80)
    p._update_arrows()
    assert p.arrows and p.overlay.isVisible() and p.hud.isVisible() and p.arrow_overlay.isVisible()
    p.toggle_all_overlays()
    assert not any(w.isVisible() for w in (p.overlay, p.hud, p.arrow_overlay, p.status_frame))
    assert p.arrows == [] and "Show all overlays" in p.all_btn.text()
    p._scan()                                          # scanning keeps going while hidden
    assert not p.overlay.isVisible()
    p.toggle_all_overlays()
    assert all(w.isVisible() for w in (p.overlay, p.hud, p.arrow_overlay, p.status_frame))
    assert p.arrows and "Hide all overlays" in p.all_btn.text()


def test_side_panel_button_and_close(page, monkeypatch):
    p = page()
    _show_board(p, monkeypatch, chess.Board())
    p._board_selected(QRect(0, 40, 300, 300))
    assert p.overlay.isVisible() and p.overlay_btn.text() == "Side panel: On"
    p.overlay.toggle.click()
    assert not p.overlay.isVisible() and p.overlay_btn.text() == "Side panel: Off"
    p._toggle_overlay()
    assert p.overlay.isVisible()


def test_indicators_can_be_switched_off(page, monkeypatch):
    p = page(OverlaySettings(show_status_frame=False, show_seen_board=False))
    _show_board(p, monkeypatch, chess.Board())
    p._board_selected(QRect(0, 40, 300, 300))
    assert not p.status_frame.isVisible()
    assert p.overlay.seen.isHidden() and p.app_seen.isHidden()
