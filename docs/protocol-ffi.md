# admark-protocol: C ABI

For a developer who calls the library from C, C++ or Python. It covers what C adds to [protocol-contract.md](protocol-contract.md): names, return values, memory rules, linking and versions.

## Call it

```c
#include <admark.h>
#include <err.h>
#include <unistd.h>

uint8_t buf[4 * ADMARK_FRAME_MAX], seq = 1;
int32_t n = admark_set_eq(ADMARK_OUT1, 1, ADMARK_FILTER_BELL, 440, 1.7, -3, &seq, buf, sizeof buf);
if (n < 0)
    errx(1, "admark: %s", admark_strerror(n));
write(sock, buf, (size_t)n);
```

## Link it

```sh
make -C protocol lib install PREFIX=/usr/local && sudo ldconfig
cc app.c $(pkg-config --cflags --libs admark)            # shared
cc app.c $(pkg-config --cflags --libs --static admark)   # static: also -lpthread, -ldl…
```

`--static` alone still picks the `.so` when both are installed. Pass `/usr/local/lib/libadmark.a` instead of `-ladmark` to force the static library.

## What the names are

| C | Rust | Type |
|:--|:--|:--|
| `ADMARK_IN1` … `ADMARK_IN4`, `ADMARK_OUT1` … `ADMARK_OUT4` | `Channel::In(n)`, `Channel::Out(n)` | `uint8_t` |
| `ADMARK_PARAM_GAIN` … `ADMARK_PARAM_EQ_GAIN` | `Param` | `admark_param` |
| `ADMARK_FILTER_BELL` … `ADMARK_FILTER_LOW_PASS` | `FilterType`; the value is the wire code | `admark_filter` |
| `ADMARK_ERROR_CHANNEL` … `ADMARK_ERROR_NULL` | `Error` | `admark_error`, negative |
| `ADMARK_FRAME_MAX`, `ADMARK_CHANNELS`, `ADMARK_BANDS` | `FRAME_MAX`, `CHANNELS`, `BANDS` | `#define` |

Functions take every code as a plain `uint8_t`. An unknown code returns an error. It never reaches a Rust enum, where it would be undefined behaviour.

## What each function returns

| Function | On success |
|:--|:--|
| `admark_set(param, channel, band, value, seq, buf, cap)` | Length of the frame written to `buf` |
| `admark_set_eq(channel, band, kind, hz, q, db, &seq, buf, cap)` | Length of the four frames, back to back. Advances `seq` by four. |
| `admark_poll(seq, buf, cap)` | Length of the poll frame |
| `admark_decode(frame, len, &param, &channel, &band, &value, &seq)` | `len`. `band` is 0 for a control without bands. |
| `admark_verified(param, channel, band)` | 1 if every address byte was captured, else 0 |
| `admark_range(param, &min, &max, &step)` | 1 if the range was verified on a unit, else 0 |
| `admark_reply_len(head, len)` | Total reply length; 0 while `len` is under ten bytes |
| `admark_reply_seq(reply, len)` | Sequence byte of the request this reply answers |
| `admark_seq_next(seq)` | The following sequence byte. `00` and `ff` give `01`. |
| `admark_strerror(code)` | Static message for an error code |
| `admark_version()` | Static version string, e.g. `"0.1.0"` |

- Every `int32_t` result is a negative `admark_error` on failure.
- Booleans pass as 0 or 1 in `value`. A filter type passes as its `admark_filter` code, in `value` or `kind`.
- `band` is ignored for a control without bands.

## Who owns memory

- The caller owns every buffer. The library allocates nothing the caller must free, and keeps no pointer after it returns.
- A writer that fails writes nothing. Too small a `cap` gives `ADMARK_ERROR_BUFFER`.
- `admark_set_eq` is all or nothing. On error, `buf` and `seq` are untouched.
- `admark_decode` and `admark_range` skip any output pointer that is NULL.
- A NULL input or output buffer gives `ADMARK_ERROR_NULL`.
- Strings from `admark_strerror` and `admark_version` are static. Do not free them.

## Threads and panics

- No global state: call any function from any thread.
- No code path panics on any input. If one did, the `extern "C"` boundary aborts the process: a panic never unwinds into C.

## Use it from Python

```python
import ctypes

lib = ctypes.CDLL("libadmark.so")
lib.admark_set.argtypes = [ctypes.c_uint8] * 3 + [ctypes.c_double, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_size_t]
buf = ctypes.create_string_buffer(64)
n = lib.admark_set(0, 1, 0, -11.0, 0x1C, buf, len(buf))   # ADMARK_PARAM_GAIN, ADMARK_IN1
print(buf.raw[:n].hex(" "))   # 00 0c 44 4a ed 25 62 d7 7b 2a 98 a3 fd 00 ff 1c a1
```

`ctypes` does not read the header. Copy the codes you need from `admark.h`, and declare `argtypes` for every function you call.

## How the ABI is versioned

| File | Name |
|:--|:--|
| Real file | `libadmark.so.<version>` |
| soname | `libadmark.so.0.<minor>` while the version is 0.x, then `libadmark.so.<major>` |
| Development link | `libadmark.so` |

`build.rs` sets the soname; plain cargo would leave it empty. `make -C protocol install` creates the two links.

## Change the header

Edit `protocol/src/ffi.rs` or the exported enums, then run `make -C protocol header`. Never edit `protocol/include/admark.h` by hand. `make -C protocol test` fails while the header is stale.
