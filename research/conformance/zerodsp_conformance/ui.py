"""The window: the plan on the left, the selected action with its buttons and frames on the right.

The layout is in README.md, "Run a session". Tkinter is not thread-safe: the capture thread puts packets on a
queue, and the Tk thread drains it every `DRAIN_MS`. Only the Tk thread touches widgets and the run.
"""

from __future__ import annotations

import queue
import shutil
import time
import tkinter as tk
from collections import deque
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk

from .decode import Decoder, Frame, Kind, Packet
from .run import COUNTED_ONLY, Result, Run, Status

DRAIN_MS = 100
DRAIN_MAX = 2000
"""Packets handled per drain, so that a fast replay never freezes the window."""
STATUS_MS = 500
SAVE_S = 5.0
"""How often new frames alone get the run saved. A change of status or message saves at once."""
LOG_MAX = 5000
"""Rows the live log keeps. Older rows go in batches of `LOG_TRIM`."""
LOG_TRIM = 500
RATE_WINDOW_S = 2.0
GRAB_DELAY_MS = 600
"""Time for the window to get out of the way before a screen grab."""

FRAME_COLUMNS = {"time": 95, "unit": 115, "kind": 95, "meaning": 430, "hex": 420}
SHAPE_COLUMNS = {"count": 55, "shape": 230, "text": 420, "actions": 260, "example": 330}
MARKS = {Status.PENDING: "", **{s: s.value for s in Status if s is not Status.PENDING}}
"""What the plan shows of each status. Plain ASCII: Tk's default fonts on Linux lack most symbols."""
STATUS_STYLES = {
    Status.RUNNING: {"background": "#fff3b0"},
    Status.PASS: {"foreground": "#1b7f3b"},
    Status.FAIL: {"foreground": "#c62828"},
    Status.DONE: {"foreground": "#1f5fbf"},
    Status.SKIPPED: {"foreground": "gray50"},
}
KIND_STYLES = {
    Kind.POLL: {"foreground": "gray55"},
    Kind.POLL_REPLY: {"foreground": "gray55"},
    Kind.ANNOUNCE: {"foreground": "gray55"},
    Kind.REPLY: {"foreground": "gray40"},
    Kind.UNKNOWN: {"foreground": "#c62828"},
    Kind.CONNECTION: {"foreground": "#1f5fbf"},
    Kind.OTHER: {"foreground": "#7b3fa0"},
    "new": {"background": "#cfe8ff"},
}

Opener = Callable[[str | None, Callable[[Packet], None]], object]
"""Opens a packet source on an interface, or on nothing for a replay, that calls the given sink. Has start and stop."""


class Window:
    """The window of `run`. `opener` opens the capture; `choices` lists the interfaces, empty for a replay.

    If `iface` is given, or `choices` is empty, the capture starts at once. Otherwise the operator picks one.
    """

    def __init__(self, root: tk.Tk, run: Run, opener: Opener, choices: list[tuple[str, str]], iface: str | None = None):
        self.root, self.run, self.opener, self.choices = root, run, opener, choices
        self.packets: queue.Queue[Packet] = queue.Queue()
        self.decoder = Decoder()
        self.source = None
        self.selected: str | None = None
        self.frames = self.not_understood = 0
        self.poll_times: dict[str, deque[float]] = {}
        self.saved_at = 0.0
        self.dirty = False
        self.show_polls, self.show_other, self.paused = (tk.BooleanVar(value=v) for v in (False, True, False))
        self.message, self.status, self.elapsed = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.message.trace_add("write", self._on_message)
        self._loading = False
        root.title(f"ZeroDSP conformance · {run.folder.name}")
        root.geometry("1440x900")
        self._build()
        self._fill_plan()
        self.select(run.next_pending() or run.plan.actions[0].id)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-Return>", lambda _: self.start_or_done())
        if iface or not choices:
            self.capture(iface)
        root.after(DRAIN_MS, self._drain_loop)
        root.after(STATUS_MS, self._tick)

    # Layout

    def _build(self) -> None:
        ttk.Style(self.root).configure("Treeview", rowheight=20)
        big = font.nametofont("TkDefaultFont").copy()
        big.configure(size=big.cget("size") + 4, weight="bold")
        bar = ttk.Frame(self.root, padding=(8, 6))
        bar.pack(fill="x")
        self.iface = ttk.Combobox(bar, state="readonly", width=60, values=[label for _, label in self.choices])
        self.capture_button = ttk.Button(bar, text="Capture", command=lambda: self.capture(self._chosen()))
        if self.choices:
            self.iface.current(0)
            self.iface.pack(side="left")
            self.capture_button.pack(side="left", padx=6)
        ttk.Label(bar, textvariable=self.status).pack(side="left", padx=8)

        panes = ttk.PanedWindow(self.root, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        left = ttk.Frame(panes)
        panes.add(left, weight=0)
        self.plan = ttk.Treeview(left, columns=("status",), selectmode="browse")
        self.plan.heading("#0", text="Action", anchor="w")
        self.plan.heading("status", text="Status", anchor="w")
        self.plan.column("#0", width=330)
        self.plan.column("status", width=110, stretch=False)
        for status, style in STATUS_STYLES.items():
            self.plan.tag_configure(status.value, **style)
        scrolled(left, self.plan)
        self.plan.bind("<<TreeviewSelect>>", self._on_select)

        right = ttk.Frame(panes)
        panes.add(right, weight=1)
        card = ttk.Frame(right, padding=(10, 4))
        card.pack(fill="x")
        self.title = ttk.Label(card, font=big)
        self.title.pack(anchor="w")
        self.where = ttk.Label(card, foreground="gray40")
        self.where.pack(anchor="w")
        self.instruction = ttk.Label(card, wraplength=900, justify="left", padding=(0, 6))
        self.instruction.pack(anchor="w")
        self.caution = ttk.Label(card, wraplength=900, justify="left", foreground="#b35c00")
        self.caution.pack(anchor="w")
        self.expect = ttk.Label(card, wraplength=900, justify="left", font="TkFixedFont", padding=(0, 6))
        self.expect.pack(anchor="w")

        buttons = ttk.Frame(card)
        buttons.pack(fill="x", pady=4)
        self.start_button = ttk.Button(buttons, text="Start", command=self.start)
        self.done_button = ttk.Button(buttons, text="Done", command=self.done)
        self.skip_button = ttk.Button(buttons, text="Skip", command=self.skip)
        for b in (self.start_button, self.done_button, self.skip_button):
            b.pack(side="left", padx=(0, 6))
        ttk.Label(buttons, textvariable=self.elapsed).pack(side="left", padx=10)
        ttk.Label(buttons, text="Ctrl+Enter: Start, then Done", foreground="gray50").pack(side="right")

        note = ttk.Frame(card)
        note.pack(fill="x", pady=2)
        ttk.Label(note, text="Message", width=11).pack(side="left")
        ttk.Entry(note, textvariable=self.message).pack(side="left", fill="x", expand=True)
        shot = ttk.Frame(card)
        shot.pack(fill="x", pady=2)
        ttk.Label(shot, text="Screenshot", width=11).pack(side="left")
        grab = ttk.Button(shot, text="Grab screen", command=self.grab_screen)
        paste = ttk.Button(shot, text="Paste", command=self.paste_screenshot)
        for b in (grab, paste, ttk.Button(shot, text="File...", command=self.pick_screenshot)):
            b.pack(side="left", padx=(0, 6))
        if not has_pillow():
            for b in (grab, paste):
                b.state(["disabled"])
        self.shot = ttk.Label(shot, foreground="gray40")
        self.shot.pack(side="left", padx=6)
        self.result = ttk.Label(card, font="TkFixedFont", justify="left", padding=(0, 6))
        self.result.pack(anchor="w")

        lower = ttk.Frame(right, padding=(10, 0))
        lower.pack(fill="both", expand=True)
        options = ttk.Frame(lower)
        options.pack(fill="x")
        for text, var in (("Show other traffic", self.show_other), ("Show polls, poll replies and announcements (live)", self.show_polls),
                          ("Pause the live log", self.paused)):
            ttk.Checkbutton(options, text=text, variable=var, command=self._refilter).pack(side="left", padx=(0, 16))
        tabs = ttk.Notebook(lower)
        tabs.pack(fill="both", expand=True)
        page = ttk.Frame(tabs, padding=4)
        tabs.add(page, text="Frames of this action")
        self.action_log = frame_tree(page)
        page = ttk.Frame(tabs, padding=4)
        tabs.add(page, text="Live")
        self.live_log = frame_tree(page)
        page = ttk.Frame(tabs, padding=4)
        tabs.add(page, text="Not understood")
        self.shapes = ttk.Treeview(page, columns=list(SHAPE_COLUMNS), show="headings")
        for name, width in SHAPE_COLUMNS.items():
            self.shapes.heading(name, text=name.capitalize(), anchor="w")
            self.shapes.column(name, width=width, stretch=name == "text", anchor="w")
        scrolled(page, self.shapes)

    def _fill_plan(self) -> None:
        """Lists the actions under one row per group. A group seen again later gets a row of its own."""
        group, parent = None, ""
        for a in self.run.plan.actions:
            if a.group != group:
                group = a.group
                parent = self.plan.insert("", "end", text=group, open=True)
            self.plan.insert(parent, "end", iid=a.id, text=a.title)
            self._mark(a.id)

    def _mark(self, action_id: str) -> None:
        r = self.run.results[action_id]
        warn = f" · {r.unknown} ?" if r.unknown else ""
        self.plan.item(action_id, values=(MARKS[r.status] + warn,), tags=(r.status.value,))

    # Selection

    def select(self, action_id: str) -> None:
        self.plan.selection_set(action_id)
        self.plan.see(action_id)
        self._show(action_id)

    def _on_select(self, _event=None) -> None:
        picked = self.plan.selection()
        if picked and picked[0] in self.run.results and picked[0] != self.selected:
            self._show(picked[0])

    def _show(self, action_id: str) -> None:
        """Shows `action_id`: its text, its result, its frames, and the buttons that apply."""
        self.selected = action_id
        a, r = self.run.action(action_id), self.run.results[action_id]
        self.title.configure(text=a.title)
        wait = f" · wait {a.wait_s} s before Done" if a.wait_s else ""
        self.where.configure(text=f"{a.group} · {a.id}{wait}")
        self.instruction.configure(text=a.instruction)
        self.caution.configure(text=f"Caution: {a.caution}")
        if a.caution:
            self.caution.pack(anchor="w", after=self.instruction)
        else:
            self.caution.pack_forget()
        self.expect.configure(text="Expects: " + "  ->  ".join(a.expect) if a.expect else "Expects nothing: records what happens.")
        self._loading = True
        self.message.set(r.message)
        self._loading = False
        self.shot.configure(text=r.screenshot or "none")
        self._show_result(r)
        self.action_log.delete(*self.action_log.get_children())
        append(self.action_log, [f for f in r.frames if self._shown(f)])
        self._buttons()

    def _refilter(self) -> None:
        """Shows the frames of the selected action again, through the traffic filter just changed."""
        if self.selected:
            self._show(self.selected)

    def _show_result(self, r: Result) -> None:
        counts = ", ".join(f"{n} {kind}" for kind, n in sorted(r.counts.items())) or "no frame yet"
        lines = [f"{MARKS[r.status] or 'pending'} · {counts}", *r.check]
        self.result.configure(text="\n".join(lines), foreground=STATUS_STYLES.get(r.status, {}).get("foreground", ""))

    def _buttons(self) -> None:
        running = self.run.current is not None
        mine = self.run.current == self.selected
        status = self.run.results[self.selected].status
        self.start_button.configure(text="Start" if status is Status.PENDING else "Start again")
        self.start_button.state(["disabled"] if running or self.source is None else ["!disabled"])
        self.done_button.state(["!disabled"] if mine else ["disabled"])
        self.skip_button.state(["!disabled"] if mine or (not running and status is Status.PENDING) else ["disabled"])

    # Actions

    def start_or_done(self) -> None:
        if self.run.current == self.selected:
            self.done()
        elif self.run.current is None:
            self.start()

    def start(self) -> None:
        """Starts the selected action. One already finished is started again, its frames replaced, if confirmed."""
        r = self.run.results[self.selected]
        if r.status is not Status.PENDING:
            if not messagebox.askyesno("Start again?", f"Its {len(r.frames)} frames and its result are replaced.",
                                       parent=self.root):
                return
        self._drain()
        self.run.start(self.selected, time.time())
        self._changed(self.selected)

    def done(self) -> None:
        """Finishes the running action, after the frames already captured, checks it, and selects the next one."""
        action_id = self.run.current
        wait = self.run.action(action_id).wait_s
        started = self.run.results[action_id].started or time.time()
        if wait and time.time() - started < wait:
            if not messagebox.askyesno("Done already?", f"This action asks to wait {wait} s.", parent=self.root):
                return
        self._drain()
        self.run.finish(time.time())
        self._changed(action_id)
        if following := self.run.next_pending(action_id):
            self.select(following)

    def skip(self) -> None:
        action_id = self.selected
        self.run.skip(action_id, time.time())
        self._changed(action_id)
        if following := self.run.next_pending(action_id):
            self.select(following)

    def _changed(self, action_id: str) -> None:
        """Shows the new state of `action_id`, and saves the run."""
        self._mark(action_id)
        if action_id == self.selected:
            self._show(action_id)
        self._buttons()
        self.save()

    def _on_message(self, *_) -> None:
        if not self._loading and self.selected:
            self.run.results[self.selected].message = self.message.get()
            self.dirty = True

    # Screenshots

    def _screenshot_path(self, suffix: str) -> Path:
        folder = self.run.folder / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{self.selected}{suffix}"

    def _attach(self, path: Path) -> None:
        r = self.run.results[self.selected]
        r.screenshot = path.relative_to(self.run.folder).as_posix()
        self.shot.configure(text=r.screenshot)
        self.save()

    def grab_screen(self) -> None:
        """Hides the window, grabs every screen, shows the window again, and attaches the image."""
        self.root.iconify()
        self.root.after(GRAB_DELAY_MS, self._grab)

    def _grab(self) -> None:
        from PIL import ImageGrab

        try:
            image = ImageGrab.grab(all_screens=True)
        except OSError as e:
            messagebox.showerror("Grab screen", str(e), parent=self.root)
            return
        finally:
            self.root.deiconify()
        path = self._screenshot_path(".png")
        image.save(path)
        self._attach(path)

    def paste_screenshot(self) -> None:
        """Attaches the image on the clipboard, or the first image file copied there."""
        from PIL import Image, ImageGrab

        content = ImageGrab.grabclipboard()
        if isinstance(content, Image.Image):
            path = self._screenshot_path(".png")
            content.save(path)
            self._attach(path)
        elif isinstance(content, list) and content:
            self._copy(Path(content[0]))
        else:
            messagebox.showinfo("Paste", "The clipboard holds no image.", parent=self.root)

    def pick_screenshot(self) -> None:
        name = filedialog.askopenfilename(parent=self.root, title="Screenshot",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.gif"), ("Any file", "*")])
        if name:
            self._copy(Path(name))

    def _copy(self, source: Path) -> None:
        path = self._screenshot_path(source.suffix.lower())
        shutil.copyfile(source, path)
        self._attach(path)

    # Capture and frames

    def _chosen(self) -> str | None:
        i = self.iface.current()
        return self.choices[i][0] if i >= 0 else None

    def capture(self, iface: str | None) -> None:
        """Opens the capture on `iface`, or the replay. Reports an error, and lets the operator pick again."""
        try:
            source = self.opener(iface, self.packets.put)
            source.start()
        except Exception as e:  # noqa: BLE001: Scapy raises many kinds: no Npcap, no rights, unknown interface
            messagebox.showerror("Capture", f"Cannot capture on {iface}:\n{e}", parent=self.root)
            return
        self.source = source
        self.run.info["source"] = getattr(source, "label", str(iface))
        self.iface.state(["disabled"])
        self.capture_button.state(["disabled"])
        self._buttons()
        self.save()

    def _drain_loop(self) -> None:
        self._drain()
        self.root.after(DRAIN_MS, self._drain_loop)

    def _drain(self) -> None:
        """Decodes up to `DRAIN_MAX` queued packets, files their frames in the run, and shows them."""
        live, mine = [], []
        for _ in range(DRAIN_MAX):
            try:
                packet = self.packets.get_nowait()
            except queue.Empty:
                break
            for frame in self.decoder.feed(packet):
                self._count(frame)
                self.run.add(frame)
                if self._shown(frame, live=True):
                    live.append(frame)
                if self.run.current and self.run.current == self.selected and self._shown(frame):
                    mine.append(frame)
        if live and not self.paused.get():
            append(self.live_log, live)
            rows = self.live_log.get_children()
            if len(rows) > LOG_MAX:
                self.live_log.delete(*rows[:LOG_TRIM])
        if mine:
            append(self.action_log, mine)
            self._show_result(self.run.results[self.selected])
        if live or mine:
            self.dirty = True

    def _count(self, frame: Frame) -> None:
        self.frames += 1
        if frame.kind is Kind.POLL:
            self.poll_times.setdefault(frame.unit, deque()).append(time.monotonic())
        if frame.kind is Kind.UNKNOWN:
            self.not_understood += 1
            if self.run.current:
                self._mark(self.run.current)

    def _shown(self, frame: Frame, live: bool = False) -> bool:
        """Returns whether the filters show `frame`: in the live log if `live`, else among the action's frames."""
        if frame.kind in COUNTED_ONLY:
            return live and self.show_polls.get()
        return frame.kind is not Kind.OTHER or self.show_other.get()

    def _tick(self) -> None:
        """Refreshes the status line, the timer and the not-understood table. Saves if frames came in."""
        now = time.monotonic()
        rates = []
        for unit, times in self.poll_times.items():
            while times and times[0] < now - RATE_WINDOW_S:
                times.popleft()
            rates.append(f"{unit} {len(times) / RATE_WINDOW_S:.1f} polls/s")
        source = self.run.info.get("source", "not capturing: pick an interface")
        tally = self.run.tally()
        progress = f"{sum(tally.values()) - tally['pending']}/{sum(tally.values())} actions"
        units = " · ".join(rates) or "no unit seen"
        self.status.set(f"{source} · {self.frames} frames · {units} · {self.not_understood} not understood · {progress}")
        if self.run.current:
            r, wait = self.run.results[self.run.current], self.run.action(self.run.current).wait_s
            spent = time.time() - (r.started or time.time())
            self.elapsed.set(f"{self.run.current}: {spent:.0f} s" + (f" of {wait} s" if wait else ""))
        else:
            self.elapsed.set("")
        self._show_shapes()
        if self.dirty and time.monotonic() - self.saved_at > SAVE_S:
            self.save()
        self.root.after(STATUS_MS, self._tick)

    def _show_shapes(self) -> None:
        rows = sorted(self.run.shapes.items(), key=lambda kv: -kv[1].count)
        self.shapes.delete(*self.shapes.get_children())
        for key, s in rows:
            self.shapes.insert("", "end", values=(s.count, key, s.text, ", ".join(s.actions), s.example))

    def save(self) -> None:
        self.run.save()
        self.saved_at, self.dirty = time.monotonic(), False

    def close(self) -> None:
        """Stops the capture, saves the run, and closes. An action still running comes back pending on resume."""
        if self.source is not None:
            self.source.stop()
        self._drain()
        self.save()
        self.root.destroy()


def has_pillow() -> bool:
    try:
        import PIL.ImageGrab  # noqa: F401
    except ImportError:
        return False
    return True


def scrolled(parent: ttk.Frame, tree: ttk.Treeview) -> None:
    bar = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)


def frame_tree(parent: ttk.Frame) -> ttk.Treeview:
    """Returns a table of frames in `parent`, coloured by kind. Ctrl+C copies the selected rows."""
    tree = ttk.Treeview(parent, columns=list(FRAME_COLUMNS), show="headings")
    for name, width in FRAME_COLUMNS.items():
        tree.heading(name, text=name.capitalize(), anchor="w")
        tree.column(name, width=width, stretch=name in ("meaning", "hex"), anchor="w")
    for kind, style in KIND_STYLES.items():
        tree.tag_configure(kind if isinstance(kind, str) else kind.value, **style)
    tree.bind("<Control-c>", lambda _: copy_rows(tree))
    scrolled(parent, tree)
    return tree


def append(tree: ttk.Treeview, frames: list[Frame]) -> None:
    """Appends a row per frame to `tree`, and scrolls to the last one."""
    last = ""
    for f in frames:
        when = time.strftime("%H:%M:%S", time.localtime(f.t)) + f".{int(f.t % 1 * 1000):03d}"
        tags = (f.kind.value, "new") if f.new else (f.kind.value,)
        last = tree.insert("", "end", values=(when, f.unit, f.kind.value, f.text, f.data.hex(" ")), tags=tags)
    if last:
        tree.see(last)


def copy_rows(tree: ttk.Treeview) -> None:
    rows = ["\t".join(map(str, tree.item(i, "values"))) for i in tree.selection()]
    tree.clipboard_clear()
    tree.clipboard_append("\n".join(rows))

