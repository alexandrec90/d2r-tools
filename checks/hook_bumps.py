#!/usr/bin/env python3
"""Count the hook bumps Dependabot opened, by size and by whether they came in the group.

Run by `checks/hook-bumps-come-grouped.toml`, under the machine's Python: stdlib only.

A PR of one hook names its versions in the title. A group's title gives only a count, so its
bumps are read from the commit message, one `Updates ... from ... to ...` line each; the PR's
own text can be cut short by long release notes.

Usage:
    python checks/hook_bumps.py --since 2026-12-24T09:00:00Z --assignee alexandrec90
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
# Seconds to wait before asking a `gh` that failed again. Every call here only reads, so any
# failure is worth another try; together they stay well inside the check's five minutes.
PAUSES = (5.0, 30.0)
BRANCH = "dependabot/pre_commit/"
GROUP_BRANCH = BRANCH + "minor-and-patch-"
_IN_TITLE = re.compile(r" from (\S+) to (\S+)")
_IN_MESSAGE = re.compile(r"^Updates `[^`]+` from (\S+) to (\S+)\s*$", re.MULTILINE)
_COUNT = re.compile(r" with (\d+) updates?\b")
_MAJOR = re.compile(r"v?(\d+)\.\d")


def is_major(old: str, new: str) -> bool | None:
    """Whether `old` to `new` changes the major version; None when either is no version."""
    before, after = _MAJOR.match(old), _MAJOR.match(new)
    return before[1] != after[1] if before and after else None


def is_group(pull: dict[str, Any]) -> bool:
    return pull["headRefName"].startswith(GROUP_BRANCH)


def hook_pulls(pulls: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """The `pre-commit` PRs among `gh pr list` rows, created at or after `since` (UTC ISO)."""
    return [
        pull
        for pull in pulls
        if pull["headRefName"].startswith(BRANCH) and pull["createdAt"] >= since
    ]


def readings(pulls: list[dict[str, Any]], since: str, assignee: str) -> dict[str, int]:
    """Every measure, from `gh pr list` rows; a group's also has its commits' `message`."""
    grouped = alone = majors = unread = unassigned = 0
    for pull in hook_pulls(pulls, since):
        unassigned += assignee not in [person["login"] for person in pull["assignees"]]
        titled = _IN_TITLE.findall(pull["title"])
        if not is_group(pull):
            # A title with no versions to read counts too: it is outside the group, and a
            # check that cannot tell must not pass.
            alone += not (titled and is_major(*titled[0]))
            continue
        sizes = [is_major(*bump) for bump in _IN_MESSAGE.findall(pull["message"]) or titled]
        count = _COUNT.search(pull["title"])
        grouped += sizes.count(False)
        majors += sizes.count(True)
        unread += sizes.count(None) + max(0, int(count[1] if count else 1) - len(sizes))
    return {
        "minor_bumps_in_the_group": grouped,
        "minor_bumps_outside_the_group": alone,
        "major_bumps_in_the_group": majors,
        "group_bumps_not_read": unread,
        "hook_prs_not_assigned": unassigned,
    }


def _gh(*argv: str) -> Any:
    """What `gh` answered. When it fails every time, exit on one line that ends in its words:
    the check reports only the last line printed, and an exit code alone names no cause."""
    for pause in (*PAUSES, None):
        done = subprocess.run(
            ["gh", *argv], cwd=REPO_ROOT, capture_output=True, encoding="utf-8", check=False
        )
        if done.returncode == 0:
            return json.loads(done.stdout)
        if pause is not None:
            time.sleep(pause)
    said = " ".join(done.stderr.split()) or "no output"
    asked = " ".join(["gh", *argv[:2]])
    sys.exit(f"{asked} failed {len(PAUSES) + 1} times, last with exit {done.returncode}: {said}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", required=True, help="count PRs created from this UTC time on")
    parser.add_argument("--assignee", required=True, help="the login every PR must be assigned to")
    args = parser.parse_args()
    listing = ["pr", "list", "--state", "all", "--author", "app/dependabot", "--limit", "200"]
    pulls = _gh(*listing, "--json", "number,title,headRefName,createdAt,assignees")
    for pull in filter(is_group, hook_pulls(pulls, args.since)):
        commits = _gh("pr", "view", str(pull["number"]), "--json", "commits")["commits"]
        pull["message"] = "\n".join(commit["messageBody"] for commit in commits)
    for name, value in readings(pulls, args.since, args.assignee).items():
        print(f"{name} = {value}")


if __name__ == "__main__":
    main()
