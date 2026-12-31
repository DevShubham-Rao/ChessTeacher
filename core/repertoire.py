"""Openings you can choose to play, as White and as Black (Qt-free).

Each opening is a few main lines. They are turned into a book keyed by position, so it also
works after a transposition or when the board had to be re-read from the screen. Only your
own moves are in the book: once the opponent leaves these lines, the playing style takes over.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import chess

from engine.types import position_key

WHITE, BLACK_E4, BLACK_D4 = "opening_white", "opening_black_e4", "opening_black_d4"   # settings fields
SLOTS = {WHITE: "As White", BLACK_E4: "Black vs 1.e4", BLACK_D4: "Black vs 1.d4 and others"}
ANY = ""                             # no fixed opening


@dataclass(frozen=True)
class Opening:
    key: str
    slot: str
    name: str
    kind: str                        # one word for the character of the opening
    lines: tuple[str, ...]           # SAN moves; on a clash the earlier line wins


# Replies every 1.e4 / 1.d4 opening needs when Black avoids the main line.
_E4_REST = (
    "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be2 e5 Nb3",
    "e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 Nf6 Nc3 d6 Be2",
    "e4 c5 Nf3 e6 d4 cxd4 Nxd4 a6 Bd3",
    "e4 e6 d4 d5 Nc3 Nf6 Bg5 Be7 e5 Nfd7 Bxe7 Qxe7 f4",
    "e4 e6 d4 d5 Nc3 Bb4 e5 c5 a3 Bxc3+ bxc3",
    "e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2 c5 Be3",
    "e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6 Nf3 c6 Bc4",
    "e4 d5 exd5 Nf6 d4 Nxd5 Nf3",
    "e4 d6 d4 Nf6 Nc3 g6 Nf3 Bg7 Be2 O-O O-O",
    "e4 g6 d4 Bg7 Nc3 d6 Nf3",
    "e4 Nf6 e5 Nd5 d4 d6 Nf3 Bg4 Be2",
)
_NF3_REST = (
    "e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5 Bd3",
    "e4 e5 Nf3 d6 d4 exd4 Nxd4 Nf6 Nc3",
) + _E4_REST
_C4_REST = (
    "d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5 e3 e6 Bxc4",
    "d4 d5 c4 c6 Nf3 Nf6 Nc3 e6 e3 Nbd7 Bd3",
    "d4 d5 c4 dxc4 Nf3 Nf6 e3 e6 Bxc4 c5 O-O",
    "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5 O-O",
    "d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7 Nf3",
    "d4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5 Nf3",
    "d4 Nf6 c4 c5 d5 e6 Nc3 exd5 cxd5 d6 e4",
    "d4 f5 g3 Nf6 Bg2 e6 Nf3",
    "d4 e5 dxe5 Nc6 Nf3 Qe7 Nc3",
    "d4 d6 e4 Nf6 Nc3",
    "d4 e6 c4",
)
# Black against the anti-Sicilians.
_SICILIAN_REST = (
    "e4 c5 c3 Nf6 e5 Nd5 d4 cxd4 Nf3 Nc6",
    "e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7 d3 d6",
    "e4 c5 Nc3 Nc6 f4 g6 Nf3 Bg7",
    "e4 c5 Nf3 d6 Bb5+ Bd7 Bxd7+ Qxd7 O-O Nf6",
    "e4 c5 d4 cxd4 c3 dxc3 Nxc3 Nc6 Nf3 d6",
    "e4 c5 Bc4 e6",
)
_E5_REST = (
    "e4 e5 f4 exf4 Nf3 d6 d4 g5",
    "e4 e5 Nc3 Nf6 f4 d5 fxe5 Nxe4",
    "e4 e5 Bc4 Nf6 d3 c6",
    "e4 e5 d4 exd4 c3 d5",
)

OPENINGS: tuple[Opening, ...] = (
    # ---------------------------------------------------------------- White
    Opening("italian", WHITE, "Italian Game", "classical", (
        "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O Re1 a6 Bb3",
        "e4 e5 Nf3 Nc6 Bc4 Nf6 d3 Be7 O-O O-O Re1 d6 c3",
        "e4 e5 Nf3 Nc6 Bc4 Nf6 d3 Bc5 c3") + _NF3_REST),
    Opening("ruy_lopez", WHITE, "Ruy Lopez", "positional", (
        "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3",
        "e4 e5 Nf3 Nc6 Bb5 Nf6 O-O Nxe4 d4 Nd6 Bxc6 dxc6 dxe5 Nf5 Qxd8+ Kxd8 Nc3",
        "e4 e5 Nf3 Nc6 Bb5 d6 d4 Bd7 Nc3") + _NF3_REST),
    Opening("scotch", WHITE, "Scotch Game", "open", (
        "e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Nf6 Nxc6 bxc6 e5 Qe7 Qe2 Nd5 c4",
        "e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Bc5 Be3 Qf6 c3") + _NF3_REST),
    Opening("two_knights", WHITE, "Fried Liver / Ng5 attack", "attacking", (
        "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Nxd5 Nxf7 Kxf7 Qf3+ Ke6 Nc3",
        "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5 Na5 Bb5+ c6 dxc6 bxc6 Be2",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3") + _NF3_REST),
    Opening("evans", WHITE, "Evans Gambit", "gambit", (
        "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bxb4 c3 Ba5 d4 exd4 O-O",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bxb4 c3 Be7 d4",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bb6 a4 a6 Nc3",
        "e4 e5 Nf3 Nc6 Bc4 Nf6 d3") + _NF3_REST),
    Opening("kings_gambit", WHITE, "King's Gambit", "gambit", (
        "e4 e5 f4 exf4 Nf3 g5 h4 g4 Ne5",
        "e4 e5 f4 exf4 Nf3 d6 d4 g5 h4",
        "e4 e5 f4 exf4 Nf3 d5 exd5 Nf6 Bc4",
        "e4 e5 f4 d5 exd5 exf4 Nf3",
        "e4 e5 f4 Bc5 Nf3 d6 c3") + _E4_REST),
    Opening("vienna", WHITE, "Vienna Game", "attacking", (
        "e4 e5 Nc3 Nf6 f4 d5 fxe5 Nxe4 Nf3 Be7 Qe2",
        "e4 e5 Nc3 Nf6 f4 exf4 e5 Ng8 Nf3",
        "e4 e5 Nc3 Nc6 Bc4 Nf6 d3 Bc5 Nf3",
        "e4 e5 Nc3 Bc5 Nf3") + _E4_REST),
    Opening("danish", WHITE, "Danish Gambit", "gambit", (
        "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2 d5 Bxd5",
        "e4 e5 d4 exd4 c3 d5 exd5 Qxd5 cxd4 Nc6 Nf3") + _E4_REST),
    Opening("queens_gambit", WHITE, "Queen's Gambit", "positional", (
        "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 h6 Bh4",
        "d4 d5 c4 e6 Nc3 c6 e3 Nf6 Nf3") + _C4_REST),
    Opening("catalan", WHITE, "Catalan", "positional", (
        "d4 Nf6 c4 e6 g3 d5 Bg2 Be7 Nf3 O-O O-O dxc4 Qc2 a6 a4",
        "d4 d5 c4 e6 g3 Nf6 Bg2",
        "d4 Nf6 c4 e6 g3 Bb4+ Bd2") + _C4_REST),
    Opening("london", WHITE, "London System", "solid", (
        "d4 d5 Bf4 Nf6 e3 c5 c3 Nc6 Nd2 e6 Ngf3 Bd6 Bg3 O-O Bd3",
        "d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O Be2 d6 h3",
        "d4 Nf6 Bf4 e6 e3 c5 c3",
        "d4 Nf6 Bf4 d5 e3",
        "d4 d5 Bf4 c5 e3 Nc6 c3",
        "d4 f5 Bf4 Nf6 e3",
        "d4 e6 Bf4 d5 e3",
        "d4 e5 dxe5 Nc6 Nf3 Qe7 Nc3")),
    Opening("blackmar", WHITE, "Blackmar-Diemer Gambit", "gambit", (
        "d4 d5 e4 dxe4 Nc3 Nf6 f3 exf3 Nxf3 g6 Bc4",
        "d4 d5 e4 dxe4 Nc3 Nf6 f3 exf3 Nxf3 Bg4 h3",
        "d4 d5 e4 e6 Nc3", "d4 d5 e4 c6 Nc3",
        "d4 Nf6 Nc3 d5 e4 dxe4 f3")),
    Opening("english", WHITE, "English Opening", "flexible", (
        "c4 e5 Nc3 Nf6 Nf3 Nc6 g3 d5 cxd5 Nxd5 Bg2 Nb6 O-O",
        "c4 c5 Nf3 Nf6 Nc3 Nc6 g3 d5 cxd5 Nxd5 Bg2",
        "c4 Nf6 Nc3 e6 Nf3 d5 d4",
        "c4 Nf6 Nc3 g6 e4 d6 d4",
        "c4 e6 Nc3 d5 d4", "c4 c6 Nf3 d5 e3")),
    Opening("reti", WHITE, "Réti / King's Indian Attack", "hypermodern", (
        "Nf3 d5 g3 Nf6 Bg2 e6 O-O Be7 d3 O-O Nbd2 c5 e4",
        "Nf3 d5 g3 c5 Bg2 Nc6 O-O e5 d3",
        "Nf3 Nf6 g3 g6 Bg2 Bg7 O-O O-O d3 d6 e4",
        "Nf3 c5 g3 Nc6 Bg2 g6 O-O Bg7 d3")),
    # ---------------------------------------------------------------- Black against 1.e4
    Opening("najdorf", BLACK_E4, "Sicilian Najdorf", "sharp", (
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5 Nb3 Be6 f3 Be7",
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Bg5 e6 f4 Be7",
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be2 e5 Nb3 Be7 O-O O-O",
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Bc4 e6 Bb3 b5") + _SICILIAN_REST),
    Opening("dragon", BLACK_E4, "Sicilian Dragon", "attacking", (
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6 Be3 Bg7 f3 O-O Qd2 Nc6 Bc4 Bd7",
        "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6 Be2 Bg7 O-O O-O") + _SICILIAN_REST),
    Opening("open_game", BLACK_E4, "1...e5 main lines", "classical", (
        "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O",
        "e4 e5 Nf3 Nc6 Bb5 a6 Bxc6 dxc6 O-O f6",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bxb4 c3 Ba5",
        "e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d3 d6",
        "e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Nf6 Nxc6 bxc6",
        "e4 e5 Nf3 Nc6 Nc3 Nf6 Bb5 Bb4") + _E5_REST),
    Opening("petrov", BLACK_E4, "Petrov Defense", "solid", (
        "e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5 Bd3 Nc6 O-O Be7",
        "e4 e5 Nf3 Nf6 d4 Nxe4 Bd3 d5 Nxe5 Nd7",
        "e4 e5 Nf3 Nf6 Nc3 Nc6 Bb5 Bb4") + _E5_REST),
    Opening("french", BLACK_E4, "French Defense", "solid", (
        "e4 e6 d4 d5 Nc3 Nf6 Bg5 Be7 e5 Nfd7 Bxe7 Qxe7 f4 O-O",
        "e4 e6 d4 d5 Nc3 Nf6 e5 Nfd7 f4 c5 Nf3 Nc6",
        "e4 e6 d4 d5 Nd2 Nf6 e5 Nfd7 Bd3 c5 c3 Nc6 Ne2 cxd4",
        "e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6",
        "e4 e6 d4 d5 exd5 exd5 Nf3 Nf6 Bd3 Bd6 O-O O-O",
        "e4 e6 Nf3 d5", "e4 e6 d3 d5")),
    Opening("caro_kann", BLACK_E4, "Caro-Kann Defense", "solid", (
        "e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6 h4 h6 Nf3 Nd7",
        "e4 c6 d4 d5 Nd2 dxe4 Nxe4 Bf5",
        "e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2 Nd7 O-O Ne7",
        "e4 c6 d4 d5 exd5 cxd5 Bd3 Nc6 c3 Nf6 Bf4 Bg4",
        "e4 c6 d4 d5 exd5 cxd5 c4 Nf6 Nc3 e6 Nf3 Be7",
        "e4 c6 Nf3 d5", "e4 c6 Nc3 d5", "e4 c6 c4 d5")),
    Opening("scandinavian", BLACK_E4, "Scandinavian Defense", "direct", (
        "e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6 Nf3 Bf5 Bc4 e6",
        "e4 d5 exd5 Qxd5 d4 Nc6 Nf3 Bg4", "e4 d5 exd5 Qxd5 Nf3 Nf6",
        "e4 d5 e5 Bf5 d4 e6", "e4 d5 Nc3 dxe4 Nxe4 Bf5")),
    Opening("pirc", BLACK_E4, "Pirc Defense", "hypermodern", (
        "e4 d6 d4 Nf6 Nc3 g6 Nf3 Bg7 Be2 O-O O-O c6",
        "e4 d6 d4 Nf6 Nc3 g6 f4 Bg7 Nf3 O-O Bd3 Na6",
        "e4 d6 d4 Nf6 Nc3 g6 Be3 Bg7 Qd2 c6",
        "e4 d6 Nf3 Nf6 Nc3 g6 d4 Bg7", "e4 d6 Bc4 Nf6 d3 g6")),
    Opening("alekhine", BLACK_E4, "Alekhine Defense", "provocative", (
        "e4 Nf6 e5 Nd5 d4 d6 Nf3 Bg4 Be2 e6 O-O Be7",
        "e4 Nf6 e5 Nd5 c4 Nb6 d4 d6 exd6 exd6 Nc3 Be7",
        "e4 Nf6 Nc3 d5 exd5 Nxd5", "e4 Nf6 e5 Nd5 Nf3 d6")),
    # ---------------------------------------------------------------- Black against 1.d4, 1.c4, 1.Nf3
    Opening("qgd", BLACK_D4, "Queen's Gambit Declined", "solid", (
        "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 h6 Bh4 b6",
        "d4 d5 c4 e6 Nc3 Nf6 cxd5 exd5 Bg5 Be7 e3 O-O",
        "d4 d5 c4 e6 Nf3 Nf6 g3 Be7 Bg2 O-O O-O dxc4",
        "d4 d5 c4 e6 Nf3 Nf6 Nc3 Be7 Bf4 O-O",
        "d4 d5 Bf4 Nf6 e3 e6 Nf3 Bd6 Bg3 O-O", "d4 d5 Nf3 Nf6 Bf4 e6 e3 Bd6",
        "c4 e6 Nc3 d5 d4 Nf6", "c4 e6 Nf3 d5", "Nf3 d5 g3 Nf6 Bg2 e6 O-O Be7",
        "Nf3 d5 d4 Nf6 c4 e6")),
    Opening("slav", BLACK_D4, "Slav Defense", "solid", (
        "d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5 e3 e6 Bxc4 Bb4",
        "d4 d5 c4 c6 Nf3 Nf6 e3 Bf5", "d4 d5 c4 c6 Nc3 Nf6 e3 e6 Nf3 Nbd7",
        "d4 d5 c4 c6 cxd5 cxd5 Nc3 Nf6 Bf4 Nc6",
        "d4 d5 Bf4 Nf6 e3 Bf5", "d4 d5 Nf3 Nf6 Bf4 Bf5",
        "c4 c6 Nc3 d5", "c4 c6 e4 d5", "c4 c6 Nf3 d5", "Nf3 d5 g3 Nf6 Bg2 c6 O-O Bg4",
        "Nf3 d5 d4 Nf6 c4 c6")),
    Opening("kings_indian", BLACK_D4, "King's Indian Defense", "attacking", (
        "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5 O-O Nc6 d5 Ne7",
        "d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 f3 O-O Be3 e5",
        "d4 Nf6 c4 g6 Nf3 Bg7 g3 O-O Bg2 d6 O-O Nbd7",
        "d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O Be2 d6", "d4 Nf6 Nf3 g6 Bf4 Bg7 e3 O-O",
        "c4 Nf6 Nc3 g6 e4 d6 d4 Bg7", "c4 Nf6 g3 g6 Bg2 Bg7",
        "Nf3 Nf6 g3 g6 Bg2 Bg7 O-O O-O d3 d6", "Nf3 Nf6 c4 g6 Nc3 Bg7 e4 d6")),
    Opening("grunfeld", BLACK_D4, "Grünfeld Defense", "dynamic", (
        "d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7 Bc4 c5 Ne2 Nc6 Be3 O-O",
        "d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7 Nf3 c5",
        "d4 Nf6 c4 g6 Nc3 d5 Nf3 Bg7 Qb3 dxc4 Qxc4 O-O e4 a6",
        "d4 Nf6 c4 g6 Nf3 Bg7 g3 d5",
        "d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O", "d4 Nf6 Nf3 g6 Bf4 Bg7",
        "c4 Nf6 Nc3 d5 cxd5 Nxd5", "Nf3 Nf6 g3 g6 Bg2 Bg7 O-O O-O", "Nf3 Nf6 c4 g6 Nc3 d5")),
    Opening("nimzo", BLACK_D4, "Nimzo / Queen's Indian", "flexible", (
        "d4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5 Nf3 c5 O-O Nc6",
        "d4 Nf6 c4 e6 Nc3 Bb4 Qc2 O-O a3 Bxc3+ Qxc3 d5",
        "d4 Nf6 c4 e6 Nf3 b6 g3 Ba6 b3 Bb4+ Bd2 Be7",
        "d4 Nf6 c4 e6 Nf3 b6 e3 Bb7", "d4 Nf6 c4 e6 g3 d5 Bg2 Be7",
        "d4 Nf6 Bf4 e6 e3 c5", "d4 Nf6 Nf3 e6 Bf4 c5",
        "c4 Nf6 Nc3 e6 Nf3 Bb4", "Nf3 Nf6 c4 e6 Nc3 Bb4", "Nf3 Nf6 g3 b6 Bg2 Bb7")),
    Opening("dutch", BLACK_D4, "Leningrad Dutch", "attacking", (
        "d4 f5 g3 Nf6 Bg2 g6 Nf3 Bg7 O-O O-O c4 d6",
        "d4 f5 c4 Nf6 Nc3 g6 Nf3 Bg7 g3 O-O Bg2 d6", "d4 f5 Nf3 Nf6 Bf4 g6 e3 Bg7",
        "d4 f5 Nc3 Nf6 Bg5 d5", "c4 f5 Nc3 Nf6 g3 g6 Bg2 Bg7", "Nf3 f5 g3 Nf6 Bg2 g6")),
    Opening("benoni", BLACK_D4, "Modern Benoni", "sharp", (
        "d4 Nf6 c4 c5 d5 e6 Nc3 exd5 cxd5 d6 e4 g6 Nf3 Bg7 Be2 O-O O-O Re8",
        "d4 Nf6 c4 c5 e3 g6", "d4 Nf6 Nf3 c5 d5 g6", "d4 Nf6 Bf4 c5",
        "c4 c5 Nc3 g6 g3 Bg7", "Nf3 c5 c4 Nf6 Nc3 g6")),
    Opening("benko", BLACK_D4, "Benko Gambit", "gambit", (
        "d4 Nf6 c4 c5 d5 b5 cxb5 a6 bxa6 g6 Nc3 Bxa6 e4 Bxf1 Kxf1 d6",
        "d4 Nf6 c4 c5 d5 b5 cxb5 a6 b6 d6",
        "d4 Nf6 c4 c5 e3 g6", "d4 Nf6 Nf3 c5 d5 b5", "d4 Nf6 Bf4 c5",
        "c4 c5 Nc3 g6 g3 Bg7", "Nf3 c5 c4 Nf6 Nc3 g6")),
    Opening("budapest", BLACK_D4, "Budapest Gambit", "gambit", (
        "d4 Nf6 c4 e5 dxe5 Ng4 Nf3 Bc5 e3 Nc6 Be2 Ncxe5",
        "d4 Nf6 c4 e5 dxe5 Ng4 Bf4 Nc6 Nf3 Bb4+ Nbd2 Qe7",
        "d4 Nf6 c4 e5 dxe5 Ng4 e4 Nxe5", "d4 Nf6 c4 e5 d5 Bc5",
        "d4 Nf6 Nf3 e6", "d4 Nf6 Bf4 e6", "c4 e5 Nc3 Nf6", "Nf3 Nf6 c4 e6")),
)
_BY_KEY = {o.key: o for o in OPENINGS}


def for_slot(slot: str) -> list[Opening]:
    return [o for o in OPENINGS if o.slot == slot]


def is_valid(slot: str, key: str) -> bool:
    return key == ANY or (key in _BY_KEY and _BY_KEY[key].slot == slot)


@lru_cache(maxsize=None)
def book(key: str) -> dict[str, chess.Move]:
    """position key -> the move this opening plays there (your side only)."""
    opening = _BY_KEY[key]
    mine = chess.WHITE if opening.slot == WHITE else chess.BLACK
    moves: dict[str, chess.Move] = {}
    for line in opening.lines:
        board = chess.Board()
        for san in line.split():
            move = board.parse_san(san)
            if board.turn == mine:
                moves.setdefault(position_key(board), move)
            board.push(move)
    return moves


def book_move(board: chess.Board, keys) -> tuple[chess.Move, str] | None:
    """(move, opening name) if one of the chosen openings has a move for this position."""
    for key in keys:
        if key not in _BY_KEY:
            continue
        opening = _BY_KEY[key]
        if (opening.slot == WHITE) != (board.turn == chess.WHITE):
            continue
        move = book(key).get(position_key(board))
        if move is not None and board.is_legal(move):
            return move, opening.name
    return None
