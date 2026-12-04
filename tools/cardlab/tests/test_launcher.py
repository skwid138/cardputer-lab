"""Launcher 3.0.0 install sizing and placement (cardlab.launcher), on synthetic layouts.

Ported from the firmware catalog's inspector tests (research/firmware-catalog/tests, PR #35).
The placements were also compared offline with the catalog's recorded results for its 33
release images (first and later guest, 66 outcomes, all equal) on 2026-12-02.
"""

import pytest

from cardlab import launcher
from cardlab.launcher import USE_REMAINING, DataRequest, place
from cardlab.partitions import Partition

from builders import Entry
from firmware_builders import app_blob, merged_blob

FLASH = 0x800000
RESIDENT = [
    Partition(1, 0x02, 0x9000, 0x5000, "nvs", 0),
    Partition(1, 0x00, 0xE000, 0x2000, "otadata", 0),
    Partition(0, 0x20, 0x10000, 0x150000, "app0", 0),
    Partition(1, 0x03, 0x160000, 0x10000, "coredump", 0),
    Partition(0, 0x10, 0x170000, 0x170000, "meshco", 0),
    Partition(1, 0x82, 0x2E0000, 0x70000, "mcdata", 0),
]
# After a guest that declared spiffs was deleted: spiffs survives and compaction moves it down.
LATER = [*RESIDENT, Partition(1, 0x82, 0x350000, 0x70000, "spiffs", 0)]
SPIFFS = (DataRequest("spiffs", 0x82, 0x70000),)


def created(
    base: list[Partition], app_slot: int, data: tuple[DataRequest, ...]
) -> dict[str, tuple[int, int]]:
    placement = place(base, app_slot, data, app_label="guest", flash_size=FLASH)
    assert placement is not None
    return {p.label: (p.offset, p.size) for p in placement.layout if p not in base}


def test_bit_pirate_first_guest_lands_where_the_device_put_it() -> None:
    # Rehearsal attempt 2, checkpoint F: the guest's spiffs at 0x730000, size 0x70000.
    assert created(RESIDENT, 0x3E0000, SPIFFS) == {
        "guest": (0x350000, 0x3E0000),
        "spiffs": (0x730000, 0x70000),
    }


def test_later_guest_reuses_the_surviving_spiffs() -> None:
    assert created(LATER, 0x3E0000, SPIFFS) == {"guest": (0x3C0000, 0x3E0000)}


def test_too_large_needs_the_layout_menu() -> None:
    assert place(RESIDENT, 0x450000, SPIFFS, app_label="guest", flash_size=FLASH) is None


def test_apps_are_placed_on_64_kib_boundaries() -> None:
    # A 4 KiB partition leaves the free space starting at 0x351000.
    odd = [*RESIDENT, Partition(1, 0x01, 0x350000, 0x1000, "phy", 0)]
    assert created(odd, 0x100000, ())["guest"] == (0x360000, 0x100000)


def test_littlefs_subtype_named_spiffs_is_incompatible_with_the_surviving_spiffs() -> None:
    littlefs = (DataRequest("spiffs", 0x83, 0x70000),)
    assert place(RESIDENT, 0x100000, littlefs, app_label="g", flash_size=FLASH) is not None
    assert place(LATER, 0x100000, littlefs, app_label="g", flash_size=FLASH) is None


def test_fat_gets_the_next_ota_slot_and_its_own_partition() -> None:
    placement = place(
        RESIDENT, 0x250000, (DataRequest("vfs", 0x81, 0x70000),), app_label="g", flash_size=FLASH
    )
    assert placement is not None
    new = {p.label: p.subtype_name for p in placement.layout if p not in RESIDENT}
    assert new == {"g": "ota_1", "vfs": "fat"}


def test_existing_fat_must_be_large_enough() -> None:
    small_vfs = [*RESIDENT, Partition(1, 0x81, 0x350000, 0x10000, "vfs", 0)]
    request = (DataRequest("vfs", 0x81, 0x70000),)
    assert place(small_vfs, 0x100000, request, app_label="g", flash_size=FLASH) is None


def test_use_remaining_takes_the_largest_free_range() -> None:
    remaining = (DataRequest("spiffs", 0x82, USE_REMAINING),)
    assert created(RESIDENT, 0x100000, remaining) == {
        "guest": (0x350000, 0x100000),
        "spiffs": (0x450000, 0x3B0000),
    }
    # The surviving spiffs is dropped (not erased) and recreated in the largest free range.
    assert created(LATER, 0x100000, remaining) == {
        "guest": (0x3C0000, 0x100000),
        "spiffs": (0x4C0000, 0x340000),
    }


def test_data_then_app_when_app_first_does_not_fit() -> None:
    # Free: 0x80000 below the resident and 0x60000 at the top. App first takes the low gap and
    # leaves no room for the data; data first takes the gap and the app fits at the top.
    gap = [
        p if p.label != "mcdata" else Partition(1, 0x82, 0x360000, 0x70000, "mcdata", 0)
        for p in RESIDENT
    ]
    placement = place(gap, 0x60000, SPIFFS, app_label="g", flash_size=0x430000)
    assert placement is not None
    assert placement.order == "data-then-app"
    new = {p.label: p.offset for p in placement.layout if p not in gap}
    assert new == {"spiffs": 0x2E0000, "g": 0x3D0000}


@pytest.mark.parametrize(
    ("entries", "size", "expected"),
    [
        # An empty partition declared at (not only below) the threshold gets the default,
        # even with a label other than spiffs.
        (
            [Entry(1, 0x82, 0x410000, 0x500000, "data")],
            None,
            (("data", 0x82, 0x70000, False),),
        ),
        # Declared above the threshold, labelled spiffs: use the remaining space.
        (
            [Entry(1, 0x82, 0x210000, 0x560000, "spiffs")],
            b"\x01" * 16,
            (("spiffs", 0x82, USE_REMAINING, True),),
        ),
        # An empty label becomes spiffs.
        ([Entry(1, 0x83, 0x210000, 0x100000, "")], None, (("spiffs", 0x83, 0x70000, False),)),
        # FAT sys takes its payload size, bounded by the file.
        (
            [Entry(1, 0x81, 0x210000, 0x100000, "sys")],
            b"\x02" * 0x2000,
            (("sys", 0x81, 0x2000, True),),
        ),
    ],
)
def test_data_sizing(
    entries: list[Entry], size: bytes | None, expected: tuple[tuple[object, ...], ...]
) -> None:
    table = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(0, 0x10, 0x10000, 0x200000, "app0"),
        *entries,
    ]
    extra = {entries[0].offset: size} if size is not None else None
    plan = launcher.install_plan(merged_blob(table, extra=extra))
    assert tuple((d.label, d.subtype, d.size, d.payload) for d in plan.data) == expected


def test_dual_image_installs_only_its_first_app() -> None:
    table = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(0, 0x10, 0x10000, 0x200000, "app0"),
        Entry(0, 0x11, 0x210000, 0x200000, "app1"),
    ]
    plan = launcher.install_plan(merged_blob(table))
    assert (plan.app_offset, plan.apps_not_installed) == (0x10000, ("app1",))


def test_app_size_is_measured_when_the_file_holds_the_whole_entry() -> None:
    app = app_blob(0x1800)
    table = [Entry(1, 0x02, 0x9000, 0x5000, "nvs"), Entry(0, 0x00, 0x10000, 0x20000, "factory")]
    padded = merged_blob(table, extra={0x2FFF0: b"\x00" * 16})  # the file covers the whole entry
    plan = launcher.install_plan(padded[:0x10000] + app + padded[0x10000 + len(app) :])
    measured = launcher.measure_app(app, 0)
    assert measured is not None
    assert plan.app_size == measured < 0x20000
    assert plan.app_slot == 0x10000


def test_not_installable_files_raise() -> None:
    with pytest.raises(launcher.LauncherError, match="neither"):
        launcher.install_plan(b"\x00" * 0x9000)
    no_app = [Entry(1, 0x02, 0x9000, 0x5000, "nvs"), Entry(0, 0x11, 0x10000, 0x10000, "app1")]
    with pytest.raises(launcher.LauncherError, match="no factory"):
        launcher.install_plan(merged_blob(no_app))
