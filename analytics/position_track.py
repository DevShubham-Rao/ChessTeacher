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


# ------------------------------------------------------------------ premoves
def _slide(pieces: dict[chess.Square, chess.Piece], move: chess.Move) -> dict[chess.Square, chess.Piece]:
    """The placement a site shows after a premove: the piece simply jumps there."""
    out = dict(pieces)
    piece = out.pop(move.from_square, None)
    if piece is None:
        return out
    out[move.to_square] = chess.Piece(move.promotion, piece.color) if move.promotion else piece
    step = chess.square_file(move.to_square) - chess.square_file(move.from_square)
    if piece.piece_type == chess.KING and abs(step) == 2:             # castling
        rank = chess.square_rank(move.from_square)
        rook = out.pop(chess.square(7 if step > 0 else 0, rank), None)
        if rook is not None:
            out[chess.square(5 if step > 0 else 3, rank)] = rook
    return out


def placement(board: chess.Board, premoves=()) -> str:
    """Board FEN as it looks on screen while ``premoves`` are waiting."""
    pieces = board.piece_map()
    for move in premoves:
        pieces = _slide(pieces, move)
    shown = chess.Board(None)
    shown.set_piece_map(pieces)
    return shown.board_fen()


def _could_move(piece: chess.Piece, a: chess.Square, b: chess.Square) -> bool:
    """Could this piece ever go from a to b (ignoring what stands in between)?"""
    if piece.piece_type == chess.PAWN:
        up = 1 if piece.color == chess.WHITE else -1
        rank, ranks = chess.square_rank(a), chess.square_rank(b) - chess.square_rank(a)
        files = abs(chess.square_file(b) - chess.square_file(a))
        return ranks == up and files <= 1 or (ranks == 2 * up and not files and rank == (1 if up == 1 else 6))
    empty = chess.Board(None)
    empty.set_piece_at(a, piece)
    if b in empty.attacks(a):
        return True
    return (piece.piece_type == chess.KING and a in (chess.E1, chess.E8)
            and abs(b - a) == 2 and chess.square_rank(a) == chess.square_rank(b))


def find_premoves(board: chess.Board, target_fen: str, color: chess.Color,
                  plan: tuple[chess.Move, ...] = (), waiting: tuple[chess.Move, ...] = ()) -> list[chess.Move] | None:
    """Premoves of ``color`` that explain ``target_fen`` while the other side is still to
    move: the start of the suggested ``plan``, or any one or two of your pieces having moved
    after the ones already ``waiting`` (kept in front, in the order they were entered)."""
    for n in range(len(plan), 0, -1):
        if placement(board, plan[:n]) == target_fen:
            return list(plan[:n])
    if waiting:
        shown = chess.Board(None)
        shown.set_board_fen(placement(board, waiting))
        more = find_premoves(shown, target_fen, color)
        return [*waiting, *more] if more else None
    # shortcut: two new premoves in one scan come back in square order, and one piece premoved
    # twice in one scan isn't recognized; scan faster than every 500 ms if that matters.
    target = chess.Board(None)
    target.set_board_fen(target_fen)
    goal, now = target.piece_map(), board.piece_map()
    diff = _diff(board, goal)
    left = [s for s in diff if s in now and now[s].color == color and s not in goal]
    arrived = [s for s in diff if s in goal and goal[s].color == color]
    if not 1 <= len(left) <= 2 or len(left) != len(arrived) or len(left) + len(arrived) != len(diff):
        return None
    options = {a: [chess.Move(a, b, goal[b].piece_type if goal[b].piece_type != now[a].piece_type else None)
                   for b in arrived if _could_move(now[a], a, b)
                   and (goal[b] == now[a] or now[a].piece_type == chess.PAWN
                        and chess.square_rank(b) in (0, 7) and goal[b].piece_type != chess.KING)]
               for a in left}
    lines = [[m] for a in left for m in options[a]]            # one piece, or castling
    if len(left) == 2:
        lines += [[m, k] for m in options[left[0]] for k in options[left[1]] if m.to_square != k.to_square]
    return next((line for line in lines if placement(board, line) == target_fen), None)


def find_move_and_premoves(board: chess.Board, target_fen: str,
                           color: chess.Color) -> tuple[chess.Move, list[chess.Move]] | None:
    """Your move and a premove right after it, both new since the last scan."""
    for move in board.legal_moves:
        after = board.copy(stack=False)
        after.push(move)
        premoves = find_premoves(after, target_fen, color)
        if premoves:
            return move, premoves
    return None


def resolve_premoves(board: chess.Board, premoves: list[chess.Move], target_fen: str,
                     budget: int = 4000) -> tuple[list[chess.Move], list[chess.Move]] | None:
    """The opponent replied and the site played your waiting premove at once: (moves played,
    premoves still waiting) explaining ``target_fen``, or None."""
    level = [(board, [], list(premoves))]
    while level:
        following = []
        for before, played, queue in level:
            for reply in before.legal_moves:
                budget -= 1
                if budget < 0:
                    return None
                after = before.copy(stack=False)
                after.push(reply)
                if not queue or not after.is_legal(queue[0]):
                    continue                                 # cancelled by the site: a normal single move
                after.push(queue[0])
                moves, rest = played + [reply, queue[0]], queue[1:]
                if placement(after, rest) == target_fen:
                    return moves, rest
                if rest:
                    following.append((after, moves, rest))
        level = following
    return None
