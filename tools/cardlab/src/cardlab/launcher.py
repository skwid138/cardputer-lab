"""What M5Launcher 3.0.0 does with a firmware file it installs from SD: sizing and placement.

This is emulation of Launcher's code, not a hardware observation. It is ported from the
firmware catalog's research inspector (``research/firmware-catalog/inspect_images.py``, PR #35,
2026-12-01), which mirrors bmorcelli/Launcher 3.0.0 (4b06de691df15b0fe6a9f09f56d1d107bbf32b12):

- ``src/sd_functions.cpp``: ``updateFromSD`` (merged iff bytes 0x8000..0x8002 are AA 50 01; the
  app is the first factory, ota_0 or test entry), ``measureSdEspImage``, ``effectiveSdAppSize``,
  ``sdPartitionIsEmpty`` (the first 16 payload bytes all 0xFF or all 0x00);
- ``src/partition_table_model.cpp``: ``launcherPartitionFreeRanges`` (free space starts at 0x9000),
  ``launcherPartitionFindFreeRange`` (first fit from the lowest offset), ``CreateOtaApp`` (64 KiB
  aligned), ``CreateData`` (4 KiB aligned), ``launcherPartitionFatPayloadPlan``;
- ``src/partition_install_layout.cpp``: data placement order (fixed-size SPIFFS/LittleFS, then FAT,
  then "use remaining"), reuse of an existing same-label partition without erasing it, and the
  app-then-data / data-then-app attempts before Launcher shows its layout menu (not emulated).
- The Cardputer build sets ``LAUNCHER_DEFAULT_SPIFFS_THRESHOLD=0x500000``
  (``boards/m5stack-cardputer/platformio.ini``).
"""

import struct
from dataclasses import dataclass

from cardlab.partitions import Partition, PartitionTableError, parse_partition_table

SPIFFS_DEFAULT = 0x70000
FAT_DEFAULT = 0x70000
SPIFFS_THRESHOLD = 0x500000
USE_REMAINING = "use-remaining"
APP_ALIGN = 0x10000
SECTOR = 0x1000
FIRST_FREE = 0x9000  # partition table offset 0x8000 + its 0x1000 sector
SUBTYPE_FAT, SUBTYPE_SPIFFS, SUBTYPE_LITTLEFS = 0x81, 0x82, 0x83
_FS_SUBTYPES = {SUBTYPE_FAT: "fat", SUBTYPE_SPIFFS: "spiffs", SUBTYPE_LITTLEFS: "littlefs"}
_INSTALLABLE_APP_SUBTYPES = (0x00, 0x10, 0x20)  # factory, ota_0, test
_TABLE_OFFSET = 0x8000
_MAX_SEGMENTS = 16


class LauncherError(ValueError):
    """Launcher 3.0.0 would not install this file."""


@dataclass(frozen=True)
class DataRequest:
    """A data partition Launcher creates (or reuses by label) for an install."""

    label: str
    subtype: int  # SUBTYPE_FAT, SUBTYPE_SPIFFS or SUBTYPE_LITTLEFS
    size: int | str  # bytes, or USE_REMAINING
    payload: bool = False  # Launcher copies data from the image into it

    @property
    def subtype_name(self) -> str:
        return _FS_SUBTYPES[self.subtype]


@dataclass(frozen=True)
class InstallPlan:
    format: str  # merged or app-only
    app_offset: int
    app_size: int
    app_slot: int
    data: tuple[DataRequest, ...]
    apps_not_installed: tuple[str, ...]
    app_partition_size: int | None = None  # the declared app partition (merged images only)


def subtype_name(subtype: int) -> str:
    return _FS_SUBTYPES[subtype]


def subtype_of(name: str) -> int:
    return next(code for code, n in _FS_SUBTYPES.items() if n == name)


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def measure_app(blob: bytes, offset: int) -> int | None:
    """measureSdEspImage: the image length Launcher measures, or None when it cannot."""
    if offset + 24 > len(blob) or blob[offset] != 0xE9:
        return None
    segments, hash_appended = blob[offset + 1], blob[offset + 23]
    if not 0 < segments <= _MAX_SEGMENTS:
        return None
    cursor = offset + 24
    for _ in range(segments):
        if cursor + 8 > len(blob):
            return None
        (size,) = struct.unpack_from("<I", blob, cursor + 4)
        cursor += 8
        if size > len(blob) or cursor > len(blob) - size:
            return None
        cursor += size
    end = _align(cursor, 16) + 1
    if hash_appended:
        end += 32
    end = _align(end, 16)
    if end <= offset or end > len(blob):
        return None
    return end - offset


def _payload_empty(blob: bytes, offset: int) -> bool:
    if offset == 0 or len(blob) <= offset:
        return True
    head = blob[offset : offset + 16]
    return head.count(0xFF) == len(head) or head.count(0x00) == len(head)


def is_merged(blob: bytes) -> bool:
    return blob[_TABLE_OFFSET : _TABLE_OFFSET + 3] == b"\xaa\x50\x01"


def _data_requests(blob: bytes, table: list[Partition]) -> list[DataRequest]:
    requests = []
    for p in table:
        if p.type != 0x01:
            continue
        if p.subtype in (SUBTYPE_SPIFFS, SUBTYPE_LITTLEFS):
            label = p.label or "spiffs"
            empty = _payload_empty(blob, p.offset)
            size: int | str
            if empty and p.size <= SPIFFS_THRESHOLD:
                size = SPIFFS_DEFAULT
            elif label != "spiffs" and p.size > SPIFFS_DEFAULT:
                size = p.size
            elif p.size > SPIFFS_THRESHOLD:
                size = USE_REMAINING
            else:
                size = SPIFFS_DEFAULT
            requests.append(DataRequest(label, p.subtype, size, not empty))
        elif p.subtype == SUBTYPE_FAT:
            available = len(blob) - p.offset if p.offset and len(blob) > p.offset else 0
            if p.label in ("sys", "system"):
                size = min(p.size, available) or FAT_DEFAULT
            else:
                size = FAT_DEFAULT
            requests.append(DataRequest(p.label, p.subtype, size, available > 0))
    return requests


def install_plan(blob: bytes) -> InstallPlan:
    """What Launcher installs from this file: the app's size and slot, and its data partitions."""
    if not is_merged(blob):
        if blob[:1] != b"\xe9":
            raise LauncherError("neither a merged image nor an app image")
        measured = measure_app(blob, 0)
        size = measured if measured is not None and measured < len(blob) else len(blob)
        return InstallPlan("app-only", 0, size, _align(size, APP_ALIGN), (), ())
    try:
        table = parse_partition_table(blob[_TABLE_OFFSET:]).partitions
    except PartitionTableError as error:
        raise LauncherError(f"unreadable partition table: {error}") from error
    app = next(
        (p for p in table if p.type == 0x00 and p.subtype in _INSTALLABLE_APP_SUBTYPES), None
    )
    if app is None:
        raise LauncherError("no factory, ota_0 or test app entry to install")
    if len(blob) < app.offset + app.size:
        size = len(blob) - app.offset  # the file's tail, unmeasured
    else:
        measured = measure_app(blob, app.offset)
        size = measured if measured is not None and measured < app.size else app.size
    if size <= 0:
        raise LauncherError("the app entry points past the end of the file")
    others = tuple(p.label for p in table if p.type == 0x00 and p is not app)
    return InstallPlan(
        "merged",
        app.offset,
        size,
        _align(size, APP_ALIGN),
        tuple(_data_requests(blob, table)),
        others,
        app.size,
    )


def _free_ranges(layout: list[Partition], flash_size: int) -> list[tuple[int, int]]:
    ranges, cursor = [], FIRST_FREE
    for p in sorted(layout, key=lambda p: p.offset):
        if p.offset > cursor:
            ranges.append((cursor, p.offset - cursor))
        cursor = max(cursor, p.end)
    if flash_size > cursor:
        ranges.append((cursor, flash_size - cursor))
    return ranges


def _first_fit(layout: list[Partition], size: int, alignment: int, flash_size: int) -> int | None:
    for start, length in _free_ranges(layout, flash_size):
        aligned = _align(start, alignment)
        if length >= aligned - start and length - (aligned - start) >= size:
            return aligned
    return None


def _by_label(layout: list[Partition], label: str) -> Partition | None:
    return next((p for p in layout if p.label == label), None)


def _add_app(layout: list[Partition], app_slot: int, label: str, flash_size: int) -> bool:
    ota_count = sum(1 for p in layout if p.type == 0x00 and 0x10 <= p.subtype <= 0x1F)
    offset = _first_fit(layout, app_slot, APP_ALIGN, flash_size)
    if offset is None or ota_count >= 16:
        return False
    layout.append(Partition(0x00, 0x10 + ota_count, offset, app_slot, label, 0))
    return True


def _add_data(layout: list[Partition], data: tuple[DataRequest, ...], flash_size: int) -> bool:
    fixed = [d for d in data if d.subtype != SUBTYPE_FAT and d.size != USE_REMAINING]
    fat = [d for d in data if d.subtype == SUBTYPE_FAT]
    remaining = [d for d in data if d.size == USE_REMAINING]
    for request in fixed + fat:
        assert isinstance(request.size, int)
        existing = _by_label(layout, request.label)
        if existing is not None:
            # Reused as it is, never erased; "Partition X is incompatible" otherwise.
            if existing.type != 0x01 or existing.subtype != request.subtype:
                return False
            if request.subtype == SUBTYPE_FAT and existing.size < request.size:
                return False
            continue
        size = _align(request.size, SECTOR)
        offset = _first_fit(layout, size, SECTOR, flash_size)
        if offset is None:
            return False
        layout.append(Partition(0x01, request.subtype, offset, size, request.label, 0))
    for request in remaining:
        existing = _by_label(layout, request.label)
        if existing is not None:
            if existing.type != 0x01 or existing.subtype != request.subtype:
                return False
            layout.remove(existing)  # dropped from the table, not erased
        ranges = [
            (_align(s, SECTOR), (n - (_align(s, SECTOR) - s)) // SECTOR * SECTOR)
            for s, n in _free_ranges(layout, flash_size)
        ]
        best = max(ranges, key=lambda r: r[1], default=(0, 0))
        if best[1] <= 0:
            return False
        layout.append(Partition(0x01, request.subtype, best[0], best[1], request.label, 0))
    return True


@dataclass(frozen=True)
class Placement:
    layout: tuple[Partition, ...]  # sorted by offset, as Launcher keeps its table
    order: str  # app-then-data or data-then-app


def place(
    layout: list[Partition],
    app_slot: int,
    data: tuple[DataRequest, ...],
    *,
    app_label: str,
    flash_size: int,
) -> Placement | None:
    """Launcher's install placement beside ``layout``, or None where it shows its layout menu."""
    for app_first in (True, False):
        candidate = list(layout)
        if app_first:
            fits = _add_app(candidate, app_slot, app_label, flash_size) and _add_data(
                candidate, data, flash_size
            )
        else:
            fits = _add_data(candidate, data, flash_size) and _add_app(
                candidate, app_slot, app_label, flash_size
            )
        if fits:
            order = "app-then-data" if app_first else "data-then-app"
            return Placement(tuple(sorted(candidate, key=lambda p: p.offset)), order)
    return None


def free_bytes(layout: list[Partition], flash_size: int) -> int:
    return sum(length for _, length in _free_ranges(layout, flash_size))
