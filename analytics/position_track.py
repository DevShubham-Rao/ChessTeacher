"""Following a game from screen scans: which moves turn one position into another,
and whose turn it is when that can't be worked out from the moves."""
from __future__ import annotations

import chess

MAX_PLIES = 3            # a scan can miss your move + a fast reply (+ a premove)


def _diff(board: chess.Board, target: dict[chess.Square, chess.Piece]) -> set[chess.Square]:
    current = board.piece_map()
    return {sq for sq in set(current) | set(target) if current.get(sq) != target.get(sq)}


def find_moves(board: chess.Board, target_fen: str, max_plies: int = MAX_PLIES) -> list[chess.Move] | None:
    """Shortest list of legal moves leading from `board` to the piece placement
    `target_fen` (a board FEN), or None. [] means the placement is unchanged.

    Only moves starting on a square that still differs from the target are tried,
    so even three plies stay cheap."""
    target = chess.Board(None)
    target.set_board_fen(target_fen)
    goal = target.piece_map()
    work = board.copy(stack=False)

    def search(depth: int) -> list[chess.Move] | None:
        diff = _diff(work, goal)
        if not diff:
            return []
        if depth == 0 or len(diff) > 4 * depth:          # a ply changes at most 4 squares
            return None
        for move in list(work.legal_moves):
            if move.from_square not in diff:
                continue
            work.push(move)
            rest = search(depth - 1)
            work.pop()
            if rest is not None:
                return [move] + rest
        return None

    for depth in range(max_plies + 1):
        found = search(depth)
        if found is not None:
            return found
    return None


def movers(old: chess.Board, new: chess.Board) -> set[chess.Color]:
    """Colours of the pieces that arrived on a square between two placements."""
    out = set()
    for sq, piece in new.piece_map().items():
        if old.piece_at(sq) != piece:
            out.add(piece.color)
    return out


def turn_from_marks(board: chess.Board, marked: set[chess.Square]) -> chess.Color | None:
    """Sites highlight the last move's from- and to-square. The piece standing on a
    highlighted square is the one that just moved, so the other side is to move.
    None when there is no clear answer (no highlight, or pieces of both colours,
    e.g. the last move plus a piece you have selected)."""
    if not marked or len(marked) > 4:
        return None
    colors = {board.piece_at(sq).color for sq in marked if board.piece_at(sq) is not None}
    if len(colors) != 1:
        return None
    return not colors.pop()
