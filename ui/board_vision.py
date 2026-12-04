"""Piece recognition that works with any board theme and piece set.

Every known piece is stored as a small grid of (alpha, r, g, b) samples. To read
a square we estimate *that square's* background colour (so light/dark squares
and last-move highlights are all handled), paint each known piece onto it, and
pick whichever prediction - or the bare background, meaning "empty" - is
closest to what is actually on screen.

The library starts from the bundled PNG sprites. Calibrating from a capture of
the starting position replaces them with the pieces really on screen, so any
site's piece style works.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import chess
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage

CELL = 60                       # scan images are 8 x 60px
GRID = 12                       # samples per axis inside a square
INSET = 0.12                    # skip the square's outer 12% (coordinates, borders)
ALPHA_LO, ALPHA_HI = 8, 28      # |dRGB| from background mapped to alpha 0..1
OCCUPIED_DIFF = 25              # |dRGB| that counts as "something drawn here"
OCCUPIED_MIN = 0.06             # share of such samples that makes a square occupied

_EDGE = [int(CELL * t) for t in (0.25, 0.35, 0.5, 0.65, 0.75)]

Rgb = tuple[int, int, int]


def _rgb(v: int) -> Rgb:
    return (v >> 16) & 255, (v >> 8) & 255, v & 255


def _diff(a: Rgb, b: Rgb) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def background(image: QImage, col: int, row: int, mask: QImage | None = None) -> Rgb:
    """Most common colour along the square's edges (labels sit in the corners).
    Pixels under our own arrows (`mask` alpha) are ignored."""
    ox, oy = col * CELL, row * CELL
    buckets: dict[Rgb, list[Rgb]] = {}
    for t in _EDGE:
        for x, y in ((t, 2), (t, CELL - 3), (2, t), (CELL - 3, t)):
            if mask is not None and (mask.pixel(ox + x, oy + y) >> 24) & 255:
                continue
            c = _rgb(image.pixel(ox + x, oy + y))
            buckets.setdefault((c[0] >> 4, c[1] >> 4, c[2] >> 4), []).append(c)
    if not buckets:                                   # every edge covered
        c = _rgb(image.pixel(ox + 2, oy + 2))
        buckets[c] = [c]
    best = max(buckets.values(), key=len)
    n = len(best)
    return (sum(c[0] for c in best) // n, sum(c[1] for c in best) // n,
            sum(c[2] for c in best) // n)


@dataclass(frozen=True)
class Square:
    bg: Rgb
    samples: tuple[Rgb | None, ...]           # None = hidden under one of our arrows

    @property
    def occupancy(self) -> float:
        seen = [s for s in self.samples if s is not None]
        if not seen:
            return 0.0
        return sum(1 for s in seen if _diff(s, self.bg) > OCCUPIED_DIFF) / len(seen)


_INNER = int(CELL * INSET)
_SPAN = CELL - 2 * _INNER


def _patch(image: QImage, col: int, row: int) -> QImage:
    ox, oy = col * CELL, row * CELL
    return image.copy(ox + _INNER, oy + _INNER, _SPAN, _SPAN).scaled(
        GRID, GRID, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)


def read_square(image: QImage, col: int, row: int, mask: QImage | None = None) -> Square:
    """Area-averaged GRID x GRID samples, so a piece drawn a pixel off still matches.

    `mask` is a same-size image of what we drew over the board (arrows); samples
    it touches are dropped instead of being mistaken for pieces."""
    patch = _patch(image, col, row)
    hidden = _patch(mask, col, row) if mask is not None else None
    samples = []
    for y in range(GRID):
        for x in range(GRID):
            if hidden is not None and (hidden.pixel(x, y) >> 24) & 255 > 3:
                samples.append(None)
            else:
                samples.append(_rgb(patch.pixel(x, y)))
    return Square(background(image, col, row, mask), tuple(samples))


def read_squares(image: QImage, mask: QImage | None = None) -> list[list[Square]]:
    if mask is not None:
        mask = mask.convertToFormat(QImage.Format_ARGB32)
    return [[read_square(image, c, r, mask) for c in range(8)] for r in range(8)]


HIGHLIGHT_DIFF = 40              # |dRGB| from the usual square colour that counts as highlighted


def highlighted_squares(squares: list[list[Square]]) -> set[tuple[int, int]]:
    """(row, col) of squares whose colour differs from the other squares of the same
    shade, e.g. the site's last-move highlight. Empty when the board has no clear
    pattern (textured themes would mark half the board)."""
    marked = set()
    for parity in (0, 1):
        cells = [(r, c) for r in range(8) for c in range(8) if (r + c) % 2 == parity]
        buckets: dict[Rgb, int] = {}
        for r, c in cells:
            bg = squares[r][c].bg
            key = (bg[0] >> 4, bg[1] >> 4, bg[2] >> 4)
            buckets[key] = buckets.get(key, 0) + 1
        common = max(buckets, key=buckets.get)
        base = [squares[r][c].bg for r, c in cells
                if (squares[r][c].bg[0] >> 4, squares[r][c].bg[1] >> 4, squares[r][c].bg[2] >> 4) == common]
        usual = tuple(sum(b[i] for b in base) // len(base) for i in range(3))
        marked |= {(r, c) for r, c in cells if _diff(squares[r][c].bg, usual) > HIGHLIGHT_DIFF}
    return marked if len(marked) <= 4 else set()


Template = tuple[tuple[float, int, int, int] | None, ...]   # (alpha, r, g, b) per sample


def template_from_square(sq: Square) -> Template:
    """Separate the piece from its square.

    Edge samples are a blend of the piece's main colour F and the background B.
    Samples lying on the line B->F are un-mixed into (alpha, F) so the piece can
    be painted cleanly onto a square of another colour; anything else (outlines,
    details) is kept as an opaque sample."""
    bg = sq.bg
    strong = sorted((s for s in sq.samples if s is not None and _diff(s, bg) > 60), key=sum)
    main = strong[len(strong) // 2] if strong else None
    fb = (main[0] - bg[0], main[1] - bg[1], main[2] - bg[2]) if main else (0, 0, 0)
    n2 = fb[0] ** 2 + fb[1] ** 2 + fb[2] ** 2
    out = []
    for s in sq.samples:
        if s is None:
            out.append(None)
            continue
        d = _diff(s, bg)
        if n2 and d > ALPHA_LO:
            v = (s[0] - bg[0], s[1] - bg[1], s[2] - bg[2])
            t = (v[0] * fb[0] + v[1] * fb[1] + v[2] * fb[2]) / n2
            resid = abs(v[0] - t * fb[0]) + abs(v[1] - t * fb[1]) + abs(v[2] - t * fb[2])
            if 0.0 < t < 1.0 and resid <= 30:
                out.append((t, *main))
                continue
        a = min(1.0, max(0.0, (d - ALPHA_LO) / (ALPHA_HI - ALPHA_LO)))
        out.append((a, *s))
    return tuple(out)



def _error(sq: Square, t: Template | None) -> float:
    """Mean per-channel difference between the square and template-on-its-background."""
    br, bg, bb = sq.bg
    total = 0.0
    n = 0
    if t is None:
        for s in sq.samples:
            if s is not None:
                total += abs(s[0] - br) + abs(s[1] - bg) + abs(s[2] - bb)
                n += 1
    else:
        for s, ts in zip(sq.samples, t):
            if s is None or ts is None:
                continue
            a, tr, tg, tb = ts
            ia = 1.0 - a
            total += (abs(s[0] - (a * tr + ia * br)) + abs(s[1] - (a * tg + ia * bg))
                      + abs(s[2] - (a * tb + ia * bb)))
            n += 1
    return total / (3 * n) if n else 0.0


@dataclass
class PieceLibrary:
    source: str = "none"
    templates: dict[chess.Piece, list[Template]] = field(default_factory=dict)

    @property
    def calibrated(self) -> bool:
        return self.source.startswith("calibrated")

    def classify(self, sq: Square):
        """(piece or None, error of the winner, best piece candidate)."""
        best_piece, best_err = None, _error(sq, None)
        cand, cand_err = None, float("inf")
        for piece, instances in self.templates.items():
            e = min(_error(sq, t) for t in instances)
            if e < cand_err:
                cand, cand_err = piece, e
            if e < best_err:
                best_piece, best_err = piece, e
        return best_piece, best_err, cand

    # ---------------------------------------------------------------- builders
    @classmethod
    def from_sprites(cls, templates: list[tuple[chess.Piece, QImage]]) -> PieceLibrary:
        lib = cls("built-in PNG pieces")
        for piece, sprite in templates:
            img = sprite.convertToFormat(QImage.Format_ARGB32).scaled(
                CELL, CELL, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            patch = img.copy(_INNER, _INNER, _SPAN, _SPAN).scaled(
                GRID, GRID, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
            ).convertToFormat(QImage.Format_ARGB32)          # un-premultiplied colours
            out = []
            for y in range(GRID):
                for x in range(GRID):
                    v = patch.pixel(x, y)
                    out.append((((v >> 24) & 255) / 255, *_rgb(v)))
            lib.templates[piece] = [tuple(out)]
        return lib

    @classmethod
    def from_start_position(cls, squares: list[list[Square]]):
        """Learn the pieces from the squares of a starting-position scan.

        Returns (library or None, colour at the bottom of the screen, message)."""
        occ = [[squares[r][c].occupancy >= OCCUPIED_MIN for c in range(8)] for r in range(8)]
        if not (all(all(occ[r]) for r in (0, 1, 6, 7)) and not any(any(occ[r]) for r in (2, 3, 4, 5))):
            rows = "/".join("".join("#" if o else "." for o in occ[r]) for r in range(8))
            return None, None, f"not a starting position (occupied: {rows})"

        def mean_luma(rows):
            vals = [sum(s) / 3 for r in rows for c in range(8) for s in squares[r][c].samples
                    if s is not None and _diff(s, squares[r][c].bg) > OCCUPIED_DIFF]
            return sum(vals) / max(1, len(vals))

        bottom = chess.WHITE if mean_luma([6, 7]) > mean_luma([0, 1]) else chess.BLACK
        start = chess.Board()
        lib = cls("calibrated from screen")
        for r in (0, 1, 6, 7):
            for c in range(8):
                f, rank = (c, 7 - r) if bottom == chess.WHITE else (7 - c, r)
                piece = start.piece_at(chess.square(f, rank))
                # Keep every instance: pieces start on both square colours, and the
                # copy learned on the matching colour fits best.
                lib.templates.setdefault(piece, []).append(template_from_square(squares[r][c]))
        return lib, bottom, "learned all 12 piece types from the starting position"

    # ---------------------------------------------------------------- persistence
    def save(self, path: Path) -> None:
        data = {"source": self.source, "grid": GRID,
                "templates": {p.symbol(): [[list(s) if s is not None else None for s in t] for t in ts]
                              for p, ts in self.templates.items()}}
        path.write_text(json.dumps(data), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> PieceLibrary | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("grid") != GRID:
                return None
            templates = {chess.Piece.from_symbol(k): [tuple(tuple(s) if s is not None else None for s in t)
                                                      for t in v]
                         for k, v in data["templates"].items()}
            if len(templates) != 12 or any(not ts or any(len(t) != GRID * GRID for t in ts)
                                           for ts in templates.values()):
                return None
            return cls(data.get("source", "calibrated (saved)"), templates)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None


# -------------------------------------------------------------------- board snapping
def _grid_fit(image: QImage, x0: int, y0: int, side: int) -> float:
    """Share of square-corner samples that follow a checkerboard pattern."""
    cell = side / 8
    pts = []
    for r in range(8):
        for c in range(8):
            for fx, fy in ((0.05, 0.05), (0.95, 0.05), (0.05, 0.95), (0.95, 0.95)):
                rr, g, b = _rgb(image.pixel(int(x0 + (c + fx) * cell), int(y0 + (r + fy) * cell)))
                pts.append(((r + c) % 2, 299 * rr + 587 * g + 114 * b))
    lumas = sorted(lum for _, lum in pts)
    threshold = (lumas[len(lumas) // 4] + lumas[3 * len(lumas) // 4]) / 2
    agree = sum(1 for parity, lum in pts if (lum > threshold) == (parity == 0))
    return max(agree, len(pts) - agree) / len(pts)


def snap_to_board(image: QImage) -> tuple[QRect, float]:
    """Best square sub-rectangle of a capture that lines up with the board grid.

    Handles a selection a bit taller/wider than the board (e.g. a name bar under
    it) or a few pixels too large all round. Returns (rect, fit 0.5-1.0)."""
    image = image.convertToFormat(QImage.Format_ARGB32)
    w, h = image.width(), image.height()
    side0 = min(w, h)
    best = (QRect(0, 0, side0, side0), -1.0)
    step = max(1, side0 // 200)
    for shrink in range(0, max(1, side0 // 25), step):          # up to 4% smaller
        side = side0 - shrink
        for y in range(0, h - side + 1, step):
            for x in range(0, w - side + 1, step):
                fit = _grid_fit(image, x, y, side)
                if fit > best[1] + 1e-9:
                    best = (QRect(x, y, side, side), fit)
    return best


def scaled_scan(image: QImage) -> QImage:
    return image.scaled(8 * CELL, 8 * CELL, Qt.IgnoreAspectRatio,
                        Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32)
