"""End-to-end: GameScreen + SessionController + fake engine processes."""
import chess
import pytest

from conftest import wait_until
from core.session import SessionLaunch
from core.settings import EngineSettings, SessionConfig


@pytest.fixture
def make_session(qapp, fake_engine):
    from ui.game_screen import GameScreen
    from ui.session_controller import SessionController

    created = []

    def factory(color=chess.WHITE, elo=1500, coaching=True, board=None):
        cfg = SessionConfig(bot_elo=elo, coaching_enabled=coaching,
                            engine=EngineSettings(multipv=4, analysis_depth=3,
                                                  analysis_time_ms=1000))
        screen = GameScreen()
        screen.resize(1100, 720)
        screen.show()
        launch = SessionLaunch(cfg, color, board or chess.Board())
        screen.begin(launch)
        SessionController.MIN_BOT_DELAY = 0.05
        ctrl = SessionController(launch, screen, command=fake_engine, bot_seed=1)
        created.append((screen, ctrl))
        return screen, ctrl

    yield factory
    for screen, ctrl in created:
        ctrl.shutdown()
        screen.close()


def test_bot_replies_to_player_move(make_session):
    screen, ctrl = make_session()
    assert screen.interactive_colors() == {chess.WHITE}
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: screen.state.ply_count == 2)
    assert screen.state.records[1].color == chess.BLACK
    assert wait_until(lambda: "Your move" in screen.engine_status.text())


def test_bot_moves_first_when_player_is_black(make_session):
    screen, _ = make_session(color=chess.BLACK)
    assert wait_until(lambda: screen.state.ply_count == 1)
    assert screen.state.records[0].color == chess.WHITE


def test_player_cannot_move_bot_pieces(make_session):
    screen, _ = make_session()
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: screen.state.ply_count == 2)
    assert chess.BLACK not in screen.board._interactive


def test_takeback_undoes_move_pair(make_session):
    screen, ctrl = make_session()
    screen.board.move_requested.emit(chess.Move.from_uci("d2d4"))
    assert wait_until(lambda: screen.state.ply_count == 2)
    screen.takeback()
    assert screen.state.ply_count == 0
    assert not ctrl.bot_thinking


def test_analysis_is_cached_and_shown(make_session):
    screen, ctrl = make_session()
    assert wait_until(lambda: ctrl.lookup(chess.Board()) is not None)
    assert screen.eval_bar.isVisible()
    assert "depth" in screen.analysis_label.text()


def test_coaching_off_hides_display_but_still_analyses(make_session):
    screen, ctrl = make_session(coaching=False)
    assert not screen.eval_bar.isVisible()
    assert wait_until(lambda: ctrl.lookup(chess.Board()) is not None)


def test_bot_move_lands_while_reviewing(make_session):
    screen, _ = make_session()
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    screen.go_to(0)                       # review while the bot thinks
    assert wait_until(lambda: screen.state.ply_count == 2)
    assert not screen.is_live             # view stays where the user put it


def test_player_moves_get_judged_and_shown(make_session):
    screen, ctrl = make_session()
    assert wait_until(lambda: ctrl.lookup(chess.Board()) is not None)
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: 1 in ctrl.judgements and screen.coach.verdict.isVisible())
    assert "Your last move <b>e4</b>" in screen.coach.verdict.text()
    assert wait_until(lambda: 2 in ctrl.judgements)          # bot's move graded too (backfill)


def test_candidates_shown_on_player_turn_only(make_session):
    screen, ctrl = make_session(color=chess.BLACK)
    assert wait_until(lambda: screen.state.ply_count == 1)   # bot (White) moved
    assert wait_until(lambda: len(screen.coach.rows) >= 1)
    assert screen.coach.rows[0].candidate.tier.value == "Best"


def test_takeback_drops_stale_judgements(make_session):
    screen, ctrl = make_session()
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: 2 in ctrl.judgements)
    screen.takeback()
    assert not ctrl.judgements


def test_player_moves_get_pacing_verdicts(make_session):
    screen, ctrl = make_session()
    assert wait_until(lambda: ctrl.lookup(chess.Board()) is not None)
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: 1 in ctrl.pacing)
    verdict = ctrl.pacing[1]
    assert verdict.kind in {"well paced", "impulsive", "overthought"}
    assert wait_until(lambda: screen.pacing.verdict.isVisible())
    assert 2 not in ctrl.pacing                  # bot moves aren't pacing-judged


def test_bot_clock_is_charged(make_session):
    screen, ctrl = make_session()
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: screen.state.ply_count == 2)
    assert 2 in screen.timings and screen.timings[2].think_ms > 0


def test_missing_engine_falls_back_to_free_play(qapp, tmp_path):
    from ui.game_screen import GameScreen
    from ui.session_controller import SessionController

    screen = GameScreen()
    launch = SessionLaunch(SessionConfig(), chess.WHITE, chess.Board())
    screen.begin(launch)
    ctrl = SessionController(launch, screen, command=str(tmp_path / "nope.exe"))
    assert screen.bot_color is None
    assert screen.interactive_colors() == {chess.WHITE, chess.BLACK}
    assert "not found" in screen.engine_status.text()
    ctrl.shutdown()
