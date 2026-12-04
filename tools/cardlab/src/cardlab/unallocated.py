"""Compare the unallocated flash of two reads of one layout (R59.5): offline and allow-listed.

``image compare`` judges the bootloader, the partition table and every partition, but not
the flash outside all partitions. Nothing writes there while the layout stays the same, so
between two checkpoints of one layout it should be unchanged. The one expected change is the
one-time sanitation erase (owner decision B6), after which the free tail must stay 0xFF.
``compare_unallocated`` passes only when:

- both reads are complete 8 MiB images with valid partition tables, and the two tables are
  byte-identical (the same layout);
- every unallocated byte (outside the bootloader and table area, 0x0-0x8FFF, and outside
  every partition) outside the ``expect_erased`` ranges is unchanged from the first read;
- every unallocated byte inside them is 0xFF in the second read, whatever the first held;
- each ``expect_erased`` range covers some unallocated flash: one that covers none was
  stated for another layout.

Partition bytes inside an ``expect_erased`` range are not judged here; ``compare`` and
``verify`` do that. The report holds offsets, lengths, counts of 4 KiB sectors and whether a
range is all 0xFF in each read, never contents or digests.
"""

import itertools
from collections.abc import Callable
from typing import Any

from cardlab.partitions import (
    TABLE_MAX_LENGTH,
    TABLE_OFFSET,
    PartitionTable,
    PartitionTableError,
    parse_partition_table,
)

FLASH_SIZE = 8 * 1024 * 1024
SECTOR = 0x1000
PROTECTED_END = TABLE_OFFSET + 0x1000  # the bootloader (from 0x0) and the partition table


def unallocated_ranges(table: PartitionTable, flash_size: int) -> list[tuple[int, int]]:
    """Half-open ranges outside the bootloader and table area and outside every partition."""
    free, position = [], PROTECTED_END
    for p in sorted(table.partitions, key=lambda p: p.offset):
        if p.offset > position:
            free.append((position, p.offset))
        position = max(position, p.end)
    if position < flash_size:
        free.append((position, flash_size))
    return free


def check_expected_range(offset: int, length: int) -> str:
    """Why OFFSET+LENGTH can't be an expected erase ("" when it can): erases are whole 4 KiB
    sectors inside the flash, and never in the bootloader and partition-table area."""
    if length <= 0:
        return "the length must be positive"
    if offset % SECTOR or length % SECTOR:
        return "offset and length must be multiples of 0x1000 (erases are whole sectors)"
    if offset < PROTECTED_END:
        last = PROTECTED_END - 1
        return f"the range must not touch the bootloader and partition table (0x0-0x{last:x})"
    if offset + length > FLASH_SIZE:
        return "the range extends beyond the end of the 8 MiB flash"
    return ""


def _pieces(start: int, end: int, expected: list[tuple[int, int]]) -> list[tuple[int, int, bool]]:
    """[start, end) cut at every edge of the expected ranges: (start, end, inside), adjacent
    pieces with the same ``inside`` merged."""
    cuts = sorted({start, end, *(c for s, e in expected for c in (s, e) if start < c < end)})
    pieces: list[tuple[int, int, bool]] = []
    for low, high in itertools.pairwise(cuts):
        inside = any(s <= low and high <= e for s, e in expected)
        if pieces and pieces[-1][2] == inside:
            pieces[-1] = (pieces[-1][0], high, inside)
        else:
            pieces.append((low, high, inside))
    return pieces


def _sectors(start: int, end: int, counts: Callable[[int, int], bool]) -> int:
    """How many 4 KiB sectors of [start, end) ``counts`` holds for."""
    return sum(1 for s in range(start, end, SECTOR) if counts(s, min(s + SECTOR, end)))


def _erased(region: bytes) -> bool:
    return region.count(0xFF) == len(region)


def _table(image: bytes, side: str, checks: list[dict[str, Any]]) -> PartitionTable | None:
    try:
        table = parse_partition_table(
            image[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH], flash_size=len(image)
        )
    except PartitionTableError as error:
        checks.append(_check(f"{side}_partition_table_valid", False, str(error)))
        return None
    valid = table.md5_valid is True and not table.problems
    checks.append(_check(f"{side}_partition_table_valid", valid, "; ".join(table.problems)))
    return table if valid else None


def _check(name: str, passed: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "passed": passed, "detail": detail}


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def compare_unallocated(
    first: bytes, second: bytes, expect_erased: list[tuple[int, int]] | None = None
) -> dict[str, Any]:
    """Compare the unallocated flash of two reads; see the module docstring.

    ``expect_erased`` holds (offset, length) ranges; each must pass ``check_expected_range``.
    """
    expected_input = list(expect_erased or [])
    for offset, length in expected_input:
        problem = check_expected_range(offset, length)
        if problem:
            raise ValueError(f"expected range 0x{offset:x}+0x{length:x}: {problem}")
    expected = [(offset, offset + length) for offset, length in expected_input]
    report: dict[str, Any] = {
        "version": 1,
        "a": {"bytes": len(first)},
        "b": {"bytes": len(second)},
        "expect_erased": [],
        "unallocated": {"ranges": 0, "bytes": 0},
        "ranges": [],
    }
    same_size = len(first) == len(second) == FLASH_SIZE
    checks = [_check("same_size", same_size, f"{len(first)} and {len(second)} bytes")]
    if not same_size:
        return _finish(report, checks)
    tables = [_table(first, "a", checks), _table(second, "b", checks)]
    table_bytes = [
        image[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH] for image in (first, second)
    ]
    same_layout = None not in tables and table_bytes[0] == table_bytes[1]
    detail = "" if same_layout else "the tables differ"
    if None in tables:
        detail = "not established: a partition table is invalid"
    checks.append(_check("same_layout", same_layout, detail))
    table = tables[0]
    if not same_layout or table is None:
        return _finish(report, checks)

    free = unallocated_ranges(table, FLASH_SIZE)
    report["unallocated"] = {"ranges": len(free), "bytes": sum(e - s for s, e in free)}
    changed, not_erased = [], []
    for start, end in free:
        for low, high, inside in _pieces(start, end, expected):
            a, b = first[low:high], second[low:high]
            differing = _sectors(low, high, lambda s, e: first[s:e] != second[s:e])
            report["ranges"].append(
                {
                    "offset": f"0x{low:x}",
                    "end": f"0x{high:x}",
                    "length": f"0x{high - low:x}",
                    "expect": "erased" if inside else "unchanged",
                    "equal": a == b,
                    "differing_sectors": differing,
                    "a_erased": _erased(a),
                    "b_erased": _erased(b),
                }
            )
            span = f"0x{low:x}-0x{high:x}"
            if inside and not _erased(b):
                dirty = _sectors(low, high, lambda s, e: not _erased(second[s:e]))
                not_erased.append(f"{span}: {_plural(dirty, 'sector')} not erased")
            elif not inside and a != b:
                verb = "differs" if differing == 1 else "differ"
                changed.append(f"{span}: {_plural(differing, 'sector')} {verb}")
    checks.append(_check("unallocated_unchanged", not changed, ", ".join(changed)))
    if expected:
        uncovered = []
        for offset, length in expected_input:
            covered = sum(max(0, min(e, offset + length) - max(s, offset)) for s, e in free)
            report["expect_erased"].append(
                {"offset": f"0x{offset:x}", "length": f"0x{length:x}", "unallocated_bytes": covered}
            )
            if not covered:
                uncovered.append(f"0x{offset:x}+0x{length:x}")
        checks.append(_check("expected_ranges_erased", not not_erased, ", ".join(not_erased)))
        checks.append(
            _check("expected_ranges_cover_unallocated", not uncovered, ", ".join(uncovered))
        )
    return _finish(report, checks)


def _finish(report: dict[str, Any], checks: list[dict[str, Any]]) -> dict[str, Any]:
    report["checks"] = checks
    report["passed"] = all(c["passed"] for c in checks)
    return report
