"""The Python version is written in several files; `.devkit.toml` is the one they follow."""

import re
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _toml(name: str) -> dict:
    return tomllib.loads((REPO_ROOT / name).read_text(encoding="utf-8"))


PINNED = _toml(".devkit.toml")["python"]["version"]


@pytest.mark.parametrize(
    ("path", "pattern"),
    [
        (".github/workflows/pr-gate.yml", r'python-version: "([\d.]+)"'),
        (".github/workflows/nightly.yml", r'python-version: "([\d.]+)"'),
        (".github/actions/setup-python-env/action.yml", r'default: "([\d.]+)"'),
        ("CLAUDE.md", r"\| Python ([\d.]+) \|"),
    ],
)
def test_every_version_literal_is_the_pinned_one(path: str, pattern: str):
    found = re.findall(pattern, (REPO_ROOT / path).read_text(encoding="utf-8"))
    assert found, f"{path} names no Python version"
    assert set(found) == {PINNED}


def test_the_type_checker_and_linter_target_the_pinned_version():
    assert _toml("pyproject.toml")["tool"]["mypy"]["python_version"] == PINNED
    assert _toml("ruff.toml")["target-version"] == "py" + PINNED.replace(".", "")


def test_the_package_is_formatted_for_its_floor_not_the_pin():
    """A newer target lets the formatter write syntax the floor's interpreter rejects."""
    floor = _toml("pyproject.toml")["project"]["requires-python"].removeprefix(">=")
    targets = _toml("ruff.toml")["per-file-target-version"]
    assert targets["d2r_tools/**/*.py"] == "py" + floor.replace(".", "")


def _hooks_entry() -> str:
    text = (REPO_ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
    entries = re.split(r"^  - package-ecosystem: ", text, flags=re.M)[1:]
    hooks = [entry for entry in entries if entry.startswith("pre-commit\n")]
    assert len(hooks) == 1
    return hooks[0]


def test_dependabot_moves_the_hooks_but_not_devkits_own_rev():
    assert '- dependency-name: "*devkit*"' in _hooks_entry()


def test_dependabot_groups_the_hooks_by_name():
    """`update-types` matches no rev that starts with `v`, so #22 came outside the group. A
    hook left out by name has its minors come alone too."""
    group = _hooks_entry().partition("groups:")[2]
    assert "update-types:" not in group
    assert "exclude-patterns:" not in group
    assert re.search(r'^ +patterns:\n +- "\*"$', group, flags=re.M)
