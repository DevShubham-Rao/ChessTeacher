from core.paths import find_stockfish


def test_explicit_path_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    exe = tmp_path / "stockfish.exe"
    exe.write_bytes(b"")
    assert find_stockfish(exe) == exe.resolve()


def test_env_var_used(tmp_path, monkeypatch):
    exe = tmp_path / "sf.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("STOCKFISH_PATH", str(exe))
    assert find_stockfish() == exe.resolve()


def test_missing_explicit_path_falls_through(tmp_path, monkeypatch):
    exe = tmp_path / "sf.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("STOCKFISH_PATH", str(exe))
    assert find_stockfish(tmp_path / "nope.exe") == exe.resolve()
