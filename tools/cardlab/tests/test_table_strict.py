"""One strict reading of the partition table behind every gate (R62.4).

ESP-IDF v4.4.7's readers disagree about what follows the MD5 entry. The bootloader's
``esp_partition_table_verify`` (flash_partitions.c) reads on to an end marker and accepts
entries there, while the running app's ``load_partitions`` (partition.c), Launcher 3.0.0's
``launcherPartitionParseInternal`` and the MD5 itself stop at the MD5 entry. gen_esp32part.py
(``to_binary``) and Launcher (``launcherPartitionBuild``) write the entries, the MD5 entry and
then 0xFF to the end of the 0xC00-byte table, always leaving room for an end marker.
``parse_partition_table`` reports anything else, so ``PartitionTable.valid`` is False, and
the gates that write or erase, and rollback verification, refuse the table through that one
verdict.

Launcher, and so cardlab, lets OTA apps share a label. Such a table is valid, but a label
that names more than one partition never selects a target. All contents are synthetic.
"""

import dataclasses
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    DEVICE_LINKS,
    GUEST,
    SPIFFS_SIZE,
    device_image,
    failed_checks,
    resident,
    run,
    write_image,
)
from test_compare_context import CONTEXT, launcher_read
from test_rollback_context import LAUNCHER, session_verify

from cardlab.partitions import parse_partition_table

from builders import (
    Entry,
    app_image,
    default_8mb_entries,
    partition_entry,
    partition_table,
    place,
)

FLASH = 8 * 1024 * 1024
TABLE = 0x8000
TABLE_LENGTH = 0xC00
MD5_MAGIC = b"\xeb\xeb" + b"\xff" * 14
DEFAULT = default_8mb_entries()


def md5_entry_end(table: bytes | bytearray) -> int:
    """The table offset just past the MD5 entry."""
    starts = range(0, TABLE_LENGTH, 32)
    return next(o for o in starts if table[o : o + 16] == MD5_MAGIC) + 32


def malformed(table: bytes, kind: str) -> bytes:
    """A valid table (entries, MD5 entry, 0xFF) with one disallowed change after the MD5."""
    blob = bytearray(table[:TABLE_LENGTH])
    after = md5_entry_end(blob)
    if kind == "hidden-entry":  # the bootloader reads it, the MD5 and the app don't
        blob[after : after + 32] = partition_entry(Entry(1, 0x82, 0x7E0000, 0x10000, "hidden"))
    elif kind == "second-md5":  # the bootloader refuses a second MD5 entry
        blob[after : after + 32] = MD5_MAGIC + hashlib.md5(blob[:after]).digest()
    elif kind == "zero-terminator":  # Launcher ends its parse here, the bootloader refuses it
        blob[after : after + 32] = bytes(32)
    elif kind == "garbage-end-marker":  # an end marker for the bootloader, but not erased
        blob[after + 4] = 0x00
    elif kind == "stray-byte":  # the table's last byte
        blob[TABLE_LENGTH - 1] = 0x00
    else:
        raise AssertionError(kind)
    return bytes(blob)


KINDS = ["hidden-entry", "second-md5", "zero-terminator", "garbage-end-marker", "stray-byte"]
GATE_KINDS = ["hidden-entry", "stray-byte"]


def with_malformed_table(path: Path, kind: str) -> Path:
    flash = bytearray(path.read_bytes())
    flash[TABLE : TABLE + TABLE_LENGTH] = malformed(bytes(flash[TABLE : TABLE + 0x1000]), kind)
    path.write_bytes(bytes(flash))
    return path


def with_entries(path: Path, change: Callable[[list[Entry]], list[Entry]]) -> Path:
    """Rewrite the image's table (MD5 valid, nothing after it) with ``change`` applied."""
    flash = bytearray(path.read_bytes())
    table = parse_partition_table(bytes(flash[TABLE : TABLE + TABLE_LENGTH]))
    entries = [Entry(p.type, p.subtype, p.offset, p.size, p.label) for p in table.partitions]
    flash[TABLE : TABLE + TABLE_LENGTH] = partition_table(change(entries))
    path.write_bytes(bytes(flash))
    return path


def relabel(old: str, new: str) -> Callable[[list[Entry]], list[Entry]]:
    return lambda entries: [
        dataclasses.replace(e, label=new) if e.label == old else e for e in entries
    ]


def detail(report: dict[str, Any], name: str) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == name)
    return found


# --- The parser: nothing but erased bytes after the MD5 entry ---


@pytest.mark.parametrize("kind", KINDS)
def test_anything_but_erased_bytes_after_the_md5_entry_makes_the_table_invalid(kind: str) -> None:
    blob = malformed(partition_table(DEFAULT), kind)
    table = parse_partition_table(blob, flash_size=FLASH)
    # Neither the MD5 nor the entries before it can see the change; only the strict rule can.
    assert table.md5_valid is True
    assert [p.label for p in table.partitions] == [e.label for e in DEFAULT]
    assert table.valid is False
    assert len(table.problems) == 1
    assert "after the MD5 entry" in table.problems[0]


def test_the_problem_names_the_first_byte_that_is_not_erased() -> None:
    table = parse_partition_table(malformed(partition_table(DEFAULT), "stray-byte"))
    assert "table offset 0xbff" in table.problems[0]


def test_a_table_with_no_room_for_an_end_marker_is_invalid() -> None:
    # 95 entries and the MD5 fill all 0xC00 bytes: the bootloader finds no terminating entry,
    # and gen_esp32part.py refuses to write such a table.
    entries = [Entry(1, 0x06, 0x9000 + n * 0x1000, 0x1000, f"p{n}") for n in range(95)]
    blob = partition_table(entries)
    assert md5_entry_end(blob) == TABLE_LENGTH
    table = parse_partition_table(blob, flash_size=FLASH)
    assert table.md5_valid is True
    assert table.valid is False
    assert table.problems == [
        "no end-of-table marker after the MD5 entry; ESP-IDF's bootloader rejects the table"
    ]


def test_the_largest_table_gen_esp32part_writes_is_valid() -> None:
    entries = [Entry(1, 0x06, 0x9000 + n * 0x1000, 0x1000, f"p{n}") for n in range(94)]
    table = parse_partition_table(partition_table(entries), flash_size=FLASH)
    assert table.valid, table.problems


def test_a_launcher_or_gen_esp32part_table_is_valid() -> None:
    # Both write the MD5 entry as EB EB, 14 x FF, the digest, then 0xFF (builders does too).
    table = parse_partition_table(partition_table(DEFAULT), flash_size=FLASH)
    assert table.valid
    assert table.problems == []


def test_the_existing_rules_still_make_a_table_invalid() -> None:
    blob = bytearray(partition_table(DEFAULT))
    blob[4] ^= 0x01
    assert parse_partition_table(bytes(blob)).valid is False  # MD5 mismatch
    assert parse_partition_table(partition_table(DEFAULT, with_md5=False)).valid is False
    overlapping = [*DEFAULT, Entry(1, 0x81, 0x670000, 0x10000, "overlap")]
    assert parse_partition_table(partition_table(overlapping)).valid is False


# --- Shared labels: legitimate between OTA apps, but never a target ---


def test_ota_apps_may_share_a_label_but_it_then_selects_nothing() -> None:
    entries = relabel("app1", "app0")(DEFAULT)
    table = parse_partition_table(partition_table(entries), flash_size=FLASH)
    assert table.valid, table.problems  # Launcher 3.0.0's launcherPartitionValidate allows it
    assert [p.subtype_name for p in table.labelled("app0")] == ["ota_0", "ota_1"]
    assert table.by_label("app0") is None
    spiffs = table.by_label("spiffs")
    assert spiffs is not None
    assert spiffs.offset == 0x670000


def test_an_ota_app_may_share_a_data_partitions_label_but_it_then_selects_nothing() -> None:
    entries = relabel("app1", "spiffs")(DEFAULT)
    table = parse_partition_table(partition_table(entries), flash_size=FLASH)
    assert table.valid, table.problems
    assert len(table.labelled("spiffs")) == 2
    assert table.by_label("spiffs") is None


def test_data_partitions_never_share_a_label() -> None:
    entries = relabel("coredump", "spiffs")(DEFAULT)
    table = parse_partition_table(partition_table(entries), flash_size=FLASH)
    assert table.valid is False
    assert "duplicate partition label 'spiffs'" in table.problems


# --- rgate: rollback verification (image verify, _session_verify) ---


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_verify_refuses_a_standalone_image_with_a_malformed_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    image = with_malformed_table(write_image(tmp_path), kind)
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert failed_checks(report) == {"partition_table_valid"}
    assert "after the MD5 entry" in detail(report, "partition_table_valid")


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_verify_refuses_a_launcher_image_with_a_malformed_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    image = with_malformed_table(launcher_read(tmp_path, "flash.bin"), kind)
    code, report, _ = run(capsys, "image", "verify", str(image), *CONTEXT)
    assert code == 1
    assert failed_checks(report) == {"partition_table_valid"}


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_rgate_refuses_a_rollback_image_with_a_malformed_table(tmp_path: Path, kind: str) -> None:
    # session_verify records each image's own checksum first, so only the table differs.
    mixed = launcher_read(tmp_path, "mixed.bin")
    assert session_verify(tmp_path, mixed, "launcher", **LAUNCHER) == 0  # guard
    assert session_verify(tmp_path, with_malformed_table(mixed, kind), "launcher", **LAUNCHER)
    assert gate_failed_checks(tmp_path) == {"partition_table_valid"}
    standalone = write_image(tmp_path, "standalone.bin")
    assert session_verify(tmp_path, standalone, "standalone") == 0  # guard
    assert session_verify(tmp_path, with_malformed_table(standalone, kind), "standalone")
    assert gate_failed_checks(tmp_path) == {"partition_table_valid"}


def gate_failed_checks(tmp_path: Path) -> set[str]:
    """The failed checks in the verify report the last session_verify call wrote."""
    report = json.loads((tmp_path / "report.json").read_text())
    return failed_checks(report)


# --- r2check: image compare of the rollback read and the current read ---


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_compare_refuses_identically_malformed_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    first = with_malformed_table(write_image(tmp_path, "a.bin"), kind)
    second = tmp_path / "b.bin"
    second.write_bytes(first.read_bytes())
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["identical"] is True
    assert report["passed"] is False
    assert report["a"]["failed_checks"] == ["partition_table_valid"]
    assert report["b"]["failed_checks"] == ["partition_table_valid"]


# --- pgate: the device's table (table show) and the volume's source (spiffs verify) ---


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_table_show_refuses_a_malformed_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    image = with_malformed_table(write_image(tmp_path), kind)
    code, report, _ = run(capsys, "table", "show", str(image))
    assert code == 1
    assert report["passed"] is False
    assert [p for p in report["problems"] if "after the MD5 entry" in p]


@pytest.mark.parametrize("kind", GATE_KINDS)
def test_spiffs_verify_refuses_a_source_with_a_malformed_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    source, args = spiffs_verify(tmp_path, capsys)
    with_malformed_table(source, kind)
    code, report, _ = run(capsys, *args)
    assert code == 1
    assert report["passed"] is False
    assert "partition table is invalid" in report["error"]


def spiffs_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, list[str]]:
    """pgate's ``spiffs verify`` arguments for a source image and its own spiffs partition,
    checked to pass before the test changes the source."""
    source = write_image(tmp_path)
    volume = tmp_path / "volume.bin"
    volume.write_bytes(source.read_bytes()[0x670000 : 0x670000 + SPIFFS_SIZE])
    args = ["spiffs", "verify", str(volume), "--against", str(source), "--partition", "spiffs"]
    args += ["--expect-size", hex(SPIFFS_SIZE)]
    code, _, text = run(capsys, *args)
    assert code == 0, text  # guard: the source's own partition is a faithful volume
    return source, args


# --- Target selection by a label that names more than one partition ---


def test_spiffs_verify_refuses_a_source_label_that_also_names_an_app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # An OTA app after the source's spiffs partition in table order shares its label.
    source, args = spiffs_verify(tmp_path, capsys)
    with_entries(source, lambda entries: [*entries, Entry(0, 0x12, 0x680000, 0x10000, "spiffs")])
    code, _, text = run(capsys, *args)
    assert code == 2
    assert "no single SPIFFS partition labelled 'spiffs' (2 partitions carry it)" in text


def test_a_resident_label_that_also_names_an_app_selects_no_resident(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without a guest, so that nothing but the resident's label is in question.
    image = launcher_read(tmp_path, "flash.bin", guest=None)
    image = with_entries(image, relabel("bitpir", "mcdata"))
    args = ["image", "verify", str(image), "--resident", "mcdata"]
    code, report, _ = run(capsys, *args, "--resident-size", hex(SPIFFS_SIZE))
    assert code == 1
    assert failed_checks(report) == {"resident_partition_present"}
    assert detail(report, "resident_partition_present") == "2 partitions are labelled mcdata"
    assert report["partition_table"]["problems"] == []  # the table itself is valid


def test_a_resident_label_that_names_an_app_only_selects_no_resident(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_read(tmp_path, "flash.bin")
    code, report, _ = run(capsys, "image", "verify", str(image), "--resident", "bitpir")
    assert code == 1
    assert "resident_partition_present" in failed_checks(report)
    assert detail(report, "resident_partition_present") == "bitpir is app/ota_1, not data/spiffs"


def test_deleting_an_app_whose_label_also_names_a_data_partition_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = with_entries(device_image(tmp_path, guest=GUEST), relabel("spiffs", "bitpir"))
    args = ["image", "verify", str(image), *resident(), "--deleting", "bitpir"]
    code, report, _ = run(capsys, *args, "--deleting-spiffs-link", "spiffs")
    assert code == 1
    assert failed_checks(report) == {"deleting_app_present"}
    assert detail(report, "deleting_app_present") == "2 partitions are labelled bitpir"


def test_deleting_a_uniquely_labelled_app_still_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Guard for the test above: the same image with the guest's own label.
    image = device_image(tmp_path, guest=GUEST, links=DEVICE_LINKS)
    args = ["image", "verify", str(image), *resident(), "--deleting", "bitpir"]
    code, _, text = run(capsys, *args, "--deleting-spiffs-link", "spiffs")
    assert code == 0, text


def test_the_identity_source_table_must_be_strictly_valid_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image, source = write_image(tmp_path, "image.bin"), write_image(tmp_path, "source.bin")
    args = ["image", "verify", str(image), "--identity-source", str(source)]
    code, _, text = run(capsys, *args)
    assert code == 0, text  # guard: the same identity in a valid source
    with_malformed_table(source, "hidden-entry")
    code, report, _ = run(capsys, *args)
    assert code == 1
    assert failed_checks(report) == {"identity_matches_source"}
    assert detail(report, "identity_matches_source") == "the source's partition table is invalid"


def test_an_identity_source_label_that_also_names_an_app_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image, source = write_image(tmp_path, "image.bin"), write_image(tmp_path, "source.bin")
    with_entries(source, lambda entries: [*entries, Entry(0, 0x12, 0x680000, 0x10000, "spiffs")])
    args = ["image", "verify", str(image), "--identity-source", str(source)]
    code, report, _ = run(capsys, *args, "--identity-source-partition", "spiffs")
    assert code == 1
    assert failed_checks(report) == {"identity_matches_source"}
    assert detail(report, "identity_matches_source") == "2 partitions labelled spiffs in the source"


# --- compare: two OTA apps sharing a label are judged one by one ---


def shared_label_read(tmp_path: Path, name: str, ota: tuple[int | None, int | None]) -> Path:
    """default_8MB with app1 relabelled app0 (a valid table), a different valid app in each
    slot, and otadata ``ota``."""
    path = write_image(tmp_path, name, ota=ota)
    flash = bytearray(path.read_bytes())
    place(flash, 0x340000, app_image(project="other_app"))
    path.write_bytes(bytes(flash))
    return with_entries(path, relabel("app1", "app0"))


def test_compare_finds_a_changed_app_whose_label_another_app_shares(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ota_1 boots in both reads; only b's ota_0 holds another app.
    a = shared_label_read(tmp_path, "a.bin", (2, None))
    b = shared_label_read(tmp_path, "b.bin", (2, None))
    flash = bytearray(b.read_bytes())
    place(flash, 0x10000, app_image(project="changed_app"))
    b.write_bytes(bytes(flash))
    code, report, text = run(capsys, "image", "compare", str(a), str(b))
    assert report["a"]["valid"], text
    assert report["b"]["valid"], text
    assert code == 1
    assert report["code_identical"] is False
    assert report["passed"] is False


def test_compare_finds_a_boot_change_between_two_apps_sharing_a_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The same apps in both reads; otadata moves the boot from ota_1 to ota_0.
    a = shared_label_read(tmp_path, "a.bin", (2, None))
    b = shared_label_read(tmp_path, "b.bin", (1, None))
    code, report, text = run(capsys, "image", "compare", str(a), str(b))
    assert report["a"]["valid"], text
    assert report["b"]["valid"], text
    assert report["code_identical"] is True
    assert code == 1
    assert report["boot_slot_identical"] is False
    assert report["passed"] is False


def test_compare_still_passes_two_unchanged_reads_with_a_shared_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Guard for the two tests above.
    a = shared_label_read(tmp_path, "a.bin", (2, None))
    b = shared_label_read(tmp_path, "b.bin", (2, None))
    code, report, text = run(capsys, "image", "compare", str(a), str(b))
    assert code == 0, text
    assert report["boot_slot_identical"] is True
