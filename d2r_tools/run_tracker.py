"""D2R Run Tracker - minimalist always-on-top overlay driven by global hotkeys.

It never touches the game: no memory reading, no injection, no simulated input.
It only registers ordinary Windows hotkeys (RegisterHotKey, same API media-key
apps use) and draws its own small click-through window on top.

Data is appended to runs.csv / drops.csv in the folder `run_store.data_dir` names.

A tray icon turns the tracker on/off (left click) and holds the menu (right
click). Off = overlay hidden and hotkeys released. The on/off state is restored
on the next launch, and the app adds itself to Windows startup by default.
"""

import contextlib
import ctypes
import ctypes.wintypes as wt
import json
import queue
import statistics
import struct
import sys
import threading
import time
import tkinter as tk
import winreg
from pathlib import Path

from d2r_tools import launchers, run_store
from d2r_tools.run_store import (
    AREAS,
    MIN_RECORD_SECONDS,
    Tracker,
    fmt,
    match_area,
    match_items,
    parse_time,
    read_csv,
    write_csv,
)

# ----------------------------------------------------------------- config ---
MOD_ALT, MOD_CTRL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
CA = MOD_CTRL | MOD_ALT
# action: (modifiers, virtual key). Change keys here if one clashes with your binds.
HOTKEYS = {
    "next": (CA, ord("N")),  # end current run, start next one
    "stop": (CA, ord("S")),  # end current run, go idle
    "pause": (CA, ord("P")),  # pause / resume timer
    "discard": (CA, ord("X")),  # throw away current run (not saved)
    "drop": (CA, ord("D")),  # log a drop
    "undo": (CA, ord("Z")),  # remove last logged drop
    "area+": (CA, ord("A")),  # next area
    "area-": (CA | MOD_SHIFT, ord("A")),  # previous area
    "detail": (CA, ord("T")),  # toggle expanded stats
    "move": (CA, ord("M")),  # move overlay to next spot
    "edit": (CA, ord("E")),  # mouse mode: drag overlay, pick area, delete runs/drops
    "hide": (CA, ord("H")),  # hide / show overlay
    "quit": (CA, ord("Q")),  # quit (unfinished run not saved)
    "keys": (CA | MOD_SHIFT, 0xBF),  # Ctrl+Alt+? : show / hide this list
    "keys2": (CA, 0xBF),  # Ctrl+Alt+/ works too (same key, no Shift)
}
HELP = {
    "next": "next run",
    "stop": "stop",
    "pause": "pause / resume",
    "discard": "discard run",
    "drop": "log drop",
    "undo": "undo drop",
    "area+": "next area",
    "area-": "prev area",
    "detail": "more stats",
    "move": "move overlay",
    "edit": "mouse mode (drag / click)",
    "hide": "hide overlay",
    "quit": "quit",
    "keys": "this list",
}


def key_name(mods, vk):
    parts = [
        n for bit, n in ((MOD_CTRL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift")) if mods & bit
    ]
    key = {0xBF: "/"}.get(vk, chr(vk))
    if key == "/" and mods & MOD_SHIFT:
        parts.remove("Shift")
        key = "?"
    return "+".join([*parts, key])


OPACITY = 0.82
FONT = "Segoe UI"
BG, FG, DIM, GOLD, GREEN, RED = "#101010", "#e6e6e6", "#8a8a8a", "#c8a86a", "#7fd17f", "#e07070"

RUNES = (
    "El Eld Tir Nef Eth Ith Tal Ral Ort Thul Amn Sol Shael Dol Hel Io Lum Ko "
    "Fal Lem Pul Um Mal Ist Gul Vex Ohm Lo Sur Ber Jah Cham Zod"
).split()
ITEMS = [f"{r} Rune" for r in RUNES] + [
    "Harlequin Crest (Shako)",
    "Griffon's Eye",
    "Crown of Ages",
    "Andariel's Visage",
    "Nightwing's Veil",
    "Kira's Guardian",
    "Vampire Gaze",
    "Arreat's Face",
    "Jalal's Mane",
    "Herald of Zakarum",
    "Homunculus",
    "Stormshield",
    "Spirit Ward",
    "Lidless Wall",
    "Skin of the Vipermagi",
    "Shaftstop",
    "Tal Rasha's Guardianship",
    "Templar's Might",
    "Arkaine's Valor",
    "Leviathan",
    "Tyrael's Might",
    "Guardian Angel",
    "Vipermagi",
    "String of Ears",
    "Arachnid Mesh",
    "Verdungo's Hearty Cord",
    "Thundergod's Vigor",
    "Nosferatu's Coil",
    "Gore Rider",
    "War Traveler",
    "Sandstorm Trek",
    "Waterwalk",
    "Silkweave",
    "Marrowwalk",
    "Shadow Dancer",
    "Chance Guards",
    "Magefist",
    "Frostburn",
    "Dracul's Grasp",
    "Steelrend",
    "Lava Gout",
    "Trang-Oul's Claws",
    "Mara's Kaleidoscope",
    "The Cat's Eye",
    "Highlord's Wrath",
    "Atma's Scarab",
    "Metalgrid",
    "Seraph's Hymn",
    "Saracen's Chance",
    "Tal Rasha's Adjudication",
    "The Stone of Jordan (SoJ)",
    "Bul-Kathos' Wedding Band",
    "Raven Frost",
    "Dwarf Star",
    "Nagelring",
    "Manald Heal",
    "Wisp Projector",
    "Carrion Wind",
    "Oculus",
    "Eschuta's Temper",
    "Death's Web",
    "Ormus' Robes",
    "Tal Rasha's Lidless Eye",
    "Windforce",
    "Eaglehorn",
    "Buriza-Do Kyanon",
    "Titan's Revenge",
    "Thunderstroke",
    "Grandfather",
    "Doombringer",
    "Azurewrath",
    "The Reaper's Toll",
    "Bonehew",
    "Tomb Reaver",
    "Death Cleaver",
    "Stormlash",
    "Messerschmidt's Reaver",
    "Bloodmoon",
    "Wizardspike",
    "Arioc's Needle",
    "Hellslayer",
    "Lightsabre",
    "Mang Song's Lesson",
    "Heart of Skovos",
    "Bartuc's Cut-Throat",
    "Fleshripper",
    "Hellfire Torch",
    "Annihilus",
    "Gheed's Fortune",
    "Rainbow Facet",
    "Immortal King's Stone Crusher",
    "Immortal King's Soul Cage",
    "Griswold's Honor",
    "Natalya's Soul",
    "Aldur's Advance",
    "M'avina's Caster",
    "Sigon's Gage",
    "Key of Terror",
    "Key of Hate",
    "Key of Destruction",
    "Grand Charm",
    "Small Charm",
    "Large Charm",
    "Jewel",
    "Facet",
    "Rare Ring",
    "Rare Amulet",
    "Rare Circlet",
    "Rare Gloves",
    "Rare Boots",
    "Rare Jewel",
    "Monarch (4os)",
    "Archon Plate",
    "Mage Plate",
    "Dusk Shroud",
    "Phase Blade",
    "Berserker Axe",
    "Thresher",
    "Giant Thresher",
    "Colossus Voulge",
    "Cryptic Axe",
    "Flail (4os)",
    "Crystal Sword",
    "Broad Sword",
    "Eth base",
    "Perfect Skull",
    "Perfect Amethyst",
    "Token of Absolution",
    "Essence",
]

# ------------------------------------------------------------- win32 bits ---
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.GetParent.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.c_void_p]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [
    wt.HWND,
    wt.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.UINT,
]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
shell32 = ctypes.windll.shell32
kernel32_le = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.CreateWindowExW.argtypes = [
    wt.DWORD,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.HWND,
    wt.HMENU,
    wt.HINSTANCE,
    wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.CreatePopupMenu.restype = wt.HMENU
user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.SetMenuDefaultItem.argtypes = [wt.HMENU, wt.UINT, wt.UINT]
user32.TrackPopupMenu.argtypes = [
    wt.HMENU,
    wt.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.HWND,
    ctypes.c_void_p,
]
user32.DestroyMenu.argtypes = [wt.HMENU]
user32.CreateIconFromResourceEx.argtypes = [
    ctypes.c_char_p,
    wt.DWORD,
    wt.BOOL,
    wt.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    wt.UINT,
]
user32.CreateIconFromResourceEx.restype = wt.HICON
shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.c_void_p]

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = (
    0x20,
    0x80,
    0x80000,
    0x08000000,
)
HWND_TOPMOST = wt.HWND(-1)
SWP_FLAGS = 0x1 | 0x2 | 0x10  # NOSIZE | NOMOVE | NOACTIVATE
WM_HOTKEY = 0x0312
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_TRAY, WM_SET_KEYS, WM_WAKE = 0x8001, 0x8002, 0x8003  # WM_APP + n
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
MF_CHECKED, MF_SEPARATOR = 0x8, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
ERROR_ALREADY_EXISTS = 183

APP_NAME = "D2RunTracker"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wt.HICON),
    ]


def toplevel_hwnd(win):
    return user32.GetParent(win.winfo_id())


def force_foreground(hwnd):
    """Bring our popup forward even though the game had focus."""
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    if fg_thread and fg_thread != me:
        user32.AttachThreadInput(me, fg_thread, True)
        user32.SetForegroundWindow(hwnd)
        user32.AttachThreadInput(me, fg_thread, False)
    else:
        user32.SetForegroundWindow(hwnd)


def make_icon(on):
    """Round tray icon drawn in code (no image files): gold ring + diamond when on, grey when off."""
    n = user32.GetSystemMetrics(49) or 16  # SM_CXSMICON, already DPI-scaled
    fg = (0x6A, 0xA8, 0xC8) if on else (0x70, 0x70, 0x70)  # BGR
    bg, ss = (0x10, 0x10, 0x10), 4  # ss = supersampling per axis for smooth edges
    px = bytearray()
    for y in range(n - 1, -1, -1):  # bitmap rows are bottom-up
        for x in range(n):
            acc, hits = [0, 0, 0], 0
            for sy in range(ss):
                for sx in range(ss):
                    u = (x + (sx + 0.5) / ss) / n * 2 - 1
                    v = (y + (sy + 0.5) / ss) / n * 2 - 1
                    r = (u * u + v * v) ** 0.5
                    if r <= 1:
                        c = fg if r > 0.78 or abs(u) + abs(v) < 0.45 else bg
                        acc = [a + b for a, b in zip(acc, c, strict=True)]
                        hits += 1
            px += bytes([a // hits for a in acc] + [hits * 255 // ss**2]) if hits else bytes(4)
    header = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    mask = bytes((n + 31) // 32 * 4 * n)  # unused with 32-bit alpha, but must be present
    data = header + bytes(px) + mask
    return user32.CreateIconFromResourceEx(data, len(data), True, 0x30000, n, n, 0)


def startup_command():
    """The tracker's own program where `scripts/deploy.py` has built it, so Windows' Startup
    apps shows its name and icon; else pythonw.exe, which shows there as Python."""
    named = launchers.exe_path(launchers.TRACKER)
    if named.exists():
        return f'"{named}"'
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        exe = exe.with_name("pythonw.exe")  # no console window
    return f'"{exe}" -m d2r_tools.run_tracker'


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
        return True
    except OSError:
        return False


def set_startup(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            with contextlib.suppress(FileNotFoundError):  # already off
                winreg.DeleteValue(k, APP_NAME)


class Tray:
    """Hidden window on its own thread that owns the tray icon and the global hotkeys.
    Everything it sees is pushed onto the app queue as (action, payload)."""

    CLASS = "D2RunTrackerTray"
    MENU = ("toggle", "startup", "quit")  # command ids 1..3

    def __init__(self, q, enabled):
        self.q, self.enabled, self.hwnd = q, enabled, None
        ready = threading.Event()
        threading.Thread(target=self.loop, args=(ready,), daemon=True).start()
        ready.wait()

    # ---- called from the tk thread
    def set_enabled(self, on):
        user32.PostMessageW(self.hwnd, WM_SET_KEYS, int(on), 0)

    def remove(self):
        self.notify(NIM_DELETE)

    # ---- tray thread
    def loop(self, ready):
        self.proc = WNDPROC(self.wndproc)  # keep a reference so it isn't garbage collected
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")  # explorer restarted
        self.icons = {True: make_icon(True), False: make_icon(False)}
        wc = WNDCLASSW(
            lpfnWndProc=self.proc,
            hInstance=kernel32.GetModuleHandleW(None),
            lpszClassName=self.CLASS,
        )
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(
            0, self.CLASS, APP_NAME, 0, 0, 0, 0, 0, None, None, wc.hInstance, None
        )
        self.notify(NIM_ADD)
        self.set_keys(self.enabled)
        ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    def notify(self, action):
        tip = "D2 Run Tracker - " + ("on" if self.enabled else "off (click to turn on)")
        nid = NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(NOTIFYICONDATAW),
            hWnd=self.hwnd,
            uID=1,
            uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP,
            uCallbackMessage=WM_TRAY,
            hIcon=self.icons[self.enabled],
            szTip=tip,
        )
        shell32.Shell_NotifyIconW(action, ctypes.byref(nid))

    def set_keys(self, on):
        self.enabled, failed = on, []
        for i, (name, (mods, vk)) in enumerate(HOTKEYS.items(), 1):
            user32.UnregisterHotKey(self.hwnd, i)
            if on and not user32.RegisterHotKey(self.hwnd, i, mods | MOD_NOREPEAT, vk):
                failed.append(name)
        self.q.put(("_registered", failed))
        self.notify(NIM_MODIFY)

    def wndproc(self, hwnd, msg, wp, lp):
        if msg == WM_HOTKEY and 1 <= wp <= len(HOTKEYS):
            self.q.put((list(HOTKEYS)[wp - 1], None))
        elif msg == WM_TRAY and lp == WM_LBUTTONUP:
            self.q.put(("toggle", None))
        elif msg == WM_TRAY and lp == WM_RBUTTONUP:
            self.menu()
        elif msg == WM_SET_KEYS:
            self.set_keys(bool(wp))
        elif msg == WM_WAKE:  # someone launched the script again while we're running
            self.q.put(("enable", None))
        elif msg == self.taskbar_created:
            self.notify(NIM_ADD)
        else:
            return user32.DefWindowProcW(hwnd, msg, wp, lp)
        return 0

    def menu(self):
        m = user32.CreatePopupMenu()
        user32.AppendMenuW(m, MF_CHECKED if self.enabled else 0, 1, "Tracker on")
        user32.AppendMenuW(m, MF_CHECKED if startup_enabled() else 0, 2, "Launch at startup")
        user32.AppendMenuW(m, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(m, 0, 3, "Quit")
        user32.SetMenuDefaultItem(m, 1, False)
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)  # without this the menu won't close on click-away
        cmd = user32.TrackPopupMenu(
            m, TPM_RIGHTBUTTON | TPM_RETURNCMD, pt.x, pt.y, 0, self.hwnd, None
        )
        user32.PostMessageW(self.hwnd, 0, 0, 0)  # WM_NULL, documented companion to the line above
        user32.DestroyMenu(m)
        if cmd:
            self.q.put((self.MENU[cmd - 1], None))


# ---------------------------------------------------------------- history ---
class History:
    """Mouse-mode window to browse, edit and delete runs / drops from any session."""

    def __init__(self, app):
        self.app = app
        self.kind = "runs"
        self.session = app.t.session
        self.editing = None  # (row frame, csv row) currently being edited
        w = self.win = tk.Toplevel(app.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=GOLD, padx=1, pady=1)
        inner = tk.Frame(w, bg=BG, padx=8, pady=6)
        inner.pack(fill="both", expand=True)

        head = tk.Frame(inner, bg=BG, cursor="fleur")
        head.pack(fill="x")
        title = tk.Label(head, text="HISTORY", bg=BG, fg=GOLD, font=(FONT, 10, "bold"))
        title.pack(side="left")
        tk.Label(
            head,
            text="  ✎ edit · ✕ twice to delete · Enter save · Esc cancel",
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
        ).pack(side="left")
        self.link(head, "✕", app.close_history, fg=RED).pack(side="right")
        for wd in (head, title):
            wd.bind("<ButtonPress-1>", self.drag_start)
            wd.bind("<B1-Motion>", self.drag_move)

        nav = tk.Frame(inner, bg=BG)
        nav.pack(fill="x", pady=4)
        self.tabs = {k: self.link(nav, k, lambda k=k: self.set_kind(k)) for k in ("runs", "drops")}
        for l in self.tabs.values():
            l.pack(side="left")
        self.link(nav, "newer ▶", lambda: self.step(-1)).pack(side="right")
        self.l_sess = tk.Label(nav, bg=BG, fg=FG, font=(FONT, 9), padx=6)
        self.l_sess.pack(side="right")
        self.link(nav, "◀ older", lambda: self.step(1)).pack(side="right")

        scale = w.winfo_fpixels("1i") / 96
        box = tk.Frame(inner, bg=BG)
        box.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(
            box, bg=BG, highlightthickness=0, width=int(480 * scale), height=int(320 * scale)
        )
        sb = tk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.list = tk.Frame(self.canvas, bg=BG)
        list_id = self.canvas.create_window(0, 0, window=self.list, anchor="nw")
        self.list.bind(
            "<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(list_id, width=e.width))
        w.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))

        self.render()
        w.update_idletasks()
        r = app.root
        x = min(r.winfo_x(), w.winfo_screenwidth() - w.winfo_reqwidth())
        y = r.winfo_y() + r.winfo_height() + 6
        if y + w.winfo_reqheight() > w.winfo_screenheight():
            y = max(0, r.winfo_y() - w.winfo_reqheight() - 6)
        w.geometry(f"+{max(0, x)}+{y}")

    @staticmethod
    def link(parent, text, cmd, fg=FG):
        l = tk.Label(parent, text=text, bg=BG, fg=fg, font=(FONT, 9), padx=6, cursor="hand2")
        l.bind("<Button-1>", lambda _: cmd())
        return l

    def drag_start(self, e):
        self.drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def drag_move(self, e):
        self.win.geometry(f"+{e.x_root - self.drag[0]}+{e.y_root - self.drag[1]}")

    def csv_info(self):
        if self.kind == "runs":
            return run_store.RUNS_CSV, Tracker.RUN_HDR
        return run_store.DROPS_CSV, Tracker.DROP_HDR

    def sessions(self):
        s = {
            r["session"]
            for path in (run_store.RUNS_CSV, run_store.DROPS_CSV)
            for r in read_csv(path)
        }
        s.add(self.app.t.session)
        return sorted(s, reverse=True)

    def set_kind(self, kind):
        self.kind = kind
        self.render()

    def step(self, d):
        ss = self.sessions()
        i = ss.index(self.session) if self.session in ss else 0
        self.session = ss[max(0, min(len(ss) - 1, i + d))]
        self.render()

    def render(self):
        self.editing = None
        ss = self.sessions()
        if self.session not in ss:
            self.session = ss[0]
        cur = " (now)" if self.session == self.app.t.session else ""
        self.l_sess.config(text=f"{self.session}{cur}   {ss.index(self.session) + 1}/{len(ss)}")
        for k, l in self.tabs.items():
            l.config(
                fg=GOLD if k == self.kind else DIM,
                font=(FONT, 9, "bold" if k == self.kind else "normal"),
            )
        for c in self.list.winfo_children():
            c.destroy()
        rows = [r for r in read_csv(self.csv_info()[0]) if r["session"] == self.session][::-1]
        for r in rows:
            f = tk.Frame(self.list, bg=BG)
            f.pack(fill="x")
            self.fill_row(f, r)
        if not rows:
            tk.Label(
                self.list,
                text=f"no {self.kind} in this session",
                bg=BG,
                fg=DIM,
                font=(FONT, 9),
                anchor="w",
            ).pack(fill="x")
        self.canvas.yview_moveto(0)

    def fill_row(self, f, r):
        for c in f.winfo_children():
            c.destroy()
        if self.kind == "runs":
            text = f"#{r['run']}  {r['area']}   {fmt(float(r['seconds']))}   {r['started'][11:16]}"
        else:
            text = f"#{r['run']}  {r['area']}:  {r['item']}   {r['time'][11:16]}"
        tk.Label(f, text=text, bg=BG, fg=FG, font=(FONT, 9), anchor="w").pack(side="left")
        x = self.link(f, "✕", lambda: None, fg=RED)
        x.pack(side="right")
        x.bind(
            "<Button-1>",
            lambda _: (
                self.save(r, None)
                if x.cget("text") == "delete?"
                else x.config(text="delete?", bg=RED, fg=BG)
            ),
        )
        self.link(f, "✎", lambda: self.start_edit(f, r), fg=GOLD).pack(side="right")

    def start_edit(self, f, r):
        if self.editing:
            self.fill_row(*self.editing)
        self.editing = (f, r)
        for c in f.winfo_children():
            c.destroy()

        def entry(value, width):
            e = tk.Entry(
                f,
                width=width,
                font=(FONT, 9),
                bg="#1c1c1c",
                fg=FG,
                insertbackground=FG,
                relief="flat",
                highlightthickness=1,
                highlightbackground=BG,
                highlightcolor=GOLD,
            )
            e.insert(0, value)
            e.pack(side="left", padx=(0, 4))
            e.bind("<Return>", lambda _: commit())
            e.bind("<Escape>", lambda _: cancel())
            return e

        tk.Label(f, text=f"#{r['run']}", bg=BG, fg=DIM, font=(FONT, 9)).pack(
            side="left", padx=(0, 4)
        )
        if self.kind == "runs":
            e_area, e_main = entry(r["area"], 18), entry(fmt(float(r["seconds"])), 8)
        else:
            e_area, e_main = entry(r["area"], 14), entry(r["item"], 26)

        def bad(e):
            e.config(highlightbackground=RED, highlightcolor=RED)

        def commit():
            area = match_area(e_area.get(), r["area"])
            if self.kind == "runs":
                txt = e_main.get().strip()
                sec = float(r["seconds"]) if txt == fmt(float(r["seconds"])) else parse_time(txt)
                value = None if sec is None else {"seconds": f"{sec:.1f}"}
            else:
                item = e_main.get().strip()
                value = {"item": item} if item else None
            if area is None:
                bad(e_area)
            if value is None:
                bad(e_main)
            if area is not None and value is not None:
                self.save(r, {"area": area, **value})

        def cancel():
            self.editing = None
            self.fill_row(f, r)

        self.link(f, "✗", cancel, fg=DIM).pack(side="right")
        self.link(f, "✓", commit, fg=GREEN).pack(side="right")
        force_foreground(toplevel_hwnd(self.win))
        e_main.focus_force()
        e_main.select_range(0, "end")

    def save(self, orig, changes):
        """changes=None deletes the row. Rows are matched by content, so a stale view can't hit the wrong one."""
        path, hdr = self.csv_info()
        rows = read_csv(path)
        if orig not in rows:
            self.app.flash("that entry changed elsewhere, list refreshed", 3, RED)
            self.render()
            return
        i = rows.index(orig)
        if changes is None:
            del rows[i]
        else:
            rows[i] = {**orig, **changes}
        write_csv(path, hdr, rows)
        self.app.t.reload_session()
        what = "run" if self.kind == "runs" else "drop"
        self.app.flash(
            f"{what} {'deleted' if changes is None else 'updated'}",
            2,
            RED if changes is None else GOLD,
        )
        self.editing = None
        self.app.refresh_edit()


# ------------------------------------------------------------- drop popup ---
class DropPopup:
    """Takes the keyboard from the game to log one drop, then gives it back."""

    def __init__(self, app):
        self.app = app
        app.popup = self  # before `show` handles events: a second hotkey press may be one
        self.prev = user32.GetForegroundWindow()
        self.pool = app.t.known_items + [i for i in ITEMS if i not in app.t.known_items]
        w = self.win = tk.Toplevel(app.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=GOLD, padx=1, pady=1)
        self.text = tk.StringVar(w)
        self.build()
        self.text.trace_add("write", self.refresh)
        e = self.entry
        e.bind("<Down>", lambda _: self.move(1))
        e.bind("<Up>", lambda _: self.move(-1))
        e.bind("<Tab>", lambda _: self.move(1))
        e.bind("<Return>", lambda _: self.accept())
        e.bind("<Shift-Return>", lambda _: self.accept(exact=True))
        e.bind("<Escape>", lambda _: self.close())
        self.show()

    def build(self):
        t = self.app.t
        inner = tk.Frame(self.win, bg=BG, padx=8, pady=6)
        inner.pack()
        tk.Label(
            inner,
            text=f"Drop  ·  {t.area}" + (f" run {t.run_no}" if t.running else ""),
            bg=BG,
            fg=GOLD,
            font=(FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        self.entry = tk.Entry(
            inner,
            textvariable=self.text,
            width=34,
            font=(FONT, 11),
            bg="#1c1c1c",
            fg=FG,
            insertbackground=FG,
            relief="flat",
        )
        self.entry.pack(fill="x", pady=(4, 2))
        self.found = tk.Listbox(
            inner,
            height=6,
            font=(FONT, 10),
            bg=BG,
            fg=FG,
            selectbackground="#3a3020",
            selectforeground=GOLD,
            relief="flat",
            highlightthickness=0,
            activestyle="none",
            takefocus=0,
        )
        self.found.pack(fill="x")
        tk.Label(
            inner,
            text="Enter = pick highlighted   Shift+Enter = exactly as typed   Esc = cancel",
            bg=BG,
            fg=DIM,
            font=(FONT, 8),
        ).pack(fill="x")

    def show(self):
        w, r = self.win, self.app.root
        w.update_idletasks()
        y = r.winfo_y() + r.winfo_height() + 6
        if y + w.winfo_reqheight() > w.winfo_screenheight():
            y = r.winfo_y() - w.winfo_reqheight() - 6
        w.geometry(f"+{r.winfo_x()}+{y}")
        w.update()
        force_foreground(toplevel_hwnd(w))
        self.entry.focus_force()
        # Clicking back into the game closes the popup without logging.
        w.after(400, lambda: w.bind("<FocusOut>", self.focus_lost))

    def focus_lost(self, e):
        if e.widget is self.entry and self.app.popup:
            self.close()

    def refresh(self, *_):
        self.found.delete(0, "end")
        for item in match_items(self.text.get(), self.pool):
            self.found.insert("end", item)
        if self.found.size():
            self.found.selection_set(0)

    def move(self, d):
        lb = self.found
        if lb.size():
            cur = lb.curselection()
            i = max(0, min(lb.size() - 1, (cur[0] if cur else -1) + d))
            lb.selection_clear(0, "end")
            lb.selection_set(i)
            lb.see(i)
        return "break"

    def accept(self, exact=False):
        sel = self.found.curselection()
        self.close(self.text.get().strip() if exact or not sel else self.found.get(sel[0]))
        return "break"

    def close(self, item=None):
        if item:
            self.app.t.log_drop(item)
            self.app.flash(f"logged: {item}", 3, GOLD)
            self.app.refresh_edit()
        self.app.popup = None
        self.win.destroy()
        if self.prev:
            user32.SetForegroundWindow(self.prev)


# -------------------------------------------------------------------- app ---
SPOTS = ["top-center", "top-left", "top-right", "bottom-left", "bottom-right"]


class App:
    def __init__(self):
        self.settings = {"area": AREAS[0], "spot": "top-center", "enabled": True, "startup": True}
        with contextlib.suppress(OSError, ValueError, TypeError):  # absent or damaged: defaults
            self.settings.update(json.loads(run_store.SETTINGS.read_text()))
        if self.settings["area"] not in AREAS:
            self.settings["area"] = AREAS[0]
        if self.settings["startup"]:
            with contextlib.suppress(OSError):
                set_startup(
                    True
                )  # opts in on first run; also refreshes the path if the folder moved
        self.enabled = self.settings["enabled"]
        self.t = Tracker(self.settings["area"])
        self.detail = False
        self.flash_msg, self.flash_until, self.flash_color = "", 0, FG
        self.popup = None
        self.edit = False  # mouse mode: overlay takes clicks instead of passing them through
        self.picking = False  # area picker open (mouse mode only)
        self.history = None  # History window (mouse mode only)
        self.drag = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.configure(bg=BG)
        self.root.attributes(
            "-topmost", True, "-alpha", OPACITY if self.enabled else 0
        )  # 0: no flash when starting off
        f = tk.Frame(self.root, bg=BG, padx=10, pady=6)
        f.pack(padx=1, pady=1)  # 1px root border, turns gold in mouse mode
        top = tk.Frame(f, bg=BG)
        top.pack(fill="x")
        self.l_area = tk.Label(top, bg=BG, fg=GOLD, font=(FONT, 11, "bold"), anchor="w")
        self.l_area.pack(side="left")
        self.l_timer = tk.Label(top, bg=BG, fg=FG, font=(FONT, 13, "bold"), anchor="e", width=8)
        self.l_timer.pack(side="right")
        self.l_stats = tk.Label(f, bg=BG, fg=FG, font=(FONT, 9), anchor="w", justify="left")
        self.l_stats.pack(fill="x")
        self.l_info = tk.Label(f, bg=BG, fg=DIM, font=(FONT, 9), anchor="w", justify="left")
        self.l_info.pack(fill="x")
        self.show_keys = False
        self.l_keys = tk.Label(
            f,
            bg=BG,
            fg=FG,
            font=("Consolas", 9),
            anchor="w",
            justify="left",
            text="\n".join(f"{key_name(*HOTKEYS[a]):<19}{d}" for a, d in HELP.items()),
        )
        self.edit_f = tk.Frame(f, bg=BG)
        for w in (f, top, self.l_timer, self.l_stats, self.l_info, self.l_keys):
            self.bind_drag(w)
        self.bind_drag(self.l_area, on_click=self.toggle_picker)

        self.root.update_idletasks()
        self.root.deiconify()
        self.root.update_idletasks()
        self.hwnd = toplevel_hwnd(self.root)
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            self.hwnd,
            GWL_EXSTYLE,
            ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )

        self.q = queue.Queue()
        self.tray = Tray(self.q, self.enabled)
        if not self.enabled:
            self.root.withdraw()
        self.flash("Ctrl+Alt+N to start a run  ·  Ctrl+Alt+? for keys", 6)
        self.poll()
        self.tick()
        self.keep_on_top()

    # ---- ui loop
    def poll(self):
        try:
            while True:
                action, payload = self.q.get_nowait()
                self.handle(action, payload)
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def tick(self):
        self.render()
        self.root.after(200, self.tick)

    def keep_on_top(self):
        # Borderless-windowed games can creep above topmost windows; re-assert quietly.
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        self.root.after(2000, self.keep_on_top)

    def flash(self, msg, secs=2.5, color=FG):
        self.flash_msg, self.flash_until, self.flash_color = msg, time.time() + secs, color

    def save_settings(self):
        self.settings["area"] = self.t.area
        with contextlib.suppress(OSError):
            run_store.SETTINGS.write_text(json.dumps(self.settings))

    def place(self):
        self.root.update_idletasks()
        spot = self.settings["spot"]
        if spot == "custom" and "pos" in self.settings:
            x, y = self.settings["pos"]
        else:
            w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            m = 12
            if spot not in SPOTS:
                spot = SPOTS[0]
            x = {"left": m, "right": sw - w - m}.get(spot.split("-")[1], (sw - w) // 2)
            y = m if spot.startswith("top") else sh - h - 140
        self.root.geometry(f"+{x}+{y}")

    # ---- tray
    def set_enabled(self, on):
        """Off = overlay hidden, hotkeys released (a run in progress is paused). Remembered across launches."""
        self.enabled = self.settings["enabled"] = on
        self.save_settings()
        self.tray.set_enabled(on)
        if on:
            self.root.attributes("-alpha", OPACITY)
            self.root.deiconify()
            self.flash(
                "tracker on"
                + ("  ·  run paused, Ctrl+Alt+P to resume" if self.t.paused_at else ""),
                3,
                GREEN,
            )
        else:
            if self.edit:
                self.set_edit(False)
            if self.popup:
                self.popup.win.destroy()
                self.popup = None
            if self.t.running and not self.t.paused_at:
                self.t.toggle_pause()
            self.root.withdraw()

    def toggle_startup(self):
        on = not startup_enabled()
        try:
            set_startup(on)
        except OSError:
            return
        self.settings["startup"] = on
        self.save_settings()

    def quit(self):
        self.save_settings()
        self.tray.remove()
        self.root.destroy()

    # ---- mouse mode
    def set_edit(self, on):
        self.edit, self.picking = on, False
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            self.hwnd, GWL_EXSTYLE, ex & ~WS_EX_TRANSPARENT if on else ex | WS_EX_TRANSPARENT
        )
        self.root.configure(bg=GOLD if on else BG)
        self.root.attributes("-alpha", 0.95 if on else OPACITY)
        if on:
            if self.root.state() == "withdrawn":
                self.root.deiconify()
            self.edit_f.pack(fill="x", pady=(6, 0), after=self.l_info)
            self.build_edit()
            self.flash(
                "mouse mode: drag to move · click area to change · Ctrl+Alt+E to lock", 4, GOLD
            )
        else:
            self.edit_f.pack_forget()
            self.close_history()
            self.flash("overlay locked (click-through)", 1.5)

    def toggle_history(self):
        if self.history:
            self.close_history()
        else:
            self.history = History(self)
            self.refresh_edit()

    def close_history(self):
        if self.history:
            self.history.win.destroy()
            self.history = None
            self.refresh_edit()

    def bind_drag(self, w, on_click=None):
        w.bind("<ButtonPress-1>", self.drag_start)
        w.bind("<B1-Motion>", self.drag_move)
        w.bind("<ButtonRelease-1>", lambda e: self.drag_end(on_click))

    def drag_start(self, e):
        self.drag = [e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y(), False]

    def drag_move(self, e):
        if not self.drag:
            return
        x0, y0, wx, wy, moved = self.drag
        dx, dy = e.x_root - x0, e.y_root - y0
        if not moved and abs(dx) + abs(dy) < 4:
            return
        self.drag[4] = True
        self.settings["spot"], self.settings["pos"] = "custom", [wx + dx, wy + dy]
        self.place()

    def drag_end(self, on_click):
        moved = self.drag and self.drag[4]
        self.drag = None
        if moved:
            self.save_settings()
        elif on_click:
            on_click()

    def toggle_picker(self):
        self.picking = not self.picking
        self.build_edit()

    def set_area(self, new_area):
        t = self.t
        t.area = new_area
        if t.running:  # retag the run in progress to the new area
            t.run_no = t.next_run_no()
        self.save_settings()
        self.flash(f"area: {new_area}", 1.5, GOLD)

    def pick_area(self, area):
        self.set_area(area)
        self.picking = False
        self.build_edit()

    def delete_run(self, r):
        self.t.delete_run(r)
        self.flash(f"deleted run #{r['run']} {r['area']} ({fmt(r['seconds'])})", 2.5, RED)
        self.refresh_edit()

    def delete_drop(self, d):
        self.flash(f"removed: {self.t.delete_drop(d)}", 2.5, RED)
        self.refresh_edit()

    def refresh_edit(self):
        if self.edit:
            self.build_edit()
        if self.history and not self.history.editing:
            self.history.render()

    def build_edit(self):
        for w in self.edit_f.winfo_children():
            w.destroy()
        t, ef = self.t, self.edit_f

        def heading(text):
            tk.Label(ef, text=text, bg=BG, fg=DIM, font=(FONT, 8, "bold"), anchor="w").pack(
                fill="x", pady=(4, 0)
            )

        def row(text, on_delete):
            r = tk.Frame(ef, bg=BG)
            r.pack(fill="x")
            tk.Label(r, text=text, bg=BG, fg=FG, font=(FONT, 9), anchor="w").pack(side="left")
            x = tk.Label(r, text="✕", bg=BG, fg=RED, font=(FONT, 9, "bold"), padx=6, cursor="hand2")
            x.pack(side="right")
            x.bind("<Button-1>", lambda _: on_delete())

        if self.picking:
            heading("PICK AREA")
            g = tk.Frame(ef, bg=BG)
            g.pack(fill="x")
            for i, a in enumerate(AREAS):
                cur = a == t.area
                l = tk.Label(
                    g,
                    text=a,
                    bg="#2a2418" if cur else "#1c1c1c",
                    fg=GOLD if cur else FG,
                    font=(FONT, 9),
                    padx=6,
                    pady=2,
                    anchor="w",
                    cursor="hand2",
                )
                l.grid(row=i // 2, column=i % 2, sticky="ew", padx=1, pady=1)
                l.bind("<Button-1>", lambda _, a=a: self.pick_area(a))
            g.columnconfigure((0, 1), weight=1)
            return

        heading("SESSION RUNS")
        for r in t.runs[-8:][::-1]:
            row(f"#{r['run']} {r['area']}   {fmt(r['seconds'])}", lambda r=r: self.delete_run(r))
        if not t.runs:
            tk.Label(ef, text="none yet", bg=BG, fg=DIM, font=(FONT, 9), anchor="w").pack(fill="x")
        heading("SESSION DROPS")
        for d in t.drops[-8:][::-1]:
            row(f"#{d['run']} {d['area'][:10]}: {d['item']}", lambda d=d: self.delete_drop(d))
        if not t.drops:
            tk.Label(ef, text="none yet", bg=BG, fg=DIM, font=(FONT, 9), anchor="w").pack(fill="x")
        h = tk.Label(
            ef,
            text=("close history" if self.history else "history / edit all sessions") + " ▸",
            bg=BG,
            fg=GOLD,
            font=(FONT, 9),
            anchor="w",
            cursor="hand2",
        )
        h.pack(fill="x", pady=(6, 0))
        h.bind("<Button-1>", lambda _: self.toggle_history())

    def render(self):
        t = self.t
        runs = [r["seconds"] for r in t.area_runs()]
        state = ""
        if t.running:
            state = f"  ·  run {t.run_no}" + ("  ·  PAUSED" if t.paused_at else "")
        elif runs:
            state = f"  ·  {len(runs)} runs"
        self.l_area.config(text=t.area.upper() + state)
        self.l_timer.config(
            text=fmt(t.elapsed()) if t.running else "--:--",
            fg=(DIM if t.paused_at else GREEN) if t.running else DIM,
        )

        if runs:
            avg = statistics.mean(runs)
            stats = (
                f"last {fmt(runs[-1])}   avg {fmt(avg)}   best {fmt(min([r for r in runs if r >= MIN_RECORD_SECONDS], default=None))}"
                f"   {3600 / avg:.0f}/h"
                if avg
                else ""
            )
        else:
            stats = "no runs yet this session"
        lines = [stats]
        if self.detail:
            n, total, drops, best = t.alltime.get(t.area, [0, 0.0, 0, None])
            lines.append(
                f"all-time: {n} runs"
                + (f"   avg {fmt(total / n)}   best {fmt(best)}" if n else "")
                + f"   {drops} drops"
            )
            sess_total = sum(r["seconds"] for r in t.runs)
            lines.append(
                f"session: {len(t.runs)} runs   {fmt(sess_total)} played   {len(t.drops)} drops"
            )
        self.l_stats.config(text="\n".join(lines))

        if time.time() < self.flash_until:
            self.l_info.config(text=self.flash_msg, fg=self.flash_color)
        else:
            area_drops = [d for d in t.drops if d["area"] == t.area]
            if self.detail and t.drops:
                recent = t.drops[-5:][::-1]
                txt = "\n".join(f"#{d['run']} {d['area'][:10]}: {d['item']}" for d in recent)
            elif area_drops:
                txt = f"drops {len(area_drops)}  ·  last: {area_drops[-1]['item']} (run {area_drops[-1]['run']})"
            else:
                txt = "no drops yet"
            self.l_info.config(text=txt, fg=DIM)
        self.place()

    # ---- actions
    def handle(self, action, payload):
        t = self.t
        if action == "_registered":
            if payload:
                self.flash("hotkey taken by another app: " + ", ".join(payload), 8, RED)
        elif action == "next":
            sec = t.finish()
            t.begin()
            if sec and t.new_record:
                self.flash(f"NEW RECORD {fmt(sec)}!  run {t.run_no} started", 4, GOLD)
            else:
                self.flash(
                    f"run {t.run_no} started" + (f"  (last {fmt(sec)})" if sec else ""), 2, GREEN
                )
        elif action == "stop":
            sec = t.finish()
            if sec and t.new_record:
                self.flash(f"NEW RECORD {fmt(sec)}!", 4, GOLD)
            else:
                self.flash(f"run saved: {fmt(sec)}" if sec else "not running", 2.5)
        elif action == "pause":
            p = t.toggle_pause()
            self.flash({True: "paused", False: "resumed", None: "not running"}[p], 1.5)
        elif action == "discard":
            sec = t.finish(save=False)
            self.flash("run discarded" if sec is not None else "not running", 2, RED)
        elif action in ("area+", "area-"):
            i = AREAS.index(t.area) + (1 if action == "area+" else -1)
            self.set_area(AREAS[i % len(AREAS)])
        elif action == "drop":
            self.open_drop_popup()
        elif action == "undo":
            item = t.undo_drop()
            self.flash(f"removed: {item}" if item else "nothing to undo", 2.5, RED)
        elif action in ("keys", "keys2"):
            self.show_keys = not self.show_keys
            if self.show_keys:
                self.l_keys.pack(fill="x", pady=(6, 0))
            else:
                self.l_keys.pack_forget()
        elif action == "detail":
            self.detail = not self.detail
        elif action == "move":
            spot = self.settings["spot"]
            self.settings["spot"] = (
                SPOTS[(SPOTS.index(spot) + 1) % len(SPOTS)] if spot in SPOTS else SPOTS[0]
            )
            self.save_settings()
        elif action == "edit":
            self.set_edit(not self.edit)
            return
        elif action == "hide":
            if self.root.state() == "withdrawn":
                self.root.deiconify()
            else:
                self.root.withdraw()
        elif action == "quit":
            self.quit()
            return
        elif action == "toggle":
            self.set_enabled(not self.enabled)
        elif action == "enable":
            self.set_enabled(True)
        elif action == "startup":
            self.toggle_startup()
        if action in ("next", "stop", "undo", "area+", "area-"):
            self.refresh_edit()

    def open_drop_popup(self):
        if not self.popup:
            DropPopup(self)

    def run(self):
        self.root.mainloop()


def main():
    kernel32_le.CreateMutexW(None, False, APP_NAME + ".single-instance")  # held until we exit
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        # Already running (e.g. started with Windows): just turn that one on.
        hwnd = user32.FindWindowW(Tray.CLASS, None)
        if hwnd:
            user32.PostMessageW(hwnd, WM_WAKE, 0, 0)
        return
    with contextlib.suppress(OSError, AttributeError):
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    run_store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    App().run()


if __name__ == "__main__":
    main()
