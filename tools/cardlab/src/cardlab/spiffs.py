"""Read-only reader for SPIFFS images as written by ESP-IDF v4.4 (arduino-esp32 2.x).

Configuration (arduino-esp32 2.0.17 esp32s3 sdkconfig; ESP-IDF v4.4.7 spiffs_config.h;
SPIFFS 0.3.7 at 0dbb3f71): 256-byte logical pages, 4 KiB logical blocks (one flash sector),
u16 object/span/page ids, packed structs, unaligned object index tables, 32-byte names,
4-byte metadata, and per-block magic that encodes the filesystem's block count.

Each block starts with one lookup page: an object id for each of the block's other pages
(0xFFFF free, 0x0000 deleted), then the block magic and erase count in its last 4 bytes.
Every other page starts with a 5-byte header (object id, span index, flags). Index pages
carry the object id with its top bit set: span 0 is the object header (size, type, name,
metadata, then data page numbers), and later spans continue the page list.

The reader never raises for a damaged file; it reports problems per file so callers can
explain exactly what is wrong. File contents stay in memory and are never printed here.
"""

import struct
from collections import Counter
from dataclasses import dataclass, field

PAGE_SIZE = 256
BLOCK_SIZE = 4096
_PAGES_PER_BLOCK = BLOCK_SIZE // PAGE_SIZE
_LOOKUP_PAGES = 1
_NAME_LENGTH = 32
_META_LENGTH = 4
_PAGE_HEADER = struct.Struct("<HHB")
_HEADER_FIELDS_OFFSET = 8  # 5-byte page header + 3 alignment bytes
_HEADER_ENTRIES_OFFSET = _HEADER_FIELDS_OFFSET + 4 + 1 + _NAME_LENGTH + _META_LENGTH
_HEADER_ENTRY_COUNT = (PAGE_SIZE - _HEADER_ENTRIES_OFFSET) // 2
_INDEX_ENTRY_COUNT = (PAGE_SIZE - _HEADER_FIELDS_OFFSET) // 2
_DATA_PER_PAGE = PAGE_SIZE - _PAGE_HEADER.size
_IX_FLAG = 0x8000
_FREE = 0xFFFF
_DELETED_ID = 0x0000
_FLAG_USED, _FLAG_FINAL, _FLAG_INDEX = 0x01, 0x02, 0x04
_FLAG_IXDELE, _FLAG_DELETED = 0x40, 0x80
_MAGIC_BASE = (0x20140529 ^ PAGE_SIZE) & 0xFFFF
_TYPE_FILE = 1
_UNFINISHED_SIZE = 0xFFFFFFFF


class SpiffsError(ValueError):
    """The bytes are not a readable SPIFFS filesystem."""


@dataclass
class SpiffsFile:
    name: str
    size: int
    data: bytes = field(repr=False)
    problems: list[str] = field(default_factory=list)


@dataclass
class SpiffsVolume:
    size: int
    formatted_size: int
    magic_valid: bool
    files: list[SpiffsFile]
    problems: list[str] = field(default_factory=list)


def _u16(blob: bytes, offset: int) -> int:
    value: int = struct.unpack_from("<H", blob, offset)[0]
    return value


def _is_valid_index(flags: int) -> bool:
    cleared = _FLAG_USED | _FLAG_FINAL | _FLAG_INDEX
    return flags & cleared == 0 and flags & _FLAG_DELETED != 0 and flags & _FLAG_IXDELE != 0


def _is_valid_data(flags: int) -> bool:
    return (
        flags & (_FLAG_USED | _FLAG_FINAL) == 0
        and flags & _FLAG_INDEX != 0
        and flags & _FLAG_DELETED != 0
    )


def _formatted_block_count(blob: bytes, block_count: int) -> tuple[int, bool]:
    implied = []
    for block in range(block_count):
        magic = _u16(blob, block * BLOCK_SIZE + _LOOKUP_PAGES * PAGE_SIZE - 4)
        if magic != _FREE:
            implied.append(((magic ^ _MAGIC_BASE) + block) & 0xFFFF)
    if not implied:
        raise SpiffsError("no SPIFFS block magic found; the partition is not SPIFFS")
    count, votes = Counter(implied).most_common(1)[0]
    if votes * 2 < block_count:
        raise SpiffsError("block magic is inconsistent; the partition is not SPIFFS")
    return count, len(implied) == block_count and all(c == block_count for c in implied)


class _Scan:
    def __init__(self, blob: bytes, block_count: int) -> None:
        self.blob = blob
        self.headers: dict[int, list[int]] = {}
        self.index_pages: dict[tuple[int, int], int] = {}
        for block in range(block_count):
            for entry in range(_PAGES_PER_BLOCK - _LOOKUP_PAGES):
                lookup_id = _u16(blob, block * BLOCK_SIZE + entry * 2)
                if lookup_id in (_FREE, _DELETED_ID) or not lookup_id & _IX_FLAG:
                    continue
                page = block * _PAGES_PER_BLOCK + _LOOKUP_PAGES + entry
                obj_id, span, flags = self.header(page)
                if obj_id != lookup_id or not _is_valid_index(flags):
                    continue
                if span == 0:
                    self.headers.setdefault(obj_id & ~_IX_FLAG, []).append(page)
                else:
                    self.index_pages[(obj_id & ~_IX_FLAG, span)] = page

    def header(self, page: int) -> tuple[int, int, int]:
        fields: tuple[int, int, int] = _PAGE_HEADER.unpack_from(self.blob, page * PAGE_SIZE)
        return fields

    def data_page_for_span(self, obj_id: int, header_page: int, span: int) -> int | None:
        if span < _HEADER_ENTRY_COUNT:
            return _u16(self.blob, header_page * PAGE_SIZE + _HEADER_ENTRIES_OFFSET + span * 2)
        index_span, entry = divmod(span - _HEADER_ENTRY_COUNT, _INDEX_ENTRY_COUNT)
        index_page = self.index_pages.get((obj_id, index_span + 1))
        if index_page is None:
            return None
        return _u16(self.blob, index_page * PAGE_SIZE + _HEADER_FIELDS_OFFSET + entry * 2)

    def read_file(self, obj_id: int, header_page: int) -> SpiffsFile | None:
        base = header_page * PAGE_SIZE + _HEADER_FIELDS_OFFSET
        size, obj_type = struct.unpack_from("<IB", self.blob, base)
        if obj_type != _TYPE_FILE:
            return None
        raw_name = self.blob[base + 5 : base + 5 + _NAME_LENGTH]
        name = raw_name.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        problems = []
        if size == _UNFINISHED_SIZE:
            problems.append("size was never finalised (interrupted write)")
            size = 0
        chunks = []
        for span in range((size + _DATA_PER_PAGE - 1) // _DATA_PER_PAGE):
            page = self.data_page_for_span(obj_id, header_page, span)
            if page is None:
                problems.append(f"object index page for data span {span} is missing")
                break
            page_obj, page_span, flags = self.header(page) if page != _FREE else (0, 0, 0)
            if page == _FREE or page_obj != obj_id or page_span != span:
                problems.append(f"data page for span {span} belongs to another object")
                break
            if not _is_valid_data(flags):
                problems.append(f"data page for span {span} is not a valid data page")
                break
            start = page * PAGE_SIZE + _PAGE_HEADER.size
            chunks.append(self.blob[start : start + _DATA_PER_PAGE])
        data = b"".join(chunks)[:size]
        return SpiffsFile(name=name, size=size, data=data, problems=problems)


def read_spiffs(blob: bytes) -> SpiffsVolume:
    """Read every file in a SPIFFS partition image."""
    if not blob or len(blob) % BLOCK_SIZE:
        raise SpiffsError(f"partition size {len(blob)} is not a whole number of 4 KiB blocks")
    if blob.count(0xFF) == len(blob):
        raise SpiffsError("the partition is erased; it holds no filesystem")
    block_count = len(blob) // BLOCK_SIZE
    formatted_blocks, magic_valid = _formatted_block_count(blob, block_count)

    scan = _Scan(blob, block_count)
    files: list[SpiffsFile] = []
    problems: list[str] = []
    if not magic_valid:
        problems.append(
            f"filesystem was formatted for {formatted_blocks * BLOCK_SIZE} bytes but the "
            f"partition is {len(blob)} bytes; the firmware would reformat it"
        )
    for obj_id, header_pages in sorted(scan.headers.items()):
        if len(header_pages) > 1:
            problems.append(f"object {obj_id} has {len(header_pages)} live header pages")
        spiffs_file = scan.read_file(obj_id, header_pages[0])
        if spiffs_file is not None:
            files.append(spiffs_file)
    files.sort(key=lambda f: f.name)
    return SpiffsVolume(
        size=len(blob),
        formatted_size=formatted_blocks * BLOCK_SIZE,
        magic_valid=magic_valid,
        files=files,
        problems=problems,
    )
