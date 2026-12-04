"""Tiny deterministic UCI engine for tests (no Stockfish needed).

Scores each legal move by material after the move (mate-in-1 wins), reports
MultiPV lines at depths 1-3, and answers `go` immediately.
Run as:  python fake_uci_engine.py
"""
import sys

import chess

VALUES = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300, chess.ROOK: 500,
          chess.QUEEN: 900, chess.KING: 0}


def out(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def material(board: chess.Board, color: chess.Color) -> int:
    return sum(VALUES[p.piece_type] * (1 if p.color == color else -1)
               for p in board.piece_map().values())


def ranked_moves(board: chess.Board):
    mover = board.turn
    scored = []
    for move in board.legal_moves:
        board.push(move)
        mate = board.is_checkmate()
        score = material(board, mover)
        board.pop()
        scored.append((mate, score, move))
    scored.sort(key=lambda t: (not t[0], -t[1], t[2].uci()))
    return scored


def main() -> None:
    board = chess.Board()
    multipv = 1
    for raw in sys.stdin:
        parts = raw.strip().split()
        if not parts:
            continue
        cmd = parts[0]
        if cmd == "uci":
            out("id name FakeFish 1.0")
            out("id author tests")
            out("option name Threads type spin default 1 min 1 max 64")
            out("option name Hash type spin default 16 min 1 max 1024")
            out("option name MultiPV type spin default 1 min 1 max 256")
            out("option name Skill Level type spin default 20 min 0 max 20")
            out("option name UCI_LimitStrength type check default false")
            out("option name UCI_Elo type spin default 1320 min 1320 max 3190")
            out("uciok")
        elif cmd == "isready":
            out("readyok")
        elif cmd == "setoption" and "MultiPV" in parts:
            multipv = int(parts[-1])
        elif cmd == "position":
            if parts[1] == "startpos":
                board = chess.Board()
                rest = parts[2:]
            else:
                idx = parts.index("moves") if "moves" in parts else len(parts)
                board = chess.Board(" ".join(parts[2:idx]))
                rest = parts[idx:]
            if rest and rest[0] == "moves":
                for uci in rest[1:]:
                    board.push_uci(uci)
        elif cmd == "go":
            ranked = ranked_moves(board)
            if "searchmoves" in parts:   # restrict to the listed root moves
                i = parts.index("searchmoves") + 1
                allowed = set()
                while i < len(parts) and parts[i] not in {"depth", "movetime", "nodes",
                                                           "wtime", "btime", "infinite"}:
                    allowed.add(parts[i])
                    i += 1
                ranked = [r for r in ranked if r[2].uci() in allowed]
            if not ranked:
                out("info depth 0 score mate 0")
                out("bestmove (none)")
                continue
            top = ranked[:multipv]
            max_depth = 3                      # `go depth N` honoured (capped) for deepening tests
            if "depth" in parts:
                max_depth = max(1, min(8, int(parts[parts.index("depth") + 1])))
            for depth in range(1, max_depth + 1):
                for i, (mate, score, move) in enumerate(top, start=1):
                    sc = "mate 1" if mate else f"cp {score}"
                    out(f"info depth {depth} seldepth {depth} multipv {i} score {sc} "
                        f"nodes {depth * 100} nps 10000 time {depth} pv {move.uci()}")
            out(f"bestmove {top[0][2].uci()}")
        elif cmd == "quit":
            return


if __name__ == "__main__":
    main()
