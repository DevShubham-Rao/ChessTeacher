"""Every chess term is used for a position that really shows it."""
import chess
import pytest

from analytics.chess_terms import GLOSSARY
from analytics.move_explain import explain
from engine.types import Line


def why(fen, pv, cp=50, mate=None, prev=None):
    board = chess.Board(fen)
    moves = tuple(chess.Move.from_uci(u) for u in pv.split())
    return explain(board, Line(1, moves[0], board.san(moves[0]), cp, mate, moves, "", 18), prev)


def terms(*args, **kwargs):
    found = [r.partition(":")[0] for r in why(*args, **kwargs).reasons]
    assert set(found) <= set(GLOSSARY)
    return found


def after(sans):
    board = chess.Board()
    for san in sans.split():
        board.push_san(san)
    return board.fen()


@pytest.mark.parametrize("term, fen, pv, extra", [
    ("Back-rank mate", "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "a1a8", {}),
    ("Smothered mate", "6rk/6pp/7N/8/8/8/8/6K1 w - - 0 1", "h6f7", {}),
    ("Scholar's mate", after("e4 e5 Bc4 Nc6 Qh5 Nf6"), "h5f7", {}),
    ("Checkmate", "7k/1R6/8/8/8/8/R7/6K1 w - - 0 1", "a2a8", {}),
    ("Forced mate", "7k/8/8/8/8/8/R7/1R4K1 w - - 0 1", "b1b7 h8g8 a2a8", {"mate": 2}),
    ("Double check", "4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1", "e4d6 e8d7", {}),
    ("Discovered check", "4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1", "e4c3 e8d7", {}),
    ("Discovered attack", "3q3k/6pp/8/8/8/3B4/8/3R3K w - - 0 1", "d3c4", {}),
    ("Skewer", "8/8/8/3k3q/8/8/8/R5K1 w - - 0 1", "a1a5 d5e6 a5h5", {}),
    ("Royal fork", "q3k3/8/8/3N4/8/8/8/6K1 w - - 0 1", "d5c7 e8d7 c7a8", {}),
    ("Pin", "4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1", "f1b5", {}),
    ("Trapped piece", "2r1r1k1/5pb1/1q2n1p1/3pNbPp/PB1P1P1P/5B2/1P1Q2K1/R3R3 b - - 0 29",
     "c8c2 d2c2 f5c2 b4c3 e6f4", {"cp": 691}),
    ("Removing the defender", "r1bq1rk1/ppp1p1bp/2n3p1/3p2B1/3Pn3/5N2/PPP1BPPP/RN1QK2R b KQ - 10 10",
     "f8f3 e2f3 e4g5 c2c3 g5f3 d1f3 a7a5", {"cp": 707}),
    ("Deflection", "3r1rk1/ppq2pp1/2b1pn1p/4R3/7P/1P1B3N/P1P1Q1P1/5R1K b - - 5 20",
     "f6g4 e2g4 c7e5 h3f4 a7a6", {"cp": 584}),
    ("Decoy", "6k1/5pp1/8/8/8/8/1B6/K6R w - - 0 1", "h1h8 g8h8 b2g7 h8g7 a1b2", {}),
    ("Desperado", "7r/ppp2R2/7b/3p2k1/3P2q1/2P3R1/PP4PP/6K1 b - - 15 32", "g4g3 h2g3 h8c8 f7d7", {"cp": 447}),
    ("Greek gift", after("e4 e6 d4 d5 Nc3 Nf6 e5 Nfd7 Nf3 Be7 Bd3 O-O h4 a6"),
     "d3h7 g8h7 f3g5 h7g8 d1h5 f8e8", {"cp": 300}),
    ("Exchange sacrifice", "2r3k1/5ppp/8/8/4n3/2N5/PPP2PPP/6K1 b - - 0 20", "c8c3 b2c3 e4c3 g1f1 g7g6", {}),
    ("Gambit", after("e4 e5"), "f2f4 e5f4 g1f3 g7g5 h2h4 g5g4", {"cp": -20}),
    ("Zugzwang", "8/5B2/8/7R/4kP2/Q7/6P1/6K1 w - - 1 61", "h5a5 e4f4 a3f3", {"mate": 2}),
    ("Opposition", "8/8/3k4/8/8/2K5/3P4/8 w - - 0 50", "c3d4", {}),
    ("Underpromotion", "8/3P1k2/8/8/8/8/8/6K1 w - - 0 1", "d7d8n", {}),
    ("En passant", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6", {}),
    ("Luft", "3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 30", "h2h3", {}),
    ("Prophylaxis", after("e4 e5 Nf3 d6"), "h2h3", {}),
    ("Outpost", "4k3/p6p/8/8/4P3/2N5/8/4K3 w - - 0 30", "c3d5", {}),
    ("Fianchetto", after("Nf3 d5 g3 Nf6"), "f1g2", {}),
    ("Alekhine's gun", "5r2/1p1rqpk1/p4R1p/2PpP1pP/3P2P1/P4Q2/8/5RK1 w - - 0 40", "f3f5 e7e8", {}),
    ("Connects the rooks", "r4rk1/p3ppbp/1pp2qp1/8/3P4/1QP5/PP3PPP/RN3RK1 w - - 0 15", "b1d2", {}),
    ("Pawn break", after("d4 d5 Nf3 Nf6 e3 e6 Bd3 Be7"), "c2c4", {}),
    ("Pawn storm", "r1bq1rk1/ppp1bppp/2n2n2/3p4/3P2P1/2N1BP2/PPPQ3P/2KR1BNR w - - 0 10", "g4g5", {}),
    ("Castling", after("e4 e5 Nf3 Nc6 Bc4 Bc5"), "e1g1", {}),
    ("Logical developing move", chess.STARTING_FEN, "g1f3", {}),
])
def test_term_is_spotted(term, fen, pv, extra):
    assert term in terms(fen, pv, **extra)


def test_intermezzo_comes_before_the_expected_recapture():
    before = chess.Board("3q2k1/pp6/2n5/1B6/8/8/PPP3PP/4K3 w - - 0 1")
    take = chess.Move.from_uci("b5c6")
    board = before.copy()
    board.push(take)
    assert terms(board.fen(), "d8h4 g2g3 b7c6", prev=(before, take))[0] == "Intermezzo"
    assert terms(board.fen(), "b7c6", prev=(before, take))[0] == "Recapture"


def test_no_praise_for_moves_that_lose():
    """A losing queen check is not a "sacrifice that works", and a piece they can take forks nothing."""
    fen = "8/4R1bk/p1q3pp/1p6/3Q2P1/1B1P4/P4P1P/6K1 b - - 0 30"
    assert terms(fen, "c6h1 g1h1 b5b4 d4g7", mate=-2) == ["Losing"]
    assert "Fork" not in terms("r3k3/1p3q2/8/8/8/3N4/8/6K1 w - - 0 1", "d3c5 b7b6", cp=-400)
    assert "Fork" not in terms("4k3/2b5/3r1p2/8/2N5/8/8/6K1 w - - 0 1", "c4e5 f6e5", cp=-900)


def test_comment_says_what_the_term_means():
    text = why("q3k3/8/8/3N4/8/8/8/6K1 w - - 0 1", "d5c7 e8d7 c7a8").comment
    assert "Royal fork" in text and "king and the queen" in text
