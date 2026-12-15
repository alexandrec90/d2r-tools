"""What Pointer Link puts on the wire, where it draws the ring, and its command line.

No window and no Windows API in here, so the whole module is testable anywhere. The
sockets, the ring and the tray icon are in `d2r_tools/pointer_link.py`.
"""

import argparse
import os
import struct
from pathlib import Path

PORT = 47123
STALE_S = 1.5          # hide the ring if nothing heard for this long
SIZE = 44              # ring window size in px
PACKET = struct.Struct("!ff")
PARKED = (-SIZE * 4, -SIZE * 4)   # off-screen


def encode(pos):
    """A pointer position, as fractions (0..1) of the primary screen."""
    return PACKET.pack(*pos)


def decode(data, sender, peer):
    """The position in a datagram, or None for anything not a packet from the peer."""
    if sender != peer or len(data) != PACKET.size:
        return None
    return PACKET.unpack(data)


def ring_position(on, pos, age, screen):
    """Top-left corner of the ring window, parked off-screen when there is nothing to show."""
    if on and pos and age < STALE_S and 0 <= pos[0] <= 1 and 0 <= pos[1] <= 1:
        return int(pos[0] * screen[0]) - SIZE // 2, int(pos[1] * screen[1]) - SIZE // 2
    return PARKED


def pid_file(env=os.environ):
    """The running instance's pid, kept out of the install folder."""
    base = env.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home()) / "d2r-tools" / "pointer_link.pid"


def read_pid(path):
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="pointer-link", description="Show another PC's mouse pointer on this one."
    )
    p.add_argument("peer", nargs="?", help="the other PC's IPv4 address")
    p.add_argument("color", nargs="?", default="#ff00ff", help="ring color (default: %(default)s)")
    p.add_argument("--stop", action="store_true", help="stop the running instance and exit")
    args = p.parse_args(argv)
    if not args.stop and not args.peer:
        p.error("the peer's IP address is required")
    return args
