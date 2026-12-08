# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///

from decimal import Decimal


def encode_gain(db: float) -> bytes:
    """Encode a gain value into the two-byte ADMARK gain field."""
    centidb = round(db * 100)
    value = (centidb & 0xFFFF) ^ 0x6317

    return value.to_bytes(2, "big")


def decode_gain(data: bytes) -> float:
    """Decode a two-byte ADMARK gain field into decibels."""
    if len(data) != 2:
        raise ValueError("Expected exactly two bytes")

    value = int.from_bytes(data, "big") ^ 0x6317

    # Convert unsigned 16-bit to signed 16-bit.
    if value >= 0x8000:
        value -= 0x10000

    return value / 100


print(encode_gain(-11).hex(" "))        # 98 a3
print(decode_gain(bytes.fromhex("98a3"))) # -11.0