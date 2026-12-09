"""The simulator's Tkinter window: status, channel table, EQ of one channel, frame log.

The layout is in simulator/README.md, "How the window looks". Tkinter is not thread-safe: client threads put
events on a queue, and the Tk thread drains it every `DRAIN_MS`. Only the Tk thread touches widgets.
"""

from __future__ import annotations

import queue
import signal
import sys
import time
import tkinter as tk
from collections import deque
from collections.abc import Iterable
from tkinter import filedialog, messagebox, ttk

from zerodsp import BANDS, Channel, Param

from . import words
from .core import Key, Kind, Unit, band_row, channel_row, pair_head
from .server import Closed, Connected, Event, Received, Server, show_address

DRAIN_MS = 50
STATUS_MS = 500
HIGHLIGHT_S = 2.0
LOG_MAX = 5000
"""Rows the frame log keeps. Older rows go in batches of `LOG_TRIM`."""
LOG_TRIM = 500
RATE_WINDOW_S = 2.0
"""The poll rate counts the polls of the last this many seconds."""

LOG_COLUMNS = {"time": 100, "c": 30, "hex": 470, "decoded": 260, "effect": 220}
CHANNEL_COLUMNS = {"ch": 50, "gain": 80, "delay": 80, "mute": 50, "polarity": 80, "link": 50}
EQ_COLUMNS = {"band": 45, "on": 40, "type": 85, "freq": 85, "q": 45, "gain": 70}
TAG_STYLES = {
    "poll": {"foreground": "gray45"},
    "reply": {"foreground": "gray45"},
    "info": {"foreground": "#1f5fbf"},
    "unread": {"foreground": "#b35c00"},
    "malformed": {"foreground": "#c62828"},
    "jump": {"background": "#fff3b0"},
    "changed": {"background": "#cfe8ff"},
}
KIND_TAGS = {Kind.SET: "set", Kind.POLL: "poll", Kind.UNREAD: "unread", Kind.MALFORMED: "malformed"}

Row = tuple[tuple[str, ...], tuple[str, ...]]
"""A row of the frame log: its cells, and its tags."""


class Window:
    """The window of `server`. Reads the events of `events`, which `server` posts to."""

    def __init__(self, root: tk.Tk, server: Server, events: queue.Queue[Event]) -> None:
        self.root, self.server, self.events = root, server, events
        self.clients = self.frames = self.rows = 0
        self.poll_times: deque[float] = deque()
        self.lit: dict[tuple[str, str], float] = {}
        self.eq_channel = Channel.OUT1
        self.show_polls, self.show_replies = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
        self.paused, self.follow = tk.BooleanVar(value=False), tk.BooleanVar(value=True)
        self.status = tk.StringVar()
        root.title(f"ZeroDSP simulator · {server.unit.model.value} · {show_address(server.address)}")
        root.geometry("1280x800")
        self._build()
        self._show_all(server.snapshot())
        self._tick_status()
        root.after(DRAIN_MS, self._drain)

    # Layout

    def _build(self) -> None:
        ttk.Style(self.root).configure("Treeview", font="TkFixedFont")
        bar = ttk.Frame(self.root, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.status).pack(side="left")
        for text, command in (("Save log", self.save_log), ("Clear log", self.clear_log), ("Reset state", self.reset)):
            ttk.Button(bar, text=text, command=command).pack(side="right", padx=2)
        options = ttk.Frame(self.root, padding=(8, 0))
        options.pack(fill="x")
        for text, var in (("Show polls", self.show_polls), ("Show replies", self.show_replies), ("Pause log", self.paused)):
            ttk.Checkbutton(options, text=text, variable=var).pack(side="left", padx=(0, 16))

        panes = ttk.PanedWindow(self.root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=8, pady=8)
        upper = ttk.PanedWindow(panes, orient="horizontal")
        panes.add(upper, weight=1)
        box = ttk.LabelFrame(upper, text="Channels", padding=4)
        upper.add(box, weight=3)
        self.channels = tree(box, CHANNEL_COLUMNS, height=len(Channel))
        self.channels.bind("<ButtonRelease-1>", self._pin)
        self.eq_box = ttk.LabelFrame(upper, padding=4)
        upper.add(self.eq_box, weight=2)
        follow = ttk.Checkbutton(self.eq_box, text="Follow the last EQ frame", variable=self.follow)
        follow.configure(command=lambda: self._show_eq(self.server.snapshot(), ()))
        follow.pack(anchor="w")
        self.eq = tree(self.eq_box, EQ_COLUMNS, height=BANDS)
        box = ttk.LabelFrame(panes, text="Frames", padding=4)
        panes.add(box, weight=2)
        self.log = tree(box, LOG_COLUMNS, height=14, scroll=True, anchor="w")
        self.log.bind("<Control-c>", self.copy)
        for ch in Channel:
            self.channels.insert("", "end", iid=ch.name, values=())
        for band in range(1, BANDS + 1):
            self.eq.insert("", "end", iid=str(band), values=())

    # Events

    def _drain(self) -> None:
        """Handles every queued event, then updates the tables once and appends the new log rows."""
        changed: set[Key] = set()
        rows: list[Row] = []
        try:
            while True:
                self._handle(self.events.get_nowait(), changed, rows)
        except queue.Empty:
            pass
        if changed:
            self._show(changed)
        if rows and not self.paused.get():
            self._append(rows)
        self.root.after(DRAIN_MS, self._drain)

    def _handle(self, event: Event, changed: set[Key], rows: list[Row]) -> None:
        """Counts `event`, adds the controls it changed to `changed`, and the log rows it shows to `rows`."""
        match event:
            case Connected(client, peer):
                self.clients += 1
                rows.append(info(client, f"connected from {peer}"))
            case Closed(client, reason, frames, polls, leftover):
                self.clients -= 1
                tail = f", {leftover} bytes left over" if leftover else ""
                rows.append(info(client, f"{reason}: {frames} frames, {polls} polls{tail}"))
            case Received(client, when, frame, out):
                if out.kind is Kind.POLL:
                    self.poll_times.append(when)
                    if not self.show_polls.get():
                        return
                else:
                    self.frames += 1
                if out.command:
                    cmd = out.command
                    changed.add((cmd.param, cmd.channel, cmd.band if cmd.param.is_eq else 0))
                    if cmd.param.is_eq and self.follow.get():
                        self.eq_channel = cmd.channel
                notes, tags = [out.effect] if out.effect else [], [KIND_TAGS[out.kind], "frame"]
                if out.expected is not None:
                    notes.append(f"seq jump: expected {out.expected:02x}")
                    tags.append("jump")
                effect = ", ".join(notes)
                rows.append(((clock(when), str(client), frame.hex(" "), out.text, effect), tuple(tags)))
                if out.reply and self.show_replies.get():
                    rows.append((("", str(client), out.reply.hex(" "), f"reply to {out.seq:02x}", ""), ("reply",)))

    # Tables

    def _show_all(self, values: dict[Key, float]) -> None:
        for ch in Channel:
            self.channels.item(ch.name, values=channel_row(values, ch))
        self._show_eq(values, range(1, BANDS + 1))

    def _show(self, changed: Iterable[Key]) -> None:
        """Updates the rows of the controls in `changed`, and highlights them."""
        values = self.server.snapshot()
        if self.eq_box.cget("text") != eq_title(self.eq_channel, self.follow.get()):
            self._show_eq(values, range(1, BANDS + 1))
        for param, ch, band in changed:
            if param is Param.LINK:
                pair = (pair_head(ch), Channel(pair_head(ch) + 1))
            else:
                pair = (ch,)
            for c in pair:
                self.channels.item(c.name, values=channel_row(values, c))
                self._light(self.channels, c.name)
            if param.is_eq and ch == self.eq_channel:
                self._show_eq(values, (band,))
                self._light(self.eq, str(band))

    def _show_eq(self, values: dict[Key, float], bands: Iterable[int]) -> None:
        self.eq_box.configure(text=eq_title(self.eq_channel, self.follow.get()))
        for band in bands:
            self.eq.item(str(band), values=band_row(values, self.eq_channel, band))

    def _light(self, table: ttk.Treeview, iid: str) -> None:
        """Highlights row `iid` of `table` for `HIGHLIGHT_S`. A later change of the row restarts the delay."""
        self.lit[(str(table), iid)] = time.monotonic()
        table.item(iid, tags=("changed",))

        def unlight() -> None:
            if time.monotonic() - self.lit.get((str(table), iid), 0) >= HIGHLIGHT_S - 0.05:
                table.item(iid, tags=())

        self.root.after(int(HIGHLIGHT_S * 1000), unlight)

    def _pin(self, event: tk.Event) -> None:
        """Shows the EQ of the clicked channel, and stops following EQ frames."""
        iid = self.channels.identify_row(event.y)
        if iid:
            self.eq_channel = Channel[iid]
            self.follow.set(False)
            self._show_eq(self.server.snapshot(), range(1, BANDS + 1))

    # Log

    def _append(self, rows: list[Row]) -> None:
        """Appends `rows` to the log. Keeps it scrolled to the bottom, unless the user scrolled up."""
        at_end = self.log.yview()[1] >= 0.999
        for cells, tags in rows:
            last = self.log.insert("", "end", values=cells, tags=tags)
        self.rows += len(rows)
        if self.rows > LOG_MAX + LOG_TRIM:
            self.log.delete(*self.log.get_children()[: self.rows - LOG_MAX])
            self.rows = LOG_MAX
        if at_end:
            self.log.see(last)

    def frame_hex(self, iids: Iterable[str]) -> list[str]:
        """Returns the hex of each received frame among rows `iids`: replies and notes are left out."""
        return [self.log.set(iid, "hex") for iid in iids if "frame" in self.log.item(iid, "tags")]

    def copy(self, _event: tk.Event | None = None) -> str:
        """Copies the hex of the selected frames, one per line, ready for `zerodsp decode`."""
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.frame_hex(self.log.selection())))
        return "break"

    def save_log(self) -> None:
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".hex", title="Save the frames as hex")
        if path:
            with open(path, "w", encoding="ascii") as f:
                f.writelines(f"{line}\n" for line in self.frame_hex(self.log.get_children()))

    def clear_log(self) -> None:
        self.log.delete(*self.log.get_children())
        self.rows = 0

    def reset(self) -> None:
        if messagebox.askokcancel("Reset state", "Put every control back to its start value?", parent=self.root):
            self.server.reset()
            self._show_all(self.server.snapshot())
            self._append([info(0, "state reset")])

    def _tick_status(self) -> None:
        now = time.time()
        while self.poll_times and now - self.poll_times[0] > RATE_WINDOW_S:
            self.poll_times.popleft()
        rate = len(self.poll_times) / RATE_WINDOW_S
        clients = f"{self.clients} client{'' if self.clients == 1 else 's'}"
        self.status.set(f"{clients} · {self.frames} frames · {rate:.1f} polls/s")
        self.root.after(STATUS_MS, self._tick_status)


def tree(parent: tk.Widget, columns: dict[str, int], height: int, scroll: bool = False, anchor: str = "e") -> ttk.Treeview:
    """Returns a table of `columns`, name to width, packed into `parent`. Cells align to `anchor`, the first to the left."""
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    table = ttk.Treeview(frame, columns=tuple(columns), show="headings", height=height)
    for i, (name, width) in enumerate(columns.items()):
        side = "w" if i == 0 else anchor
        table.heading(name, text=name, anchor=side)
        table.column(name, width=width, anchor=side, stretch=name in ("hex", "decoded", "effect"))
    for tag, style in TAG_STYLES.items():
        table.tag_configure(tag, **style)
    if scroll:
        bar = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
    table.pack(side="left", fill="both", expand=True)
    return table


def info(client: int, text: str) -> Row:
    """Returns a log row that is a note, not a frame. Client 0 means the simulator itself."""
    return (clock(time.time()), str(client) if client else "", "", text, ""), ("info",)


def clock(when: float) -> str:
    """Returns `when`, a `time.time()`, as local time with milliseconds: `12:04:01.231`."""
    return time.strftime("%H:%M:%S", time.localtime(when)) + f".{int(when * 1000) % 1000:03d}"


def eq_title(channel: Channel, follow: bool) -> str:
    return f"EQ · {words.channel_name(channel)}" + ("" if follow else " · pinned")


def run(unit: Unit, address: tuple[str, int]) -> int:
    """Opens the window and serves `unit` on `address` until the window closes or Ctrl-C.

    Returns 1 if there is no display, 2 if `address` cannot be bound.
    """
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print(f"zerodsp-sim: no display ({e}); run with --headless", file=sys.stderr)
        return 1
    events: queue.Queue[Event] = queue.Queue()
    try:
        server = Server(unit, address, events.put)
    except OSError as e:
        root.destroy()
        print(f"zerodsp-sim: {show_address(address)}: {e.strerror or e}", file=sys.stderr)
        return 2
    Window(root, server, events)
    server.start()
    signal.signal(signal.SIGINT, lambda *_: root.quit())
    root.protocol("WM_DELETE_WINDOW", root.quit)
    root.mainloop()
    server.close()
    root.destroy()
    return 0
