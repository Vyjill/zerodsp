# zerodsp for Python

For a developer who builds or reads ADMARK AD42/AD442 frames from Python: research scripts, test tools, a simulator. It covers installing, the API, and how the library is found.

The `zerodsp` package calls `libzerodsp`, the Rust frame library, through its C ABI with `ctypes`. It adds no codec of its own, so Python and Rust always build the same bytes.

## Install it

```sh
make -C protocol lib                 # target/release/libzerodsp.so
pip install -e protocol/python       # into the active venv
```

- Needs Python 3.10 or later. No other package.
- Without installing: `PYTHONPATH=protocol/python python3 script.py`.

## Use it

```python
from zerodsp import Channel, Command, FilterType, Param, seq_next, split

frame = Command(Param.GAIN, Channel.IN1, -11).encode(0x1C)   # 00 0c 44 4a ed … 1c a1
cmd, seq = Command.decode(frame)                             # the same command, and 0x1c

for c in Command.eq(Channel.OUT1, 1, FilterType.BELL, 440, 1.7, -3):   # type, freq, q, gain
    seq = seq_next(seq)
    sock.sendall(c.encode(seq))

frames, rest = split(received)       # cut a request stream; keep `rest` for the next read
```

| Python | Does |
|:--|:--|
| `Command(param, channel, value, band=0)` | One control change. Booleans are 0 or 1, filter types their `FilterType`. |
| `.encode(seq)`, `Command.decode(frame)` | Command ↔ frame bytes. `decode` returns `(command, seq)`. |
| `.verified()` | True if every address byte was seen in a capture |
| `Command.eq(channel, band, kind, hz, q, db)` | The four commands of one EQ band, in the order the unit takes them |
| `Param.GAIN.range()` | `Range(min, max, step, verified)` |
| `poll(seq)`, `seq_next(seq)` | The poll frame; the next sequence byte |
| `split(stream)`, `frame_len(head)` | Cut a request stream into frames |
| `reply_len(head)`, `reply_seq(reply)` | Read a reply's header |
| `version()` | Version of the loaded library |

- Every error raises `ZeroDSPError`, a `ValueError`. Its `error` attribute is an `Error` member, such as `Error.VALUE`.
- `Channel`, `Param`, `FilterType` and `Error` are `IntEnum`s. Their values are the codes of `zerodsp.h`.
- What each call promises: [docs/protocol-contract.md](../../docs/protocol-contract.md). Errors and codes: [docs/protocol-ffi.md](../../docs/protocol-ffi.md).

## How the library is found

At import, the first that exists:

1. The file named by `ZERODSP_LIB`. If it is set, it must load: no fallback.
2. `libzerodsp.so` (`zerodsp.dll`, `libzerodsp.dylib`) in the package folder.
3. `target/release/` of this repository. This covers an editable install.
4. The system library path: `make -C protocol install`, then `ldconfig`.

Import fails with `ImportError` if none has it.

## Test it

```sh
make -C protocol python-test     # also run by make test
```

The tests check every captured frame, each error code, and that the enums match `include/zerodsp.h`. A code added to the C ABI fails them until the package has it too.

## Gotchas

- Python checks that byte arguments fit 0 to 255. `ctypes` would truncate 257 to 1 without a word.
- `value` comes back as a float, even for booleans and filter types: `FilterType(int(cmd.value))`.
- Bump `version` in `pyproject.toml` with the crates. A test fails while it differs from the library's.
