#!/usr/bin/env python3
"""Count the startup entries of the two tools that Windows shows by the tool's name and icon.

Run by `checks/startup-entries-are-named.toml`, under the machine's Python: stdlib only.
An entry is a value of the user's `Run` key or a shortcut in their Startup folder. Each is
read with the title of the program it starts, which is the name Startup apps shows.

Usage:
    python checks/startup_entries.py            # the measures
    python checks/startup_entries.py --switch   # whether the tracker launches at startup
"""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
from pathlib import Path

ICONS = Path(__file__).resolve().parent.parent / "d2r_tools" / "icons"
# title: (the module its tool runs, its tray picture)
TOOLS = {
    "D2R Run Tracker": ("d2r_tools.run_tracker", "run-tracker.ico"),
    "Pointer Link": ("d2r_tools.pointer_link", "pointer-link.ico"),
}
TRACKER_VALUE = "D2RunTracker"

LIST = r"""
$ErrorActionPreference = 'Stop'
$found = @()
$run = Get-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
foreach ($name in $run.GetValueNames()) {
    $command = [string]$run.GetValue($name)
    $program = if ($command -match '^\s*"([^"]+)"') { $Matches[1] } else { ($command -split '\s+-')[0] }
    $found += @{ name = $name; program = $program; command = $command }
}
$shell = New-Object -ComObject WScript.Shell
foreach ($file in Get-ChildItem ([Environment]::GetFolderPath('Startup')) -Filter *.lnk) {
    $link = $shell.CreateShortcut($file.FullName)
    $found += @{ name = $file.Name; program = $link.TargetPath
                 command = $link.TargetPath + ' ' + $link.Arguments }
}
foreach ($entry in $found) {
    $entry.title = ''
    if ($entry.program -and (Test-Path -LiteralPath $entry.program)) {
        $entry.title = [string](Get-Item -LiteralPath $entry.program).VersionInfo.FileDescription
    }
}
ConvertTo-Json -Compress @($found)
"""


def list_entries() -> list[dict[str, str]]:
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", "-"],
        input=LIST + "\n",
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(done.stdout)


def largest_picture(ico: bytes) -> bytes:
    """The biggest image of an .ico file. A program's icon holds the same bytes."""
    count = struct.unpack_from("<H", ico, 4)[0]
    images = [struct.unpack_from("<II", ico, 6 + 16 * i + 8) for i in range(count)]
    size, offset = max(images)
    return ico[offset : offset + size]


def has_icon(program: Path, ico: Path) -> bool:
    return program.is_file() and largest_picture(ico.read_bytes()) in program.read_bytes()


def readings(entries: list[dict[str, str]], icons: Path = ICONS) -> dict[str, int]:
    """Every measure, from `list_entries` rows."""
    named: set[str] = set()
    pictured: set[str] = set()
    other = 0
    for entry in entries:
        for title, (module, icon) in TOOLS.items():
            if entry["title"] == title:
                named.add(title)
                if has_icon(Path(entry["program"]), icons / icon):
                    pictured.add(title)
            elif module in entry["command"] or Path(entry["program"]).stem == title:
                other += 1
    return {
        "tools_with_their_own_name": len(named),
        "tools_with_their_own_icon": len(pictured),
        "entries_shown_as_something_else": other,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--switch", action="store_true", help="print only the owner's switch")
    args = parser.parse_args()
    entries = list_entries()
    if args.switch:
        print(f"on = {int(any(entry['name'] == TRACKER_VALUE for entry in entries))}")
        return
    for entry in entries:
        print(f"# {entry['name']}: shown as {entry['title']!r}")
    for name, value in readings(entries).items():
        print(f"{name} = {value}")


if __name__ == "__main__":
    main()
