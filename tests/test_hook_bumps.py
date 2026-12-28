"""What `checks/hook_bumps.py` counts, on titles, branches and messages Dependabot really wrote."""

import importlib.util
import json
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "checks" / "hook_bumps.py"
CHECK = SCRIPT.with_name("hook-bumps-come-grouped.toml")
_spec = importlib.util.spec_from_file_location("hook_bumps", SCRIPT)
assert _spec
assert _spec.loader
hook_bumps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_bumps)

SINCE = "2026-12-24T00:00:00Z"
RUFF = "https://github.com/astral-sh/ruff-pre-commit"
HOOKS = "https://github.com/pre-commit/pre-commit-hooks"
ALONE = "dependabot/pre_commit/https-/github.com/astral-sh/ruff-pre-commit-0.17.8"
HOOKS_ALONE = "dependabot/pre_commit/https-/github.com/pre-commit/pre-commit-hooks-6.1.0"
GROUPED = "dependabot/pre_commit/minor-and-patch-467bc60dd5"
TWO = "Bump the minor-and-patch group with 2 updates"
RUFF_LINE = f"Updates `{RUFF}` from v0.16.0 to 0.17.8"
OWNER = "alexandrec90"


def _pull(
    title: str,
    branch: str,
    *lines: str,
    created: str = "2026-12-24T06:37:50Z",
    assignee: str = OWNER,
) -> dict[str, Any]:
    return {
        "number": 30,
        "title": title,
        "headRefName": branch,
        "createdAt": created,
        "assignees": [{"login": assignee}] if assignee else [],
        "message": "\n- [Commits](https://github.com)\n\n".join(lines),
    }


def _readings(pull: dict[str, Any]) -> dict[str, int]:
    """The measures that are not 0."""
    found = hook_bumps.readings([pull], SINCE, OWNER)
    assert set(found) == {
        "minor_bumps_in_the_group",
        "minor_bumps_outside_the_group",
        "major_bumps_in_the_group",
        "group_bumps_not_read",
        "hook_prs_not_assigned",
    }
    return {name: value for name, value in found.items() if value}


@pytest.mark.parametrize(
    ("pull", "expected"),
    [
        pytest.param(
            _pull(f"Bump {RUFF} from v0.16.0 to 0.17.8", ALONE),
            {"minor_bumps_outside_the_group": 1},
            id="minor-alone",
        ),
        pytest.param(
            _pull(f"Bump {HOOKS} from v6.0.0 to 6.1.0", HOOKS_ALONE),
            {"minor_bumps_outside_the_group": 1},
            id="minor-of-pre-commit-hooks-alone",
        ),
        pytest.param(
            _pull(f"Bump {RUFF}", ALONE), {"minor_bumps_outside_the_group": 1}, id="alone-unread"
        ),
        pytest.param(_pull(f"Bump {RUFF} from v0.17.8 to 1.0.0", ALONE), {}, id="major-alone"),
        pytest.param(
            _pull(f"Bump {RUFF} from v0.16.0 to 0.17.8 in the minor-and-patch group", GROUPED),
            {"minor_bumps_in_the_group": 1},
            id="group-of-one",
        ),
        pytest.param(
            _pull(TWO, GROUPED, RUFF_LINE, f"Updates `{HOOKS}` from v6.0.0 to 6.0.1"),
            {"minor_bumps_in_the_group": 2},
            id="group-of-minors",
        ),
        pytest.param(
            _pull(TWO, GROUPED, RUFF_LINE, f"Updates `{HOOKS}` from v6.0.0 to 7.0.0"),
            {"minor_bumps_in_the_group": 1, "major_bumps_in_the_group": 1},
            id="major-in-the-group",
        ),
        pytest.param(
            _pull(TWO, GROUPED, RUFF_LINE),
            {"minor_bumps_in_the_group": 1, "group_bumps_not_read": 1},
            id="group-bump-missing-from-the-message",
        ),
        pytest.param(
            _pull(TWO, GROUPED, RUFF_LINE, f"Updates `{HOOKS}` from 7cee1b4f to 7e092b82"),
            {"minor_bumps_in_the_group": 1, "group_bumps_not_read": 1},
            id="group-bump-without-a-version",
        ),
        pytest.param(
            _pull(f"Bump {RUFF} from v0.17.8 to 1.0.0", ALONE, assignee=""),
            {"hook_prs_not_assigned": 1},
            id="not-assigned",
        ),
        pytest.param(
            _pull(f"Bump {RUFF} from v0.16.0 to 0.17.8", ALONE, created="2026-12-23T23:59:59Z"),
            {},
            id="before-since",
        ),
        pytest.param(
            _pull("Bump ruff from 0.17.7 to 0.17.8", "dependabot/uv/ruff-0.17.8"),
            {},
            id="another-ecosystem",
        ),
    ],
)
def test_readings_count_each_bump_where_it_came(pull, expected):
    assert _readings(pull) == expected


def test_the_check_bounds_every_reading_but_a_major_in_the_group():
    """Dependabot cannot tell a hook's major from its minor, so no setting keeps one out."""
    measures = tomllib.loads(CHECK.read_text(encoding="utf-8"))["measure"]
    readings = set(hook_bumps.readings([], SINCE, OWNER))
    assert readings - set(measures) == {"major_bumps_in_the_group"}
    assert set(measures) <= readings


def _gh_answers(monkeypatch, *answers: tuple[int, str, str]) -> list[float]:
    """Have `gh` give each `(exit code, stdout, stderr)` in turn, as `subprocess.run` would;
    the pauses taken between them are returned."""
    left = list(answers)
    pauses: list[float] = []

    def run(argv, check=False, **_):
        done = subprocess.CompletedProcess(argv, *left.pop(0))
        if check:
            done.check_returncode()
        return done

    monkeypatch.setattr(hook_bumps.subprocess, "run", run)
    monkeypatch.setattr("time.sleep", pauses.append)
    monkeypatch.setattr("sys.argv", ["hook_bumps.py", "--since", SINCE, "--assignee", OWNER])
    return pauses


def test_a_gh_that_fails_once_is_asked_again(monkeypatch, capsys):
    """2026-12-28T13:42: one failed `gh pr list` turned the check red; the next one answered."""
    pauses = _gh_answers(monkeypatch, (1, "", "HTTP 502: Bad Gateway\n"), (0, "[]", ""))
    hook_bumps.main()
    assert pauses == [hook_bumps.PAUSES[0]]
    assert "minor_bumps_outside_the_group = 0" in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize(
    ("said", "reported"),
    [
        (
            "GraphQL: API rate limit already exceeded for user ID 1.\n",
            "GraphQL: API rate limit already exceeded for user ID 1.",
        ),
        ("error connecting to api.github.com\ncheck it\n", "error connecting to api.github.com"),
        ("", "no output"),
    ],
)
def test_a_gh_that_keeps_failing_ends_the_check_on_its_own_words(
    monkeypatch, capsys, said, reported
):
    """devkit reports the last line printed, and holds the check where that is a rate limit."""
    tries = len(hook_bumps.PAUSES) + 1
    pauses = _gh_answers(monkeypatch, *[(1, "", said)] * tries)
    with pytest.raises(SystemExit) as stopped:
        hook_bumps.main()
    message = str(stopped.value)
    assert message.startswith(f"gh pr list failed {tries} times, last with exit 1: ")
    assert reported in message
    assert "\n" not in message
    assert pauses == list(hook_bumps.PAUSES)
    assert capsys.readouterr().out == ""


def test_main_reads_a_groups_commits_and_prints_each_measure_on_a_line(monkeypatch, capsys):
    rows = [_pull(TWO, GROUPED), _pull(f"Bump {RUFF} from v0.17.8 to 1.0.0", ALONE)]
    for row in rows:
        del row["message"]
    body = f"{RUFF_LINE}\n\nUpdates `{HOOKS}` from v6.0.0 to 6.1.0\n"
    asked = []

    def run(argv, **_):
        asked.append(argv[:4])
        answer = rows if argv[2] == "list" else {"commits": [{"messageBody": body}]}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(answer))

    monkeypatch.setattr(hook_bumps.subprocess, "run", run)
    monkeypatch.setattr("sys.argv", ["hook_bumps.py", "--since", SINCE, "--assignee", OWNER])
    hook_bumps.main()
    assert [argv[2] for argv in asked] == ["list", "view"]
    assert asked[1][3] == "30"
    assert capsys.readouterr().out.splitlines() == [
        "minor_bumps_in_the_group = 2",
        "minor_bumps_outside_the_group = 0",
        "major_bumps_in_the_group = 0",
        "group_bumps_not_read = 0",
        "hook_prs_not_assigned = 0",
    ]
