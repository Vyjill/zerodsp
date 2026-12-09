"""Python bindings of libzerodsp, the ADMARK AD42/AD442 frame library, through its C ABI.

Builds and reads the control frames of TCP port 50675. No I/O: sending them is the caller's job.

    >>> from zerodsp import Channel, Command, Param
    >>> Command(Param.GAIN, Channel.IN1, -11).encode(0x1C).hex(" ")
    '00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1'

The library is the first found of: the file `ZERODSP_LIB` names, the one in this package's folder,
the repository's `target/release`, the system's. See protocol/python/README.md.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import NamedTuple

__all__ = [
    "BANDS",
    "CHANNELS",
    "FRAME_MAX",
    "ZeroDSPError",
    "Channel",
    "Command",
    "Error",
    "FilterType",
    "Param",
    "Range",
    "frame_len",
    "poll",
    "reply_len",
    "reply_seq",
    "seq_next",
    "split",
    "version",
]

FRAME_MAX = 64
"""Longest frame the library builds, in bytes."""
CHANNELS = 4
"""Channels per bus, inputs or outputs."""
BANDS = 10
"""PEQ bands per channel."""


class Channel(IntEnum):
    """A channel of a unit. The value is its C code: inputs 1 to 4, outputs 5 to 8."""

    IN1 = 1
    IN2 = 2
    IN3 = 3
    IN4 = 4
    OUT1 = 5
    OUT2 = 6
    OUT3 = 7
    OUT4 = 8


class Param(IntEnum):
    """A control a frame can set. The value is its C code."""

    GAIN = 0
    DELAY = 1
    MUTE = 2
    POLARITY = 3
    LINK = 4
    EQ_ENABLE = 5
    EQ_TYPE = 6
    EQ_FREQ = 7
    EQ_Q = 8
    EQ_GAIN = 9

    @property
    def is_eq(self) -> bool:
        """True for the five fields of an EQ band, which take a band number."""
        return self >= Param.EQ_ENABLE

    def range(self) -> Range:
        """Returns the bounds and step of this parameter's value, and whether a unit was seen accepting them."""
        lo, hi, step = ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
        verified = _check(_lib.zerodsp_range(self, ctypes.byref(lo), ctypes.byref(hi), ctypes.byref(step)))
        return Range(lo.value, hi.value, step.value, verified == 1)


class FilterType(IntEnum):
    """EQ filter type. The value is the code on the wire. Code 7 was never seen."""

    BELL = 0
    NOTCH = 1
    ALL_PASS = 2
    LOW_SHELF = 3
    HIGH_SHELF = 4
    BAND_PASS = 5
    HIGH_PASS = 6
    LOW_PASS = 8


class Error(IntEnum):
    """Why a frame could not be built or read. The value is the C code, which never changes meaning."""

    CHANNEL = -1
    BAND = -2
    VALUE = -3
    ABSENT = -4
    UNKNOWN = -5
    SEQ = -6
    FRAME = -7
    UNSUPPORTED = -8
    PARAM = -9
    BUFFER = -10
    NULL = -11


class ZeroDSPError(ValueError):
    """Raised when a frame cannot be built or read. `error` says why; the message is the library's."""

    def __init__(self, error: Error) -> None:
        super().__init__(_lib.zerodsp_strerror(error).decode())
        self.error = error


class Range(NamedTuple):
    min: float
    max: float
    step: float
    """Values are rounded to a multiple of this."""
    verified: bool
    """True if a unit was seen accepting values across the range. Otherwise the range is the GUI catalog's."""


@dataclass(frozen=True, slots=True)
class Command:
    """One control change: the content of one set-parameter frame.

    Sets `param` of `channel` to `value`. A boolean `value` is 0 or 1, a filter type its `FilterType` code.
    `band` is the EQ band, 1 to 10, if `param` is an EQ field; otherwise it is ignored, and 0 by convention.
    """

    param: Param
    channel: Channel
    value: float
    band: int = 0

    def encode(self, seq: int) -> bytes:
        """Returns the frame that carries this command with sequence byte `seq`, 01 to fe.

        Raises `ZeroDSPError` if the channel, band, value or sequence byte is invalid, if the control does not
        exist on this channel (`ABSENT`), or if its frame was never captured (`UNKNOWN`).
        """
        buf = ctypes.create_string_buffer(FRAME_MAX)
        args = (_byte(self.param, Error.PARAM), _byte(self.channel, Error.CHANNEL), _byte(self.band, Error.BAND))
        n = _check(_lib.zerodsp_set(*args, self.value, _byte(seq, Error.SEQ), buf, FRAME_MAX))
        return buf.raw[:n]

    def verified(self) -> bool:
        """Returns True if every address byte of this command's frame was seen in a capture.

        Says nothing about the value. Raises `ZeroDSPError` if no frame exists for this address.
        """
        args = (_byte(self.param, Error.PARAM), _byte(self.channel, Error.CHANNEL), _byte(self.band, Error.BAND))
        return _check(_lib.zerodsp_verified(*args)) == 1

    @staticmethod
    def decode(frame: bytes) -> tuple[Command, int]:
        """Reads one whole set-parameter frame. Returns its command and its sequence byte.

        Raises `ZeroDSPError`: `FRAME` if `frame` is malformed, `UNSUPPORTED` for a well-formed frame of a form
        the library does not build, such as a poll.
        """
        frame = bytes(frame)
        param, channel, band, seq = (ctypes.c_uint8() for _ in range(4))
        value = ctypes.c_double()
        outs = map(ctypes.byref, (param, channel, band, value, seq))
        _check(_lib.zerodsp_decode(frame, len(frame), *outs))
        return Command(Param(param.value), Channel(channel.value), value.value, band.value), seq.value

    @staticmethod
    def eq(channel: Channel, band: int, kind: FilterType, hz: float, q: float, db: float) -> list[Command]:
        """Returns the four commands that set EQ band `band` of `channel`: type, frequency, Q, gain, in that order."""
        fields = ((Param.EQ_TYPE, kind), (Param.EQ_FREQ, hz), (Param.EQ_Q, q), (Param.EQ_GAIN, db))
        return [Command(param, channel, float(value), band) for param, value in fields]


def poll(seq: int) -> bytes:
    """Returns the poll frame with sequence byte `seq`. ALLControl sends one about 16 times a second."""
    buf = ctypes.create_string_buffer(FRAME_MAX)
    n = _check(_lib.zerodsp_poll(_byte(seq, Error.SEQ), buf, FRAME_MAX))
    return buf.raw[:n]


def seq_next(seq: int) -> int:
    """Returns the sequence byte after `seq`: fe wraps to 01, and 00 and ff give 01."""
    return _lib.zerodsp_seq_next(_byte(seq, Error.SEQ))


def frame_len(head: bytes) -> int | None:
    """Returns the total length of the request frame that starts with `head`, or None if `head` is under two bytes."""
    head = bytes(head)
    return _check(_lib.zerodsp_frame_len(head, len(head))) or None


def split(stream: bytes) -> tuple[list[bytes], bytes]:
    """Cuts the whole frames off the start of request `stream`.

    Returns them, and the incomplete tail to keep for the next read. Trusts the length headers and checks
    nothing else: pass each frame to `Command.decode`.
    """
    stream = bytes(stream)
    frames, i = [], 0
    while (n := frame_len(stream[i : i + 2])) is not None and i + n <= len(stream):
        frames.append(stream[i : i + n])
        i += n
    return frames, stream[i:]


def reply_len(head: bytes) -> int | None:
    """Returns the total length of the reply that starts with `head`, or None if `head` is under ten bytes."""
    head = bytes(head)
    return _check(_lib.zerodsp_reply_len(head, len(head))) or None


def reply_seq(reply: bytes) -> int:
    """Returns the sequence byte of the request that the whole reply `reply` answers.

    Raises `ZeroDSPError`: `FRAME` if `reply` does not start with "DDW" or disagrees with its length header,
    `SEQ` if the byte is 00 or ff.
    """
    reply = bytes(reply)
    return _check(_lib.zerodsp_reply_seq(reply, len(reply)))


def version() -> str:
    """Returns the version of the loaded libzerodsp, such as "0.1.0"."""
    return _lib.zerodsp_version().decode()


def _check(result: int) -> int:
    """Returns `result`, a count, or raises `ZeroDSPError` if it is a negative error code."""
    if result < 0:
        raise ZeroDSPError(Error(result))
    return result


def _byte(value: int, error: Error) -> int:
    """Returns `value` if it fits a byte, or raises `ZeroDSPError(error)`: ctypes would silently truncate it."""
    if not 0 <= value <= 0xFF:
        raise ZeroDSPError(error)
    return value


def _load() -> ctypes.CDLL:
    """Loads libzerodsp from the first place that has it. See the module docstring for the order.

    A path in `ZERODSP_LIB` must work: it is never skipped. Raises ImportError if no place has the library.
    """
    if path := os.environ.get("ZERODSP_LIB"):
        return ctypes.CDLL(path)
    name = {"win32": "zerodsp.dll", "darwin": "libzerodsp.dylib"}.get(sys.platform, "libzerodsp.so")
    here = Path(__file__).resolve().parent
    for path in (here / name, here.parent.parent.parent / "target" / "release" / name):
        if path.is_file():
            return ctypes.CDLL(str(path))
    if found := ctypes.util.find_library("zerodsp"):
        return ctypes.CDLL(found)
    raise ImportError("libzerodsp not found: build it with `make -C protocol lib`, or set ZERODSP_LIB to its path")


def _declare(lib: ctypes.CDLL) -> ctypes.CDLL:
    """Declares the argument and result types of every function of `lib`, as protocol/include/zerodsp.h does."""
    u8, f64, i32, size = ctypes.c_uint8, ctypes.c_double, ctypes.c_int32, ctypes.c_size_t
    buf, u8p, f64p = ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_double)
    signatures = {
        "zerodsp_set": ([u8, u8, u8, f64, u8, buf, size], i32),
        "zerodsp_set_eq": ([u8, u8, u8, f64, f64, f64, u8p, buf, size], i32),
        "zerodsp_poll": ([u8, buf, size], i32),
        "zerodsp_decode": ([buf, size, u8p, u8p, u8p, f64p, u8p], i32),
        "zerodsp_verified": ([u8, u8, u8], i32),
        "zerodsp_range": ([u8, f64p, f64p, f64p], i32),
        "zerodsp_frame_len": ([buf, size], i32),
        "zerodsp_reply_len": ([buf, size], i32),
        "zerodsp_reply_seq": ([buf, size], i32),
        "zerodsp_seq_next": ([u8], u8),
        "zerodsp_strerror": ([i32], ctypes.c_char_p),
        "zerodsp_version": ([], ctypes.c_char_p),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, result
    return lib


_lib = _declare(_load())
