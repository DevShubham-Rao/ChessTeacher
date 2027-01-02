"""Chess vocabulary: what each term means, and spotting it on the board (Qt-free).

``spot`` names tactics and ideas the way a commentator would, but only when the position (or
the engine's own line) really shows them. ``GLOSSARY`` holds a plain meaning for every term
and a one-line call for the recommended move.
"""
from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
         chess.QUEEN: "queen", chess.KING: "king"}
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)

# term -> (what it means, what a commentator would say)
GLOSSARY = {
    "Checkmate": ("The king is attacked and can't escape.", "That's the game!"),
    "Forced mate": ("A checkmate they can't avoid, only delay.", "There's a forced mate on the board. Don't let them off the hook!"),
    "Back-rank mate": ("Mate along the last rank because the king's own pawns block its way out.", "Back rank! That king never made any luft."),
    "Smothered mate": ("A knight mates a king boxed in by its own pieces.", "Smothered mate! One of the prettiest finishes in chess."),
    "Scholar's mate": ("The early queen-and-bishop mate on f7 or f2.", "Scholar's mate! It still works."),
    "Free piece": ("A piece nobody was protecting.", "Free piece! Say thank you and take it."),
    "Wins material": ("You come out of the trades with more than you put in.", "That just wins material. Simple chess."),
    "Recapture": ("Taking back after they took something of yours.", "They took, you take back. Don't overthink it."),
    "Trade": ("Swapping pieces of the same value.", "A clean trade."),
    "Simplify": ("Trading pieces when you're ahead, so your extra material decides.", "Up material? Trade pieces and make it easy."),
    "Bishop pair": ("Having both bishops when they don't. Strong in open positions.", "You keep both bishops, they don't. That adds up."),
    "Sacrifice": ("Giving up material on purpose to get something bigger.", "That's a sacrifice! And it works."),
    "Queen sacrifice": ("Giving up the queen on purpose.", "You're giving up... THE QUEEN!"),
    "Exchange sacrifice": ("Giving a rook for a knight or bishop on purpose.", "Exchange sacrifice! Very grandmaster."),
    "Greek gift": ("The classic bishop sacrifice on h7 or h2 that drags the king out.", "The Greek gift! That king is going for a walk."),
    "Gambit": ("Giving a pawn in the opening for faster development.", "A gambit! Take the pawn if you dare."),
    "Fork": ("One piece attacks two or more things at once.", "Fork! They can only save one."),
    "Royal fork": ("A fork that hits the king and the queen.", "Royal fork! King and queen at the same time."),
    "Pin": ("A piece can't move without exposing something more valuable behind it.", "Pinned! That piece isn't going anywhere."),
    "Skewer": ("Like a pin reversed: the valuable piece has to move and you take the one behind it.", "Skewer! It moves, and the one behind it falls."),
    "Discovered attack": ("Moving one piece opens an attack from another one behind it.", "Discovered attack! Two threats with one move."),
    "Discovered check": ("Moving one piece opens a check from another one behind it.", "Discovered check! The piece that moved gets a free turn."),
    "Double check": ("Two pieces give check at once, so the king has to move.", "Double check! The king must run."),
    "Check": ("The king is attacked and they must answer it.", "Check. Make them answer."),
    "Trapped piece": ("An attacked piece with no safe square to go to.", "It's trapped! No safe squares left."),
    "Removing the defender": ("Taking the piece that guards something, then taking what it guarded.", "Remove the defender and the rest falls."),
    "Deflection": ("Forcing a defender away from its job.", "Deflection! It can't do two jobs at once."),
    "Decoy": ("Luring a piece, often the king, onto a bad square.", "A decoy! Come here, king."),
    "Intermezzo": ("Also called zwischenzug: a forcing move in between, before the move everyone expects.", "Intermezzo! Hold on, this first."),
    "Desperado": ("A piece that's lost anyway grabs what it can first.", "Desperado! If it's going down, it's taking something with it."),
    "En passant": ("Taking a pawn that just jumped two squares, as if it had moved one.", "En passant! Of course you take it."),
    "Promotion": ("A pawn reaches the last rank and becomes a stronger piece.", "New queen!"),
    "Underpromotion": ("Promoting to something other than a queen on purpose.", "Underpromotion! Not a queen, and that's the point."),
    "Tempo": ("Winning time: you improve while they must respond to a threat.", "That comes with tempo. They have to react."),
    "Attack": ("Threatening to take something.", "That asks a question. They need an answer."),
    "Out of check": ("The king was attacked, so this had to be solved first.", "King first, everything else later."),
    "Retreat": ("Moving an attacked piece to a safe square.", "Don't leave it hanging. Back to safety."),
    "Defense": ("Protecting something they were about to take.", "Solid. Everything is protected again."),
    "Prophylaxis": ("Stopping their idea before it happens.", "Prophylaxis. What do they want? Don't let them have it."),
    "Luft": ("German for air: an escape square for the king, so there's no back-rank mate.", "A little luft. No back-rank tricks tonight."),
    "Zugzwang": ("They would be fine if they could pass, but every move makes it worse.", "Zugzwang! They'd love to skip a turn."),
    "Opposition": ("Kings facing each other with one square between: whoever must move gives way.", "You take the opposition. Their king has to step aside."),
    "Outpost": ("A square no enemy pawn can ever attack, backed up by your own pawn. Your piece's bastion.", "What an outpost. That piece lives there now."),
    "Fianchetto": ("Developing a bishop to b2, g2, b7 or g7, onto the long diagonal.", "Fianchetto. That bishop sees the whole board."),
    "Battery": ("Two pieces lined up on the same file, rank or diagonal.", "A battery. Double the pressure."),
    "Alekhine's gun": ("Both rooks and the queen lined up on one file.", "Alekhine's gun! All the heavy pieces on one file."),
    "Castling": ("King to safety and a rook into the game in one move.", "Castle and sleep well."),
    "Logical developing move": ("Getting a piece off its starting square to where it does something.", "A logical move. Develop, then think about attacking."),
    "Centralizing": ("Pieces in the middle control the most squares.", "Centralize! Pieces love the middle."),
    "Connects the rooks": ("Nothing stands between your rooks, so they protect each other.", "Rooks connected. Development done."),
    "Center": ("Pawns in the middle take squares away from them.", "Take the center. Classic."),
    "Pawn break": ("A pawn push that challenges their pawns to open lines.", "There's the pawn break. Open it up."),
    "Pawn storm": ("Pushing pawns at their castled king.", "Pawn storm! Throw everything at the king."),
    "Passed pawn": ("A pawn no enemy pawn can stop on its way to promotion.", "Passed pawns must be pushed."),
    "Open file": ("A file with no pawns on it, perfect for a rook.", "Rooks belong on open files."),
    "Half-open file": ("A file with only their pawn on it, a target for your rook.", "Half-open file. That pawn is now a target."),
    "Seventh rank": ("A rook on their second rank attacks pawns and boxes in the king.", "Rook on the seventh. That's annoying to face."),
    "Rook lift": ("Moving a rook up, then sideways, to join an attack.", "Rook lift! It's joining the attack."),
    "King activity": ("With few pieces left, the king is a fighting piece.", "It's an endgame. Use your king."),
    "Space": ("Pawns further up the board give your pieces more room and theirs less.", "Grab some space."),
    "Losing": ("They have a forced checkmate now.", "Ouch. There's no good answer here."),
    "Quiet move": ("No check, capture or threat. It just makes your position better.", "A quiet move. Nothing flashy, everything a bit better."),
    "Material": ("The pieces on the board, counted by value.", "Careful, this one costs something."),
}


def call(term: str) -> str:
    return GLOSSARY[term][1] if term in GLOSSARY else ""


def meaning(term: str) -> str:
    return GLOSSARY[term][0] if term in GLOSSARY else ""


def _at(board: chess.Board, square: chess.Square) -> str:
    return f"{NAMES[board.piece_type_at(square)]} on {chess.square_name(square)}"


def _behind(board: chess.Board, a: chess.Square, b: chess.Square) -> chess.Square | None:
    """The next piece past ``b``, looking from ``a`` along their line."""
    step = lambda x, y: (y > x) - (y < x)                                  # noqa: E731
    df = step(chess.square_file(a), chess.square_file(b))
    dr = step(chess.square_rank(a), chess.square_rank(b))
    f, r = chess.square_file(b) + df, chess.square_rank(b) + dr
    while 0 <= f < 8 and 0 <= r < 8:
        if board.piece_at(chess.square(f, r)):
            return chess.square(f, r)
        f, r = f + df, r + dr
    return None


def relative_rank(square: chess.Square, color: chess.Color) -> int:
    """1 = that colour's back rank ... 8 = the promotion rank."""
    rank = chess.square_rank(square)
    return rank + 1 if color == chess.WHITE else 8 - rank


def _pawn_can_attack(board: chess.Board, square: chess.Square, by: chess.Color) -> bool:
    """Could a pawn of ``by`` attack ``square`` now or after advancing?"""
    f = chess.square_file(square)
    return any(abs(chess.square_file(p) - f) == 1 and relative_rank(p, by) < relative_rank(square, by)
               for p in board.pieces(chess.PAWN, by))


def _mate_name(after: chess.Board, move: chess.Move) -> str:
    them = after.turn
    king = after.king(them)
    checkers = list(after.checkers())
    kinds = {after.piece_type_at(s) for s in checkers}
    around = list(chess.SquareSet(chess.BB_KING_ATTACKS[king]))
    if kinds == {chess.KNIGHT} and all(after.color_at(s) == them for s in around):
        return "Smothered mate"
    if after.fullmove_number <= 8 and after.piece_type_at(move.to_square) == chess.QUEEN \
            and move.to_square in (chess.F7, chess.F2):
        return "Scholar's mate"
    if len(checkers) == 1 and kinds <= {chess.ROOK, chess.QUEEN} and relative_rank(king, them) == 1 \
            and chess.square_rank(checkers[0]) == chess.square_rank(king) \
            and all(after.color_at(s) == them for s in around if relative_rank(s, them) == 2):
        return "Back-rank mate"
    return "Checkmate"


def _doomed(board: chess.Board, square: chess.Square, hanging) -> bool:
    """Side to move: does the attacked piece on ``square`` lose material wherever it goes?"""
    color, kind = board.turn, board.piece_type_at(square)
    for move in list(board.legal_moves):
        if move.from_square != square:
            continue
        taken = VALUES[board.piece_type_at(move.to_square)] if board.piece_at(move.to_square) else 0
        board.push(move)
        lost = move.to_square in hanging(board, color) and taken < VALUES[kind]
        board.pop()
        if not lost:
            return False
    return True


def _trapped(after: chess.Board, before: chess.Board, hanging) -> chess.Square | None:
    """The most valuable enemy piece under attack, if it was fine before and can't escape."""
    them = after.turn
    attacked = [] if after.is_check() else hanging(after, them)
    if not attacked or after.piece_type_at(attacked[0]) == chess.PAWN or attacked[0] in hanging(before, them):
        return None
    return attacked[0] if _doomed(after, attacked[0], hanging) else None


def spot(board: chess.Board, after: chess.Board, move: chess.Move, pv: list[chess.Move], mate: int | None,
         prev: tuple[chess.Board, chess.Move] | None, hanging) -> list[tuple[int, str]]:
    """(weight, "Term: detail") for every idea ``move`` shows. Higher weight = more important.
    ``hanging(board, color)`` lists pieces that can be taken for profit."""
    out: list[tuple[int, str]] = []
    add = lambda w, term, text: out.append((w, f"{term}: {text}"))        # noqa: E731
    me, them = board.turn, not board.turn
    to, piece = move.to_square, board.piece_at(move.from_square)
    kind = piece.piece_type
    placed = move.promotion or kind
    capture = board.is_capture(move)
    taken = board.piece_at(to)
    early = board.fullmove_number <= 20
    my_hanging = set(hanging(after, me))
    safe = to not in my_hanging
    reply = pv[1] if len(pv) > 1 else None
    follow = pv[2] if len(pv) > 2 else None
    taken_back = reply is not None and reply.to_square == to

    if after.is_checkmate():
        name = _mate_name(after, move)
        add(100, name, {"Back-rank mate": "the king is stuck behind its own pawns",
                        "Smothered mate": "the knight mates a king boxed in by its own pieces",
                        "Scholar's mate": "the queen lands with the king helpless"}.get(name, "the king has nowhere to go"))
        return out

    # ---- checks and lines opened by the piece that moved away
    checkers = after.checkers()
    if len(checkers) > 1:
        add(84, "Double check", "two pieces give check at once, so the king has to move")
    elif checkers and to not in checkers and not board.is_castling(move):
        add(82, "Discovered check", f"the {_at(after, next(iter(checkers)))} gives check")
    else:
        for s in after.pieces(chess.BISHOP, me) | after.pieces(chess.ROOK, me) | after.pieces(chess.QUEEN, me):
            if s == to or board.is_castling(move):
                continue
            opened = [t for t in after.attacks(s) & after.occupied_co[them]
                      if move.from_square in chess.SquareSet(chess.between(s, t))
                      and after.piece_type_at(t) != chess.KING
                      and (VALUES[after.piece_type_at(t)] > VALUES[after.piece_type_at(s)]
                           or (not after.attackers(them, t) and after.piece_type_at(t) != chess.PAWN))]
            if opened:
                add(78, "Discovered attack", f"uncovers the {_at(after, s)} against the {_at(after, opened[0])}")
                break

    # ---- pins and skewers by the moved piece
    if placed in SLIDERS and safe:
        for t in after.attacks(to) & after.occupied_co[them]:
            front = after.piece_type_at(t)
            b = _behind(after, to, t)
            if b is None or after.color_at(b) != them or front == chess.PAWN:
                continue
            back = after.piece_type_at(b)
            if back != chess.KING and (front == chess.KING or VALUES[front] > VALUES[placed]) \
                    and (VALUES[back] > VALUES[placed] or (back != chess.PAWN and not after.attackers(them, b))) \
                    and (front == chess.KING or VALUES[front] >= VALUES[back]):
                add(79, "Skewer", f"the {NAMES[front]} has to move and the {_at(after, b)} falls")
                break
            if back == chess.QUEEN and VALUES[front] < 9 and placed != chess.QUEEN and front != chess.KING:
                add(44, "Pin", f"the {_at(after, t)} can't move without losing the queen")
                break

    # ---- tactics proven by the engine's line
    if prev is not None and prev[0].is_legal(prev[1]) and prev[0].is_capture(prev[1]):
        spot_taken = prev[1].to_square
        back = [m for m in board.legal_moves if m.to_square == spot_taken]
        if back and to != spot_taken and (after.is_check() or capture) \
                and any(m.to_square == spot_taken and board.color_at(spot_taken) == them for m in pv[2:5:2]):
            add(83, "Intermezzo", f"{'check' if after.is_check() else 'take this'} first, then take back "
                                  f"on {chess.square_name(spot_taken)}")
    if follow is not None:
        target = after.piece_at(follow.to_square)
        wins = target is not None and target.color == them and VALUES[target.piece_type] >= 3 \
            and follow.to_square != to and reply.to_square != follow.to_square
        if wins and capture and taken is not None and follow.to_square in board.attacks(to) \
                and after.attackers(me, follow.to_square) \
                and not after.attackers(them, follow.to_square):
            add(77, "Removing the defender", f"the {_at(board, to)} was guarding the {_at(after, follow.to_square)}")
        elif taken_back and VALUES[placed] - (VALUES[taken.piece_type] if taken else 0) >= 2:
            lured = after.piece_type_at(reply.from_square)
            last = after.copy(stack=False)
            last.push(reply)
            if last.is_legal(follow):
                if lured == chess.KING and last.gives_check(follow):
                    add(76, "Decoy", f"drags the king to {chess.square_name(to)}")
                elif lured != chess.KING and follow.to_square in after.attacks(reply.from_square) \
                        and (wins or mate):
                    add(76, "Deflection", f"pulls the {_at(after, reply.from_square)} away from "
                                          f"{chess.square_name(follow.to_square)}")
    trapped = _trapped(after, board, hanging) if not capture else None
    if trapped is not None:
        add(79, "Trapped piece", f"the {_at(after, trapped)} is attacked and has no safe square")
    if capture and taken is not None and not safe and move.from_square in hanging(board, me) \
            and VALUES[taken.piece_type] < VALUES[kind] and _doomed(board.copy(stack=False), move.from_square, hanging):
        add(72, "Desperado", f"the {NAMES[kind]} was lost anyway, so it takes the {NAMES[taken.piece_type]} first")
    if board.is_en_passant(move):
        add(62, "En passant", "takes the pawn that just jumped two squares")

    # ---- mating nets where passing would save them
    if mate == 2 and not after.is_check():
        passed = after.copy(stack=False)
        passed.push(chess.Move.null())
        threat = False
        for m in passed.legal_moves:
            if passed.gives_check(m):
                passed.push(m)
                threat = passed.is_checkmate()
                passed.pop()
                if threat:
                    break
        if not threat:
            add(92, "Zugzwang", "they aren't threatened with anything, but every move lets you mate")
    if kind == chess.KING and not capture and not after.is_check() \
            and not any(after.pieces(k, c) for k in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
                        for c in chess.COLORS) and after.pieces(chess.PAWN, me) | after.pieces(chess.PAWN, them):
        other = after.king(them)
        if chess.square_distance(to, other) == 2 and (chess.square_file(to) == chess.square_file(other)
                                                     or chess.square_rank(to) == chess.square_rank(other)):
            add(58, "Opposition", "the kings face each other and theirs has to give way")

    # ---- pawns
    if kind == chess.PAWN and not move.promotion:
        king = board.king(me)
        home = relative_rank(move.from_square, me) == 2
        if home and not capture and relative_rank(king, me) == 1 and chess.square_file(king) not in (3, 4) \
                and abs(chess.square_file(king) - chess.square_file(to)) <= 1 and not board.is_check():
            free = lambda b: [s for s in chess.SquareSet(chess.BB_KING_ATTACKS[king])             # noqa: E731
                              if relative_rank(s, me) == 2 and not b.piece_at(s) and not b.attackers(them, s)]
            if not free(board) and free(after) and (board.pieces(chess.ROOK, them) or board.pieces(chess.QUEEN, them)):
                add(33, "Luft", f"gives the king an escape square on {chess.square_name(free(after)[0])}")
        enemy_king = after.king(them)
        if not capture and early and not home | (relative_rank(to, me) < 4) and relative_rank(enemy_king, them) == 1 \
                and chess.square_file(enemy_king) not in (3, 4) \
                and (chess.square_file(enemy_king) > 3) != (chess.square_file(king) > 3) \
                and abs(chess.square_file(enemy_king) - chess.square_file(to)) <= 1:
            add(34, "Pawn storm", "marches at their castled king")
        hit = [s for s in after.attacks(to) if after.piece_at(s) == chess.Piece(chess.PAWN, them)]
        if hit and not capture and safe:
            add(31, "Pawn break", f"challenges the pawn on {chess.square_name(hit[0])} to open the position")
        if not capture and safe and 4 <= relative_rank(to, me) <= 5 and len(after.piece_map()) > 12:
            add(12, "Space", f"gains room on the {'queenside' if chess.square_file(to) < 3 else 'kingside' if chess.square_file(to) > 4 else 'center files'}")
        bishop = {chess.B2: chess.C1, chess.G2: chess.F1, chess.B7: chess.C8, chess.G7: chess.F8}.get(move.from_square)
        if bishop is not None and not capture and early and chess.square_distance(move.from_square, to) == 1 \
                and board.piece_at(bishop) == chess.Piece(chess.BISHOP, me):
            add(24, "Fianchetto", f"makes room for the bishop on {chess.square_name(move.from_square)}")

    # ---- pieces
    if kind == chess.BISHOP and early and relative_rank(move.from_square, me) == 1 \
            and to in (chess.B2, chess.G2, chess.B7, chess.G7) and relative_rank(to, me) == 2:
        add(32, "Fianchetto", "the bishop takes the long diagonal")
    if kind in (chess.KNIGHT, chess.BISHOP) and not capture and safe and 5 <= relative_rank(to, me) <= 6 \
            and any(after.piece_type_at(s) == chess.PAWN for s in after.attackers(me, to)) \
            and not _pawn_can_attack(after, to, them):
        add(43, "Outpost", f"no pawn can ever chase the {NAMES[kind]} from {chess.square_name(to)}")
    if kind in (chess.ROOK, chess.QUEEN) and not capture and safe:
        f = chess.square_file(to)
        heavy = [s for s in (after.pieces(chess.ROOK, me) | after.pieces(chess.QUEEN, me)) if chess.square_file(s) == f]
        linked = [s for s in heavy if s != to and s in after.attacks(to)]
        if len(heavy) >= 3 and linked and after.pieces(chess.QUEEN, me) & chess.SquareSet(chess.BB_FILES[f]):
            add(42, "Alekhine's gun", f"queen and both rooks on the {chess.FILE_NAMES[f]}-file")
        elif linked and not after.pieces(chess.PAWN, me) & chess.SquareSet(chess.BB_FILES[f]):
            add(38, "Battery", f"lines up with the {_at(after, linked[0])}")
    if kind in (chess.BISHOP, chess.QUEEN) and not capture and safe:
        partner = chess.QUEEN if kind == chess.BISHOP else chess.BISHOP
        for s in after.pieces(partner, me) & after.attacks(to):
            if chess.square_file(s) != chess.square_file(to) and chess.square_rank(s) != chess.square_rank(to):
                near = chess.SquareSet(chess.BB_KING_ATTACKS[after.king(them)])
                if (after.attacks(to) | after.attacks(s)) & near & chess.SquareSet(chess.ray(s, to)):
                    add(38, "Battery", f"queen and bishop line up toward their king with the {_at(after, s)}")
                break
    if kind == chess.ROOK and not capture and safe:
        if relative_rank(to, me) == 7 and (relative_rank(after.king(them), them) == 1 or any(
                relative_rank(p, them) == 2 for p in after.pieces(chess.PAWN, them))):
            add(41, "Seventh rank", "goes after the pawns and boxes in the king")
        elif relative_rank(move.from_square, me) == 1 and relative_rank(to, me) in (3, 4) \
                and after.pieces(chess.QUEEN, me) and not board.is_check():
            add(28, "Rook lift", "swings up to join the attack")
    if kind not in (chess.ROOK, chess.KING, chess.PAWN) and relative_rank(move.from_square, me) == 1 and not capture:
        rooks = [s for s in after.pieces(chess.ROOK, me) if relative_rank(s, me) == 1]
        if len(rooks) == 2 and rooks[0] in after.attacks(rooks[1]) and rooks[0] not in board.attacks(rooks[1]):
            add(26, "Connects the rooks", "nothing stands between them any more")
    return out
