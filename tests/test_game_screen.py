import chess
import pytest

from core.positions import parse_pgn
from core.session import SessionLaunch
from core.settings import SessionConfig


@pytest.fixture
def screen(qapp):
    from ui.game_screen import GameScreen

    s = GameScreen()
    s.resize(1100, 720)
    s.show()
    yield s
    s.close()


def launch(color=chess.WHITE, board=None, elo=1400):
    return SessionLaunch(SessionConfig(bot_elo=elo), color, board or chess.Board())


def play(screen, *ucis):
    for uci in ucis:
        screen.board.move_requested.emit(chess.Move.from_uci(uci))


def test_moves_flow_into_state_and_move_list(screen):
    screen.begin(launch())
    played = []
    screen.move_played.connect(played.append)
    play(screen, "e2e4", "e7e5")
    assert screen.state.ply_count == 2
    assert [r.san for r in played] == ["e4", "e5"]
    assert screen.move_list.item(0, 1).text() == "e4"
    assert screen.move_list.item(0, 2).text() == "e5"
    assert screen.status.text() == "White to move"


def test_review_mode_is_read_only(screen):
    screen.begin(launch())
    play(screen, "e2e4", "e7e5", "g1f3")
    screen.go_to(1)
    assert not screen.is_live
    assert screen.board._interactive == set()
    assert screen.board.board().fen() == screen.state.board_at(1).fen()
    play(screen, "b8c6")                 # ignored while reviewing
    assert screen.state.ply_count == 3
    screen.go_live()
    assert screen.is_live and screen.board._interactive


def test_takeback_and_buttons(screen):
    screen.begin(launch())
    assert not screen.takeback_btn.isEnabled()
    play(screen, "d2d4")
    assert screen.takeback_btn.isEnabled()
    screen.takeback()
    assert screen.state.ply_count == 0


def test_black_player_gets_flipped_board_and_headers(screen):
    screen.begin(launch(color=chess.BLACK, elo=1800))
    assert screen.board.is_flipped()
    headers = screen.pgn_headers()
    assert headers["White"] == "Stockfish bot (1800)" and headers["WhiteElo"] == "1800"
    assert screen.bottom_bar.name.text().endswith("You")


def test_pgn_prefix_shown_and_protected(screen):
    screen.begin(launch(board=parse_pgn("1. e4 e5 2. Ke2 Ke7 *")))
    assert screen.move_list.rowCount() == 2
    assert not screen.takeback_btn.isEnabled()
    assert screen.state.prefix_plies == 4


def test_game_over_disables_board(screen):
    screen.begin(launch())
    play(screen, "f2f3", "e7e5", "g2g4", "d8h4")
    assert "checkmate" in screen.status.text()
    assert screen.board._interactive == set()
    assert not screen.resign_btn.isEnabled()
