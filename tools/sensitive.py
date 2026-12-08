#!/usr/bin/env python3
"""Finds or hides sensitive data in the files git would publish.

Sensitive data is each value listed in `.env`, in any spelling, and any public IPv4 address.
Files git ignores are skipped: the captures, their session and progress files, `.env` itself.
If `.env` stops being ignored, the check reports it.

Usage:
    python3 -I tools/sensitive.py check   # lists what is left; exits with 1 if anything is
    python3 -I tools/sensitive.py hide    # replaces values with the dummies of .env.example

Images are not checked: text in a screenshot needs a human eye.
"""

from __future__ import annotations

import ipaddress
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL_FILE = ROOT / ".env"
DUMMY_FILE = ROOT / ".env.example"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp"}
MAC = re.compile(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", re.I)
IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
DUMMY_NETS = [ipaddress.IPv4Network(n) for n in ("203.0.113.0/24", "198.51.100.0/24", "192.0.2.0/24")]


def read_env(path: Path) -> dict[str, str]:
    """Returns the `NAME=value` lines of the file at `path`, in file order.

    Skips blank lines and lines starting with `#`, and strips quotes around a value.
    If the file does not exist, returns an empty dict.
    """
    if not path.exists():
        return {}
    pairs = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep or not value.strip():
            raise SystemExit(f"{path.name}:{number}: expected NAME=value")
        pairs[name.strip()] = value.strip().strip("\"'")
    return pairs


def text_forms(value: str) -> list[str]:
    """Returns the spellings of `value` a text file may hold, always in the same order.

    A MAC gives its colon, dash, space and bare forms, each in lower and upper case.
    Any other value gives itself, its lower case and its upper case.
    Two values of the same kind give lists of the same length, so their forms pair up by index.
    """
    if MAC.fullmatch(value):
        octets = value.lower().split(":")
        return [case(sep.join(octets)) for sep in (":", "-", " ", "") for case in (str.lower, str.upper)]
    return [value, value.lower(), value.upper()]


def binary_forms(value: str) -> list[bytes]:
    """Returns the byte strings that betray `value` in a binary file: its text forms, and the raw 6 bytes of a MAC."""
    forms = [form.encode() for form in text_forms(value)]
    return forms + [bytes.fromhex(value.replace(":", ""))] if MAC.fullmatch(value) else forms


def addresses(text: str) -> list[ipaddress.IPv4Address]:
    """Returns the valid IPv4 addresses written in `text`. Skips dotted quads out of range, such as 999.1.1.1."""
    found = []
    for word in IPV4.findall(text):
        try:
            found.append(ipaddress.IPv4Address(word))
        except ValueError:
            pass
    return found


def public_ips(text: str) -> set[str]:
    """Returns the public IPv4 addresses written in `text`.

    Private, link-local, multicast, reserved and documentation addresses are not public.
    """
    return {str(a) for a in addresses(text) if a.is_global}


def dummy_ips(public: Iterable[str], taken: set[str]) -> dict[str, str]:
    """Maps each address of `public` to a documentation address (RFC 5737), in address order.

    Never hands out an address of `taken`, so a later run cannot reuse a dummy already written.
    Exits when the 762 documentation addresses run out.
    """
    free = (str(a) for net in DUMMY_NETS for a in net.hosts() if str(a) not in taken)
    mapping = {}
    for ip in sorted(set(public), key=ipaddress.IPv4Address):
        dummy = next(free, None)
        if dummy is None:
            raise SystemExit("hide: more public IPv4 addresses than documentation addresses")
        mapping[ip] = dummy
    return mapping


def form_pairs(real: dict[str, str], dummy: dict[str, str]) -> list[tuple[str, str]]:
    """Pairs each spelling of each value of `real` with the same spelling of its dummy in `dummy`.

    Exits when a name has no dummy, when a value looks like an IPv4 address, or when a value
    and its dummy differ in kind (MAC or not). Longer spellings come first, so a value that
    contains another is replaced whole.
    """
    pairs = []
    for name, value in real.items():
        if name not in dummy:
            raise SystemExit(f".env.example: no dummy for {name}")
        if IPV4.fullmatch(value) or IPV4.fullmatch(dummy[name]):
            raise SystemExit(f"{name}: IPv4 values are not supported; public ones are hidden by rule")
        if bool(MAC.fullmatch(value)) != bool(MAC.fullmatch(dummy[name])):
            raise SystemExit(f"{name}: the value and its dummy must both be MACs, or both not")
        pairs += zip(text_forms(value), text_forms(dummy[name]))
    return sorted(set(pairs), key=lambda pair: -len(pair[0]))


def hide_text(text: str, pairs: list[tuple[str, str]], ip_map: dict[str, str]) -> str:
    """Returns `text` with each real spelling of `pairs` replaced by its dummy, and each address of `ip_map` by its dummy.

    Addresses are replaced whole: 192.0.2.1 never matches inside 192.0.2.10.
    """
    for real, dummy in pairs:
        text = text.replace(real, dummy)
    if ip_map:
        text = IPV4.sub(lambda m: ip_map.get(m.group(0), m.group(0)), text)
    return text


def publishable_files() -> list[Path]:
    """Returns the files git would publish, sorted: tracked ones, and untracked ones no `.gitignore` excludes.

    Uses the project's repository. When the folder is not one yet, uses a throwaway repository
    outside it, so the answer follows the same `.gitignore` files.
    """
    if shutil.which("git") is None:
        raise SystemExit("git not found: it decides which files are ignored")
    listing = ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    with tempfile.TemporaryDirectory() as scratch:
        if (ROOT / ".git").exists():
            command = ["git", "-C", str(ROOT), *listing]
        else:
            subprocess.run(["git", "init", "-q", "--bare", scratch], check=True)
            command = ["git", f"--git-dir={scratch}", f"--work-tree={ROOT}", "-C", str(ROOT), *listing]
        names = subprocess.run(command, capture_output=True, check=True).stdout.decode().split("\0")
    return sorted(ROOT / name for name in names if name and (ROOT / name).is_file())


def read_text(path: Path) -> str | None:
    """Returns the content of the file at `path` as text, line endings untouched, or None if it is not UTF-8."""
    try:
        return path.read_bytes().decode()
    except UnicodeDecodeError:
        return None


def pdf_text(path: Path) -> str | None:
    """Returns the text of the PDF at `path`, through pdftotext. Returns None if pdftotext is not installed."""
    if shutil.which("pdftotext") is None:
        return None
    return subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, check=True).stdout


def text_findings(text: str, forms: dict[str, list[str]]) -> Counter[str]:
    """Counts, per name of `forms`, the lines of `text` holding one of its spellings. Counts public IPv4 addresses too."""
    found: Counter[str] = Counter()
    for line in text.splitlines():
        found.update(name for name, spellings in forms.items() if any(s in line for s in spellings))
        if public_ips(line):
            found["public IPv4 address"] += 1
    return found


def check() -> int:
    """Prints every sensitive value left in the files git would publish. Returns 1 if anything is found, else 0."""
    real = read_env(REAL_FILE)
    if not real:
        print("check: no .env, so only public IPv4 addresses are checked")
    forms = {name: text_forms(value) for name, value in real.items()}
    raw = {name: binary_forms(value) for name, value in real.items()}
    findings, skipped = [], []
    for path in publishable_files():
        rel = path.relative_to(ROOT)
        if path.suffix in IMAGE_SUFFIXES:
            skipped.append(str(rel))
            continue
        text = pdf_text(path) if path.suffix == ".pdf" else read_text(path)
        if text is not None:
            found = text_findings(text, forms)
        elif path.suffix == ".pdf":
            skipped.append(f"{rel} (pdftotext not installed)")
            continue
        else:
            data = path.read_bytes()
            found = Counter({name: sum(data.count(b) for b in spellings) for name, spellings in raw.items()})
        if +found:
            findings.append(f"{rel}: " + ", ".join(f"{what} {count}" for what, count in sorted(found.items()) if count))
    print("\n".join(findings) or "check: no sensitive data found")
    if skipped:
        print("check: not checked, look at them yourself:", ", ".join(skipped))
    return 1 if findings else 0


def hide() -> int:
    """Replaces every sensitive value in the text files git would publish, in place. Returns 0.

    Values of `.env` get the dummy of the same name in `.env.example`. Public IPv4 addresses
    get documentation addresses. Never rewrites `.env` or `.env.example`. A PDF is not edited:
    rebuild it from its source.
    """
    real, dummy = read_env(REAL_FILE), read_env(DUMMY_FILE)
    if not real:
        raise SystemExit("hide: .env is missing or empty, so there is nothing to hide")
    pairs = form_pairs(real, dummy)
    texts = {p: t for p in publishable_files()
             if p not in (REAL_FILE, DUMMY_FILE) and p.suffix != ".pdf" and (t := read_text(p)) is not None}
    taken = {str(a) for t in texts.values() for a in addresses(t) if any(a in net for net in DUMMY_NETS)}
    ip_map = dummy_ips((ip for t in texts.values() for ip in public_ips(t)), taken)
    for path, text in texts.items():
        hidden = hide_text(text, pairs, ip_map)
        if hidden != text:
            path.write_bytes(hidden.encode())
            print(f"hide: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    commands = {"check": check, "hide": hide}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit(f"usage: {sys.argv[0]} check|hide")
    sys.exit(commands[sys.argv[1]]())
