"""One-time sanitation of reclaimed flash (#50, owner decision B6): the host-side, read-only
part of ``egate`` and ``echeck``.

Everything here works on files: the source image (the verified standalone rollback image,
``P1``), a verified pre-erase full read of the destination (Launcher) layout, the pinned
firmware file Launcher installed as the guest app, and a post-erase read. Nothing talks to a
device.

**Reclaimed** bytes are bytes that the source layout kept in one of its data partitions
(MeshCore's node data in ``spiffs``, the core dump) and that the destination layout gives to
the guest's new data partition or leaves unallocated. Launcher erases neither: it doesn't
erase a new data partition it has nothing to copy into, nor free space. So they keep what the
source left there; in the rehearsal, block headers of MeshCore's old SPIFFS volume.

Every check reads the flash as it is now (observable state). None of them can show what
happened to it in between: a sector erased and programmed again can look exactly like one
that was never touched. **That the guest has not used its storage since its install is a
prerequisite the controlled procedure establishes** (the guest powered off at its first
screen, the device untouched since the pre-erase read); the checks below only support it.

``plan`` passes only when:

- both images are complete 8 MiB reads with valid partition tables (MD5 valid, Launcher's
  layout rules, nothing hidden after the MD5 entry);
- the source is a standalone layout: exactly one SPIFFS-subtype partition, and otherwise only
  app partitions and ``nvs``, ``otadata``, ``phy`` and ``coredump`` (anything else would be
  neither reclaimed nor verified, so it fails closed);
- the destination holds exactly one resident (data/spiffs, the stated label and size, the
  first and lowest-offset SPIFFS entry, as MeshCore mounts it) and one guest data partition
  (data/spiffs, the stated label and size, above the resident), and otherwise only app
  partitions and the system data partitions ``nvs``, ``otadata``, ``phy`` and ``coredump``.
  Anything else is a layout this plan was not made for (fails closed);
- the guest data partition shows no filesystem signature (``erased`` or ``unformatted``),
  which supports, but cannot prove, that the guest has not used it yet;
- there is at least one reclaimed range, and every range is 4 KiB aligned and touches neither
  the bootloader and partition-table area nor any destination partition other than the guest
  data partition (``slot.conflicts``, the same rule as an app-slot write);
- every sector in the ranges is consistent with the source's bytes, partly or wholly erased:
  every bit set in the source is still set (programming only clears bits, an erase only sets
  them). Bytes written there in a way the signatures miss usually fail here. It is a check
  of observable state, not of history: a sector erased and programmed again only with bits
  the source had clear (or with the source's own bytes) passes;
- **the source data the destination keeps is positively verified** (the supported model):
  every stretch of a source data partition that a destination partition other than the
  guest data partition keeps lies in the stated guest app partition, except the source's
  own ``nvs``, ``otadata`` and ``phy`` partitions kept in place as the very same partition
  (reported as ``kept_in_place``; the destination's own system partitions, neither erased
  nor verified here); that
  guest app partition starts with exactly the app Launcher 3.0.0 installs from the pinned
  artifact (``launcher.install_plan``: the app of a merged image, or the measured app-only
  image; the artifact checked as ``slot.plan`` checks one); and every byte of those kept
  stretches past the app's end is 0xFF. Launcher erases the 4 KiB sectors an install
  writes, and only those (``writeRawFlashBytes``, ``src/idf/idf_update.cpp`` at
  ``4b06de6``), so the rest of the app's last sector is erased padding, and a slot tail
  past it keeps whatever was there before: if that is source data, the plan refuses. This
  replaces recognising residual filesystem fragments, which misses blocks whose SPIFFS
  magic is damaged.

``verify_erase`` recomputes that plan and compares a post-erase read with the pre-erase read:
every planned range is 0xFF, and every byte outside the ranges equals the pre-erase read.

Reports hold addresses, lengths, partition labels, digests and block roles in the ranges
(erased, a block of the source's SPIFFS volume with its page counts, or other non-erased
bytes), never contents. This removes stale data from reclaimed flash once. It does not
detect arbitrary deleted data, and it is not isolation between firmware: any firmware can
still read, erase or format any partition.
"""

import hashlib
import struct
from dataclasses import dataclass
from typing import Any

from cardlab import launcher, slot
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
# Source data partitions the destination may keep in place as the very same partition (same
# type, subtype, offset and size): otadata (ota), phy and nvs. Not the core dump.
_KEPT_IN_PLACE_SUBTYPES = {0x00, 0x01, 0x02}
# What a standalone source may hold besides apps: those, the core dump and one SPIFFS volume.
# Anything else (another filesystem, nvs_keys, a custom type) is a source this plan was not
# made for: its bytes would be neither reclaimed nor verified (fails closed).
_SOURCE_DATA_SUBTYPES = {0x00, 0x01, 0x02, 0x03, _SPIFFS}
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
    guest_app: str  # the guest's app partition, which keeps source data (bitpir)
    guest_artifact_sha256: str  # the pinned firmware file Launcher installed into it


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


def _kept(
    source: PartitionTable, guest: Partition, destination: PartitionTable
) -> tuple[list[tuple[int, int, str, str]], list[tuple[int, int, str, str]]]:
    """Each stretch of a source data partition that a destination partition other than the
    guest data partition keeps (and that is therefore never erased here), in address order:
    (start, end, source label, destination label). Returns the stretches that must be
    verified, and apart from them the source's own nvs, otadata and phy partitions kept in
    place as the very same partition (neither erased nor verified here)."""
    retained: list[tuple[int, int, str, str]] = []
    in_place: list[tuple[int, int, str, str]] = []
    for p in source.partitions:
        if p.type != _DATA:
            continue
        for q in destination.partitions:
            low, high = max(p.offset, q.offset), min(p.end, q.end)
            if q is guest or low >= high:
                continue
            same = (q.type, q.subtype, q.offset, q.size) == (p.type, p.subtype, p.offset, p.size)
            kept = in_place if same and p.subtype in _KEPT_IN_PLACE_SUBTYPES else retained
            kept.append((low, high, p.label, q.label))
    return sorted(retained), sorted(in_place)


def _guest_artifact(
    artifact: bytes, expected_sha256: str
) -> tuple[list[_Check], dict[str, Any], bytes | None]:
    """The pinned guest artifact and the app Launcher 3.0.0 writes from it
    (``launcher.install_plan``), checked as ``slot.plan`` checks an artifact."""
    digest = hashlib.sha256(artifact).hexdigest()
    summary: dict[str, Any] = {"bytes": len(artifact), "sha256": digest}
    checks = [_Check("guest_artifact_sha256_matches", digest == expected_sha256.lower())]
    try:
        install = launcher.install_plan(artifact)
    except launcher.LauncherError as error:
        return [*checks, _Check("guest_artifact_installable", False, str(error))], summary, None
    app = artifact[install.app_offset : install.app_offset + install.app_size]
    summary |= {
        "format": install.format,
        "app_offset": _hex(install.app_offset),
        "app_size": _hex(len(app)),
    }
    checks.append(_Check("guest_artifact_installable", True))
    # slot's ESP-image checks on the app itself; the digest that matters is the file's (above).
    image_checks, _ = slot._artifact_checks(app, hashlib.sha256(app).hexdigest())
    checks += [
        _Check(f"guest_{c.name}", c.passed, c.detail)
        for c in image_checks
        if c.name != "artifact_sha256_matches"
    ]
    return checks, summary, app


def _inconsistent_with_source(
    source: bytes, preerase: bytes, ranges: list[tuple[int, int]]
) -> list[int]:
    """Sectors in RANGES whose pre-erase bytes clear a bit that the source had set, so they
    are not the source's bytes, partly or wholly erased (programming only clears bits, an
    erase only sets them). Observable state only: a sector erased and programmed again with
    bits the source had clear, or with the source's own bytes, is not found."""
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


def _retained_checks(
    source: PartitionTable,
    guest: Partition,
    guest_app: Partition,
    destination: PartitionTable,
    preerase: bytes,
    app: bytes | None,
    report: dict[str, Any],
) -> list[_Check]:
    """Positive verification of the source data the destination keeps: it lies in the guest
    app partition, which holds exactly the artifact's app, and is 0xFF past the app's end."""
    retained, in_place = _kept(source, guest, destination)
    report["guest_app"] = _partition(guest_app)
    for key, stretches in (("retained", retained), ("kept_in_place", in_place)):
        report[key] = [
            {"offset": _hex(s), "length": _hex(e - s), "source": src, "destination": dst}
            for s, e, src, dst in stretches
        ]
    elsewhere = [f"{dst} at {_hex(s)}" for s, _, _, dst in retained if dst != guest_app.label]
    # Launcher refuses an image whose sectors don't fit the partition (launcherRawUpdateBegin);
    # partition sizes are whole sectors in a valid table, so the length decides.
    fits = app is not None and len(app) <= guest_app.size  # install_plan never gives 0
    size = len(app) if app is not None and fits else 0
    held = preerase[guest_app.offset : guest_app.offset + size]
    # Without an app that fits, nothing is verified as the artifact: every kept byte must be 0xFF.
    app_end = guest_app.offset + size
    not_erased = ""
    for start, end, _, dst in retained:
        low = max(start, app_end)
        if dst == guest_app.label and low < end and not not_erased:
            not_erased = _first_difference(preerase[low:end], b"\xff" * (end - low), low)
    return [
        _Check("guest_app_is_app", guest_app.type == _APP, guest_app.type_name),
        _Check("guest_artifact_fits_guest_app", fits, _hex(len(app)) if app is not None else ""),
        _Check("retained_source_data_only_in_guest_app", not elsewhere, ", ".join(elsewhere)),
        _Check(
            "guest_app_holds_artifact",
            fits and held == app,
            _first_difference(held, app, guest_app.offset) if fits and app is not None else "",
        ),
        _Check("retained_source_data_erased_past_artifact", not not_erased, not_erased),
    ]


def plan(
    source: bytes, preerase: bytes, guest_artifact: bytes, request: RegionRequest
) -> dict[str, Any]:
    """Compute and check the reclaimed ranges before an erase; see the module docstring."""
    checks = [
        _Check("source_size_8mib", len(source) == FLASH_SIZE, f"{len(source)} bytes"),
        _Check("preerase_size_8mib", len(preerase) == FLASH_SIZE, f"{len(preerase)} bytes"),
    ]
    artifact_checks, artifact_summary, app = _guest_artifact(
        guest_artifact, request.guest_artifact_sha256
    )
    checks += artifact_checks
    report: dict[str, Any] = {
        "version": 1,
        "source": {"bytes": len(source), "sha256": hashlib.sha256(source).hexdigest()},
        "preerase": {"bytes": len(preerase), "sha256": hashlib.sha256(preerase).hexdigest()},
        "guest_artifact": artifact_summary,
        "resident": None,
        "guest": None,
        "guest_app": None,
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
    foreign = [
        p.label
        for p in source_table.partitions
        if p.type not in (_APP, _DATA)
        or (p.type == _DATA and p.subtype not in _SOURCE_DATA_SUBTYPES)
    ]
    checks += [
        _Check(
            "source_is_standalone",
            len(volumes) == 1,
            f"{len(volumes)} SPIFFS-subtype partitions",
        ),
        _Check("source_partitions_expected", not foreign, ", ".join(foreign)),
    ]
    resident = _unique(destination, request.resident, "resident", checks)
    guest = _unique(destination, request.guest, "guest", checks)
    guest_app = _unique(destination, request.guest_app, "guest_app", checks)
    if resident is None or guest is None or guest_app is None or len(volumes) != 1:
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
            "guest_has_no_filesystem_signature",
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
    written = _inconsistent_with_source(source, preerase, ranges)
    checks += [
        _Check("reclaimed_ranges_found", bool(ranges)),
        _Check(
            "reclaimed_bytes_consistent_with_source",
            not written,
            f"{len(written)} sectors clear bits the source had set, first at {_hex(written[0])}"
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
    checks += _retained_checks(source_table, guest, guest_app, destination, preerase, app, report)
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
    for index, (x, y) in enumerate(zip(a, b, strict=False)):
        if x != y:
            return f"first difference at {_hex(base + index)}"
    # One is a prefix of the other: a region cut short by the end of a read (invalid table).
    return f"first difference at {_hex(base + min(len(a), len(b)))}"


def verify_erase(
    source: bytes,
    preerase: bytes,
    posterase: bytes,
    guest_artifact: bytes,
    request: RegionRequest,
) -> dict[str, Any]:
    """Check a post-erase read against the pre-erase read; see the module docstring."""
    planned = plan(source, preerase, guest_artifact, request)
    checks = [_Check(c["name"], c["passed"], c["detail"]) for c in planned["checks"]]
    checks.append(_Check("plan_passed", planned["passed"]))
    checks.append(
        _Check("posterase_size_8mib", len(posterase) == FLASH_SIZE, f"{len(posterase)} bytes")
    )
    keys = (
        "version",
        "source",
        "preerase",
        "guest_artifact",
        "resident",
        "guest",
        "guest_app",
        "reclaimed",
        "retained",
        "kept_in_place",
    )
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
