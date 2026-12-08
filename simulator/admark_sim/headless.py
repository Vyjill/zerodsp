"""Headless mode: one line per event on stdout; each line read on stdin prints the state. For CI and SSH."""

from __future__ import annotations

import sys
import threading
from typing import TextIO

from .core import Kind, Unit, render
from .server import Closed, Connected, Event, Received, Server, show_address

HEX_WIDTH = 19 * 3 - 1
"""Width of a 19-byte frame in spaced hex, the longest the library builds: frame lines align up to it."""


def lines(event: Event, verbose: bool) -> list[str]:
    """Returns the lines that show `event`. Polls and replies show only if `verbose`."""
    match event:
        case Connected(client, peer):
            return [f"c{client} connected from {peer}"]
        case Closed(client, reason, frames, polls, leftover):
            tail = f", {count(leftover, 'byte')} left over" if leftover else ""
            return [f"c{client} {reason}: {count(frames, 'frame')}, {count(polls, 'poll')}{tail}"]
        case Received(client, _, frame, out):
            if out.kind is Kind.POLL and not verbose:
                return []
            effect = f"   ({out.effect})" if out.effect else ""
            jump = f"   sequence jump: expected {out.expected:02x}" if out.expected is not None else ""
            shown = [f"c{client} > {frame.hex(' '):{HEX_WIDTH}}   {out.text}{effect}{jump}"]
            if verbose and out.reply:
                shown.append(f"c{client} < {out.reply.hex(' ')}")
            return shown
    raise TypeError(f"not an event: {event!r}")


def count(n: int, what: str) -> str:
    """Returns `n` and `what`, plural unless `n` is 1: `3 frames`."""
    return f"{n} {what}{'' if n == 1 else 's'}"


class Printer:
    """Writes lines to `out`, one write and flush per call, so client threads never mix their lines."""

    def __init__(self, out: TextIO, verbose: bool) -> None:
        self.out, self.verbose = out, verbose
        self._lock = threading.Lock()

    def write(self, *text: str) -> None:
        if not text:
            return
        with self._lock:
            self.out.write("\n".join(text) + "\n")
            self.out.flush()

    def post(self, event: Event) -> None:
        """Writes the lines of `event`. The server calls it from its client threads."""
        self.write(*lines(event, self.verbose))


def run(server: Server, printer: Printer) -> int:
    """Serves until Ctrl-C. Each line on stdin prints the state; stdin may close without stopping the server."""
    printer.write(
        f"{server.unit.model.value} simulator listening on {show_address(server.address)}",
        "Enter prints the state. Ctrl-C stops.",
    )

    def show_state() -> None:
        for _ in sys.stdin:
            printer.write(render(Unit(server.unit.model, server.snapshot())).rstrip("\n"), "")

    threading.Thread(target=show_state, name="stdin", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
    return 0
