# Stockfish binary goes here

1. Download Stockfish for Windows from https://stockfishchess.org/download/
   (pick the AVX2 build for most CPUs from the last ~10 years; "x86-64" if unsure).
2. Unzip it and copy the `.exe` into this folder, e.g. `assets/engine/stockfish.exe`.
   Sub-folders are fine — the app searches `assets/engine/**/stockfish*.exe`.

The app also checks the `STOCKFISH_PATH` environment variable and your `PATH`.
