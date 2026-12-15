"""The platform `scripts/lint-all.py` has mypy check for."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "lint-all.py"


@pytest.fixture(scope="module")
def lint_all():
    spec = importlib.util.spec_from_file_location("lint_all", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mypy_checks_the_platform_this_project_runs_on(lint_all):
    """The overlays call `ctypes.windll`, which the Linux stubs do not have."""
    assert lint_all.MYPY_PLATFORM == "win32"


@pytest.mark.parametrize(
    ("text", "platform"),
    [
        ('[tool.mypy]\nplatform = "win32"\n', "win32"),
        ("[tool.mypy]\nwarn_unused_ignores = true\n", "linux"),
        ("", "linux"),
    ],
)
def test_mypy_platform_is_the_declared_one_or_the_gates(lint_all, tmp_path, text, platform):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(text, encoding="utf-8")
    assert lint_all.mypy_platform(pyproject) == platform


def test_mypy_platform_without_a_pyproject_is_the_gates(lint_all, tmp_path):
    assert lint_all.mypy_platform(tmp_path / "pyproject.toml") == "linux"
