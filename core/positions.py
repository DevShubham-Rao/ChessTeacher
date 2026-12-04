"""Parsing and validating custom start positions (FEN / PGN drills)."""
from __future__ import annotations

import io
from dataclasses import dataclass

import chess
import chess.pgn

from core.settings import SessionConfig, StartMode


class PositionError(ValueError):
    """Raised when a custom FEN/PGN cannot be used as a start position."""


_STATUS_MESSAGES = {
    chess.STATUS_NO_WHITE_KING: "White has no king",
    chess.STATUS_NO_BLACK_KING: "Black has no king",
    chess.STATUS_TOO_MANY_KINGS: "Too many kings",
    chess.STATUS_TOO_MANY_WHITE_PAWNS: "White has more than 8 pawns",
    chess.STATUS_TOO_MANY_BLACK_PAWNS: "Black has more than 8 pawns",
    chess.STATUS_PAWNS_ON_BACKRANK: "Pawns on the first/last rank",
    chess.STATUS_TOO_MANY_WHITE_PIECES: "White has more than 16 pieces",
    chess.STATUS_TOO_MANY_BLACK_PIECES: "Black has more than 16 pieces",
    chess.STATUS_BAD_CASTLING_RIGHTS: "Castling rights don't match rook/king placement",
    chess.STATUS_INVALID_EP_SQUARE: "Invalid en-passant square",
    chess.STATUS_OPPOSITE_CHECK: "The side not to move is in check",
    chess.STATUS_TOO_MANY_CHECKERS: "Impossible number of checking pieces",
    chess.STATUS_IMPOSSIBLE_CHECK: "Impossible check configuration",
}


@dataclass
class PositionSummary:
    board: chess.Board
    description: str


def _check_board(board: chess.Board) -> None:
    status = board.status()
    if status != chess.STATUS_VALID:
        problems = [msg for flag, msg in _STATUS_MESSAGES.items() if status & flag]
        raise PositionError("; ".join(problems) or "Illegal position")
    if board.is_game_over(claim_draw=False):
        raise PositionError(f"Position is already finished ({board.result()})")


def parse_fen(fen: str) -> chess.Board:
    fen = fen.strip()
    if not fen:
        raise PositionError("Enter a FEN string")
    try:
        board = chess.Board(fen)
    except ValueError as exc:
        raise PositionError(f"Malformed FEN: {exc}") from exc
    _check_board(board)
    return board


def parse_pgn(pgn_text: str) -> chess.Board:
    """Return the board at the end of the PGN mainline (move stack preserved)."""
    if not pgn_text.strip():
        raise PositionError("Paste a PGN")
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise PositionError("No game found in PGN text")
    if game.errors:
        raise PositionError(f"PGN error: {game.errors[0]}")
    board = game.end().board()
    _check_board(board)
    return board


def looks_like_fen(text: str) -> bool:
    text = text.strip()
    return "\n" not in text and text.count("/") == 7 and not text.startswith(("[", "1."))


def parse_any(text: str) -> tuple[chess.Board, str]:
    """Auto-detect FEN vs PGN. Returns (board, "FEN" | "PGN")."""
    if not text.strip():
        raise PositionError("Paste a FEN or PGN")
    if looks_like_fen(text):
        return parse_fen(text), "FEN"
    return parse_pgn(text), "PGN"


def load_start_board(config: SessionConfig) -> chess.Board:
    if config.start_mode is StartMode.FEN:
        return parse_fen(config.start_fen)
    if config.start_mode is StartMode.PGN:
        return parse_pgn(config.start_pgn)
    return chess.Board()


def describe(board: chess.Board) -> str:
    side = "White" if board.turn == chess.WHITE else "Black"
    return f"Move {board.fullmove_number}, {side} to move, {len(board.piece_map())} pieces"
