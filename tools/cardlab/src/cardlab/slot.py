"""One application-slot write (#48): the host-side, read-only part of ``fgate``.

Everything here works on files: a verified pre-write full-flash read, a post-write read and
the firmware artifact. Nothing talks to a device.

``plan`` passes only when:

- the pre-write read is a complete 8 MiB image with a valid partition table;
- exactly one partition carries the requested label, and it is an app partition with
  exactly the requested subtype, offset and size;
- the artifact has the expected SHA-256 and is exactly one valid ESP32-S3 app image
  (checksum and appended SHA-256 valid, an app description, no trailing bytes), so a
  bootloader, a merged full-flash image or a truncated download is refused;
- the range the write really erases (esptool erases the 4 KiB sectors covering the data,
  ``erase_range``) starts at the slot, ends inside it, and touches neither the bootloader
  and partition-table area nor any other partition (``conflicts``).

``verify_write`` recomputes that plan and compares a post-write read with the pre-write
read: the slot starts with exactly the artifact, the rest of the erased range is 0xFF
(erased, and esptool pads with 0xFF), and every byte outside the range is unchanged.

This protects the flashing operation, not what the installed firmware does when it runs.
"""

import hashlib
from dataclasses import dataclass
from typing import Any

from cardlab.app_image import AppImageError, parse_esp_image
from cardlab.partitions import (
    TABLE_MAX_LENGTH,
    TABLE_OFFSET,
    Partition,
    PartitionTableError,
    parse_partition_table,
)

FLASH_SIZE = 8 * 1024 * 1024
ESP32S3_CHIP_ID = 9
SECTOR = 0x1000
_ENTRY_SIZE = 32
PROTECTED_END = TABLE_OFFSET + 0x1000  # the bootloader (from 0x0) and the partition table
PROTECTED_NAME = "bootloader and partition table"
APP_SUBTYPES = ["factory", "test", *(f"ota_{n}" for n in range(16))]


@dataclass(frozen=True)
class SlotRequest:
    """The exact target the owner states; every field must match the pre-write table."""

    label: str
    subtype: str
    offset: int
    size: int
    artifact_sha256: str


@dataclass(frozen=True)
class _Check:
    name: str
    passed: bool
    detail: str = ""


def erase_range(offset: int, length: int) -> tuple[int, int]:
    """The half-open range a write of ``length`` bytes at ``offset`` erases: whole sectors."""
    return offset, offset + -(-length // SECTOR) * SECTOR


def conflicts(start: int, end: int, target: Partition, partitions: list[Partition]) -> list[str]:
    """Every protected region that [start, end) touches: the bootloader and table area, and
    every partition other than ``target`` itself (a same-named twin counts)."""
    names = [PROTECTED_NAME] if start < PROTECTED_END and end > 0 else []
    for p in partitions:
        if p is not target and start < p.end and p.offset < end:
            names.append(p.label)
    return names


def _hex(value: int) -> str:
    return f"0x{value:x}"


def _artifact_checks(artifact: bytes, expected_sha256: str) -> tuple[list[_Check], dict[str, Any]]:
    digest = hashlib.sha256(artifact).hexdigest()
    summary: dict[str, Any] = {"bytes": len(artifact), "sha256": digest}
    checks = [_Check("artifact_sha256_matches", digest == expected_sha256.lower())]
    try:
        image = parse_esp_image(artifact)
    except AppImageError as error:
        return [*checks, _Check("artifact_is_esp_image", False, str(error))], summary
    summary["chip_id"] = image.chip_id
    if image.description is not None:
        summary["project"] = image.description.project_name
        summary["app_version"] = image.description.version
    checks += [
        _Check("artifact_is_esp_image", True),
        _Check(
            "artifact_valid",
            image.checksum_valid and image.sha256_valid is True,
            "" if image.sha256_valid is not None else "no appended SHA-256",
        ),
        _Check(
            "artifact_chip_esp32s3", image.chip_id == ESP32S3_CHIP_ID, f"chip id {image.chip_id}"
        ),
        _Check("artifact_is_app", image.description is not None),
        _Check(
            "artifact_is_one_image",
            image.length == len(artifact),
            f"image ends at {image.length} of {len(artifact)} bytes",
        ),
    ]
    return checks, summary


def plan(prewrite: bytes, artifact: bytes, request: SlotRequest) -> dict[str, Any]:
    """Check a single app-slot write before it happens; see the module docstring."""
    checks = [_Check("prewrite_size_8mib", len(prewrite) == FLASH_SIZE, f"{len(prewrite)} bytes")]
    report: dict[str, Any] = {
        "version": 1,
        "prewrite": {"bytes": len(prewrite), "sha256": hashlib.sha256(prewrite).hexdigest()},
        "target": None,
    }
    artifact_checks, report["artifact"] = _artifact_checks(artifact, request.artifact_sha256)
    checks += artifact_checks
    try:
        table = parse_partition_table(
            prewrite[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH], flash_size=len(prewrite)
        )
    except PartitionTableError as error:
        checks.append(_Check("partition_table_readable", False, str(error)))
        return _finish(report, checks)
    checks.append(
        _Check(
            "partition_table_valid",
            table.md5_valid is True and not table.problems,
            "; ".join(table.problems),
        )
    )
    # The parser stops at the MD5 entry, but ESP-IDF's bootloader reads on to the end
    # marker, so an entry hidden after the MD5 would escape every check here.
    table_end = TABLE_OFFSET + (len(table.partitions) + 1) * _ENTRY_SIZE
    rest = prewrite[table_end : TABLE_OFFSET + TABLE_MAX_LENGTH]
    checks.append(_Check("partition_table_ends_after_md5", rest == b"\xff" * len(rest)))
    matches = [p for p in table.partitions if p.label == request.label]
    checks.append(_Check("target_unique", len(matches) == 1, f"{len(matches)} with this label"))
    if len(matches) != 1:
        return _finish(report, checks)
    target = matches[0]
    report["target"] = {
        "label": target.label,
        "type": target.type_name,
        "subtype": target.subtype_name,
        "offset": _hex(target.offset),
        "size": _hex(target.size),
    }
    start, end = erase_range(target.offset, len(artifact))
    touched = conflicts(start, end, target, table.partitions)
    checks += [
        _Check("target_is_app", target.type == 0x00, target.type_name),
        _Check("target_subtype", target.subtype_name == request.subtype, target.subtype_name),
        _Check("target_offset", target.offset == request.offset, _hex(target.offset)),
        _Check("target_size", target.size == request.size, _hex(target.size)),
        _Check("artifact_fits_slot", 0 < len(artifact) <= target.size),
        _Check(
            "erase_range_inside_target",
            start % SECTOR == 0 and end <= target.end,
            f"{_hex(start)}-{_hex(end)}",
        ),
        _Check("erase_range_clear_of_protected_regions", not touched, ", ".join(touched)),
    ]
    report = _finish(report, checks)
    if report["passed"]:
        report["write"] = {
            "offset": _hex(start),
            "length": len(artifact),
            "erase_end": _hex(end),
            "erase_last": _hex(end - 1),  # inclusive, as esptool prints it
            "erase_bytes": end - start,
        }
    return report


def _first_difference(a: bytes, b: bytes, base: int) -> str:
    for index, (x, y) in enumerate(zip(a, b, strict=True)):
        if x != y:
            return f"first difference at {_hex(base + index)}"
    return ""


def verify_write(
    prewrite: bytes, postwrite: bytes, artifact: bytes, request: SlotRequest
) -> dict[str, Any]:
    """Check a post-write read against the pre-write read; see the module docstring."""
    planned = plan(prewrite, artifact, request)
    checks = [_Check(c["name"], c["passed"], c["detail"]) for c in planned["checks"]]
    checks.append(_Check("plan_passed", planned["passed"]))
    checks.append(
        _Check("postwrite_size_8mib", len(postwrite) == FLASH_SIZE, f"{len(postwrite)} bytes")
    )
    report = {key: planned[key] for key in ("version", "prewrite", "target", "artifact")}
    report["postwrite"] = {
        "bytes": len(postwrite),
        "sha256": hashlib.sha256(postwrite).hexdigest(),
    }
    if not planned["passed"] or len(postwrite) != len(prewrite):
        return _finish(report, checks)
    report["write"] = planned["write"]
    start = int(planned["write"]["offset"], 16)
    end = int(planned["write"]["erase_end"], 16)
    data_end = start + len(artifact)
    regions = [
        ("unchanged_before_range", postwrite[:start], prewrite[:start], 0),
        ("slot_holds_artifact", postwrite[start:data_end], artifact, start),
        ("erased_tail", postwrite[data_end:end], b"\xff" * (end - data_end), data_end),
        ("unchanged_after_range", postwrite[end:], prewrite[end:], end),
    ]
    for name, actual, expected, base in regions:
        checks.append(_Check(name, actual == expected, _first_difference(actual, expected, base)))
    return _finish(report, checks)


def _finish(report: dict[str, Any], checks: list[_Check]) -> dict[str, Any]:
    report["checks"] = [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks]
    report["passed"] = all(c.passed for c in checks)
    return report
