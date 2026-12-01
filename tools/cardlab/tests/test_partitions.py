import pytest

from cardlab.partitions import PartitionTableError, parse_partition_table

from builders import Entry, default_8mb_entries, partition_entry, partition_table


def test_parses_default_8mb_layout_with_valid_md5() -> None:
    table = parse_partition_table(partition_table(default_8mb_entries()))

    assert table.md5_valid is True
    assert [p.label for p in table.partitions] == [
        "nvs",
        "otadata",
        "app0",
        "app1",
        "spiffs",
        "coredump",
    ]
    spiffs = table.by_label("spiffs")
    assert spiffs is not None
    assert (spiffs.offset, spiffs.size, spiffs.type_name, spiffs.subtype_name) == (
        0x670000,
        0x180000,
        "data",
        "spiffs",
    )
    assert [p.label for p in table.app_partitions()] == ["app0", "app1"]
    assert table.problems == []


def test_detects_md5_mismatch() -> None:
    blob = bytearray(partition_table(default_8mb_entries()))
    blob[4] ^= 0x01  # flip one bit in the first entry's offset field
    table = parse_partition_table(bytes(blob))
    assert table.md5_valid is False
    assert any("MD5" in p for p in table.problems)


def test_reports_missing_md5_entry() -> None:
    table = parse_partition_table(partition_table(default_8mb_entries(), with_md5=False))
    assert table.md5_valid is None
    assert any("no MD5" in p for p in table.problems)


def test_flags_overlapping_and_unaligned_partitions() -> None:
    entries = [
        Entry(0, 0x10, 0x10800, 0x1000, "app0"),
        Entry(1, 0x82, 0x11000, 0x2000, "spiffs"),
        Entry(1, 0x83, 0x12000, 0x2000, "other"),
    ]
    table = parse_partition_table(partition_table(entries))
    assert any("not 64 KiB aligned" in p for p in table.problems)
    assert any("overlaps" in p for p in table.problems)


def test_flags_partition_beyond_flash_end() -> None:
    entries = [Entry(1, 0x82, 0x7F0000, 0x20000, "spiffs")]
    table = parse_partition_table(partition_table(entries), flash_size=0x800000)
    assert any("beyond the end of flash" in p for p in table.problems)


def test_erased_table_is_an_error() -> None:
    with pytest.raises(PartitionTableError, match="erased"):
        parse_partition_table(b"\xff" * 0xC00)


def test_random_bytes_are_an_error() -> None:
    with pytest.raises(PartitionTableError, match="encrypted"):
        parse_partition_table(bytes(range(256)) * 12)


def test_truncated_table_after_valid_entry_is_reported() -> None:
    blob = partition_entry(Entry(1, 0x02, 0x9000, 0x5000, "nvs")) + b"\x12" * 32
    table = parse_partition_table(blob.ljust(0xC00, b"\xff"))
    assert any("unexpected bytes" in p for p in table.problems)


def test_short_input_is_truncated_not_erased() -> None:
    with pytest.raises(PartitionTableError, match="truncated"):
        parse_partition_table(b"\xff" * 100)


# Launcher 3.0.0 launcherPartitionValidate (src/partition_table_model.cpp:274-340 @ 4b06de6)
# rejects these layouts; the parser reports them the same way.


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (Entry(1, 0x82, 0x7000, 0x2000, "low"), "bootloader or partition table"),
        (Entry(1, 0x82, 0x20800, 0x1000, "unaligned"), "not 4 KiB aligned"),
        (Entry(1, 0x82, 0x20000, 0x1800, "oddsize"), "not 4 KiB aligned"),
        (Entry(1, 0x82, 0x20000, 0x0, "empty"), "zero size"),
        (Entry(1, 0x82, 0x20000, 0x1000, ""), "empty label"),
        (Entry(1, 0x82, 0x7FF000, 0x2000, "tail"), "beyond the end of flash"),
    ],
)
def test_rejects_layouts_launcher_rejects(entry: Entry, expected: str) -> None:
    table = parse_partition_table(partition_table([entry]), flash_size=0x800000)
    assert any(expected in p for p in table.problems), table.problems


def test_duplicate_labels_are_allowed_only_between_ota_apps() -> None:
    apps = [Entry(0, 0x10, 0x10000, 0x10000, "same"), Entry(0, 0x11, 0x20000, 0x10000, "same")]
    assert parse_partition_table(partition_table(apps)).problems == []
    data = [Entry(1, 0x82, 0x10000, 0x1000, "same"), Entry(1, 0x83, 0x20000, 0x1000, "same")]
    assert any("duplicate" in p for p in parse_partition_table(partition_table(data)).problems)


def test_default_8mb_layout_satisfies_every_rule() -> None:
    table = parse_partition_table(partition_table(default_8mb_entries()), flash_size=0x800000)
    assert table.problems == []
