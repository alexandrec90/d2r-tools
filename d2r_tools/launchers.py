"""The small programs Windows' Startup apps list shows for the two tools.

That list labels an entry with its program's own title and icon, so a tool started by
pythonw.exe is one more nameless Python there. `scripts/deploy.py` builds one program per
tool with the C# compiler Windows carries; each starts its tool from the checkout's `.venv`,
passes its arguments on, and exits. They live outside the `.venv`, which is rebuilt at times.
Stdlib only.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
ICONS = Path(__file__).resolve().parent / "icons"
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
NAME_ENTRY = Path(__file__).resolve().parents[1] / "windows" / "name-startup-entry.ps1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


@dataclass(frozen=True)
class Launcher:
    title: str  # what Startup apps shows
    module: str
    icon: str  # the tool's tray picture, a file in `icons/`


TRACKER = Launcher("D2R Run Tracker", "d2r_tools.run_tracker", "run-tracker.ico")
POINTER = Launcher("Pointer Link", "d2r_tools.pointer_link", "pointer-link.ico")
LAUNCHERS = (TRACKER, POINTER)


def folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "D2R Tools"


def exe_path(launcher: Launcher) -> Path:
    return folder() / f"{launcher.title}.exe"


def source(launcher: Launcher, pythonw: Path) -> str:
    """C# that starts the tool with whatever arguments it was given."""
    return f"""[assembly: System.Reflection.AssemblyTitle("{launcher.title}")]
static class Launcher {{
    static void Main(string[] args) {{
        string line = "-m {launcher.module}";
        foreach (string arg in args) line += " \\"" + arg + "\\"";
        var start = new System.Diagnostics.ProcessStartInfo(@"{pythonw}", line);
        start.UseShellExecute = false;
        System.Diagnostics.Process.Start(start);
    }}
}}
"""


def build(launcher: Launcher, pythonw: Path, runner: Runner = subprocess.run) -> str:
    """ "" once the launcher is built, or already was from the same source; else why not."""
    exe, icon = exe_path(launcher), ICONS / launcher.icon
    text = source(launcher, pythonw)
    want = hashlib.sha256(text.encode() + icon.read_bytes()).hexdigest()
    stamp = exe.with_suffix(".sha256")
    if exe.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == want:
        return ""
    exe.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        cs = Path(td) / "launcher.cs"
        cs.write_text(text, encoding="utf-8-sig")
        try:
            done = runner(
                [
                    str(CSC),
                    "/nologo",
                    "/target:winexe",
                    f"/win32icon:{icon}",
                    f"/out:{exe}",
                    str(cs),
                ],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                creationflags=NO_WINDOW,
            )
        except OSError as error:
            return f"the C# compiler could not start: {error}"
    if done.returncode != 0:
        return f"building {exe.name} failed: {done.stdout}{done.stderr}"
    stamp.write_text(want, encoding="utf-8")
    return ""


def name_entries(launcher: Launcher, runner: Runner = subprocess.run) -> tuple[str, str]:
    """`(why not, what changed)` for pointing the startup entries that still run this tool
    through Python at its own program (`windows/name-startup-entry.ps1`)."""
    argv = [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    argv += ["-File", str(NAME_ENTRY), "-Module", launcher.module]
    argv += ["-Program", str(exe_path(launcher))]
    try:
        done = runner(
            argv,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=NO_WINDOW,
        )
    except OSError as error:
        return f"PowerShell could not start: {error}", ""
    if done.returncode != 0:
        return f"naming {launcher.title} failed: {done.stdout}{done.stderr}", ""
    return "", ", ".join(done.stdout.splitlines())
