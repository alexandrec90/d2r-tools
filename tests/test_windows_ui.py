"""The Windows halves of both tools, on a real desktop (`d2r_tools/run_tracker.py`,
`d2r_tools/pointer_link.py`).

Marked `local`: they need Tk, the tray and user32, so each imports its module inside the
test. None may disturb a copy the owner has running: no hotkey is registered, the startup
entry is never written, the data folder is a temporary one, and the tracker starts "off",
which keeps its window hidden.

Run them with `scripts/e2e.py`, or add `--capture=sys`: under pytest's default capture a
second `Tk()` in one process fails at random.
"""

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.local


class FakeTray:
    def __init__(self, q, enabled):
        self.enabled = enabled

    def set_enabled(self, on):
        self.enabled = on

    def remove(self):
        self.enabled = None


@pytest.fixture
def tracker(monkeypatch, tmp_path):
    from d2r_tools import run_store, run_tracker

    monkeypatch.setattr(run_store, "RUNS_CSV", tmp_path / "runs.csv")
    monkeypatch.setattr(run_store, "DROPS_CSV", tmp_path / "drops.csv")
    monkeypatch.setattr(run_store, "SETTINGS", tmp_path / "settings.json")
    run_store.SETTINGS.write_text(json.dumps({"area": "Cows", "enabled": False, "startup": False}))
    return run_tracker


def test_the_overlay_saves_a_run_and_its_settings(tracker, monkeypatch):
    monkeypatch.setattr(tracker, "Tray", FakeTray)
    app = tracker.App()
    assert tracker.toplevel_hwnd(app.root) == app.hwnd
    app.handle("next", None)
    app.handle("stop", None)
    app.handle("area+", None)
    app.render()
    app.quit()
    assert [r["area"] for r in tracker.read_csv(tracker.run_store.RUNS_CSV)] == ["Cows"]
    assert json.loads(tracker.run_store.SETTINGS.read_text())["area"] == "Travincal"


def test_history_edits_and_deletes_a_saved_run(tracker, monkeypatch):
    monkeypatch.setattr(tracker, "Tray", FakeTray)
    app = tracker.App()
    app.handle("next", None)
    app.handle("stop", None)
    history = tracker.History(app)
    (row,) = tracker.read_csv(tracker.run_store.RUNS_CSV)
    history.save(row, {"area": "Baal", "seconds": "70.0"})
    (row,) = tracker.read_csv(tracker.run_store.RUNS_CSV)
    assert (row["area"], row["seconds"]) == ("Baal", "70.0")
    history.save(row, None)
    assert tracker.read_csv(tracker.run_store.RUNS_CSV) == []
    app.quit()


def test_the_drop_popup_logs_the_pick_or_the_text_as_typed(tracker, monkeypatch):
    monkeypatch.setattr(tracker, "Tray", FakeTray)
    monkeypatch.setattr(tracker, "force_foreground", lambda hwnd: None)  # leave the focus be
    monkeypatch.setattr(tracker.tk.Entry, "focus_force", lambda entry: None)
    app = tracker.App()

    def open_with(text):
        app.handle("drop", None)
        assert isinstance(app.popup, tracker.DropPopup)
        app.popup.prev = None
        app.popup.text.set(text)
        return app.popup

    popup = open_with("ber")
    app.handle("drop", None)
    assert app.popup is popup, "a second press opens no second popup"
    assert popup.found.get(0, "end")[:2] == ("Ber Rune", "Berserker Axe")
    popup.move(1)
    popup.accept()
    assert app.popup is None
    open_with("ber").accept(exact=True)
    open_with("jah").close()
    open_with("jah")
    app.set_enabled(False)  # switching off drops an open popup
    assert app.popup is None
    drops = tracker.read_csv(tracker.run_store.DROPS_CSV)
    assert [d["item"] for d in drops] == ["Berserker Axe", "ber"]
    app.quit()


def test_the_tray_icon_comes_up_without_hotkeys_when_off(tracker, monkeypatch):
    monkeypatch.setattr(tracker.Tray, "CLASS", "D2RunTrackerTrayTest")  # never the live one
    q = queue.Queue()
    tray = tracker.Tray(q, enabled=False)
    assert tray.hwnd
    assert q.get(timeout=5) == ("_registered", [])
    tray.remove()


def test_the_startup_entry_names_the_tracker_where_its_program_is_installed(
    tracker, monkeypatch, tmp_path
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(tracker.sys, "executable", str(tmp_path / "python.exe"))
    pythonw = tmp_path / "pythonw.exe"
    assert tracker.startup_command() == f'"{pythonw}" -m d2r_tools.run_tracker'
    named = tmp_path / "D2R Tools" / "D2R Run Tracker.exe"
    named.parent.mkdir()
    named.write_bytes(b"")
    assert tracker.startup_command() == f'"{named}"'


def test_tracker_icons_key_names_and_startup_state(tracker):
    assert tracker.make_icon(True)
    assert tracker.make_icon(False)
    assert tracker.key_name(*tracker.HOTKEYS["next"]) == "Ctrl+Alt+N"
    assert tracker.key_name(*tracker.HOTKEYS["keys"]) == "Ctrl+Alt+?"
    assert tracker.startup_enabled() in (True, False)


def test_the_startup_entry_is_written_and_removed(tracker, monkeypatch):
    import winreg

    key = r"Software\D2RunTrackerTest"  # never the real Run key
    monkeypatch.setattr(tracker, "RUN_KEY", key)
    winreg.CloseKey(winreg.CreateKey(winreg.HKEY_CURRENT_USER, key))
    try:
        tracker.set_startup(True)
        assert tracker.startup_enabled()
        tracker.set_startup(False)
        tracker.set_startup(False)  # already off: no error
        assert not tracker.startup_enabled()
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


def test_a_popup_borrows_the_games_input_queue_and_gives_it_back(tracker, monkeypatch):
    calls = []

    class FakeUser32:
        def GetForegroundWindow(self):
            return 1

        def GetWindowThreadProcessId(self, hwnd, pid):
            return -1  # another program's thread

        def AttachThreadInput(self, me, other, on):
            calls.append(("attach", on))

        def SetForegroundWindow(self, hwnd):
            calls.append(("front", hwnd))

    monkeypatch.setattr(tracker, "user32", FakeUser32())
    tracker.force_foreground(7)
    assert calls == [("attach", True), ("front", 7), ("attach", False)]


def test_the_win32_structures_have_the_sizes_windows_checks(tracker):
    import ctypes

    assert ctypes.sizeof(tracker.NOTIFYICONDATAW()) == 976  # 64-bit NOTIFYICONDATAW
    assert ctypes.sizeof(tracker.WNDCLASSW()) == 72


def test_the_pointer_tray_toggles_and_quits(monkeypatch):
    from d2r_tools import pointer_link

    class FakeIcon:
        def __init__(self, name, icon, title, menu):
            self.icon, self.title, self.menu = icon, title, menu
            self.stopped = False

        def run(self):
            pass

        def update_menu(self):
            pass

        def stop(self):
            self.stopped = True

    monkeypatch.setattr(pointer_link.pystray, "Icon", FakeIcon)
    state, quits = {"on": False}, []
    icon = pointer_link.start_tray(state, "#ff00ff", lambda: quits.append(True))
    toggle, leave = icon.menu.items
    toggle(icon)
    assert state["on"]
    assert icon.title == "Pointer Link: on"
    leave(icon)
    assert icon.stopped
    assert quits == [True]


def test_every_pointer_tray_image_is_drawn():
    from d2r_tools import pointer_link

    on, off = (pointer_link.tray_image("#ff00ff", state) for state in (True, False))
    assert on.size == off.size == (64, 64)
    assert on.tobytes() != off.tobytes()


def test_the_pointer_crosses_a_real_socket(monkeypatch):
    from d2r_tools import pointer_link

    inbox = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    inbox.bind(("127.0.0.1", 0))
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    monkeypatch.setattr(pointer_link, "PORT", inbox.getsockname()[1])
    state = {"pos": None, "t": 0.0}
    for target, args in (
        (pointer_link.receiver, (inbox, "127.0.0.1", state)),
        (pointer_link.sender, (out, "127.0.0.1")),
    ):
        threading.Thread(target=target, args=args, daemon=True).start()
    deadline = time.monotonic() + 5
    while state["pos"] is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert state["pos"] is not None
    assert all(side > 0 for side in pointer_link.screen_size())


def test_stop_running_forgets_a_pid_that_is_not_ours_to_kill(tmp_path):
    from d2r_tools import pointer_link

    path = tmp_path / "x.pid"
    pointer_link.stop_running(path)  # nothing recorded: nothing to do
    bystander = subprocess.Popen([os.environ["COMSPEC"], "/c", "pause"], stdin=subprocess.PIPE)
    path.write_text(str(bystander.pid))
    pointer_link.stop_running(path)
    assert bystander.poll() is None, "only a pythonw.exe may be ended"
    assert not path.exists()
    bystander.communicate(b"\n", timeout=10)


@pytest.mark.parametrize("module", ["run_tracker", "pointer_link"])
def test_each_tool_starts_by_module_name(module):
    """What the startup entry runs: the module must resolve from any folder."""
    code = f"import d2r_tools.{module} as m; assert callable(m.main)"
    subprocess.run(
        [sys.executable, "-c", code], check=True, cwd=os.environ["SYSTEMROOT"], timeout=60
    )
