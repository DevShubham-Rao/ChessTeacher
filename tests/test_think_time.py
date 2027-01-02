"""Move timer: target time + range from the position, estimated clock, big display."""
import chess
import pytest
from PySide6.QtCore import QRect

from analytics.think_time import ClockEstimate, ThinkKind, closedness, fmt_seconds, is_trade, plan
from core.settings import EngineSettings, OverlaySettings, TimeControl
from engine.types import AnalysisResult, Line
from tests.conftest import wait_until

BLITZ = TimeControl(5, 0)
RAPID = TimeControl(15, 10)
FRENCH_LOCKED = "r1bqk2r/pp1nbppp/2n1p3/2ppP3/3P1P2/2PB1N2/PP4PP/RNBQK2R w KQkq - 3 8"
KID_LOCKED = "r1bq1rk1/pppnn1bp/3p2p1/3Pp3/2P1Pp2/2N2P2/PP2BBPP/R2QNRK1 w - - 0 13"
RECAPTURE = "r1bqkbnr/1ppp1ppp/p1B5/4p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 4"   # 4.Bxc6, ...dxc6/bxc6


def _result(board, scored, depth=18):
    """Hand-made engine result: (uci, cp) pairs, best first."""
    lines = []
    for rank, (uci, cp) in enumerate(scored, 1):
        move = chess.Move.from_uci(uci)
        lines.append(Line(rank, move, board.san(move), cp, None, (move,), board.san(move), depth))
    return AnalysisResult(1, board.fen(), board.turn, tuple(lines), depth, True)


def _quiet_lines(board, n=6, spread=8):
    moves = [m for m in board.legal_moves if not board.is_capture(m)][:n]
    return _result(board, [(m.uci(), 30 - i * spread) for i, m in enumerate(moves)])


def test_closedness_ranks_structures():
    assert closedness(chess.Board()) < 0.3
    assert closedness(chess.Board(FRENCH_LOCKED)) >= 0.45
    assert closedness(chess.Board(KID_LOCKED)) > closedness(chess.Board(FRENCH_LOCKED))
    assert closedness(chess.Board("8/5pk1/6p1/8/1R6/6P1/r4PK1/8 w - - 0 40")) == 0


def test_recapture_is_a_trade_and_nearly_instant():
    board = chess.Board(RECAPTURE)
    result = _result(board, [("d7c6", 10), ("b7c6", 0), ("g8f6", -300)])
    p = plan(board, result, 6, RAPID, RAPID.base_ms, chess.Move.from_uci("b5c6"))
    assert is_trade(board, chess.Move.from_uci("d7c6"), chess.Move.from_uci("b5c6"))
    assert p.kind is ThinkKind.TRADE
    assert p.target_ms <= 6000 and p.min_ms == 0                     # real players: 2-8 s in rapid


def test_only_legal_move_is_instant():
    board = chess.Board("7k/8/8/8/8/8/6q1/7K w - - 0 1")          # Kxg2 is forced
    p = plan(board, _result(board, [("h1g2", 0)]), 6, RAPID, RAPID.base_ms)
    assert p.kind is ThinkKind.FORCED
    assert p.target_ms <= 3000 and p.min_ms == 0


def test_closed_positions_get_more_time_than_the_opening():
    opening = chess.Board()
    closed = chess.Board(KID_LOCKED)
    p_open = plan(opening, _quiet_lines(opening), 6, BLITZ, BLITZ.base_ms)
    p_closed = plan(closed, _quiet_lines(closed), 6, BLITZ, BLITZ.base_ms)
    assert p_open.kind is ThinkKind.OPENING
    assert p_closed.kind is ThinkKind.CLOSED
    assert p_closed.target_ms > 2 * p_open.target_ms
    assert "Locked pawn structure" in p_closed.reasons[0]


def test_range_brackets_the_target_and_respects_the_clock():
    board = chess.Board(KID_LOCKED)
    p = plan(board, _quiet_lines(board), 6, BLITZ, 20_000)       # 20 s left
    assert p.min_ms <= p.target_ms <= p.max_ms
    assert p.max_ms <= 5_000                                           # never > 25% of the clock
    untimed = plan(board, _quiet_lines(board), 6, TimeControl(untimed=True), None)
    assert untimed.target_ms > p.target_ms


def test_longer_time_controls_scale_the_budget():
    board = chess.Board(FRENCH_LOCKED)
    blitz = plan(board, _quiet_lines(board), 6, BLITZ, BLITZ.base_ms)
    rapid = plan(board, _quiet_lines(board), 6, RAPID, RAPID.base_ms)
    assert 1.5 * blitz.target_ms < rapid.target_ms < 4 * blitz.target_ms


def test_target_fits_the_clock_with_increment():
    board = chess.Board("r1bqk2r/ppp2ppp/2n2n2/3pp3/1b1PP3/2N2N2/PPP2PPP/R1BQKB1R w KQkq - 0 6")
    for tc in (TimeControl(3, 2), TimeControl(15, 10)):
        for left in (1_000, 3_000, 10_000, 40_000):
            p = plan(board, _quiet_lines(board), 6, tc, left)
            assert p.min_ms <= p.target_ms <= p.max_ms <= left * 0.25, (tc, left, p)


def test_times_match_real_players():
    """Median seconds measured on Lichess games: 10+0, 1500, a normal and a critical middlegame move."""
    from analytics.think_time import typical_ms

    ten = TimeControl(10, 0)
    normal = typical_ms(ten, 400_000, 18, 33, 1500, ThinkKind.NORMAL)
    critical = typical_ms(ten, 400_000, 18, 33, 1500, ThinkKind.CRITICAL)
    assert 6_000 < normal < 10_000 and normal < critical < 18_000
    assert typical_ms(ten, 400_000, 2, 30, 1500, ThinkKind.OPENING) < 3_500
    assert typical_ms(ten, 400_000, 18, 33, 1100, ThinkKind.NORMAL) > normal        # lower rated players take longer
    assert typical_ms(ten, 10_000, 40, 33, 1500, ThinkKind.CRITICAL) <= 1_200       # almost out of time


def test_status_while_thinking():
    board = chess.Board(FRENCH_LOCKED)
    p = plan(board, _quiet_lines(board), 6, BLITZ, BLITZ.base_ms)
    assert p.status(0)[0] == "early"
    assert p.status(p.target_ms)[0] == "in_range"
    assert p.status(p.max_ms + 1)[0] == "late"


def test_clock_estimate():
    clock = ClockEstimate(TimeControl(3, 2))
    assert clock.remaining_ms == 180_000
    clock.spend(10_000)
    assert clock.remaining_ms == 172_000
    clock.reset()
    assert clock.remaining_ms == 180_000
    assert ClockEstimate(TimeControl(untimed=True)).remaining_ms is None


def test_fmt_seconds():
    assert fmt_seconds(1500) == "1.5s"
    assert fmt_seconds(25_000) == "25s"
    assert fmt_seconds(95_000) == "1:35"


# ------------------------------------------------------------------ in the page
@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from ui.screen_practice import ScreenPracticePage

    pages = []

    def make(color=chess.WHITE, overlay=None, tc=BLITZ):
        p = ScreenPracticePage(EngineSettings(), color, overlay=overlay, time_control=tc)
        pages.append(p)
        return p

    yield make
    for p in pages:
        p.stop()
        for w in (p.overlay, p.hud, p.arrow_overlay, p.detection_overlay):
            w.close()


def test_turn_timer_plan_and_clock_follow_the_game(page, fake_engine, monkeypatch):
    from ui.screen_debug import render_board_image

    now = {"t": 1000.0}
    p = page()
    monkeypatch.setattr(p, "_now", lambda: now["t"])        # the page's move clock only
    p.engine_path = fake_engine
    board = chess.Board()
    screen = {"image": render_board_image(board, chess.WHITE, p._templates, 480)}
    monkeypatch.setattr(p, "capture_rect", lambda rect: screen["image"])
    p._board_selected(QRect(0, 0, 300, 300))
    assert wait_until(lambda: p.think_plan is not None and p._plan_locked, timeout=20)
    state = p.timer_state()
    assert state.my_turn and state.plan.kind is ThinkKind.OPENING
    now["t"] += 4.0                                         # you think for 4 s, then play e4
    board.push_san("e4")
    screen["image"] = render_board_image(board, chess.WHITE, p._templates, 480)
    p._scan()
    assert p.clock.remaining_ms == BLITZ.base_ms - 4000
    assert "took 4.0s" in p.last_think
    assert not p.timer_state().my_turn                     # opponent's clock now
    assert p.timer_state().plan is None
    ctx = p.panel_context()
    assert ctx.last_think and ctx.plan is None


def test_big_display_area_is_picked_saved_and_shown(page):
    from ui.screen_practice import ScreenPracticePage, load_hud_rect

    p = page()
    p._hud_area_selected(QRect(1200, 80, 520, 300))
    assert p.hud.isVisible() and p.hud.geometry() == QRect(1200, 80, 520, 300)
    assert load_hud_rect() == QRect(1200, 80, 520, 300)
    assert p.hud_btn.text() == "Big display: On"
    p._toggle_hud()
    assert not p.hud.isVisible()
    q = ScreenPracticePage(EngineSettings(), chess.WHITE)          # remembered next time
    assert q.hud_rect == QRect(1200, 80, 520, 300)
    q.stop()
    for w in (q.overlay, q.hud, q.arrow_overlay, q.detection_overlay):
        w.close()


def test_big_display_shows_the_useful_numbers(page):
    from analytics.screen_insight import demo_insight
    from ui.screen_overlay import HudData, PanelContext, TimerState

    p = page()
    p.hud.set_data(HudData(TimerState(True, 3000, None, 280_000), demo_insight(80),
                           PanelContext(accuracy=91.0, opp_accuracy=80.0)), OverlaySettings())
    text = " | ".join(t for t, _c, _f in p.hud.lines())
    for expected in ("Win", "Depth 20", "Recommended Nc3", "Best Bb5", "Accuracy", "91%"):
        assert expected in text
    p.hud.resize(500, 300)
    assert not p.hud.grab().isNull()                         # paints without errors


def test_big_display_over_the_board_is_masked_out_of_scans(page):
    p = page()
    p.board_rect = QRect(0, 0, 480, 480)
    p.hud.setGeometry(QRect(300, 300, 400, 200))
    p.hud.show()
    mask = p.current_mask()
    assert mask is not None
    assert (mask.pixel(400, 400) >> 24) & 255                 # covered corner
    assert not (mask.pixel(100, 100) >> 24) & 255             # rest of the board still read


def test_setup_has_timer_and_big_display_options(qapp):
    from core.settings import SessionConfig
    from ui.setup_screen import SetupScreen

    screen = SetupScreen(SessionConfig(overlay=OverlaySettings(show_timer=False, hud_enabled=False)))
    assert not screen.ov_info_boxes["show_timer"].isChecked()
    screen.ov_all_btn.click()
    cfg = screen.config()
    assert cfg.overlay.show_timer and cfg.overlay.hud_enabled
