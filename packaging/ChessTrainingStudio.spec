# PyInstaller spec — single-file windowed .exe with Stockfish bundled.
# Build with:  .\build.ps1        (or: pyinstaller packaging\ChessTrainingStudio.spec)
from pathlib import Path

ROOT = Path(SPECPATH).parent
ENGINE = ROOT / "assets" / "engine" / "stockfish.exe"
if not ENGINE.is_file():
    raise SystemExit(f"Missing {ENGINE} - download Stockfish first (see assets/engine/README.md)")

icon = ROOT / "assets" / "app.ico"            # rendered by build.ps1, also used as window icon

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "assets"), "assets"),            # stockfish.exe + GPL licence + pieces,
        *[(str(ROOT / f"Chess_{p}{c}t60.png"), ".") for p in "kqrbnp" for c in "ld"]
    ],
    hiddenimports=[],
    excludes=["tkinter", "unittest", "pytest", "PyInstaller",
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork",
              "PySide6.QtWebEngineCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ChessTrainingStudio",
    console=False,
    upx=False,
    icon=str(icon) if icon.is_file() else None,
    runtime_tmpdir=None,
)
