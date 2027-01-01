# Stockfish binary goes here

1. Download Stockfish for Windows from https://stockfishchess.org/download/
   (pick the AVX2 build for most CPUs from the last ~10 years; "x86-64" if unsure).
2. Unzip it and copy the `.exe` into this folder, e.g. `assets/engine/stockfish.exe`.
   Sub-folders are fine — the app searches `assets/engine/**/stockfish*.exe`.

The app also checks the `STOCKFISH_PATH` environment variable and your `PATH`.

## Maia: moves for your Elo

Screen Practice uses Maia to suggest moves that players at your rating really play. It needs about 35 MB.

1. Download `lc0-v0.32.1-windows-cpu-openblas.zip` from https://github.com/LeelaChessZero/lc0/releases/tag/v0.32.1
2. Copy `lc0.exe` and the three `.dll` files into `assets/engine/maia/`. For a build you share, also copy
   `COPYING` as `lc0-COPYING.txt` and `mimalloc-LICENSE` as `mimalloc-LICENSE.txt`.
3. Download the nine files `maia-1100.pb.gz` to `maia-1900.pb.gz` from
   https://github.com/CSSLab/maia-chess/tree/master/maia_weights into the same folder.

All nine are needed. The `MAIA_DIR` environment variable can point to another folder.
