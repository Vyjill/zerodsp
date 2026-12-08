# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
def decode_delay_ms(field: bytes) -> float:
    if len(field) != 4:
        raise ValueError("Expected four bytes")

    microseconds = int.from_bytes(field, "big") ^ 0x6317B284
    return microseconds / 1000


print(decode_delay_ms(bytes.fromhex("63 17 b1 6c")))  # 1.0
print(decode_delay_ms(bytes.fromhex("63 17 95 94")))  # 10.0