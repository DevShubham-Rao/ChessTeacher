"""Playing styles, openings, and the controls you use during a game."""
import chess
import pytest
from PySide6.QtCore import QRect

from analytics.move_explain import recommendation_text
from analytics.screen_insight import RECOMMENDED, build_insight
from analytics.style import BALANCED, STYLES, features, get_style, pick
from core import repertoire
from core.settings import EngineSettings, OverlaySettings, SessionConfig, SettingsStore
from engine.types import AnalysisResult, Line
from tests.conftest import wait_until

BOARD = QRect(0, 40, 300, 300)


def _result(board, scored, final=True):
    lines = []
    for rank, (pv, cp) in enumerate(scored, 1):
        moves = tuple(chess.Move.from_uci(u) for u in pv.split())
        lines.append(Line(rank, moves[0], board.san(moves[0]), cp, None, moves, "", 18))
    return AnalysisResult(1, board.fen(), board.turn, tuple(lines), 18, final)


# White can castle or take the knight on e5 - scored as nearly equal for the engine.
CHOICE = chess.Board("r1bqk2r/ppp2ppp/3p1n2/2b1n3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 6")
CHOICE_LINES = [("e1g1 e8g8", 30), ("f3e5 e8g8 e1g1 f8e8 d2d3", 20), ("a2a3 a7a6", 5), ("h2h3 a7a6", -10)]


# ------------------------------------------------------------------ styles
def test_styles_are_listed_and_greedy_attacker_exists():
    assert STYLES[0].key == BALANCED and len({s.key for s in STYLES}) == len(STYLES) >= 10
    assert get_style("greedy_attacker").name == "Greedy attacker"
    known = features(CHOICE.fen(), _result(CHOICE, CHOICE_LINES).lines[0])
    assert all(set(s.weights) <= set(known) for s in STYLES)          # no weight without a measure


def test_greedy_attacker_takes_material_and_classical_castles():
    result = _result(CHOICE, CHOICE_LINES)
    greedy = build_insight(CHOICE, result, 80, "greedy_attacker")
    assert greedy.recommended.san == "Nxe5" and "material" in greedy.source_why
    assert build_insight(CHOICE, result, 80, "classical").recommended.san == "O-O"
    assert "Greedy attacker style" in recommendation_text(greedy, chess.WHITE)


def test_style_never_exceeds_the_accuracy_limit_or_skips_a_mate():
    board = chess.Board("6k1/5ppp/8/3q4/8/8/5PPP/3QR1K1 w - - 0 1")
    # Re8# is mate; Qxd5 grabs a queen. A greedy style must still mate.
    mate = Line(1, chess.Move.from_uci("e1e8"), "Re8#", 9999, 1, (chess.Move.from_uci("e1e8"),), "", 18)
    grab = Line(2, chess.Move.from_uci("d1d5"), "Qxd5", 1500, None, (chess.Move.from_uci("d1d5"),), "", 18)
    assert pick(board, get_style("greedy_attacker"), [(mate, 0), (grab, 0.4)], 5.0)[0] == 0
    poisoned = _result(CHOICE, [("e1g1 e8g8", 30), ("c4f7 e8f7", -400), ("f3e5 d6e5", -300)])
    for style in STYLES[1:]:
        assert build_insight(CHOICE, poisoned, 80, style.key).recommended.san == "O-O"


def test_balanced_is_the_old_recommendation():
    result = _result(CHOICE, CHOICE_LINES)
    old, new = build_insight(CHOICE, result, 80), build_insight(CHOICE, result, 80, BALANCED, None)
    assert old == new and old.source == "accuracy" and old.recommended_title == "Recommended for your 80%"


# ------------------------------------------------------------------ openings
def test_every_opening_line_is_legal_and_starts_from_move_one():
    for slot in repertoire.SLOTS:
        assert len(repertoire.for_slot(slot)) >= 8
    first = {repertoire.WHITE: [None], repertoire.BLACK_E4: ["e4"], repertoire.BLACK_D4: ["d4", "c4", "Nf3"]}
    for opening in repertoire.OPENINGS:
        assert repertoire.book(opening.key)                 # parses every line
        for san in first[opening.slot]:
            board = chess.Board()
            if san:
                board.push_san(san)
            move, name = repertoire.book_move(board, [opening.key])
            assert name == opening.name and board.is_legal(move)


def test_book_works_without_move_history_and_only_for_your_side():
    board = chess.Board()
    for san in ("e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6", "Nc3"):
        board.push_san(san)
    reread = chess.Board(board.fen())
    reread.fullmove_number = 1
    assert repertoire.book_move(reread, ["italian", "najdorf"])[0].uci() == "a7a6"
    assert repertoire.book_move(reread, ["italian"]) is None
    board.push_san("h5")
    assert repertoire.book_move(board, ["italian", "najdorf"]) is None


def test_opening_beats_style_and_waits_until_it_is_scored():
    board = chess.Board()
    book = repertoire.book_move(board, ["english"])
    lines = [("e2e4", 35), ("d2d4", 30), ("c2c4", 15)]
    insight = build_insight(board, _result(board, lines), 80, "attacker", book)
    assert insight.recommended.san == "c4" and insight.recommended_title == "Your opening: English Opening"
    early = build_insight(board, _result(board, lines[:2], final=False), 80, "attacker", book)
    assert early.recommended is None
    missing = build_insight(board, _result(board, lines[:2]), 80, "attacker", book)
    assert missing.recommended is not None and missing.source == "style"


# ------------------------------------------------------------------ settings
def test_choices_are_validated_and_survive_the_settings_screen(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    bad = OverlaySettings(style="nope", opening_white="najdorf", opening_black_e4=7).validated()
    assert (bad.style, bad.opening_white, bad.opening_black_e4) == (BALANCED, "", "")

    from ui.main_window import MainWindow
    store = SettingsStore(tmp_path / "settings.json")
    store.save(SessionConfig(screen_practice=True))
    window = MainWindow(store)
    try:
        window._start_session(window.setup_screen.config())
        window.screen_page.change_settings({"style": "greedy_attacker", "opening_white": "evans",
                                            "arrow_good": False})
        window.show_setup()
        for overlay in (window.setup_screen.config().overlay, store.load().overlay):
            assert (overlay.style, overlay.opening_white, overlay.arrow_good) == ("greedy_attacker", "evans", False)
    finally:
        window.close()


# ------------------------------------------------------------------ in the page
@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from ui.screen_practice import ScreenPracticePage

    pages = []

    def make(board, engine=None, color=chess.WHITE):
        p = ScreenPracticePage(engine or EngineSettings(), color)
        pages.append(p)
        p.shown_board = board.copy()                       # what "the screen" shows
        from ui.screen_debug import render_board_image
        p.capture_rect = lambda rect: render_board_image(p.shown_board, p.color, p._templates, 480)
        p._snap = lambda rect: rect
        p._board_selected(BOARD)
        p.timer.stop()                                     # scans only when the test asks
        return p

    yield make
    for p in pages:
        p.stop()
        p.overlay.close()


def test_arrow_buttons_work_during_a_game_and_both_copies_agree(page):
    p = page(CHOICE)
    p.board = CHOICE.copy()
    p.insight = p._build_insight(p.board, _result(CHOICE, CHOICE_LINES))
    p._update_arrows()
    assert any(a.kind == RECOMMENDED for a in p.arrows)
    p.overlay.controls.chips["arrow_recommended"].click()
    assert not any(a.kind == RECOMMENDED for a in p.arrows) and p.arrows
    assert not p.controls.chips["arrow_recommended"].isChecked()
    p.controls.chips["show_arrows"].click()
    assert p.arrows == [] and not p.overlay.controls.chips["arrow_best"].isEnabled()
    p.overlay.controls.chips["show_arrows"].click()
    assert p.arrows


def test_style_and_opening_change_the_recommendation_at_once(page):
    p = page(CHOICE)
    p.board = CHOICE.copy()
    p.insight = p._build_insight(CHOICE.copy(), _result(CHOICE, CHOICE_LINES))
    p.change_settings({"style": "greedy_attacker"})
    assert p.insight.recommended.san == "Nxe5"
    p.change_settings({"style": "classical"})
    assert p.insight.recommended.san == "O-O"
    start = chess.Board()
    p.board = start.copy()
    p.insight = p._build_insight(start, _result(start, [("e2e4", 35), ("c2c4", 15)]))
    p.change_settings({"opening_white": "english"})
    assert p.insight.recommended.san == "c4"
    # The opponent's moves are never steered by your style.
    p.color = chess.BLACK
    assert p._build_insight(start, _result(start, [("e2e4", 35), ("c2c4", 15)])).source == "accuracy"


def test_compact_controls_show_only_your_sides_openings(page):
    controls = page(chess.Board()).overlay.controls
    controls.more_btn.click()
    assert not controls.combos["opening_white"].isHidden() and controls.combos["opening_black_e4"].isHidden()
    controls.set_state(OverlaySettings(), chess.BLACK, 1500)
    assert controls.combos["opening_white"].isHidden() and not controls.combos["opening_black_d4"].isHidden()


def test_reset_rereads_the_board_and_keeps_your_grades(page, fake_engine):
    p = page(CHOICE)
    p.engine_path = fake_engine
    p._scan()
    assert wait_until(lambda: p.insight is not None and p.arrows)
    before = p.board.copy()
    move = next(iter(before.legal_moves))
    before.fullmove_number = 9
    p.moves_seen = [(before.ply(), before, move)]
    p.judgements = {before.ply(): "kept"}
    p.board.remove_piece_at(chess.A2)                       # the app got the position wrong
    p.overlay.controls.reset_btn.click()
    assert p.board is None and p.arrows == [] and p.seen.level == "warn"
    assert wait_until(lambda: p.board is not None)
    p.timer.stop()
    assert p.board.board_fen() == CHOICE.board_fen()
    assert p.judgements[before.ply()] == "kept" and p.board.ply() > before.ply()
    assert wait_until(lambda: p.insight is not None and p.arrows)      # arrows come back


def test_switch_turn(page):
    p = page(CHOICE)
    p._scan()
    assert p.board.turn == chess.WHITE
    p.controls.turn_btn.click()
    assert p.board.turn == chess.BLACK and "set by you" in p.seen.detail
    p._scan()                                              # the next scan keeps your choice
    assert p.board.turn == chess.BLACK
    checked = chess.Board("4k3/8/8/8/8/8/4q3/4K3 w - - 0 1")
    p.board = checked.copy()
    p.controls.turn_btn.click()                            # White is in check, so it must be White's turn
    assert p.board.turn == chess.WHITE


def test_even_trades_and_unfinished_lines_are_not_wins_or_sacrifices():
    from analytics.style import _lasting_swing
    board = chess.Board()
    for san in ("e4", "d5"):
        board.push_san(san)
    line = lambda text: [chess.Move.from_uci(u) for u in text.split()]          # noqa: E731
    assert _lasting_swing(board, line("e4d5 d8d5 b1c3 d5a5 d2d4")) == 0
    assert _lasting_swing(board, line("b1c3 d5e4")) == 0                          # recapture not shown yet
    assert _lasting_swing(board, line("e4d5 g8f6 c2c4 c7c6 d2d4")) == 1


def test_page_fits_a_small_window(page):
    assert page(chess.Board()).minimumSizeHint().height() < 640


def test_scrolling_over_a_picker_does_not_change_it(page):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    combo = page(chess.Board()).controls.combos["style"]
    wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.NoButton,
                        Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(combo, wheel)
    assert combo.currentData() == BALANCED


def test_reset_at_a_new_game_starts_fresh(page):
    p = page(chess.Board())
    p.moves_seen = [(40, CHOICE.copy(), next(iter(CHOICE.legal_moves)))]
    p.judgements = {40: "old game"}
    p.reset_board()
    assert wait_until(lambda: p.board is not None)
    p.timer.stop()
    assert p.judgements == {} and p.moves_seen == [] and p.board.fullmove_number == 1


def test_even_trade_is_not_called_winning_material():
    board = chess.Board("rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
    even = build_insight(board, _result(board, [("e4d5 d8d5 b1c3 d5a5 d2d4", 30)]), 80, "greedy_attacker")
    assert "material" not in even.source_why
