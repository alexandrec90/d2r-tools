"""The startup entries both tools already have: named by a deploy (`launchers.name_entries`),
and counted by `checks/startup_entries.py`."""

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from d2r_tools import launchers

SCRIPT = Path(__file__).resolve().parent.parent / "checks" / "startup_entries.py"
_spec = importlib.util.spec_from_file_location("startup_entries", SCRIPT)
assert _spec
assert _spec.loader
startup_entries = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(startup_entries)

PYTHONW = r"C:\checkout\.venv\Scripts\pythonw.exe"


# --- naming them ------------------------------------------------------------------------


def _answer(code, out="", err=""):
    return lambda argv, **kwargs: subprocess.CompletedProcess(argv, code, out, err)


def test_name_entries_says_what_it_changed_or_why_not():
    named = launchers.name_entries(launchers.POINTER, _answer(0, "named A\r\nnamed B\r\n"))
    assert named == ("", "named A, named B")
    assert launchers.name_entries(launchers.POINTER, _answer(0)) == ("", "")
    why, changed = launchers.name_entries(launchers.POINTER, _answer(1, "", "denied"))
    assert "denied" in why and changed == ""


def test_no_powershell_is_a_reason_not_a_crash():
    def missing(argv, **kwargs):
        raise FileNotFoundError("powershell")

    assert "could not start" in launchers.name_entries(launchers.POINTER, missing)[0]


def _powershell(code, **env):
    done = subprocess.run(
        [launchers.POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        env={**os.environ, **env},
    )
    return done.stdout.strip()


@pytest.mark.local
def test_real_entries_are_named_and_keep_their_name_and_arguments(tmp_path, monkeypatch):
    """A Run key and a Startup folder of the test's own, never the owner's."""
    import winreg

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    key = r"Software\D2RToolsStartupTest"
    lnk = tmp_path / "Pointer Link.lnk"
    other = r'"C:\other\pythonw.exe" -m d2r_tools.run_tracker_two'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as made:
        old = f'"{PYTHONW}" -m d2r_tools.run_tracker'
        winreg.SetValueEx(made, "D2RunTracker", 0, winreg.REG_SZ, old)
        winreg.SetValueEx(made, "Other", 0, winreg.REG_SZ, other)
    link = "$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); "
    arguments = "$l.Arguments = '-m d2r_tools.pointer_link 10.0.0.2 #ff00ff'; $l.Save()"
    _powershell(f"{link}$l.TargetPath = '{PYTHONW}'; {arguments}", LNK=str(lnk))

    def here(argv, **kwargs):
        extra = ["-RunKey", rf"HKCU:\{key}", "-Startup", str(tmp_path)]
        return subprocess.run([*argv, *extra], **kwargs)

    try:
        said = [launchers.name_entries(one, here) for one in launchers.LAUNCHERS]
        again = [launchers.name_entries(one, here) for one in launchers.LAUNCHERS]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as made:
            values = [winreg.QueryValueEx(made, name)[0] for name in ("D2RunTracker", "Other")]
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    assert said == [("", "named D2RunTracker"), ("", "named Pointer Link.lnk")]
    assert again == [("", ""), ("", "")]
    assert values == [f'"{launchers.exe_path(launchers.TRACKER)}"', other]
    shown = _powershell(f"{link}$l.TargetPath; $l.Arguments", LNK=str(lnk)).splitlines()
    # A shortcut may store the short (8.3) spelling of the temporary folder.
    assert Path(shown[0]).name == "Pointer Link.exe"
    assert shown[1] == "10.0.0.2 #ff00ff"


# --- counting them ----------------------------------------------------------------------


def _entry(title, program, command=""):
    return {"name": "x", "title": title, "program": str(program), "command": command}


def test_entries_run_by_python_are_the_symptom():
    entries = [
        _entry("Python", PYTHONW, f'"{PYTHONW}" -m d2r_tools.run_tracker'),
        _entry("Python", PYTHONW, f"{PYTHONW} -m d2r_tools.pointer_link 10.0.0.2"),
        _entry("Google Drive", r"C:\GoogleDriveFS.exe"),
    ]
    assert startup_entries.readings(entries) == {
        "tools_with_their_own_name": 0,
        "tools_with_their_own_icon": 0,
        "entries_shown_as_something_else": 2,
    }


def test_named_programs_count_and_their_icon_is_read(tmp_path):
    tracker, pointer = tmp_path / "D2R Run Tracker.exe", tmp_path / "Pointer Link.exe"
    icon = (launchers.ICONS / launchers.TRACKER.icon).read_bytes()
    tracker.write_bytes(b"MZ" + startup_entries.largest_picture(icon))
    pointer.write_bytes(b"MZ, and no picture")
    entries = [_entry("D2R Run Tracker", tracker), _entry("Pointer Link", pointer)]
    assert startup_entries.readings(entries) == {
        "tools_with_their_own_name": 2,
        "tools_with_their_own_icon": 1,
        "entries_shown_as_something_else": 0,
    }


def test_an_entry_whose_program_is_gone_is_not_named(tmp_path):
    entries = [_entry("", tmp_path / "Pointer Link.exe")]
    assert startup_entries.readings(entries)["entries_shown_as_something_else"] == 1


def test_the_checks_tools_are_the_launchers():
    told = {one.title: (one.module, one.icon) for one in launchers.LAUNCHERS}
    assert told == startup_entries.TOOLS


@pytest.mark.parametrize(("name", "on"), [("D2RunTracker", 1), ("Pointer Link.lnk", 0)])
def test_the_switch_is_the_trackers_own(monkeypatch, capsys, name, on):
    rows = [{**_entry("t", "p.exe"), "name": name}]
    monkeypatch.setattr(startup_entries, "list_entries", lambda: rows)
    monkeypatch.setattr("sys.argv", ["startup_entries.py", "--switch"])
    startup_entries.main()
    assert capsys.readouterr().out == f"on = {on}\n"


def test_list_entries_reads_powershells_json(monkeypatch):
    rows = [_entry("t", "p.exe")]
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, json.dumps(rows), ""),
    )
    assert startup_entries.list_entries() == rows
