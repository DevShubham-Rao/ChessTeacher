import chess
import pytest

from core.game import GameOverError, GameState, IllegalMoveError, material_balance
from core.positions import parse_fen, parse_pgn


def test_push_records_and_undo():
    g = GameState(chess.Board())
    rec = g.push_san("e4")
    assert (rec.ply, rec.san, rec.color) == (1, "e4", chess.WHITE)
    assert rec.fen_before == chess.STARTING_FEN
    g.push_san("e5")
    assert g.ply_count == 2 and g.turn == chess.WHITE
    assert g.undo(5) == 2
    assert g.board.fen() == chess.STARTING_FEN


def test_illegal_move_rejected():
    g = GameState(chess.Board())
    with pytest.raises(IllegalMoveError):
        g.push(chess.Move.from_uci("e2e5"))
    with pytest.raises(IllegalMoveError):
        g.push_san("Ke2")


def test_checkmate_ends_game():
    g = GameState(chess.Board())
    for san in ["f3", "e5", "g4", "Qh4#"]:
        g.push_san(san)
    result = g.outcome()
    assert result.result == "0-1" and result.reason == "checkmate"
    assert "Black wins by checkmate" in g.status_text()
    with pytest.raises(GameOverError):
        g.push_san("a3")


def test_threefold_repetition_is_claimed_automatically():
    g = GameState(chess.Board())
    for san in ["Nf3", "Nf6", "Ng1", "Ng8"] * 2:
        g.push_san(san)
    assert g.outcome().reason == "threefold repetition"


def test_resign_and_undo_clears_it():
    g = GameState(chess.Board())
    g.push_san("e4")
    g.resign(chess.BLACK)
    assert g.outcome().result == "1-0"
    g.undo()
    assert g.outcome() is None


def test_pgn_prefix_is_protected_from_undo():
    g = GameState(parse_pgn("1. e4 e5 2. Ke2 Ke7 *"))
    assert g.prefix_plies == 4 and g.session_plies == 0
    assert g.undo() == 0
    g.push_san("Ke1")
    assert g.undo(3) == 1
    assert g.ply_count == 4


def test_board_at_and_records_from_custom_fen():
    g = GameState(parse_fen("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1"))
    g.push_san("e4")
    g.push_san("Kd6")
    assert g.board_at(0).fen() == "8/8/8/4k3/8/8/4P3/4K3 w - - 0 1"
    assert g.board_at(1).piece_at(chess.E4) == chess.Piece.from_symbol("P")


def test_pgn_export_has_headers_and_setup_fen():
    g = GameState(parse_fen("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1"))
    g.push_san("e4")
    pgn = g.to_pgn({"White": "You", "Black": "Stockfish bot (1500)"})
    assert '[White "You"]' in pgn
    assert '[FEN "8/8/8/4k3/8/8/4P3/4K3 w - - 0 1"]' in pgn
    assert '[SetUp "1"]' in pgn
    assert "1. e4 *" in pgn


def test_material_balance():
    assert material_balance(chess.Board()) == 0
    assert material_balance(parse_fen("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")) == 5
