"""The run tracker's timer, totals and CSV files (`d2r_tools/run_store.py`)."""

from pathlib import Path

import pytest

from d2r_tools import run_store
from d2r_tools.run_store import (
    Tracker,
    append_csv,
    fmt,
    match_area,
    match_items,
    parse_time,
    read_csv,
    write_csv,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def perf_counter(self):
        return self.now


@pytest.fixture
def clock(monkeypatch, tmp_path):
    """A clock the test moves, over an empty data folder."""
    c = Clock()
    monkeypatch.setattr(run_store, "time", c)
    monkeypatch.setattr(run_store, "RUNS_CSV", tmp_path / "runs.csv")
    monkeypatch.setattr(run_store, "DROPS_CSV", tmp_path / "drops.csv")
    return c


def do_run(tracker, clock, seconds):
    tracker.begin()
    clock.now += seconds
    return tracker.finish()


def test_data_dir_honours_the_override_and_defaults_to_documents():
    assert run_store.data_dir({"D2R_TRACKER_DIR": "elsewhere"}) == Path("elsewhere")
    assert run_store.data_dir({}) == Path.home() / "Documents" / "D2RunTracker"


@pytest.mark.parametrize(
    ("sec", "text"), [(None, "-"), (0, "0:00"), (65.4, "1:05"), (3661, "1:01:01")]
)
def test_fmt(sec, text):
    assert fmt(sec) == text


@pytest.mark.parametrize(
    ("text", "sec"),
    [("90", 90), ("1:30", 90), (" 1:00:05 ", 3605), ("x", None), ("1:-3", None), ("1:2:3:4", None)],
)
def test_parse_time(text, sec):
    assert parse_time(text) == sec


@pytest.mark.parametrize(
    ("text", "area"),
    [
        ("cows", "Cows"),
        ("trav", "Travincal"),
        ("custom", "Custom"),  # the row's own area is kept even when it is not in AREAS
        ("c", None),  # ambiguous
        ("", None),
        ("nowhere", None),
    ],
)
def test_match_area(text, area):
    assert match_area(text, "Custom") == area


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("  ", []),
        ("zz", []),
        ("BER", ["Ber Rune", "Berserker Axe"]),
        ("so", ["Sol Rune", "The Stone (SoJ)", "Gheed's Reason"]),  # start, word, inside
    ],
)
def test_match_items_ranks_the_start_of_a_name_first(text, found):
    pool = ["Gheed's Reason", "The Stone (SoJ)", "Sol Rune", "Ber Rune", "Berserker Axe"]
    assert match_items(text, pool) == found


def test_match_items_stops_at_the_limit():
    assert match_items("r", [f"Rune {n}" for n in range(9)], limit=2) == ["Rune 0", "Rune 1"]


def test_csv_round_trip(tmp_path):
    path = tmp_path / "x.csv"
    assert read_csv(path) == []
    append_csv(path, ["a", "b"], [1, "é"])
    append_csv(path, ["a", "b"], [2, "y"])
    rows = read_csv(path)
    assert rows == [{"a": "1", "b": "é"}, {"a": "2", "b": "y"}]
    write_csv(path, ["a", "b"], rows[1:])
    assert read_csv(path) == rows[1:]


def test_a_run_is_saved_and_counted(clock):
    t = Tracker("Cows")
    assert t.finish() is None, "nothing is running yet"
    assert do_run(t, clock, 100) == 100
    (row,) = read_csv(run_store.RUNS_CSV)
    assert (row["area"], row["run"], row["seconds"]) == ("Cows", "1", "100.0")
    assert Tracker("Cows").alltime["Cows"] == [1, 100.0, 0, 100.0]


def test_paused_time_does_not_count(clock):
    t = Tracker("Cows")
    assert t.toggle_pause() is None
    t.begin()
    clock.now += 20
    assert t.toggle_pause() is True
    clock.now += 500
    assert t.elapsed() == 20
    assert t.toggle_pause() is False
    clock.now += 5
    assert t.finish() == 25


def test_records_ignore_accidental_short_runs(clock):
    t = Tracker("Cows")
    do_run(t, clock, 100)
    assert not t.new_record, "a first run has nothing to beat"
    do_run(t, clock, 2)
    assert not t.new_record
    do_run(t, clock, 90)
    assert t.new_record
    assert t.alltime["Cows"][3] == 90


def test_a_discarded_run_leaves_nothing(clock):
    t = Tracker("Cows")
    t.begin()
    clock.now += 50
    assert t.finish(save=False) == 50
    assert t.runs == []
    assert read_csv(run_store.RUNS_CSV) == []


def test_drops_log_undo_and_come_back_as_known_items(clock):
    t = Tracker("Cows")
    assert t.undo_drop() is None
    t.begin()
    t.log_drop("Ber Rune")
    t.log_drop("Jah Rune")
    assert t.undo_drop() == "Jah Rune"
    assert [d["item"] for d in read_csv(run_store.DROPS_CSV)] == ["Ber Rune"]
    assert t.alltime["Cows"][2] == 1
    assert Tracker("Cows").known_items == ["Ber Rune"]


def test_deleting_a_run_recomputes_the_best(clock):
    t = Tracker("Cows")
    do_run(t, clock, 100)
    do_run(t, clock, 50)
    t.delete_run(t.runs[-1])
    assert [r["seconds"] for r in read_csv(run_store.RUNS_CSV)] == ["100.0"]
    assert t.alltime["Cows"] == [1, 100.0, 0, 100.0]


def test_reload_picks_up_edits_made_to_the_files(clock):
    t = Tracker("Cows")
    do_run(t, clock, 100)
    (row,) = read_csv(run_store.RUNS_CSV)
    write_csv(run_store.RUNS_CSV, Tracker.RUN_HDR, [{**row, "area": "Baal", "seconds": "70.0"}])
    t.reload_session()
    assert [(r["area"], r["seconds"]) for r in t.runs] == [("Baal", 70.0)]
    assert "Cows" not in t.alltime
