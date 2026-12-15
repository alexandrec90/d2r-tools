"""Runs and drops: the timer state, the all-time totals and the two CSV files behind them.

No window and no Windows API in here, so the whole module is testable anywhere. The
overlay that drives it is `d2r_tools/run_tracker.py`.
"""

import csv
import datetime as dt
import os
import time
from pathlib import Path

AREAS = [
    "Mephisto",
    "Pindleskin",
    "Chaos Sanctuary",
    "Baal",
    "Cows",
    "Travincal",
    "Flayer Jungle",
    "Countess",
    "Andariel",
    "Ancient Tunnels",
    "The Pit",
    "Eldritch / Shenk",
    "Nihlathak",
    "Terror Zone",
]

MIN_RECORD_SECONDS = 10  # shorter runs (accidental double-press) never count as "best"


def data_dir(env=os.environ):
    """Where the CSVs and settings live: $D2R_TRACKER_DIR, else Documents/D2RunTracker."""
    override = env.get("D2R_TRACKER_DIR")
    return Path(override) if override else Path.home() / "Documents" / "D2RunTracker"


DATA_DIR = data_dir()
RUNS_CSV = DATA_DIR / "runs.csv"
DROPS_CSV = DATA_DIR / "drops.csv"
SETTINGS = DATA_DIR / "settings.json"


# ---------------------------------------------------------------- helpers ---
def fmt(sec):
    if sec is None:
        return "-"
    sec = round(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def append_csv(path, header, row):
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerow(row)


def write_csv(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def match_area(text, current):
    s = text.strip().lower()
    if s == current.lower():
        return current
    exact = [a for a in AREAS if a.lower() == s]
    starts = [a for a in AREAS if a.lower().startswith(s)]
    return exact[0] if exact else starts[0] if s and len(starts) == 1 else None


def match_items(text, pool, limit=6):
    """The items `text` may mean, best first: name starts with it, a word does, it is inside."""
    s = text.strip().lower()
    if not s:
        return []
    starts = [i for i in pool if i.lower().startswith(s)]
    words = [
        i
        for i in pool
        if i not in starts and any(w.startswith(s) for w in i.lower().replace("(", " ").split())
    ]
    contains = [i for i in pool if i not in starts and i not in words and s in i.lower()]
    return (starts + words + contains)[:limit]


def parse_time(text):
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    if not 1 <= len(parts) <= 3 or any(p < 0 for p in parts):
        return None
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


# ---------------------------------------------------------------- tracker ---
class Tracker:
    RUN_HDR = ("session", "area", "run", "started", "seconds")
    DROP_HDR = ("time", "session", "area", "run", "item")

    def __init__(self, area):
        self.session = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.area = area
        self.runs = []  # this session: dicts(area, run, seconds, started)
        self.drops = []  # this session: dicts(area, run, item)
        self.start = None
        self.started_at = None
        self.paused_at = None
        self.paused_total = 0.0
        self.run_no = 0
        self.new_record = False
        self.load_alltime()
        self.known_items = []
        for d in read_csv(DROPS_CSV):
            if d["item"] not in self.known_items:
                self.known_items.append(d["item"])

    def load_alltime(self):
        self.alltime = {}  # area -> [runs, total_seconds, drops, best_seconds]
        for r in read_csv(RUNS_CSV):
            a = self.alltime.setdefault(r["area"], [0, 0.0, 0, None])
            a[0] += 1
            a[1] += float(r["seconds"])
            if float(r["seconds"]) >= MIN_RECORD_SECONDS:
                a[3] = min(float(r["seconds"]), a[3] or float("inf"))
        for d in read_csv(DROPS_CSV):
            self.alltime.setdefault(d["area"], [0, 0.0, 0, None])[2] += 1

    @property
    def running(self):
        return self.start is not None

    def elapsed(self):
        if not self.running:
            return 0.0
        end = self.paused_at or time.perf_counter()
        return end - self.start - self.paused_total

    def area_runs(self, area=None):
        return [r for r in self.runs if r["area"] == (area or self.area)]

    def next_run_no(self):
        return max((r["run"] for r in self.area_runs()), default=0) + 1

    def begin(self):
        self.run_no = self.next_run_no()
        self.start = time.perf_counter()
        self.started_at = dt.datetime.now()
        self.paused_at, self.paused_total = None, 0.0

    def finish(self, save=True):
        if not self.running:
            return None
        sec = self.elapsed()
        if save:
            started = self.started_at.isoformat(timespec="seconds")
            self.runs.append(
                {"area": self.area, "run": self.run_no, "seconds": sec, "started": started}
            )
            append_csv(
                RUNS_CSV,
                self.RUN_HDR,
                [self.session, self.area, self.run_no, started, f"{sec:.1f}"],
            )
            a = self.alltime.setdefault(self.area, [0, 0.0, 0, None])
            valid = sec >= MIN_RECORD_SECONDS
            self.new_record = valid and a[3] is not None and sec < a[3]
            a[0] += 1
            a[1] += sec
            if valid:
                a[3] = min(sec, a[3] or float("inf"))
        self.start = None
        return sec

    def toggle_pause(self):
        if not self.running:
            return None
        if self.paused_at:
            self.paused_total += time.perf_counter() - self.paused_at
            self.paused_at = None
            return False
        self.paused_at = time.perf_counter()
        return True

    def log_drop(self, item):
        run = self.run_no if self.running else len(self.area_runs())
        d = {
            "area": self.area,
            "run": run,
            "item": item,
            "time": dt.datetime.now().isoformat(timespec="seconds"),
        }
        self.drops.append(d)
        append_csv(DROPS_CSV, self.DROP_HDR, [d["time"], self.session, d["area"], d["run"], item])
        self.alltime.setdefault(self.area, [0, 0.0, 0, None])[2] += 1
        if item not in self.known_items:
            self.known_items.append(item)

    def undo_drop(self):
        if not self.drops:
            return None
        return self.delete_drop(self.drops[-1])

    def delete_drop(self, d):
        self.drops = [x for x in self.drops if x is not d]
        rows = read_csv(DROPS_CSV)
        for i in range(len(rows) - 1, -1, -1):
            if rows[i]["time"] == d["time"] and rows[i]["item"] == d["item"]:
                del rows[i]
                break
        write_csv(DROPS_CSV, self.DROP_HDR, rows)
        self.alltime[d["area"]][2] -= 1
        return d["item"]

    def reload_session(self):
        """Re-read this session's runs/drops after the CSVs were edited from the history window."""
        self.runs = [
            {
                "area": r["area"],
                "run": int(r["run"]),
                "seconds": float(r["seconds"]),
                "started": r["started"],
            }
            for r in read_csv(RUNS_CSV)
            if r["session"] == self.session
        ]
        self.drops = []
        for d in read_csv(DROPS_CSV):
            if d["session"] == self.session:
                self.drops.append(
                    {"area": d["area"], "run": int(d["run"]), "item": d["item"], "time": d["time"]}
                )
            if d["item"] not in self.known_items:
                self.known_items.append(d["item"])
        self.load_alltime()

    def delete_run(self, r):
        self.runs = [x for x in self.runs if x is not r]
        rows = [
            x
            for x in read_csv(RUNS_CSV)
            if not (
                x["session"] == self.session
                and x["area"] == r["area"]
                and x["run"] == str(r["run"])
                and x["started"] == r["started"]
            )
        ]
        write_csv(RUNS_CSV, self.RUN_HDR, rows)
        self.load_alltime()  # best time may have changed
