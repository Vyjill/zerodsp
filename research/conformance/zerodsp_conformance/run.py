"""A run of a plan: what the operator did and when, and the frames each action caused. Saved as `run.json`.

The window drives it; it does no I/O but `save` and `load`. The file is described in README.md, "What a run writes".
A frame belongs to the action running when it arrives, else to `between`.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

from .decode import Frame, Kind
from .plan import Action, Plan, check

FORMAT = "zerodsp-conformance-run"
COUNTED_ONLY = (Kind.POLL, Kind.POLL_REPLY, Kind.ANNOUNCE)
"""Kinds counted but not kept in the run file: 16 polls and 1 announcement a second per unit. The pcap keeps them."""
NOT_UNDERSTOOD = (Kind.UNKNOWN, Kind.OTHER)


class Status(Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASS = "pass"
    """Every expected command was captured, in order."""
    FAIL = "fail"
    """An expected command is missing."""
    DONE = "done"
    """Done, on an action that expects nothing."""
    SKIPPED = "skipped"


@dataclass
class Result:
    """What happened to one action. Times are Unix seconds."""

    status: Status = Status.PENDING
    started: float | None = None
    finished: float | None = None
    message: str = ""
    screenshot: str = ""
    """Path of the screenshot, relative to the run folder."""
    frames: list[Frame] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    check: list[str] = field(default_factory=list)

    @property
    def unknown(self) -> int:
        """Returns how many control frames of this action are not understood."""
        return self.counts[Kind.UNKNOWN.value]

    def to_json(self) -> dict:
        out: dict = {"status": self.status.value}
        for key in ("started", "finished"):
            if (t := getattr(self, key)) is not None:
                out[key] = stamp(t)
                out[f"{key}_t"] = round(t, 3)
        for key in ("message", "screenshot", "check"):
            if value := getattr(self, key):
                out[key] = value
        out["counts"] = dict(self.counts)
        out["frames"] = [f.to_json() for f in self.frames]
        return out

    @staticmethod
    def from_json(data: dict) -> Result:
        """Reads a result that `to_json` wrote. A result still running when saved comes back pending."""
        status = Status(data["status"])
        r = Result(Status.PENDING if status is Status.RUNNING else status, data.get("started_t"), data.get("finished_t"))
        r.message, r.screenshot, r.check = data.get("message", ""), data.get("screenshot", ""), data.get("check", [])
        r.counts = Counter(data.get("counts", {}))
        r.frames = [Frame.from_json(f) for f in data.get("frames", [])]
        return r


@dataclass
class Shape:
    """Frames not understood that look alike: how many, in which actions, and one example."""

    text: str
    example: str
    count: int = 0
    actions: list[str] = field(default_factory=list)


class Run:
    """The results of every action of `plan`, saved under `folder`. `info` describes the capture."""

    def __init__(self, plan: Plan, folder: Path, info: dict | None = None) -> None:
        self.plan, self.folder, self.info = plan, folder, info or {}
        self.created = time.time()
        self.results = {a.id: Result() for a in plan.actions}
        self.current: str | None = None
        self.between = Result()
        self.shapes: dict[str, Shape] = {}

    @property
    def path(self) -> Path:
        return self.folder / "run.json"

    def action(self, action_id: str):
        return next(a for a in self.plan.actions if a.id == action_id)

    def next_pending(self, after: str | None = None) -> str | None:
        """Returns the first pending action after `after`, else the first pending one. None if none is left."""
        ids = [a.id for a in self.plan.actions]
        start = ids.index(after) + 1 if after in ids else 0
        for i in ids[start:] + ids[:start]:
            if self.results[i].status is Status.PENDING:
                return i
        return None

    def start(self, action_id: str, t: float) -> None:
        """Starts `action_id` at `t`: its earlier frames, check and status are dropped. Finishes nothing."""
        if self.current is not None:
            raise RuntimeError(f"{self.current} is still running")
        r = self.results[action_id]
        r.status, r.started, r.finished = Status.RUNNING, t, None
        r.frames, r.counts, r.check = [], Counter(), []
        self.current = action_id

    def add(self, frame: Frame) -> None:
        """Files `frame` under the running action, else under `between`, and counts it."""
        r = self.results[self.current] if self.current else self.between
        r.counts[frame.kind.value] += 1
        if frame.kind not in COUNTED_ONLY:
            r.frames.append(frame)
        if frame.kind in NOT_UNDERSTOOD:
            key = f"{frame.kind.value}: {frame.shape}"
            s = self.shapes.setdefault(key, Shape(frame.text, frame.data[:64].hex(" ")))
            s.count += 1
            where = self.current or "between actions"
            if where not in s.actions:
                s.actions.append(where)

    def finish(self, t: float) -> Result:
        """Finishes the running action at `t`, and checks its expected commands against those captured."""
        if self.current is None:
            raise RuntimeError("no action is running")
        r, action = self.results[self.current], self.action(self.current)
        r.finished = t
        expected = action.commands()
        if expected:
            ok, r.check = check(expected, [f.command for f in r.frames if f.command])
            r.status = Status.PASS if ok else Status.FAIL
        else:
            r.status = Status.DONE
        self.current = None
        return r

    def skip(self, action_id: str, t: float) -> None:
        """Marks `action_id` skipped at `t`. If it runs, it stops, and keeps the frames it got."""
        if self.current == action_id:
            self.current = None
        r = self.results[action_id]
        r.status, r.finished = Status.SKIPPED, t

    def reset(self, action_id: str) -> None:
        """Makes `action_id` pending again, without its frames. Message and screenshot stay."""
        if self.current == action_id:
            self.current = None
        old = self.results[action_id]
        self.results[action_id] = Result(message=old.message, screenshot=old.screenshot)

    def tally(self) -> Counter[str]:
        """Returns how many actions have each status."""
        return Counter(r.status.value for r in self.results.values())

    def to_json(self) -> dict:
        tally = self.tally()
        shapes = sorted(self.shapes.items(), key=lambda kv: -kv[1].count)
        return {
            "format": FORMAT,
            "created": stamp(self.created),
            "created_t": round(self.created, 3),
            "saved": stamp(time.time()),
            "plan": self.plan.name,
            "info": self.info,
            "tally": {s.value: tally[s.value] for s in Status},
            "not_understood": [{"shape": k, "count": s.count, "text": s.text, "example": s.example, "actions": s.actions}
                               for k, s in shapes],
            "actions": [a.to_json() | self.results[a.id].to_json() for a in self.plan.actions],
            "between": self.between.to_json(),
        }

    def save(self) -> None:
        """Writes `run.json` whole, through a temporary file: a crash never leaves half a file."""
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_json(), indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def load(path: Path) -> Run:
        """Reads the run saved at `path`, to resume it. Its plan comes from the file, not from the default plan."""
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != FORMAT:
            raise ValueError(f"{path} is not a run: format is {data.get('format')!r}")
        actions = tuple(Action.from_json(a) for a in data["actions"])
        run = Run(Plan(data["plan"], actions), path.parent, data.get("info", {}))
        run.created = data.get("created_t", run.created)
        for a in data["actions"]:
            run.results[a["id"]] = Result.from_json(a)
        run.between = Result.from_json(data["between"])
        for item in data.get("not_understood", []):
            run.shapes[item["shape"]] = Shape(item["text"], item["example"], item["count"], item["actions"])
        return run


def stamp(t: float) -> str:
    """Returns Unix time `t` as local ISO 8601 with milliseconds and the UTC offset: 2026-12-09T10:31:02.120+01:00."""
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="milliseconds")
