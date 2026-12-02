"""Allow-listed, read-only reader for ESP-IDF NVS partitions (page format v2).

NVS on the Cardputer also holds Wi-Fi credentials and Bluetooth bonding keys, so this module
never returns, logs or formats anything the caller has not allow-listed. It decodes only
**written** entries whose namespace and key the caller names; erased entries and every other
namespace are stepped over without being decoded. Variable-length records keep their span
when erased, and their continuation slots hold value bytes, never headers, so the walk always
skips whole spans rather than reading slot by slot.

Layout: components/nvs_flash/src/nvs_page.hpp and nvs_types.hpp (ESP-IDF v4.4 and v5.x).
"""

from __future__ import annotations

import re
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass

PAGE_SIZE = 4096
_ENTRY_SIZE = 32
_ENTRIES_PER_PAGE = 126
_BITMAP_OFFSET = 32
_FIRST_ENTRY_OFFSET = 64

_PAGE_EMPTY = 0xFFFFFFFF
_PAGE_READABLE = {0xFFFFFFFE, 0xFFFFFFFC, 0xFFFFFFF8}  # active, full, freeing

_STATE_WRITTEN = 0b10
_STATE_EMPTY = 0b11

_TYPE_U8 = 0x01
_TYPE_STR = 0x21
_INT_FORMATS = {0x01: "<B", 0x11: "<b", 0x02: "<H", 0x12: "<h", 0x04: "<I", 0x14: "<i"}
_VARIABLE_TYPES = {0x21, 0x41, 0x42}  # string, blob (v1), blob data chunk

Value = int | str


@dataclass(frozen=True)
class _Entry:
    namespace: int
    type: int
    span: int
    key: str
    data: bytes
    payload: bytes  # the continuation slots of a variable-length entry


def _crc(data: bytes) -> int:
    # esp_rom_crc32_le(0xffffffff, ...): zlib's CRC-32 seeded with 0xffffffff.
    return zlib.crc32(data, 0xFFFFFFFF)


def _entries(page: bytes) -> list[_Entry]:
    """The written, CRC-valid entries of one page. Nothing else is decoded."""
    bitmap = page[_BITMAP_OFFSET:_FIRST_ENTRY_OFFSET]
    found = []
    index = 0
    while index < _ENTRIES_PER_PAGE:
        state = (bitmap[index // 4] >> ((index % 4) * 2)) & 0b11
        start = _FIRST_ENTRY_OFFSET + index * _ENTRY_SIZE
        raw = page[start : start + _ENTRY_SIZE]
        span = raw[2]
        whole_span = raw[1] in _VARIABLE_TYPES and 1 <= span <= _ENTRIES_PER_PAGE - index
        step = span if whole_span else 1
        if state == _STATE_EMPTY or state != _STATE_WRITTEN:
            index += step
            continue
        (crc,) = struct.unpack_from("<I", raw, 4)
        if _crc(raw[0:4] + raw[8:32]) != crc:
            index += 1  # not a trustworthy header: don't trust its span either
            continue
        key = raw[8:24].split(b"\x00", 1)[0].decode("ascii", "replace")
        payload = page[start + _ENTRY_SIZE : start + step * _ENTRY_SIZE] if whole_span else b""
        found.append(_Entry(raw[0], raw[1], step, key, raw[24:32], payload))
        index += step
    return found


def _pages(partition: bytes) -> list[list[_Entry]]:
    """Readable pages in sequence order, so a later copy of a key wins."""
    pages = []
    for offset in range(0, len(partition) - PAGE_SIZE + 1, PAGE_SIZE):
        page = partition[offset : offset + PAGE_SIZE]
        state, sequence = struct.unpack_from("<II", page, 0)
        if state == _PAGE_EMPTY or state not in _PAGE_READABLE:
            continue
        pages.append((sequence, _entries(page)))
    return [entries for _, entries in sorted(pages, key=lambda item: item[0])]


def _decode(entry: _Entry) -> Value | None:
    if entry.type in _INT_FORMATS:
        fmt = _INT_FORMATS[entry.type]
        return int(struct.unpack_from(fmt, entry.data, 0)[0])
    if entry.type == _TYPE_STR:
        size, _, data_crc = struct.unpack_from("<HHI", entry.data, 0)
        raw = entry.payload[:size]
        if len(raw) != size or _crc(raw) != data_crc:
            return None
        text = raw.split(b"\x00", 1)[0]
        try:
            return text.decode("ascii")
        except UnicodeDecodeError:
            return None
    return None  # blobs and 64-bit values are never needed here


def read_values(
    partition: bytes, namespace: str, accept: Callable[[str], bool]
) -> dict[str, Value]:
    """Written values in ``namespace`` whose key ``accept`` allows; nothing else is decoded."""
    pages = _pages(partition)
    indexes = {
        entry.data[0]
        for entries in pages
        for entry in entries
        if entry.namespace == 0 and entry.type == _TYPE_U8 and entry.key == namespace
    }
    values: dict[str, Value] = {}
    for entries in pages:
        for entry in entries:
            if entry.namespace == 0 or entry.namespace not in indexes or not accept(entry.key):
                continue
            value = _decode(entry)
            if value is not None:
                values[entry.key] = value
    return values


# --- M5Launcher 3.0.0's app registry (namespace l_apps, src/app_registry.cpp @ 4b06de6) ---
# s_<app> names the SPIFFS/LittleFS partition linked to an app, f_<app> its comma-separated
# FAT partitions. Deleting an app erases its f_ partitions and its s_ partition unless that
# one is labelled "spiffs" (launcherDeleteAppByLabel).

_LINK_KEY = re.compile(r"[sf]_[A-Za-z0-9_.-]{1,13}")
_LABEL = re.compile(r"[A-Za-z0-9_.-]{1,15}")


def launcher_links(partition: bytes) -> dict[str, dict[str, object]]:
    """Each app's linked data partitions, as Launcher's delete path would read them."""
    values = read_values(partition, "l_apps", lambda key: _LINK_KEY.fullmatch(key) is not None)
    links: dict[str, dict[str, object]] = {}
    for key, value in sorted(values.items()):
        app = links.setdefault(key[2:], {"spiffs": None, "fat": []})
        labels = [part.strip() for part in str(value).split(",") if part.strip()]
        valid = all(_LABEL.fullmatch(label) for label in labels)
        if key.startswith("s_"):
            app["spiffs"] = labels[0] if valid and len(labels) == 1 else "<invalid>"
        else:
            app["fat"] = labels if valid else ["<invalid>"]
    return links
