import chess
import pytest

from core.positions import PositionError, load_start_board, parse_fen, parse_pgn
from core.settings import SessionConfig, StartMode


def test_valid_fen():
    board = parse_fen("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    assert board.turn == chess.WHITE
    assert len(board.piece_map()) == 3


@pytest.mark.parametrize("fen, fragment", [
    ("not a fen", "Malformed"),
    ("8/8/8/8/8/8/8/4K3 w - - 0 1", "Black has no king"),
    ("7k/5QQ1/8/8/8/8/8/4K3 b - - 0 1", "finished"),   # black is already checkmated
    ("", "Enter a FEN"),
])
def test_bad_fen(fen, fragment):
    with pytest.raises(PositionError, match=fragment):
        parse_fen(fen)


def test_pgn_continues_from_final_position_with_history():
    # The Bongcloud: offbeat openings are just legal moves.
    board = parse_pgn("1. e4 e5 2. Ke2 Ke7 *")
    assert len(board.move_stack) == 4
    assert board.piece_at(chess.E2) == chess.Piece(chess.KING, chess.WHITE)
    assert board.turn == chess.WHITE


def test_pgn_with_illegal_move_is_rejected():
    with pytest.raises(PositionError):
        parse_pgn("1. e4 e5 2. Ke3?? Qh4 3. Kxh7 *")


def test_parse_any_detects_format():
    from core.positions import parse_any

    _, kind = parse_any("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    assert kind == "FEN"
    board, kind = parse_any("1. e4 e5 2. Nf3 Nc6")
    assert kind == "PGN" and len(board.move_stack) == 4
    with pytest.raises(PositionError):
        parse_any("   ")


def test_load_start_board_dispatch():
    assert load_start_board(SessionConfig()).fen() == chess.STARTING_FEN
    cfg = SessionConfig(start_mode=StartMode.FEN, start_fen="8/8/8/4k3/8/8/4P3/4K3 b - - 0 1")
    assert load_start_board(cfg).turn == chess.BLACK


def test_all_practice_presets_are_valid():
    from core import openings
    from core.positions import parse_fen, parse_pgn
    from core.settings import StartMode

    assert set(openings.groups()) == {"Meme openings", "Openings", "Endgame drills"}
    for p in openings.PRESETS:
        board = parse_fen(p.text) if p.mode is StartMode.FEN else parse_pgn(p.text)
        assert not board.is_game_over(), p.name
    assert openings.find("Bongcloud").text.startswith("1. e4 e5 2. Ke2")


def test_setup_screen_preset_fills_position(qapp):
    from core.settings import SessionConfig, StartMode
    from ui.setup_screen import SetupScreen

    screen = SetupScreen(SessionConfig())
    idx = screen.preset_combo.findData("Fried Liver Attack")
    screen.preset_combo.setCurrentIndex(idx)
    screen._on_preset()
    cfg = screen.config()
    assert cfg.start_mode is StartMode.PGN and "Nxf7" in cfg.start_pgn
    assert screen.preset_combo.currentIndex() == 0
    screen.preset_combo.setCurrentIndex(screen.preset_combo.findData("Lucena position (rook endgame)"))
    screen._on_preset()
    assert screen.config().start_mode is StartMode.FEN
    assert screen.position_status.objectName() == "statusOk"
