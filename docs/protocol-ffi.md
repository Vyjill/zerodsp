# zerodsp-protocol: C ABI

For a developer who calls the library from C, C++ or Python. It covers what C adds to [protocol-contract.md](protocol-contract.md): names, return values, memory rules, linking and versions.

## Call it

```c
#include <zerodsp.h>
#include <err.h>
#include <unistd.h>

uint8_t buf[4 * ZERODSP_FRAME_MAX], seq = 1;
int32_t n = zerodsp_set_eq(ZERODSP_OUT1, 1, ZERODSP_FILTER_BELL, 440, 1.7, -3, &seq, buf, sizeof buf);
if (n < 0)
    errx(1, "zerodsp: %s", zerodsp_strerror(n));
write(sock, buf, (size_t)n);
```

## Link it

```sh
make -C protocol lib install PREFIX=/usr/local && sudo ldconfig
cc app.c $(pkg-config --cflags --libs zerodsp)            # shared
cc app.c $(pkg-config --cflags --libs --static zerodsp)   # static: also -lpthread, -ldl…
```

`--static` alone still picks the `.so` when both are installed. Pass `/usr/local/lib/libzerodsp.a` instead of `-lzerodsp` to force the static library.

## What the names are

| C | Rust | Type |
|:--|:--|:--|
| `ZERODSP_IN1` … `ZERODSP_IN4`, `ZERODSP_OUT1` … `ZERODSP_OUT4` | `Channel::In(n)`, `Channel::Out(n)` | `uint8_t` |
| `ZERODSP_PARAM_GAIN` … `ZERODSP_PARAM_EQ_GAIN` | `Param` | `zerodsp_param` |
| `ZERODSP_FILTER_BELL` … `ZERODSP_FILTER_LOW_PASS` | `FilterType`; the value is the wire code | `zerodsp_filter` |
| `ZERODSP_ERROR_CHANNEL` … `ZERODSP_ERROR_NULL` | `Error` | `zerodsp_error`, negative |
| `ZERODSP_FRAME_MAX`, `ZERODSP_CHANNELS`, `ZERODSP_BANDS` | `FRAME_MAX`, `CHANNELS`, `BANDS` | `#define` |

Functions take every code as a plain `uint8_t`. An unknown code returns an error. It never reaches a Rust enum, where it would be undefined behaviour.

## What each function returns

| Function | On success |
|:--|:--|
| `zerodsp_set(param, channel, band, value, seq, buf, cap)` | Length of the frame written to `buf` |
| `zerodsp_set_eq(channel, band, kind, hz, q, db, &seq, buf, cap)` | Length of the four frames, back to back. Advances `seq` by four. |
| `zerodsp_poll(seq, buf, cap)` | Length of the poll frame |
| `zerodsp_decode(frame, len, &param, &channel, &band, &value, &seq)` | `len`. `band` is 0 for a control without bands. |
| `zerodsp_verified(param, channel, band)` | 1 if every address byte was captured, else 0 |
| `zerodsp_range(param, &min, &max, &step)` | 1 if the range was verified on a unit, else 0 |
| `zerodsp_frame_len(head, len)` | Total request frame length; 0 while `len` is under two bytes |
| `zerodsp_reply_len(head, len)` | Total reply length; 0 while `len` is under ten bytes |
| `zerodsp_reply_seq(reply, len)` | Sequence byte of the request this reply answers |
| `zerodsp_seq_next(seq)` | The following sequence byte. `00` and `ff` give `01`. |
| `zerodsp_strerror(code)` | Static message for an error code |
| `zerodsp_version()` | Static version string, e.g. `"0.1.0"` |

- Every `int32_t` result is a negative `zerodsp_error` on failure.
- Booleans pass as 0 or 1 in `value`. A filter type passes as its `zerodsp_filter` code, in `value` or `kind`.
- `band` is ignored for a control without bands.

## Who owns memory

- The caller owns every buffer. The library allocates nothing the caller must free, and keeps no pointer after it returns.
- A writer that fails writes nothing. Too small a `cap` gives `ZERODSP_ERROR_BUFFER`.
- `zerodsp_set_eq` is all or nothing. On error, `buf` and `seq` are untouched.
- `zerodsp_decode` and `zerodsp_range` skip any output pointer that is NULL.
- A NULL input or output buffer gives `ZERODSP_ERROR_NULL`.
- Strings from `zerodsp_strerror` and `zerodsp_version` are static. Do not free them.

## Threads and panics

- No global state: call any function from any thread.
- No code path panics on any input. If one did, the `extern "C"` boundary aborts the process: a panic never unwinds into C.

## Use it from Python

```python
from zerodsp import Channel, Command, Param

Command(Param.GAIN, Channel.IN1, -11).encode(0x1C).hex(" ")   # '00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1'
```

The `zerodsp` package in `protocol/python` wraps every function of this ABI with `ctypes`: enums, exceptions, `bytes`. Install, API and library lookup: [protocol/python/README.md](../protocol/python/README.md).

## How the ABI is versioned

| File | Name |
|:--|:--|
| Real file | `libzerodsp.so.<version>` |
| soname | `libzerodsp.so.0.<minor>` while the version is 0.x, then `libzerodsp.so.<major>` |
| Development link | `libzerodsp.so` |

`build.rs` sets the soname; plain cargo would leave it empty. `make -C protocol install` creates the two links.

## Change the header

Edit `protocol/src/ffi.rs` or the exported enums, then run `make -C protocol header`. Never edit `protocol/include/zerodsp.h` by hand. `make -C protocol test` fails while the header is stale.
