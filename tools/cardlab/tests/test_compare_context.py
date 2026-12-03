"""``image compare`` with a Launcher context (issue #39).

Two reads of a Launcher layout whose guest holds LittleFS over residual SPIFFS block headers
(#37) used to fail compare even when only MeshCore's data had changed, because compare
verified each image without the resident/guest context that ``verify`` accepts. These tests
pin the context's behaviour, and that compare without it is exactly as before. All contents
are synthetic; the layout is the rehearsal device's, the bytes are not.
"""

from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    DEVICE_LINKS,
    LITTLEFS_OVER_RESIDUE,
    LITTLEFS_SUPERBLOCK,
    SPIFFS_SIZE,
    assert_no_nvs_secrets,
    assert_no_secrets,
    littlefs_block,
    node_spiffs,
    registry_nvs,
    residual_spiffs_headers,
    run,
    valid_guest_spiffs,
    with_blocks,
    write_image,
)

from cardlab.cli import main
from cardlab.ed25519 import expand_seed, public_key_from_expanded

from builders import Entry, app_image, place
from spiffs_builder import SpiffsBuilder

GUEST_ABOVE = 0x730000
GUEST_BELOW = 0x160000  # the free gap below MeshCore's app, so it overlaps nothing
CONTEXT = [
    *("--resident", "mcdata", "--resident-size", hex(SPIFFS_SIZE)),
    *("--guest", "spiffs", "--guest-size", hex(SPIFFS_SIZE)),
]
CHECK_NAMES = [
    "a_passes_verify",
    "b_passes_verify",
    "code_identical",
    "same_size",
    "boot_slot_identical",
    "data_partitions_usable_in_b",
    "guest_filesystem_kept",
    "identity_identical",
]
LEGACY_KEYS = [
    "version",
    "a",
    "b",
    "identical",
    "regions",
    "code_identical",
    "same_size",
    "boot_slot_identical",
    "data_partitions",
    "meshcore_files",
    "identity_identical",
    "passed",
]


def other_identity() -> bytes:
    expanded = expand_seed(bytes([0x22] * 32))
    return public_key_from_expanded(expanded) + expanded


def other_app_spiffs(
    text: bytes = b"other app " * 60, *, damaged: bool = False, size: int = SPIFFS_SIZE
) -> bytes:
    """Another app's SPIFFS volume, formatted for ``size``; ``damaged`` breaks a data page."""
    builder = SpiffsBuilder(size)
    pages = builder.add_file("/settings.txt", text)
    image = bytearray(builder.build())
    if damaged:
        image[pages[2] * 256] ^= 0x01
    return bytes(image).ljust(SPIFFS_SIZE, b"\xff")


def launcher_read(
    tmp_path: Path,
    name: str,
    *,
    mcdata: bytes | None = None,
    guest: bytes | None = LITTLEFS_OVER_RESIDUE,
    guest_offset: int = GUEST_ABOVE,
    other: bytes | None = None,
    boot: tuple[int | None, int | None] = (None, None),
) -> Path:
    """One read of the rehearsal's Launcher layout.

    Launcher; MeshCore (app0, ota_0) and its resident mcdata; Bit Pirate (bitpir, ota_1)
    and its guest partition spiffs; optionally another app's SPIFFS partition (vfs). Both OTA
    slots hold a valid app, so ``boot`` (otadata sequences) decides only which one boots.
    """
    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
        Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
    ]
    if guest is not None:
        entries.append(Entry(1, 0x82, guest_offset, SPIFFS_SIZE, "spiffs"))
    if other is not None:
        entries.append(Entry(1, 0x82, 0x750000, SPIFFS_SIZE, "vfs"))
    entries.sort(key=lambda e: e.offset)
    path = write_image(tmp_path, name, entries=entries, spiffs=None, ota=boot)
    flash = bytearray(path.read_bytes())
    place(flash, 0x9000, registry_nvs(DEVICE_LINKS))
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x350000, app_image(project="bit_pirate"))
    place(flash, 0x2E0000, mcdata if mcdata is not None else node_spiffs())
    if guest is not None:
        place(flash, guest_offset, guest.ljust(SPIFFS_SIZE, b"\xff"))
    if other is not None:
        place(flash, 0x750000, other)
    path.write_bytes(bytes(flash))
    return path


def compare(
    capsys: pytest.CaptureFixture[str], first: Path, second: Path, *options: str
) -> tuple[int, dict[str, Any], str]:
    return run(capsys, "image", "compare", str(first), str(second), *options)


def failed_conditions(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["passed"]}


def differing_regions(report: dict[str, Any]) -> list[str]:
    return [r["name"] for r in report["regions"] if not r["equal"]]


def resident_only_change(tmp_path: Path) -> tuple[Path, Path]:
    """Pre- and post-write reads: only the resident's data changed (rehearsal Stage 6)."""
    return (
        launcher_read(tmp_path, "a.bin", mcdata=node_spiffs(msgs=b"before")),
        launcher_read(tmp_path, "b.bin", mcdata=node_spiffs(msgs=b"after")),
    )


# --- The regression: valid mixed layouts ---


def test_without_context_a_valid_mixed_layout_pair_still_fails_as_documented(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = compare(capsys, *resident_only_change(tmp_path))
    assert code == 1
    for side in ("a", "b"):
        failed = set(report[side]["failed_checks"])
        assert "data_partition_spiffs_magic" in failed
        # Two SPIFFS-subtype partitions and no --resident: whose identity counts is open (#44).
        failed.remove("identity_partition_unambiguous")
        assert all(name.startswith("data_partition_spiffs_") for name in failed)
    assert report["identity_identical"] is None
    assert differing_regions(report) == ["partition:mcdata"]
    assert list(report) == LEGACY_KEYS


@pytest.mark.parametrize(
    "extra",
    [[], ["--guest-filesystem", "littlefs"]],
    ids=["layout-only", "with-guest-filesystem"],
)
def test_with_context_a_valid_mixed_layout_pair_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    code, report, text = compare(capsys, *resident_only_change(tmp_path), *CONTEXT, *extra)
    assert code == 0, text
    assert report["passed"] is True
    assert [c["name"] for c in report["checks"]] == CHECK_NAMES
    assert failed_conditions(report) == set()
    assert report["context"] == {
        "resident": "mcdata",
        "resident_size": "0x10000",
        "guest": "spiffs",
        "guest_size": "0x10000",
        "guest_filesystem": extra[1] if extra else None,
    }
    for side in ("a", "b"):
        assert report[side]["valid"] is True
        assert report[side]["guest_filesystem"] == "littlefs"
    assert report["data_partitions"] == [{"label": "mcdata", "usable_in_b": True}]
    assert {f["name"] for f in report["meshcore_files"] if not f["equal"]} == {"/msgs"}
    assert report["identity_identical"] is True
    assert report["boot_slot"] == {"a": "app0", "b": "app0"}
    assert differing_regions(report) == ["partition:mcdata"]
    assert_no_secrets(text)
    assert_no_nvs_secrets(text)


def test_a_guest_that_saved_data_is_reported_as_a_changed_region_not_judged_as_spiffs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin")
    saved = with_blocks(LITTLEFS_OVER_RESIDUE, {0: littlefs_block(3)})
    b = launcher_read(tmp_path, "b.bin", guest=saved)
    code, report, text = compare(capsys, a, b, *CONTEXT, "--guest-filesystem", "littlefs")
    assert code == 0, text
    assert differing_regions(report) == ["partition:spiffs"]
    assert report["meshcore_files"]
    assert all(f["equal"] for f in report["meshcore_files"])


def other_app_prefs(text: bytes) -> bytes:
    """Another app's volume holding a file whose name MeshCore also writes."""
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/prefs.json", text)
    return builder.build()


@pytest.mark.parametrize(
    ("a_other", "b_other"),
    [
        (other_app_prefs(b'{"mode":1}'), other_app_prefs(b'{"mode":2}')),
        (node_spiffs(), node_spiffs(identity=other_identity())),
    ],
    ids=["other-app-prefs-changed", "stale-meshcore-volume-with-another-identity"],
)
def test_with_context_meshcore_files_are_compared_in_the_resident_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], a_other: bytes, b_other: bytes
) -> None:
    a = launcher_read(tmp_path, "a.bin", other=a_other)
    b = launcher_read(tmp_path, "b.bin", other=b_other)
    code, report, text = compare(capsys, a, b, *CONTEXT)
    assert code == 0, text
    assert report["data_partitions"] == [
        {"label": "mcdata", "usable_in_b": True},
        {"label": "vfs", "usable_in_b": True},
    ]
    names = [f["name"] for f in report["meshcore_files"]]
    assert "/identity/_main.id" in names
    assert len(names) == len(set(names))
    assert all(f["equal"] for f in report["meshcore_files"])  # the resident is unchanged
    assert report["identity_identical"] is True


@pytest.mark.parametrize("options", [[], CONTEXT], ids=["standalone", "with-context"])
def test_a_firmware_change_fails_with_or_without_context(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    if options:
        a = launcher_read(tmp_path, "a.bin")
        b = launcher_read(tmp_path, "b.bin")
        flash = bytearray(b.read_bytes())
        place(flash, 0x170000, app_image(version="v0.6.0"))
        b.write_bytes(bytes(flash))
    else:
        a = write_image(tmp_path, "a.bin")
        b = write_image(tmp_path, "b.bin", app=app_image(version="v0.6.0"))
    code, report, _ = compare(capsys, a, b, *options)
    assert code == 1
    assert report["a"]["valid"] is report["b"]["valid"] is True
    assert report["code_identical"] is False
    assert differing_regions(report) == ["partition:app0"]
    if options:
        assert failed_conditions(report) == {"code_identical"}


def test_resident_context_alone_still_fails_closed_on_a_guest_over_residual_headers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Unchanged by #39: a data partition that is not the named guest is read as SPIFFS.
    a, b = resident_only_change(tmp_path)
    code, report, _ = compare(capsys, a, b, "--resident", "mcdata")
    assert code == 1
    assert "data_partition_spiffs_magic" in report["b"]["failed_checks"]
    assert "guest_filesystem" not in report["b"]


# --- The guest's filesystem must survive into the second read, even without
# --guest-filesystem: a guest wiped or replaced between the reads is not "kept" ---

GUEST_SAVED = with_blocks(LITTLEFS_OVER_RESIDUE, {0: littlefs_block(3)})
AMBIGUOUS_GUEST = with_blocks(valid_guest_spiffs(), {0: littlefs_block(1)})


@pytest.mark.parametrize(
    ("a_guest", "b_guest", "a_fs", "b_fs"),
    [
        (LITTLEFS_OVER_RESIDUE, b"", "littlefs", "erased"),
        (LITTLEFS_OVER_RESIDUE, b"\x00" * SPIFFS_SIZE, "littlefs", "unformatted"),
        (LITTLEFS_OVER_RESIDUE, valid_guest_spiffs(), "littlefs", "spiffs"),
        (valid_guest_spiffs(), b"", "spiffs", "erased"),
        (valid_guest_spiffs(), LITTLEFS_OVER_RESIDUE, "spiffs", "littlefs"),
        (AMBIGUOUS_GUEST, LITTLEFS_OVER_RESIDUE, "ambiguous", "littlefs"),
    ],
    ids=[
        "littlefs-wiped",
        "littlefs-zeroed",
        "littlefs-replaced-by-spiffs",
        "spiffs-wiped",
        "spiffs-replaced-by-littlefs",
        "ambiguous-changed",
    ],
)
def test_a_guest_filesystem_lost_between_the_reads_fails_its_own_check(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    a_guest: bytes,
    b_guest: bytes,
    a_fs: str,
    b_fs: str,
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=a_guest)
    b = launcher_read(tmp_path, "b.bin", guest=b_guest)
    code, report, text = compare(capsys, a, b, *CONTEXT)  # no --guest-filesystem
    assert code == 1
    assert report["a"]["valid"] is report["b"]["valid"] is True
    assert failed_conditions(report) == {"guest_filesystem_kept"}
    assert f"FAIL guest_filesystem_kept: a holds {a_fs}, b holds {b_fs}" in text


@pytest.mark.parametrize(
    ("a_guest", "b_guest"),
    [
        (residual_spiffs_headers(), LITTLEFS_OVER_RESIDUE),
        (b"", LITTLEFS_OVER_RESIDUE),
        (b"", valid_guest_spiffs()),
        (LITTLEFS_OVER_RESIDUE, GUEST_SAVED),
        (valid_guest_spiffs(), valid_guest_spiffs(b"profile=changed")),
        (residual_spiffs_headers(), b""),
    ],
    ids=[
        "first-save-over-residue",
        "first-save-littlefs-on-erased",
        "first-save-spiffs-on-erased",
        "littlefs-in-use",
        "spiffs-in-use",
        "unused-guest-erased",
    ],
)
def test_expected_guest_transitions_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], a_guest: bytes, b_guest: bytes
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=a_guest)
    b = launcher_read(tmp_path, "b.bin", guest=b_guest)
    code, report, text = compare(capsys, a, b, *CONTEXT)
    assert code == 0, text
    assert failed_conditions(report) == set()
    assert differing_regions(report) == ["partition:spiffs"]


def test_without_a_guest_there_is_no_guest_filesystem_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=LITTLEFS_SUPERBLOCK)
    b = launcher_read(tmp_path, "b.bin", guest=LITTLEFS_SUPERBLOCK)
    code, report, text = compare(capsys, a, b, "--resident", "mcdata")
    assert code == 0, text
    assert "guest_filesystem_kept" not in [c["name"] for c in report["checks"]]


# --- An unreadable first table: the checks list is still there with context ---


def unreadable_table_read(tmp_path: Path) -> Path:
    path = tmp_path / "noise.bin"
    path.write_bytes(b"\x5a" * (8 * 1024 * 1024))
    return path


def test_with_context_an_unreadable_first_table_still_lists_failed_checks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = launcher_read(tmp_path, "b.bin")
    code, report, text = compare(capsys, unreadable_table_read(tmp_path), b, *CONTEXT)
    assert code == 1
    assert report["passed"] is False
    assert report["error"].startswith("first image: ")
    assert [c["name"] for c in report["checks"]] == [
        "a_passes_verify",
        "b_passes_verify",
        "a_partition_table_readable",
    ]
    assert failed_conditions(report) == {"a_passes_verify", "a_partition_table_readable"}
    assert "FAIL a_partition_table_readable: first image: " in text


def test_without_context_an_unreadable_first_table_reports_as_before(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = launcher_read(tmp_path, "b.bin")
    code, report, _ = compare(capsys, unreadable_table_read(tmp_path), b)
    assert code == 1
    assert list(report) == ["version", "a", "b", "identical", "error", "passed"]


# --- Region-by-region report: the same names and results with or without context ---


@pytest.mark.parametrize(
    "b_kwargs",
    [
        {"mcdata": node_spiffs(msgs=b"after")},
        {"guest": with_blocks(LITTLEFS_OVER_RESIDUE, {0: littlefs_block(3)})},
        {"boot": (1, 2)},
        {"mcdata": node_spiffs(corrupt="prefs")},
    ],
    ids=["resident-changed", "guest-changed", "boot-slot-changed", "resident-damaged"],
)
def test_the_region_report_is_the_same_with_or_without_context(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], b_kwargs: dict[str, Any]
) -> None:
    a = launcher_read(tmp_path, "a.bin", boot=(1, None))
    b = launcher_read(tmp_path, "b.bin", **{"boot": (1, None), **b_kwargs})
    _, plain, _ = compare(capsys, a, b)
    _, with_context, _ = compare(capsys, a, b, *CONTEXT)
    for key in ("regions", "identical", "code_identical", "same_size", "boot_slot_identical"):
        assert with_context[key] == plain[key]


# --- Genuinely damaged filesystems still fail with context ---


@pytest.mark.parametrize(
    ("b_kwargs", "b_failed", "failed"),
    [
        (
            {"mcdata": node_spiffs(size=SPIFFS_SIZE // 2).ljust(SPIFFS_SIZE, b"\xff")},
            {"data_partition_mcdata_magic", "data_partition_mcdata_consistent"},
            {"b_passes_verify", "data_partitions_usable_in_b"},
        ),
        (
            {"mcdata": node_spiffs(corrupt="prefs")},
            {"data_partition_mcdata_consistent"},
            {"b_passes_verify"},
        ),
        (
            {"guest": residual_spiffs_headers()},
            {"guest_filesystem"},
            {"b_passes_verify", "guest_filesystem_kept"},
        ),
        (
            {"mcdata": node_spiffs(identity=other_identity())},
            set(),
            {"identity_identical"},
        ),
        (
            {"other": other_app_spiffs(damaged=True)},
            {"data_partition_vfs_consistent"},
            {"b_passes_verify"},
        ),
        (
            {"other": other_app_spiffs(size=SPIFFS_SIZE // 2)},
            {"data_partition_vfs_magic", "data_partition_vfs_consistent"},
            {"b_passes_verify", "data_partitions_usable_in_b"},
        ),
    ],
    ids=[
        "resident-bad-magic",
        "resident-damaged-file",
        "guest-no-longer-littlefs",
        "resident-identity-replaced",
        "other-spiffs-damaged-file",
        "other-spiffs-bad-magic",
    ],
)
def test_genuine_damage_in_the_second_read_still_fails_with_context(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    b_kwargs: dict[str, Any],
    b_failed: set[str],
    failed: set[str],
) -> None:
    a_kwargs: dict[str, Any] = {"other": other_app_spiffs()} if "other" in b_kwargs else {}
    a = launcher_read(tmp_path, "a.bin", **a_kwargs)
    b = launcher_read(tmp_path, "b.bin", **b_kwargs)
    code, report, text = compare(capsys, a, b, *CONTEXT, "--guest-filesystem", "littlefs")
    assert code == 1
    assert report["passed"] is False
    assert report["a"]["failed_checks"] == []
    assert set(report["b"]["failed_checks"]) == b_failed
    assert failed_conditions(report) == failed
    assert_no_secrets(text)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mcdata": node_spiffs(corrupt="prefs")},
        {"other": other_app_spiffs(damaged=True)},
        {"guest": residual_spiffs_headers()},
    ],
    ids=["resident-damaged-file", "other-spiffs-damaged-file", "guest-not-littlefs"],
)
def test_identically_damaged_reads_fail_with_context(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kwargs: dict[str, Any]
) -> None:
    a = launcher_read(tmp_path, "a.bin", **kwargs)
    b = launcher_read(tmp_path, "b.bin", **kwargs)
    code, report, _ = compare(capsys, a, b, *CONTEXT, "--guest-filesystem", "littlefs")
    assert code == 1
    assert report["identical"] is True
    assert {"a_passes_verify", "b_passes_verify"} <= failed_conditions(report)


# --- Context that does not fit the images fails, by verify's own checks ---


@pytest.mark.parametrize(
    ("options", "b_kwargs", "expected"),
    [
        (["--resident", "nope"], {}, {"resident_partition_present"}),
        (["--resident", "mcdata", "--guest", "nope"], {}, {"guest_partition_present"}),
        (["--resident", "mcdata", "--resident-size", "0x20000"], {}, {"resident_size"}),
        ([*CONTEXT[:4], "--guest", "spiffs", "--guest-size", "0x20000"], {}, {"guest_size"}),
        (
            CONTEXT,
            {"guest_offset": GUEST_BELOW},
            {
                "resident_first_spiffs_in_table_order",
                "resident_lowest_spiffs_offset",
                "guest_above_resident",
            },
        ),
    ],
    ids=[
        "missing-resident",
        "missing-guest",
        "wrong-resident-size",
        "wrong-guest-size",
        "resident-not-first-and-lowest",
    ],
)
def test_context_that_fits_neither_read_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    options: list[str],
    b_kwargs: dict[str, Any],
    expected: set[str],
) -> None:
    a = launcher_read(tmp_path, "a.bin", **b_kwargs)
    b = launcher_read(tmp_path, "b.bin", **b_kwargs)
    code, report, _ = compare(capsys, a, b, *options)
    assert code == 1
    for side in ("a", "b"):
        assert expected <= set(report[side]["failed_checks"])
    assert {"a_passes_verify", "b_passes_verify"} <= failed_conditions(report)


def test_launcher_context_on_standalone_reads_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = write_image(tmp_path, "a.bin")
    b = write_image(tmp_path, "b.bin")
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert "resident_partition_present" in report["a"]["failed_checks"]
    assert report["identity_identical"] is None
    assert "identity_identical" in failed_conditions(report)


def test_context_that_fits_only_the_first_read_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin")
    b = launcher_read(tmp_path, "b.bin", guest=None)
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert report["a"]["failed_checks"] == []
    assert "guest_partition_present" in report["b"]["failed_checks"]
    assert report["b"]["guest_filesystem"] is None


# --- Boot selection: still a failure, but its own, apart from verification ---


def test_a_boot_slot_change_fails_as_its_own_check_with_both_reads_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Under Launcher every app launch rewrites otadata; the policy is unchanged (see #39).
    a = launcher_read(tmp_path, "a.bin", boot=(1, None))
    b = launcher_read(tmp_path, "b.bin", boot=(1, 2))
    code, report, text = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert failed_conditions(report) == {"boot_slot_identical"}
    assert report["boot_slot"] == {"a": "app0", "b": "bitpir"}
    boot_check = next(c for c in report["checks"] if c["name"] == "boot_slot_identical")
    assert boot_check["detail"] == "a boots app0, b boots bitpir"
    assert "FAIL boot_slot_identical: a boots app0, b boots bitpir" in text
    assert differing_regions(report) == ["partition:otadata"]


# --- Backward compatibility: no options, the same report as before ---


@pytest.mark.parametrize("layout", ["standalone", "launcher"])
def test_without_context_the_report_has_exactly_the_legacy_fields(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], layout: str
) -> None:
    if layout == "standalone":
        a, b = write_image(tmp_path, "a.bin"), write_image(tmp_path, "b.bin")
    else:
        a, b = resident_only_change(tmp_path)
    _, report, text = compare(capsys, a, b)
    assert list(report) == LEGACY_KEYS
    for side in ("a", "b"):
        assert list(report[side]) == ["bytes", "sha256", "valid", "failed_checks"]
    assert "PASS " not in text


@pytest.mark.parametrize(
    "options",
    [
        ["--guest", "spiffs"],
        ["--resident-size", "0x10000"],
        ["--resident", "mcdata", "--guest-size", "0x10000"],
        ["--resident", "mcdata", "--guest-filesystem", "littlefs"],
        ["--resident", "mcdata", "--guest", "mcdata"],
        ["--resident", "spiffs"],
        ["--resident", "mcdata", "--guest", "bad label"],
        ["--resident", "mcdata", "--guest", "spiffs", "--guest-filesystem", "fat"],
    ],
    ids=[
        "guest-alone",
        "resident-size-alone",
        "guest-size-without-guest",
        "guest-filesystem-without-guest",
        "guest-is-resident",
        "resident-labelled-spiffs",
        "bad-label",
        "unknown-guest-filesystem",
    ],
)
def test_bad_context_options_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    a, b = resident_only_change(tmp_path)
    try:
        code = main(["image", "compare", str(a), str(b), *options])
    except SystemExit as exit_info:
        code = int(exit_info.code or 0)
    assert code == 2
    assert capsys.readouterr().out == ""
