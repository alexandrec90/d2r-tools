"""What `checks/hook_bumps.py` counts, on titles and branches Dependabot really wrote."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "checks" / "hook_bumps.py"
_spec = importlib.util.spec_from_file_location("hook_bumps", SCRIPT)
assert _spec
assert _spec.loader
hook_bumps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_bumps)

SINCE = "2026-12-24T00:00:00Z"
RUFF = "https://github.com/astral-sh/ruff-pre-commit"
ALONE = "dependabot/pre_commit/https-/github.com/astral-sh/ruff-pre-commit-0.17.8"
GROUPED = "dependabot/pre_commit/minor-and-patch-467bc60dd5"


def _pull(title: str, branch: str, created: str = "2026-12-24T06:37:50Z") -> dict[str, str]:
    return {"title": title, "headRefName": branch, "createdAt": created}


@pytest.mark.parametrize(
    ("pull", "bumps", "outside"),
    [
        (_pull(f"Bump {RUFF} from v0.16.0 to 0.17.8", ALONE), 1, 1),
        (_pull(f"Bump {RUFF} from v0.16.0 to 0.17.8 in the minor-and-patch group", GROUPED), 1, 0),
        (_pull("Bump the minor-and-patch group with 2 updates", GROUPED), 1, 0),
        (_pull(f"Bump {RUFF} from v0.17.8 to 1.0.0", ALONE), 1, 0),
        (_pull(f"Bump {RUFF}", ALONE), 1, 1),
        (_pull(f"Bump {RUFF} from v0.16.0 to 0.17.8", ALONE, "2026-12-23T23:59:59Z"), 0, 0),
        (_pull("Bump ruff from 0.17.7 to 0.17.8", "dependabot/uv/ruff-0.17.8"), 0, 0),
        (
            _pull(
                "Bump https://github.com/pre-commit/pre-commit-hooks from v6.0.0 to 6.1.0",
                "dependabot/pre_commit/https-/github.com/pre-commit/pre-commit-hooks-6.1.0",
            ),
            0,
            0,
        ),
    ],
)
def test_readings_count_the_bumps_and_the_minor_ones_left_out(pull, bumps, outside):
    assert hook_bumps.readings([pull], SINCE) == {
        "hook_bump_prs": bumps,
        "minor_bumps_outside_the_group": outside,
    }


def test_main_prints_each_measure_on_a_line(monkeypatch, capsys):
    pulls = json.dumps([_pull(f"Bump {RUFF} from v0.16.0 to 0.17.8", ALONE)])
    monkeypatch.setattr(
        hook_bumps.subprocess,
        "run",
        lambda argv, **_: subprocess.CompletedProcess(argv, 0, stdout=pulls),
    )
    monkeypatch.setattr("sys.argv", ["hook_bumps.py", "--since", SINCE])
    hook_bumps.main()
    assert capsys.readouterr().out == "hook_bump_prs = 1\nminor_bumps_outside_the_group = 1\n"
