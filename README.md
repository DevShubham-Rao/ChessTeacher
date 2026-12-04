# Chess Training Studio

Local sparring and training app: play a strength-limited Stockfish bot inside a
PySide6 desktop app, with tiered move coaching, complexity/pacing cues, and
performance analytics. No screen capture, no external sites.

## Quick start (packaged app)

Double-click `dist\ChessTrainingStudio.exe` (Stockfish is bundled). The first
launch takes a few seconds while the single-file app unpacks itself.

1. **Setup screen:** pick bot Elo, your target accuracy / Elo, colour, time
   control and (optionally) an opening preset, a meme opening, or your own FEN/PGN. Click **Start Session**.
2. **Play:** drag or click pieces. The **Coach** tab shows tiered candidate moves
   (hover one to see its arrow); the complexity badge and pacing cue sit above it.
   Your game-review **Accuracy %** is shown next to your name (the bot's next to
   its name). Stockfish keeps analysing the position on the board — the depth
   climbs and "searching deeper…" shows while it does — and candidates and grades
   update as it finds better moves.
3. **Stats tab:** live accuracy vs target, estimated performance rating, ACPL,
   time-management score, move-quality bars and the per-phase breakdown.
4. **When the game ends** (mate, resign, flag, draw) the **Game report** opens.
   Export it as JSON, save the PGN, or open **Session history** (Ctrl+H) to
   export every game as CSV / JSON / PGN.

## Screen practice

Enable **Screen practice with live engine overlay** in the setup screen to use the supplied `Chess_*60.png` piece sprites to read a board on the primary display. Start Screen Practice, drag a square over the board, and keep the app running while you play. A topmost overlay shows the detected FEN and the current Stockfish best move; use the overlay button or the Screen Practice page toggle to hide or show it. Choose the side you are playing as before starting so the scan orientation and move evaluation are correct. The detector works best on boards using the included piece art; review the detected position and orientation before relying on a suggestion.
## Layout

```
chess_trainer/
├── main.py                 # entry point
├── core/                   # Qt-free domain layer
│   ├── paths.py            # app/asset/user-data paths, Stockfish discovery
│   ├── settings.py         # SessionConfig model + JSON SettingsStore
│   ├── positions.py        # FEN/PGN start-position parsing & validation
│   ├── session.py          # SessionLaunch (resolved config for one game)
│   ├── game.py             # GameState: move records, undo, results, PGN export
│   ├── clock.py            # ChessClock (increments, takeback, flags) + MoveTiming
│   ├── history.py          # session history (JSON Lines) + CSV/JSON/PGN export
│   └── logging_setup.py
├── engine/                 # Stockfish integration
│   ├── probe.py            # UCI handshake for the "Test" button
│   ├── threads.py          # BotThread + AnalysisThread (QThread, latest-job-wins)
│   ├── strength.py         # bot Elo -> UCI_Elo, or weak-mode sampling below 1320
│   └── types.py            # Line / AnalysisResult, position keys
├── analytics/
│   ├── winprob.py          # centipawns -> win % (Lichess model)
│   ├── accuracy.py         # win% loss <-> per-move accuracy, target inversion
│   ├── classify.py         # move grades (Brilliant..Blunder) + candidate tiers
│   ├── explain.py          # one-line move explanations (board heuristics)
│   ├── complexity.py       # Low/Medium/High from viable moves, spread, tension
│   ├── pacing.py           # time budgets, live cues, pacing verdicts, efficiency
│   └── report.py           # game report: phases, accuracy vs target, Elo estimate
├── ui/
│   ├── theme.py            # colour tokens + QSS
│   ├── workers.py          # QThreadPool helper for blocking calls
│   ├── main_window.py      # menu, status bar, Setup -> Game stack
│   ├── setup_screen.py     # pre-game configuration
│   ├── game_screen.py      # board + eval bar + player bars + move list + actions
│   ├── session_controller.py  # bot + analyzer threads, backfill, move grading
│   ├── coach_panel.py      # candidate tiers + last-move verdict
│   ├── pacing_panel.py     # complexity badge, live cue + think bar, pacing verdict
│   ├── dashboard_panel.py  # live "Stats" tab
│   ├── eval_bar.py
│   ├── move_list.py        # SAN move table, click to review
│   ├── board/              # BoardWidget (click/drag, promotion, arrows) + PieceRenderer
│   ├── dialogs/            # Load FEN/PGN, game report, session history
│   └── widgets/            # Card, LabeledSlider, SegmentedControl, set_status
├── assets/
│   ├── engine/             # put stockfish.exe here
│   └── pieces/             # optional custom piece SVGs (wK.svg, bQ.svg, ...)
├── packaging/              # PyInstaller spec + icon generator
├── build.ps1               # tests + build dist\ChessTrainingStudio.exe
└── tests/
```

## Setup (PowerShell)

```powershell
cd chess_trainer
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Then download Stockfish (see `assets/engine/README.md`).

## Run

```powershell
python main.py
pytest
```

Engine tests use `tests/fake_uci_engine.py`, so the suite runs without Stockfish.
`tests/test_real_stockfish.py` runs automatically once a Stockfish binary is found.

## Build the .exe

```powershell
.build.ps1
```

Runs the tests, renders the icon, and writes `dist\ChessTrainingStudio.exe`
(about 150 MB, mostly Stockfish and Qt) plus `dist\Stockfish-COPYING.txt`.
Stockfish is GPLv3: if you share the exe, include that licence file and a
link to the Stockfish source (https://github.com/official-stockfish/Stockfish).

## About the numbers

* **Accuracy** uses the public Lichess formula on win-percentage loss per move;
  game accuracy is the mean of the arithmetic and harmonic means.
* **Continuous analysis:** after the quick first look (depth ~16), the live
  position keeps deepening (up to depth 34 / 90 s). Earlier moves are re-graded
  whenever a deeper analysis of their position arrives.
* **Game review:** when the game ends, every position is re-analysed more deeply
  and every move re-graded, so the final accuracy matches what a full game
  analysis would show. Progress appears in the report and the Stats tab.
* **Performance rating** is an *estimate*: a heuristic accuracy-to-rating curve,
  blended 75/25 with your result against the bot once the game ends. It is
  not an official rating. Confidence is low under 10 graded moves.
* **Time management** averages the per-move pacing scores (rushing critical
  positions or overthinking routine ones lowers it).
* **Phases:** endgame once most pieces are traded; opening for the first ~10
  moves while development is unfinished; middlegame otherwise.

History lives in `%APPDATA%\ChessTrainingStudio\history.jsonl`. Finished games
are saved automatically; unfinished games are kept if you played at least 5 moves.

### Troubleshooting: app hangs or crashes at startup

If `QApplication()` freezes or the process dies with code `-1073740791`
(0xC0000409), the venv path is probably too long. Qt's plugin DLLs
(`.venv\Lib\site-packages\PySide6\plugins\...`) must stay under Windows'
260-character `MAX_PATH`. Keep the project in a short folder such as
`C:\dev\chess_trainer`, or enable long paths (admin, then reboot):
`New-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force`

Settings persist to `%APPDATA%\ChessTrainingStudio\settings.json`; logs go to
`%APPDATA%\ChessTrainingStudio\logs\app.log`.
