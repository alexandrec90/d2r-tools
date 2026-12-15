"""The pytest command `scripts/e2e.py` runs the end-to-end tiers with."""

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "e2e.py"


def load(monkeypatch):
    spec = importlib.util.spec_from_file_location("e2e_under_test", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # its dataclasses look themselves up
    spec.loader.exec_module(module)
    return module


def test_pytest_argv_leaves_the_file_descriptors_to_tk(monkeypatch, tmp_path):
    """Captured, they made a second `Tk()` in one process fail at random."""
    argv = load(monkeypatch).pytest_argv(tmp_path / "r.xml", ["tests/test_windows_ui.py"], "local")
    assert "--capture=sys" in argv
    assert argv[argv.index("tests/test_windows_ui.py") + 1 :][:2] == ["-m", "local"]
    assert f"--junitxml={tmp_path / 'r.xml'}" in argv
