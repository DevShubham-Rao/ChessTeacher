"""Plain-language reasons for engine moves, so a suggestion never looks random (Qt-free).

``explain(board, line)`` looks at what the move does on the board (captures, checks,
threats, defence, development, pawn structure, files) and at the engine's own line
(does it win material a few moves later? force mate?). The result is a short list
of reasons plus the line in readable notation, e.g.::

    Bb5  ->  "Pin: the knight on c6 is stuck in front of the king", "Logical developing move: ..."
             line 3.Bb5 a6 4.Ba4 Nf6

Every reason starts with the chess term for the idea (see ``analytics.chess_terms``).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import chess

from analytics.chess_terms import NAMES, VALUES, call, meaning, relative_rank, spot
from engine.types import Line

CENTER = chess.SquareSet([chess.D4, chess.E4, chess.D5, chess.E5])
WIDE_CENTER = chess.SquareSet(chess.BB_CENTER) | chess.SquareSet(
    [chess.C3, chess.D3, chess.E3, chess.F3, chess.C4, chess.F4, chess.C5, chess.F5,
     chess.C6, chess.D6, chess.E6, chess.F6])
LINE_PLIES = 7                      # how much of the engine line to show
SETTLE_PLIES = 4                    # material is judged once captures stop after this many plies

# Reason weights: higher = more important, shown first. STRONG and up is "the point" of a move.
MATE, MATERIAL, FORK, CHECK_W, ATTACK, SAVE, DEFEND, PIN, STRUCTURE, DEVELOP, QUIET = (
    100, 90, 80, 70, 60, 55, 50, 45, 30, 25, 10)
STRONG = ATTACK


@dataclass(frozen=True)
class Explanation:
    san: str
    reasons: tuple[str, ...]          # most important first
    line_text: str                    # engine line, e.g. "3.Bb5 a6 4.Ba4 Nf6"
    weight: int = 0                   # weight of the first reason

    @property
    def summary(self) -> str:
        return "; ".join(self.reasons[:2])

    @property
    def term(self) -> str:
        """The chess term for the main idea, e.g. "Fork"."""
        return self.short.partition(":")[0]

    @property
    def comment(self) -> str:
        """What a commentator would say about the move, and what the term means."""
        return " ".join(t for t in (call(self.term), f"{self.term}: {meaning(self.term)}" if meaning(self.term)
                                    else "") if t)

    @property
    def short(self) -> str:
        return self.reasons[0] if self.reasons else ""

    @property
    def strong(self) -> bool:
        return self.weight >= STRONG


# ------------------------------------------------------------------ helpers
def _name(piece_type: int) -> str:
    return NAMES[piece_type]


def balance(board: chess.Board, color: chess.Color) -> int:
    """Material (pawns) of ``color`` minus the opponent's."""
    total = 0
    for piece in board.piece_map().values():
        total += VALUES[piece.piece_type] * (1 if piece.color == color else -1)
    return total


def _cheapest_attacker(board: chess.Board, color: chess.Color, square: chess.Square) -> int | None:
    values = [100 if board.piece_type_at(s) == chess.KING else VALUES[board.piece_type_at(s)]
              for s in board.attackers(color, square)]
    return min(values) if values else None


def hanging(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    """``color``'s pieces that can be taken for profit: attacked and undefended, or
    attacked by something cheaper. Most valuable first."""
    out = []
    for square, piece in board.piece_map().items():
        if piece.color != color or piece.piece_type == chess.KING:
            continue
        cheapest = _cheapest_attacker(board, not color, square)
        if cheapest is None:
            continue
        defended = bool(board.attackers(color, square))
        if (not defended and cheapest < 100) or cheapest < VALUES[piece.piece_type]:
            out.append(square)
    return sorted(out, key=lambda s: -VALUES[board.piece_type_at(s)])


def is_passed(board: chess.Board, square: chess.Square) -> bool:
    piece = board.piece_at(square)
    if piece is None or piece.piece_type != chess.PAWN:
        return False
    f, r = chess.square_file(square), chess.square_rank(square)
    ahead = range(r + 1, 8) if piece.color == chess.WHITE else range(0, r)
    for ff in (f - 1, f, f + 1):
        if 0 <= ff < 8:
            for rr in ahead:
                other = board.piece_at(chess.square(ff, rr))
                if other == chess.Piece(chess.PAWN, not piece.color):
                    return False
    return True


def _legal_prefix(board: chess.Board, pv: tuple[chess.Move, ...]) -> list[chess.Move]:
    b = board.copy(stack=False)
    out = []
    for move in pv:
        if not b.is_legal(move):
            break
        out.append(move)
        b.push(move)
    return out


def line_text(board: chess.Board, pv: tuple[chess.Move, ...], plies: int = LINE_PLIES) -> str:
    moves = _legal_prefix(board, pv)[:plies]
    return board.variation_san(moves) if moves else ""


def material_swing(board: chess.Board, pv: list[chess.Move], baseline: int | None = None) -> int:
    """Material the side to move gains along the engine line, judged once the
    captures stop (after at least SETTLE_PLIES plies, or the end of the line)."""
    mover = board.turn
    start = balance(board, mover) if baseline is None else baseline
    b = board.copy(stack=False)
    for i, move in enumerate(pv[:12]):
        b.push(move)
        nxt = pv[i + 1] if i + 1 < len(pv) else None
        if i + 1 >= SETTLE_PLIES and (nxt is None or not b.is_capture(nxt)):
            break
    return balance(b, mover) - start


def _material_words(gain: int) -> str:
    return {1: "a pawn", 2: "two pawns' worth of material", 3: "a piece", 4: "a piece and a pawn",
            5: "a rook", 6: "a rook and a pawn", 9: "the queen"}.get(gain, f"material (+{gain})")


def standing(win: float) -> str:
    """Words for a win chance (0-100) from one side's point of view."""
    if win >= 90:
        return "winning"
    if win >= 72:
        return "clearly better"
    if win >= 58:
        return "a bit better"
    if win > 42:
        return "about equal"
    if win > 28:
        return "a bit worse"
    if win > 10:
        return "clearly worse"
    return "losing"


# ------------------------------------------------------------------ explain one move
def explain(board: chess.Board, line: Line,
            prev: tuple[chess.Board, chess.Move] | None = None) -> Explanation:
    """Why the engine likes ``line.move`` in ``board``. ``prev`` is the position before
    the opponent's last move and that move, so recaptures aren't called "wins a piece"."""
    prev_key = (prev[0].fen(), prev[1].uci()) if prev else None
    return _explain_cached(board.fen(), line, prev_key)


@lru_cache(maxsize=4096)
def _explain_cached(fen: str, line: Line, prev_key) -> Explanation:
    board = chess.Board(fen)
    move = line.move
    if not board.is_legal(move):
        return Explanation(line.san, (), "", 0)
    prev = (chess.Board(prev_key[0]), chess.Move.from_uci(prev_key[1])) if prev_key else None
    reasons: list[tuple[int, str]] = []
    add = lambda w, text: reasons.append((w, text))          # noqa: E731

    me, them = board.turn, not board.turn
    piece = board.piece_at(move.from_square)
    captured = board.piece_at(move.to_square)
    if board.is_en_passant(move):
        captured = chess.Piece(chess.PAWN, them)
    after = board.copy(stack=False)
    after.push(move)
    pv = _legal_prefix(board, line.pv or (move,))
    if not pv or pv[0] != move:
        pv = [move]

    # --- named tactics and ideas
    reasons += spot(board, after, move, pv, line.mate, prev, hanging)
    named = {text.partition(":")[0] for _w, text in reasons}

    # --- forced mate / mate
    if after.is_checkmate():
        return Explanation(line.san, (reasons[0][1],), line_text(board, tuple(pv)), MATE)
    if line.mate is not None and line.mate > 0:
        add(MATE, f"Forced mate: checkmate in {line.mate}, whatever they play")
    elif line.mate is not None and line.mate < 0:
        return Explanation(line.san, (f"Losing: this runs into a forced mate in {-line.mate}",),
                           line_text(board, tuple(pv)), QUIET)

    # --- material along the engine line (recaptures measured from before their capture)
    baseline = None
    recapture = False
    if prev is not None and prev[0].is_legal(prev[1]) and prev[0].is_capture(prev[1]):
        check = prev[0].copy(stack=False)
        check.push(prev[1])
        if check.board_fen() == board.board_fen() and any(
                m.to_square == prev[1].to_square for m in pv[0::2][:3]):
            baseline = balance(prev[0], me)          # material before their capture
            recapture = move.to_square == prev[1].to_square
    swing = material_swing(board, pv, baseline)
    if captured is not None and recapture:
        add(MATERIAL if swing > 0 else CHECK_W + 1,
            f"Recapture: takes back the {_name(captured.piece_type)} on {chess.square_name(move.to_square)}"
            + (f" and comes out {_material_words(swing)} up" if swing > 0 else ""))
    elif swing > 0 and not any(w == MATE for w, _ in reasons):
        target = f"{_name(captured.piece_type)} on {chess.square_name(move.to_square)}" if captured else ""
        if captured is not None and captured.piece_type != chess.PAWN and swing >= VALUES[captured.piece_type] \
                and not board.attackers(them, move.to_square):
            add(MATERIAL, f"Free piece: the {target} isn't protected")
        else:
            add(CHECK_W + 1, f"Wins material: {_material_words(swing)}"
                          + (f", starting with the {target}" if captured is not None else " in the engine's line"))
    elif swing < 0 and _cut_short(board, pv):
        pass                                                 # the line stops in the middle of a trade
    elif swing < 0 and "Desperado" not in named and _offered(after, pv, piece.piece_type, captured) \
            and (line.mate or line.cp >= -30):
        add(MATERIAL - 1, _sacrifice(board, after, move, captured, swing))
    elif swing < 0 and line.mate is None and line.cp > -150:
        add(MATERIAL - 5, f"Material: gives up {_material_words(-swing)} in the engine's line"
                          + (", with good play for it" if line.cp >= -30 else ""))
    elif captured is not None:
        ahead = balance(board, me) >= 2 and piece.piece_type != chess.PAWN
        if captured.piece_type == piece.piece_type or VALUES[captured.piece_type] == VALUES[piece.piece_type]:
            pair = (captured.piece_type == chess.BISHOP and piece.piece_type == chess.KNIGHT
                    and len(after.pieces(chess.BISHOP, me)) == 2 and len(after.pieces(chess.BISHOP, them)) == 1)
            add(STRUCTURE + 5, f"{'Simplify' if ahead else 'Bishop pair' if pair else 'Trade'}: "
                               f"{_name(piece.piece_type)} for {_name(captured.piece_type)}"
                               f" on {chess.square_name(move.to_square)}"
                               + (" while you're ahead" if ahead else ""))
        else:
            add(STRUCTURE + 5, f"Trade: takes the {_name(captured.piece_type)} on "
                               f"{chess.square_name(move.to_square)}, and it evens out")

    # --- getting out of check
    if board.is_check():
        add(SAVE + 10, "Out of check: " + (
            "the king steps away" if piece.piece_type == chess.KING else
            "takes the attacker" if captured is not None else "blocks the check"))

    # --- check / fork / attacks created by the moved piece
    if move.promotion:
        add(MATERIAL + 1, "Promotion: the pawn becomes a queen" if move.promotion == chess.QUEEN else
            f"Underpromotion: the pawn becomes a {_name(move.promotion)}")
    targets, loose_pawns = [], []
    if piece is not None:
        for sq in after.attacks(move.to_square):
            target = after.piece_at(sq)
            if target is None or target.color != them or target.piece_type == chess.KING:
                continue
            mover_value = 100 if piece.piece_type == chess.KING else VALUES[move.promotion or piece.piece_type]
            undefended = not after.attackers(them, sq)
            if VALUES[target.piece_type] > mover_value or (undefended and target.piece_type != chess.PAWN):
                targets.append(sq)
            elif undefended:
                loose_pawns.append(sq)
    gives_check = after.is_check()
    targets.sort(key=lambda s: -VALUES[after.piece_type_at(s)])
    developing = piece.piece_type in (chess.KNIGHT, chess.BISHOP) and relative_rank(move.from_square, me) == 1 \
        and board.fullmove_number <= 20
    now_hanging = set(hanging(after, me))
    safe = move.to_square not in now_hanging                 # a threat by a piece they can just take isn't one
    checks = move.to_square in after.checkers()
    where = [f"{_name(after.piece_type_at(t))} on {chess.square_name(t)}" for t in targets[:2]]
    if checks and targets and safe:
        royal = after.piece_type_at(targets[0]) == chess.QUEEN
        add(FORK, f"{'Royal fork' if royal else 'Fork'}: check, and it also hits the {where[0]}")
    elif len(targets) >= 2 and safe:
        add(FORK, f"Fork: hits the {where[0]} and the {where[1]} at once")
    elif gives_check:
        if not named & {"Double check", "Discovered check"}:
            add(CHECK_W, "Check: they have to deal with it first")
    elif targets and safe and "Trapped piece" not in named:
        if VALUES[after.piece_type_at(targets[0])] > VALUES[piece.piece_type] and not captured:
            add(ATTACK, f"Tempo: {'develops and ' if developing else ''}hits the {where[0]} at the same time")
        else:
            add(ATTACK, f"Attack: goes after the {where[0]}")
    elif loose_pawns and safe:
        add(PIN - 1, f"Attack: goes after the loose pawn on {chess.square_name(loose_pawns[0])}")

    # --- pins
    for sq, target in after.piece_map().items():
        if target.color == them and target.piece_type not in (chess.KING, chess.PAWN) \
                and after.is_pinned(them, sq) \
                and not board.is_pinned(them, sq) and (safe or move.to_square not in after.pin(them, sq)):
            add(PIN, f"Pin: the {_name(target.piece_type)} on {chess.square_name(sq)} is stuck in front of the king")
            break

    # --- defence: moving an attacked piece away, or covering one
    was_hanging = hanging(board, me)
    if move.from_square in was_hanging and move.to_square not in now_hanging and not captured:
        add(SAVE, f"Retreat: moves the attacked {_name(piece.piece_type)} to safety")
    else:
        for sq in was_hanging:
            if sq != move.from_square and sq not in now_hanging and after.piece_at(sq) is not None:
                add(DEFEND, f"Defense: protects the {_name(after.piece_type_at(sq))} on {chess.square_name(sq)}")
                break

    # --- opponent threats it stops: squares their pieces wanted
    if piece is not None and piece.piece_type == chess.PAWN and not captured:
        before_cover = board.attacks(move.from_square)
        for sq in after.attacks(move.to_square):
            if sq in before_cover or after.piece_at(sq) is not None or relative_rank(sq, me) > 4 \
                    or any(board.piece_type_at(s) == chess.PAWN for s in board.attackers(me, sq)):
                continue
            for attacker in board.attackers(them, sq):
                kind = board.piece_type_at(attacker)
                if kind in (chess.KNIGHT, chess.BISHOP, chess.QUEEN) and not board.is_pinned(them, attacker):
                    add(STRUCTURE + 2, f"Prophylaxis: keeps the {_name(kind)} out of {chess.square_name(sq)}")
                    break
            else:
                continue
            break

    # --- structure, development and files
    if board.is_castling(move):
        add(DEVELOP + 15, "Castling: king to safety, rook into play")
    if piece is not None and piece.piece_type == chess.PAWN:
        if is_passed(after, move.to_square):
            rank = chess.square_rank(move.to_square) + 1 if me == chess.WHITE else 8 - chess.square_rank(move.to_square)
            if rank >= 5:
                add(STRUCTURE + 10, f"Passed pawn: no enemy pawn can stop it, so keep pushing "
                                   f"({chess.square_name(move.to_square)})")
        if move.to_square in CENTER and board.fullmove_number <= 20:
            add(STRUCTURE, "Center: takes space in the middle")
    if piece is not None and piece.piece_type in (chess.KNIGHT, chess.BISHOP):
        home = 0 if me == chess.WHITE else 7
        if chess.square_rank(move.from_square) == home and board.fullmove_number <= 20:
            if "Fianchetto" not in named:
                add(DEVELOP, f"Logical developing move: gets the {_name(piece.piece_type)} into the game"
                             + (", aimed at the center" if move.to_square in WIDE_CENTER else ""))
        elif move.to_square in WIDE_CENTER and not captured:
            add(QUIET + 5, f"Centralizing: the {_name(piece.piece_type)} gets a better square in the middle")
    if piece is not None and piece.piece_type == chess.ROOK and not captured:
        file_mask = chess.BB_FILES[chess.square_file(move.to_square)]
        own = board.pieces(chess.PAWN, me) & chess.SquareSet(file_mask)
        theirs = board.pieces(chess.PAWN, them) & chess.SquareSet(file_mask)
        letter = chess.FILE_NAMES[chess.square_file(move.to_square)]
        if not own and not theirs:
            add(STRUCTURE, f"Open file: the rook takes the {letter}-file")
        elif not own:
            add(STRUCTURE - 3, f"Half-open file: the rook presses down the {letter}-file")
    if piece is not None and piece.piece_type == chess.KING and not board.is_castling(move) \
            and not board.is_check() and len(board.piece_map()) <= 12:
        add(STRUCTURE - 2, "King activity: it's an endgame, so the king joins in")

    if not reasons:
        plan = ""
        if len(pv) > 2:                                      # what the engine wants to play next
            ahead_board = after.copy(stack=False)
            ahead_board.push(pv[1])
            plan = f", with {ahead_board.san(pv[2])} as the next idea"
        what = ("a small pawn move that keeps things solid" if piece.piece_type == chess.PAWN else
                f"improves the {_name(piece.piece_type)}'s position")
        add(QUIET, f"Quiet move: {what}{plan}")

    reasons.sort(key=lambda r: -r[0])
    seen, texts = set(), []
    for _w, text in reasons:
        if text not in seen:
            seen.add(text)
            texts.append(text)
    return Explanation(line.san, tuple(texts[:3]), line_text(board, tuple(pv)), reasons[0][0])


def _cut_short(board: chess.Board, pv: list[chess.Move]) -> bool:
    """Does the engine's line end on a capture, so the material count isn't settled?"""
    b = board.copy(stack=False)
    for move in pv[:-1]:
        b.push(move)
    return len(pv) < 12 and b.is_capture(pv[-1])


def _offered(after: chess.Board, pv: list[chess.Move], kind: int, captured: chess.Piece | None) -> bool:
    """Was the moved piece really put up to be taken for less than it is worth?"""
    return len(pv) > 1 and pv[1].to_square == pv[0].to_square and after.is_capture(pv[1]) \
        and VALUES[kind] > (VALUES[captured.piece_type] if captured else 0)


def _sacrifice(board: chess.Board, after: chess.Board, move: chess.Move, captured: chess.Piece | None,
               swing: int) -> str:
    kind, square = board.piece_type_at(move.from_square), chess.square_name(move.to_square)
    if kind == chess.QUEEN:
        return f"Queen sacrifice: gives up the queen on {square}, and it works"
    if kind == chess.BISHOP and move.to_square in (chess.H7, chess.H2) and after.is_check():
        return f"Greek gift: the bishop on {square} drags the king out"
    if kind == chess.ROOK and captured is not None and VALUES[captured.piece_type] == 3:
        return f"Exchange sacrifice: a rook for the {_name(captured.piece_type)} on {square}"
    if kind == chess.PAWN and board.fullmove_number <= 12:
        return f"Gambit: offers the pawn on {square} for quick development"
    return f"Sacrifice: gives up {_material_words(-swing)} on {square}, and the engine likes it"


def line_for(board: chess.Board, move: chess.Move, lines) -> Line:
    """The engine's line for ``move`` if it was searched, else a one-move stand-in."""
    for line in lines or ():
        if line.move == move:
            return line
    return Line(0, move, board.san(move), 0, None, (move,), board.san(move), 0)


# ------------------------------------------------------------------ comparisons
def recommendation_text(insight, my_color: chess.Color) -> str:
    """Why the recommended move is fine for your target, compared with the best move."""
    rec, best = insight.recommended, insight.best
    if rec is None or best is None:
        return ""
    yours = insight.turn == my_color
    who = "you'd" if yours else "they'd"
    if insight.source == "opening":
        head = (f"{rec.san} is the {insight.source_name} move"
                + (" and the engine's top move." if rec.move == best.move else
                   f"; it gives up {rec.win_loss:.1f}% win chance compared with {best.san}."))
    elif insight.source == "elo":
        head = (f"{rec.san} is a move players around {insight.elo} find here"
                + (f" ({insight.source_why})" if insight.source_why else "")
                + (", and the engine's top move." if rec.move == best.move else
                   f"; it gives up {rec.win_loss:.1f}% win chance compared with {best.san}."))
    elif insight.source == "style":
        head = (f"{rec.san} fits the {insight.source_name} style"
                + (f" ({insight.source_why})" if insight.source_why else "")
                + (" and is the engine's top move." if rec.move == best.move else
                   f"; it gives up {rec.win_loss:.1f}% win chance compared with {best.san}."))
    elif rec.move == best.move:
        head = f"{rec.san} is also the engine's top move."
    else:
        head = (f"{rec.san} gives up {rec.win_loss:.1f}% win chance compared with {best.san}; "
                f"your {insight.target_accuracy:.0f}% target allows about {insight.target_loss:.1f}% "
                f"a move, so it is a realistic move for your level.")
    share = insight.share_of(rec.san)
    if share >= 0.01:
        others = [f"{san} {p:.0%}" for san, p in insight.human if san != rec.san and p >= 0.05][:3]
        head += (f" About {share:.0%} of {insight.elo}-rated players choose it"
                 + (f" (also common: {', '.join(others)})" if others else "") + ".")
    return f"{head} After it {who} still be {standing(rec.win_after)} ({rec.win_after:.0f}% win)."


def judgement_text(before: chess.Board, judgement, pre_lines, after_lines=None,
                   prev: tuple[chess.Board, chess.Move] | None = None) -> str:
    """Why a played move got its grade: what it did, what was better, what it allowed."""
    from analytics.classify import Quality

    played = next((m for m in before.legal_moves if before.san(m) == judgement.san), None)
    parts = []
    if played is not None:
        own = explain(before, line_for(before, played, pre_lines), prev)
        if judgement.quality in (Quality.BRILLIANT, Quality.BEST, Quality.EXCELLENT, Quality.GOOD):
            if own.short:
                parts.append(own.short)
        else:
            after = before.copy(stack=False)
            after.push(played)
            reply = after_lines[0] if after_lines else None
            if reply is not None and after.is_legal(reply.move):
                why = explain(after, reply, (before, played))
                if why.strong:
                    parts.append(f"it allowed {reply.san}: {why.short[0].lower()}{why.short[1:]}")
    if judgement.quality not in (Quality.BRILLIANT, Quality.BEST) and before.is_legal(judgement.best_move):
        best = explain(before, line_for(before, judgement.best_move, pre_lines), prev)
        if best.short:
            parts.append(f"better was {judgement.best_san} ({best.short[0].lower()}{best.short[1:]})")
    text = "; ".join(parts)
    return text[:1].upper() + text[1:] if text else ""
