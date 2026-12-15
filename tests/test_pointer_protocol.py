"""Pointer Link's packets, ring placement, pid file and arguments (`d2r_tools/pointer_protocol.py`)."""

from pathlib import Path

import pytest

from d2r_tools.pointer_protocol import (
    PARKED,
    SIZE,
    STALE_S,
    decode,
    encode,
    parse_args,
    pid_file,
    read_pid,
    ring_position,
)

PEER = "192.0.2.1"


def test_a_position_survives_the_wire():
    assert decode(encode((0.25, 0.5)), PEER, PEER) == (0.25, 0.5)


def test_strangers_and_malformed_packets_are_dropped():
    assert decode(encode((0.25, 0.5)), "192.0.2.9", PEER) is None
    assert decode(b"short", PEER, PEER) is None


def test_the_ring_is_centred_on_the_pointer():
    x, y = ring_position(True, (0.5, 0.5), 0, (1920, 1080))
    assert (x + SIZE // 2, y + SIZE // 2) == (960, 540)


@pytest.mark.parametrize(
    ("on", "pos", "age"),
    [
        (False, (0.5, 0.5), 0),  # switched off
        (True, None, 0),  # nothing heard yet
        (True, (0.5, 0.5), STALE_S),  # the peer went quiet
        (True, (1.2, 0.5), 0),  # on the peer's second monitor
        (True, (float("nan"), 0.5), 0),
    ],
)
def test_the_ring_is_parked_when_there_is_nothing_to_show(on, pos, age):
    assert ring_position(on, pos, age, (1920, 1080)) == PARKED


def test_pid_file_is_outside_the_install(tmp_path):
    assert pid_file({"LOCALAPPDATA": str(tmp_path)}).is_relative_to(tmp_path)
    assert pid_file({}).is_relative_to(Path.home())


def test_read_pid(tmp_path):
    path = tmp_path / "x.pid"
    assert read_pid(path) is None
    path.write_text("junk")
    assert read_pid(path) is None
    path.write_text("42\n")
    assert read_pid(path) == 42


def test_arguments():
    args = parse_args([PEER])
    assert (args.peer, args.color, args.stop) == (PEER, "#ff00ff", False)
    assert parse_args([PEER, "#00ff00"]).color == "#00ff00"
    assert parse_args(["--stop"]).stop
    with pytest.raises(SystemExit):
        parse_args([])
