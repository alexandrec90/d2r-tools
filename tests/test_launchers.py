"""The programs Startup apps names the tools by (`d2r_tools/launchers.py`), csc faked."""

import subprocess
from pathlib import Path

import pytest

from d2r_tools import launchers

PYTHONW = Path(r"C:\checkout\.venv\Scripts\pythonw.exe")


class FakeCsc:
    """Writes the program it is asked for, then exits `code`."""

    def __init__(self, code=0):
        self.code = code
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        out = next(a for a in argv if a.startswith("/out:")).removeprefix("/out:")
        Path(out).write_bytes(b"MZ")
        return subprocess.CompletedProcess(argv, self.code, "error CS1002", "")


@pytest.fixture(autouse=True)
def local_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


@pytest.mark.parametrize("launcher", launchers.LAUNCHERS)
def test_each_tool_has_its_title_module_and_icon(launcher):
    text = launchers.source(launcher, PYTHONW)
    assert f'AssemblyTitle("{launcher.title}")' in text
    assert f'"-m {launcher.module}"' in text and f'@"{PYTHONW}"' in text
    assert (launchers.ICONS / launcher.icon).read_bytes()[:4] == b"\x00\x00\x01\x00"  # an .ico


def test_a_launcher_passes_its_arguments_on():
    """Pointer Link's entry gives the other PC's address."""
    text = launchers.source(launchers.Launcher("T", "pkg.tool", "t.ico"), PYTHONW)
    assert r'line += " \"" + arg + "\"";' in text


def test_exe_path_is_outside_the_venv(tmp_path):
    assert launchers.folder() == tmp_path / "D2R Tools"
    assert launchers.exe_path(launchers.TRACKER) == tmp_path / "D2R Tools" / "D2R Run Tracker.exe"


def test_build_compiles_with_the_icon_once_until_something_changes():
    csc = FakeCsc()
    assert launchers.build(launchers.TRACKER, PYTHONW, csc) == ""
    assert launchers.build(launchers.TRACKER, PYTHONW, csc) == ""
    assert len(csc.calls) == 1
    assert f"/win32icon:{launchers.ICONS / 'run-tracker.ico'}" in csc.calls[0]
    assert launchers.build(launchers.TRACKER, Path(r"D:\moved\pythonw.exe"), csc) == ""
    assert len(csc.calls) == 2


def test_a_failed_build_says_why_and_is_tried_again():
    csc = FakeCsc(code=1)
    assert "error CS1002" in launchers.build(launchers.POINTER, PYTHONW, csc)
    launchers.build(launchers.POINTER, PYTHONW, csc)
    assert len(csc.calls) == 2


def test_no_compiler_is_a_reason_not_a_crash():
    def missing(argv, **kwargs):
        raise FileNotFoundError("csc.exe")

    assert "could not start" in launchers.build(launchers.POINTER, PYTHONW, missing)
