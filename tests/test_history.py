import csv
import json

from core.history import CSV_COLUMNS, HistoryStore, summarize


def _entry(i, outcome="Win", acc=80.0):
    return {"id": f"g{i}", "date": f"2026-11-{i:02d}T10:00:00", "outcome": outcome,
            "accuracy": acc, "time_management_efficiency": 70.0,
            "projected_elo_estimate": 1500, "pgn": f'[Event "{i}"]\n\n1. e4 *',
            "quality_counts": {"Best": 3, "Blunder": 1},
            "phases": [{"phase": "Opening", "accuracy": 90.0, "time_share": 0.4}]}


def test_save_replaces_same_id_and_survives_corrupt_lines(tmp_path):
    store = HistoryStore(tmp_path / "h.jsonl")
    assert store.load() == []
    store.save(_entry(1))
    store.save(_entry(2))
    store.save({**_entry(1), "accuracy": 91.0})
    entries = store.load()
    assert [e["id"] for e in entries] == ["g2", "g1"] and entries[1]["accuracy"] == 91.0
    with open(store.path, "a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    assert len(store.load()) == 2
    store.delete("g2")
    assert [e["id"] for e in store.load()] == ["g1"]


def test_exports(tmp_path):
    entries = [_entry(1), _entry(2, "Loss", 70.0)]
    HistoryStore.export_csv(entries, tmp_path / "h.csv")
    rows = list(csv.DictReader(open(tmp_path / "h.csv", encoding="utf-8")))
    assert list(rows[0].keys()) == CSV_COLUMNS
    assert rows[0]["q_Best"] == "3" and rows[0]["opening_accuracy"] == "90.0"
    HistoryStore.export_json(entries, tmp_path / "h.json")
    assert json.loads((tmp_path / "h.json").read_text(encoding="utf-8"))[1]["outcome"] == "Loss"
    HistoryStore.export_pgn(entries, tmp_path / "h.pgn")
    assert (tmp_path / "h.pgn").read_text(encoding="utf-8").count("[Event") == 2


def test_summarize():
    s = summarize([_entry(1), _entry(2, "Loss", 70.0), _entry(3, "Unfinished", 60.0)])
    assert (s["games"], s["wins"], s["losses"], s["draws"]) == (3, 1, 1, 0)
    assert s["avg_accuracy"] == 70.0 and s["recent_elo"] == 1500
