"""Starts the simulator: `python3 -m zerodsp_sim [-l ADDR] [-m MODEL] [--headless] [-v]`. See simulator/README.md."""

from __future__ import annotations

import argparse
import sys

from .core import PORT, Model, Unit
from .server import Server, parse_address, show_address


def main(argv: list[str] | None = None) -> int:
    """Runs the simulator with the options in `argv`, or in `sys.argv` if None. Returns the exit code.

    Exits with 2 if an option is wrong or the address cannot be bound, 1 if the window cannot open.
    """
    parser = argparse.ArgumentParser(
        prog="zerodsp-sim",
        description="Simulates an ADMARK AD42 or AD442 unit: shows, applies and answers the frames clients send.",
    )
    parser.add_argument(
        "-l", "--listen", metavar="ADDR", type=address, default=("127.0.0.1", PORT),
        help=f"address and port to listen on (default 127.0.0.1:{PORT}); 0.0.0.0 accepts other machines",
    )
    parser.add_argument("-m", "--model", choices=("ad42", "ad442"), default="ad42", help="unit to simulate")
    parser.add_argument("--headless", action="store_true", help="no window: one line per frame on stdout")
    parser.add_argument("-v", "--verbose", action="store_true", help="headless: also show polls and replies")
    args = parser.parse_args(argv)
    unit = Unit(Model[args.model.upper()])
    if not args.headless:
        try:
            from . import ui
        except ImportError as e:
            print(f"zerodsp-sim: {e}: install python3-tk, or run with --headless", file=sys.stderr)
            return 1
        return ui.run(unit, args.listen)

    from . import headless

    printer = headless.Printer(sys.stdout, args.verbose)
    try:
        server = Server(unit, args.listen, printer.post)
    except OSError as e:
        print(f"zerodsp-sim: {show_address(args.listen)}: {e.strerror or e}", file=sys.stderr)
        return 2
    return headless.run(server, printer)


def address(text: str) -> tuple[str, int]:
    """Reads option `--listen`. Named so that argparse reports "invalid address value"."""
    return parse_address(text)


if __name__ == "__main__":
    sys.exit(main())
