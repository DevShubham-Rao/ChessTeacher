import chess
import pytest

from analytics.explain import explain_move, primary_idea
from engine.types import Line


def line(board: chess.Board, *ucis: str, mate=None) -> Line:
    moves = tuple(chess.Move.from_uci(u) for u in ucis)
    return Line(1, moves[0], board.san(moves[0]), 0, mate, moves, "", 10)


@pytest.mark.parametrize("fen, uci, expected", [
    (chess.STARTING_FEN, "g1f3", "Develops the knight toward the center"),
    (chess.STARTING_FEN, "e2e4", "Stakes a claim in the center"),
    ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "e1g1", "Castles kingside"),
    ("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1", "d1d5", "Wins a queen"),
    ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "a1a8", "Delivers checkmate"),
    ("4k3/P7/8/8/8/8/8/4K3 w - - 0 1", "a7a8q", "Promotes to a queen"),
    ("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "b5c7", "Checks the king and hits the rook"),
    ("4k3/8/4p3/8/4N3/8/8/4K3 w - - 0 1", "e4d6", "Gives check"),
    ("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", "e2e4", "Pushes the passed pawn"),
    ("4k3/8/8/8/8/8/8/R3K3 w - - 0 1", "a1d1", "open d-file"),
    ("r1bqkbnr/ppp2ppp/2np4/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 4", "f1b5",
     "Pins the knight on c6"),
    ("r1bqkb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq - 4 4", "h2h3",
     "Takes g4 away from the knight"),
])
def test_primary_ideas(fen, uci, expected):
    board = chess.Board(fen)
    assert expected in primary_idea(board, line(board, uci))


def test_rescue_attacked_piece():
    board = chess.Board("4k3/8/8/8/3p4/4N3/8/4K3 w - - 0 1")   # pawn on d4 attacks e3
    assert "to safety" in primary_idea(board, line(board, "e3g4"))


def test_consequence_mentions_reply_for_weaker_moves():
    board = chess.Board()
    text = explain_move(board, line(board, "g2g4", "d7d5"), win_loss=7.0)
    assert text.endswith("but allows …d5")
    assert explain_move(board, line(board, "e2e4"), win_loss=0.5) == "Stakes a claim in the center"
    assert "nearly as strong" in explain_move(board, line(board, "d2d4"), win_loss=3.0)


def test_forced_mate_line():
    board = chess.Board()
    assert primary_idea(board, line(board, "e2e4", mate=5)) == "Forces mate in 5"
