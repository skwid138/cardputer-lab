"""Allow-listed, read-only, fail-closed reader for ESP-IDF NVS partitions (page format v2).

NVS on the Cardputer also holds Wi-Fi credentials and Bluetooth bonding keys, so this module
never returns, logs or formats anything the caller has not allow-listed. It decodes only
**written** entries whose namespace and key the caller names; erased entries and every other
namespace are stepped over without being decoded. A written variable-length record's
continuation slots hold value bytes, never headers, so the walk always skips its whole span.

The reader is strict because its result gates destructive steps: a value is returned only
when every written copy of it decodes to the same thing, and anything that stops the
namespace's contents being fully established (a damaged page or entry whose namespace can't
be known, an undecodable or disagreeing copy of an allow-listed key, an ambiguous namespace
index) is reported as a problem. Problems name pages, slots and allow-listed keys only, never
values. ESP-IDF's own recovery (it erases damaged and duplicate entries at the next
``nvs_flash_init``) is deliberately not imitated: a read that needs it is not trusted.

Layout: components/nvs_flash/src/nvs_page.hpp/.cpp and nvs_types.hpp (ESP-IDF v4.4 and v5.x).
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
_STATE_ERASED = 0b00

_NAMESPACE_DEFINITIONS = 0
_TYPE_U8 = 0x01
_TYPE_STR = 0x21
_INT_FORMATS = {0x01: "<B", 0x11: "<b", 0x02: "<H", 0x12: "<h", 0x04: "<I", 0x14: "<i"}
_VARIABLE_TYPES = {0x21, 0x41, 0x42}  # string, blob (v1), blob data chunk

Value = int | str


@dataclass(frozen=True)
class _Entry:
    namespace: int
    type: int
    key: str
    data: bytes
    payload: bytes | None  # continuation slots of a variable-length entry; None if incomplete


@dataclass(frozen=True)
class Scan:
    """A strict reading of one namespace."""

    found: bool  # the namespace is defined, unambiguously
    values: dict[str, Value]  # allow-listed keys whose every written copy agrees
    problems: tuple[str, ...]  # why the namespace's contents are not fully established

    @property
    def established(self) -> bool:
        return not self.problems


def _crc(data: bytes) -> int:
    # esp_rom_crc32_le(0xffffffff, ...): zlib's CRC-32 seeded with 0xffffffff.
    return zlib.crc32(data, 0xFFFFFFFF)


def _state(bitmap: bytes, index: int) -> int:
    return (bitmap[index // 4] >> ((index % 4) * 2)) & 0b11


def _entries(page: bytes, number: int, damage: list[str]) -> list[_Entry]:
    """The written, CRC-valid entries of one page. Nothing else is decoded."""
    bitmap = page[_BITMAP_OFFSET:_FIRST_ENTRY_OFFSET]
    found = []
    index = 0
    while index < _ENTRIES_PER_PAGE:
        state = _state(bitmap, index)
        if state in (_STATE_EMPTY, _STATE_ERASED):
            # Erasing a record marks its whole span erased, so its value bytes are skipped
            # here slot by slot without ever being read as a header.
            index += 1
            continue
        start = _FIRST_ENTRY_OFFSET + index * _ENTRY_SIZE
        raw = page[start : start + _ENTRY_SIZE]
        where = f"page {number} slot {index}"
        if state != _STATE_WRITTEN:
            damage.append(f"{where}: invalid entry state")
            index += 1
            continue
        (crc,) = struct.unpack_from("<I", raw, 4)
        if _crc(raw[0:4] + raw[8:32]) != crc:
            # Its namespace, and so its relevance, can't be known; nor can its span.
            damage.append(f"{where}: header fails its CRC")
            index += 1
            continue
        variable = raw[1] in _VARIABLE_TYPES
        span = raw[2]
        if (variable and not 2 <= span <= _ENTRIES_PER_PAGE - index) or (
            not variable and span != 1
        ):
            damage.append(f"{where}: impossible span")
            index += 1
            continue
        payload = None
        if variable and all(
            _state(bitmap, i) == _STATE_WRITTEN for i in range(index + 1, index + span)
        ):
            payload = page[start + _ENTRY_SIZE : start + span * _ENTRY_SIZE]
        key = raw[8:24].split(b"\x00", 1)[0].decode("ascii", "replace")
        found.append(_Entry(raw[0], raw[1], key, raw[24:32], payload if variable else b""))
        index += span
    return found


def _pages(partition: bytes, damage: list[str]) -> list[_Entry]:
    """Entries of every readable page, in page-sequence order."""
    pages = []
    for number, offset in enumerate(range(0, len(partition) - PAGE_SIZE + 1, PAGE_SIZE)):
        page = partition[offset : offset + PAGE_SIZE]
        state, sequence = struct.unpack_from("<II", page, 0)
        if state == _PAGE_EMPTY:
            continue
        if state not in _PAGE_READABLE:
            damage.append(f"page {number}: not readable (state 0x{state:08x})")
            continue
        (crc,) = struct.unpack_from("<I", page, 28)
        if _crc(page[4:28]) != crc:
            damage.append(f"page {number}: header fails its CRC")
            continue
        pages.append((sequence, _entries(page, number, damage)))
    return [entry for _, entries in sorted(pages, key=lambda item: item[0]) for entry in entries]


def _decode(entry: _Entry) -> Value | None:
    if entry.type in _INT_FORMATS:
        fmt = _INT_FORMATS[entry.type]
        return int(struct.unpack_from(fmt, entry.data, 0)[0])
    if entry.type == _TYPE_STR and entry.payload is not None:
        size, _, data_crc = struct.unpack_from("<HHI", entry.data, 0)
        raw = entry.payload[:size]
        if size == 0 or len(raw) != size or _crc(raw) != data_crc or raw[-1] != 0:
            return None
        try:
            return raw[:-1].decode("ascii")
        except UnicodeDecodeError:
            return None
    return None  # blobs and 64-bit values are never needed here


def _namespace_index(entries: list[_Entry], namespace: str) -> tuple[int | None, list[str]]:
    definitions = [
        e for e in entries if e.namespace == _NAMESPACE_DEFINITIONS and e.type == _TYPE_U8
    ]
    indexes = {e.data[0] for e in definitions if e.key == namespace}
    if not indexes:
        return None, []
    if len(indexes) > 1:
        return None, [f"namespace {namespace}: defined with more than one index"]
    (index,) = indexes
    if index in (_NAMESPACE_DEFINITIONS, 0xFF):
        return None, [f"namespace {namespace}: invalid index"]
    if any(e.data[0] == index and e.key != namespace for e in definitions):
        return None, [f"namespace {namespace}: index shared with another namespace"]
    return index, []


def scan(partition: bytes, namespace: str, accept: Callable[[str], bool]) -> Scan:
    """Strictly read the written values in ``namespace`` whose key ``accept`` allows."""
    damage: list[str] = []
    entries = _pages(partition, damage)
    index, problems = _namespace_index(entries, namespace)
    problems = damage + problems
    copies: dict[str, list[Value | None]] = {}
    if index is not None:
        for entry in entries:
            if entry.namespace == index and accept(entry.key):
                copies.setdefault(entry.key, []).append(_decode(entry))
    values: dict[str, Value] = {}
    for key, found in sorted(copies.items()):
        if any(value is None for value in found):
            problems.append(f"{key}: undecodable value")
        elif len(set(found)) > 1:
            problems.append(f"{key}: written copies disagree")
        else:
            value = found[0]
            assert value is not None
            values[key] = value
    return Scan(found=index is not None, values=values, problems=tuple(problems))


# --- M5Launcher 3.0.0's app registry (namespace l_apps, src/app_registry.cpp @ 4b06de6) ---
# For an app partition labelled L, the key L holds its display name, s_L the SPIFFS/LittleFS
# partition linked to it, f_L its comma-separated FAT partitions and n_L its backup number
# (keys are truncated to 15 characters). Deleting the app erases its f_ partitions and its s_
# partition unless that one is labelled "spiffs" (launcherDeleteAppByLabel), then removes all
# four keys (launcherRemoveAppMetadata).

_REGISTRY_KEY = re.compile(r"(?:[sfn]_)?[A-Za-z0-9_.-]{1,15}")
_LABEL = re.compile(r"[A-Za-z0-9_.-]{1,15}")


@dataclass(frozen=True)
class Registry:
    found: bool  # the l_apps namespace exists
    apps: dict[str, dict[str, object]]  # app label -> registered, spiffs link, fat links
    problems: tuple[str, ...]

    @property
    def established(self) -> bool:
        return not self.problems


def launcher_registry(partition: bytes) -> Registry:
    """Launcher's app registry, as its delete path would read it, or why it can't be known."""
    result = scan(partition, "l_apps", lambda key: _REGISTRY_KEY.fullmatch(key) is not None)
    problems = list(result.problems)
    apps: dict[str, dict[str, object]] = {}

    def app(label: str) -> dict[str, object]:
        return apps.setdefault(label, {"registered": False, "spiffs": None, "fat": []})

    for key, value in result.values.items():
        if not isinstance(value, str):
            problems.append(f"{key}: not a string")
            continue
        prefix, rest = key[:2], key[2:]
        if prefix not in ("s_", "f_", "n_") or not rest:
            app(key)["registered"] = True
            continue
        if prefix == "n_":
            app(rest)
            continue
        labels = [part.strip() for part in value.split(",") if part.strip()]
        if not all(_LABEL.fullmatch(label) for label in labels) or (
            prefix == "s_" and len(labels) > 1
        ):
            problems.append(f"{key}: not a partition label")
            continue
        if prefix == "s_":
            app(rest)["spiffs"] = labels[0] if labels else None
        else:
            app(rest)["fat"] = labels
    return Registry(found=result.found, apps=apps, problems=tuple(problems))
