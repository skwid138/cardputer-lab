"""A minimal SPIFFS image writer for tests (fake data only).

It writes the on-disk layout of SPIFFS 0.3.7 as configured by ESP-IDF v4.4.7 /
arduino-esp32 2.0.17: 256-byte pages, 4 KiB blocks, one lookup page per block, u16 ids,
packed (unaligned) index tables, 32-byte names, 4-byte metadata, and per-block magic
including the filesystem length. It can also simulate what the runtime leaves behind,
such as deleted pages, so the reader is tested on more than freshly generated images.
"""

import struct

PAGE = 256
BLOCK = 4096
PAGES_PER_BLOCK = BLOCK // PAGE
HEADER_IX_ENTRIES = (PAGE - 49) // 2
IX_ENTRIES = (PAGE - 8) // 2
DATA_PER_PAGE = PAGE - 5
IX_FLAG = 0x8000
FLAGS_DATA = 0xFC  # used + final cleared
FLAGS_INDEX = 0xF8  # used + final + index cleared
FLAG_DELETED = 0x80


def magic_for(block_count: int, block_index: int) -> int:
    return (0x20140529 ^ PAGE ^ (block_count - block_index)) & 0xFFFF


class SpiffsBuilder:
    def __init__(self, size: int, *, magic_block_count: int | None = None) -> None:
        self.image = bytearray(b"\xff" * size)
        self.block_count = size // BLOCK
        self._next_page = 0
        self._next_obj_id = 1
        count = magic_block_count if magic_block_count is not None else self.block_count
        for block in range(self.block_count):
            self._put_u16(block * BLOCK + PAGE - 4, magic_for(count, block))
            self._put_u16(block * BLOCK + PAGE - 2, 0)  # erase count

    def _put_u16(self, address: int, value: int) -> None:
        self.image[address : address + 2] = struct.pack("<H", value)

    def _allocate(self, obj_id: int) -> int:
        while self._next_page % PAGES_PER_BLOCK == 0:  # skip lookup pages
            self._next_page += 1
        page = self._next_page
        self._next_page += 1
        block, entry = divmod(page, PAGES_PER_BLOCK)
        self._put_u16(block * BLOCK + (entry - 1) * 2, obj_id)
        return page

    def _write(self, page: int, header: bytes, payload: bytes) -> None:
        content = (header + payload).ljust(PAGE, b"\xff")
        self.image[page * PAGE : (page + 1) * PAGE] = content

    def add_file(self, name: str, data: bytes, *, header_size: int | None = None) -> list[int]:
        """Write a file and return its page numbers (index header first).

        ``header_size`` overrides the size stored in the object header, e.g. 0xFFFFFFFF,
        which the runtime leaves on files that were created but never written.
        """
        obj_id = self._next_obj_id
        self._next_obj_id += 1
        data_pages = []
        for span, start in enumerate(range(0, max(len(data), 1), DATA_PER_PAGE)):
            if not data:
                break
            page = self._allocate(obj_id)
            chunk = data[start : start + DATA_PER_PAGE]
            self._write(page, struct.pack("<HHB", obj_id, span, FLAGS_DATA), chunk)
            data_pages.append(page)

        header_page = self._allocate(obj_id | IX_FLAG)
        entries = data_pages[:HEADER_IX_ENTRIES]
        body = (
            b"\xff" * 3
            + struct.pack("<IB", len(data) if header_size is None else header_size, 1)
            + name.encode().ljust(32, b"\x00")
            + b"\xff" * 4
            + b"".join(struct.pack("<H", p) for p in entries)
        )
        self._write(header_page, struct.pack("<HHB", obj_id | IX_FLAG, 0, FLAGS_INDEX), body)
        pages = [header_page, *data_pages]

        rest = data_pages[HEADER_IX_ENTRIES:]
        for ix_span, start in enumerate(range(0, len(rest), IX_ENTRIES), start=1):
            page = self._allocate(obj_id | IX_FLAG)
            page_numbers = rest[start : start + IX_ENTRIES]
            payload = b"\xff" * 3 + b"".join(struct.pack("<H", p) for p in page_numbers)
            self._write(page, struct.pack("<HHB", obj_id | IX_FLAG, ix_span, FLAGS_INDEX), payload)
            pages.append(page)
        return pages

    def mark_deleted(self, page: int, *, lookup: bool = True, flag: bool = True) -> None:
        """Mark a page deleted the way the runtime does (lookup entry, then flag bit)."""
        if flag:
            self.image[page * PAGE + 4] &= ~FLAG_DELETED & 0xFF
        if lookup:
            block, entry = divmod(page, PAGES_PER_BLOCK)
            self._put_u16(block * BLOCK + (entry - 1) * 2, 0)

    def set_flags(self, page: int, flags: int) -> None:
        self.image[page * PAGE + 4] = flags

    def set_magic(self, block: int, value: int) -> None:
        self._put_u16(block * BLOCK + PAGE - 4, value)

    def duplicate_page(self, page: int) -> int:
        """Copy a live page to a newly allocated page, as an interrupted rewrite can leave."""
        obj_id = struct.unpack_from("<H", self.image, page * PAGE)[0]
        copy = self._allocate(obj_id)
        self.image[copy * PAGE : (copy + 1) * PAGE] = self.image[page * PAGE : (page + 1) * PAGE]
        return copy

    def set_index_entry(self, header_page: int, entry: int, value: int) -> None:
        self._put_u16(header_page * PAGE + 49 + entry * 2, value)

    def skip_to_block(self, block: int) -> None:
        """Allocate the next pages from ``block`` on, as wear levelling spreads them."""
        assert block * PAGES_PER_BLOCK >= self._next_page
        self._next_page = block * PAGES_PER_BLOCK

    def build(self) -> bytes:
        return bytes(self.image)
