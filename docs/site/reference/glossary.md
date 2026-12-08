# Glossary

For a reader who meets an unfamiliar term in this site.

:::{glossary}
AD42, AD442
  ADMARK amplifier DSP units under test.

ALLControl
  The OEM control GUI from AllDSP that drives the units.

APIPA
  The self-assigned IPv4 range 169.254.0.0/16 the PC and the units use.

Big-endian
  Most significant byte first.

BLC
  Band Limited Compressor: the four-band compressor popup.

Check byte
  Last byte of a request. Makes the XOR of all bytes `0xaa`.

`ed`, `ea`, `fd`
  Opcodes at byte 4: set parameter, undecoded 44-byte message, poll.

FIR
  Finite impulse response filter. Shown on the AD442 output page.

HPF, LPF
  High-pass and low-pass crossover filters.

Link
  GUI coupling of an input or output pair, so one edit applies to both.

Mapper
  `admark_inventory_mapper.py`, the plan-driven capture tool.

Operator-intended
  The value the operator meant to set, not one read back from the unit.

Parameter ID
  Bytes 5–7 of a request. Names the control.

PEQ
  Parametric EQ. 10 bands per channel.

Poll
  9-byte `fd` request, sent about 16 times per second.

Q
  Bandwidth of an EQ band.

Readback
  Value the GUI shows after an edit, typed back by the operator.

Selector
  Byte 8, the channel, or byte 9, the EQ band, of a request.

Sequence byte
  Second-to-last byte of a request. 8-bit counter per connection.

Session JSON
  Step windows, NIC and inventory saved with each capture.

Verified
  Seen in a capture. An address is verified when every address byte was captured. A range is verified when a unit was seen accepting it.

XOR mask
  Constant XORed with a value before it goes on the wire.
:::
