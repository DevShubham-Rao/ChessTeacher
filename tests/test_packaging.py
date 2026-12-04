"""Stage 8: the bundle layout the frozen app relies on."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_spec_bundles_assets_and_compiles():
    spec = (ROOT / "packaging" / "ChessTrainingStudio.spec").read_text(encoding="utf-8")
    compile(spec, "spec", "exec")
    assert '"assets"' in spec and "console=False" in spec


def test_frozen_paths_resolve_inside_bundle(monkeypatch, tmp_path):
    from core import paths

    engine = tmp_path / "assets" / "engine" / "stockfish.exe"
    engine.parent.mkdir(parents=True)
    engine.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    assert paths.app_root() == tmp_path
    assert paths.find_stockfish() == engine.resolve()


def test_setup_redetects_stale_engine_path(qapp, monkeypatch, tmp_path):
    from core.settings import EngineSettings, SessionConfig
    from ui import setup_screen

    real = tmp_path / "stockfish.exe"
    real.write_bytes(b"")
    monkeypatch.setattr(setup_screen, "find_stockfish", lambda: real)
    stale = SessionConfig(engine=EngineSettings(stockfish_path=str(tmp_path / "_MEI123" / "x.exe")))
    screen = setup_screen.SetupScreen(stale)
    assert screen.engine_path.text() == str(real)
