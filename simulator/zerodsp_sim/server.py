"""The TCP side of the simulator: one thread per client, one shared unit, one event per frame.

Each frame is handled under one lock and answered at once. Only then does `post` get the event, so a slow
consumer, such as the window, never delays a reply.
"""

from __future__ import annotations

import itertools
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import zerodsp

from .core import PORT, Key, Kind, Outcome, Unit, handle

ACCEPT_POLL_S = 0.2
"""How often the accept loop checks for `close`. Closing a socket does not wake `accept` on Linux."""


@dataclass(frozen=True)
class Connected:
    client: int
    peer: str


@dataclass(frozen=True)
class Received:
    client: int
    time: float
    """When the frame was handled, as `time.time()`."""
    frame: bytes
    outcome: Outcome


@dataclass(frozen=True)
class Closed:
    client: int
    reason: str
    frames: int
    """Frames other than polls."""
    polls: int
    leftover: int
    """Bytes of an incomplete frame when the connection ended."""


Event = Connected | Received | Closed


def parse_address(text: str) -> tuple[str, int]:
    """Returns the host and port of `text`: `host:port`, `[v6]:port`, or a bare host, which gets port 50675.

    Raises ValueError if the port is not a number.
    """
    if text.startswith("["):
        host, _, port = text[1:].partition("]")
        port = port.removeprefix(":")
    elif text.count(":") == 1:
        host, port = text.split(":")
    else:
        host, port = text, ""
    return host, int(port) if port else PORT


def show_address(address: tuple[str, int]) -> str:
    """Returns `address` as `host:port`, with an IPv6 host in brackets."""
    host, port = address[:2]
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


class Server:
    """Serves `unit` on `address`. Calls `post` with each `Event`, from the client threads.

    `post` must be safe to call from several threads, as `queue.Queue.put` is.
    Raises OSError if `address` cannot be bound.
    """

    def __init__(self, unit: Unit, address: tuple[str, int], post: Callable[[Event], None]) -> None:
        self.unit = unit
        self.post = post
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._ids = itertools.count(1)
        family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self._listener = socket.create_server(address, family=family)
        self._listener.settimeout(ACCEPT_POLL_S)
        self.address: tuple[str, int] = self._listener.getsockname()[:2]

    def start(self) -> threading.Thread:
        """Accepts clients on a daemon thread, until `close`. Returns that thread."""
        thread = threading.Thread(target=self.serve_forever, name="accept", daemon=True)
        thread.start()
        return thread

    def serve_forever(self) -> None:
        """Accepts clients until `close`. Each client gets a daemon thread."""
        while not self._closed.is_set():
            try:
                conn, peer = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            client = next(self._ids)
            threading.Thread(target=self._serve, args=(client, conn, peer), name=f"c{client}", daemon=True).start()

    def close(self) -> None:
        """Stops accepting clients. Connected clients are served until they hang up or the process ends."""
        self._closed.set()
        self._listener.close()

    def reset(self) -> None:
        """Puts every control of the unit back to its starting value."""
        with self._lock:
            self.unit.reset()

    def snapshot(self) -> dict[Key, float]:
        """Returns a copy of every control's value, taken under the lock."""
        with self._lock:
            return dict(self.unit.values)

    def _serve(self, client: int, conn: socket.socket, peer: tuple) -> None:
        """Serves connection number `client` until it closes."""
        self.post(Connected(client, show_address(peer)))
        pending, last, frames, polls, reason = b"", None, 0, 0, "closed"
        with conn:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            while True:
                try:
                    data = conn.recv(4096)
                except OSError as e:
                    reason = e.strerror or str(e)
                    break
                if not data:
                    break
                found, pending = zerodsp.split(pending + data)
                for frame in found:
                    with self._lock:
                        outcome = handle(self.unit, frame, last)
                    if outcome.reply:
                        try:
                            conn.sendall(outcome.reply)
                        except OSError:
                            pass  # the next recv reports the broken connection
                    last = outcome.seq
                    if outcome.kind is Kind.POLL:
                        polls += 1
                    else:
                        frames += 1
                    self.post(Received(client, time.time(), frame, outcome))
        self.post(Closed(client, reason, frames, polls, len(pending)))
