"""``image compare-unallocated``: unallocated flash between two reads of one layout (R59.5).

``image compare`` judges the bootloader, the table and every partition, but not the flash
outside all partitions. The reads here use the rehearsal's Launcher layout (synthetic
bytes), whose unallocated ranges are 0x160000-0x170000, 0x2f0000-0x350000 and the free tail
after the guest. The one expected change there is the one-time sanitation erase (owner
decision B6, 0x730000 for 0xd0000 on the Launcher layout); after it the free tail must stay
0xFF. Reports carry only offsets, lengths, counts and whether bytes are all 0xFF.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from test_cli import SPIFFS_SIZE, run
from test_compare_context import launcher_read

from cardlab.unallocated import compare_unallocated

from builders import Entry, partition_table, place

TAIL = 0x740000  # the guest ends here in these fixtures (0x7a0000 on the device)
FLASH = 0x800000
B6 = "0x730000:0xd0000"
GAPS = [(0x160000, 0x170000), (0x2F0000, 0x350000), (TAIL, FLASH)]
# What the old standalone layout left behind: bytes in the tail that are not 0xFF.
RESIDUE = bytes(range(256)) * 64  # four sectors


def read(tmp_path: Path, name: str, *, tail: bytes | None = None) -> Path:
    """A Launcher-layout read; ``tail`` is written at 0x7f0000 (the old coredump's place)."""
    path = launcher_read(tmp_path, name)
    if tail is not None:
        poke(path, 0x7F0000, tail)
    return path


def poke(path: Path, offset: int, data: bytes) -> Path:
    flash = bytearray(path.read_bytes())
    assert offset + len(data) <= len(flash)  # a fixture never grows the image
    place(flash, offset, data)
    path.write_bytes(bytes(flash))
    return path


def compare_free(
    capsys: pytest.CaptureFixture[str], a: Path, b: Path, *options: str
) -> tuple[int, dict[str, Any], str]:
    return run(capsys, "image", "compare-unallocated", str(a), str(b), *options)


def failed(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["passed"]}


def detail(report: dict[str, Any], name: str) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == name)
    return found


def spans(report: dict[str, Any]) -> list[tuple[int, int, str]]:
    return [(int(r["offset"], 16), int(r["end"], 16), r["expect"]) for r in report["ranges"]]


# --- Same layout, nothing expected to change ---


def test_two_reads_with_unchanged_unallocated_flash_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = compare_free(capsys, read(tmp_path, "a.bin"), read(tmp_path, "b.bin"))
    assert code == 0, text
    assert spans(report) == [(s, e, "unchanged") for s, e in GAPS]
    assert report["unallocated"] == {"ranges": 3, "bytes": sum(e - s for s, e in GAPS)}
    tail = report["ranges"][-1]
    assert tail == {
        "offset": "0x740000",
        "end": "0x800000",
        "length": "0xc0000",
        "expect": "unchanged",
        "equal": True,
        "differing_sectors": 0,
        "a_erased": True,
        "b_erased": True,
    }
    assert [c["name"] for c in report["checks"]] == [
        "same_size",
        "a_partition_table_valid",
        "b_partition_table_valid",
        "same_layout",
        "unallocated_unchanged",
    ]


@pytest.mark.parametrize(("offset", "label"), [(0x165000, "0x160000"), (0x7FE800, "0x740000")])
def test_a_change_in_unallocated_flash_fails_and_names_only_the_range(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], offset: int, label: str
) -> None:
    b = poke(read(tmp_path, "b.bin"), offset, b"\x5a\xa5" * 3000)  # spans two sectors
    code, report, text = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 1
    assert failed(report) == {"unallocated_unchanged"}
    assert detail(report, "unallocated_unchanged").startswith(f"{label}-")
    assert detail(report, "unallocated_unchanged").endswith(": 2 sectors differ")
    assert "5aa5" not in text.lower()
    assert "a55a" not in text.lower()


def test_a_change_inside_a_partition_is_not_judged_here(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The guest's partition and app slots are compare's and verify's to judge.
    b = poke(read(tmp_path, "b.bin"), 0x730000, b"\x00" * 64)
    b = poke(b, 0x400000, b"\x00" * 64)
    code, _, text = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 0, text


# --- The sanitation erase (B6), stated explicitly ---


def test_the_sanitation_erase_fails_unless_it_is_expected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = read(tmp_path, "pre-erase.bin", tail=RESIDUE)
    after = read(tmp_path, "post-erase.bin")
    code, report, _ = compare_free(capsys, before, after)
    assert code == 1
    assert failed(report) == {"unallocated_unchanged"}
    assert detail(report, "unallocated_unchanged") == "0x740000-0x800000: 4 sectors differ"


def test_the_expected_sanitation_erase_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = read(tmp_path, "pre-erase.bin", tail=RESIDUE)
    after = read(tmp_path, "post-erase.bin")
    code, report, text = compare_free(capsys, before, after, "--expect-erased", B6)
    assert code == 0, text
    assert spans(report) == [*((s, e, "unchanged") for s, e in GAPS[:2]), (TAIL, FLASH, "erased")]
    tail = report["ranges"][-1]
    assert (tail["equal"], tail["a_erased"], tail["b_erased"]) == (False, False, True)
    assert tail["differing_sectors"] == 4
    assert report["expect_erased"] == [
        {"offset": "0x730000", "length": "0xd0000", "unallocated_bytes": FLASH - TAIL}
    ]
    assert [c["name"] for c in report["checks"]][-3:] == [
        "unallocated_unchanged",
        "expected_ranges_erased",
        "expected_ranges_cover_unallocated",
    ]


def test_after_the_erase_the_free_tail_must_stay_erased(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    after = read(tmp_path, "post-erase.bin")
    later = read(tmp_path, "later.bin", tail=b"\x00")
    code, report, _ = compare_free(capsys, after, later, "--expect-erased", B6)
    assert code == 1
    assert failed(report) == {"expected_ranges_erased"}
    assert detail(report, "expected_ranges_erased") == "0x740000-0x800000: 1 sector not erased"
    # Without the expectation, the same change fails as a change.
    code, report, _ = compare_free(capsys, after, later)
    assert failed(report) == {"unallocated_unchanged"}


def test_an_expected_range_splits_an_unallocated_range_at_its_edges(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = read(tmp_path, "a.bin", tail=RESIDUE)
    after = read(tmp_path, "b.bin")
    code, report, text = compare_free(capsys, before, after, "--expect-erased", "0x7f0000:0x10000")
    assert code == 0, text
    assert spans(report)[-2:] == [(TAIL, 0x7F0000, "unchanged"), (0x7F0000, FLASH, "erased")]
    # Residue just below the expected range is a change.
    poke(before, 0x7EF000, b"\x00")
    code, report, _ = compare_free(capsys, before, after, "--expect-erased", "0x7f0000:0x10000")
    assert failed(report) == {"unallocated_unchanged"}
    assert detail(report, "unallocated_unchanged") == "0x740000-0x7f0000: 1 sector differs"


def test_unallocated_flash_after_an_expected_range_is_still_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The range ends inside the free tail: only its own part may be erased; the residue after
    # it must still be unchanged.
    before = read(tmp_path, "a.bin", tail=RESIDUE)
    after = read(tmp_path, "b.bin")
    code, report, _ = compare_free(capsys, before, after, "--expect-erased", "0x760000:0x20000")
    assert code == 1
    assert spans(report)[-3:] == [
        (TAIL, 0x760000, "unchanged"),
        (0x760000, 0x780000, "erased"),
        (0x780000, FLASH, "unchanged"),
    ]
    assert failed(report) == {"unallocated_unchanged"}
    assert detail(report, "unallocated_unchanged") == "0x780000-0x800000: 4 sectors differ"


def test_overlapping_expected_ranges_are_one_range(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = read(tmp_path, "a.bin", tail=RESIDUE)
    after = read(tmp_path, "b.bin")
    options = ["--expect-erased", "0x780000:0x70000", "--expect-erased", "0x7c0000:0x40000"]
    code, report, text = compare_free(capsys, before, after, *options)
    assert code == 0, text
    assert spans(report)[-2:] == [(TAIL, 0x780000, "unchanged"), (0x780000, FLASH, "erased")]


def test_an_expected_range_with_no_unallocated_flash_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Inside app0: an expectation stated for some other layout.
    a, b = read(tmp_path, "a.bin"), read(tmp_path, "b.bin")
    code, report, _ = compare_free(capsys, a, b, "--expect-erased", "0x170000:0x10000")
    assert code == 1
    assert failed(report) == {"expected_ranges_cover_unallocated"}
    assert detail(report, "expected_ranges_cover_unallocated") == "0x170000+0x10000"


# --- Only the same, valid layout is compared ---


def test_different_layouts_are_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = read(tmp_path, "b.bin")
    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
        Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
        Entry(1, 0x82, 0x730000, 2 * SPIFFS_SIZE, "spiffs"),  # a larger guest
    ]
    poke(b, 0x8000, partition_table(entries))
    code, report, _ = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 1
    assert failed(report) == {"same_layout"}
    assert report["ranges"] == []


def test_an_invalid_table_is_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = poke(read(tmp_path, "b.bin"), 0x8004, b"\x01")  # breaks the first entry and the MD5
    code, report, _ = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 1
    assert {"b_partition_table_valid", "same_layout"} <= failed(report)
    assert report["ranges"] == []


def test_an_unreadable_table_is_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = poke(read(tmp_path, "b.bin"), 0x8000, b"\xff" * 0xC00)
    code, report, _ = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 1
    assert "b_partition_table_valid" in failed(report)
    assert "erased" in detail(report, "b_partition_table_valid")
    assert report["ranges"] == []


def test_a_truncated_read_is_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = read(tmp_path, "b.bin")
    b.write_bytes(b.read_bytes()[:-0x1000])
    code, report, _ = compare_free(capsys, read(tmp_path, "a.bin"), b)
    assert code == 1
    assert failed(report) == {"same_size"}
    assert report["ranges"] == []


def test_two_equally_truncated_reads_are_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Both end at 0x7f0000, after every partition, so their tables are valid and alike; a
    # read that isn't the whole 8 MiB flash is still not compared.
    a, b = read(tmp_path, "a.bin"), read(tmp_path, "b.bin")
    for path in (a, b):
        path.write_bytes(path.read_bytes()[:0x7F0000])
    code, report, _ = compare_free(capsys, a, b)
    assert code == 1
    assert failed(report) == {"same_size"}
    assert report["ranges"] == []


# --- Usage and the allow-list ---


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("0x730000", "expected OFFSET:LENGTH"),
        ("zz:0x1000", "expected OFFSET:LENGTH"),
        ("0x730000:0", "the length must be positive"),
        ("0x730800:0x1000", "multiples of 0x1000"),
        ("0x730000:0x800", "multiples of 0x1000"),
        ("0x7ff000:0x2000", "beyond the end of the 8 MiB flash"),
        ("0x8000:0x2000", "must not touch the bootloader and partition table"),
    ],
    ids=[
        "no-length",
        "not-a-number",
        "empty",
        "unaligned-offset",
        "unaligned-length",
        "past-end",
        "table-area",
    ],
)
def test_a_malformed_expected_range_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str, message: str
) -> None:
    a, b = read(tmp_path, "a.bin"), read(tmp_path, "b.bin")
    with pytest.raises(SystemExit) as raised:
        compare_free(capsys, a, b, "--expect-erased", value)
    assert raised.value.code == 2
    err = capsys.readouterr().err
    assert "argument --expect-erased: " in err
    assert message in err


def test_compare_unallocated_refuses_a_malformed_range_from_python_too() -> None:
    with pytest.raises(ValueError, match="multiples of 0x1000"):
        compare_unallocated(bytes(FLASH), bytes(FLASH), [(0x730800, 0x1000)])


def test_the_report_holds_only_allow_listed_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = read(tmp_path, "a.bin", tail=RESIDUE)
    code, report, text = compare_free(
        capsys, before, read(tmp_path, "b.bin"), "--expect-erased", B6
    )
    assert code == 0, text
    assert set(report) == {
        "version",
        "a",
        "b",
        "expect_erased",
        "unallocated",
        "ranges",
        "checks",
        "passed",
    }
    assert report["a"] == {"bytes": FLASH}
    assert report["b"] == {"bytes": FLASH}
    for entry in report["ranges"]:
        assert set(entry) == {
            "offset",
            "end",
            "length",
            "expect",
            "equal",
            "differing_sectors",
            "a_erased",
            "b_erased",
        }
    flat = json.dumps(report)
    assert "sha256" not in flat
    assert RESIDUE[:16].hex() not in text
