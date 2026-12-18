"""Verify and compare full Cardputer flash images. Results are redacted by construction.

``verify`` answers "is this a complete, uncorrupted image of a working device, and does
it hold the expected MeshCore identity?" ``compare`` answers "did anything other than
legitimate runtime data change between two reads of the same device?" ``verify_baseline``
answers "is this a complete, uncorrupted image that holds no MeshCore identity?", for a
development unit's factory or as-found read (#9).
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any

from cardlab import meshcore, nvs
from cardlab.app_image import AppImageError, EspImage, parse_esp_image
from cardlab.otadata import select_boot_slot
from cardlab.partitions import (
    TABLE_MAX_LENGTH,
    TABLE_OFFSET,
    Partition,
    PartitionTable,
    PartitionTableError,
    flash_table,
    parse_partition_table,
)
from cardlab.spiffs import SpiffsError, SpiffsFile, SpiffsVolume, read_spiffs

FLASH_SIZE = 8 * 1024 * 1024
ESP32S3_CHIP_ID = 9
_SUBTYPE_SPIFFS = 0x82
_SUBTYPE_OTADATA = 0x00
_OTADATA_MIN_SIZE = 0x2000  # two 4 KiB sectors, one esp_ota_select_entry_t each
_SUBTYPE_FACTORY = 0x00
_REGION_BOOTLOADER = (0x0, TABLE_OFFSET)
_REGION_TABLE = (TABLE_OFFSET, TABLE_OFFSET + 0x1000)


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""


def _image_summary(image: EspImage) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "chip_id": image.chip_id,
        "length": image.length,
        "checksum_valid": image.checksum_valid,
        "sha256_valid": image.sha256_valid,
    }
    if image.description is not None:
        summary |= {
            "project": image.description.project_name,
            "version": image.description.version,
            "idf_version": image.description.idf_version,
            "compiled": f"{image.description.compile_date} {image.description.compile_time}",
        }
    return summary


def _slice(blob: bytes, partition: Partition) -> bytes:
    return blob[partition.offset : partition.end]


@dataclass(frozen=True)
class BootSelection:
    """The app partition cardlab infers ESP-IDF v4.4.7's bootloader boots, or why that is open.

    An inference under cardlab's model of that bootloader, not proof of what a device boots:
    the model leaves out the bootloader's fallback to another slot when the selected app won't
    load, and how the bootloader on the device was built (Launcher ships its own).

    ``status`` is ``otadata`` (a valid otadata entry selects it), ``default`` (otadata selects
    nothing, so the factory app boots, else ota_0), ``ambiguous`` (the image doesn't decide
    it) or ``none`` (the bootloader boots nothing and resets). ``reason`` is a short code for
    callers that word an open selection themselves; ``detail`` says it in words.
    """

    status: str
    partition: Partition | None = None
    sequence: int | None = None
    reason: str = ""
    detail: str = ""

    def report(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "partition": self.partition.label if self.partition is not None else None,
            "otadata_sequence": self.sequence,
            "detail": self.detail,
        }


_SLOTS_IRREGULAR = "the OTA app slots are not ota_0 to ota_N without gaps or duplicates"


def _boot_selection(blob: bytes, table: PartitionTable) -> BootSelection:
    """Which app boots, as inferred from a model of the bootloader: the one reading shared by
    ``verify``, ``compare`` and --expect-boot-b (see BootSelection for what it leaves out).

    ESP-IDF v4.4.7 bootloader_utility.c: bootloader_utility_load_partition_table keeps the
    *last* otadata and factory entries in table order and indexes OTA slots by subtype;
    read_otadata refuses an otadata partition smaller than two sectors (the bootloader then
    resets); bootloader_utility_get_selected_boot_partition boots OTA slot (seq - 1) % count
    of the valid entry with the highest sequence, or, with none, the factory app, else ota_0.
    The running app's esp_ota_ops writes the *first* otadata partition, so with several, which
    app is meant is open. A selected entry pending verification boots, or is aborted by a
    bootloader built with app rollback; the image doesn't record which bootloader reads it.
    """
    otadata = [p for p in table.partitions if (p.type, p.subtype) == (0x01, _SUBTYPE_OTADATA)]
    slots = table.ota_app_partitions()
    regular = [p.subtype for p in slots] == list(range(0x10, 0x10 + len(slots)))
    if len(otadata) > 1:
        detail = (
            f"{len(otadata)} otadata partitions; the bootloader reads the last, the running "
            "app's esp_ota_ops writes the first"
        )
        return BootSelection("ambiguous", reason="otadata_partitions", detail=detail)
    if otadata and otadata[0].size < _OTADATA_MIN_SIZE:
        detail = "the otadata partition is smaller than two 4 KiB sectors, so the bootloader resets"
        return BootSelection("none", reason="otadata_too_small", detail=detail)
    if not otadata:
        why = "no otadata partition"
    elif not slots:
        why = "no OTA app partition"
    else:
        selection = select_boot_slot(_slice(blob, otadata[0]), ota_slot_count=len(slots))
        why = "otadata has no valid entry"
        if selection.valid_entries and selection.slot is not None:
            if selection.pending_verify:
                detail = (
                    "the selected otadata entry is pending verification; a bootloader built "
                    "with app rollback aborts it, one without boots it"
                )
                return BootSelection("ambiguous", reason="pending_verify", detail=detail)
            if not regular:
                return BootSelection("ambiguous", reason="ota_slots", detail=_SLOTS_IRREGULAR)
            return BootSelection("otadata", slots[selection.slot], selection.sequence)
    return _default_boot(table, slots, regular, why)


def _default_boot(
    table: PartitionTable, slots: list[Partition], regular: bool, why: str
) -> BootSelection:
    """otadata selects nothing: the factory app boots, else ota_0 (``why`` says why)."""
    factories = [p for p in table.partitions if (p.type, p.subtype) == (0x00, _SUBTYPE_FACTORY)]
    if len(factories) > 1:
        detail = (
            f"{len(factories)} factory app partitions; the bootloader boots the last, the "
            "running app's esp_ota_ops takes the first"
        )
        return BootSelection("ambiguous", reason="no_selection", detail=detail)
    if factories:
        return BootSelection("default", factories[0], reason="no_selection", detail=why)
    if not slots:
        return BootSelection("none", reason="no_selection", detail="no bootable app partition")
    if not regular:
        return BootSelection("ambiguous", reason="no_selection", detail=_SLOTS_IRREGULAR)
    return BootSelection("default", slots[0], reason="no_selection", detail=why)


def _sums_entry(sums_text: str, image_name: str) -> str | None:
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*").split("/")[-1] == image_name:
            return parts[0].lower()
    return None


def _spiffs_partitions(table: PartitionTable) -> list[Partition]:
    return [p for p in table.partitions if p.type == 0x01 and p.subtype == _SUBTYPE_SPIFFS]


def _identity_copies(volume: SpiffsVolume) -> int:
    return sum(1 for f in volume.files if f.name == meshcore.IDENTITY)


def _identity_label(tables: list[PartitionTable | None], resident: str | None) -> str | None:
    """The label of the one SPIFFS partition whose identity is MeshCore's in every table.

    With a ``resident`` (the role context) it is exactly that partition. Without one, only a
    table with a single SPIFFS-subtype partition says which it is: under Launcher a guest's
    data shares the subtype, and which partition MeshCore mounts depends on the build. None
    when any table is missing or has no, or more than one, candidate (#44).
    """
    labels: set[str] = set()
    for table in tables:
        if table is None:
            return None
        candidates = [
            p for p in _spiffs_partitions(table) if resident is None or p.label == resident
        ]
        if len(candidates) != 1:
            return None
        labels.add(candidates[0].label)
    return labels.pop() if len(labels) == 1 else None


@dataclass(frozen=True)
class IdentitySource:
    """The authoritative image whose identity file the verified image's must equal (#49).

    ``partition`` is the source's SPIFFS partition holding it; None means the source's only
    SPIFFS partition. The bytes are never part of a repr, so they can't reach a log.
    """

    blob: bytes = field(repr=False)
    partition: str | None = None


def verify(
    blob: bytes,
    *,
    image_name: str,
    sums_text: str | None = None,
    expected_prefix: str | None = None,
    resident: str | None = None,
    resident_size: int | None = None,
    guest: str | None = None,
    guest_size: int | None = None,
    guest_filesystem: str | None = None,
    guest_sha256: str | None = None,
    deleting: str | None = None,
    deleting_spiffs_link: str | None = None,
    deleted: str | None = None,
    identity_source: IdentitySource | None = None,
) -> dict[str, Any]:
    checks: list[Check] = []
    digest = hashlib.sha256(blob).hexdigest()
    report: dict[str, Any] = {"version": 1, "image": {"bytes": len(blob), "sha256": digest}}
    checks.append(Check("image_size_8mib", len(blob) == FLASH_SIZE, f"{len(blob)} bytes"))
    if sums_text is not None:
        recorded = _sums_entry(sums_text, image_name)
        report["image"]["sha256_matches_sums"] = recorded == digest
        detail = "no entry for this file" if recorded is None else ""
        checks.append(Check("image_sha256_matches_sums", recorded == digest, detail))

    try:
        bootloader = parse_esp_image(blob[:TABLE_OFFSET], expect_app_description=False)
        report["bootloader"] = _image_summary(bootloader)
        checks.append(Check("bootloader_valid", bootloader.valid))
        checks.append(Check("bootloader_chip_esp32s3", bootloader.chip_id == ESP32S3_CHIP_ID))
    except AppImageError as error:
        report["bootloader"] = {"error": str(error)}
        checks.append(Check("bootloader_valid", False, str(error)))

    try:
        table = flash_table(blob)
    except PartitionTableError as error:
        report["partition_table"] = {"error": str(error)}
        checks.append(Check("partition_table_readable", False, str(error)))
        return _finish(report, checks)

    report["partition_table"] = {
        "md5_valid": table.md5_valid,
        "problems": table.problems,
        "partitions": [
            {
                "label": p.label,
                "type": p.type_name,
                "subtype": p.subtype_name,
                "offset": f"0x{p.offset:x}",
                "size": f"0x{p.size:x}",
            }
            for p in table.partitions
        ],
    }
    checks.append(Check("partition_table_valid", table.valid, "; ".join(table.problems)))

    _verify_apps(blob, table, report, checks)
    _verify_data(blob, table, report, checks, expected_prefix, guest)
    spiffs = _spiffs_partitions(table)
    if resident is None and len(spiffs) > 1:
        # Which of them holds MeshCore's identity is not established; never assume the first.
        labels = ", ".join(p.label for p in spiffs)
        detail = f"{len(spiffs)} SPIFFS partitions ({labels}) and no --resident"
        checks.append(Check("identity_partition_unambiguous", False, detail))
    if resident is not None:
        _verify_resident(table, report, checks, resident, resident_size)
        registry = _launcher_registry(blob, table)
        _verify_registry(registry, report, checks, resident)
        if guest is not None:
            _verify_guest(
                blob,
                table,
                report,
                checks,
                guest,
                resident,
                GuestExpectations(guest_size, guest_filesystem, guest_sha256),
            )
        if deleting is not None:
            _verify_deleting(
                table, registry, report, checks, deleting, resident, deleting_spiffs_link
            )
        if deleted is not None:
            _verify_deleted(table, registry, report, checks, deleted)
    if identity_source is not None:
        _verify_identity_source(blob, table, report, checks, resident, identity_source)
    return _finish(report, checks)


# The leaf of MeshCore's identity path (/identity/_main.id). SPIFFS stores the whole path as
# one object name; LittleFS stores "identity" and "_main.id" as two entries, one per directory
# level (littlefs SPEC.md, LFS_TYPE_NAME). The leaf occurs in both, so one search covers both.
_IDENTITY_LEAF = meshcore.IDENTITY.rsplit("/", 1)[1].encode()


def verify_baseline(blob: bytes, *, image_name: str, sums_text: str) -> dict[str, Any]:
    """Verify a flash image that holds no MeshCore identity: a development unit's factory or
    as-found read (#9). Selected explicitly (``image verify --baseline``), never by ``verify``.

    It makes the integrity checks ``verify`` makes, with the same helpers and names: size,
    the SHA256SUMS entry (required: with no identity to check, the recorded digest is the
    only anchor for the bytes), bootloader, partition table and boot app. ``verify`` itself
    is not changed. Then ``meshcore_identity_absent`` requires that no data-type partition
    holds the name of MeshCore's identity file, so a MeshCore image keeping its identity on
    SPIFFS or LittleFS can't pass as a baseline. The test is the leaf name's bytes
    (``_main.id``), not a parse: SPIFFS keeps a file's whole path in its object header page
    (spiffs.py), LittleFS each directory level's name in its own name tag. So it finds a live
    identity, one in a damaged volume, and a deleted one while its name is still on flash
    (until SPIFFS's garbage collection erases its header page, or LittleFS compacts its
    metadata block). Not searched: app partitions (an app's code can hold the name as a
    literal), unpartitioned flash, names a filesystem encodes otherwise (FAT), and key bytes
    left without their name. ``identity_search`` in the report says what was searched.
    SPIFFS-subtype partitions are also classified and reported, not judged: what a factory
    firmware keeps there is not ours to assert. The report says ``"mode": "baseline"`` and
    has no ``meshcore`` section.
    """
    checks: list[Check] = []
    digest = hashlib.sha256(blob).hexdigest()
    recorded = _sums_entry(sums_text, image_name)
    report: dict[str, Any] = {
        "version": 1,
        "mode": "baseline",
        "image": {"bytes": len(blob), "sha256": digest, "sha256_matches_sums": recorded == digest},
    }
    checks.append(Check("image_size_8mib", len(blob) == FLASH_SIZE, f"{len(blob)} bytes"))
    detail = "no entry for this file" if recorded is None else ""
    checks.append(Check("image_sha256_matches_sums", recorded == digest, detail))

    try:
        bootloader = parse_esp_image(blob[:TABLE_OFFSET], expect_app_description=False)
        report["bootloader"] = _image_summary(bootloader)
        checks.append(Check("bootloader_valid", bootloader.valid))
        checks.append(Check("bootloader_chip_esp32s3", bootloader.chip_id == ESP32S3_CHIP_ID))
    except AppImageError as error:
        report["bootloader"] = {"error": str(error)}
        checks.append(Check("bootloader_valid", False, str(error)))

    try:
        table = flash_table(blob)
    except PartitionTableError as error:
        report["partition_table"] = {"error": str(error)}
        checks.append(Check("partition_table_readable", False, str(error)))
        return _finish(report, checks)

    report["partition_table"] = {
        "md5_valid": table.md5_valid,
        "problems": table.problems,
        "partitions": [
            {
                "label": p.label,
                "type": p.type_name,
                "subtype": p.subtype_name,
                "offset": f"0x{p.offset:x}",
                "size": f"0x{p.size:x}",
            }
            for p in table.partitions
        ],
    }
    checks.append(Check("partition_table_valid", table.valid, "; ".join(table.problems)))
    _verify_apps(blob, table, report, checks)

    entries: list[dict[str, Any]] = []
    for partition in _spiffs_partitions(table):
        region = _slice(blob, partition)
        entries.append(
            {
                "label": partition.label,
                "filesystem": _classify_guest(region),
                "meshcore_identity": _IDENTITY_LEAF in region,
            }
        )
    report["data_partitions"] = entries
    searched = [p for p in table.partitions if p.type == 0x01]
    found = [p.label for p in searched if _IDENTITY_LEAF in _slice(blob, p)]
    leaf = _IDENTITY_LEAF.decode()
    report["identity_search"] = {
        "name": leaf,
        "partitions": [p.label for p in searched],
        "found_in": found,
    }
    if found:
        detail = (
            f"MeshCore's identity file name {leaf} is in {', '.join(found)}: "
            "verify this image without --baseline"
        )
    else:
        detail = (
            f"no {leaf} name in the data partitions "
            f"({', '.join(p.label for p in searched) or 'none'}); "
            "app partitions and unpartitioned flash are not searched"
        )
    checks.append(Check("meshcore_identity_absent", not found, detail))
    return _finish(report, checks)


def _verify_apps(
    blob: bytes, table: PartitionTable, report: dict[str, Any], checks: list[Check]
) -> None:
    selection = _boot_selection(blob, table)
    boot = selection.partition
    apps: list[dict[str, Any]] = []
    for partition in table.app_partitions():
        entry: dict[str, Any] = {"partition": partition.label}
        try:
            entry |= _image_summary(parse_esp_image(_slice(blob, partition)))
        except AppImageError as error:
            entry["error"] = str(error)
        apps.append(entry)
        if partition == boot:
            report["boot_app"] = entry | {"otadata_sequence": selection.sequence}
    report["apps"] = apps
    # Reported for inspection either way; an open selection fails, since the app it would
    # have to check is not known (as with owner decision A4's ambiguous guest).
    report["boot_selection"] = selection.report()
    if boot is None:
        detail = selection.detail
        if selection.status == "ambiguous":
            detail = f"which app boots is ambiguous: {detail}"
        checks.append(Check("boot_app_valid", False, detail))
        return
    entry = report["boot_app"]
    valid = "error" not in entry and entry["checksum_valid"] and entry["sha256_valid"] is not False
    checks.append(Check("boot_app_valid", bool(valid), entry.get("error", "")))
    if "error" not in entry:
        # The bootloader refuses an app built for another chip (ESP-IDF v4.4.7
        # esp_image_format.c verify_image_header, bootloader_common_check_chip_validity) and
        # falls back to another slot, which cardlab doesn't model (R60.1).
        chip = entry["chip_id"]
        detail = (
            "" if chip == ESP32S3_CHIP_ID else f"chip id {chip}, not ESP32-S3 ({ESP32S3_CHIP_ID})"
        )
        checks.append(Check("boot_app_chip_esp32s3", chip == ESP32S3_CHIP_ID, detail))


def _verify_data(
    blob: bytes,
    table: PartitionTable,
    report: dict[str, Any],
    checks: list[Check],
    expected_prefix: str | None,
    guest: str | None = None,
) -> None:
    report["data_partitions"] = []
    report["meshcore"] = None
    for partition in _spiffs_partitions(table):
        entry: dict[str, Any] = {"label": partition.label, "filesystem": "spiffs"}
        report["data_partitions"].append(entry)
        region = _slice(blob, partition)
        if partition.label == guest:
            # Before its first storage operation a guest's partition may hold anything
            # (Launcher never erases a new data partition), so it is classified, not checked.
            entry["filesystem"] = _classify_guest(region)
            continue
        try:
            volume = read_spiffs(region)
        except SpiffsError as error:
            other = _other_filesystem(region)
            if other is not None:
                # Under Launcher a guest's LittleFS (or a not-yet-formatted partition) shares
                # the SPIFFS subtype. Not ours to parse; MeshCore's own data is checked below.
                entry["filesystem"] = other
                continue
            entry["error"] = str(error)
            checks.append(Check(f"data_partition_{partition.label}_readable", False, str(error)))
            continue
        damaged = sum(1 for f in volume.files if f.problems)
        entry |= {
            "magic_valid": volume.magic_valid,
            "formatted_size": f"0x{volume.formatted_size:x}",
            "files": len(volume.files),
            "files_with_problems": damaged,
            "problems": volume.problems,
            "warnings": volume.warnings,
        }
        checks.append(Check(f"data_partition_{partition.label}_magic", volume.magic_valid))
        consistent = not volume.problems and damaged == 0
        detail = (
            "" if consistent else f"{len(volume.problems)} volume problems, {damaged} damaged files"
        )
        checks.append(Check(f"data_partition_{partition.label}_consistent", consistent, detail))
        if report["meshcore"] is None and meshcore.looks_like_meshcore(volume):
            summary = meshcore.summarize(volume, expected_prefix=expected_prefix)
            summary["partition"] = partition.label
            report["meshcore"] = summary
            checks.extend(_meshcore_checks(summary, expected_prefix))
            copies = _identity_copies(volume)
            if copies > 1:
                # Which same-named file the firmware opens depends on its lookup order.
                detail = f"{copies} identity files in {partition.label}"
                checks.append(Check("identity_file_unique", False, detail))
    if report["meshcore"] is None:
        checks.append(Check("meshcore_identity_present", False, "no MeshCore identity found"))


def _verify_resident(
    table: PartitionTable,
    report: dict[str, Any],
    checks: list[Check],
    label: str,
    expected_size: int | None,
) -> None:
    """Check MeshCore's own data partition under Launcher (the migration's "resident").

    zbruceli MeshCore mounts with a NULL label, which ESP-IDF resolves to the first
    SPIFFS-subtype entry in table order; Launcher keeps its table sorted by offset. Requiring
    both keeps a later re-sort from changing what MeshCore mounts.
    """
    spiffs = _spiffs_partitions(table)
    # A label that names more than one partition selects none, even where Launcher allows the
    # duplicate (an OTA app sharing it): see PartitionTable.labelled.
    matches = table.labelled(label)
    present = len(matches) == 1 and (matches[0].type, matches[0].subtype) == (0x01, _SUBTYPE_SPIFFS)
    detail = "" if present else f"{len(matches)} partitions are labelled {label}"
    if len(matches) == 1 and not present:
        detail = f"{label} is {matches[0].type_name}/{matches[0].subtype_name}, not data/spiffs"
    checks.append(Check("resident_partition_present", present, detail))
    report["resident"] = None
    if present:
        part = matches[0]
        first = spiffs[0] is part
        lowest = part.offset == min(p.offset for p in spiffs)
        report["resident"] = {
            "label": part.label,
            "offset": f"0x{part.offset:x}",
            "size": f"0x{part.size:x}",
            "first_in_table_order": first,
            "lowest_offset": lowest,
        }
        detail = "" if first else f"{spiffs[0].label} comes first in table order"
        checks.append(Check("resident_first_spiffs_in_table_order", first, detail))
        lowest_label = min(spiffs, key=lambda p: p.offset).label
        detail = "" if lowest else f"{lowest_label} has a lower offset"
        checks.append(Check("resident_lowest_spiffs_offset", lowest, detail))
        if expected_size is not None:
            sized = part.size == expected_size
            checks.append(Check("resident_size", sized, f"0x{part.size:x}"))
    found = report["meshcore"]["partition"] if report["meshcore"] else None
    detail = "" if found == label else f"identity found in {found or 'no partition'}"
    checks.append(Check("meshcore_identity_in_resident", found == label, detail))


def _classify_guest(region: bytes) -> str:
    """What a guest partition's bytes are recognisable as, by signature only.

    Returns erased, littlefs, spiffs, unformatted (no recognisable filesystem) or ambiguous
    (both signatures). This is recognition, not a statement that the filesystem is intact or
    would mount. Launcher never erases a new data partition, so a guest's LittleFS is formatted
    over whatever was there, such as residual block headers from an older SPIFFS volume that
    SPIFFS's reader still parses. Such residue (magic not valid for this partition) never
    masks a LittleFS superblock. A volume whose SPIFFS magic is valid *and* which has a
    LittleFS superblock is ambiguous, and so matches no expected filesystem (fails closed).
    """
    if region.count(0xFF) == len(region):
        return "erased"
    littlefs = _has_littlefs_superblock(region)
    try:
        spiffs = read_spiffs(region).magic_valid
    except SpiffsError:
        spiffs = False
    if littlefs and spiffs:
        return "ambiguous"
    if littlefs:
        return "littlefs"
    return "spiffs" if spiffs else "unformatted"


def _launcher_registry(blob: bytes, table: PartitionTable) -> nvs.Registry | None:
    """Launcher's app registry, read allow-listed and strictly from the nvs partition."""
    parts = [p for p in table.partitions if (p.type, p.subtype, p.label) == (0x01, 0x02, "nvs")]
    return nvs.launcher_registry(_slice(blob, parts[0])) if len(parts) == 1 else None


def _registry_unknown(registry: nvs.Registry | None) -> str:
    """Why the registry can't be relied on, or "" when it can."""
    if registry is None:
        return "no single nvs partition"
    return "registry not established" if registry.problems else ""


def _verify_registry(
    registry: nvs.Registry | None,
    report: dict[str, Any],
    checks: list[Check],
    resident: str,
) -> None:
    """No app may link the resident: deleting that app would then erase MeshCore's data.

    An unreadable, damaged or ambiguous registry fails rather than counting as "no links".
    """
    report["launcher_registry"] = None
    if registry is not None:
        report["launcher_registry"] = {
            "established": registry.established,
            "problems": list(registry.problems),
            "apps": registry.apps,
        }
    unknown = _registry_unknown(registry)
    checks.append(Check("launcher_registry_established", not unknown, unknown))
    if unknown or registry is None:
        checks.append(Check("resident_not_linked_to_an_app", False, unknown))
        return
    linked = sorted(
        app
        for app, link in registry.apps.items()
        if link["spiffs"] == resident or resident in link["fat"]  # type: ignore[operator]
    )
    detail = f"linked to {', '.join(linked)}" if linked else ""
    checks.append(Check("resident_not_linked_to_an_app", not linked, detail))


@dataclass(frozen=True)
class GuestExpectations:
    size: int | None = None
    # erased, littlefs, spiffs or unformatted; "ambiguous" is what a read may *hold*, and as a
    # requirement it matches nothing (owner decision A4).
    filesystem: str | None = None
    sha256: str | None = None  # the guest's bytes when a later read must find them unchanged


def _verify_guest(
    blob: bytes,
    table: PartitionTable,
    report: dict[str, Any],
    checks: list[Check],
    label: str,
    resident: str,
    expected: GuestExpectations,
) -> None:
    """The guest's own data partition: its place in the layout and, when asked, its contents.

    Its layout is checked after the guest's install and before it is used. After a guest has
    saved something, ``filesystem`` and ``sha256`` make the guest's persistence mechanical: a
    later read must find the same bytes, not merely a recognisable filesystem.
    """
    flash_size = len(blob)
    expected_size = expected.size
    matches = [p for p in table.partitions if p.label == label]
    present = len(matches) == 1
    detail = "" if present else f"{len(matches)} partitions are labelled {label}"
    checks.append(Check("guest_partition_present", present, detail))
    report["guest"] = None
    if not present:
        return
    part = matches[0]
    residents = [p for p in table.partitions if p.label == resident]
    overlapping = [
        p.label
        for p in table.partitions
        if p is not part and p.offset < part.end and part.offset < p.end
    ]
    inside = part.offset >= TABLE_OFFSET + 0x1000 and part.end <= flash_size
    region = _slice(blob, part) if inside else b""
    report["guest"] = {
        "label": part.label,
        "subtype": part.subtype_name,
        "offset": f"0x{part.offset:x}",
        "size": f"0x{part.size:x}",
        "filesystem": _classify_guest(region) if inside else None,
        "sha256": hashlib.sha256(region).hexdigest() if inside else None,
    }
    is_spiffs = (part.type, part.subtype) == (0x01, _SUBTYPE_SPIFFS)
    checks.append(Check("guest_subtype_spiffs", is_spiffs, f"{part.type_name}/{part.subtype_name}"))
    if expected_size is not None:
        checks.append(Check("guest_size", part.size == expected_size, f"0x{part.size:x}"))
    above = len(residents) == 1 and part.offset > residents[0].offset
    checks.append(Check("guest_above_resident", above, "" if above else "not above the resident"))
    detail = ", ".join(overlapping) if overlapping else ("" if inside else "outside the flash")
    checks.append(Check("guest_no_overlap", inside and not overlapping, detail))
    found = report["guest"]["filesystem"]
    if expected.filesystem is not None:
        matches = found == expected.filesystem and found != "ambiguous"
        checks.append(Check("guest_filesystem", matches, "" if matches else f"found {found}"))
    if expected.sha256 is not None:
        same = report["guest"]["sha256"] == expected.sha256
        detail = "" if same else "the guest's bytes changed since the recorded read"
        checks.append(Check("guest_unchanged", same, detail))


_IDENTITY_FILE_SIZE = 96  # public key, then the expanded private key (meshcore.py)


@dataclass
class _IdentityFile:
    """Where an image's identity file is and whether it was established: never its bytes.

    ``data`` stays in memory for the comparison only; it is excluded from the repr, and
    nothing but the fields named in ``report`` leaves this module.
    """

    partition: str | None = None
    present: bool | None = None
    size: int | None = None
    data: bytes | None = field(default=None, repr=False)
    problem: str = ""

    def report(self, prefix: str = "") -> dict[str, Any]:
        return {
            f"{prefix}partition": self.partition,
            f"{prefix}present": self.present,
            f"{prefix}size": self.size,
        }


def _identity_file(
    blob: bytes, table: PartitionTable, label: str | None, *, side: str, label_flag: str
) -> _IdentityFile:
    """The one identity file in the one SPIFFS partition ``label`` (or the only one).

    ``side`` names the image in problems ("image", "source"). Every step must be
    established: exactly one candidate partition, a readable and intact SPIFFS volume,
    exactly one undamaged identity file of exactly 96 bytes. Otherwise ``problem`` says
    which step failed, naming only labels, counts and sizes.
    """
    found = _IdentityFile()
    candidates = [p for p in _spiffs_partitions(table) if label is None or p.label == label]
    if len(candidates) != 1:
        found.problem = (
            f"{len(candidates)} SPIFFS partitions in the {side} and no {label_flag}"
            if label is None
            else f"{len(candidates)} SPIFFS partitions labelled {label} in the {side}"
        )
        return found
    part = candidates[0]
    sharing = len(table.labelled(part.label)) if label is not None else 1
    if sharing > 1:  # a label that names more than one partition selects none
        found.problem = f"{sharing} partitions labelled {label} in the {side}"
        return found
    found.partition = part.label
    where = part.label if side == "image" else f"the {side}'s {part.label}"
    try:
        volume = read_spiffs(_slice(blob, part))
    except SpiffsError:
        found.problem = f"{where} is not a readable SPIFFS volume"
        return found
    if not volume.magic_valid or volume.problems:
        # The firmware would reformat (or might misread) such a volume: not established.
        found.problem = f"{where} is not an intact SPIFFS volume"
        return found
    if volume.warnings:
        # One block with a wrong magic: SPIFFS 0.3.7 erases it at mount
        # (spiffs_nucleus.c, spiffs_obj_lu_scan), with whatever it held.
        found.problem = f"{where} has a block that SPIFFS would erase at mount"
        return found
    files: list[SpiffsFile] = [f for f in volume.files if f.name == meshcore.IDENTITY]
    found.present = bool(files)
    if len(files) != 1:
        found.problem = (
            f"{len(files)} identity files in {where}" if files else f"no identity file in {where}"
        )
        return found
    found.size = files[0].size
    if files[0].problems:
        found.problem = f"the identity file in {where} is damaged"
        return found
    if files[0].size != _IDENTITY_FILE_SIZE or len(files[0].data) != _IDENTITY_FILE_SIZE:
        found.problem = (
            f"the identity file in {where} is {files[0].size} bytes, not {_IDENTITY_FILE_SIZE}"
        )
        return found
    found.data = files[0].data
    return found


def _source_table(blob: bytes) -> tuple[PartitionTable | None, str]:
    try:
        table = flash_table(blob)
    except PartitionTableError:
        return None, "the source's partition table is unreadable"
    if not table.valid:
        return None, "the source's partition table is invalid"
    return table, ""


def _verify_identity_source(
    blob: bytes,
    table: PartitionTable,
    report: dict[str, Any],
    checks: list[Check],
    resident: str | None,
    source: IdentitySource,
) -> None:
    """The complete identity file equals the authoritative source's, byte for byte (#49).

    In this image it is read from the resident when one is given, else from the only SPIFFS
    partition; in the source, from ``source.partition``, else from its only SPIFFS
    partition. Read-only. Only labels, sizes, presence and the verdict are reported: never
    the bytes, a digest or any other value derived from them. Anything that can't be
    established fails, and ``equal`` is then None.
    """
    mine = _identity_file(blob, table, resident, side="image", label_flag="--resident")
    source_table, problem = _source_table(source.blob)
    theirs = _IdentityFile(problem=problem)
    if source_table is not None:
        theirs = _identity_file(
            source.blob,
            source_table,
            source.partition,
            side="source",
            label_flag="--identity-source-partition",
        )
    equal = None
    if mine.data is not None and theirs.data is not None:
        equal = mine.data == theirs.data
    report["identity_source"] = mine.report() | theirs.report("source_") | {"equal": equal}
    problem = mine.problem or theirs.problem or ("" if equal else "the identity files differ")
    checks.append(Check("identity_matches_source", equal is True, problem))


def _alignment(partition: Partition) -> int:
    # M5Launcher 3.0.0 launcherPartitionAlignment (src/partition_table_model.cpp:354-362).
    data_fs = partition.type == 0x01 and partition.subtype in (0x81, 0x82, 0x83)
    return 0x10000 if partition.type == 0x00 or data_fs else 0x1000


def _compacted_offsets(partitions: list[Partition], flash_size: int) -> dict[int, int] | None:
    """Replay launcherPartitionCompact (src/partition_table_model.cpp:364-387 @ 4b06de6).

    Maps each partition's current offset to its offset after compaction, or None when
    Launcher would refuse because the result no longer fits.
    """
    moved: dict[int, int] = {}
    cursor = TABLE_OFFSET + 0x1000
    for part in sorted(partitions, key=lambda p: p.offset):
        align = _alignment(part)
        cursor = (cursor + align - 1) // align * align
        if cursor + part.size > flash_size:
            return None
        moved[part.offset] = cursor
        cursor += part.size
    return moved


def _verify_deleting(
    table: PartitionTable,
    registry: nvs.Registry | None,
    report: dict[str, Any],
    checks: list[Check],
    app: str,
    resident: str,
    expected_spiffs_link: str | None,
) -> None:
    """Would Launcher's Delete of this app leave the resident untouched and in place?

    launcherDeleteAppByLabel (src/app_registry.cpp:410-500 @ 4b06de6) erases the app, its
    f_ partitions and its s_ partition unless that one is labelled spiffs, then compacts.
    Its links come from the registry, so the registry must be established and must hold
    exactly the association the procedure expects: the app registered, its s_ link equal to
    ``expected_spiffs_link`` (None: no link) and no FAT links. Absent or unreadable registry
    entries are never taken to mean "nothing else is erased".
    """
    # Launcher deletes the first OTA app with this label, but a label naming more than one
    # partition is not one the procedure can mean (PartitionTable.labelled).
    labelled = table.labelled(app)
    apps = [p for p in labelled if p.type == 0x00 and 0x10 <= p.subtype <= 0x1F]
    residents = table.labelled(resident)
    present = len(labelled) == 1 and len(apps) == 1
    detail = "" if present else f"no OTA app {app}"
    if len(labelled) > 1:
        detail = f"{len(labelled)} partitions are labelled {app}"
    checks.append(Check("deleting_app_present", present, detail))
    report["deleting"] = None
    unknown = _registry_unknown(registry)
    record = None if unknown or registry is None else registry.apps.get(app)
    registered = record is not None and record["registered"] is True
    detail = unknown or ("" if registered else f"{app} is not in the registry")
    checks.append(Check("deleting_app_registered", registered, detail))
    expected: dict[str, object] = {
        "registered": True,
        "spiffs": expected_spiffs_link,
        "fat": [],
    }
    as_expected = record == expected
    detail = unknown or ("" if as_expected else "the registry links differ from the expected")
    checks.append(Check("deleting_registry_as_expected", as_expected, detail))
    if not present or len(residents) != 1 or record is None:
        return
    fat = record["fat"]
    assert isinstance(fat, list)
    erases = [app, *fat]
    if record["spiffs"] not in (None, "spiffs"):
        erases.append(record["spiffs"])
    spares = resident not in erases
    detail = "" if spares else "the resident would be erased"
    checks.append(Check("deleting_app_spares_resident", spares, detail))
    remaining = [p for p in table.partitions if p.label not in erases]
    after = _compacted_offsets(remaining, FLASH_SIZE)
    in_place = after is not None and after.get(residents[0].offset) == residents[0].offset
    detail = "" if in_place else "compaction would move the resident or fail"
    checks.append(Check("deleting_app_keeps_resident_in_place", in_place, detail))
    report["deleting"] = {"app": app, "erases": erases, "resident_moves": not in_place}


def _verify_deleted(
    table: PartitionTable,
    registry: nvs.Registry | None,
    report: dict[str, Any],
    checks: list[Check],
    app: str,
) -> None:
    """After a Launcher Delete: the app's partition and all its registry keys are gone."""
    in_table = [p.label for p in table.partitions if p.label == app]
    checks.append(Check("deleted_app_not_in_table", not in_table))
    unknown = _registry_unknown(registry)
    in_registry = None if unknown or registry is None else app in registry.apps
    detail = unknown or ("" if in_registry is False else f"{app} is still in the registry")
    checks.append(Check("deleted_app_not_in_registry", in_registry is False, detail))
    report["deleted"] = {"app": app, "in_table": bool(in_table), "in_registry": in_registry}


_LITTLEFS_MAGIC = b"littlefs"


def _has_littlefs_superblock(region: bytes) -> bool:
    """A LittleFS v2 superblock signature: recognition only, not integrity or mountability.

    LittleFS keeps its superblock in its metadata pair, blocks 0 and 1. Each starts with a
    revision count (4 bytes) and a tag (4 bytes), then the magic "littlefs" (littlefs/lfs.c,
    lfs_dir_commit of the superblock). Nothing else is parsed.
    """
    return any(region[b + 8 : b + 16] == _LITTLEFS_MAGIC for b in (0, 4096))


def _other_filesystem(region: bytes) -> str | None:
    """Recognise data that is legitimately not SPIFFS in a SPIFFS-subtype partition."""
    if region.count(0xFF) == len(region):
        return "erased"
    if _has_littlefs_superblock(region):
        return "littlefs"
    return None


def _meshcore_checks(summary: dict[str, Any], expected_prefix: str | None) -> list[Check]:
    identity = summary["identity"]
    size_valid = bool(identity.get("size_valid"))
    size_detail = ""
    if identity["present"] and not size_valid:
        size = identity.get("size")
        damaged = size == _IDENTITY_FILE_SIZE  # the size is right, so a page is not
        size_detail = "the identity file is damaged" if damaged else f"{size} bytes, not 96"
    checks = [
        Check("meshcore_identity_present", identity["present"]),
        Check("identity_size_valid", size_valid, size_detail),
        Check("identity_keypair_consistent", identity.get("keypair_consistent") is True),
    ]
    if expected_prefix is not None:
        matches = identity.get("matches_expected_prefix") is True
        checks.append(Check("identity_matches_expected_prefix", matches))
    for name in ("contacts", "channels"):
        if summary[name]["present"]:
            checks.append(Check(f"{name}_size_valid", bool(summary[name]["size_valid"])))
    return checks


def _finish(report: dict[str, Any], checks: list[Check]) -> dict[str, Any]:
    report["checks"] = [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks]
    report["passed"] = all(c.passed for c in checks)
    return report


def _volumes(blob: bytes, table: PartitionTable) -> dict[str, SpiffsVolume | None]:
    """Every SPIFFS partition by label; None when it cannot be read at all."""
    volumes: dict[str, SpiffsVolume | None] = {}
    for partition in _spiffs_partitions(table):
        try:
            volumes[partition.label] = read_spiffs(_slice(blob, partition))
        except SpiffsError:
            volumes[partition.label] = None
    return volumes


def _boot_partition(blob: bytes, table: PartitionTable | None) -> Partition | None:
    """The app partition that boots, or None when it is not established."""
    return _boot_selection(blob, table).partition if table is not None else None


def _second_table(blob: bytes) -> PartitionTable | None:
    try:
        return parse_partition_table(blob[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH])
    except PartitionTableError:
        return None


@dataclass(frozen=True)
class CompareContext:
    """The Launcher layout both reads must have: ``verify``'s ``--resident``/``--guest`` checks.

    Without it, ``compare`` treats the reads as standalone MeshCore images.
    """

    resident: str
    resident_size: int | None = None
    guest: str | None = None
    guest_size: int | None = None
    guest_filesystem: str | None = None

    def verify_options(self) -> dict[str, Any]:
        return {
            "resident": self.resident,
            "resident_size": self.resident_size,
            "guest": self.guest,
            "guest_size": self.guest_size,
            "guest_filesystem": self.guest_filesystem,
        }

    def summary(self) -> dict[str, Any]:
        def size(value: int | None) -> str | None:
            return None if value is None else f"0x{value:x}"

        return self.verify_options() | {
            "resident_size": size(self.resident_size),
            "guest_size": size(self.guest_size),
        }


def _image_validity(blob: bytes, context: CompareContext | None = None) -> dict[str, Any]:
    options = context.verify_options() if context is not None else {}
    verified = verify(blob, image_name="", **options)
    failed = [c["name"] for c in verified["checks"] if not c["passed"]]
    validity: dict[str, Any] = {
        "bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "valid": not failed,
        "failed_checks": failed,
    }
    if context is not None and context.guest is not None:
        guest = verified.get("guest")
        validity["guest_filesystem"] = guest["filesystem"] if guest else None
    return validity


def _boots_expected_app(blob: bytes, table: PartitionTable | None, app: str) -> Check:
    """The second read's otadata selects exactly ``app`` (owner decision A3, #39).

    Replaces boot-slot equality when a Launcher launch between the reads is expected. ESP-IDF's
    bootloader (v4.4.7 bootloader_utility.c) boots OTA slot (seq - 1) % count of the valid
    otadata entry with the highest sequence, indexing slots by OTA subtype, and reads the
    last otadata partition in the table. Anything that leaves the choice open fails: no
    single otadata partition, OTA subtypes that aren't ota_0..ota_N, ``app`` not exactly one
    OTA app partition, no valid entry (the bootloader's fallback is not a selection), or a
    selected entry pending verification (a rollback-enabled bootloader aborts it). The
    otadata reading itself is ``_boot_selection``'s, shared with verify and compare (#57).
    """
    name = "b_boots_expected_app"
    if table is None:
        return Check(name, False, "b's partition table is unreadable")
    slots = table.ota_app_partitions()
    if [p.subtype for p in slots] != list(range(0x10, 0x10 + len(slots))):
        detail = "b's OTA app slots are not ota_0 to ota_N without gaps or duplicates"
        return Check(name, False, detail)
    matches = [p for p in table.partitions if p.label == app]
    if len(matches) != 1:
        return Check(name, False, f"{len(matches)} partitions labelled {app} in b")
    if matches[0] not in slots:
        return Check(name, False, f"{app} is not an OTA app partition in b")
    otadata = [p for p in table.partitions if (p.type, p.subtype) == (0x01, _SUBTYPE_OTADATA)]
    if len(otadata) != 1:
        return Check(name, False, f"{len(otadata)} otadata partitions in b")
    selection = _boot_selection(blob, table)
    if selection.status != "otadata" or selection.partition is None:
        # With one otadata partition and regular slots, only these remain open; anything else
        # is the bootloader's default, which is not a selection.
        detail = _EXPECT_BOOT_DETAILS.get(
            selection.reason, "b's otadata has no valid entry, so it selects no app"
        )
        return Check(name, False, detail)
    selected = selection.partition.label
    detail = "" if selected == app else f"b's otadata selects {selected}, not {app}"
    return Check(name, selected == app, detail)


_EXPECT_BOOT_DETAILS = {
    # The bootloader's read_otadata fails on it, and the device resets instead of booting.
    "otadata_too_small": "b's otadata partition is smaller than two 4 KiB sectors",
    "pending_verify": (
        "b's selected otadata entry is pending verification, which a rollback-enabled "
        "bootloader would abort"
    ),
}


def compare(
    first: bytes,
    second: bytes,
    context: CompareContext | None = None,
    *,
    expect_boot_b: str | None = None,
) -> dict[str, Any]:
    """Compare two reads of the same MeshCore device.

    Passing requires positive evidence, never the absence of a finding: both images must
    pass ``verify`` on their own (so identically broken inputs fail), and the identity must
    be present in both and identical. It is judged in exactly one partition: the context's
    resident, or else the only SPIFFS-subtype partition of both reads (#44). An identity
    comparison that could not be made, including one whose partition is ambiguous, is a
    failure, not a success.

    With a Launcher ``context``, each image is judged by ``verify`` with that resident and
    guest (so the guest is classified, never parsed as SPIFFS), the MeshCore files and
    identity are compared in the resident only, and the pass/fail conditions are also
    reported as named checks. The boot-slot condition is unchanged: a different boot slot
    still fails, but as its own check, apart from any verification failure.

    ``expect_boot_b`` (needs a context) replaces boot-slot equality with
    ``b_boots_expected_app``: the second read's otadata must select exactly that app
    partition. Every other condition stays.
    """
    if expect_boot_b is not None and context is None:
        raise ValueError("expect_boot_b needs a Launcher context")
    report: dict[str, Any] = {"version": 1}
    if context is not None:
        report["context"] = context.summary()
    report |= {
        "a": _image_validity(first, context),
        "b": _image_validity(second, context),
        "identical": first == second,
    }
    regions = [("bootloader", *_REGION_BOOTLOADER), ("partition_table", *_REGION_TABLE)]
    try:
        table = parse_partition_table(first[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH])
    except PartitionTableError as error:
        report["error"] = f"first image: {error}"
        if context is not None:  # keep the checks list, so a caller can always iterate it
            return _finish(
                report,
                [
                    Check("a_passes_verify", report["a"]["valid"], _failed_count(report["a"])),
                    Check("b_passes_verify", report["b"]["valid"], _failed_count(report["b"])),
                    Check("a_partition_table_readable", False, report["error"]),
                ],
            )
        report["passed"] = False
        return report
    regions += [(f"partition:{p.label}", p.offset, p.end) for p in table.partitions]
    report["regions"] = [
        {"name": name, "equal": first[start:end] == second[start:end]}
        for name, start, end in regions
    ]
    # Judged by address, never by name: OTA apps may share a label (PartitionTable.labelled).
    code = [_REGION_BOOTLOADER, _REGION_TABLE, *((p.offset, p.end) for p in table.app_partitions())]
    report["code_identical"] = all(first[start:end] == second[start:end] for start, end in code)
    report["same_size"] = len(first) == len(second) == FLASH_SIZE

    second_table = _second_table(second)
    boot_parts = _boot_partition(first, table), _boot_partition(second, second_table)
    boot_a, boot_b = (p.label if p is not None else None for p in boot_parts)
    # Two reads whose boot app is not established never boot "the same" app. The same app is
    # the same entry (label, subtype, offset and size), since OTA apps may share a label.
    boot_identical = boot_parts[0] is not None and boot_parts[0] == boot_parts[1]
    report["boot_slot_identical"] = boot_identical
    if context is not None:
        report["boot_slot"] = {"a": boot_a, "b": boot_b}
    if expect_boot_b is not None:
        report["boot_slot"]["expected_b"] = expect_boot_b

    files: list[dict[str, Any]] = []
    data_partitions: list[dict[str, Any]] = []
    first_volumes = _volumes(first, table)
    second_volumes = _volumes(second, second_table) if second_table is not None else {}
    for label, a_volume in sorted(first_volumes.items()):
        # The guest was classified by verify; its bytes may be LittleFS over residual SPIFFS
        # block headers, which must never be judged as SPIFFS (#37, #39).
        if a_volume is None or (context is not None and label == context.guest):
            continue
        b_volume = second_volumes.get(label)
        usable = b_volume is not None and b_volume.magic_valid
        data_partitions.append({"label": label, "usable_in_b": usable})
        if b_volume is None:
            continue
        if context is not None and label != context.resident:
            continue  # under Launcher only the resident holds MeshCore's files
        a = meshcore.file_digests(a_volume)
        b = meshcore.file_digests(b_volume)
        files += [
            {"name": n, "equal": a.get(n) == b.get(n), "in_a": n in a, "in_b": n in b}
            for n in sorted(a.keys() | b.keys())
        ]
    identity_identical = _identity_identical(
        first_volumes,
        second_volumes,
        _identity_label([table, second_table], context.resident if context else None),
    )
    report["data_partitions"] = data_partitions
    report["meshcore_files"] = files
    report["identity_identical"] = identity_identical
    unusable = [d["label"] for d in data_partitions if not d["usable_in_b"]]
    unknown = [side for side, label in (("a", boot_a), ("b", boot_b)) if label is None]
    boot_detail = "" if boot_identical else f"a boots {boot_a}, b boots {boot_b}"
    if unknown:
        boot_detail = f"which app boots is not established in {' and '.join(unknown)}"
    boot_check = Check("boot_slot_identical", boot_identical, boot_detail)
    if expect_boot_b is not None:
        boot_check = _boots_expected_app(second, second_table, expect_boot_b)
    conditions = [
        Check("a_passes_verify", report["a"]["valid"], _failed_count(report["a"])),
        Check("b_passes_verify", report["b"]["valid"], _failed_count(report["b"])),
        Check("code_identical", report["code_identical"]),
        Check("same_size", report["same_size"]),
        boot_check,
        Check("data_partitions_usable_in_b", not unusable, ", ".join(unusable)),
    ]
    if context is not None and context.guest is not None:
        conditions.append(_guest_filesystem_kept(report["a"], report["b"]))
    conditions.append(
        # Unreachable as None once both images verify (verify requires an identity); kept so
        # an unknown comparison can never count as success if that ever changes.
        Check("identity_identical", identity_identical is True, _identity_detail(report))
    )
    if context is not None:
        return _finish(report, conditions)
    report["passed"] = all(c.passed for c in conditions)  # standalone: no checks list, as before
    return report


def _identity_identical(
    first: dict[str, SpiffsVolume | None], second: dict[str, SpiffsVolume | None], label: str | None
) -> bool | None:
    """Whether the identity file in partition ``label`` is the same in both reads.

    Judged in that one partition only, never accumulated or overwritten across partitions.
    None (a failure) when no single partition was established, either volume is unreadable,
    or either identity file is damaged, such as one the next mount erases (#57): equal bytes
    the firmware won't read back are not an established identity.
    """
    a_volume = first.get(label) if label is not None else None
    b_volume = second.get(label) if label is not None else None
    if a_volume is None or b_volume is None:
        return None
    if _identity_copies(a_volume) > 1 or _identity_copies(b_volume) > 1:
        return None  # which copy counts is not established
    if any(
        f.problems for v in (a_volume, b_volume) for f in v.files if f.name == meshcore.IDENTITY
    ):
        return None
    a, b = meshcore.file_digests(a_volume), meshcore.file_digests(b_volume)
    if meshcore.IDENTITY not in a and meshcore.IDENTITY not in b:
        return None
    return a.get(meshcore.IDENTITY) == b.get(meshcore.IDENTITY)


# Guest contents that hold (or may hold) the guest's data. Once a read finds one of these,
# the next read must find the same: a wipe or a reformat between reads is not a guest's
# normal use. Erased or unformatted contents may become a filesystem (the guest's first save).
_GUEST_DATA_FILESYSTEMS = ("littlefs", "spiffs", "ambiguous")


def _guest_filesystem_kept(a: dict[str, Any], b: dict[str, Any]) -> Check:
    before, after = a.get("guest_filesystem"), b.get("guest_filesystem")
    kept = before not in _GUEST_DATA_FILESYSTEMS or after == before
    detail = "" if kept else f"a holds {before}, b holds {after}"
    return Check("guest_filesystem_kept", kept, detail)


def _failed_count(validity: dict[str, Any]) -> str:
    count = len(validity["failed_checks"])
    return f"{count} failed checks" if count else ""


def _identity_detail(report: dict[str, Any]) -> str:
    identical = report["identity_identical"]
    if identical is None:
        return "could not be compared"
    return "" if identical else "the identity file differs"
