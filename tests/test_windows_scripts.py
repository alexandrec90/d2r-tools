"""The PowerShell scripts under `windows/`: each one parses."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = sorted((Path(__file__).resolve().parents[1] / "windows").glob("*.ps1"))

PARSE = (
    "$errors = $null; "
    "[System.Management.Automation.Language.Parser]::ParseFile($env:SCRIPT_TO_PARSE,"
    " [ref]$null, [ref]$errors) | Out-Null; "
    "$errors | ForEach-Object { $_.Message }; "
    "exit $errors.Count"
)


def test_every_script_is_here():
    names = ["d2r-lag.ps1", "d2r-report.ps1", "name-startup-entry.ps1"]
    assert [p.name for p in SCRIPTS] == names


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_each_script_parses(script):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    assert shell, "neither pwsh nor powershell is on PATH"
    # The path goes by environment: `-Command` would read a further argument as code.
    done = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", PARSE],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={**os.environ, "SCRIPT_TO_PARSE": str(script)},
    )
    assert done.returncode == 0, done.stdout + done.stderr
