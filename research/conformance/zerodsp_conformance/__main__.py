"""Command line: opens the window on a new run, a resumed one, or a replayed pcap. `--help` lists the options."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from importlib import metadata
from pathlib import Path

import zerodsp

from .plan import Plan, default
from .run import Run

RUNS = Path(__file__).resolve().parents[1] / "runs"
"""Where runs go by default: research/conformance/runs, which git ignores."""


def main(argv: list[str] | None = None) -> int:
    about = "Asks for each ALLControl action in turn, captures and decodes its frames, and saves the run."
    ap = argparse.ArgumentParser(prog="zerodsp-conformance", description=about)
    ap.add_argument("--iface", help="capture on this interface at once, instead of picking it in the window")
    ap.add_argument("--bpf", help="capture filter, such as 'tcp port 50675 or udp or arp'. Default: every packet")
    ap.add_argument("--plan", type=Path, help="plan file to run instead of the default plan")
    ap.add_argument("--runs", type=Path, default=RUNS, help=f"folder that receives the run folders (default: {RUNS})")
    ap.add_argument("--resume", type=Path, metavar="RUN_JSON", help="go on with the run saved in RUN_JSON")
    ap.add_argument("--replay", type=Path, metavar="PCAP", help="play PCAP instead of capturing: needs no unit and no rights")
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed; 0 plays as fast as it reads (default: 1)")
    ap.add_argument("--list-ifaces", action="store_true", help="list the interfaces, link-local ones first, and exit")
    ap.add_argument("--write-plan", type=Path, metavar="FILE", help="write the default plan to FILE, to edit it, and exit")
    args = ap.parse_args(argv)

    if args.write_plan:
        args.write_plan.write_text(json.dumps(default().to_json(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {args.write_plan}")
        return 0
    from . import capture

    if args.list_ifaces:
        for name, label in capture.interfaces():
            print(f"{name!r:40} {label}")
        return 0

    if args.resume:
        run = Run.load(args.resume)
    else:
        plan = Plan.load(args.plan) if args.plan else default()
        plan.validate()
        run = Run(plan, args.runs / time.strftime("%Y%m%d_%H%M%S"))
    run.info |= {
        "tool": tool_version(),
        "libzerodsp": zerodsp.version(),
        "system": platform.platform(),
        "bpf": args.bpf,
    }
    run.save()
    print(f"run folder: {run.folder}")

    if args.replay:
        def opener(_iface, sink):
            return capture.Replay(args.replay, sink, args.speed)
        choices: list[tuple[str, str]] = []
    else:
        pcap = run.folder / "capture.pcap"
        run.info["pcap"] = pcap.name

        def opener(iface, sink):
            return capture.Live(iface, pcap, sink, args.bpf)
        choices = capture.interfaces()
        if not choices and not args.iface:
            print("no interface to capture on: install Npcap on Windows, or run with capture rights", file=sys.stderr)
            return 2

    import tkinter as tk

    from .ui import Window

    root = tk.Tk()
    Window(root, run, opener, choices, args.iface)
    root.mainloop()
    return 0


def tool_version() -> str:
    """Returns the installed version of this tool, or "source" when it runs from its folder uninstalled."""
    try:
        return metadata.version("zerodsp-conformance")
    except metadata.PackageNotFoundError:
        return "source"


if __name__ == "__main__":
    sys.exit(main())
