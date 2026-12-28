"""Read a GGUF file's header: what the model is, before any of its weights are read.

The file may be a stranger's, so every count and length is capped before it is used.
"""

from __future__ import annotations

import struct
from typing import BinaryIO

# value type -> (struct code, bytes); 8 is a string and 9 an array.
_NUMBERS = {0: ("B", 1), 1: ("b", 1), 2: ("H", 2), 3: ("h", 2), 4: ("I", 4), 5: ("i", 4), 6: ("f", 4),
            7: ("?", 1), 10: ("Q", 8), 11: ("q", 8), 12: ("d", 8)}
_STRING, _ARRAY = 8, 9
MAX_HEADER = 128 * 1024**2
MAX_KEYS = 10_000
MAX_STRING = 8 * 1024**2
MAX_ITEMS = 5_000_000
# Longer arrays (the vocabulary) are read past, not kept.
KEEP_ITEMS = 1024

# general.file_type -> the name people know (llama.cpp's llama_ftype).
_FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
               12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
               19: "IQ2_XXS", 20: "IQ2_XS", 21: "Q2_K_S", 22: "IQ3_XS", 23: "IQ3_XXS", 24: "IQ1_S", 25: "IQ4_NL",
               26: "IQ3_S", 27: "IQ3_M", 28: "IQ2_S", 29: "IQ2_M", 30: "IQ4_XS", 31: "IQ1_M", 32: "BF16"}


class _Reader:
    def __init__(self, source: BinaryIO):
        self.source, self.used = source, 0

    def take(self, size: int) -> bytes:
        self.used += size
        if self.used > MAX_HEADER:
            raise ValueError("This model file's header is too large.")
        parts = []
        while size:
            part = self.source.read(size)
            if not part:
                raise ValueError("This model file is incomplete.")
            parts.append(part)
            size -= len(part)
        return b"".join(parts)

    def number(self, kind: int):
        code, size = _NUMBERS[kind]
        return struct.unpack("<" + code, self.take(size))[0]

    def text(self) -> str:
        length = self.number(10)
        if length > MAX_STRING:
            raise ValueError("This model file's header is damaged.")
        return self.take(length).decode("utf-8", errors="replace")

    def value(self, kind: int):
        if kind == _STRING:
            return self.text()
        if kind in _NUMBERS:
            return self.number(kind)
        if kind != _ARRAY:
            raise ValueError("This model file uses a format Simpld doesn't know.")
        inner, count = self.number(4), self.number(10)
        if count > MAX_ITEMS or inner not in _NUMBERS and inner != _STRING:
            raise ValueError("This model file's header is damaged.")
        if inner in _NUMBERS:
            code, size = _NUMBERS[inner]
            data = self.take(size * count)
            return list(struct.unpack(f"<{count}{code}", data)) if count <= KEEP_ITEMS else None
        items = [self.text() for _ in range(count)] if count <= KEEP_ITEMS else None
        if items is None:
            for _ in range(count):
                self.text()
        return items


def read_metadata(source: BinaryIO) -> dict:
    """The header's key-value pairs. Long arrays come back as None."""
    reader = _Reader(source)
    if reader.take(4) != b"GGUF":
        raise ValueError("That isn't a GGUF model file.")
    version = reader.number(4)
    if version not in (2, 3):
        raise ValueError("This GGUF file's version isn't supported.")
    reader.number(10)  # tensors
    count = reader.number(10)
    if count > MAX_KEYS:
        raise ValueError("This model file's header is damaged.")
    found = {}
    for _ in range(count):
        key = reader.text()
        found[key] = reader.value(reader.number(4))
    return found


def file_type(metadata: dict) -> str | None:
    return _FILE_TYPES.get(metadata.get("general.file_type"))
