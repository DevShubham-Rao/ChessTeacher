"""Session history: one JSON record per finished (or abandoned) game.

Stored as JSON Lines in %APPDATA%\\ChessTrainingStudio\\history.jsonl so a
corrupt line never loses the rest. Records are keyed by `id`; saving the same
id again (e.g. after a takeback past the end of the game) replaces it.
"""
from __future__ import annotations

import csv
import json
import logging
import os
import tempfile
from pathlib import Path

from core.fileio import replace_with_retry
from core.paths import user_data_dir

log = logging.getLogger(__name__)

CSV_COLUMNS = [
    "date", "outcome", "result", "result_reason", "player_color", "bot_elo", "time_control",
    "moves", "graded", "accuracy", "target_accuracy", "accuracy_delta", "acpl",
    "projected_elo_estimate", "elo_confidence", "target_elo", "time_management_efficiency",
    "total_think_seconds",
    "q_Brilliant", "q_Best", "q_Excellent", "q_Good", "q_Inaccuracy", "q_Mistake", "q_Blunder",
    "opening_accuracy", "opening_time_share", "middlegame_accuracy", "middlegame_time_share",
    "endgame_accuracy", "endgame_time_share", "start_fen",
]


def flatten(entry: dict) -> dict:
    """One CSV row for a history record."""
    row = {k: entry.get(k) for k in CSV_COLUMNS}
    for quality, n in (entry.get("quality_counts") or {}).items():
        row[f"q_{quality}"] = n
    for phase in entry.get("phases") or []:
        name = phase["phase"].lower()
        row[f"{name}_accuracy"] = phase.get("accuracy")
        row[f"{name}_time_share"] = phase.get("time_share")
    return row


class HistoryStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (user_data_dir() / "history.jsonl")

    def load(self) -> list[dict]:
        if not self.path.is_file():
            return []
        entries = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                log.warning("Skipping corrupt history line %d", n)
        return entries

    def save(self, entry: dict) -> None:
        entries = [e for e in self.load() if e.get("id") != entry.get("id")]
        entries.append(entry)
        self._write(entries)

    def delete(self, entry_id: str) -> None:
        self._write([e for e in self.load() if e.get("id") != entry_id])

    def clear(self) -> None:
        self._write([])

    def _write(self, entries: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for e in entries:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            replace_with_retry(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # ------------------------------------------------------------ export
    @staticmethod
    def export_csv(entries: list[dict], path: Path) -> None:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for e in entries:
                writer.writerow(flatten(e))

    @staticmethod
    def export_json(entries: list[dict], path: Path) -> None:
        Path(path).write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def export_pgn(entries: list[dict], path: Path) -> None:
        games = [e["pgn"].strip() for e in entries if e.get("pgn")]
        Path(path).write_text("\n\n".join(games) + "\n", encoding="utf-8")


def summarize(entries: list[dict]) -> dict:
    """Totals and averages across sessions (for the history dialog header)."""
    finished = [e for e in entries if e.get("outcome") in ("Win", "Loss", "Draw")]
    accs = [e["accuracy"] for e in entries if e.get("accuracy") is not None]
    effs = [e["time_management_efficiency"] for e in entries
            if e.get("time_management_efficiency") is not None]
    elos = [e["projected_elo_estimate"] for e in entries[-10:]
            if e.get("projected_elo_estimate") is not None]
    return {
        "games": len(entries),
        "wins": sum(e.get("outcome") == "Win" for e in finished),
        "draws": sum(e.get("outcome") == "Draw" for e in finished),
        "losses": sum(e.get("outcome") == "Loss" for e in finished),
        "avg_accuracy": round(sum(accs) / len(accs), 1) if accs else None,
        "avg_efficiency": round(sum(effs) / len(effs), 1) if effs else None,
        "recent_elo": round(sum(elos) / len(elos)) if elos else None,
    }
