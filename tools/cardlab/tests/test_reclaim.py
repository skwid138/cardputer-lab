"""``region plan`` and ``region verify-erase``: egate's host-side checks for the one-time
sanitation of reclaimed flash (#50, owner decision B6).

The source is a standalone layout like ``P1`` (MeshCore's node data in ``spiffs``, 1.5 MiB at
0x670000, then ``coredump`` at 0x7F0000). The pre-erase read is the migration's Launcher
layout, built the way Launcher leaves it: the bootloader, table and apps rewritten, a fresh
``mcdata``, and the guest's new ``spiffs`` (0x730000) and the free space above it still
holding the source's bytes. Those bytes include SPIFFS block headers (as the rehearsal
found), a stale deleted copy of a fake secret and a live fake file, so these tests exercise
real residual data, not already-blank flash. Everything is synthetic.
"""

import base64
import dataclasses
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_cli import FAKE_EXPANDED, FAKE_PUBLIC, littlefs_block, node_spiffs, run

from cardlab import reclaim
from cardlab.cli import main
from cardlab.partitions import Partition

from builders import Entry, app_image, bootloader_image, default_8mb_entries, flash_image, place
from builders import partition_table as table_bytes
from spiffs_builder import SpiffsBuilder

SECTOR = 0x1000
SOURCE_SPIFFS, SOURCE_SPIFFS_SIZE = 0x670000, 0x180000
GUEST, GUEST_SIZE = 0x730000, 0x70000
MCDATA, MCDATA_SIZE = 0x2E0000, 0x70000
RECLAIMED, RECLAIMED_END = 0x730000, 0x800000
STALE_BLOCK, LIVE_BLOCK = 200, 210  # blocks of the source volume inside the reclaimed range
FAKE_SECRET = b"FAKE-RESIDUAL-SECRET-0123456789" * 9
FAKE_NOTE = b"FAKE-LIVE-NOTE-abcdefghijklmnop" * 9  # a different fake for the live file
REQUEST = reclaim.RegionRequest("mcdata", MCDATA_SIZE, "spiffs", GUEST_SIZE)
ROLES = ["--resident", "mcdata", "--resident-size", "0x70000"]
ROLES += ["--guest", "spiffs", "--guest-size", "0x70000"]


def launcher_entries(
    *, guest: Entry | None = None, extra: list[Entry] | None = None
) -> list[Entry]:
    """The migration's Launcher layout, as the rehearsal device's table holds it."""
    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "app0"),
        Entry(1, 0x03, 0x160000, 0x10000, "coredump"),
        Entry(0, 0x10, 0x170000, 0x170000, "meshco"),
        Entry(1, 0x82, MCDATA, MCDATA_SIZE, "mcdata"),
        Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
        guest if guest is not None else Entry(1, 0x82, GUEST, GUEST_SIZE, "spiffs"),
        *(extra or []),
    ]
    return sorted(entries, key=lambda e: e.offset)


def source_volume() -> bytes:
    """MeshCore's standalone node data, plus what wear levelling leaves in later blocks: a
    deleted stale copy of a fake secret (block 200) and a live fake file (block 210)."""
    builder = SpiffsBuilder(SOURCE_SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", FAKE_PUBLIC + FAKE_EXPANDED)
    builder.add_file("/contacts3", bytes(152 * 3))
    builder.add_file("/msgs", b"hello")
    builder.skip_to_block(STALE_BLOCK)
    for page in builder.add_file("/stale", FAKE_SECRET):
        builder.mark_deleted(page)
    builder.skip_to_block(LIVE_BLOCK)
    builder.add_file("/notes", FAKE_NOTE)
    return builder.build()


def source_image(*, coredump: bytes = b"\x5a" * SECTOR, coredump_at: int = 0x7FF000) -> bytes:
    """The standalone source, with fake core-dump bytes in the last sector of flash."""
    flash = flash_image(entries=default_8mb_entries(), spiffs=source_volume())
    place(flash, coredump_at, coredump)
    return bytes(flash)


def preerase_image(
    source: bytes,
    *,
    entries: list[Entry] | None = None,
    guest_bytes: bytes | None = None,
    guest_offset: int = GUEST,
    app_tail: tuple[int, int] | None = None,
) -> bytes:
    """What Launcher leaves over SOURCE: the guest and free space keep the source's bytes.

    Launcher 3.0.0 erases only the sectors an install writes [V ``writeRawFlashBytes``,
    ``src/idf/idf_update.cpp:125-160`` @ ``4b06de6``]. These fixtures fill the app slots
    completely, as Bit Pirate v1.8's image fills its slot [I], so no source bytes remain under
    them; ``app_tail`` keeps some to test exactly that case.
    """
    flash = bytearray(source)
    entries = entries if entries is not None else launcher_entries()
    flash[0:0x10000] = b"\xff" * 0x10000
    place(flash, 0x0, bootloader_image())
    place(flash, 0x8000, table_bytes(entries))
    for entry in entries:  # the fixtures overwrite these completely; the guest keeps its bytes
        if entry.type == 0x00 or entry.label in ("mcdata", "nvs", "otadata", "coredump"):
            flash[entry.offset : entry.offset + entry.size] = b"\xff" * entry.size
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x170000, app_image(project="meshcore"))
    # Old app bytes up to the end of Bit Pirate's slot, so an erase one sector too low shows.
    flash[0x350000:GUEST] = b"\x3c" * (GUEST - 0x350000)
    place(flash, 0x350000, app_image(project="bit_pirate"))
    place(flash, MCDATA, node_spiffs(size=MCDATA_SIZE))
    if guest_bytes is not None:
        place(flash, guest_offset, guest_bytes.ljust(GUEST_SIZE, b"\xff"))
    if app_tail is not None:  # an app smaller than its slot: the source's bytes stay there
        start, end = app_tail
        flash[start:end] = source[start:end]
    return bytes(flash)


@pytest.fixture(scope="module")
def source() -> bytes:
    return source_image()


@pytest.fixture(scope="module")
def preerase(source: bytes) -> bytes:
    return preerase_image(source)


def erased(preerase: bytes, ranges: list[tuple[int, int]] | None = None) -> bytes:
    flash = bytearray(preerase)
    for start, end in ranges if ranges is not None else [(RECLAIMED, RECLAIMED_END)]:
        flash[start:end] = b"\xff" * (end - start)
    return bytes(flash)


def failed(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["passed"]}


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


# --- the fixture really holds residual data where the plan erases ---


def test_the_reclaimed_range_of_the_fixture_holds_residual_source_data(
    source: bytes, preerase: bytes
) -> None:
    window = preerase[RECLAIMED:RECLAIMED_END]
    assert window == source[RECLAIMED:RECLAIMED_END]
    assert FAKE_SECRET[:64] in window  # the stale deleted copy
    assert FAKE_NOTE[:64] in window  # the live file
    assert window.count(0xFF) < len(window)
    outside = preerase[:RECLAIMED] + preerase[RECLAIMED_END:]
    assert FAKE_SECRET[:64] not in outside
    assert FAKE_NOTE[:64] not in outside


# --- plan ---


def test_plan_passes_and_reports_exactly_the_reclaimed_ranges(
    source: bytes, preerase: bytes
) -> None:
    report = reclaim.plan(source, preerase, REQUEST)
    assert report["passed"], failed(report)
    assert report["version"] == 1
    assert report["source"]["sha256"] == sha(source)
    assert report["preerase"]["sha256"] == sha(preerase)
    assert report["resident"] == {
        "label": "mcdata",
        "type": "data",
        "subtype": "spiffs",
        "offset": "0x2e0000",
        "size": "0x70000",
    }
    assert report["guest"]["label"] == "spiffs"
    assert report["guest"]["filesystem"] == "unformatted"
    assert report["reclaimed"] == [
        {
            "offset": "0x730000",
            "length": "0x70000",
            "source": "spiffs",
            "destination": "guest spiffs",
        },
        {
            "offset": "0x7a0000",
            "length": "0x50000",
            "source": "spiffs",
            "destination": "unallocated",
        },
        {
            "offset": "0x7f0000",
            "length": "0x10000",
            "source": "coredump",
            "destination": "unallocated",
        },
    ]
    assert report["erase"] == {
        "ranges": [
            {"offset": "0x730000", "length": "0xd0000", "end": "0x800000", "last": "0x7fffff"}
        ],
        "bytes": 0xD0000,
    }


def test_plan_reports_the_residual_roles_by_address_without_contents(
    source: bytes, preerase: bytes
) -> None:
    report = reclaim.plan(source, preerase, REQUEST)
    [residual] = report["residual"]
    assert residual["offset"] == "0x730000"
    runs = residual["blocks"]
    assert [(r["offset"], r["role"], r["blocks"]) for r in runs] == [
        ("0x730000", "source-spiffs", 192),
        ("0x7f0000", "erased", 15),
        ("0x7ff000", "other", 1),
    ]
    pages = runs[0]["pages"]
    assert pages["deleted"] >= 2  # the stale copy's header and data pages
    assert pages["data"] >= 2  # the live file
    assert pages["index"] >= 1
    assert pages["free"] > 0
    assert sum(pages.values()) == 192 * 15
    text = json.dumps(report)
    assert FAKE_SECRET[:16].hex() not in text
    assert "stale" not in text
    assert "notes" not in text


def test_plan_lists_each_change_of_role_by_address() -> None:
    source = source_image(coredump_at=0x7F0000)
    report = reclaim.plan(source, preerase_image(source), REQUEST)
    assert report["passed"], failed(report)
    assert [(r["offset"], r["role"]) for r in report["residual"][0]["blocks"]] == [
        ("0x730000", "source-spiffs"),
        ("0x7f0000", "other"),
        ("0x7f1000", "erased"),
    ]


def test_block_roles_count_pages_by_lookup_entry() -> None:
    volume = Partition(0x01, 0x82, 0x0, 0x2000, "spiffs", 0)
    builder = SpiffsBuilder(0x2000)
    builder.add_file("/a", b"x" * 600)  # three data pages and a header
    image = builder.build()
    assert reclaim._block_role(image, 0x0, volume) == (
        "source-spiffs",
        {"data": 3, "index": 1, "deleted": 0, "free": 11},
    )
    assert reclaim._block_role(image, 0x1000, volume) == (
        "source-spiffs",
        {"data": 0, "index": 0, "deleted": 0, "free": 15},
    )
    moved = image[0x1000:] + image[:0x1000]  # a block whose magic is not for its position
    assert reclaim._block_role(moved, 0x0, volume)[0] == "other"
    outside = Partition(0x01, 0x82, 0x4000, 0x2000, "spiffs", 0)
    assert reclaim._block_role(image, 0x0, outside)[0] == "other"
    # A block before the volume whose magic would fit that position is still not the volume's.
    larger = SpiffsBuilder(0x4000).build()  # block 0's magic encodes 4 blocks
    after = Partition(0x01, 0x82, 0x2000, 0x2000, "spiffs", 0)
    assert reclaim._block_role(larger, 0x0, after)[0] == "other"


@pytest.mark.parametrize(
    ("guest_bytes", "state"),
    [
        (littlefs_block(1) + littlefs_block(2), "littlefs"),
        (None, "spiffs"),
    ],
    ids=["guest-littlefs", "guest-spiffs"],
)
def test_a_guest_that_holds_a_filesystem_blocks_the_plan(
    source: bytes, guest_bytes: bytes | None, state: str
) -> None:
    if guest_bytes is None:
        builder = SpiffsBuilder(GUEST_SIZE)
        builder.add_file("/profile.txt", b"profile=fake")
        guest_bytes = builder.build()
    report = reclaim.plan(source, preerase_image(source, guest_bytes=guest_bytes), REQUEST)
    assert not report["passed"]
    # Formatting wrote into the guest, so its bytes are no longer the source's either.
    assert failed(report) == {"guest_holds_no_filesystem", "reclaimed_bytes_unchanged_since_source"}
    assert report["guest"]["filesystem"] == state
    assert "erase" not in report


def test_a_guest_whose_stale_residue_reads_as_its_own_spiffs_blocks_the_plan(source: bytes) -> None:
    # A guest ending exactly where the source's SPIFFS volume ended: the old block headers
    # carry magic that is valid for the guest's own size, so it reads as a SPIFFS volume.
    # Its bytes are still the source's, so only the filesystem check refuses (fails closed).
    entries = launcher_entries(guest=Entry(1, 0x82, 0x7A0000, 0x50000, "spiffs"))
    request = dataclasses.replace(REQUEST, guest_size=0x50000)
    report = reclaim.plan(source, preerase_image(source, entries=entries), request)
    assert report["guest"]["filesystem"] == "spiffs"
    assert failed(report) == {"guest_holds_no_filesystem"}


@pytest.mark.parametrize(
    ("offset", "data"),
    [
        (GUEST, b"raw guest bytes, no filesystem signature" * 4),
        (GUEST + 0x2000, b"\x01\x00\x00\x00\x00\x00\x10\x20littlefs"),  # 8 KiB blocks
        (0x7A0000, b"written to free space"),
    ],
    ids=["guest-raw-data", "guest-littlefs-8k-blocks", "free-space-written"],
)
def test_bytes_written_since_the_source_block_the_plan(
    source: bytes, offset: int, data: bytes
) -> None:
    # Data the signatures miss is still caught: the bytes are no longer the source's.
    preerase = bytearray(preerase_image(source))
    preerase[offset : offset + SECTOR] = b"\xff" * SECTOR  # erased and written, as storage does
    preerase[offset : offset + len(data)] = data
    report = reclaim.plan(source, bytes(preerase), REQUEST)
    assert failed(report) == {"reclaimed_bytes_unchanged_since_source"}
    detail = {c["name"]: c["detail"] for c in report["checks"]}
    assert detail["reclaimed_bytes_unchanged_since_source"].endswith(f"first at {offset:#x}")
    assert "erase" not in report


def test_an_app_slot_tail_still_holding_source_node_pages_blocks_the_plan(source: bytes) -> None:
    # Bit Pirate's image ending at 0x670000 would leave the source's SPIFFS blocks 0-191
    # (with the identity's pages) in its slot's tail, which this erase never touches.
    report = reclaim.plan(source, preerase_image(source, app_tail=(0x670000, GUEST)), REQUEST)
    assert failed(report) == {"retained_partitions_hold_no_source_node_pages"}
    detail = {c["name"]: c["detail"] for c in report["checks"]}
    assert detail["retained_partitions_hold_no_source_node_pages"] == "bitpir at 0x670000"
    [stretch] = report["retained_residual"]
    assert (stretch["offset"], stretch["length"], stretch["destination"]) == (
        "0x670000",
        "0xc0000",
        "bitpir",
    )


def test_source_headers_alone_under_a_retained_partition_are_reported_not_refused(
    source: bytes,
) -> None:
    # Blocks 144-191 of the source volume hold nothing but SPIFFS headers.
    report = reclaim.plan(source, preerase_image(source, app_tail=(0x700000, GUEST)), REQUEST)
    assert report["passed"], failed(report)
    [stretch] = report["retained_residual"]
    runs = [(r["offset"], r["role"], r["blocks"]) for r in stretch["blocks"]]
    assert runs == [("0x670000", "other", 144), ("0x700000", "source-spiffs", 48)]


def test_an_erased_guest_passes_so_a_repeated_plan_is_the_same(
    source: bytes, preerase: bytes
) -> None:
    first = reclaim.plan(source, preerase, REQUEST)
    again = reclaim.plan(source, erased(preerase), REQUEST)
    assert again["passed"], failed(again)
    assert again["guest"]["filesystem"] == "erased"
    assert again["erase"] == first["erase"]
    assert [r["role"] for r in again["residual"][0]["blocks"]] == ["erased"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"resident_size": 0x80000}, {"resident_size"}),
        ({"guest_size": 0x60000}, {"guest_size"}),
        ({"resident": "nope"}, {"resident_unique"}),
        ({"guest": "nope"}, {"guest_unique"}),
        (
            {"resident": "bitpir"},
            {
                "resident_is_spiffs_data",
                "resident_size",
                "resident_first_and_lowest_spiffs",
                "destination_partitions_expected",
            },
        ),
    ],
    ids=["resident-size", "guest-size", "no-resident", "no-guest", "resident-is-an-app"],
)
def test_destination_roles_that_differ_from_the_request_block_the_plan(
    source: bytes, preerase: bytes, changes: dict[str, Any], expected: set[str]
) -> None:
    report = reclaim.plan(source, preerase, dataclasses.replace(REQUEST, **changes))
    assert not report["passed"]
    assert failed(report) == expected
    assert "erase" not in report


def test_a_duplicated_guest_label_blocks_the_plan(source: bytes) -> None:
    entries = launcher_entries(extra=[Entry(1, 0x82, 0x7A0000, 0x10000, "spiffs")])
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"preerase_partition_table_valid", "guest_unique"}
    assert report["guest"] is None


def test_the_resident_named_as_the_guest_too_blocks_the_plan(
    source: bytes, preerase: bytes
) -> None:
    request = reclaim.RegionRequest("mcdata", MCDATA_SIZE, "mcdata", MCDATA_SIZE)
    report = reclaim.plan(source, preerase, request)
    # The real guest is then a partition the request doesn't name: unexpected, and retained
    # with the source's node pages in it.
    assert failed(report) == {
        "guest_above_resident",
        "guest_holds_no_filesystem",
        "destination_partitions_expected",
        "retained_partitions_hold_no_source_node_pages",
    }


def test_a_resident_that_is_not_the_first_spiffs_entry_blocks_the_plan(source: bytes) -> None:
    # MeshCore mounts the first SPIFFS entry in table order: listed first, the "guest" would
    # be MeshCore's data partition, whatever the offsets say.
    entries = launcher_entries()
    guest = next(e for e in entries if e.label == "spiffs")
    entries = [guest, *(e for e in entries if e is not guest)]
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"resident_first_and_lowest_spiffs"}


def test_a_partition_that_is_neither_app_nor_data_blocks_the_plan(source: bytes) -> None:
    entries = launcher_entries(extra=[Entry(0x40, 0x00, 0x7A0000, 0x10000, "custom")])
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"destination_partitions_expected"}


def test_a_guest_that_is_not_a_spiffs_data_partition_blocks_the_plan(source: bytes) -> None:
    entries = launcher_entries(guest=Entry(1, 0x81, GUEST, GUEST_SIZE, "spiffs"))
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"guest_is_spiffs_data"}


def test_a_guest_below_the_resident_blocks_the_plan(source: bytes) -> None:
    entries = [e for e in launcher_entries() if e.label not in ("spiffs", "coredump")]
    entries = sorted(
        [*entries, Entry(1, 0x82, 0x160000, 0x10000, "spiffs")], key=lambda e: e.offset
    )
    request = reclaim.RegionRequest("mcdata", MCDATA_SIZE, "spiffs", 0x10000)
    report = reclaim.plan(source, preerase_image(source, entries=entries), request)
    assert "guest_above_resident" in failed(report)


@pytest.mark.parametrize(
    "extra",
    [
        Entry(1, 0x82, 0x7A0000, 0x10000, "vfs"),
        Entry(1, 0x81, 0x7A0000, 0x10000, "ffat"),
        Entry(1, 0x04, 0x7A0000, 0x1000, "nvs_keys"),
    ],
    ids=["another-spiffs", "fat", "nvs-keys"],
)
def test_an_unexpected_data_partition_blocks_the_plan(source: bytes, extra: Entry) -> None:
    entries = launcher_entries(extra=[extra])
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"destination_partitions_expected"}
    assert extra.label in {c["detail"] for c in report["checks"]}


def test_a_system_data_partition_in_free_space_splits_the_plan_into_two_ranges(
    source: bytes,
) -> None:
    entries = launcher_entries(extra=[Entry(1, 0x01, 0x7A0000, 0x10000, "phy_init")])
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert report["passed"], failed(report)
    assert [(r["offset"], r["length"]) for r in report["erase"]["ranges"]] == [
        ("0x730000", "0x70000"),
        ("0x7b0000", "0x50000"),
    ]


def test_nothing_reclaimed_blocks_the_plan(source: bytes) -> None:
    # The guest sits where the source had an app, and apps cover everything else.
    entries = [e for e in launcher_entries() if e.label not in ("spiffs", "bitpir")]
    entries += [
        Entry(1, 0x82, 0x350000, 0x70000, "spiffs"),
        Entry(0, 0x11, 0x3C0000, 0x440000, "bitpir"),
    ]
    entries.sort(key=lambda e: e.offset)
    report = reclaim.plan(source, preerase_image(source, entries=entries), REQUEST)
    assert failed(report) == {"reclaimed_ranges_found"}
    assert report["reclaimed"] == []


@pytest.mark.parametrize(
    "entries",
    [
        [e for e in default_8mb_entries() if e.label != "spiffs"],
        [
            *default_8mb_entries()[:4],
            Entry(1, 0x82, 0x670000, 0xC0000, "spiffs"),
            Entry(1, 0x82, 0x730000, 0xC0000, "vfs"),
            default_8mb_entries()[5],
        ],
    ],
    ids=["no-spiffs", "two-spiffs"],
)
def test_a_source_that_is_not_standalone_blocks_the_plan(
    preerase: bytes, entries: list[Entry]
) -> None:
    source = bytearray(source_image())
    place(source, 0x8000, table_bytes(entries))
    report = reclaim.plan(bytes(source), preerase, REQUEST)
    assert failed(report) == {"source_is_standalone"}


def test_a_launcher_layout_as_the_source_blocks_the_plan(preerase: bytes) -> None:
    report = reclaim.plan(preerase, preerase, REQUEST)
    assert "source_is_standalone" in failed(report)


@pytest.mark.parametrize("side", ["source", "preerase"])
def test_incomplete_damaged_or_hidden_tables_block_the_plan(
    source: bytes, preerase: bytes, side: str
) -> None:
    def plan_with(blob: bytes) -> dict[str, Any]:
        if side == "source":
            return reclaim.plan(blob, preerase, REQUEST)
        return reclaim.plan(source, blob, REQUEST)

    original = source if side == "source" else preerase
    for short in (original[:-SECTOR], original[: RECLAIMED + 10]):
        assert failed(plan_with(short)) == {f"{side}_size_8mib"}
    damaged = bytearray(original)
    damaged[0x8000 + 4] ^= 0x01  # an entry's offset: the MD5 no longer matches
    assert f"{side}_partition_table_valid" in failed(plan_with(bytes(damaged)))
    overlapping = bytearray(original)  # a valid MD5 over a table that breaks the layout rules
    entries = default_8mb_entries() if side == "source" else launcher_entries()
    entries = [*entries, Entry(1, 0x01, 0x20000, 0x1000, "overlap")]
    place(overlapping, 0x8000, table_bytes(sorted(entries, key=lambda e: e.offset)))
    assert f"{side}_partition_table_valid" in failed(plan_with(bytes(overlapping)))
    blank = bytearray(original)
    blank[0x8000:0x9000] = b"\xff" * 0x1000
    assert f"{side}_partition_table_readable" in failed(plan_with(bytes(blank)))
    hidden = bytearray(original)
    entries = default_8mb_entries() if side == "source" else launcher_entries()
    end = 0x8000 + (len(entries) + 1) * 32
    hidden[end : end + 32] = table_bytes([Entry(1, 0x82, 0x7A0000, 0x10000, "hide")])[:32]
    assert f"{side}_partition_table_ends_after_md5" in failed(plan_with(bytes(hidden)))


def test_the_boundary_guards_refuse_a_computed_range_that_touches_retained_data(
    source: bytes, preerase: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Defence in depth: the ranges are computed from free space and the guest, so these
    # guards cannot fail on valid tables; pin them by feeding them a wrong computation.
    piece = {"source": "spiffs", "destination": "unallocated"}
    for start, end, name in [
        (MCDATA - SECTOR, MCDATA + SECTOR, "reclaimed_ranges_clear_of_retained_regions"),
        (0x7000, 0xA000, "reclaimed_ranges_clear_of_retained_regions"),
        (0x7A0800, 0x7B0000, "reclaimed_ranges_sector_aligned"),
        (0x7A0000, 0x7A0800, "reclaimed_ranges_sector_aligned"),
    ]:
        monkeypatch.setattr(
            reclaim, "_pieces", lambda *_args, s=start, e=end: [piece | {"start": s, "end": e}]
        )
        report = reclaim.plan(source, preerase, REQUEST)
        assert name in failed(report), (start, failed(report))
        assert "erase" not in report


# --- verify-erase ---


def test_verify_erase_passes_for_exactly_the_planned_erase(source: bytes, preerase: bytes) -> None:
    post = erased(preerase)
    report = reclaim.verify_erase(source, preerase, post, REQUEST)
    assert report["passed"], failed(report)
    assert report["erase"] == reclaim.plan(source, preerase, REQUEST)["erase"]
    assert report["posterase"]["sha256"] == sha(post)
    assert FAKE_SECRET[:64] not in post
    assert FAKE_NOTE[:64] not in post


@pytest.mark.parametrize(
    ("ranges", "check", "address"),
    [
        ([(RECLAIMED, RECLAIMED_END - SECTOR)], "range_0_erased", "0x7ff000"),
        ([(RECLAIMED + SECTOR, RECLAIMED_END)], "range_0_erased", "0x7300fc"),  # block magic
        ([(RECLAIMED - SECTOR, RECLAIMED_END)], "unchanged_before_range_0", "0x72f000"),
        ([], "range_0_erased", "0x7300fc"),
    ],
    ids=["last-sector-not-erased", "first-sector-not-erased", "one-sector-too-many", "no-erase"],
)
def test_verify_erase_refuses_anything_but_exactly_the_range(
    source: bytes, preerase: bytes, ranges: list[tuple[int, int]], check: str, address: str
) -> None:
    report = reclaim.verify_erase(source, preerase, erased(preerase, ranges), REQUEST)
    assert not report["passed"]
    detail = {c["name"]: c["detail"] for c in report["checks"]}
    assert check in failed(report)
    assert detail[check].endswith(address)


@pytest.mark.parametrize(
    "address",
    [0x0, 0x8000, 0x9000, MCDATA, 0x350000, GUEST - 1, RECLAIMED_END - 1],
    ids=["bootloader", "table", "nvs", "mcdata", "bitpir", "just-before", "last-byte"],
)
def test_one_changed_byte_is_refused_with_its_address(
    source: bytes, preerase: bytes, address: int
) -> None:
    post = bytearray(erased(preerase))
    post[address] ^= 0x01
    report = reclaim.verify_erase(source, preerase, bytes(post), REQUEST)
    assert not report["passed"]
    details = [c["detail"] for c in report["checks"] if not c["passed"]]
    assert details == [f"first difference at {address:#x}"]


def test_a_gap_between_two_ranges_must_stay_unchanged(source: bytes) -> None:
    entries = launcher_entries(extra=[Entry(1, 0x01, 0x7A0000, 0x10000, "phy_init")])
    preerase = preerase_image(source, entries=entries)
    ranges = [(0x730000, 0x7A0000), (0x7B0000, 0x800000)]
    assert reclaim.verify_erase(source, preerase, erased(preerase, ranges), REQUEST)["passed"]
    post = bytearray(erased(preerase, ranges))
    post[0x7A0000] ^= 0x01
    report = reclaim.verify_erase(source, preerase, bytes(post), REQUEST)
    assert failed(report) == {"unchanged_before_range_1"}


def test_bytes_after_the_last_range_must_stay_unchanged(source: bytes) -> None:
    # A retained partition at the top of flash: the range ends at 0x7F0000, not at the end.
    entries = launcher_entries(extra=[Entry(1, 0x01, 0x7F0000, 0x10000, "phy_init")])
    preerase = preerase_image(source, entries=entries)
    report = reclaim.plan(source, preerase, REQUEST)
    assert [(r["offset"], r["end"]) for r in report["erase"]["ranges"]] == [
        ("0x730000", "0x7f0000")
    ]
    post = bytearray(erased(preerase, [(0x730000, 0x7F0000)]))
    assert reclaim.verify_erase(source, preerase, bytes(post), REQUEST)["passed"]
    post[0x7FF000] ^= 0x01
    report = reclaim.verify_erase(source, preerase, bytes(post), REQUEST)
    assert failed(report) == {"unchanged_after_ranges"}


def test_verify_erase_needs_a_plan_that_passes_and_a_complete_read(
    source: bytes, preerase: bytes
) -> None:
    wrong = reclaim.RegionRequest("mcdata", MCDATA_SIZE, "spiffs", 0x60000)
    report = reclaim.verify_erase(source, preerase, erased(preerase), wrong)
    assert {"plan_passed", "guest_size"} <= failed(report)
    report = reclaim.verify_erase(source, preerase, erased(preerase)[:-1], REQUEST)
    assert failed(report) == {"posterase_size_8mib"}
    assert "erase" not in report


def test_a_repeated_erase_is_idempotent_within_the_planned_range(
    source: bytes, preerase: bytes
) -> None:
    once = erased(preerase)
    assert reclaim.verify_erase(source, once, erased(once), REQUEST)["passed"]
    assert erased(once) == once


def test_seeded_torn_erases_and_stray_writes_never_pass() -> None:
    """Fault injection: an erase interrupted by power loss leaves some sectors erased, one
    sector partly erased (bits on their way to 1), the rest untouched; a stray write changes
    one byte anywhere. None of these may pass; only the complete erase does. After a torn
    erase, a new plan on that read is the same range, so the erase can be repeated."""
    source = source_image()
    preerase = preerase_image(source)
    sectors = (RECLAIMED_END - RECLAIMED) // SECTOR
    rng = random.Random(50)
    for _ in range(12):
        post = bytearray(preerase)
        done = rng.randrange(sectors)  # sectors erased before the power loss
        post[RECLAIMED : RECLAIMED + done * SECTOR] = b"\xff" * (done * SECTOR)
        torn = RECLAIMED + done * SECTOR
        for offset in range(torn, torn + SECTOR):
            post[offset] |= rng.randrange(256)
        if post[RECLAIMED:RECLAIMED_END] == b"\xff" * (RECLAIMED_END - RECLAIMED):
            continue  # the random bits happened to complete it
        report = reclaim.verify_erase(source, preerase, bytes(post), REQUEST)
        assert failed(report) == {"range_0_erased"}, done
        again = reclaim.plan(source, bytes(post), REQUEST)
        assert again["passed"], (done, failed(again))
        assert again["erase"] == report["erase"]
    for _ in range(12):
        post = bytearray(erased(preerase))
        address = rng.randrange(len(post))
        post[address] ^= 1 << rng.randrange(8)
        report = reclaim.verify_erase(source, preerase, bytes(post), REQUEST)
        assert not report["passed"], hex(address)


# --- reports hold addresses, lengths, labels, roles and digests only ---

HEX = re.compile(r"0x[0-9a-f]+")
SHA = re.compile(r"[0-9a-f]{64}")
DETAIL = re.compile(r"[A-Za-z0-9_ ,./:-]*")
SCHEMA: dict[str, set[str]] = {
    "plan": {
        "version",
        "source",
        "preerase",
        "resident",
        "guest",
        "reclaimed",
        "residual",
        "retained_residual",
        "checks",
        "passed",
        "erase",
    },
    "verify": {
        "version",
        "source",
        "preerase",
        "resident",
        "guest",
        "reclaimed",
        "posterase",
        "checks",
        "passed",
        "erase",
    },
    "source": {"bytes", "sha256", "data_partitions"},
    "preerase": {"bytes", "sha256"},
    "posterase": {"bytes", "sha256"},
    "partition": {"label", "type", "subtype", "offset", "size"},
    "guest": {"label", "type", "subtype", "offset", "size", "filesystem"},
    "reclaimed": {"offset", "length", "source", "destination"},
    "residual": {"offset", "length", "blocks"},
    "retained_residual": {"offset", "length", "destination", "blocks"},
    "run": {"offset", "role", "blocks", "length", "pages"},
    "pages": {"data", "index", "deleted", "free"},
    "erase": {"ranges", "bytes"},
    "range": {"offset", "length", "end", "last"},
    "check": {"name", "passed", "detail"},
}


def assert_allow_listed(report: dict[str, Any], kind: str) -> None:
    """Exact keys for every object, and values limited to numbers, booleans, hex addresses,
    labels, role and check names, short details, and SHA-256 under ``sha256`` only."""

    def keys(obj: dict[str, Any], name: str, *, partial: bool = False) -> None:
        extra = set(obj) - SCHEMA[name]
        assert not extra, (name, extra)
        assert partial or set(obj) == SCHEMA[name] or name in ("run", "plan", "verify")

    def text(value: object, pattern: re.Pattern[str]) -> None:
        assert isinstance(value, str), value
        assert pattern.fullmatch(value), value

    keys(report, kind)
    for side in ("source", "preerase", "posterase"):
        if side in report:
            keys(report[side], side, partial=side == "source")
            text(report[side]["sha256"], SHA)
            for p in report[side].get("data_partitions", []):
                keys(p, "partition")
    if report.get("resident"):
        keys(report["resident"], "partition")
    if report.get("guest"):
        keys(report["guest"], "guest")
    for piece in report.get("reclaimed", []):
        keys(piece, "reclaimed")
        text(piece["offset"], HEX)
        text(piece["length"], HEX)
    for name in ("residual", "retained_residual"):
        for stretch in report.get(name, []):
            keys(stretch, name)
            for block_run in stretch["blocks"]:
                keys(block_run, "run")
                assert block_run["role"] in ("erased", "source-spiffs", "other")
                text(block_run["offset"], HEX)
                if "pages" in block_run:
                    keys(block_run["pages"], "pages")
    if "erase" in report:
        keys(report["erase"], "erase")
        for entry in report["erase"]["ranges"]:
            keys(entry, "range")
            for value in entry.values():
                text(value, HEX)
    for check in report["checks"]:
        keys(check, "check")
        text(check["name"], re.compile(r"[a-z0-9_]+"))
        text(check["detail"], DETAIL)
        assert not re.search(r"[0-9a-f]{16}", check["detail"]), check["detail"]


def test_reports_hold_only_allow_listed_fields(source: bytes, preerase: bytes) -> None:
    assert_allow_listed(reclaim.plan(source, preerase, REQUEST), "plan")
    assert_allow_listed(reclaim.verify_erase(source, preerase, erased(preerase), REQUEST), "verify")
    bad = erased(preerase, [(RECLAIMED, RECLAIMED_END - SECTOR)])
    assert_allow_listed(reclaim.verify_erase(source, preerase, bad, REQUEST), "verify")
    tail = preerase_image(source, app_tail=(0x670000, GUEST))
    assert_allow_listed(reclaim.plan(source, tail, REQUEST), "plan")


# --- CLI ---


def write(tmp_path: Path, name: str, blob: bytes) -> str:
    path = tmp_path / name
    path.write_bytes(blob)
    return str(path)


def test_cli_plan_and_verify_erase_exit_codes_and_redaction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: bytes, preerase: bytes
) -> None:
    src = write(tmp_path, "source.bin", source)
    pre = write(tmp_path, "pre.bin", preerase)
    post = write(tmp_path, "post.bin", erased(preerase))
    code, report, text = run(capsys, "region", "plan", src, pre, *ROLES)
    assert code == 0, text
    assert report["erase"]["ranges"][0]["offset"] == "0x730000"
    code, report, text2 = run(capsys, "region", "verify-erase", src, pre, post, *ROLES)
    assert code == 0, text2
    bad = write(tmp_path, "bad.bin", erased(preerase, [(RECLAIMED, RECLAIMED_END - SECTOR)]))
    code, report, text3 = run(capsys, "region", "verify-erase", src, pre, bad, *ROLES)
    assert code == 1
    for output in (text, text2, text3):
        assert "5a5a5a5a" not in output  # the fake core dump
        for secret in (FAKE_SECRET[:32], FAKE_NOTE[:32], FAKE_EXPANDED, FAKE_PUBLIC):
            for encoded in (secret.hex(), secret.hex().upper(), base64.b64encode(secret).decode()):
                assert encoded not in output
        assert FAKE_SECRET[:16].decode() not in output


@pytest.mark.parametrize(
    "case",
    ["same-labels", "resident-spiffs", "source-is-preerase", "post-is-pre", "unreadable", "size"],
)
def test_cli_usage_errors_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: bytes, preerase: bytes, case: str
) -> None:
    src = write(tmp_path, "source.bin", source)
    pre = write(tmp_path, "pre.bin", preerase)
    roles = list(ROLES)
    command = ["region", "plan", src, pre]
    if case == "same-labels":
        roles[1] = roles[5] = "mcdata"
    elif case == "resident-spiffs":
        roles[1] = "spiffs"
        roles[5] = "vfs"
    elif case == "source-is-preerase":
        command = ["region", "plan", pre, pre]
    elif case == "post-is-pre":
        command = ["region", "verify-erase", src, pre, pre]
    elif case == "unreadable":
        command = ["region", "plan", src, str(tmp_path / "missing.bin")]
    elif case == "size":
        roles[3] = "0x0"
    if case in ("resident-spiffs", "size"):  # refused by argparse itself
        with pytest.raises(SystemExit) as exit_info:
            main([*command, *roles])
        assert exit_info.value.code == 2
        return
    code, _, text = run(capsys, *command, *roles)
    assert code == 2, text


# --- the gate end to end: recovery.sh's egate and echeck with the real cardlab ---

RECOVERY = Path(__file__).resolve().parents[2] / "recovery" / "recovery.sh"
# Device commands are stubbed; the erase is simulated by moving the planned post-erase read
# into place after egate, newer than egate's records (echeck refuses stale reads).
GATE = """
source "$RECOVERY" || exit 9
cardlab() { "$PYTHON" -m cardlab "$@"; }
esp() {
  case "$1" in
    read-mac) echo "MAC:                02:00:00:00:00:01" ;;
    get-security-info) printf 'Secure Boot: Disabled\\nFlash Encryption: Disabled\\n' ;;
    verify-flash) return 0 ;;
    *) return 99 ;;
  esac
}
egate || exit 1
mv "$ERASED" "$POST" && touch -t 209901010000 "$POST" || exit 3
echeck "$POST" || exit 2
"""


def gate_run(tmp_path: Path, source: bytes, preerase: bytes, post: bytes, **env: str) -> str:
    """egate on PREERASE with SOURCE as the bound standalone rollback image (P1), then echeck
    on POST, with the real cardlab and stubbed device commands."""
    bk = tmp_path / "bk"
    backup, work, read = bk / "p1", bk / "erase", bk / "posterase"
    for folder in (bk, backup, work, read):
        folder.mkdir(mode=0o700)
    (backup / "flash.bin").write_bytes(source)
    (backup / "mac.txt").write_text("02:00:00:00:00:01\n")
    (backup / "SHA256SUMS").write_text(f"{sha(source)}  flash.bin\n")
    session = {
        "version": 1,
        "kind": "cardputer-lab recovery session",
        "created_utc": "20261203T000000Z",
        "phase": "migration",
        "device_mac": "02:00:00:00:00:01",
        "backup_dir": str(backup.resolve()),
        "image": str((backup / "flash.bin").resolve()),
        "image_sha256": sha(source),
        "layout": "standalone",
    }
    (bk / "recovery-session.json").write_text(json.dumps(session))
    (work / "flash-current.bin").write_bytes(preerase)
    (tmp_path / "erased.bin").write_bytes(post)
    variables = {
        "RECOVERY": str(RECOVERY),
        "PYTHON": sys.executable,
        "BK": str(bk),
        "B": str(backup),
        "IMG": str(backup / "flash.bin"),
        "P": str(work),
        "RPHASE": "migration",
        "RESIDENT": "mcdata",
        "RESIDENTSIZE": "0x70000",
        "GUEST": "spiffs",
        "GUESTSIZE": "0x70000",
        "ERASEOFF": "0x730000",
        "ERASELEN": "0xd0000",
        "ERASED": str(tmp_path / "erased.bin"),
        "POST": str(read / "flash-current.bin"),
    }
    variables.update(env)
    proc = subprocess.run(
        ["bash", "-c", GATE],
        env=dict(os.environ, **variables),
        capture_output=True,
        text=True,
        check=False,
    )
    return f"exit {proc.returncode}\n{proc.stdout}{proc.stderr}"


def test_egate_and_echeck_pass_for_exactly_the_planned_erase(
    tmp_path: Path, source: bytes, preerase: bytes
) -> None:
    out = gate_run(tmp_path, source, preerase, erased(preerase))
    assert out.startswith("exit 0"), out
    assert "erasing 0x730000-0x7fffff (0xd0000 bytes)" in out
    assert "EGATE-OK erase 0x730000 length 0xd0000" in out
    assert "ECHECK-OK" in out
    work = tmp_path / "bk" / "erase"
    assert (work / "erase-offset.txt").read_text() == "0x730000\n"
    assert (work / "erase-length.txt").read_text() == "0xd0000\n"
    assert FAKE_SECRET[:16].hex() not in out


def test_echeck_refuses_an_erase_that_stopped_one_sector_short(
    tmp_path: Path, source: bytes, preerase: bytes
) -> None:
    post = erased(preerase, [(RECLAIMED, RECLAIMED_END - SECTOR)])
    out = gate_run(tmp_path, source, preerase, post)
    assert out.startswith("exit 2"), out
    assert "EGATE-OK" in out
    assert "ECHECK-OK" not in out


@pytest.mark.parametrize(
    ("env", "guest_bytes"),
    [
        ({"ERASELEN": "0xc0000"}, None),
        ({"ERASEOFF": "0x7a0000"}, None),
        ({"GUESTSIZE": "0x60000"}, None),
        ({}, littlefs_block(1) + littlefs_block(2)),
    ],
    ids=["other-length", "other-offset", "guest-size", "guest-used"],
)
def test_egate_refuses_before_recording_a_range(
    tmp_path: Path, source: bytes, env: dict[str, str], guest_bytes: bytes | None
) -> None:
    preerase = preerase_image(source, guest_bytes=guest_bytes)
    out = gate_run(tmp_path, source, preerase, erased(preerase), **env)
    assert out.startswith("exit 1"), out
    work = tmp_path / "bk" / "erase"
    assert not (work / "erase-offset.txt").exists()
    assert not (work / "erase-length.txt").exists()
