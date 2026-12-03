"""One-time sanitation of reclaimed flash (#50, owner decision B6): the host-side, read-only
part of ``egate`` and ``echeck``.

Everything here works on files: the source image (the verified standalone rollback image,
``P1``), a verified pre-erase full read of the destination (Launcher) layout, and a post-erase
read. Nothing talks to a device.

**Reclaimed** bytes are bytes that the source layout kept in one of its data partitions
(MeshCore's node data in ``spiffs``, the core dump) and that the destination layout gives to
the guest's new data partition or leaves unallocated. Launcher erases neither: it doesn't
erase a new data partition it has nothing to copy into, nor free space. So they keep what the
source left there; in the rehearsal, block headers of MeshCore's old SPIFFS volume.

``plan`` passes only when:

- both images are complete 8 MiB reads with valid partition tables (MD5 valid, Launcher's
  layout rules, nothing hidden after the MD5 entry);
- the source is a standalone layout: exactly one SPIFFS-subtype partition;
- the destination holds exactly one resident (data/spiffs, the stated label and size, the
  first and lowest-offset SPIFFS entry, as MeshCore mounts it) and one guest (data/spiffs,
  the stated label and size, above the resident), and otherwise only app partitions and the
  system data partitions ``nvs``, ``otadata``, ``phy`` and ``coredump``. Anything else is a
  layout this plan was not made for (fails closed);
- the guest holds no filesystem yet (``erased`` or ``unformatted``, by signature): an erase
  after the guest's first storage use would destroy the guest's data;
- there is at least one reclaimed range, and every range is 4 KiB aligned and touches neither
  the bootloader and partition-table area nor any destination partition other than the guest
  (``slot.conflicts``, the same rule as an app-slot write);
- every sector in the ranges still holds the source's bytes, or the source's bytes partly or
  wholly erased (every bit set in the source is still set: an erase only sets bits). So
  nothing has been written there since the source was read, and the erase can only remove
  bytes the source image keeps. Anything else, such as a guest that stored data in a way
  the signatures miss, fails.

Stretches of the source's SPIFFS partition that the destination gives to partitions other
than the guest are never erased here (they are app slots or retained data). The report lists
their block roles too (``retained_residual``), and the plan fails if any of them still holds
the source volume's data, index or deleted pages: Launcher 3.0.0 erases only the sectors an
install writes (``writeRawFlashBytes``, ``src/idf/idf_update.cpp`` at ``4b06de6``), so an app
smaller than its slot would leave the old node data in the slot's tail. Blocks with nothing
but SPIFFS headers are reported, not refused.

``verify_erase`` recomputes that plan and compares a post-erase read with the pre-erase read:
every planned range is 0xFF, and every byte outside the ranges is unchanged.

Reports hold addresses, lengths, partition labels and block roles (erased, a block of the
source's SPIFFS volume with its page counts, or other non-erased bytes), never contents.
This removes stale data from reclaimed flash once. It is not isolation between firmware: any
firmware can still read, erase or format any partition.
"""

import hashlib
import struct
from dataclasses import dataclass
from typing import Any

from cardlab import slot
from cardlab.image import _classify_guest
from cardlab.partitions import (
    TABLE_MAX_LENGTH,
    TABLE_OFFSET,
    Partition,
    PartitionTable,
    PartitionTableError,
    parse_partition_table,
)

FLASH_SIZE = slot.FLASH_SIZE
SECTOR = slot.SECTOR
_ENTRY_SIZE = 32
_APP, _DATA, _SPIFFS = 0x00, 0x01, 0x82
# Data partitions a Launcher layout keeps besides the resident and the guest: nvs, otadata
# (ota), phy and coredump. They hold retained data and are never reclaimed.
_SYSTEM_DATA_SUBTYPES = {0x00, 0x01, 0x02, 0x03}
_GUEST_STATES_BEFORE_USE = ("erased", "unformatted")
# SPIFFS geometry as cardlab's reader uses it (spiffs.py): one lookup page per 4 KiB block,
# u16 object ids (0xFFFF free, 0x0000 deleted, top bit set for index pages), and the block
# magic in the last 4 bytes of the lookup page, encoding the volume's block count.
_PAGE = 256
_PAGES_PER_BLOCK = SECTOR // _PAGE
_MAGIC_BASE = (0x20140529 ^ _PAGE) & 0xFFFF


@dataclass(frozen=True)
class RegionRequest:
    """The destination roles the owner states; each must match the pre-erase read exactly."""

    resident: str
    resident_size: int
    guest: str
    guest_size: int


@dataclass(frozen=True)
class _Check:
    name: str
    passed: bool
    detail: str = ""


def _hex(value: int) -> str:
    return f"0x{value:x}"


def _table(image: bytes, side: str, checks: list[_Check]) -> PartitionTable | None:
    """Parse one image's table and add its checks; None if it cannot be read at all."""
    try:
        table = parse_partition_table(
            image[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH], flash_size=len(image)
        )
    except PartitionTableError as error:
        checks.append(_Check(f"{side}_partition_table_readable", False, str(error)))
        return None
    checks.append(
        _Check(
            f"{side}_partition_table_valid",
            table.md5_valid is True and not table.problems,
            "; ".join(table.problems),
        )
    )
    # As in slot.plan: ESP-IDF reads on past the MD5 entry, cardlab's parser doesn't.
    table_end = TABLE_OFFSET + (len(table.partitions) + 1) * _ENTRY_SIZE
    rest = image[table_end : TABLE_OFFSET + TABLE_MAX_LENGTH]
    checks.append(_Check(f"{side}_partition_table_ends_after_md5", rest == b"\xff" * len(rest)))
    return table


def _partition(p: Partition) -> dict[str, Any]:
    return {
        "label": p.label,
        "type": p.type_name,
        "subtype": p.subtype_name,
        "offset": _hex(p.offset),
        "size": _hex(p.size),
    }


def _unique(table: PartitionTable, label: str, role: str, checks: list[_Check]) -> Partition | None:
    matches = [p for p in table.partitions if p.label == label]
    checks.append(_Check(f"{role}_unique", len(matches) == 1, f"{len(matches)} with label {label}"))
    return matches[0] if len(matches) == 1 else None


def _free_space(table: PartitionTable) -> list[tuple[int, int]]:
    """Half-open ranges outside the bootloader and table area and outside every partition."""
    free, position = [], slot.PROTECTED_END
    for p in sorted(table.partitions, key=lambda p: p.offset):
        if p.offset > position:
            free.append((position, p.offset))
        position = max(position, p.end)
    if position < FLASH_SIZE:
        free.append((position, FLASH_SIZE))
    return free


def _pieces(
    source: PartitionTable, guest: Partition, destination: PartitionTable
) -> list[dict[str, Any]]:
    """Each stretch of a source data partition that the destination reclaims, in address
    order: the guest's partition or free space."""
    targets = [(guest.offset, guest.end, f"guest {guest.label}")]
    targets += [(start, end, "unallocated") for start, end in _free_space(destination)]
    pieces = []
    for p in source.partitions:
        if p.type != _DATA:
            continue
        for start, end, role in targets:
            low, high = max(p.offset, start), min(p.end, end)
            if low < high:
                pieces.append({"start": low, "end": high, "source": p.label, "destination": role})
    return sorted(pieces, key=lambda piece: piece["start"])


def _retained_stretches(
    volume: Partition, guest: Partition, destination: PartitionTable
) -> list[tuple[int, int, str]]:
    """The stretches of the source's SPIFFS partition that destination partitions other than
    the guest keep (and that are therefore never erased here)."""
    stretches = []
    for p in sorted(destination.partitions, key=lambda p: p.offset):
        low, high = max(p.offset, volume.offset), min(p.end, volume.end)
        if p is not guest and low < high:
            stretches.append((low, high, p.label))
    return stretches


def _written_since_source(
    source: bytes, preerase: bytes, ranges: list[tuple[int, int]]
) -> list[int]:
    """Sectors in RANGES whose pre-erase bytes are not the source's bytes, partly or wholly
    erased. Flash writes only clear bits and an erase only sets them, so a sector where every
    bit set in the source is still set holds nothing written since the source was read."""
    written = []
    for start, end in ranges:
        for address in range(start, end, SECTOR):
            src = int.from_bytes(source[address : address + SECTOR], "little")
            pre = int.from_bytes(preerase[address : address + SECTOR], "little")
            if pre & src != src:
                written.append(address)
    return written


def _merge(pieces: list[dict[str, Any]]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for piece in pieces:
        if ranges and piece["start"] <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], piece["end"]))
        else:
            ranges.append((piece["start"], piece["end"]))
    return ranges


def _block_role(image: bytes, address: int, volume: Partition) -> tuple[str, dict[str, int]]:
    """What one 4 KiB block holds, by structure only: erased, a block of the source's SPIFFS
    volume (its magic for this position, with counts of its pages by lookup entry), or other
    non-erased bytes."""
    block = image[address : address + SECTOR]
    if block == b"\xff" * SECTOR:
        return "erased", {}
    if volume.offset <= address < volume.end:
        index = (address - volume.offset) // SECTOR
        expected = (_MAGIC_BASE ^ (volume.size // SECTOR - index)) & 0xFFFF
        if struct.unpack_from("<H", block, _PAGE - 4)[0] == expected:
            counts = {"data": 0, "index": 0, "deleted": 0, "free": 0}
            for entry in range(_PAGES_PER_BLOCK - 1):
                object_id = struct.unpack_from("<H", block, entry * 2)[0]
                if object_id == 0xFFFF:
                    counts["free"] += 1
                elif object_id == 0x0000:
                    counts["deleted"] += 1
                elif object_id & 0x8000:
                    counts["index"] += 1
                else:
                    counts["data"] += 1
            return "source-spiffs", counts
    return "other", {}


def _roles(image: bytes, start: int, end: int, volume: Partition) -> list[dict[str, Any]]:
    """Block roles over [start, end), consecutive blocks of one role merged, page counts
    summed. Addresses and counts only."""
    runs: list[dict[str, Any]] = []
    for address in range(start, end, SECTOR):
        role, counts = _block_role(image, address, volume)
        if runs and runs[-1]["role"] == role:
            run = runs[-1]
            run["blocks"] += 1
            for key, value in counts.items():
                run["pages"][key] += value
        else:
            runs.append({"offset": address, "role": role, "blocks": 1, "pages": dict(counts)})
    for run in runs:
        run["offset"] = _hex(run["offset"])
        run["length"] = _hex(run["blocks"] * SECTOR)
        if not run["pages"]:
            del run["pages"]
    return runs


def plan(source: bytes, preerase: bytes, request: RegionRequest) -> dict[str, Any]:
    """Compute and check the reclaimed ranges before an erase; see the module docstring."""
    checks = [
        _Check("source_size_8mib", len(source) == FLASH_SIZE, f"{len(source)} bytes"),
        _Check("preerase_size_8mib", len(preerase) == FLASH_SIZE, f"{len(preerase)} bytes"),
    ]
    report: dict[str, Any] = {
        "version": 1,
        "source": {"bytes": len(source), "sha256": hashlib.sha256(source).hexdigest()},
        "preerase": {"bytes": len(preerase), "sha256": hashlib.sha256(preerase).hexdigest()},
        "resident": None,
        "guest": None,
    }
    if len(source) != FLASH_SIZE or len(preerase) != FLASH_SIZE:
        return _finish(report, checks)  # every address below assumes complete reads
    source_table = _table(source, "source", checks)
    destination = _table(preerase, "preerase", checks)
    if source_table is None or destination is None:
        return _finish(report, checks)
    report["source"]["data_partitions"] = [
        _partition(p) for p in source_table.partitions if p.type == _DATA
    ]
    volumes = [p for p in source_table.partitions if (p.type, p.subtype) == (_DATA, _SPIFFS)]
    checks.append(
        _Check(
            "source_is_standalone",
            len(volumes) == 1,
            f"{len(volumes)} SPIFFS-subtype partitions",
        )
    )
    resident = _unique(destination, request.resident, "resident", checks)
    guest = _unique(destination, request.guest, "guest", checks)
    if resident is None or guest is None or len(volumes) != 1:
        return _finish(report, checks)
    report["resident"] = _partition(resident)
    filesystem = _classify_guest(preerase[guest.offset : guest.end])
    report["guest"] = _partition(guest) | {"filesystem": filesystem}
    unexpected = [
        p.label
        for p in destination.partitions
        if p.type not in (_APP, _DATA)
        or (
            p.type == _DATA
            and p is not resident
            and p is not guest
            and p.subtype not in _SYSTEM_DATA_SUBTYPES
        )
    ]
    spiffs_entries = [p for p in destination.partitions if (p.type, p.subtype) == (_DATA, _SPIFFS)]
    first_spiffs = bool(spiffs_entries) and spiffs_entries[0] is resident
    lowest_spiffs = bool(spiffs_entries) and min(spiffs_entries, key=lambda p: p.offset) is resident
    checks += [
        _Check(
            "resident_is_spiffs_data",
            (resident.type, resident.subtype) == (_DATA, _SPIFFS),
            f"{resident.type_name}/{resident.subtype_name}",
        ),
        _Check("resident_size", resident.size == request.resident_size, _hex(resident.size)),
        _Check(
            "resident_first_and_lowest_spiffs",
            first_spiffs and lowest_spiffs,
            "" if first_spiffs and lowest_spiffs else ", ".join(p.label for p in spiffs_entries),
        ),
        _Check(
            "guest_is_spiffs_data",
            (guest.type, guest.subtype) == (_DATA, _SPIFFS),
            f"{guest.type_name}/{guest.subtype_name}",
        ),
        _Check("guest_size", guest.size == request.guest_size, _hex(guest.size)),
        _Check("guest_above_resident", guest.offset > resident.offset, _hex(guest.offset)),
        _Check(
            "guest_holds_no_filesystem",
            filesystem in _GUEST_STATES_BEFORE_USE,
            filesystem,
        ),
        _Check("destination_partitions_expected", not unexpected, ", ".join(unexpected)),
    ]
    pieces = _pieces(source_table, guest, destination)
    ranges = _merge(pieces)
    report["reclaimed"] = [
        {
            "offset": _hex(piece["start"]),
            "length": _hex(piece["end"] - piece["start"]),
            "source": piece["source"],
            "destination": piece["destination"],
        }
        for piece in pieces
    ]
    misaligned = [f"{_hex(s)}-{_hex(e)}" for s, e in ranges if s % SECTOR or e % SECTOR]
    touched = sorted(
        {name for s, e in ranges for name in slot.conflicts(s, e, guest, destination.partitions)}
    )
    written = _written_since_source(source, preerase, ranges)
    checks += [
        _Check("reclaimed_ranges_found", bool(ranges)),
        _Check(
            "reclaimed_bytes_unchanged_since_source",
            not written,
            f"{len(written)} sectors written since the source, first at {_hex(written[0])}"
            if written
            else "",
        ),
        _Check("reclaimed_ranges_sector_aligned", not misaligned, ", ".join(misaligned)),
        _Check("reclaimed_ranges_clear_of_retained_regions", not touched, ", ".join(touched)),
    ]
    report["residual"] = [
        {"offset": _hex(s), "length": _hex(e - s), "blocks": _roles(preerase, s, e, volumes[0])}
        for s, e in ranges
    ]
    report["retained_residual"] = [
        {
            "offset": _hex(s),
            "length": _hex(e - s),
            "destination": label,
            "blocks": _roles(preerase, s, e, volumes[0]),
        }
        for s, e, label in _retained_stretches(volumes[0], guest, destination)
    ]
    node_pages = [
        f"{stretch['destination']} at {run['offset']}"
        for stretch in report["retained_residual"]
        for run in stretch["blocks"]
        if run["role"] == "source-spiffs"
        and run["pages"]["free"] < run["blocks"] * (_PAGES_PER_BLOCK - 1)
    ]
    checks.append(
        _Check(
            "retained_partitions_hold_no_source_node_pages",
            not node_pages,
            ", ".join(node_pages),
        )
    )
    report = _finish(report, checks)
    if report["passed"]:
        report["erase"] = {
            "ranges": [
                {
                    "offset": _hex(s),
                    "length": _hex(e - s),
                    "end": _hex(e),
                    "last": _hex(e - 1),  # inclusive, as esptool prints it
                }
                for s, e in ranges
            ],
            "bytes": sum(e - s for s, e in ranges),
        }
    return report


def _first_difference(a: bytes, b: bytes, base: int) -> str:
    if a == b:
        return ""
    for index, (x, y) in enumerate(zip(a, b, strict=True)):
        if x != y:
            return f"first difference at {_hex(base + index)}"
    return ""


def verify_erase(
    source: bytes, preerase: bytes, posterase: bytes, request: RegionRequest
) -> dict[str, Any]:
    """Check a post-erase read against the pre-erase read; see the module docstring."""
    planned = plan(source, preerase, request)
    checks = [_Check(c["name"], c["passed"], c["detail"]) for c in planned["checks"]]
    checks.append(_Check("plan_passed", planned["passed"]))
    checks.append(
        _Check("posterase_size_8mib", len(posterase) == FLASH_SIZE, f"{len(posterase)} bytes")
    )
    keys = ("version", "source", "preerase", "resident", "guest", "reclaimed")
    report = {key: planned[key] for key in keys if key in planned}
    report["posterase"] = {
        "bytes": len(posterase),
        "sha256": hashlib.sha256(posterase).hexdigest(),
    }
    if not planned["passed"] or len(posterase) != len(preerase):
        return _finish(report, checks)
    report["erase"] = planned["erase"]
    position = 0
    for number, entry in enumerate(planned["erase"]["ranges"]):
        start, end = int(entry["offset"], 16), int(entry["end"], 16)
        before, expected = posterase[position:start], preerase[position:start]
        checks.append(
            _Check(
                f"unchanged_before_range_{number}",
                before == expected,
                _first_difference(before, expected, position),
            )
        )
        erased = posterase[start:end]
        checks.append(
            _Check(
                f"range_{number}_erased",
                erased == b"\xff" * (end - start),
                _first_difference(erased, b"\xff" * (end - start), start),
            )
        )
        position = end
    after, expected = posterase[position:], preerase[position:]
    checks.append(
        _Check(
            "unchanged_after_ranges",
            after == expected,
            _first_difference(after, expected, position),
        )
    )
    return _finish(report, checks)


def _finish(report: dict[str, Any], checks: list[_Check]) -> dict[str, Any]:
    report["checks"] = [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks]
    report["passed"] = all(c.passed for c in checks)
    return report
