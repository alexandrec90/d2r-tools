"""Pointer Link - share the mouse pointer position between two PCs.

Each side sends its own pointer position (read with the Windows GetCursorPos
call) to the peer over UDP, and draws the peer's pointer as a colored ring in
a small click-through, always-on-top window.

A tray icon switches showing the peer's pointer on this PC on/off (starts
off). Left-click the icon to toggle; right-click for the menu.

Usage:  pointer-link <peer-ip> [color]    (replaces a running instance)
Stop:   tray menu > Quit, or pointer-link --stop

Needs pystray + pillow for the tray icon. No other programs are read,
opened or touched.
"""
import contextlib
import ctypes
import os
import socket
import subprocess
import threading
import time
import tkinter as tk
from ctypes import wintypes

import pystray
from PIL import Image, ImageDraw, ImageFilter

from d2r_tools.pointer_protocol import (
    PORT, SIZE, decode, encode, parse_args, pid_file, read_pid, ring_position,
)

SEND_HZ = 120          # pointer sample rate
HEARTBEAT_S = 0.5      # resend even when still, so the peer knows we're alive
RING = 5               # ring thickness in px
KEY = "#010101"        # transparency key color (never drawn)

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # real pixels, not scaled
except (OSError, AttributeError):
    user32.SetProcessDPIAware()

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0001, 0x0010, 0x0040

user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_uint]


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)  # primary


def sender(sock, peer):
    """Send our pointer as a fraction of the primary screen (0..1)."""
    pt = wintypes.POINT()
    last, last_t = None, 0.0
    while True:
        user32.GetCursorPos(ctypes.byref(pt))
        w, h = screen_size()
        cur = (pt.x / w, pt.y / h)
        now = time.monotonic()
        if cur != last or now - last_t > HEARTBEAT_S:
            with contextlib.suppress(OSError):   # network blip; keep going
                sock.sendto(encode(cur), (peer, PORT))
            last, last_t = cur, now
        time.sleep(1 / SEND_HZ)


def receiver(sock, peer, state):
    while True:
        try:
            data, addr = sock.recvfrom(64)
        except OSError:
            time.sleep(0.2)
            continue
        pos = decode(data, addr[0], peer)
        if pos is None:
            continue                      # ignore anything not from the peer
        state["pos"] = pos
        state["t"] = time.monotonic()


def tray_image(color, on):
    """A mouse-arrow shape: colored when on, grey when off."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fill = color if on else "#808080"
    arrow = [(12, 2), (12, 54), (25, 42), (34, 62), (44, 57),
             (35, 38), (53, 38)]
    d.polygon(arrow, fill=fill, outline="white", width=4)      # light edge
    # dark rim just outside the shape, so it shows on light taskbars too
    rim = img.getchannel("A").filter(ImageFilter.MaxFilter(5))
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste((0, 0, 0, 255), mask=rim)
    out.alpha_composite(img)
    return out


def start_tray(state, color, quit_app):
    def label(_=None):
        return "Pointer Link: " + ("on" if state["on"] else "off")

    def toggle(icon, _item=None):
        state["on"] = not state["on"]
        icon.icon = tray_image(color, state["on"])
        icon.title = label()
        icon.update_menu()

    def on_quit(icon, _item=None):
        icon.stop()
        quit_app()

    menu = pystray.Menu(
        pystray.MenuItem("Show other pointer", toggle, default=True,
                         checked=lambda _i: state["on"]),
        pystray.MenuItem("Quit", on_quit),
    )
    icon = pystray.Icon("pointer_link", tray_image(color, False), label(),
                        menu)
    threading.Thread(target=icon.run, daemon=True).start()
    return icon


def stop_running(path):
    """End the instance `path` names, if it is still a windowless Python."""
    pid = read_pid(path)
    if pid is None:
        return
    subprocess.run(
        [r"C:\Windows\System32\taskkill.exe", "/F", "/PID", str(pid),
         "/FI", "IMAGENAME eq pythonw.exe"],
        creationflags=subprocess.CREATE_NO_WINDOW, check=False, capture_output=True)
    path.unlink(missing_ok=True)


def main(argv=None):
    args = parse_args(argv)
    pid_path = pid_file()
    stop_running(pid_path)
    if args.stop:
        return
    peer, color = args.peer, args.color

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", PORT))
    # Only once the port is ours: a failed start must not leave a dead pid behind.
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()))
    state = {"pos": None, "t": 0.0, "on": False}   # starts off
    threading.Thread(target=sender, args=(sock, peer), daemon=True).start()
    threading.Thread(target=receiver, args=(sock, peer, state),
                     daemon=True).start()

    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{SIZE}x{SIZE}+-200+-200")
    root.configure(bg=KEY)
    root.attributes("-transparentcolor", KEY)
    root.attributes("-topmost", True)
    c = tk.Canvas(root, width=SIZE, height=SIZE, bg=KEY, highlightthickness=0)
    c.pack()
    p = RING // 2 + 2
    c.create_oval(p, p, SIZE - p, SIZE - p, outline="black", width=RING + 4)
    c.create_oval(p, p, SIZE - p, SIZE - p, outline=color, width=RING)
    m = SIZE // 2
    c.create_oval(m - 3, m - 3, m + 3, m + 3, fill=color, outline="black")
    root.update_idletasks()

    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED |
                          WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW |
                          WS_EX_NOACTIVATE)

    shown = {"xy": None, "tick": 0}

    def tick():
        if state.get("quit"):
            root.destroy()
            return
        xy = ring_position(state["on"], state["pos"], time.monotonic() - state["t"], screen_size())
        shown["tick"] += 1
        # move when changed; re-assert topmost about once a second
        if xy != shown["xy"] or shown["tick"] % 120 == 0:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, xy[0], xy[1], 0, 0,
                                SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
            shown["xy"] = xy
        root.after(8, tick)

    def quit_app():
        state["quit"] = True              # tick() closes Tk from its thread

    icon = start_tray(state, color, quit_app)
    tick()
    root.mainloop()
    icon.stop()
    pid_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
