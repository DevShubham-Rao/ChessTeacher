"""One-line, human-readable descriptions of a candidate move.

Pure board heuristics, checked in priority order: mate, promotion, castling,
captures, sacrifices, checks/forks/threats, rescuing or defending pieces,
development, pawn play, rook files, then a generic fallback. A short
consequence clause is appended for weaker candidates (e.g. "but allows …Qb6").
"""
from __future__ import annotations

import chess

from analytics.classify import material_net_after
from core.game import PIECE_VALUES
from engine.types import Line

NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
         chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
PLURAL = {chess.PAWN: "pawns", chess.KNIGHT: "knights", chess.BISHOP: "bishops",
          chess.ROOK: "rooks", chess.QUEEN: "queens", chess.KING: "kings"}
CENTER = {chess.square(f, r) for f in range(2, 6) for r in range(2, 6)}


def _value(piece_type: int) -> int:
    return PIECE_VALUES.get(piece_type, 100 if piece_type == chess.KING else 0)


def is_hanging(board: chess.Board, square: int) -> bool:
    """Attacked and either undefended or attackable by a cheaper piece."""
    return _hanging(board, square)


def _hanging(board: chess.Board, square: int) -> bool:
    piece = board.piece_at(square)
    if piece is None:
        return False
    attackers = board.attackers(not piece.color, square)
    if not attackers:
        return False
    if not board.attackers(piece.color, square):
        return True
    cheapest = min(_value(board.piece_at(sq).piece_type) for sq in attackers)
    return cheapest < _value(piece.piece_type)


def _is_passed(board: chess.Board, square: int, color: chess.Color) -> bool:
    file, rank = chess.square_file(square), chess.square_rank(square)
    ahead = range(rank + 1, 8) if color == chess.WHITE else range(0, rank)
    for f in (file - 1, file, file + 1):
        if 0 <= f <= 7:
            for r in ahead:
                p = board.piece_at(chess.square(f, r))
                if p and p.piece_type == chess.PAWN and p.color != color:
                    return False
    return True


def _pinned_by(after: chess.Board, square: int, color: chess.Color) -> int | None:
    """An enemy piece (not a pawn) pinned to its king by the piece on `square`."""
    for sq in chess.SquareSet(after.occupied_co[not color]):
        piece = after.piece_at(sq)
        if piece.piece_type in (chess.PAWN, chess.KING) or not after.is_pinned(not color, sq):
            continue
        if square in after.pin(not color, sq):
            return sq
    return None


def _denied_square(board: chess.Board, after: chess.Board, move: chess.Move,
                   color: chess.Color) -> tuple[int, int] | None:
    """A square the pushed pawn now covers that an enemy minor piece could use."""
    for sq in after.attacks(move.to_square):
        if after.piece_at(sq) is not None or sq in board.attacks(move.from_square):
            continue
        for attacker in after.attackers(not color, sq):
            victim = after.piece_at(attacker)
            if victim.piece_type in (chess.KNIGHT, chess.BISHOP):
                return sq, victim.piece_type
    return None


def _targets(after: chess.Board, square: int, color: chess.Color) -> list[int]:
    """Enemy pieces the piece on `square` now attacks that are worth attacking."""
    mover = after.piece_at(square)
    out = []
    for sq in after.attacks(square):
        victim = after.piece_at(sq)
        if victim is None or victim.color == color:
            continue
        if victim.piece_type == chess.KING:
            out.append(sq)
        elif _value(victim.piece_type) > _value(mover.piece_type) or not after.attackers(victim.color, sq):
            if victim.piece_type != chess.PAWN or not after.attackers(victim.color, sq):
                out.append(sq)
    return sorted(out, key=lambda s: -_value(after.piece_at(s).piece_type))


def primary_idea(board: chess.Board, line: Line) -> str:
    move = line.move
    piece = board.piece_at(move.from_square)
    if piece is None:
        return "Plays " + board.san(move)
    color, kind = piece.color, piece.piece_type
    to_name = chess.square_name(move.to_square)
    after = board.copy(stack=False)
    after.push(move)

    if after.is_checkmate():
        return "Delivers checkmate"
    if line.mate is not None and line.mate > 0:
        return f"Forces mate in {line.mate}"
    if move.promotion:
        return f"Promotes to a {NAMES[move.promotion]}"
    if board.is_castling(move):
        side = "kingside" if board.is_kingside_castling(move) else "queenside"
        return f"Castles {side}, tucking the king away"

    captured = board.piece_at(move.to_square)
    if board.is_en_passant(move):
        return "Captures en passant"
    if captured is not None:
        net = material_net_after(board, move)
        cname = NAMES[captured.piece_type]
        if net >= 2:
            return f"Wins a {cname}"
        if captured.piece_type == kind:
            return f"Trades {PLURAL[kind]}"
        if net <= -2:
            return f"Gives up the {NAMES[kind]} for a {cname}"
        return f"Captures the {cname} on {to_name}"

    if kind not in (chess.PAWN, chess.KING) and material_net_after(board, move) <= -2:
        return f"Sacrifices the {NAMES[kind]} on {to_name}"

    targets = _targets(after, move.to_square, color)
    names = [NAMES[after.piece_at(sq).piece_type] for sq in targets]
    if after.is_check():
        others = [n for n in names if n != "king"]
        return f"Checks the king and hits the {others[0]}" if others else "Gives check"
    if len(names) >= 2:
        return f"Forks the {names[0]} and the {names[1]}"
    if names:
        return f"Attacks the {names[0]} on {chess.square_name(targets[0])}"
    pinned = _pinned_by(after, move.to_square, color)
    if pinned is not None:
        return f"Pins the {NAMES[after.piece_at(pinned).piece_type]} on {chess.square_name(pinned)}"

    if _hanging(board, move.from_square):
        return f"Moves the attacked {NAMES[kind]} to safety"
    rescued = [sq for sq in chess.SquareSet(board.occupied_co[color])
               if sq != move.from_square and _hanging(board, sq) and not _hanging(after, sq)]
    if rescued:
        sq = rescued[0]
        return f"Defends the {NAMES[board.piece_at(sq).piece_type]} on {chess.square_name(sq)}"

    back_rank = 0 if color == chess.WHITE else 7
    if (kind in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == back_rank
            and board.fullmove_number <= 15):
        return f"Develops the {NAMES[kind]}" + (" toward the center" if move.to_square in CENTER else "")

    if kind == chess.PAWN:
        file = chess.square_file(move.to_square)
        if _is_passed(after, move.to_square, color):
            return "Pushes the passed pawn"
        if file in (3, 4) and board.fullmove_number <= 15:
            return "Stakes a claim in the center"
        denied = _denied_square(board, after, move, color)
        if denied is not None:
            sq, victim = denied
            return f"Takes {chess.square_name(sq)} away from the {NAMES[victim]}"
        return f"Gains space on the {'queenside' if file < 4 else 'kingside'}"

    if kind == chess.ROOK:
        file = chess.square_file(move.to_square)
        pawns = [chess.square(file, r) for r in range(8)
                 if (p := after.piece_at(chess.square(file, r))) and p.piece_type == chess.PAWN]
        if not pawns:
            return f"Puts the rook on the open {chess.FILE_NAMES[file]}-file"
        if not any(after.piece_at(sq).color == color for sq in pawns):
            return f"Puts the rook on the half-open {chess.FILE_NAMES[file]}-file"
    if kind == chess.KING and len(board.piece_map()) <= 12:
        return "Activates the king"
    if kind == chess.QUEEN:
        return "Activates the queen"
    return f"Repositions the {NAMES[kind]}"


def consequence(board: chess.Board, line: Line, win_loss: float) -> str:
    reply = ""
    if len(line.pv) > 1:
        after = board.copy(stack=False)
        after.push(line.pv[0])
        try:
            reply = ("…" if after.turn == chess.BLACK else "") + after.san(line.pv[1])
        except (ValueError, AssertionError):
            reply = ""
    if win_loss <= 1.5:
        return ""
    if win_loss <= 4.0:
        return " — nearly as strong"
    if win_loss <= 9.0:
        return f", but allows {reply}" if reply else ", but slightly passive"
    return f", but {reply} puts you on the back foot" if reply else ", but concedes ground"


def explain_move(board: chess.Board, line: Line, win_loss: float = 0.0) -> str:
    return primary_idea(board, line) + consequence(board, line, win_loss)
