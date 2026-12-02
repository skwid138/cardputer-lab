"""Builds synthetic ESP-IDF NVS partitions (page format v2) for the reader's tests."""

from __future__ import annotations

import struct
import zlib

PAGE_SIZE = 4096
ENTRY_SIZE = 32
ENTRIES_PER_PAGE = 126
WRITTEN, ERASED, EMPTY, ILLEGAL = 0b10, 0b00, 0b11, 0b01
STR, U8, I32, BLOB_DATA = 0x21, 0x01, 0x14, 0x42


def _crc(data: bytes) -> int:
    return zlib.crc32(data, 0xFFFFFFFF)


def entry_header(ns: int, type_: int, span: int, key: str, data: bytes, chunk: int = 0xFF) -> bytes:
    body = bytes([ns, type_, span, chunk])
    key_bytes = key.encode().ljust(16, b"\x00")
    crc = _crc(body + key_bytes + data)
    return body + struct.pack("<I", crc) + key_bytes + data


class NvsBuilder:
    def __init__(self) -> None:
        self.pages: list[tuple[int, list[tuple[int, bytes]]]] = []  # (sequence, [(state, slot)])
        self.namespaces: dict[str, int] = {}
        self.new_page()

    def new_page(self, sequence: int | None = None) -> None:
        self.pages.append((len(self.pages) if sequence is None else sequence, []))

    def _slots(self) -> list[tuple[int, bytes]]:
        return self.pages[-1][1]

    def raw_slots(self, state: int, slots: list[bytes]) -> None:
        self._slots().extend((state, slot) for slot in slots)

    def namespace(self, name: str) -> int:
        index = self.namespaces.setdefault(name, len(self.namespaces) + 1)
        data = bytes([index]) + b"\xff" * 7
        self.raw_slots(WRITTEN, [entry_header(0, U8, 1, name, data)])
        return index

    def string(
        self,
        ns: str,
        key: str,
        value: bytes,
        state: int = WRITTEN,
        crc: int | None = None,
        continuation: int | None = None,
        terminated: bool = True,
    ) -> None:
        """continuation: the state of the value slots, if not the header's (a torn write)."""
        raw = value + b"\x00" if terminated else value
        span = 1 + (len(raw) + ENTRY_SIZE - 1) // ENTRY_SIZE
        data_crc = _crc(raw) if crc is None else crc
        data = struct.pack("<HHI", len(raw), 0xFFFF, data_crc)
        payload = raw.ljust((span - 1) * ENTRY_SIZE, b"\xff")
        chunks = [payload[i : i + ENTRY_SIZE] for i in range(0, len(payload), ENTRY_SIZE)]
        header = entry_header(self.namespaces[ns], STR, span, key, data)
        self.raw_slots(state, [header])
        self.raw_slots(state if continuation is None else continuation, chunks)

    def integer(self, ns: str, key: str, type_: int, value: int, state: int = WRITTEN) -> None:
        fmt = {U8: "<B", I32: "<i"}[type_]
        data = struct.pack(fmt, value).ljust(8, b"\xff")
        self.raw_slots(state, [entry_header(self.namespaces[ns], type_, 1, key, data)])

    def blob_data(self, ns: str, key: str, value: bytes, state: int = WRITTEN) -> None:
        span = 1 + (len(value) + ENTRY_SIZE - 1) // ENTRY_SIZE
        data = struct.pack("<HHI", len(value), 0xFFFF, _crc(value))
        payload = value.ljust((span - 1) * ENTRY_SIZE, b"\xff")
        chunks = [payload[i : i + ENTRY_SIZE] for i in range(0, len(payload), ENTRY_SIZE)]
        header = entry_header(self.namespaces[ns], BLOB_DATA, span, key, data, chunk=0)
        self.raw_slots(state, [header, *chunks])

    def build(self, size: int = 5 * PAGE_SIZE) -> bytes:
        out = bytearray(b"\xff" * size)
        for number, (sequence, slots) in enumerate(self.pages):
            assert len(slots) <= ENTRIES_PER_PAGE
            base = number * PAGE_SIZE
            header = struct.pack("<II", 0xFFFFFFFE, sequence) + b"\xfe" + b"\xff" * 19
            out[base : base + 28] = header
            out[base + 28 : base + 32] = struct.pack("<I", _crc(header[4:28]))
            bitmap = bytearray(b"\xff" * 32)
            for index, (state, slot) in enumerate(slots):
                bitmap[index // 4] &= ~(0b11 << ((index % 4) * 2)) & 0xFF
                bitmap[index // 4] |= state << ((index % 4) * 2)
                start = base + 64 + index * ENTRY_SIZE
                out[start : start + ENTRY_SIZE] = slot
            out[base + 32 : base + 64] = bitmap
        return bytes(out)
