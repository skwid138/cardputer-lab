"""Which app the bootloader boots, as plain ``verify`` and ``compare`` read it (#57, gap 2).

They share ``--expect-boot-b``'s reading of ESP-IDF v4.4.7 (#55): the bootloader keeps the
last otadata and factory entries in table order, indexes OTA slots by subtype, refuses an
otadata partition smaller than two sectors, and boots the valid entry with the highest
sequence, or with none the factory app, else ota_0. Where the image leaves the boot app open
(several otadata partitions, a selected entry pending verification, irregular OTA subtypes,
several factory apps) or the bootloader would boot nothing, ``verify``'s report says so in
``boot_selection`` and ``boot_app_valid`` fails. All contents are synthetic.
"""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from test_cli import SPIFFS_SIZE, failed_checks, run, write_image
from test_compare_context import CONTEXT, compare, failed_conditions, launcher_read
from test_rollback_context import LAUNCHER, session_verify

from builders import (
    Entry,
    ImageSpec,
    app_description,
    app_image,
    default_8mb_entries,
    esp_image,
    otadata,
    partition_table,
    place,
)

PENDING_VERIFY, UNDEFINED = 1, 0xFFFFFFFF
SECOND_OTADATA = Entry(1, 0x00, 0x6F0000, 0x2000, "otadata2")  # free space below coredump


def entries(**changes: dict[str, Any]) -> list[Entry]:
    """default_8MB with a small data partition; ``changes`` maps a label to field changes."""
    base = default_8mb_entries(spiffs_size=SPIFFS_SIZE)
    return [dataclasses.replace(e, **changes.get(e.label, {})) for e in base]


def image(
    tmp_path: Path,
    table: list[Entry] | None = None,
    *,
    ota: tuple[int | None, int | None] = (None, None),
    states: tuple[int, int] = (UNDEFINED, UNDEFINED),
    extra_otadata: tuple[int | None, int | None] | None = None,
    name: str = "flash.bin",
) -> Path:
    """A standalone image whose two OTA slots both hold a valid app, so otadata alone decides
    which one boots. ``extra_otadata`` adds SECOND_OTADATA (last in table order) with these
    sequences."""
    table = list(table if table is not None else entries())
    if extra_otadata is not None:
        table.insert(-1, SECOND_OTADATA)
    path = write_image(tmp_path, name, entries=table, ota=ota)
    flash = bytearray(path.read_bytes())
    by_label = {e.label: e for e in table}
    place(flash, by_label["otadata"].offset, otadata(ota, states)[: by_label["otadata"].size])
    place(flash, by_label["app1"].offset, app_image(project="other_app"))
    if extra_otadata is not None:
        place(flash, SECOND_OTADATA.offset, otadata(extra_otadata))
    path.write_bytes(bytes(flash))
    return path


def verify(capsys: pytest.CaptureFixture[str], path: Path) -> tuple[int, dict[str, Any], str]:
    return run(capsys, "image", "verify", str(path))


def boot_detail(report: dict[str, Any]) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == "boot_app_valid")
    return found


# --- Determined selections pass and are reported ---


@pytest.mark.parametrize(
    ("ota", "status", "partition", "sequence"),
    [
        ((None, None), "default", "app0", None),
        ((1, None), "otadata", "app0", 1),
        ((1, 2), "otadata", "app1", 2),
        ((5, 4), "otadata", "app0", 5),
    ],
    ids=["erased-boots-ota_0", "seq-1", "seq-2", "highest-of-two"],
)
def test_a_determined_boot_app_passes_and_is_reported(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    ota: tuple[int | None, int | None],
    status: str,
    partition: str,
    sequence: int | None,
) -> None:
    code, report, text = verify(capsys, image(tmp_path, ota=ota))
    assert code == 0, text
    detail = "otadata has no valid entry" if status == "default" else ""
    assert report["boot_selection"] == {
        "status": status,
        "partition": partition,
        "otadata_sequence": sequence,
        "detail": detail,
    }
    assert report["boot_app"]["partition"] == partition
    assert report["boot_app"]["otadata_sequence"] == sequence


@pytest.mark.parametrize(
    ("table", "detail"),
    [
        (entries(app0={"subtype": 0x00}, otadata={"subtype": 0x01}), "no otadata partition"),
        (entries(otadata={"subtype": 0x01}), "no otadata partition"),
        (
            entries(app0={"subtype": 0x00}, app1={"type": 1, "subtype": 0x81}),
            "no OTA app partition",
        ),
    ],
    ids=["no-otadata-factory", "no-otadata-ota_0", "no-ota-slots-factory"],
)
def test_without_an_otadata_selection_the_factory_app_else_ota_0_boots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], table: list[Entry], detail: str
) -> None:
    # The otadata entry becomes phy (0x01) or app1 a fat partition; app0 is factory or ota_0.
    code, report, text = verify(capsys, image(tmp_path, table))
    assert code == 0, text
    assert report["boot_selection"] == {
        "status": "default",
        "partition": "app0",
        "otadata_sequence": None,
        "detail": detail,
    }


def test_a_pending_entry_that_is_not_selected_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = image(tmp_path, ota=(1, 2), states=(PENDING_VERIFY, UNDEFINED))
    code, report, text = verify(capsys, path)
    assert code == 0, text
    assert report["boot_selection"]["partition"] == "app1"


# --- Open or invalid selections fail closed and are reported ---


@pytest.mark.parametrize("last", [(2, None), (1, None)], ids=["disagreeing", "agreeing"])
def test_several_otadata_partitions_leave_the_boot_app_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], last: tuple[int, None]
) -> None:
    # The bootloader reads the last otadata partition; the running app's esp_ota_ops writes
    # the first. Even when they agree now, the next selection the app makes is never read.
    code, report, _ = verify(capsys, image(tmp_path, ota=(1, None), extra_otadata=last))
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    reason = (
        "2 otadata partitions; the bootloader reads the last, the running app's esp_ota_ops "
        "writes the first"
    )
    assert report["boot_selection"] == {
        "status": "ambiguous",
        "partition": None,
        "otadata_sequence": None,
        "detail": reason,
    }
    assert "boot_app" not in report
    assert boot_detail(report) == f"which app boots is ambiguous: {reason}"


def test_an_otadata_partition_smaller_than_two_sectors_boots_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # read_otadata fails and the bootloader resets, although the first entry is valid.
    path = image(tmp_path, entries(otadata={"size": 0x1000}), ota=(1, None))
    code, report, _ = verify(capsys, path)
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    assert report["boot_selection"]["status"] == "none"
    assert boot_detail(report) == (
        "the otadata partition is smaller than two 4 KiB sectors, so the bootloader resets"
    )


@pytest.mark.parametrize(
    "states", [(UNDEFINED, PENDING_VERIFY), (PENDING_VERIFY, PENDING_VERIFY)], ids=["one", "both"]
)
def test_a_selected_entry_pending_verification_leaves_the_boot_app_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], states: tuple[int, int]
) -> None:
    # A bootloader built with app rollback (arduino-esp32 2.0.17's is) aborts it and boots
    # the other entry's app; one built without boots it. The image doesn't say which.
    code, report, _ = verify(capsys, image(tmp_path, ota=(1, 2), states=states))
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    assert report["boot_selection"]["status"] == "ambiguous"
    assert boot_detail(report) == (
        "which app boots is ambiguous: the selected otadata entry is pending verification; "
        "a bootloader built with app rollback aborts it, one without boots it"
    )


SLOTS = "the OTA app slots are not ota_0 to ota_N without gaps or duplicates"


@pytest.mark.parametrize(
    ("table", "ota", "detail"),
    [
        # ota_0 and ota_2: the bootloader maps seq 2 to index 1, which holds no app.
        (entries(app1={"subtype": 0x12}), (1, 2), SLOTS),
        (entries(app1={"subtype": 0x10}), (1, 2), SLOTS),
        # No valid entry and no factory app: ota_0 is meant and there is none (cardlab
        # doesn't model the bootloader trying the remaining slots one by one).
        (entries(app0={"subtype": 0x11}, app1={"subtype": 0x12}), (None, None), SLOTS),
        (
            entries(app0={"subtype": 0x00}, app1={"subtype": 0x00}),
            (None, None),
            "2 factory app partitions; the bootloader boots the last, the running app's "
            "esp_ota_ops takes the first",
        ),
    ],
    ids=["slot-gap", "duplicate-slot", "no-ota_0", "two-factory-apps"],
)
def test_an_irregular_layout_leaves_the_boot_app_open(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    table: list[Entry],
    ota: tuple[int | None, int | None],
    detail: str,
) -> None:
    code, report, _ = verify(capsys, image(tmp_path, table, ota=ota))
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    assert report["boot_selection"]["status"] == "ambiguous"
    assert report["boot_selection"]["detail"] == detail
    assert boot_detail(report) == f"which app boots is ambiguous: {detail}"


def test_no_app_partition_boots_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    table = entries(app0={"type": 1, "subtype": 0x81}, app1={"type": 1, "subtype": 0x81})
    code, report, _ = verify(capsys, image(tmp_path, table))
    assert code == 1
    assert report["boot_selection"]["status"] == "none"
    assert boot_detail(report) == "no bootable app partition"


# --- compare: an open selection is never "the same boot slot" ---


def test_compare_never_finds_two_open_selections_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = image(tmp_path, ota=(1, None), extra_otadata=(1, None), name="a.bin")
    b = image(tmp_path, ota=(1, None), extra_otadata=(1, None), name="b.bin")
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["identical"] is True
    assert report["boot_slot_identical"] is False
    assert "boot_app_valid" in report["a"]["failed_checks"]


def with_entries(path: Path, table: list[Entry]) -> Path:
    flash = bytearray(path.read_bytes())
    place(flash, 0x8000, partition_table(table))
    path.write_bytes(bytes(flash))
    return path


LAUNCHER_TABLE = [
    Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
    Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
    Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
    Entry(0, 0x10, 0x170000, 0x170000, "app0"),
    Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
    Entry(1, 0x00, 0x2F0000, 0x2000, "otadata2"),  # the free gap above mcdata
    Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
    Entry(1, 0x82, 0x730000, SPIFFS_SIZE, "spiffs"),
]


def test_compare_with_a_context_names_an_open_boot_selection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", boot=(1, None))
    b = with_entries(launcher_read(tmp_path, "b.bin", boot=(1, None)), LAUNCHER_TABLE)
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    # b's table differs (code_identical), and b's boot app is open.
    assert failed_conditions(report) == {"code_identical", "b_passes_verify", "boot_slot_identical"}
    assert report["b"]["failed_checks"] == ["boot_app_valid"]
    assert report["boot_slot"] == {"a": "app0", "b": None}
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "boot_slot_identical")
    assert detail == "which app boots is not established in b"


def test_compare_with_a_context_never_finds_two_open_selections_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = with_entries(launcher_read(tmp_path, "a.bin", boot=(1, None)), LAUNCHER_TABLE)
    b = with_entries(launcher_read(tmp_path, "b.bin", boot=(1, None)), LAUNCHER_TABLE)
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert failed_conditions(report) == {
        "a_passes_verify",
        "b_passes_verify",
        "boot_slot_identical",
    }
    assert report["boot_slot"] == {"a": None, "b": None}
    assert report["boot_slot_identical"] is False
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "boot_slot_identical")
    assert detail == "which app boots is not established in a and b"


# --- The boot app must be built for the ESP32-S3 (R60.1) ---


def other_chip_app(chip_id: int = 0) -> bytes:
    """A checksum- and SHA-256-valid app with a description, built for another chip (0 is
    the original ESP32, 5 the ESP32-C3: ESP-IDF v4.4.7 esp_app_format.h esp_chip_id_t)."""
    data = app_description(project="other_chip_app") + b"rodata" * 40
    return esp_image(ImageSpec(segments=[(0x3C000020, data)], chip_id=chip_id))


def with_app(path: Path, offset: int, app: bytes) -> Path:
    flash = bytearray(path.read_bytes())
    place(flash, offset, app)
    path.write_bytes(bytes(flash))
    return path


def chip_detail(report: dict[str, Any]) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == "boot_app_chip_esp32s3")
    return found


@pytest.mark.parametrize("chip_id", [0, 5], ids=["esp32", "esp32c3"])
@pytest.mark.parametrize(
    ("ota", "partition", "offset"),
    [((None, None), "app0", 0x10000), ((1, 2), "app1", 0x340000)],
    ids=["default-ota_0", "otadata-selected"],
)
def test_a_boot_app_built_for_another_chip_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    ota: tuple[int | None, int | None],
    partition: str,
    offset: int,
    chip_id: int,
) -> None:
    # The bootloader refuses it (verify_image_header, bootloader_common_check_chip_validity)
    # and tries another slot, which cardlab doesn't model: integrity alone is not enough.
    code, report, _ = verify(
        capsys, with_app(image(tmp_path, ota=ota), offset, other_chip_app(chip_id))
    )
    assert code == 1
    assert failed_checks(report) == {"boot_app_chip_esp32s3"}
    assert report["boot_selection"]["partition"] == partition
    boot = report["boot_app"]
    assert (boot["chip_id"], boot["checksum_valid"], boot["sha256_valid"]) == (chip_id, True, True)
    assert chip_detail(report) == f"chip id {chip_id}, not ESP32-S3 (9)"


def test_an_esp32s3_boot_app_passes_the_chip_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = verify(capsys, image(tmp_path, ota=(1, None)))
    assert code == 0, text
    passed = {c["name"]: c["passed"] for c in report["checks"]}
    assert passed["boot_app_chip_esp32s3"] is True
    assert chip_detail(report) == ""


def test_an_app_for_another_chip_that_does_not_boot_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Under Launcher a slot that doesn't boot may hold anything; only the boot app is judged.
    path = with_app(image(tmp_path, ota=(1, None)), 0x340000, other_chip_app())
    code, report, text = verify(capsys, path)
    assert code == 0, text
    assert report["boot_selection"]["partition"] == "app0"


def test_an_open_selection_still_fails_only_boot_app_valid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The app to judge is not known, so no chip is judged: the open selection is the one
    # failure, whatever the slots hold.
    path = image(tmp_path, ota=(1, 2), states=(UNDEFINED, PENDING_VERIFY))
    for offset in (0x10000, 0x340000):
        with_app(path, offset, other_chip_app())
    code, report, _ = verify(capsys, path)
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    assert report["boot_selection"]["status"] == "ambiguous"


def test_rgate_refuses_a_rollback_image_whose_boot_app_is_for_another_chip(
    tmp_path: Path,
) -> None:
    # The Launcher layout with no otadata selection boots MeshCore's app0 (ota_0).
    mixed = launcher_read(tmp_path, "mixed.bin")
    assert session_verify(tmp_path, mixed, "launcher", **LAUNCHER) == 0  # guard
    mixed = with_app(mixed, 0x170000, other_chip_app())
    assert session_verify(tmp_path, mixed, "launcher", **LAUNCHER)
    gate_report = json.loads((tmp_path / "report.json").read_text())
    assert failed_checks(gate_report) == {"boot_app_chip_esp32s3"}


def test_expect_boot_b_still_needs_the_selected_app_built_for_the_esp32s3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # b's otadata selects bitpir as expected, but bitpir is built for another chip; both reads
    # hold the same apps, so only b's verification differs.
    a = with_app(launcher_read(tmp_path, "a.bin", boot=(1, None)), 0x350000, other_chip_app())
    b = with_app(launcher_read(tmp_path, "b.bin", boot=(2, None)), 0x350000, other_chip_app())
    code, report, _ = compare(capsys, a, b, *CONTEXT, "--expect-boot-b", "bitpir")
    assert code == 1
    assert failed_conditions(report) == {"b_passes_verify"}
    assert report["b"]["failed_checks"] == ["boot_app_chip_esp32s3"]


def test_a_boot_app_whose_hash_flag_was_changed_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The bootloader reads any nonzero flag as "hash appended", checks a digest that no longer
    # matches the header, and refuses the app (review finding F2).
    app = bytearray(app_image())
    app[23] = 3
    code, report, _ = verify(capsys, with_app(image(tmp_path, ota=(1, None)), 0x10000, bytes(app)))
    assert code == 1
    assert failed_checks(report) == {"boot_app_valid"}
    assert report["boot_app"]["sha256_valid"] is False
