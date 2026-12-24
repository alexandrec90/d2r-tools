#!/usr/bin/env python3
"""Count Dependabot's `pre-commit` PRs, and the minor or patch ones outside the group.

Run by `checks/hook-bumps-come-grouped.toml`, under the machine's Python: stdlib only.

`pre-commit-hooks` is not counted. `.github/dependabot.yml` keeps it out of the group on
purpose, because its releases are mostly majors.

Usage:
    python checks/hook_bumps.py --since 2026-12-24T09:00:00Z
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BRANCH = "dependabot/pre_commit/"
GROUP_BRANCH = BRANCH + "minor-and-patch-"
ALONE_ON_PURPOSE = "/pre-commit-hooks "
_VERSIONS = re.compile(r" from v?(\d+)\S* to v?(\d+)")


def readings(pulls: list[dict[str, str]], since: str) -> dict[str, int]:
    """The two measures, from `gh pr list` rows created at or after `since` (UTC ISO)."""
    bumps = [
        pull
        for pull in pulls
        if pull["headRefName"].startswith(BRANCH)
        and pull["createdAt"] >= since
        and ALONE_ON_PURPOSE not in pull["title"]
    ]
    outside = 0
    for pull in bumps:
        if pull["headRefName"].startswith(GROUP_BRANCH):
            continue
        versions = _VERSIONS.search(pull["title"])
        # A title with no versions to read counts too: it is outside the group, and a
        # check that cannot tell must not pass.
        outside += versions is None or versions[1] == versions[2]
    return {"hook_bump_prs": len(bumps), "minor_bumps_outside_the_group": outside}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", required=True, help="count PRs created from this UTC time on")
    since = parser.parse_args().since
    argv = ["gh", "pr", "list", "--state", "all", "--author", "app/dependabot", "--limit", "200"]
    done = subprocess.run(
        [*argv, "--json", "title,headRefName,createdAt"],
        cwd=REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    for name, value in readings(json.loads(done.stdout), since).items():
        print(f"{name} = {value}")


if __name__ == "__main__":
    main()
