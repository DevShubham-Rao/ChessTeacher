"""Authoritative game state for a session (Qt-free).

The board widget only *requests* moves; `GameState` validates and records them.
Later stages read `records` for analytics and attach timing/evaluation data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import chess
import chess.pgn

PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

_TERMINATION_TEXT = {
    chess.Termination.CHECKMATE: "checkmate",
    chess.Termination.STALEMATE: "stalemate",
    chess.Termination.INSUFFICIENT_MATERIAL: "insufficient material",
    chess.Termination.SEVENTYFIVE_MOVES: "the 75-move rule",
    chess.Termination.FIVEFOLD_REPETITION: "fivefold repetition",
    chess.Termination.FIFTY_MOVES: "the 50-move rule",
    chess.Termination.THREEFOLD_REPETITION: "threefold repetition",
}


class IllegalMoveError(ValueError):
    pass


class GameOverError(RuntimeError):
    pass


@dataclass(frozen=True)
class MoveRecord:
    ply: int                 # 1-based index in the full game (including PGN prefix)
    move: chess.Move
    san: str
    color: chess.Color       # side that played it
    fen_before: str
    fen_after: str
    is_capture: bool
    gives_check: bool


@dataclass(frozen=True)
class GameResult:
    result: str              # "1-0", "0-1", "1/2-1/2"
    winner: chess.Color | None
    reason: str              # "checkmate", "resignation", ...

    def describe(self) -> str:
        if self.winner is None:
            return f"½–½ · Draw by {self.reason}"
        side = "White" if self.winner == chess.WHITE else "Black"
        if self.reason == "timeout":
            return f"{self.result} · {side} wins on time"
        return f"{self.result} · {side} wins by {self.reason}"


def material_balance(board: chess.Board) -> int:
    """Material difference in pawns, positive = White ahead."""
    return sum(
        value * (len(board.pieces(pt, chess.WHITE)) - len(board.pieces(pt, chess.BLACK)))
        for pt, value in PIECE_VALUES.items()
    )


class GameState:
    def __init__(self, start_board: chess.Board) -> None:
        self._root = start_board.root()          # initial position, empty move stack
        self._board = self._root.copy()
        self._records: list[MoveRecord] = []
        self._forced: GameResult | None = None   # resignation / timeout
        for move in start_board.move_stack:      # replay PGN history, if any
            self._push(move)
        self.prefix_plies = len(self._records)   # moves made before the session began

    # ------------------------------------------------------------ queries
    @property
    def board(self) -> chess.Board:
        """A copy of the live board (with move stack, so repetition rules work)."""
        return self._board.copy()

    @property
    def root(self) -> chess.Board:
        return self._root.copy()

    @property
    def records(self) -> tuple[MoveRecord, ...]:
        return tuple(self._records)

    @property
    def ply_count(self) -> int:
        return len(self._records)

    @property
    def session_plies(self) -> int:
        return len(self._records) - self.prefix_plies

    @property
    def turn(self) -> chess.Color:
        return self._board.turn

    @property
    def last_move(self) -> chess.Move | None:
        return self._records[-1].move if self._records else None

    def board_at(self, ply: int) -> chess.Board:
        """Position after `ply` half-moves (0 = initial position)."""
        ply = max(0, min(ply, len(self._records)))
        board = self._root.copy()
        for record in self._records[:ply]:
            board.push(record.move)
        return board

    def outcome(self) -> GameResult | None:
        if self._forced is not None:
            return self._forced
        board = self._board
        outcome = board.outcome(claim_draw=False)
        if outcome is None:
            # Auto-apply draws that have *actually occurred*. (outcome(claim_draw=True)
            # would also end the game when a repetition is merely one move away.)
            if board.is_repetition(3):
                return GameResult("1/2-1/2", None, "threefold repetition")
            if board.is_fifty_moves():
                return GameResult("1/2-1/2", None, "the 50-move rule")
            return None
        reason = _TERMINATION_TEXT.get(outcome.termination, outcome.termination.name.lower())
        return GameResult(outcome.result(), outcome.winner, reason)

    @property
    def is_over(self) -> bool:
        return self.outcome() is not None

    def status_text(self) -> str:
        result = self.outcome()
        if result:
            return result.describe()
        side = "White" if self._board.turn == chess.WHITE else "Black"
        return f"{side} to move" + (" — check!" if self._board.is_check() else "")

    # ----------------------------------------------------------- mutations
    def push(self, move: chess.Move) -> MoveRecord:
        if self.is_over:
            raise GameOverError("The game is over")
        return self._push(move)

    def push_san(self, san: str) -> MoveRecord:
        if self.is_over:
            raise GameOverError("The game is over")
        try:
            move = self._board.parse_san(san)
        except ValueError as exc:
            raise IllegalMoveError(str(exc)) from exc
        return self.push(move)

    def _push(self, move: chess.Move) -> MoveRecord:
        board = self._board
        if move not in board.legal_moves:
            raise IllegalMoveError(f"{move.uci()} is not legal in {board.fen()}")
        record_kwargs = dict(
            ply=len(self._records) + 1,
            move=move,
            san=board.san(move),
            color=board.turn,
            fen_before=board.fen(),
            is_capture=board.is_capture(move),
        )
        board.push(move)
        record = MoveRecord(fen_after=board.fen(), gives_check=board.is_check(), **record_kwargs)
        self._records.append(record)
        return record

    def undo(self, plies: int = 1) -> int:
        """Take back up to `plies` session moves (never into the PGN prefix)."""
        count = max(0, min(plies, self.session_plies))
        for _ in range(count):
            self._board.pop()
            self._records.pop()
        if count:
            self._forced = None
        return count

    def resign(self, color: chess.Color) -> None:
        if not self.is_over:
            winner = not color
            self._forced = GameResult("1-0" if winner == chess.WHITE else "0-1", winner,
                                      "resignation")

    def flag(self, color: chess.Color) -> None:
        """`color` ran out of time. Draw if the opponent couldn't possibly mate."""
        if self.is_over:
            return
        if self._board.has_insufficient_material(not color):
            self._forced = GameResult("1/2-1/2", None, "timeout vs insufficient material")
        else:
            winner = not color
            self._forced = GameResult("1-0" if winner == chess.WHITE else "0-1", winner,
                                      "timeout")

    # ------------------------------------------------------------- export
    def fen(self) -> str:
        return self._board.fen()

    def to_pgn(self, headers: dict[str, str] | None = None) -> str:
        game = chess.pgn.Game.from_board(self._board)
        game.headers["Event"] = "Training session"
        game.headers["Site"] = "Chess Training Studio"
        game.headers["Date"] = date.today().strftime("%Y.%m.%d")
        result = self.outcome()
        game.headers["Result"] = result.result if result else "*"
        if result and result.reason == "resignation":
            loser = "White" if result.winner == chess.BLACK else "Black"
            game.headers["Termination"] = f"{loser} resigned"
        elif result and result.reason.startswith("timeout"):
            game.headers["Termination"] = "time forfeit"
        for key, value in (headers or {}).items():
            game.headers[key] = value
        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
        return game.accept(exporter)
