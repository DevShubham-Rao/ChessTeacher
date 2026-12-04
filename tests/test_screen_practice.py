"""Screen practice: recognition pipeline, orientation, calibration, capture checks, engine."""
from pathlib import Path

import chess
import chess.engine
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from core.settings import EngineSettings
from tests.conftest import wait_until

FIXTURE = Path(__file__).with_name("fixtures") / "chesscom_start.png"   # real chess.com capture
GREEN, CREAM = QColor(115, 149, 82), QColor(235, 236, 208)                 # chess.com "green"
HL_LIGHT, HL_DARK = QColor(245, 246, 130), QColor(185, 202, 67)            # last-move highlight
TEST_FENS = [
    chess.STARTING_FEN,
    "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "8/2k5/3p4/p2P1p2/P2P1P2/8/5K2/8 w - - 0 1",
    "r3k2r/1b3ppp/p1nqpn2/1pp5/3P4/2PBPN2/PPQN1PPP/R3K2R w KQkq - 0 1",
]


@pytest.fixture
def page(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))          # debug images + calibration go to tmp
    from ui.screen_practice import ScreenPracticePage

    pages = []

    def make(color=chess.WHITE, engine=None, overlay=None):
        p = ScreenPracticePage(engine or EngineSettings(), color, overlay=overlay)
        pages.append(p)
        return p

    yield make
    for p in pages:
        p.stop()
        p.overlay.close()
        p.detection_overlay.close()


def _cells_to_board(p, image):
    from ui.board_vision import scaled_scan
    return p.board_from_cells(p.scan_cells(scaled_scan(image)))


def _highlights(board):
    """Highlight the squares of both kings and queens, like a last-move marker."""
    squares = [sq for pt in (chess.KING, chess.QUEEN) for c in chess.COLORS for sq in board.pieces(pt, c)]
    return {sq: HL_LIGHT if (chess.square_file(sq) + chess.square_rank(sq)) % 2 else HL_DARK
            for sq in squares}


# ------------------------------------------------------------------ built-in pieces
def test_all_piece_pngs_load(page):
    p = page()
    assert len(p._templates) == 12
    assert len(p.sprite_library.templates) == 12
    assert p.library is p.sprite_library             # nothing calibrated yet


@pytest.mark.parametrize("color", [chess.WHITE, chess.BLACK])
@pytest.mark.parametrize("fen", TEST_FENS)
def test_rendered_board_is_read_back_exactly(page, color, fen):
    from ui.screen_debug import render_board_image

    p = page(color)
    expected = chess.Board(fen)
    image = render_board_image(expected, color, p._templates, 480)
    assert _cells_to_board(p, image).board_fen() == expected.board_fen()


@pytest.mark.parametrize("size", [400, 640, 800])
def test_recognition_survives_rescaling(page, size):
    from ui.screen_debug import render_board_image

    p = page()
    expected = chess.Board(TEST_FENS[1])
    image = render_board_image(expected, chess.WHITE, p._templates, size)
    assert _cells_to_board(p, image).board_fen() == expected.board_fen()


def test_black_orientation_is_not_flipped_twice(page):
    from ui.board_vision import scaled_scan
    from ui.screen_debug import render_board_image

    p = page(chess.BLACK)
    image = scaled_scan(render_board_image(chess.Board(), chess.BLACK, p._templates, 480))
    cells = p.scan_cells(image)
    # From Black's side the top-left square is h1 (a white rook) ...
    assert cells[0][0][0] == chess.Piece(chess.ROOK, chess.WHITE)
    # ... and the scanned board still has White's king on e1.
    assert p.board_from_cells(cells).king(chess.WHITE) == chess.E1


# ------------------------------------------------------------------ calibration
@pytest.mark.parametrize("orientation", [chess.WHITE, chess.BLACK])
@pytest.mark.parametrize("size", [400, 787])
def test_calibrated_pieces_work_on_any_square_colour_and_highlight(page, orientation, size):
    """Learn from a start position, then read positions where every piece type
    (including the lone king/queen) sits on the other colour or a highlight."""
    from ui.board_vision import PieceLibrary, read_squares, scaled_scan
    from ui.screen_debug import render_board_image

    p = page(orientation)
    start = scaled_scan(render_board_image(chess.Board(), orientation, p._templates, size, CREAM, GREEN))
    lib, bottom, msg = PieceLibrary.from_start_position(read_squares(start))
    assert lib is not None, msg
    assert bottom == orientation
    p.library = lib
    for fen in TEST_FENS[1:] + ["4k3/8/8/3QK3/8/8/8/q7 w - - 0 1", "8/8/8/2KQ4/2kq4/8/8/8 w - - 0 1"]:
        board = chess.Board(fen)
        image = render_board_image(board, orientation, p._templates, size, CREAM, GREEN, _highlights(board))
        assert _cells_to_board(p, image).board_fen() == board.board_fen(), fen


def test_real_chesscom_board_is_learned_and_read(page):
    """The capture that originally read as an empty board."""
    from ui.board_vision import PieceLibrary, read_squares, scaled_scan

    p = page()
    image = scaled_scan(QImage(str(FIXTURE)))
    assert p.board_from_cells(p.scan_cells(image)).board_fen() != chess.Board().board_fen()
    lib, bottom, _ = PieceLibrary.from_start_position(read_squares(image))
    assert lib is not None and bottom == chess.WHITE
    p.library = lib
    assert p.board_from_cells(p.scan_cells(image)).board_fen() == chess.Board().board_fen()


def _repaint(image, col, row, new_bg):
    """Square (col,row) of a 480px scan with its background swapped (alpha-blended edges)."""
    from ui.board_vision import _diff, _rgb, background
    out = QImage(60, 60, QImage.Format_ARGB32)
    bg = background(image, col, row)
    for y in range(60):
        for x in range(60):
            px = _rgb(image.pixel(col * 60 + x, row * 60 + y))
            a = min(1.0, _diff(px, bg) / 40)
            out.setPixel(x, y, QColor(*[int(px[i] * a + new_bg[i] * (1 - a)) for i in range(3)]).rgb())
    return out


def test_real_chesscom_pieces_recognised_off_their_start_squares(page):
    from ui.board_vision import PieceLibrary, background, read_square, read_squares, scaled_scan

    image = scaled_scan(QImage(str(FIXTURE)))
    lib, _, _ = PieceLibrary.from_start_position(read_squares(image))
    targets = [background(image, 0, 2), background(image, 1, 2),
               (HL_LIGHT.red(), HL_LIGHT.green(), HL_LIGHT.blue()),
               (HL_DARK.red(), HL_DARK.green(), HL_DARK.blue())]
    start = chess.Board()
    for row in (0, 1, 6, 7):
        for col in range(8):
            want = start.piece_at(chess.square(col, 7 - row))
            for bg in targets:
                assert lib.classify(read_square(_repaint(image, col, row, bg), 0, 0))[0] == want
    for bg in targets:
        empty = QImage(60, 60, QImage.Format_ARGB32)
        empty.fill(QColor(*bg))
        assert lib.classify(read_square(empty, 0, 0))[0] is None


def test_calibration_round_trips_to_disk(page, tmp_path):
    from ui.board_vision import PieceLibrary, read_squares, scaled_scan

    lib, _, _ = PieceLibrary.from_start_position(read_squares(scaled_scan(QImage(str(FIXTURE)))))
    path = tmp_path / "pieces.json"
    lib.save(path)
    loaded = PieceLibrary.load(path)
    assert loaded.templates == lib.templates
    path.write_text("not json")
    assert PieceLibrary.load(path) is None


def test_not_a_start_position_is_not_learned(page):
    from ui.board_vision import PieceLibrary, read_squares, scaled_scan
    from ui.screen_debug import render_board_image

    p = page()
    image = scaled_scan(render_board_image(chess.Board(TEST_FENS[1]), chess.WHITE, p._templates, 480))
    lib, _, msg = PieceLibrary.from_start_position(read_squares(image))
    assert lib is None and "not a starting position" in msg


def test_live_scan_learns_pieces_and_follows_a_move(page, monkeypatch):
    """Selecting a board at the start position calibrates automatically, then moves are tracked."""
    from ui.board_vision import PieceLibrary, background, scaled_scan
    from ui.screen_practice import calibration_path

    start_image = scaled_scan(QImage(str(FIXTURE)))          # real chess.com start position

    def after_e4():
        """Play 1.e4 on the real capture: e2 emptied, pawn repainted on e4 (highlighted)."""
        out = start_image.copy()
        painter = QPainter(out)
        painter.fillRect(4 * 60, 6 * 60, 60, 60, QColor(*background(start_image, 4, 6)))
        painter.drawImage(4 * 60, 4 * 60, _repaint(start_image, 4, 6, (245, 246, 130)))
        painter.end()
        return out

    p = page()
    screen = {"image": start_image}
    monkeypatch.setattr(p, "capture_rect", lambda rect: screen["image"])
    analysed = []
    monkeypatch.setattr(p, "_analyse", analysed.append)
    p.debug_check.setChecked(True)
    p._board_selected(QRect(20, 20, 300, 300))
    assert p.library.calibrated
    assert PieceLibrary.load(calibration_path()) is not None
    assert p.board.board_fen() == chess.Board().board_fen()
    after = chess.Board()
    after.push_san("e4")
    screen["image"] = after_e4()
    p._scan()
    assert analysed[-1] == "Move detected"
    assert p.board.board_fen() == after.board_fen()
    assert p.board.turn == chess.BLACK
    # The next page starts with the saved calibration.
    assert page().library.calibrated


def test_orientation_follows_the_screen(page, monkeypatch):
    from ui.screen_debug import render_board_image

    p = page(chess.WHITE)                                  # setting says white ...
    image = render_board_image(chess.Board(), chess.BLACK, p._templates, 480, CREAM, GREEN)
    monkeypatch.setattr(p, "capture_rect", lambda rect: image)   # ... screen shows black at the bottom
    monkeypatch.setattr(p, "_analyse", lambda note: None)
    p.board_rect = QRect(0, 0, 480, 480)
    p.calibrate_now()
    assert p.color == chess.BLACK
    assert p.board.king(chess.WHITE) == chess.E1


# ------------------------------------------------------------------ snapping
def test_selection_including_a_name_bar_snaps_to_the_board(page):
    from ui.board_vision import snap_to_board

    board = QImage(str(FIXTURE))
    tall = QImage(board.width(), board.height() + 17, QImage.Format_ARGB32)
    tall.fill(QColor(38, 36, 33))
    painter = QPainter(tall)
    painter.drawImage(0, 0, board)
    painter.end()
    rect, fit = snap_to_board(tall)
    assert fit > 0.95
    assert rect.y() == 0 and abs(rect.height() - board.height()) <= 4


# ------------------------------------------------------------------ capture checks
def test_inspect_capture_flags_black_and_accepts_real_image(page):
    from ui.screen_debug import inspect_capture

    black = QImage(300, 300, QImage.Format_ARGB32)
    black.fill(QColor(0, 0, 0))
    assert inspect_capture(black).blank
    assert "FAILED" in inspect_capture(black).verdict()
    assert inspect_capture(None).width == 0
    report = inspect_capture(QImage(str(FIXTURE)))
    assert not report.blank
    assert report.verdict().startswith("OK")


def test_end_to_end_screen_test_reports_full_match(page, monkeypatch):
    """Drive the real button; 'screen' capture comes from the test window itself."""
    from ui.board_vision import PieceLibrary, read_squares, scaled_scan

    p = page()
    # Even with a calibrated library for another site, the test uses the bundled PNGs.
    p.library = PieceLibrary.from_start_position(read_squares(scaled_scan(QImage(str(FIXTURE)))))[0]

    def fake_capture(rect):
        from PySide6.QtWidgets import QApplication

        from ui.screen_debug import TestBoardWindow
        windows = [w for w in QApplication.topLevelWidgets()
                   if isinstance(w, TestBoardWindow) and w.isVisible()]
        assert windows, "test board must be on screen while it is captured"
        return windows[-1].grab().toImage()

    monkeypatch.setattr(p, "capture_rect", fake_capture)
    results = []
    original = p._finish_screen_test
    monkeypatch.setattr(p, "_finish_screen_test", lambda r, e: results.append(original(r, e)))
    p.e2e_test_btn.click()
    assert wait_until(lambda: results, timeout=5)
    assert results[0]["ok"], results[0].get("mismatches")
    assert "PASSED" in p.status.text()
    assert p.e2e_test_btn.isEnabled()
    from ui.screen_debug import debug_dir
    assert list(debug_dir().glob("*-e2e-detected.png"))


def test_end_to_end_screen_test_detects_blank_capture(page, monkeypatch):
    p = page()
    black = QImage(400, 400, QImage.Format_ARGB32)
    black.fill(QColor(0, 0, 0))
    monkeypatch.setattr(p, "capture_rect", lambda rect: black)
    result = p._finish_screen_test(QRect(0, 0, 400, 400), chess.Board())
    assert not result["ok"]
    assert "blank" in p.status.text()


def test_capture_test_with_board_saves_images(page, monkeypatch):
    from ui.screen_debug import debug_dir, render_board_image

    p = page()
    image = render_board_image(chess.Board(), chess.WHITE, p._templates, 400)
    monkeypatch.setattr(p, "capture_rect", lambda rect: image)
    p.board_rect = QRect(10, 10, 400, 400)
    p.run_capture_test()
    names = {f.name.split("-", 2)[-1] for f in debug_dir().iterdir()}
    assert {"fullscreen.png", "board-raw.png", "board-detected.png"} <= names
    assert "OK" in p.status.text()
    assert chess.Board().board_fen() in p.debug_log.toPlainText()


def test_board_selected_positions_overlay_and_scans(page, monkeypatch):
    """Regression: MoveOverlay.move used to be a QLabel, so overlay.move() raised."""
    from ui.screen_debug import render_board_image

    p = page()
    image = render_board_image(chess.Board(), chess.WHITE, p._templates, 400)
    monkeypatch.setattr(p, "capture_rect", lambda rect: image)
    analysed = []
    monkeypatch.setattr(p, "_analyse", analysed.append)
    p.debug_check.setChecked(True)
    p._board_selected(QRect(20, 20, 300, 300))
    assert p.timer.isActive()
    assert p.board.board_fen() == chess.Board().board_fen()
    assert analysed == ["Position scanned"]
    assert p.detection_overlay.isVisible()
    assert p.detection_overlay.geometry() == QRect(20, 20, 300, 300)
    assert "Scan" in p.debug_log.toPlainText()


# ------------------------------------------------------------------ engine
def test_stale_engine_path_falls_back_to_bundled_engine(page, tmp_path):
    p = page(engine=EngineSettings(stockfish_path=str(tmp_path / "gone" / "stockfish.exe")))
    assert Path(p.engine_path).is_file()


def _wait_for_insight(p, final=True, timeout=20):
    return wait_until(lambda: p.insight is not None and p.insight.best is not None
                      and (p.insight.final or not final), timeout=timeout)


def test_impossible_position_is_not_sent_to_the_engine(page):
    """An empty scan used to crash Stockfish and leave a dead engine behind."""
    p = page()
    p.board = chess.Board(None)
    p._analyse("Position scanned")
    assert "Can't analyse" in p.status.text() and "no white king" in p.status.text()
    assert p.board is None
    assert p.analyzer is None                       # never started for it
    assert p.arrows == []


def test_engine_failure_is_reported_and_restarted_later(page, fake_engine, monkeypatch):
    import ui.screen_practice as sp

    p = page()
    p.engine_path = fake_engine
    p.board = chess.Board()
    p._analyse("Position scanned")
    assert p.analyzer is not None
    p._on_engine_failed("Engine stopped unexpectedly: engine event loop dead")
    assert p.analyzer is None
    assert "Engine error" in p.status.text()
    p.board = chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
    p._analyse("Move detected")
    assert p.analyzer is None                       # waits ENGINE_RETRY before restarting
    monkeypatch.setattr(sp, "ENGINE_RETRY", 0.0)
    p._analyse("Move detected")
    assert p.analyzer is not None
    assert _wait_for_insight(p)


def test_full_analysis_grades_every_move_and_draws_arrows(page, fake_engine):
    p = page(overlay=None)
    p.engine_path = fake_engine
    p.board = chess.Board()
    p._analyse("Position scanned")
    assert _wait_for_insight(p)
    insight = p.insight
    assert len(insight.moves) == 20                  # every legal move scored (wide search)
    assert insight.recommended is not None
    assert insight.best.quality.value in ("Best", "Brilliant")
    assert p.arrows, "arrows are drawn on your turn"
    assert any(a.kind == "recommended" for a in p.arrows)
    assert p.current_mask() is not None
    p._render()
    text = p.overlay.panel.text()
    for expected in ("Win chance", "Depth", "Recommended", "All moves", "Your accuracy"):
        assert expected in text


def test_deepening_keeps_searching_the_same_position(page, fake_engine):
    p = page()
    p.engine_path = fake_engine
    p.board = chess.Board()
    p._analyse("Position scanned")
    assert _wait_for_insight(p)
    assert wait_until(lambda: p._analysis_kind == "done", timeout=20)
    assert p.insight.depth >= 3                       # fake engine deepens up to depth 8
    first_request = p._request_id
    p._analyse("Position scanned")                    # same position: no restart
    assert p._request_id == first_request


def test_no_arrows_on_opponents_turn_unless_enabled(page, fake_engine):
    from core.settings import OverlaySettings

    black_to_move = chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
    p = page(chess.WHITE)
    p.engine_path = fake_engine
    p.board = black_to_move.copy()
    p._analyse("Move detected")
    assert _wait_for_insight(p)
    assert p.arrows == []
    q = page(chess.WHITE, overlay=OverlaySettings(arrows_on_opponent_turn=True))
    q.engine_path = fake_engine
    q.board = black_to_move.copy()
    q._analyse("Move detected")
    assert _wait_for_insight(q)
    assert q.arrows


def test_played_moves_are_graded_into_accuracy(page, fake_engine, monkeypatch):
    """Follow 1.e4 e5 from screen captures; both moves get graded."""
    from ui.screen_debug import render_board_image

    p = page()
    p.engine_path = fake_engine
    board = chess.Board()
    screen = {"image": render_board_image(board, chess.WHITE, p._templates, 480)}
    monkeypatch.setattr(p, "capture_rect", lambda rect: screen["image"])
    p._board_selected(QRect(0, 0, 300, 300))
    assert _wait_for_insight(p)
    for san in ("e4", "e5"):
        board.push_san(san)
        screen["image"] = render_board_image(board, chess.WHITE, p._templates, 480)
        p._scan()
        assert _wait_for_insight(p)
    assert wait_until(lambda: len(p.judgements) == 2, timeout=20)
    ctx = p.panel_context()
    assert ctx.accuracy is not None and ctx.accuracy_moves == 1
    assert ctx.last_mine.san == "e4" and ctx.last_theirs.san == "e5"


def test_arrows_on_the_board_do_not_confuse_the_scanner(page):
    """Our own arrows are on screen during scans; the mask keeps them out."""
    from analytics.screen_insight import demo_insight, arrows_for
    from core.settings import OverlaySettings
    from ui.board_vision import read_squares, scaled_scan
    from ui.screen_debug import render_board_image
    from ui.screen_overlay import arrow_mask, arrow_switches, paint_arrows

    p = page()
    insight = demo_insight(80)
    board = chess.Board(insight.fen)
    arrows = arrows_for(insight, arrow_switches(OverlaySettings(arrow_mistake=True, arrow_blunder=True)))
    image = render_board_image(board, chess.WHITE, p._templates, 480, CREAM, GREEN)
    painter = QPainter(image)
    paint_arrows(painter, 480, 480, arrows, chess.WHITE)
    painter.end()
    image = scaled_scan(image)
    masked = p.board_from_cells(p.scan_cells(image, squares=read_squares(image, arrow_mask(arrows, chess.WHITE))))
    assert masked.board_fen() == board.board_fen()


def test_info_in_app_window_placement(page, monkeypatch):
    from core.settings import InfoPlacement, OverlaySettings
    from ui.screen_debug import render_board_image

    p = page(overlay=OverlaySettings(info_placement=InfoPlacement.APP))
    image = render_board_image(chess.Board(), chess.WHITE, p._templates, 400)
    monkeypatch.setattr(p, "capture_rect", lambda rect: image)
    monkeypatch.setattr(p, "_analyse", lambda note: None)
    p.show()
    p._board_selected(QRect(0, 0, 400, 400))
    assert p.app_panel.isVisible()
    assert not p.overlay.isVisible()
    assert p.arrow_overlay.isVisible()                # arrows stay on the board


def test_real_engine_analyses_scanned_position(page):
    p = page()
    if not p.engine_path:
        pytest.skip("Stockfish not available")
    p.board = chess.Board()
    p._analyse("Position scanned")
    assert _wait_for_insight(p, timeout=30), p.status.text()
    assert len(p.insight.moves) == 20
    assert p.insight.best.san in {"e4", "d4", "Nf3", "c4", "e3", "g3"}

def test_scans_never_run_inside_each_other(page, monkeypatch):
    """The capture pumps events (debug grid hide); a timer-fired scan must not nest."""
    from ui.screen_debug import render_board_image

    p = page()
    image = render_board_image(chess.Board(), chess.WHITE, p._templates, 400)
    calls = []

    def capture(rect):
        calls.append(rect)
        p._scan()                                  # what a timer firing mid-capture would do
        return image

    monkeypatch.setattr(p, "capture_rect", capture)
    monkeypatch.setattr(p, "_analyse", lambda note: None)
    p.board_rect = QRect(0, 0, 300, 300)
    p._scan()
    assert len(calls) == 1
