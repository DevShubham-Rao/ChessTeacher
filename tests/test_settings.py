import json
import random

import chess

from core.settings import (
    ELO_MAX,
    ELO_MIN,
    PlayerColor,
    SessionConfig,
    SettingsStore,
    StartMode,
    TimeControl,
    elo_band,
)


def test_round_trip_preserves_values():
    cfg = SessionConfig(
        bot_elo=1800, target_elo=1650, target_accuracy=88,
        player_color=PlayerColor.BLACK, coaching_enabled=False,
        time_control=TimeControl(3, 2), start_mode=StartMode.FEN,
        start_fen="8/8/8/4k3/8/8/4P3/4K3 w - - 0 1",
    )
    assert SessionConfig.from_dict(json.loads(json.dumps(cfg.to_dict()))) == cfg.validated()


def test_out_of_range_values_are_clamped():
    cfg = SessionConfig(bot_elo=99999, target_elo=-5, target_accuracy=150).validated()
    assert cfg.bot_elo == ELO_MAX
    assert cfg.target_elo == ELO_MIN
    assert cfg.target_accuracy == 99


def test_from_dict_tolerates_junk():
    cfg = SessionConfig.from_dict({
        "bot_elo": "not a number", "player_color": "purple", "start_mode": 7,
        "engine": {"threads": "x", "bogus_key": 1}, "unknown": True,
    })
    assert cfg.bot_elo == 1200
    assert cfg.player_color is PlayerColor.WHITE
    assert cfg.start_mode is StartMode.STANDARD
    assert cfg.engine.threads == 2


def test_resolve_color():
    assert SessionConfig(player_color=PlayerColor.WHITE).resolve_color() == chess.WHITE
    assert SessionConfig(player_color=PlayerColor.BLACK).resolve_color() == chess.BLACK
    rng = random.Random(1)
    picks = {SessionConfig(player_color=PlayerColor.RANDOM).resolve_color(rng) for _ in range(20)}
    assert picks == {chess.WHITE, chess.BLACK}


def test_skill_fallback_flag():
    assert SessionConfig(bot_elo=800).bot_uses_skill_fallback
    assert not SessionConfig(bot_elo=1500).bot_uses_skill_fallback


def test_store_save_load_and_corrupt_file(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    assert store.load() == SessionConfig()  # missing file -> defaults
    cfg = SessionConfig(bot_elo=2000, target_accuracy=91)
    store.save(cfg)
    assert store.load() == cfg.validated()
    store.path.write_text("{not json", encoding="utf-8")
    assert store.load() == SessionConfig()


def test_time_control_label():
    assert TimeControl(10, 5).label() == "10+5"
    assert TimeControl(0.5, 0).label() == "0.5+0"
    assert TimeControl(0, 0, untimed=True).label() == "Untimed"


def test_elo_band():
    assert elo_band(600) == "Beginner"
    assert elo_band(1500) == "Club player"
    assert elo_band(2600) == "Titled-player level"


def test_replace_with_retry_survives_brief_lock(tmp_path, monkeypatch):
    import os

    from core import fileio

    src, dst = tmp_path / "a.tmp", tmp_path / "a.json"
    src.write_text("x")
    real, calls = os.replace, []

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("locked by scanner")
        real(a, b)

    monkeypatch.setattr(fileio.os, "replace", flaky)
    monkeypatch.setattr(fileio.time, "sleep", lambda s: None)
    fileio.replace_with_retry(src, dst)
    assert dst.read_text() == "x" and len(calls) == 3
