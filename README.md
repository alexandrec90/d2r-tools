# D2R Tools

Small Windows companions for Diablo II Resurrected: run tracker overlay, two-PC pointer link, lag logger

None of them reads or changes the game: no memory access, no injection, no simulated input.
Windows only.

| Tool | Run it | What it does |
| --- | --- | --- |
| Run Tracker | `uv run d2r-run-tracker` | Always-on-top overlay with a run timer, averages, records and a drop log |
| Pointer Link | `uv run pointer-link <other-pc-ip> [color]` | Shows another PC's mouse pointer on this screen as a ring |
| Lag logger | `windows/d2r-lag.ps1`, `windows/d2r-report.ps1` | Samples latency every second while the game runs, then sums up each session |

## Run Tracker

Global hotkeys drive it. `Ctrl+Alt+N` ends the current run and starts the next,
`Ctrl+Alt+D` logs a drop, and `Ctrl+Alt+?` lists the rest. The tray icon turns it on and off.

- Runs, drops and settings are kept in `Documents\D2RunTracker`. Set `D2R_TRACKER_DIR` to
  use another folder.
- It adds itself to Windows startup on first launch. Untick "Launch at startup" in the tray
  menu to stop that, or switch it off in Windows' Startup apps.
- `scripts/deploy.py` builds `%LOCALAPPDATA%\D2R Tools\D2R Run Tracker.exe` and
  `Pointer Link.exe`, which give both tools their name and icon in Startup apps, and points
  the startup entries you already have at them.
- The game has to run windowed or borderless for the overlay to show on top.

## Pointer Link

Run it on both PCs, each given the other's IP address. Left-click the tray icon to show or
hide the other PC's pointer, which starts hidden. `pointer-link --stop` ends it, and
starting it again replaces the running copy.

It sends the pointer position, and nothing else, over UDP port 47123, unencrypted. It
ignores packets from any other address. Use it on a LAN or a VPN.

## Lag logger

`d2r-lag.ps1` exits at once unless `D2R.exe` is running, so schedule it every minute as
SYSTEM. It writes `C:\ProgramData\netlog\d2r-YYYY-MM-DD.csv`. `-Router` sets your router's
address. To read the result:

```powershell
powershell -NoProfile -File windows\d2r-report.ps1 -Days 1 -SpikeMs 150
```

## Development

Generated from [devkit](https://github.com/alexandrec90/devkit)'s project
template. The agent harness in `scripts/hooks/` is vendored from there — see
`CLAUDE.md`, "Vendored agent harness".

### Quick start

```bash
uv sync --all-extras          # creates .venv from the committed uv.lock
# no uv? pip install -e ".[dev]" works, but resolves fresh instead of from the lock
pytest
```

From devkit's checkout, `python scripts/devkit_project.py --project d2r-tools <action>`
runs any shared action here (`--help` names them), with its failure kept under `logs/`.


## Layout

```text
d2r_tools/               the two Python tools; the *_store and *_protocol modules hold the logic
windows/                 the PowerShell lag logger and report
tests/                   tests; the ones marked `local` need a Windows desktop
scripts/                 project scripts (Python, each with tests)
scripts/hooks/           vendored agent harness — edit upstream in devkit
.devkit.toml      the per-project harness seam (NOT vendored)
```

## CI

`.github/workflows/pr-gate.yml` runs lint, tests, and the harness drift check on
every PR. The drift check is only meaningful when it can see devkit — if it prints
"nothing to do (skipping)", the gate is inert and the wiring needs fixing. Locally,
where `DEVKIT_DIR` is usually unset, `pre-commit run devkit-drift --all-files` is the
same check against the devkit rev pinned in `.pre-commit-config.yaml`.

`.github/dependabot.yml` opens weekly dependency PRs, and
`.github/workflows/dependabot-automerge.yml` merges every one of them once the gate
passes, majors included: the gate is the review, so keep it covering what you care
about. To hold one bump back, close it or comment `@dependabot ignore this major
version`: a removed `automerge` label comes back on Dependabot's next rebase.

That auto-merge workflow is **vendored** from devkit, so `sync-devkit.py --check`
compares it byte-for-byte and editing it here shows up as drift. Keep the gate's title
`PR Gate`: the auto-merge workflow waits on it by name, and a rename makes the merge job
inert without turning anything red.

`.github/actions/setup-python-env/` is **yours**, by contrast. devkit shipped it through
that same channel for one release and pulled it back out when two projects turned out to
install in ways `uv sync` cannot express, so it now arrives from `templates/` as a
one-shot copy: nothing compares it, and rewriting its steps to match how this project
installs is the supported move rather than drift. What owning it costs is the other
direction — later devkit fixes to that file never reach here.
