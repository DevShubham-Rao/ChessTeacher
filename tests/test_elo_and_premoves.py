"""Suggestions for your rating (Maia), forced mates, and premoves seen on the screen."""
from dataclasses import replace

import chess
import pytest

from analytics.move_explain import recommendation_text
from analytics.position_track import find_premoves, placement, resolve_premoves
from analytics.premove import PREMOVE, PREMOVE_COLOR, MatePlan, advance, mate_plan, plan_arrows
from analytics.screen_insight import build_insight
from analytics.style import get_style, human_limit, pick_human
from core.settings import OverlaySettings, SessionConfig, SettingsStore
from engine.maia import HumanMoves, MaiaJob, MaiaThread, find_maia, net_for
from engine.types import AnalysisResult, Line, position_key
from tests.conftest import wait_until
from tests.test_styles_and_controls import CHOICE, CHOICE_LINES, _result, page  # noqa: F401

M = chess.Move.from_uci
LADDER = chess.Board("7k/8/8/8/8/8/R7/1R4K1 w - - 0 1")          # 1.Rb7 Kg8 2.Ra8#


def mate_result(board, pv, mate, rest=()):
    moves = tuple(M(u) for u in pv.split())
    lines = [Line(1, moves[0], board.san(moves[0]), None, mate, moves, "", 20)]
    lines += [Line(i, M(u), board.san(M(u)), cp, None, (M(u),), "", 20) for i, (u, cp) in enumerate(rest, 2)]
    return AnalysisResult(1, board.fen(), board.turn, tuple(lines), 20, True)


# ------------------------------------------------------------------ your rating
def test_nearest_network_for_a_rating():
    assert [net_for(e) for e in (600, 1149, 1150, 1500, 2600)] == [1100, 1100, 1200, 1500, 1900]


def test_recommends_what_players_of_your_rating_play():
    human = {M("h2h3"): 0.5, M("e1g1"): 0.3, M("f3e5"): 0.1}
    insight = build_insight(CHOICE, _result(CHOICE, CHOICE_LINES), 80, elo=1500, human=human)
    assert insight.recommended.san == "h3" and insight.best.san == "O-O"
    assert insight.recommended_title == "Natural move at 1500 Elo"
    assert "50% of 1500-rated players" in recommendation_text(insight, chess.WHITE)
    waiting = build_insight(CHOICE, _result(CHOICE, CHOICE_LINES), 80, elo=1500)
    assert waiting.recommended is None                                 # no flicker of another move


def test_popular_blunders_are_not_recommended_and_mates_are_not_missed():
    blunder = _result(CHOICE, [("e1g1 e8g8", 30), ("h2h3 a7a6", 10), ("c4f7 e8f7", -500)])
    human = {M("c4f7"): 0.9, M("h2h3"): 0.08, M("e1g1"): 0.02}
    assert build_insight(CHOICE, blunder, 80, elo=1100, human=human).recommended.san == "h3"
    lines = mate_result(LADDER, "b1b7 h8g8 a2a8", 2, [("g1f2", 900)]).lines
    assert pick_human(LADDER, get_style("balanced"), [(lines[0], 0), (lines[1], 0.2)],
                      5.0, {M("g1f2"): 0.9})[0] == 0
    assert human_limit(5) > 5


def test_style_chooses_only_between_moves_people_really_play():
    result = _result(CHOICE, CHOICE_LINES)
    both = {M("e1g1"): 0.4, M("f3e5"): 0.3}
    assert build_insight(CHOICE, result, 80, "greedy_attacker", elo=1500, human=both).recommended.san == "Nxe5"
    rare = {M("e1g1"): 0.9, M("f3e5"): 0.01}
    assert build_insight(CHOICE, result, 80, "greedy_attacker", elo=1500, human=rare).recommended.san == "O-O"


# ------------------------------------------------------------------ mate plans
def always_mates(board, moves, mine):
    """Independent proof: play every reply to the end."""
    if mine:
        board = board.copy(stack=False)
        board.push(moves[0])
        moves = moves[1:]
    if board.is_checkmate():
        return True
    replies = list(board.legal_moves)
    if not moves or not replies:
        return False
    for reply in replies:
        after = board.copy(stack=False)
        after.push(reply)
        if not after.is_legal(moves[0]) or not always_mates(after, moves, True):
            return False
    return True


def test_rook_ladder_premove_is_proven_from_both_turns():
    lines = mate_result(LADDER, "b1b7 h8g8 a2a8", 2).lines
    plan = mate_plan(LADDER, lines, chess.WHITE)
    assert (plan.mate_in, plan.sans, plan.your_turn) == (2, ("Rb7", "Ra8#"), True)
    assert always_mates(LADDER, plan.moves, True)
    assert [(a.label, a.color, a.kind) for a in plan_arrows(plan)] == [
        ("1", PREMOVE_COLOR, PREMOVE), ("2", PREMOVE_COLOR, PREMOVE)]
    assert mate_plan(LADDER, lines, chess.BLACK) is None               # their mate is not your plan
    after = advance(plan, LADDER, M("b1b7"), chess.WHITE)
    assert after == MatePlan((M("a2a8"),), ("Ra8#",), False)
    board = LADDER.copy()
    board.push_uci("b1b7")
    final = advance(after, board, M("h8g8"), chess.WHITE)
    assert final.play == M("a2a8") and not final.premoves
    assert advance(plan, LADDER, M("g1f2"), chess.WHITE) is None


def test_mate_that_needs_the_right_reply_is_not_offered():
    board = chess.Board("r1b1kb1r/pppp1ppp/5q2/4n3/3KP3/2N3PN/PPP4P/R1BQ1B1R b kq - 0 1")
    lines = mate_result(board, "f8c5 d4c5 f6b6 c5d5 b6d6", 3).lines
    assert mate_plan(board, lines, chess.BLACK) is None
    assert mate_plan(board, lines, chess.BLACK, [0]) is None           # a stopped search just gives up


def test_certain_mate_is_found_even_if_it_is_not_the_best_mate():
    """The engine mates in 2 more moves here but must see the reply; a mate in 3 can be premoved."""
    board = chess.Board("8/8/3k4/8/4Q3/8/8/K5Q1 b - - 1 1")
    lines = [Line(i, m, board.san(m), None, -2, (m,), "", 20) for i, m in enumerate(board.legal_moves, 1)]
    plan = mate_plan(board, tuple(lines), chess.WHITE)
    assert plan is not None and plan.mate_in == 3 and always_mates(board, plan.moves, False)
    escapes = [*lines, Line(9, lines[0].move, "x", 0, None, (lines[0].move,), "", 20)]
    assert mate_plan(board, tuple(escapes), chess.WHITE) is None        # one line isn't mate: nothing is certain


def test_mate_is_named_when_some_replies_end_it_early():
    """Used to crash: the example game for the move names picked a reply that is mated too soon."""
    board = chess.Board("8/8/8/2K2q2/8/3q4/2P2k2/8 w - - 0 1")
    lines = tuple(Line(i, m, board.san(m), None, -2, (m,), "", 20) for i, m in enumerate(board.legal_moves, 1))
    plan = mate_plan(board, lines, chess.BLACK)
    assert plan is not None and always_mates(board, plan.moves, False)
    assert len(plan.sans) == len(plan.moves) and plan.sans[-1].endswith("#")


# ------------------------------------------------------------------ reading premoves
def test_premoves_are_found_cancelled_and_resolved():
    board = LADDER.copy()
    board.push_uci("b1b7")
    pre = [M("a2a8")]
    shown = placement(board, pre)
    assert find_premoves(board, shown, chess.WHITE) == pre
    board.push_uci("h8g8")
    board.push_uci("a2a8")
    before = LADDER.copy()
    before.push_uci("b1b7")
    assert resolve_premoves(before, pre, board.board_fen()) == ([M("h8g8"), M("a2a8")], [])
    assert find_premoves(before, chess.Board("7k/8/8/8/8/8/8/6K1 w - - 0 1").board_fen(), chess.WHITE) is None


@pytest.mark.parametrize("fen, moves", [
    ("r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R b KQkq - 0 1", ["e1g1"]),           # castling
    ("4k3/8/8/3p4/4P3/8/8/4K3 b - - 0 1", ["e4d5"]),                            # capture
    ("4k3/P7/8/8/8/8/8/4K3 b - - 0 1", ["a7a8q"]),                              # promotion
    ("4k3/8/8/8/8/2N5/4P3/4K3 b - - 0 1", ["c3d5", "e2e4"]),                    # two at once
])
def test_all_kinds_of_premoves(fen, moves):
    board = chess.Board(fen)
    moves = [M(u) for u in moves]
    found = find_premoves(board, placement(board, moves), chess.WHITE)
    assert placement(board, found) == placement(board, moves) and len(found) == len(moves)


def test_opponent_moves_are_never_taken_for_premoves():
    """Any real reply, with or without your answer, must not look like a premove."""
    board = CHOICE.copy()
    board.push_san("O-O")
    for reply in list(board.legal_moves):
        board.push(reply)
        assert find_premoves(board_before(board), board.board_fen(), chess.WHITE) is None
        for answer in list(board.legal_moves):
            board.push(answer)
            assert find_premoves(board_before(board, 2), board.board_fen(), chess.WHITE) is None
            board.pop()
        board.pop()


def board_before(board, plies=1):
    out = board.copy()
    for _ in range(plies):
        out.pop()
    return out


# ------------------------------------------------------------------ the page
def scan(p, board, premoves=()):
    p.shown_board = chess.Board(None)
    p.shown_board.set_board_fen(placement(board, premoves))
    p._scan()


def ladder_page(page):
    p = page(LADDER)
    p.insight = p._build_insight(p.board, mate_result(p.board, "b1b7 h8g8 a2a8", 2, [("g1f2", 900)]))
    assert wait_until(lambda: p.mate is not None, timeout=5)           # found on its own thread
    p._update_arrows()
    return p


def test_mate_popup_hides_the_rest_and_arrows_stay_until_clicked_again(page):  # noqa: F811
    p = ladder_page(page)
    panel, controls = p.overlay, p.overlay.controls
    rest = (panel.seen, panel.timer_bar, panel.panel, panel.toggle, controls.rest)
    assert not controls.mate_btn.isHidden() and "Mate in 2" in controls.mate_btn.text()
    assert not any(a.kind == PREMOVE for a in p.arrows) and not any(w.isHidden() for w in rest)
    controls.mate_btn.click()
    both = [("b1b7", PREMOVE_COLOR), ("a2a8", PREMOVE_COLOR)]
    shown = lambda: [(a.move.uci(), a.color) for a in p.arrows]        # noqa: E731
    assert shown() == both and all(w.isHidden() for w in rest)
    assert "Ra8#" in controls.mate_text.text()

    real = LADDER.copy()
    real.push_uci("b1b7")
    scan(p, real)
    assert p.board.fen() == real.fen() and "Mate in 1" in controls.mate_btn.text() and shown() == both
    for _ in range(3):                                                # premove waits: the real board stays
        scan(p, real, [M("a2a8")])
        assert p.board.fen() == real.fen() and p.premoves == [M("a2a8")] and shown() == both
    assert p.seen.headline == "✓ Premove seen" and "Premove 1 of 1 set" in controls.mate_text.text()
    scan(p, real)                                                     # taken back
    assert p.premoves == [] and p.board.fen() == real.fen() and shown() == both
    scan(p, real, [M("a2a8")])
    real.push_uci("h8g8")
    real.push_uci("a2a8")
    scan(p, real)                                                     # reply and premove in one go
    assert p.board.fen() == real.fen() and p.board.is_checkmate() and p.premoves == []
    assert "Checkmate" in controls.mate_btn.text() and shown() == both
    controls.mate_btn.click()                                         # back to normal
    assert controls.mate_btn.isHidden() and not any(w.isHidden() for w in rest)
    assert not any(a.kind == PREMOVE for a in p.arrows)


def test_mate_is_searched_again_when_the_engine_finds_it_is_shorter(page):  # noqa: F811
    p = page(LADDER)
    p._drop_engine()                                                  # only the results given here
    p._drop_mate()
    first = replace(mate_result(LADDER, "b1b7 h8g8 a2a8", 8), final=False)      # "mate in 8" at low depth
    p._refresh_mate(p.board, first)
    assert wait_until(lambda: p._mate_key == position_key(p.board), timeout=5) and p.mate is None
    p._refresh_mate(p.board, mate_result(LADDER, "b1b7 h8g8 a2a8", 2))
    assert wait_until(lambda: p.mate is not None, timeout=5)


def test_arrows_survive_a_misread_board(page):  # noqa: F811
    p = ladder_page(page)
    p.overlay.controls.mate_btn.click()
    wrong = chess.Board("7k/8/8/8/8/5P2/R7/1R4K1 w - - 0 1")
    scan(p, wrong)
    scan(p, wrong)                                                    # settled: the page follows it
    assert p.board.board_fen() == wrong.board_fen()
    p._refresh_mate(p.board, mate_result(wrong, "g1f2", None))
    assert p.mate is None and len(p.mate_arrows) == 2
    assert "Checkmate" not in p.overlay.controls.mate_btn.text() and not p.overlay.controls.mate_btn.isHidden()
    p.overlay.controls.mate_btn.click()
    assert p.mate_arrows is None


def test_leaving_the_plan_switches_the_arrows_off(page):  # noqa: F811
    p = ladder_page(page)
    p.overlay.controls.mate_btn.click()
    real = LADDER.copy()
    real.push_uci("g1f2")
    scan(p, real)
    assert p.mate is None and p.mate_arrows is None and p.overlay.controls.mate_btn.isHidden()


def test_cancelled_by_the_opponent_then_followed_normally(page):  # noqa: F811
    board = chess.Board("4k3/8/8/8/1b6/2N5/8/4K3 w - - 0 1")
    p = page(board)
    board.push_uci("e1e2")
    scan(p, board)
    scan(p, board, [M("c3d5")])
    assert p.premoves == [M("c3d5")]
    board.push_uci("b4c3")                                            # takes the knight that wanted to move
    scan(p, board)
    assert p.board.fen() == board.fen() and p.premoves == []


def test_move_and_premove_in_the_same_scan(page):  # noqa: F811
    p = ladder_page(page)
    real = LADDER.copy()
    real.push_uci("b1b7")
    scan(p, real, [M("a2a8")])
    assert p.board.fen() == real.fen() and p.premoves == [M("a2a8")] and p.mate.mate_in == 1


def test_any_move_and_premove_in_the_same_scan(page):  # noqa: F811
    board = chess.Board()
    p = page(board)
    board.push_san("e4")
    scan(p, board, [M("g1f3")])
    scan(p, board, [M("g1f3")])                                       # accepted once it has settled
    assert p.board.turn == chess.BLACK and len(p.board.move_stack) == 1 and len(p.premoves) == 1
    board.push_san("e5")
    board.push_san("Nf3")
    scan(p, board)
    assert p.board.board_fen() == board.board_fen() and p.board.turn == chess.BLACK and p.premoves == []


@pytest.mark.parametrize("premoves", [
    ["g1f3", "b1c3", "a2a3"],            # entered one by one, not in square order
    ["g1f3", "f3g5", "g5f7"],            # the same piece again and again
])
def test_premoves_added_one_by_one_keep_their_order(page, premoves):  # noqa: F811
    board = chess.Board()
    p = page(board)
    board.push_san("e4")
    scan(p, board)
    queue = [M(u) for u in premoves]
    for n in range(1, 4):
        scan(p, board, queue[:n])
        assert p.premoves == queue[:n] and p.board.fen() == board.fen()
    for reply in ("a7a6", "a6a5"):                                    # one premove runs, the rest wait
        board.push_uci(reply)
        board.push(queue.pop(0))
        scan(p, board, queue)
        assert p.board.move_stack == board.move_stack and p.premoves == queue


def test_switching_sides_asks_maia_again(page):  # noqa: F811
    p = page(CHOICE)
    asked = []
    p._ask_maia = lambda board: asked.append(board.fen())
    p._scan()
    assert asked                                                      # also while a search is running


def test_maia_answer_never_brings_back_the_previous_position(page):  # noqa: F811
    p = page(CHOICE)
    p.insight = p._build_insight(p.board, _result(CHOICE, CHOICE_LINES))
    p.board.push_san("O-O")
    p.insight = None
    p._on_human_moves(HumanMoves(position_key(p.board), 1500, {M("e8g8"): 1.0}))
    assert p.insight is None


def test_rating_without_an_answer_falls_back_to_the_accuracy_target():
    insight = build_insight(CHOICE, _result(CHOICE, CHOICE_LINES), 80, elo=1500, human={})
    assert insight.recommended is not None and insight.source == "accuracy" and insight.elo == 0


def test_elo_picker_is_saved(page, tmp_path):  # noqa: F811
    p = page(CHOICE)
    got = []
    p.settings_changed.connect(lambda overlay, elo: got.append((overlay, elo)))
    combo = p.overlay.controls.combos["target_elo"]
    combo.setCurrentIndex(combo.findData(1200))
    combo.activated.emit(combo.currentIndex())
    assert p.target_elo == 1200 and got[-1][1] == 1200
    assert p.controls.combos["target_elo"].currentData() == 1200
    store = SettingsStore(tmp_path / "s.json")
    store.save(SessionConfig(target_elo=1200, overlay=OverlaySettings()))
    assert store.load().target_elo == 1200


def test_real_maia_gives_different_ratings_different_answers(qapp, monkeypatch):
    monkeypatch.delenv("MAIA_DIR")
    folder = find_maia()
    if folder is None:
        pytest.skip("Maia not installed")
    board = chess.Board()
    for san in "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6".split():
        board.push_san(san)
    thread, got = MaiaThread(str(folder / "lc0.exe"), folder), []
    thread.human_moves.connect(got.append)
    thread.start()
    try:
        for n, net in enumerate((1100, 1900), 1):
            thread.submit(MaiaJob(board.copy(), net))
            assert wait_until(lambda n=n: len(got) == n, timeout=20)
    finally:
        thread.shutdown()
    low, high = got
    assert low.share != high.share and M("e1g1") in low.share             # castling as the king's move
    assert all(0.9 < sum(g.share.values()) < 1.1 for g in got)
