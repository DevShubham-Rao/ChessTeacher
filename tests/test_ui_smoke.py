"""Headless smoke tests for the Stage 2 UI."""
from core.settings import EngineSettings, PlayerColor, SessionConfig, StartMode, TimeControl


def _fake_engine(tmp_path):
    exe = tmp_path / "stockfish.exe"
    exe.write_bytes(b"")
    return str(exe)


def test_setup_screen_round_trips_config(qapp, tmp_path):
    from ui.setup_screen import SetupScreen

    cfg = SessionConfig(
        bot_elo=1725, target_elo=1900, target_accuracy=86,
        player_color=PlayerColor.RANDOM, pacing_cues_enabled=False,
        time_control=TimeControl(3, 2), start_mode=StartMode.PGN,
        start_pgn="1. e4 e5 2. Ke2 *",
        engine=EngineSettings(stockfish_path=_fake_engine(tmp_path), threads=1, multipv=8),
    ).validated()
    screen = SetupScreen(cfg)
    assert screen.config() == cfg
    assert screen.tc_combo.currentText() == "Blitz 3+2"


def test_custom_time_control_switches_combo(qapp):
    from ui.setup_screen import SetupScreen

    screen = SetupScreen(SessionConfig())
    screen.tc_inc.setValue(7)
    assert screen.tc_combo.currentText() == "Custom"
    assert screen.config().time_control.increment_seconds == 7


def test_invalid_fen_shows_error(qapp):
    from ui.setup_screen import SetupScreen

    screen = SetupScreen(SessionConfig(start_mode=StartMode.FEN, start_fen="garbage"))
    assert not screen._validate_position()
    assert screen.position_status.objectName() == "statusError"


def test_start_flow_switches_to_game_screen(qapp, tmp_path):
    from core.settings import SettingsStore
    from ui.main_window import MainWindow

    store = SettingsStore(tmp_path / "settings.json")
    store.save(SessionConfig(engine=EngineSettings(stockfish_path=_fake_engine(tmp_path))))
    window = MainWindow(store)
    window.setup_screen.start_btn.click()
    assert window.stack.currentWidget() is window.game_screen
    assert window.game_screen.launch is not None
    assert store.path.exists()
    window.close()
