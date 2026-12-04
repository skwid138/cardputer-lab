"""``image compare --expect-boot-b APP``: an explicit expected boot app (owner decision A3, #39).

Under Launcher every app launch rewrites otadata, so two reads around a launch differ in the
boot slot. Strict boot-slot equality stays the default. With ``--expect-boot-b APP`` the
second read's otadata must select exactly APP instead, and every other check stays active.
An otadata that does not select an app unambiguously fails closed. The A4 rules for an
``ambiguous`` guest filesystem are confirmed at the end. All contents are synthetic.
"""

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from test_cli import SPIFFS_SIZE, littlefs_block, node_spiffs, valid_guest_spiffs, with_blocks
from test_compare_context import (
    CHECK_NAMES,
    CONTEXT,
    compare,
    differing_regions,
    failed_conditions,
    launcher_read,
    other_identity,
)

from cardlab import image
from cardlab.cli import main

from builders import Entry, app_image, otadata, partition_table, place

CHECK = "b_boots_expected_app"
EXPECTED_NAMES = [CHECK if n == "boot_slot_identical" else n for n in CHECK_NAMES]
PENDING_VERIFY, INVALID, ABORTED, UNDEFINED = 1, 3, 4, 0xFFFFFFFF
APP0_BOOTS, BITPIR_BOOTS = (1, None), (1, 2)  # otadata sequences: slot (seq - 1) % 2

# launcher_read's table, for reads whose table a test rewrites.
LAUNCHER_ENTRIES = [
    Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
    Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
    Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
    Entry(0, 0x10, 0x170000, 0x170000, "app0"),
    Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
    Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
    Entry(1, 0x82, 0x730000, SPIFFS_SIZE, "spiffs"),
]


def expect(app: str) -> list[str]:
    return [*CONTEXT, "--expect-boot-b", app]


def check_detail(report: dict[str, Any]) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == CHECK)
    return found


def with_table(path: Path, entries: list[Entry]) -> Path:
    flash = bytearray(path.read_bytes())
    place(flash, 0x8000, partition_table(entries))
    path.write_bytes(bytes(flash))
    return path


def read(
    tmp_path: Path,
    name: str,
    boot: tuple[int | None, int | None],
    ota_states: tuple[int, int] | None = None,
    **kwargs: Any,
) -> Path:
    """launcher_read, optionally with otadata entry states other than undefined."""
    path = launcher_read(tmp_path, name, boot=boot, **kwargs)
    if ota_states is not None:
        flash = bytearray(path.read_bytes())
        place(flash, 0xE000, otadata(boot, ota_states))
        path.write_bytes(bytes(flash))
    return path


def launch_pair(tmp_path: Path, **b_kwargs: Any) -> tuple[Path, Path]:
    """A read with MeshCore (app0) selected, then one after Bit Pirate was launched."""
    a = read(tmp_path, "a.bin", APP0_BOOTS)
    b = read(tmp_path, "b.bin", **{"boot": BITPIR_BOOTS, **b_kwargs})
    return a, b


# --- The expected app ---


def test_a_launch_of_the_expected_app_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = compare(capsys, *launch_pair(tmp_path), *expect("bitpir"))
    assert code == 0, text
    assert [c["name"] for c in report["checks"]] == EXPECTED_NAMES
    assert report["boot_slot"] == {"a": "app0", "b": "bitpir", "expected_b": "bitpir"}
    assert report["boot_slot_identical"] is False  # still reported, no longer required
    assert differing_regions(report) == ["partition:otadata"]
    assert f"PASS {CHECK}" in text


def test_strict_boot_slot_equality_stays_the_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = compare(capsys, *launch_pair(tmp_path), *CONTEXT)
    assert code == 1
    assert failed_conditions(report) == {"boot_slot_identical"}
    assert "expected_b" not in report["boot_slot"]
    assert [c["name"] for c in report["checks"]] == CHECK_NAMES


def test_an_unchanged_boot_app_passes_when_it_is_the_expected_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", boot=APP0_BOOTS)
    b = launcher_read(tmp_path, "b.bin", boot=APP0_BOOTS, mcdata=node_spiffs(msgs=b"later"))
    code, report, text = compare(capsys, a, b, *expect("app0"))
    assert code == 0, text
    assert report["boot_slot"] == {"a": "app0", "b": "app0", "expected_b": "app0"}


@pytest.mark.parametrize(
    ("b_boot", "expected", "detail"),
    [
        (BITPIR_BOOTS, "app0", "b's otadata selects bitpir, not app0"),
        (APP0_BOOTS, "bitpir", "b's otadata selects app0, not bitpir"),
    ],
)
def test_another_app_selected_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    b_boot: tuple[int, int | None],
    expected: str,
    detail: str,
) -> None:
    a = launcher_read(tmp_path, "a.bin", boot=APP0_BOOTS)
    b = launcher_read(tmp_path, "b.bin", boot=b_boot)
    code, report, text = compare(capsys, a, b, *expect(expected))
    assert code == 1
    assert failed_conditions(report) == {CHECK}
    assert check_detail(report) == detail
    assert f"FAIL {CHECK}: {detail}" in text


# --- Every unrelated check stays active ---


def changed_app(path: Path) -> None:
    flash = bytearray(path.read_bytes())
    place(flash, 0x350000, app_image(project="bit_pirate", version="v9.9.9"))
    path.write_bytes(bytes(flash))


@pytest.mark.parametrize(
    ("b_kwargs", "failed"),
    [
        ({"mcdata": node_spiffs(identity=other_identity())}, {"identity_identical"}),
        ({"mcdata": node_spiffs(corrupt="prefs")}, {"b_passes_verify"}),
        ({"guest": b""}, {"guest_filesystem_kept"}),
        ({"guest": None}, {"b_passes_verify", "code_identical"}),
        ({"app": True}, {"code_identical"}),
    ],
    ids=["identity-replaced", "resident-damaged", "guest-wiped", "guest-removed", "app-changed"],
)
def test_unrelated_failures_still_fail_with_the_option(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    b_kwargs: dict[str, Any],
    failed: set[str],
) -> None:
    app = b_kwargs.pop("app", False)
    a, b = launch_pair(tmp_path, **b_kwargs)
    if app:
        changed_app(b)
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert failed <= failed_conditions(report)
    assert CHECK not in failed_conditions(report)


def test_the_selected_app_must_still_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = launch_pair(tmp_path)
    flash = bytearray(b.read_bytes())
    flash[0x350000 + 300] ^= 0x01  # the selected app's image no longer checks out
    b.write_bytes(bytes(flash))
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert "boot_app_valid" in report["b"]["failed_checks"]
    assert {"b_passes_verify", "code_identical"} <= failed_conditions(report)


# --- otadata that does not select an app unambiguously fails closed ---


@pytest.mark.parametrize(
    ("boot", "states", "expected"),
    [
        ((None, None), (UNDEFINED, UNDEFINED), "app0"),
        ((1, 2), (INVALID, ABORTED), "app0"),
        ((1, None), (ABORTED, UNDEFINED), "app0"),
    ],
    ids=["erased", "invalid-and-aborted", "only-entry-aborted"],
)
def test_otadata_without_a_valid_entry_selects_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    boot: tuple[int | None, int | None],
    states: tuple[int, int],
    expected: str,
) -> None:
    # The bootloader would fall back to the first OTA slot (app0), but otadata selected
    # nothing: a fallback is not the expected selection.
    a = read(tmp_path, "a.bin", APP0_BOOTS)
    b = read(tmp_path, "b.bin", boot, ota_states=states)
    code, report, _ = compare(capsys, a, b, *expect(expected))
    assert code == 1
    assert CHECK in failed_conditions(report)
    assert check_detail(report) == "b's otadata has no valid entry, so it selects no app"


def test_a_bad_crc_on_the_only_entry_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", boot=APP0_BOOTS)
    b = launcher_read(tmp_path, "b.bin", boot=APP0_BOOTS)
    flash = bytearray(b.read_bytes())
    flash[0xE000 + 28] ^= 0xFF  # the CRC of the only entry
    b.write_bytes(bytes(flash))
    code, report, _ = compare(capsys, a, b, *expect("app0"))
    assert code == 1
    assert check_detail(report) == "b's otadata has no valid entry, so it selects no app"


@pytest.mark.parametrize("states", [(UNDEFINED, PENDING_VERIFY), (PENDING_VERIFY, PENDING_VERIFY)])
def test_a_selected_entry_pending_verification_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], states: tuple[int, int]
) -> None:
    # A rollback-enabled bootloader aborts a pending entry instead of booting it; the image
    # alone can't say which bootloader configuration will read it. Since #57 b's own verify
    # fails on it too: the app its boot_app_valid would have to check is open.
    code, report, _ = compare(capsys, *launch_pair(tmp_path, ota_states=states), *expect("bitpir"))
    assert code == 1
    assert failed_conditions(report) == {CHECK, "b_passes_verify"}
    assert report["b"]["failed_checks"] == ["boot_app_valid"]
    assert check_detail(report) == (
        "b's selected otadata entry is pending verification, which a rollback-enabled "
        "bootloader would abort"
    )


@pytest.mark.parametrize("state", [0, 2, UNDEFINED], ids=["new", "valid", "undefined"])
def test_other_valid_states_select_the_app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], state: int
) -> None:
    pair = launch_pair(tmp_path, ota_states=(UNDEFINED, state))
    code, _, text = compare(capsys, *pair, *expect("bitpir"))
    assert code == 0, text


@pytest.mark.parametrize(
    ("app", "detail"),
    [
        ("launcher", "launcher is not an OTA app partition in b"),
        ("mcdata", "mcdata is not an OTA app partition in b"),
        ("nope", "0 partitions labelled nope in b"),
    ],
)
def test_an_expected_app_that_is_not_an_ota_slot_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], app: str, detail: str
) -> None:
    code, report, _ = compare(capsys, *launch_pair(tmp_path), *expect(app))
    assert code == 1
    assert check_detail(report) == detail


def rewritten(entries: list[Entry], label: str, **changes: Any) -> list[Entry]:
    return [dataclasses.replace(e, **changes) if e.label == label else e for e in entries]


@pytest.mark.parametrize(
    ("entries", "detail"),
    [
        (
            [
                *LAUNCHER_ENTRIES[:2],
                Entry(1, 0x00, 0x790000, 0x2000, "ota2"),
                *LAUNCHER_ENTRIES[2:],
            ],
            "2 otadata partitions in b",
        ),
        (
            rewritten(LAUNCHER_ENTRIES, "otadata", subtype=0x01),
            "0 otadata partitions in b",
        ),
        (
            rewritten(LAUNCHER_ENTRIES, "bitpir", subtype=0x12),
            "b's OTA app slots are not ota_0 to ota_N without gaps or duplicates",
        ),
        (
            rewritten(LAUNCHER_ENTRIES, "bitpir", subtype=0x10),
            "b's OTA app slots are not ota_0 to ota_N without gaps or duplicates",
        ),
    ],
    ids=["two-otadata", "no-otadata", "slot-gap", "duplicate-slot"],
)
def test_an_ambiguous_layout_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], entries: list[Entry], detail: str
) -> None:
    a, b = launch_pair(tmp_path)
    with_table(b, entries)
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert CHECK in failed_conditions(report)
    assert check_detail(report) == detail


def test_a_duplicated_app_label_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Launcher's table rules allow repeated labels on OTA apps; which one is meant is open.
    a, b = launch_pair(tmp_path)
    with_table(b, [*LAUNCHER_ENTRIES, Entry(0, 0x12, 0x750000, 0x20000, "bitpir")])
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert check_detail(report) == "2 partitions labelled bitpir in b"


def test_an_otadata_partition_smaller_than_two_sectors_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ESP-IDF's bootloader refuses such an otadata outright (read_otadata fails, then reset),
    # even though its first entry would select bitpir here.
    a = read(tmp_path, "a.bin", APP0_BOOTS)
    b = read(tmp_path, "b.bin", (2, None))
    with_table(b, rewritten(LAUNCHER_ENTRIES, "otadata", size=0x1000))
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert check_detail(report) == "b's otadata partition is smaller than two 4 KiB sectors"


def test_an_unreadable_second_table_selects_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = launch_pair(tmp_path)
    flash = bytearray(b.read_bytes())
    flash[0x8000 : 0x8000 + 0xC00] = b"\x5a" * 0xC00
    b.write_bytes(bytes(flash))
    code, report, _ = compare(capsys, a, b, *expect("bitpir"))
    assert code == 1
    assert check_detail(report) == "b's partition table is unreadable"


# --- Usage ---


def test_the_library_refuses_an_expected_boot_app_without_a_context(tmp_path: Path) -> None:
    a, b = launch_pair(tmp_path)
    with pytest.raises(ValueError, match="needs a Launcher context"):
        image.compare(a.read_bytes(), b.read_bytes(), None, expect_boot_b="bitpir")


@pytest.mark.parametrize(
    "options",
    [["--expect-boot-b", "bitpir"], [*CONTEXT, "--expect-boot-b", "bad label"]],
    ids=["without-resident", "bad-label"],
)
def test_bad_expect_boot_arguments_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    a, b = launch_pair(tmp_path)
    try:
        code = main(["image", "compare", str(a), str(b), *options])
    except SystemExit as exit_info:
        code = int(exit_info.code or 0)
    assert code == 2
    assert capsys.readouterr().out == ""


# --- A4: an ambiguous guest filesystem is reported, fails where a known one is required,
# and nothing is ever formatted or erased to resolve it ---

AMBIGUOUS_GUEST = with_blocks(valid_guest_spiffs(), {0: littlefs_block(1)})


def test_an_ambiguous_guest_is_reported_by_compare_and_fails_a_required_filesystem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=AMBIGUOUS_GUEST)
    b = launcher_read(tmp_path, "b.bin", guest=AMBIGUOUS_GUEST)
    before = {p: p.read_bytes() for p in (a, b)}

    code, report, text = compare(capsys, a, b, *CONTEXT)  # reported, not judged
    assert code == 0, text
    assert report["a"]["guest_filesystem"] == report["b"]["guest_filesystem"] == "ambiguous"

    for required in ("littlefs", "spiffs"):
        code, report, _ = compare(capsys, a, b, *CONTEXT, "--guest-filesystem", required)
        assert code == 1
        for side in ("a", "b"):
            assert report[side]["failed_checks"] == ["guest_filesystem"]

    # Read-only: the ambiguity is left as it is, never resolved by writing anything.
    assert sorted(tmp_path.iterdir()) == sorted(before)
    assert all(path.read_bytes() == blob for path, blob in before.items())


def test_the_library_never_accepts_ambiguous_as_a_required_filesystem(tmp_path: Path) -> None:
    # The CLI's choices already exclude it; the library must not let it through either.
    blob = launcher_read(tmp_path, "a.bin", guest=AMBIGUOUS_GUEST).read_bytes()
    report = image.verify(
        blob, image_name="a.bin", resident="mcdata", guest="spiffs", guest_filesystem="ambiguous"
    )
    assert report["guest"]["filesystem"] == "ambiguous"
    assert [c["name"] for c in report["checks"] if not c["passed"]] == ["guest_filesystem"]
