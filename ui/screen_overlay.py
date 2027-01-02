"""Screen Practice drawing: coloured move arrows over the real board, and the
info panel (eval, depth, every move graded, recommended move, your accuracy)."""
from __future__ import annotations

import html
from dataclasses import dataclass

import chess
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QLabel, QPushButton, QScrollArea, QSizeGrip, QSizePolicy, QVBoxLayout,
                               QWidget)

from analytics.classify import MoveJudgement, Quality
from analytics.screen_insight import (COLORS, LABELS, RECOMMENDED, Arrow, Insight, arrows_for,
                                      demo_insight, white_pov)
from analytics.think_time import ThinkPlan, fmt_seconds
from core.settings import OverlaySettings
from ui.live_controls import LiveControls

ARROW_OPACITY = 0.82
MASK_PAD = 0.05                      # mask is drawn a bit wider than the arrows


# ------------------------------------------------------------------ arrows
def square_center(square: chess.Square, orientation: chess.Color, w: float, h: float) -> QPointF:
    f, r = chess.square_file(square), chess.square_rank(square)
    col = f if orientation == chess.WHITE else 7 - f
    row = 7 - r if orientation == chess.WHITE else r
    return QPointF((col + 0.5) * w / 8, (row + 0.5) * h / 8)


def paint_arrows(p: QPainter, w: float, h: float, arrows: list[Arrow], orientation: chess.Color,
                 opacity: float = ARROW_OPACITY, pad: float = 0.0) -> None:
    s = min(w, h) / 8
    p.setRenderHint(QPainter.Antialiasing)
    for arrow in arrows:
        a = square_center(arrow.move.from_square, orientation, w, h)
        b = square_center(arrow.move.to_square, orientation, w, h)
        length = QLineF(a, b).length()
        if length < 1:
            continue
        ux, uy = (b.x() - a.x()) / length, (b.y() - a.y()) / length
        nx, ny = -uy, ux
        color = QColor(arrow.color)
        color.setAlphaF(opacity)
        width = (arrow.width + pad) * s
        head_len = max(0.34, arrow.width * 2.3 + pad) * s
        head_w = max(0.38, arrow.width * 2.6 + pad) * s
        start = QPointF(a.x() + ux * s * 0.18, a.y() + uy * s * 0.18)
        tip = QPointF(b.x() - ux * s * 0.08, b.y() - uy * s * 0.08)
        base = QPointF(tip.x() - ux * head_len, tip.y() - uy * head_len)
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(start, base)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([
            tip,
            QPointF(base.x() + nx * head_w / 2, base.y() + ny * head_w / 2),
            QPointF(base.x() - nx * head_w / 2, base.y() - ny * head_w / 2),
        ]))
        if arrow.label:
            middle, r = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2), (0.2 + pad) * s
            p.drawEllipse(middle, r, r)
            font = QFont("Segoe UI")
            font.setPixelSize(max(8, int(s * 0.26)))
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("#101410"))
            p.drawText(QRectF(middle.x() - r, middle.y() - r, 2 * r, 2 * r), Qt.AlignCenter, arrow.label)
            p.setPen(Qt.NoPen)


def arrow_mask(arrows: list[Arrow], orientation: chess.Color, size: int = 480) -> QImage | None:
    """Where our arrows cover the board, at scan resolution (None = no arrows)."""
    if not arrows:
        return None
    mask = QImage(size, size, QImage.Format_ARGB32)
    mask.fill(Qt.transparent)
    p = QPainter(mask)
    paint_arrows(p, size, size, arrows, orientation, opacity=1.0, pad=MASK_PAD)
    p.end()
    return mask


def union_masks(a: QImage | None, b: QImage | None) -> QImage | None:
    if a is None or b is None:
        return a or b
    out = a.copy()
    p = QPainter(out)
    p.drawImage(0, 0, b)
    p.end()
    return out


def arrow_switches(s: OverlaySettings) -> dict:
    """Which arrow kinds are switched on (Brilliant counts as Best)."""
    return {RECOMMENDED: s.arrow_recommended, Quality.BEST: s.arrow_best,
            Quality.BRILLIANT: s.arrow_best, Quality.EXCELLENT: s.arrow_excellent,
            Quality.GOOD: s.arrow_good, Quality.INACCURACY: s.arrow_inaccuracy,
            Quality.MISTAKE: s.arrow_mistake, Quality.BLUNDER: s.arrow_blunder}


PREVIEW_SIZE = 216


def overlay_preview(settings: OverlaySettings, target_accuracy: float, size: int = PREVIEW_SIZE) -> QImage:
    """Example board with the arrows the current settings would draw."""
    from core.paths import app_root
    from ui.screen_debug import render_board_image

    sprites = []
    for letter, piece_type in zip("kqrbnp", (chess.KING, chess.QUEEN, chess.ROOK,
                                              chess.BISHOP, chess.KNIGHT, chess.PAWN)):
        for shade, color in (("l", chess.WHITE), ("d", chess.BLACK)):
            img = QImage(str(app_root() / f"Chess_{letter}{shade}t60.png"))
            if not img.isNull():
                sprites.append((chess.Piece(piece_type, color), img))
    insight = demo_insight(target_accuracy)
    image = render_board_image(chess.Board(insight.fen), chess.WHITE, sprites, size,
                               QColor(235, 236, 208), QColor(115, 149, 82))
    if settings.show_arrows:
        p = QPainter(image)
        paint_arrows(p, size, size, arrows_for(insight, arrow_switches(settings)), chess.WHITE)
        p.end()
    return image


class BoardArrowOverlay(QWidget):
    """Transparent, click-through window over the real board showing the arrows."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Chess practice arrows")
        self.arrows: list[Arrow] = []
        self.orientation = chess.WHITE

    def set_arrows(self, arrows: list[Arrow], orientation: chess.Color) -> None:
        self.arrows, self.orientation = list(arrows), orientation
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_arrows(p, self.width(), self.height(), self.arrows, self.orientation)
        p.end()


# ------------------------------------------------------------------ move timer
TIMER_COLORS = {"early": "#3ea6ff", "in_range": "#35c759", "late": "#e05a5a", "idle": "#8f98a8"}


@dataclass
class TimerState:
    my_turn: bool = False
    elapsed_ms: int = 0
    plan: ThinkPlan | None = None
    clock_ms: int | None = None            # your estimated remaining clock

    def headline(self) -> tuple[str, str, str]:
        """(big text, detail, colour)."""
        if not self.my_turn:
            return (fmt_seconds(self.elapsed_ms), "Opponent thinking", TIMER_COLORS["idle"])
        if self.plan is None:
            return (fmt_seconds(self.elapsed_ms), "Working out the time budget…", TIMER_COLORS["idle"])
        state, text = self.plan.status(self.elapsed_ms)
        return fmt_seconds(self.elapsed_ms), text, TIMER_COLORS[state]


def paint_timer(p: QPainter, rect: QRectF, state: TimerState, font_px: float) -> None:
    """Elapsed time, target/range text and a bar with the range zone + target tick."""
    big, detail, color = state.headline()
    plan = state.plan if state.my_turn else None
    font = QFont("Segoe UI")
    font.setPixelSize(max(10, int(font_px * 1.6)))
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor(color))
    line_h = font.pixelSize() * 1.2
    p.drawText(QRectF(rect.x(), rect.y(), rect.width() * 0.4, line_h), Qt.AlignLeft | Qt.AlignVCenter, big)
    small = QFont("Segoe UI")
    small.setPixelSize(max(9, int(font_px * 0.8)))
    p.setFont(small)
    p.setPen(QColor("#e7e9ee"))
    if plan is not None:
        right = (f"target {fmt_seconds(plan.target_ms)} · range "
                 f"{fmt_seconds(plan.min_ms)}–{fmt_seconds(plan.max_ms)}")
    else:
        right = ""
    if state.clock_ms is not None:
        right += (" · " if right else "") + f"clock ≈{fmt_seconds(state.clock_ms)}"
    p.drawText(QRectF(rect.x() + rect.width() * 0.3, rect.y(), rect.width() * 0.7, line_h),
               Qt.AlignRight | Qt.AlignVCenter, right)
    y = rect.y() + line_h + 2
    bar_h = max(6.0, font_px * 0.55)
    bar = QRectF(rect.x(), y, rect.width(), bar_h)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 28))
    p.drawRoundedRect(bar, bar_h / 2, bar_h / 2)
    if plan is not None:
        scale = max(plan.max_ms * 1.25, 1000)
        zone = QRectF(bar.x() + bar.width() * plan.min_ms / scale, bar.y(),
                      bar.width() * (plan.max_ms - plan.min_ms) / scale, bar_h)
        p.setBrush(QColor(53, 199, 89, 70))
        p.drawRect(zone)
        fill = min(1.0, state.elapsed_ms / scale)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * fill, bar_h), bar_h / 2, bar_h / 2)
        tx = bar.x() + bar.width() * plan.target_ms / scale
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(QPointF(tx, bar.y() - 3), QPointF(tx, bar.y() + bar_h + 3))
    y += bar_h + 4
    p.setPen(QColor(color if state.my_turn else "#8f98a8"))
    p.setFont(small)
    advice = plan.advice if plan is not None else ""
    text = QFontMetrics(small).elidedText(detail + (f"  ·  {advice}" if advice else ""),
                                          Qt.ElideRight, int(rect.width()))
    p.drawText(QRectF(rect.x(), y, rect.width(), small.pixelSize() * 1.3), Qt.AlignLeft | Qt.AlignVCenter, text)


class TimerBar(QWidget):
    """Move timer strip used above the info panels."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = TimerState()
        self.setMinimumHeight(64)
        self.setMaximumHeight(72)

    def set_state(self, state: TimerState) -> None:
        self.state = state
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_timer(p, QRectF(self.rect().adjusted(6, 4, -6, -4)), self.state, 15)
        p.end()


# ------------------------------------------------------------------ big display (HUD)
@dataclass
class HudData:
    timer: TimerState
    insight: Insight | None
    ctx: PanelContext


class HudWindow(QWidget):
    """Big, click-through display of the key numbers in a screen area you pick."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Chess practice display")
        self.data: HudData | None = None
        self.settings = OverlaySettings()

    def set_data(self, data: HudData, settings: OverlaySettings) -> None:
        self.data, self.settings = data, settings
        self.update()

    def lines(self) -> list[tuple[str, str, float]]:
        """(text, colour, size factor) rows below the timer - also used by tests."""
        d = self.data
        if d is None:
            return [("Waiting for the board…", "#8f98a8", 1.0)]
        out: list[tuple[str, str, float]] = []
        ins = d.insight
        if ins is None or ins.best is None:
            out.append((d.ctx.note or "Waiting for analysis…", "#8f98a8", 1.0))
            return out
        win = ins.win_chance_for(d.ctx.my_color)
        out.append((f"{ins.eval_text()}   Win {win:.0f}%", "#ffffff", 1.6))
        out.append((f"Depth {ins.depth}  ·  {ins.nodes / 1e6:.1f}M nodes  ·  {len(ins.moves)} moves",
                    "#b8c0cc", 0.9))
        if ins.recommended is not None:
            r = ins.recommended
            label = "Recommended" if ins.source in ("accuracy", "elo") else ins.source_name
            out.append((f"{label} {r.san}  ({r.quality.value}, −{r.win_loss:.1f}%)",
                        COLORS[RECOMMENDED], 1.15))
            if self.settings.show_explanations:
                from analytics.move_explain import explain
                why = explain(chess.Board(ins.fen), r.line, d.ctx.prev)
                if why.reasons:
                    out.append((f"Why: {why.summary}", "#e7e9ee", 0.85))
        out.append((f"Best {ins.best.san}  {white_pov(ins.best.line, ins.turn)}",
                    COLORS[Quality.BEST], 1.15))
        if d.ctx.accuracy is not None or d.ctx.opp_accuracy is not None:
            you = "—" if d.ctx.accuracy is None else f"{d.ctx.accuracy:.0f}%"
            opp = "—" if d.ctx.opp_accuracy is None else f"{d.ctx.opp_accuracy:.0f}%"
            out.append((f"Accuracy (game)  you {you}  ·  opponent {opp}  ·  target {ins.target_accuracy:.0f}%",
                        "#e7e9ee", 0.9))
        if d.ctx.last_mine is not None:
            j = d.ctx.last_mine
            out.append((f"Your last move {j.san}: {j.quality.value}", COLORS[j.quality], 0.9))
        return out

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(14, 17, 23, 220))
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        pad = max(8.0, min(self.width(), self.height()) * 0.04)
        area = QRectF(self.rect()).adjusted(pad, pad, -pad, -pad)
        rows = self.lines()
        show_timer = self.settings.show_timer and self.data is not None
        units = sum(f for _t, _c, f in rows) * 1.35 + (4.2 if show_timer else 0)
        font_px = max(10.0, min(area.height() / max(units, 1), area.width() / 18))
        y = area.y()
        if show_timer:
            paint_timer(p, QRectF(area.x(), y, area.width(), font_px * 4.0), self.data.timer, font_px)
            y += font_px * 4.2
        for text, color, factor in rows:
            font = QFont("Segoe UI")
            font.setPixelSize(int(font_px * factor))
            font.setBold(factor >= 1.1)
            p.setFont(font)
            p.setPen(QColor(color))
            h = font_px * factor * 1.35
            text = QFontMetrics(font).elidedText(text, Qt.ElideRight, int(area.width()))
            p.drawText(QRectF(area.x(), y, area.width(), h), Qt.AlignLeft | Qt.AlignVCenter, text)
            y += h
        p.end()



# ------------------------------------------------------------------ info panel
@dataclass
class PanelContext:
    """Game state around the analysis that the panel also shows."""
    my_color: chess.Color = chess.WHITE
    note: str = ""
    engine_state: str = ""                 # "searching" | "deepening" | "done" | error text
    accuracy: float | None = None          # your average accuracy this game
    accuracy_moves: int = 0
    my_moves: int = 0                       # your moves seen this game (graded or not)
    opp_accuracy: float | None = None
    last_mine: MoveJudgement | None = None
    last_theirs: MoveJudgement | None = None
    plan: ThinkPlan | None = None          # time budget for your current move
    last_think: str = ""                   # how long your last move took vs its budget
    prev: tuple | None = None              # (board before the last move, last move) for explanations
    mine_why: str = ""                     # why your last move got its grade
    theirs_why: str = ""


MUTED = "#b4bdc9"                          # secondary text: readable, not grey-on-grey
FAINT = "#8f98a8"
CARD = "#1e2731"


def _chip(color: str, text: str) -> str:
    return (f"<span style='background:{color}; color:#101410; font-weight:700;'>"
            f"&nbsp;{html.escape(text)}&nbsp;</span>")


def _quality_color(q: Quality) -> str:
    return COLORS[q]


def _card(body: str, accent: str = "#33404d") -> str:
    """A boxed section with a coloured left edge."""
    return (f"<table width='100%' cellspacing='0' cellpadding='7' style='margin-top:2px'>"
            f"<tr><td width='5' bgcolor='{accent}'></td><td bgcolor='{CARD}'>{body}</td></tr></table>")


def _judgement_html(who: str, j: MoveJudgement | None, why: str, pt: float) -> str:
    if j is None:
        return f"<span style='color:{FAINT}'>{who}: —</span>"
    text = (f"{who}: <b>{html.escape(j.san)}</b> {_chip(_quality_color(j.quality), j.quality.value)}"
            f" <span style='color:{MUTED}'>accuracy {j.accuracy:.0f}%, −{j.win_loss:.1f}% win</span>")
    if why:
        text += f"<br><span style='color:#dfe4ea; font-size:{pt * 0.92:.1f}pt'>{html.escape(why)}</span>"
    elif j.quality not in (Quality.BEST, Quality.BRILLIANT):
        text += f" <span style='color:{MUTED}'>· best was {html.escape(j.best_san)}</span>"
    return text


def _why_html(why, pt: float) -> str:
    if why is None or not why.reasons:
        return ""
    bullets = []
    for reason in why.reasons:                               # the chess term in bold, then the detail
        term, colon, detail = reason.partition(":")
        bullets.append(f"• <b>{html.escape(term)}</b>{html.escape(colon + detail)}" if colon else
                       f"• {html.escape(reason)}")
    items = "<br>".join(bullets)
    return f"<br><span style='color:#e9edf2; font-size:{pt:.1f}pt'>{items}</span>"


def _moves_graded(ctx: "PanelContext") -> str:
    """'whole game, 23 moves' or '20 of 23 moves (grading the rest…)'."""
    total = max(ctx.my_moves, ctx.accuracy_moves)
    if total == ctx.accuracy_moves:
        return f"whole game, {total} move{'s' if total != 1 else ''}"
    return f"{ctx.accuracy_moves} of {total} moves graded (grading the rest…)"


def render_panel_html(insight: Insight | None, settings: OverlaySettings, ctx: PanelContext,
                      max_moves: int = 60) -> str:
    """The whole info panel as rich text (also handy for tests and debugging)."""
    from analytics.move_explain import explain, recommendation_text, standing
    from core.settings import TEXT_SIZES

    pt = TEXT_SIZES.get(settings.text_size, 12.0)
    big, mid, small = pt * 1.9, pt * 1.35, pt * 0.88
    parts: list[str] = []
    mine = "White" if ctx.my_color == chess.WHITE else "Black"
    if insight is None or insight.best is None:
        body = f"<b style='font-size:{mid:.1f}pt'>{html.escape(ctx.note or 'Waiting for a position…')}</b>"
        if ctx.engine_state:
            body += f"<br><span style='color:{MUTED}'>{html.escape(ctx.engine_state)}</span>"
        return _card(body)

    board = chess.Board(insight.fen)
    prev = ctx.prev if ctx.prev and settings.show_explanations else None
    explain_on = settings.show_explanations

    def why(info):
        return explain(board, info.line, prev) if explain_on else None

    yours = insight.turn == ctx.my_color
    to_move = "YOUR MOVE" if yours else "OPPONENT TO MOVE"
    turn_color = COLORS[RECOMMENDED] if yours else "#8f98a8"
    win_me = insight.win_chance_for(ctx.my_color)
    head = f"{_chip(turn_color, to_move)}&nbsp; <span style='color:{MUTED}'>{html.escape(ctx.note)}</span>"
    if settings.show_eval:
        head += (f"<br><span style='font-size:{big:.1f}pt; font-weight:700'>{insight.eval_text()}</span>"
                 f"&nbsp;&nbsp;<span style='font-size:{mid:.1f}pt; font-weight:700'>Win chance {win_me:.0f}%</span>"
                 f"<br><span style='color:{MUTED}'>You ({mine}) are {standing(win_me)}</span>")
    parts.append(_card(head, turn_color))

    rec, best = insight.recommended, insight.best
    if settings.show_recommended and rec is not None:
        body = (f"<span style='color:{COLORS[RECOMMENDED]}; font-weight:700'>"
                f"{html.escape(insight.recommended_title)}</span><br>"
                f"<span style='font-size:{big:.1f}pt; font-weight:700'>{html.escape(rec.san)}</span>&nbsp; "
                f"{_chip(_quality_color(rec.quality), rec.quality.value)}&nbsp; "
                f"<span style='color:{MUTED}'>{white_pov(rec.line, insight.turn)} · −{rec.win_loss:.1f}% win"
                f" · accuracy {rec.accuracy:.0f}%</span>")
        explained = why(rec)
        if explained is not None and explained.comment:
            body += f"<br><i style='color:#ffffff; font-size:{pt:.1f}pt'>{html.escape(explained.comment)}</i>"
        body += _why_html(explained, pt)
        if explain_on:
            body += f"<br><span style='color:{MUTED}; font-size:{small:.1f}pt'>{html.escape(recommendation_text(insight, ctx.my_color))}</span>"
        parts.append(_card(body, COLORS[RECOMMENDED]))
    if settings.show_best_line and (rec is None or best.move != rec.move or not settings.show_recommended):
        explained = why(best)
        body = (f"<span style='color:{COLORS[Quality.BEST]}; font-weight:700'>Engine's best move</span><br>"
                f"<span style='font-size:{mid:.1f}pt; font-weight:700'>{html.escape(best.san)}</span>&nbsp; "
                f"{_chip(_quality_color(best.quality), best.quality.value)}&nbsp; "
                f"<span style='color:{MUTED}'>{white_pov(best.line, insight.turn)}</span>")
        body += _why_html(explained, pt)
        line = explained.line_text if explained and explained.line_text else best.line.pv_san
        body += f"<br><span style='color:{MUTED}; font-size:{small:.1f}pt'>Line: {html.escape(line)}</span>"
        parts.append(_card(body, COLORS[Quality.BEST]))
    elif settings.show_best_line:
        parts.append(_card(f"<span style='color:{MUTED}'>The recommended move is also the engine's best."
                           f" Line: {html.escape(best.line.pv_san)}</span>", COLORS[Quality.BEST]))

    if settings.show_timer and (ctx.plan is not None or ctx.last_think):
        timing = []
        if ctx.plan is not None:
            pl = ctx.plan
            timing.append(
                f"<b style='font-size:{mid:.1f}pt'>Think time: {fmt_seconds(pl.target_ms)}</b>"
                f" <span style='color:{MUTED}'>(range {fmt_seconds(pl.min_ms)}–{fmt_seconds(pl.max_ms)})"
                f" · {html.escape(pl.kind.value)}</span>"
                f"<br>{html.escape(pl.advice)}"
                f"<br><span style='color:{MUTED}; font-size:{small:.1f}pt'>complexity {pl.complexity.score}/100 · "
                f"{pl.closedness:.0%} closed · {html.escape('; '.join(pl.reasons[:3]))}</span>")
        if ctx.last_think:
            timing.append(f"<span style='color:{MUTED}'>{html.escape(ctx.last_think)}</span>")
        parts.append(_card("<br>".join(timing), "#5b6b7c"))

    if settings.show_accuracy or settings.show_last_moves:
        rows = []
        if settings.show_accuracy:
            acc = "—" if ctx.accuracy is None else f"{ctx.accuracy:.1f}%"
            opp = "—" if ctx.opp_accuracy is None else f"{ctx.opp_accuracy:.1f}%"
            rows.append(f"<b style='font-size:{mid:.1f}pt'>Your accuracy (whole game): {acc}</b> <span style='color:{MUTED}'>"
                        f"{_moves_graded(ctx)} · target {insight.target_accuracy:.0f}% · "
                        f"opponent {opp}</span>")
        if settings.show_last_moves:
            rows.append(_judgement_html("Your last move", ctx.last_mine, ctx.mine_why if explain_on else "", pt))
            rows.append(_judgement_html("Opponent's last move", ctx.last_theirs,
                                        ctx.theirs_why if explain_on else "", pt))
        parts.append(_card("<br>".join(rows), "#5b6b7c"))

    if settings.show_depth:
        state = {"searching": "searching…", "deepening": "searching deeper…",
                 "done": "search finished"}.get(ctx.engine_state, ctx.engine_state)
        parts.append(f"<span style='color:{MUTED}'>Depth <b style='color:#ffffff'>{insight.depth}</b>"
                     f" · {insight.nodes / 1e6:.1f}M nodes · {insight.seconds:.1f}s"
                     f" · {len(insight.moves)} moves scored · {html.escape(state)}</span>")

    if settings.show_all_moves:
        rows = []
        for info in insight.moves[:max_moves]:
            color = _quality_color(info.quality)
            star = f" {_chip(COLORS[RECOMMENDED], '★')}" if info.recommended else ""
            explained = why(info)
            note = explained.short if explained else " ".join(info.line.pv_san.split()[:7])
            rows.append(
                f"<tr><td><span style='color:{color}'>●</span> <b>{html.escape(info.san)}</b>{star}</td>"
                f"<td style='color:{color}'>{info.quality.value}</td>"
                f"<td align='right'>{white_pov(info.line, insight.turn)}</td>"
                f"<td align='right' style='color:{MUTED}'>−{info.win_loss:.1f}%</td></tr>"
                f"<tr><td colspan='4' style='color:{MUTED}; font-size:{small:.1f}pt; padding-bottom:3px'>"
                f"{html.escape(note)}</td></tr>")
        more = len(insight.moves) - max_moves
        parts.append(_card(
            f"<b>All moves</b> <span style='color:{MUTED}'>(grade · eval · win% lost"
            f"{' · why' if explain_on else ' · line'})</span>"
            "<table cellspacing='1' width='100%'>" + "".join(rows) + "</table>"
            + (f"<span style='color:{MUTED}'>…and {more} more</span>" if more > 0 else "")))

    if settings.show_legend:
        kinds = [RECOMMENDED, Quality.BEST, Quality.EXCELLENT, Quality.GOOD,
                 Quality.INACCURACY, Quality.MISTAKE, Quality.BLUNDER]
        parts.append(f"<span style='font-size:{small:.1f}pt'>Arrows: "
                     + " ".join(_chip(COLORS[k], LABELS[k] if k != RECOMMENDED else "Recommended")
                                for k in kinds) + "</span>")
    return "".join(parts)


class InfoPanel(QScrollArea):
    """Scrollable rich-text panel; used in the floating overlay and in the app page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)     # wrap to the width instead
        self.label = QLabel()
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.label.setMinimumWidth(1)
        self.label.setTextFormat(Qt.RichText)
        self.label.setWordWrap(True)
        self.label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.set_text_size("large")
        self.setWidget(self.label)
        self.label.setText("Select the board area to begin.")

    def set_text_size(self, size: str) -> None:
        from core.settings import TEXT_SIZES
        pt = TEXT_SIZES.get(size, 12.0)
        self.label.setStyleSheet(f"padding:4px; color:#f1f4f7; font-size:{pt:.0f}pt;"
                                 " font-family:'Segoe UI'")

    def show_insight(self, insight: Insight | None, settings: OverlaySettings, ctx: PanelContext) -> None:
        self.set_text_size(settings.text_size)
        self.label.setText(render_panel_html(insight, settings, ctx))

    def text(self) -> str:
        return self.label.text()


# ------------------------------------------------------------------ "I can see the position"
STATUS_COLORS = {"ok": "#35c759", "warn": "#f2b13a", "bad": "#e05a5a", "idle": "#8f98a8"}


@dataclass
class SeenState:
    """What the scanner currently sees: shown steadily (no flashing) next to the board."""
    level: str = "idle"                    # ok | warn | bad | idle
    headline: str = "Not scanning yet"
    detail: str = ""
    board: chess.Board | None = None       # the position as read from the screen
    last_move: chess.Move | None = None

    @property
    def color(self) -> str:
        return STATUS_COLORS.get(self.level, STATUS_COLORS["idle"])


TAG_H = 26                                 # label strip above/below the board
FRAME_W = 3


class BoardStatusFrame(QWidget):
    """Thin coloured frame drawn just *outside* the board plus a status label, so it
    never covers a square (no need to hide it while scanning = no flashing)."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Chess practice board status")
        self.state = SeenState()
        self.board_rect = QRectF()
        self.tag_on_top = True

    def place(self, board: "QRect", screen: "QRect") -> None:
        from PySide6.QtCore import QRect
        self.tag_on_top = board.y() - TAG_H - FRAME_W >= screen.y()
        top = TAG_H + FRAME_W if self.tag_on_top else FRAME_W
        bottom = FRAME_W if self.tag_on_top else TAG_H + FRAME_W
        self.setGeometry(QRect(board.x() - FRAME_W - 1, board.y() - top - 1,
                               board.width() + 2 * FRAME_W + 2, board.height() + top + bottom + 2))
        self.board_rect = QRectF(FRAME_W + 1, top + 1, board.width(), board.height())
        self.update()

    def set_state(self, state: SeenState) -> None:
        self.state = state
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor(self.state.color)
        r = self.board_rect
        # Frame: four strips around (never over) the board.
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        w = FRAME_W
        p.drawRect(QRectF(r.x() - w, r.y() - w, r.width() + 2 * w, w))
        p.drawRect(QRectF(r.x() - w, r.bottom(), r.width() + 2 * w, w))
        p.drawRect(QRectF(r.x() - w, r.y(), w, r.height()))
        p.drawRect(QRectF(r.right(), r.y(), w, r.height()))
        # Label pill.
        font = QFont("Segoe UI")
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        text = self.state.headline + (f"  ·  {self.state.detail}" if self.state.detail else "")
        text = QFontMetrics(font).elidedText(text, Qt.ElideRight, int(r.width()) - 16)
        tw = QFontMetrics(font).horizontalAdvance(text) + 16
        y = r.y() - w - TAG_H if self.tag_on_top else r.bottom() + w
        pill = QRectF(r.x() - w, y, min(tw, r.width() + 2 * w), TAG_H - 2 if self.tag_on_top else TAG_H)
        p.setBrush(QColor(14, 17, 23, 225))
        p.drawRoundedRect(pill, 5, 5)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(pill.x(), pill.y(), 5, pill.height()), 2, 2)
        p.setPen(QColor("#f1f4f7"))
        p.drawText(pill.adjusted(10, 0, -4, 0), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.end()


class SeenBoardWidget(QWidget):
    """Mini board of the position as the app reads it, with the last move highlighted."""

    def __init__(self, parent=None, size: int = 132):
        super().__init__(parent)
        self.size_px = size
        self.state = SeenState()
        self.orientation = chess.WHITE
        self.sprites: list = []
        self.setMinimumHeight(size + 8)
        self.setMaximumHeight(size + 8)

    def set_sprites(self, sprites) -> None:
        self.sprites = sprites

    def set_state(self, state: SeenState, orientation: chess.Color) -> None:
        self.state, self.orientation = state, orientation
        self.update()

    def board_image(self) -> QImage:
        from ui.screen_debug import render_board_image
        board = self.state.board or chess.Board(None)
        highlights = {}
        if self.state.last_move is not None:
            mark = QColor(246, 230, 90, 170)
            highlights = {self.state.last_move.from_square: mark, self.state.last_move.to_square: mark}
        return render_board_image(board, self.orientation, self.sprites, self.size_px,
                                  QColor(235, 236, 208), QColor(115, 149, 82), highlights)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.size_px
        color = QColor(self.state.color)
        p.setPen(QPen(color, 3))
        p.drawImage(QRectF(4, 4, s, s), self.board_image())
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(3, 3, s + 2, s + 2))
        x = s + 16
        width = self.width() - x - 4
        head = QFont("Segoe UI")
        head.setPixelSize(17)
        head.setBold(True)
        p.setFont(head)
        p.setPen(color)
        p.drawText(QRectF(x, 4, width, 26), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(head).elidedText(self.state.headline, Qt.ElideRight, int(width)))
        body = QFont("Segoe UI")
        body.setPixelSize(14)
        p.setFont(body)
        p.setPen(QColor("#e7e9ee"))
        p.drawText(QRectF(x, 32, width, s - 28), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                   self.state.detail + "\n\nThis is the position the app reads from your screen.")
        p.end()


class MoveOverlay(QWidget):
    """Floating, resizable, always-on-top info window placed next to the board."""
    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Chess practice overlay")
        self.setWindowFlags(self.windowFlags() | Qt.WindowCloseButtonHint)
        self.setMinimumSize(340, 260)
        self.setStyleSheet("QWidget{background:#151b22;color:#f1f4f7} "
                           "QPushButton{background:#2d3946;border:0;padding:7px;border-radius:5px;"
                           "font-size:11pt}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.seen = SeenBoardWidget()
        self.timer_bar = TimerBar()
        self.controls = LiveControls(compact=True)
        self.panel = InfoPanel()
        self.toggle = QPushButton("Hide this panel")
        layout.addWidget(self.seen)
        layout.addWidget(self.timer_bar)
        layout.addWidget(self.controls)
        layout.addWidget(self.panel, 1)
        layout.addWidget(self.toggle)
        layout.addWidget(QSizeGrip(self), 0, Qt.AlignBottom | Qt.AlignRight)
        self.toggle.clicked.connect(self._toggle)
        self.resize(440, 720)

    def set_mate_only(self, on: bool) -> None:
        """Put everything away except the "Mate in N" pop-up."""
        for widget in (self.seen, self.timer_bar, self.panel, self.toggle):
            widget.setVisible(not on)
        self.layout().setAlignment(self.controls, Qt.AlignTop if on else Qt.Alignment())

    def _toggle(self):
        self.hide()
        self.toggled.emit(False)

    def closeEvent(self, event):
        self.toggled.emit(False)
        super().closeEvent(event)

    def show_insight(self, insight, settings, ctx) -> None:
        self.panel.show_insight(insight, settings, ctx)
