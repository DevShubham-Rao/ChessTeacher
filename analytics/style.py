"""Playing styles: which of the acceptable moves suits the way you like to play (Qt-free).

A style never decides how much a move may cost: only moves within your accuracy target
(plus the style's small ``risk``) are considered. Among those, each move is measured
(material, pressure on the king, trades, pawn structure ...) and the style's weights pick
one. The measures follow the criteria of ChessBase's Style Report (king attacks, sacrifices,
avoiding queen trades / active pieces, bishop pair, healthy pawns); the style names follow
the usual schools and player types (romantic, classical, hypermodern, activist, reflector ...).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import chess

from analytics.classify import material_net_after
from analytics.move_explain import (CENTER, VALUES, _legal_prefix, balance, hanging, is_passed,
                                    material_swing)
from engine.types import Line

BALANCED = "balanced"
RARE = 0.15                         # moves played this much less than the favourite aren't considered
LOSS_WEIGHT = 0.35                  # style points one lost win% costs
EVEN_CAPTURE = 0.3                  # "grab" value of a capture that wins nothing
ENDGAME_MATERIAL = 26               # total piece value (no pawns/kings) at which the endgame starts


@dataclass(frozen=True)
class Style:
    key: str
    name: str
    summary: str
    risk: float = 0.0               # win% allowed on top of the accuracy target
    weights: dict[str, float] = field(default_factory=dict, hash=False)


STYLES: tuple[Style, ...] = (
    Style(BALANCED, "Balanced", "The most natural move for your Elo"),
    Style("greedy_attacker", "Greedy attacker", "Grabs material, then goes for the king", 3.0,
          {"grab": 2.2, "king_attack": 1.7, "check": 1.2, "threat": 0.9, "storm": 1.2, "trade": -0.6}),
    Style("attacker", "All-out attacker", "Hunts the king and sacrifices for it, like Tal", 3.0,
          {"king_attack": 2.0, "sacrifice": 1.6, "storm": 1.3, "check": 1.2, "threat": 0.6, "trade": -1.6}),
    Style("tactician", "Tactician", "Threats, checks and messy positions", 2.0,
          {"threat": 1.8, "tension": 1.3, "check": 1.1, "grab": 0.6, "king_attack": 0.4, "trade": -0.8}),
    Style("gambiteer", "Gambiteer", "Gives pawns for fast development, romantic style", 4.0,
          {"sacrifice": 2.6, "develop": 1.6, "mobility": 0.8, "king_attack": 0.6, "grab": -0.9, "trade": -0.6}),
    Style("materialist", "Materialist", "Takes what is offered, then plays safe", 2.0,
          {"grab": 2.6, "safety": 1.2, "loose": -1.0, "trade": 0.8, "sacrifice": -2.0, "king_attack": -0.3}),
    Style("classical", "Classical", "Pawns in the center, develop, castle", 1.0,
          {"center": 1.8, "develop": 1.6, "castle": 2.0, "structure": 0.8, "mobility": 0.4}),
    Style("hypermodern", "Hypermodern", "Controls the center from a distance, fianchettoes", 2.0,
          {"flank": 2.4, "center": -0.8, "develop": 0.7, "castle": 0.8, "restrict": 0.3}),
    Style("positional", "Positional", "Better squares and healthy pawns, like Karpov", 1.0,
          {"mobility": 1.3, "structure": 1.8, "bishops": 1.5, "restrict": 0.9, "quiet": 0.4, "sacrifice": -0.6}),
    Style("defender", "Solid defender", "Safe king, stops the opponent's plans, like Petrosian", 1.0,
          {"safety": 1.8, "restrict": 1.4, "castle": 1.8, "loose": -1.4, "quiet": 0.5, "sacrifice": -2.0}),
    Style("counterattacker", "Counterattacker", "Absorbs pressure, then hits back, like Korchnoi", 2.0,
          {"safety": 1.4, "restrict": 1.2, "threat": 1.0, "tension": 0.8, "castle": 0.6, "trade": -1.0}),
    Style("grinder", "Endgame grinder", "Trades pieces and wins the endgame", 1.0,
          {"trade": 2.4, "passed": 1.6, "king_active": 1.8, "structure": 1.2, "grab": 0.6, "tension": -0.5}),
)
_BY_KEY = {s.key: s for s in STYLES}

# What to say when a measure is the reason a move was picked (for + weights / for - weights).
_WORDS = {"grab": "wins material", "king_attack": "adds pressure on the king", "check": "gives check",
          "threat": "makes a threat", "storm": "pushes pawns at the king", "sacrifice": "gives material for activity",
          "tension": "keeps things sharp", "develop": "develops a piece", "mobility": "makes your pieces more active",
          "safety": "makes your king safer", "trade": "trades pieces", "center": "takes the center",
          "castle": "castles", "structure": "improves your pawns", "flank": "controls the center from the side",
          "restrict": "takes squares from the opponent", "bishops": "wins the bishop pair", "quiet": "a calm move",
          "passed": "pushes a passed pawn", "king_active": "activates the king"}
_NEGATIVE_WORDS = {"loose": "leaves nothing hanging", "tension": "calms the position"}


def get_style(key: str) -> Style:
    return _BY_KEY.get(key, _BY_KEY[BALANCED])


# ------------------------------------------------------------------ measuring a move
def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _king_pressure(board: chess.Board, attacker: chess.Color) -> int:
    """How often ``attacker`` hits the enemy king's square and the squares around it."""
    king = board.king(not attacker)
    if king is None:
        return 0
    return sum(len(board.attackers(attacker, s)) for s in board.attacks(king) | chess.SquareSet([king]))


def _activity(board: chess.Board, color: chess.Color) -> int:
    """Squares ``color``'s knights, bishops, rooks and queens reach."""
    own = board.occupied_co[color]
    pieces = own & ~board.pawns & ~board.kings
    return sum(len(chess.SquareSet(board.attacks_mask(s) & ~own)) for s in chess.scan_forward(pieces))


def _pawn_weaknesses(board: chess.Board, color: chess.Color) -> int:
    """Doubled plus isolated pawns."""
    files = [0] * 8
    for s in board.pieces(chess.PAWN, color):
        files[chess.square_file(s)] += 1
    doubled = sum(n - 1 for n in files if n > 1)
    isolated = sum(n for f, n in enumerate(files)
                   if n and not (f and files[f - 1]) and not (f < 7 and files[f + 1]))
    return doubled + isolated


def _tension(board: chess.Board) -> int:
    """Pieces and pawns of either side that are under attack."""
    return sum(board.is_attacked_by(not p.color, s) for s, p in board.piece_map().items()
               if p.piece_type != chess.KING)


def _flank_control(board: chess.Board, color: chess.Color) -> int:
    """Hits on the four center squares by pieces and by the c- and f-pawns."""
    return sum(1 for c in CENTER for s in board.attackers(color, c)
               if board.piece_type_at(s) not in (chess.KING, chess.QUEEN)
               and (board.piece_type_at(s) != chess.PAWN or chess.square_file(s) in (2, 5)))


def _center_pawns(board: chess.Board, color: chess.Color) -> int:
    return len(board.pieces(chess.PAWN, color) & CENTER)


def _lasting_swing(board: chess.Board, pv: list[chess.Move]) -> int:
    """Material won (+) or given (-) that is still there at the end of the engine's line, so a
    line that stops between a capture and the recapture doesn't look like a win or a sacrifice."""
    end = board.copy(stack=False)
    last_capture = False
    for move in pv[:12]:
        last_capture = end.is_capture(move)
        end.push(move)
    settled, final = material_swing(board, pv), balance(end, board.turn) - balance(board, board.turn)
    if (last_capture and len(pv) > 1) or settled * final <= 0:
        return 0
    return min(settled, final) if settled > 0 else max(settled, final)


@lru_cache(maxsize=256)
def _before(fen: str) -> dict[str, float]:
    board = chess.Board(fen)
    me = board.turn
    return {"pressure": _king_pressure(board, me), "danger": _king_pressure(board, not me),
            "mine": _activity(board, me), "theirs": _activity(board, not me),
            "weak": _pawn_weaknesses(board, me), "their_weak": _pawn_weaknesses(board, not me),
            "tension": _tension(board), "flank": _flank_control(board, me),
            "center": _center_pawns(board, me),
            "targets": sum(VALUES[board.piece_type_at(s)] for s in hanging(board, not me))}


@lru_cache(maxsize=8192)
def features(fen: str, line: Line) -> dict[str, float]:
    """What the move changes, from the mover's side; each value is roughly -2..3."""
    board = chess.Board(fen)
    move, me = line.move, board.turn
    base = _before(fen)
    piece = board.piece_type_at(move.from_square)
    captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    pv = _legal_prefix(board, line.pv or (move,)) or [move]
    swing = _lasting_swing(board, pv)
    after = board.copy(stack=False)
    after.push(move)
    rank = chess.square_rank(move.to_square) if me == chess.WHITE else 7 - chess.square_rank(move.to_square)
    home = chess.square_rank(move.from_square) == (0 if me == chess.WHITE else 7)
    file = chess.square_file(move.to_square)
    heavy = sum(VALUES[p.piece_type] for p in board.piece_map().values() if p.piece_type != chess.PAWN)
    f: dict[str, float] = {}

    if captured:                       # a line too short to show the recapture falls back to a quick estimate
        won = swing if len(pv) >= 3 else material_net_after(board, move)
        f["grab"] = max(EVEN_CAPTURE, _clamp(won, 0, 5) ** 0.5)
    else:                              # won later in the line: less tempting than taking now
        f["grab"] = 0.5 * _clamp(swing, 0, 5) ** 0.5
    f["sacrifice"] = _clamp(-swing, 0, 3) if len(pv) >= 5 else 0.0
    f["check"] = float(after.is_check())
    f["king_attack"] = _clamp((_king_pressure(after, me) - base["pressure"]) / 2, -1.5, 2.5)
    targets = sum(VALUES[after.piece_type_at(s)] for s in hanging(after, not me))
    f["threat"] = _clamp((targets - base["targets"]) / 3, 0, 2)
    enemy_king = board.king(not me)
    f["storm"] = float(piece == chess.PAWN and rank >= 3 and enemy_king is not None and heavy > ENDGAME_MATERIAL
                       and chess.square_file(enemy_king) not in (3, 4)
                       and abs(chess.square_file(enemy_king) - file) <= 1)
    f["tension"] = _clamp((_tension(after) - base["tension"]) / 2, -2, 2)
    even_trade = captured not in (None, chess.PAWN) and VALUES[captured] >= VALUES[piece] - 1 and swing <= 1
    f["trade"] = (2.0 if captured == chess.QUEEN else 1.0) if even_trade and piece != chess.KING else 0.0
    f["bishops"] = float(captured == chess.BISHOP and piece == chess.KNIGHT) \
        - float(captured == chess.KNIGHT and piece == chess.BISHOP)
    castles = board.is_castling(move)
    f["castle"] = float(castles)
    f["develop"] = float(home and piece in (chess.KNIGHT, chess.BISHOP) and board.fullmove_number <= 20)
    f["center"] = _clamp(_center_pawns(after, me) - base["center"], -1, 1)
    f["flank"] = _clamp((_flank_control(after, me) - base["flank"]) / 2, -1, 1.5)
    if piece == chess.PAWN and rank == 2 and file in (1, 6) or \
            piece == chess.BISHOP and rank == 1 and file in (1, 6):
        f["flank"] += 1.0                                    # preparing or completing a fianchetto
    f["mobility"] = _clamp((_activity(after, me) - base["mine"]) / 4, -2, 2)
    f["restrict"] = _clamp((base["theirs"] - _activity(after, not me)) / 4, -2, 2)
    f["structure"] = _clamp((base["weak"] - _pawn_weaknesses(after, me))
                            + (_pawn_weaknesses(after, not me) - base["their_weak"]), -2, 2)
    f["safety"] = _clamp((base["danger"] - _king_pressure(after, not me)) / 2, -2, 2) + float(castles)
    f["loose"] = float(min(2, len(hanging(after, me))))
    f["passed"] = 0.5 + rank / 7 if piece == chess.PAWN and is_passed(after, move.to_square) else 0.0
    f["king_active"] = 0.0
    if piece == chess.KING and heavy <= ENDGAME_MATERIAL and not board.is_check():
        distance = min(chess.square_distance(move.from_square, c) for c in CENTER)
        f["king_active"] = float(distance - min(chess.square_distance(move.to_square, c) for c in CENTER))
    f["quiet"] = float(not captured and not f["check"] and not f["threat"])
    return f


# ------------------------------------------------------------------ choosing
def pick(board: chess.Board, style: Style, candidates: list[tuple[Line, float]],
         target_loss: float) -> tuple[int, str]:
    """(index of the move that suits ``style``, why). ``candidates`` are (line, win% lost),
    strongest first; the first one is always allowed."""
    limit = target_loss + style.risk
    fen = board.fen()
    best_index, best_score, why = 0, None, ""
    for i, (line, loss) in enumerate(candidates):
        if i and loss > limit:
            continue
        if i and candidates[0][0].mate is not None and candidates[0][0].mate > 0 and line.mate is None:
            continue                                         # no style walks past a forced mate
        points = {name: weight * features(fen, line)[name] for name, weight in style.weights.items()}
        score = sum(points.values()) - LOSS_WEIGHT * loss
        if best_score is None or score > best_score:
            best_index, best_score = i, score
            why = _reason(style, points, features(fen, line))
    return best_index, why


def human_limit(target_loss: float) -> float:
    """Most win% a move typical for your rating may lose and still be recommended."""
    return 1.5 * target_loss + 1.0


def pick_human(board: chess.Board, style: Style, candidates: list[tuple[Line, float]],
               target_loss: float, share: dict[chess.Move, float]) -> tuple[int, str]:
    """Like ``pick``, but among the moves players of your rating really play. ``share`` is
    how often they choose each move. Their blunders are left out: this is still a coach."""
    mate = candidates[0][0].mate
    playable = [(i, line, share.get(line.move, 0.0)) for i, (line, loss) in enumerate(candidates)
                if loss <= human_limit(target_loss)
                and not (mate is not None and mate > 0 and line.mate is None)]
    top = max(p for _i, _line, p in playable)
    if top < 0.01:
        return 0, "hard to see at this level, but nothing easier holds up"
    fen, best = board.fen(), None
    for i, line, p in playable:
        if p < RARE * top:
            continue
        found = features(fen, line) if style.weights else {}
        points = {name: weight * found[name] for name, weight in style.weights.items()}
        score = sum(points.values()) + math.log(p)
        if best is None or score > best[0]:
            best = (score, i, _reason(style, points, found))
    return best[1], best[2]


def _reason(style: Style, points: dict[str, float], found: dict[str, float]) -> str:
    words = [_WORDS[name] for name, p in sorted(points.items(), key=lambda kv: -kv[1])
             if p >= 0.4 and style.weights[name] > 0 and (name != "grab" or found[name] > EVEN_CAPTURE)]
    words += [text for name, text in _NEGATIVE_WORDS.items()
              if style.weights.get(name, 0) < 0 and (points[name] >= 0.4 or name == "loose" and not found[name])]
    return ", ".join(words[:2])
