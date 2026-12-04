"""Built-in practice positions: meme openings, mainline openings, endgame drills.

Each preset fills the setup screen's FEN or PGN field; nothing else is special
about them, so they go through the normal position validation.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.settings import StartMode


@dataclass(frozen=True)
class Preset:
    group: str
    name: str
    mode: StartMode
    text: str
    note: str = ""


PRESETS: list[Preset] = [
    # ---- meme openings ----------------------------------------------------
    Preset("Meme openings", "Bongcloud", StartMode.PGN, "1. e4 e5 2. Ke2 *",
           "The king walks out on move 2."),
    Preset("Meme openings", "Double Bongcloud", StartMode.PGN, "1. e4 e5 2. Ke2 Ke7 *"),
    Preset("Meme openings", "Fried Liver Attack", StartMode.PGN,
           "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 *",
           "White sacrifices a knight on f7."),
    Preset("Meme openings", "Jerome Gambit", StartMode.PGN,
           "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. Bxf7+ *"),
    Preset("Meme openings", "Halloween Gambit", StartMode.PGN,
           "1. e4 e5 2. Nf3 Nc6 3. Nc3 Nf6 4. Nxe5 *"),
    Preset("Meme openings", "Stafford Gambit", StartMode.PGN, "1. e4 e5 2. Nf3 Nf6 3. Nxe5 Nc6 *"),
    Preset("Meme openings", "Englund Gambit", StartMode.PGN, "1. d4 e5 *"),
    Preset("Meme openings", "Elephant Gambit", StartMode.PGN, "1. e4 e5 2. Nf3 d5 *"),
    Preset("Meme openings", "Grob Attack", StartMode.PGN, "1. g4 *"),
    Preset("Meme openings", "Danish Gambit", StartMode.PGN, "1. e4 e5 2. d4 exd4 3. c3 *"),
    # ---- mainline openings ------------------------------------------------
    Preset("Openings", "Italian Game", StartMode.PGN, "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *"),
    Preset("Openings", "Ruy Lopez", StartMode.PGN, "1. e4 e5 2. Nf3 Nc6 3. Bb5 *"),
    Preset("Openings", "Sicilian Najdorf", StartMode.PGN,
           "1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 *"),
    Preset("Openings", "French Defence", StartMode.PGN, "1. e4 e6 2. d4 d5 *"),
    Preset("Openings", "Caro-Kann Defence", StartMode.PGN, "1. e4 c6 2. d4 d5 *"),
    Preset("Openings", "Queen's Gambit Declined", StartMode.PGN, "1. d4 d5 2. c4 e6 *"),
    Preset("Openings", "London System", StartMode.PGN, "1. d4 d5 2. Bf4 *"),
    Preset("Openings", "King's Indian Defence", StartMode.PGN,
           "1. d4 Nf6 2. c4 g6 3. Nc3 Bg7 4. e4 d6 *"),
    # ---- endgame drills ---------------------------------------------------
    Preset("Endgame drills", "Queen vs king (mate it)", StartMode.FEN,
           "8/8/8/4k3/8/8/8/4K2Q w - - 0 1"),
    Preset("Endgame drills", "Rook vs king (mate it)", StartMode.FEN,
           "8/8/8/4k3/8/8/8/R3K3 w - - 0 1"),
    Preset("Endgame drills", "King and pawn vs king", StartMode.FEN,
           "8/8/8/8/3k4/8/4P3/4K3 w - - 0 1", "Opposition decides it."),
    Preset("Endgame drills", "Lucena position (rook endgame)", StartMode.FEN,
           "1K1k4/1P6/8/8/8/8/r7/2R5 w - - 0 1", "Build a bridge to promote."),
    Preset("Endgame drills", "Two bishops vs king", StartMode.FEN,
           "8/8/8/4k3/8/8/8/2B1KB2 w - - 0 1"),
]


def groups() -> list[str]:
    seen: list[str] = []
    for p in PRESETS:
        if p.group not in seen:
            seen.append(p.group)
    return seen


def find(name: str) -> Preset | None:
    return next((p for p in PRESETS if p.name == name), None)
