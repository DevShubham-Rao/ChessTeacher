# Chess Training Studio

A Windows desktop app for getting better at chess. Play a Stockfish bot set to your level, see why moves are good or bad as you go, and get a full report when the game ends.

![A practice game with the coach panel open](docs/images/coach.png)

## When to use it

**This is a practice tool. Use it when nobody on the other side is being misled.**

| ✅ Use it for | ❌ Never use it for |
| --- | --- |
| Games against the built-in bot | Online games against other people, rated or casual |
| Drilling openings and endgames | Tournaments, leagues or club games |
| Going over your finished games | Any opponent who hasn't agreed to it |
| Lessons where student and coach both know it's on | Bot games or puzzles where the site bans outside help |

Getting engine moves during a real game is cheating. It breaks the rules of chess sites and tournaments, it can get your account banned, and it's unfair to the person you're playing.

**Not sure? Finish the game first, then analyze it here.**

## What it does

- **Bot at your level:** 600 to 2600 Elo, with your choice of color and time control.
- **Live coach:** compares up to four moves on your turn, from Best to Inaccuracy, with a short reason for each.
- **Pacing cues:** tells you when a move is routine and when to slow down and think.
- **Stats and game report:** accuracy, estimated rating, move quality, time use, and a breakdown by opening, middlegame and endgame.
- **Practice positions:** common openings, joke openings like the Bongcloud, endgame drills, or your own FEN or PGN.
- **History:** saves your sessions and exports them as CSV, JSON or PGN.

![Stats tab during a game](docs/images/stats.png)

## Install

There is no ready-made download yet, so you run it from source. You need Windows, [Git](https://git-scm.com/downloads) and [Python 3.11 to 3.14](https://www.python.org/downloads/). If you have another version, change `-3.14` below to match.

1. In PowerShell, get the code and install what it needs:

   ```powershell
   git clone https://github.com/DevShubham-Rao/ChessTeacher.git
   cd ChessTeacher
   py -3.14 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Download [Stockfish for Windows](https://stockfishchess.org/download/), unzip it, and put the `.exe` in `assets\engine\`. [More help here](assets/engine/README.md). For Screen Practice suggestions that fit your Elo, [add Maia](assets/engine/README.md#maia-moves-for-your-elo) too.

3. Start the app:

   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

## Play your first game

1. Pick the bot's strength, your target accuracy, your color and a time control.
2. Click **Start Session**.
3. Drag or click pieces to move. Hover over a move in the **Coach** tab to see its arrow.
4. Open the **Stats** tab to see how you're doing.
5. When the game ends, the report opens. Press `Ctrl+H` to see past sessions.

![Setup screen](docs/images/setup.png)

## Screen Practice

Screen Practice reads a chessboard on your main display and draws move suggestions over it.

> **Only use this on boards where no other person is playing:** your own analysis board, a finished game you're replaying, or a bot game where outside help is allowed. Never turn it on in a live game against someone.

<img src="docs/images/overlay-preview.png" alt="Example board with colored arrows for different move grades" width="216">

1. Tick **Screen practice with live engine overlay** on the setup screen and choose your color.
2. Click **Start Screen Practice** and drag a square around the board.
3. Start from the opening position if you can. The app uses it to learn what that board's pieces look like.
4. Check that the position it shows matches the real board before trusting a suggestion.

You can change these while you practice, from the panel next to the board or the Screen Practice page. Your choices are remembered.

- **Arrows:** click a color to show or hide that arrow.
- **Playing style:** 12 styles, such as Greedy attacker, Gambiteer, Positional and Endgame grinder. A style changes what kind of move is recommended. It picks between the moves that players at your Elo really play.
- **Your Elo:** suggestions are moves that real players of this rating often choose, from 1100 to 1900, with their blunders left out. Your accuracy target limits how much a move may give up. These are Lichess ratings, which usually run higher than Chess.com's. Without Maia, suggestions follow your accuracy target only.
- **Mate in N:** a purple button appears when you can premove a checkmate that works against every possible reply, even if a faster mate exists. Click it to hide everything else and see your moves as numbered purple arrows. They stay until you click again, play a different move or start a new game. It looks for mates of up to 5 moves and can miss very complicated ones.
- **Why this move:** each suggestion is explained with real chess terms, such as fork, skewer, luft, outpost, zugzwang or intermezzo, and what the term means.
- **Time to spend:** based on how long real players took in 4,900 rated Lichess games, for your time control, Elo, move number and kind of position. Critical moves get extra time. It's a typical time, not a rule.
- **Premoves:** if you enter a premove while the other side is still thinking, the app sees it, keeps the real position and waits for the reply.
- **Openings:** pick one for White, one for Black against 1.e4, and one for Black against 1.d4 and other first moves. The app recommends its moves until your opponent leaves the lines it knows.
- **Reset board:** if the position is wrong, this reads the board again. **Switch turn** fixes it when only the side to move is wrong.

## About the numbers

- **Accuracy** uses the public Lichess formula. It can change as Stockfish looks deeper, and settles after the end-of-game review.
- **Performance rating** is only an estimate, not an official rating. It's least reliable when you've played under 10 moves.

## Privacy

Games and settings are saved on your computer in `%APPDATA%\ChessTrainingStudio`. Stockfish and Maia also run on your computer, and there is no account to make. Finished games are saved automatically, and unfinished ones are kept after 5 moves.

## If it won't start

- **It freezes or closes right away:** the folder path may be too long for Windows. Move the project somewhere short, like `C:\dev\ChessTeacher`, then create `.venv` again.
- **It can't find Stockfish:** click **Auto-detect** or **Browse** on the setup screen, then **Test**.
- **Something else:** look in `%APPDATA%\ChessTrainingStudio\logs`.

## For developers

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

The last command runs the tests and builds `dist\ChessTrainingStudio.exe`. It needs Stockfish in `assets\engine\stockfish.exe` and its license in `assets\engine\Stockfish-COPYING.txt`. Maia is included when its files are there.

| Folder | What's in it |
| --- | --- |
| `core/` | Game rules, clock, settings and history |
| `engine/` | Talking to Stockfish and Maia |
| `analytics/` | Accuracy, move grades, pacing and reports |
| `ui/` | The PySide6 windows and panels |
| `tests/` | Test suite. Put Stockfish in `assets\engine\` first, because one test needs it |

## Credits

- [Stockfish](https://github.com/official-stockfish/Stockfish), the chess engine (GPLv3). If you share a build that includes it, include its license and a link to its source.
- [Maia](https://github.com/CSSLab/maia-chess), trained on human games, run by [Leela Chess Zero](https://github.com/LeelaChessZero/lc0) (both GPLv3). The same rule applies to a build that includes them.
- [python-chess](https://github.com/niklasf/python-chess) for chess rules and [PySide6](https://doc.qt.io/qtforpython-6/) for the interface.
- Chess piece images by Colin M.L. Burnett, from [Wikimedia Commons](https://commons.wikimedia.org/wiki/Category:SVG_chess_pieces).
