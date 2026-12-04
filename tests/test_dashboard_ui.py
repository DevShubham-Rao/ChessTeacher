"""Stage 7 UI: live dashboard, report dialog, history dialog, controller wiring."""
import chess
import pytest

from conftest import wait_until
from core.history import HistoryStore
from core.session import SessionLaunch
from core.settings import EngineSettings, SessionConfig
from test_report import _game, _judge
from analytics.classify import Quality
from analytics.report import build_report
from core.game import GameResult


def _report(result=None):
    state = _game()
    mine = [r for r in state.records if r.color == chess.WHITE]
    judgements = {r.ply: _judge(r, Quality.BEST if i % 3 else Quality.MISTAKE,
                                95 if i % 3 else 60, 0 if i % 3 else 15, 0 if i % 3 else 150)
                  for i, r in enumerate(mine)}
    return build_report(state.records, 0, chess.WHITE, judgements, {}, {}, 80, 1500, 1400, result)


def test_dashboard_panel_shows_report(qapp):
    from ui.dashboard_panel import DashboardPanel

    panel = DashboardPanel()
    panel.set_report(None)
    assert panel.accuracy.text() == "—" and not panel.report_btn.isEnabled()
    report = _report()
    panel.set_report(report)
    assert panel.accuracy.text() == f"{report.accuracy:.1f}%"
    assert panel.graded.text() == "8/8" and panel.elo.text().startswith("≈")
    assert "confidence" in panel.elo_note.text()
    assert panel.phase_cells[report.phases[0].phase][1].text() != ""
    assert panel.report_btn.isEnabled()


def test_report_dialog_renders_and_exports(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from ui.dialogs.report_dialog import ReportDialog

    dialog = ReportDialog("subtitle", lambda: "1. e4 *")
    dialog.set_report(_report(GameResult("1-0", chess.WHITE, "checkmate")), {"id": "x"})
    assert dialog.title.text().startswith("Win")
    assert dialog.table.item(0, 0).text() == "Opening"
    assert "best was" in dialog.moments.text()
    target = tmp_path / "r.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    dialog._export()
    import json
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["id"] == "x" and data["outcome"] == "Win" and data["takeaways"]


def test_history_dialog_lists_entries(qapp, tmp_path):
    from ui.dialogs.history_dialog import HistoryDialog

    store = HistoryStore(tmp_path / "h.jsonl")
    store.save({"id": "a", "date": "2026-11-20T10:00:00", "outcome": "Win", "accuracy": 81.2,
                "player_color": "white", "bot_elo": 1400})
    dialog = HistoryDialog(store)
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 1).text() == "Win"
    assert "1 games" in dialog.summary.text()


@pytest.fixture
def session(qapp, fake_engine, tmp_path):
    from ui.game_screen import GameScreen
    from ui.session_controller import SessionController

    cfg = SessionConfig(bot_elo=1500, engine=EngineSettings(multipv=4, analysis_depth=3,
                                                            analysis_time_ms=1000))
    screen = GameScreen()
    screen.resize(1100, 720)
    screen.show()
    launch = SessionLaunch(cfg, chess.WHITE, chess.Board())
    screen.begin(launch)
    SessionController.MIN_BOT_DELAY = 0.05
    store = HistoryStore(tmp_path / "history.jsonl")
    ctrl = SessionController(launch, screen, command=fake_engine, bot_seed=1, history=store)
    yield screen, ctrl, store
    ctrl.shutdown()
    screen.close()


def test_controller_publishes_report_and_saves_finished_game(session, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    screen, ctrl, store = session
    finished = []
    ctrl.game_finished.connect(finished.append)
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: screen.state.ply_count == 2 and 1 in ctrl.judgements)
    assert wait_until(lambda: screen.dashboard.graded.text().startswith("1/"))
    assert store.load() == []                      # in progress: nothing saved yet

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    screen._resign()
    assert finished and finished[0].outcome_text() == "Loss"
    entries = store.load()
    assert len(entries) == 1 and entries[0]["outcome"] == "Loss"
    assert entries[0]["result_reason"] == "resignation" and "1. e4" in entries[0]["pgn"]


def test_loading_new_position_starts_new_game_record(session):
    from core.game import GameState

    screen, ctrl, _ = session
    screen.board.move_requested.emit(chess.Move.from_uci("e2e4"))
    assert wait_until(lambda: 1 in ctrl.judgements)
    first_id = ctrl.game_id
    screen._start_game(GameState(chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")))
    assert ctrl.game_id != first_id and ctrl.judgements == {}
    assert ctrl.report().moves == 0
