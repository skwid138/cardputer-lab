"""``image verify --baseline``: an image that holds no MeshCore identity (#9).

A development unit's factory or as-found read carries no MeshCore identity, so the MeshCore
path (``image verify`` without ``--baseline``) refuses it, as it must. The baseline mode is
selected explicitly and makes only the integrity checks the MeshCore path also makes, under
the same names, and it requires that no SPIFFS-subtype partition holds MeshCore's identity
file, so a MeshCore image can never pass as a baseline. These tests pin both directions; the
MeshCore path's own tests are unchanged. All contents are synthetic.
"""

import hashlib
import struct
from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    FAKE_EXPANDED,
    FAKE_PUBLIC,
    LITTLEFS_SUPERBLOCK,
    SPIFFS_SIZE,
    assert_no_secrets,
    node_spiffs,
    run,
    write_image,
)
from test_compare_context import launcher_read

from builders import (
    FLASH_SIZE,
    TABLE_OFFSET,
    Entry,
    ImageSpec,
    app_image,
    bootloader_image,
    default_8mb_entries,
    esp_image,
    partition_table,
    place,
)
from spiffs_builder import SpiffsBuilder

IDENTITY_NAME = b"/identity/_main.id"
IDENTITY_LEAF = b"_main.id"
LFS_BLOCK = 4096


def littlefs_block(revision: int, entries: list[tuple[int, int, bytes]]) -> bytes:
    """One littlefs v2 metadata block laid out as littlefs's SPEC.md describes it (v2.11.3,
    commit 6cb4e865, "Directories / Metadata pairs" and "Metadata tags"): a revision count
    (little-endian), then per entry a 32-bit tag stored big-endian and XORed with the previous
    tag (the first with 0xffffffff), followed by the tag's data. A tag packs a valid bit (0),
    an 11-bit type, a 10-bit id and a 10-bit length. The CRC tag that ends a commit is left
    out: it holds no name, and nothing here checks it."""
    block = bytearray(struct.pack("<I", revision))
    previous = 0xFFFFFFFF
    for type3, tag_id, data in entries:
        tag = (type3 << 20) | (tag_id << 10) | len(data)
        block += struct.pack(">I", tag ^ previous) + data
        previous = tag
    return bytes(block).ljust(LFS_BLOCK, b"\xff")


def littlefs_identity_volume(*, deleted: bool = False) -> bytes:
    """A LittleFS volume holding MeshCore's /identity/_main.id, as littlefs stores a file in a
    directory (SPEC.md v2.11.3, the LFS_TYPE_NAME, _DIR, _REG, _DIRSTRUCT and _INLINESTRUCT
    sections). The root's metadata pair (blocks 0 and 1) holds the superblock entry, then the
    directory: a name tag of type DIR whose data is "identity" alone, and a dir-struct tag
    pointing at the directory's own pair (blocks 2 and 3). That pair holds the file: a name
    tag of type REG whose data is "_main.id" alone, and its 96 bytes inline. No tag holds a
    path, so the full path never occurs on flash. ``deleted`` appends a delete tag: the name
    tag stays in the block's log until littlefs compacts it. MeshCore creates the directory
    when it saves the file (IdentityStore::save opens the path with create set, MeshCore
    81dbae5)."""
    config = struct.pack(
        "<6I", 0x00020000, LFS_BLOCK, SPIFFS_SIZE // LFS_BLOCK, 255, 2**31 - 1, 1022
    )
    root = littlefs_block(
        1,
        [
            (0x0FF, 0, b"littlefs"),  # LFS_TYPE_SUPERBLOCK: the magic, at offset 8
            (0x201, 0, config),  # its inline struct: version and configuration
            (0x401, 1, b""),  # LFS_TYPE_CREATE
            (0x002, 1, b"identity"),  # LFS_TYPE_DIR: the directory's own name only
            (0x200, 1, struct.pack("<II", 2, 3)),  # LFS_TYPE_DIRSTRUCT: its metadata pair
        ],
    )
    entries = [
        (0x401, 0, b""),
        (0x001, 0, IDENTITY_LEAF),  # LFS_TYPE_REG: the file's own name only
        (0x201, 0, FAKE_PUBLIC + FAKE_EXPANDED),  # LFS_TYPE_INLINESTRUCT: its 96 bytes
    ]
    if deleted:
        entries.append((0x4FF, 0, b""))  # LFS_TYPE_DELETE
    directory = littlefs_block(1, entries)
    return (root + b"\xff" * LFS_BLOCK + directory).ljust(SPIFFS_SIZE, b"\xff")


def other_spiffs() -> bytes:
    """A readable SPIFFS volume of some other firmware: no MeshCore files."""
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/config.json", b'{"brightness": 3}')
    builder.add_file("/www/index.html", b"<p>demo</p>" * 30)
    return builder.build()


# What a factory or as-found data partition may hold. None of it is MeshCore's.
KINDS = ["erased", "littlefs", "other-spiffs", "unformatted"]


def data_bytes(kind: str) -> bytes:
    match kind:
        case "erased":
            data = b""
        case "littlefs":
            data = LITTLEFS_SUPERBLOCK
        case "other-spiffs":
            data = other_spiffs()
        case _:
            data = bytes(range(256)) * 16
    return data.ljust(SPIFFS_SIZE, b"\xff")


def sums_for(image: Path, name: str | None = None) -> Path:
    sums = image.parent / "SHA256SUMS"
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    sums.write_text(f"{digest}  {name or image.name}\n")
    return sums


def factory_ota_image(tmp_path: Path, kind: str = "erased") -> Path:
    """arduino-esp32's default 8 MB layout (two OTA slots, one SPIFFS-subtype partition)."""
    return write_image(
        tmp_path, entries=default_8mb_entries(spiffs_size=SPIFFS_SIZE), spiffs=data_bytes(kind)
    )


FACTORY_APP_ENTRIES = [
    Entry(1, 0x02, 0x9000, 0x6000, "nvs"),
    Entry(1, 0x01, 0xF000, 0x1000, "phy_init"),
    Entry(0, 0x00, 0x10000, 0x300000, "factory"),
    Entry(1, 0x81, 0x310000, 0x4E0000, "ffat"),  # the last 64 KiB stay unpartitioned
]


def factory_app_image(tmp_path: Path, name: str = "flash.bin") -> Path:
    """A factory app and a FAT data partition: no otadata, no SPIFFS-subtype partition."""
    flash = bytearray(b"\xff" * FLASH_SIZE)
    place(flash, 0x0, bootloader_image())
    place(flash, TABLE_OFFSET, partition_table(FACTORY_APP_ENTRIES))
    place(flash, 0x10000, app_image(project="factory_demo"))
    path = tmp_path / name
    path.write_bytes(bytes(flash))
    return path


def baseline(
    capsys: pytest.CaptureFixture[str], image: Path, *options: str
) -> tuple[int, dict[str, Any], str]:
    return run(
        capsys,
        "image",
        "verify",
        str(image),
        "--sha256sums",
        str(sums_for(image)),
        "--baseline",
        *options,
    )


def meshcore_verify(
    capsys: pytest.CaptureFixture[str], image: Path, *options: str
) -> tuple[int, dict[str, Any], str]:
    return run(
        capsys, "image", "verify", str(image), "--sha256sums", str(sums_for(image)), *options
    )


def failed(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["passed"]}


def verdicts(report: dict[str, Any]) -> dict[str, bool]:
    return {c["name"]: c["passed"] for c in report["checks"]}


# --- what a baseline is ---


@pytest.mark.parametrize("kind", KINDS)
def test_a_factory_image_without_meshcore_passes_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    code, report, text = baseline(capsys, factory_ota_image(tmp_path, kind))
    assert code == 0, text
    assert report["version"] == 1
    assert report["mode"] == "baseline"
    assert report["passed"] is True
    assert "meshcore" not in report
    expected = "spiffs" if kind == "other-spiffs" else kind
    assert report["data_partitions"] == [
        {"label": "spiffs", "filesystem": expected, "meshcore_identity": False}
    ]
    assert verdicts(report) == {
        "image_size_8mib": True,
        "image_sha256_matches_sums": True,
        "bootloader_valid": True,
        "bootloader_chip_esp32s3": True,
        "partition_table_valid": True,
        "boot_app_valid": True,
        "boot_app_chip_esp32s3": True,
        "meshcore_identity_absent": True,
    }
    assert report["boot_selection"]["partition"] == "app0"


def test_a_factory_app_layout_without_spiffs_passes_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = baseline(capsys, factory_app_image(tmp_path))
    assert code == 0, text
    assert report["data_partitions"] == []
    assert report["boot_selection"]["status"] == "default"
    assert report["boot_app"]["partition"] == "factory"
    assert report["boot_app"]["project"] == "factory_demo"


def test_a_launcher_layout_without_meshcore_passes_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The as-found unit may run Launcher with other firmware: no partition holds an identity.
    image = launcher_read(tmp_path, "flash.bin", mcdata=other_spiffs(), guest=LITTLEFS_SUPERBLOCK)
    code, report, text = baseline(capsys, image)
    assert code == 0, text
    assert [p["label"] for p in report["data_partitions"]] == ["mcdata", "spiffs"]


# --- the MeshCore path still refuses every such image ---


@pytest.mark.parametrize("kind", KINDS)
def test_the_meshcore_path_still_refuses_a_factory_image(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    code, report, _ = meshcore_verify(capsys, factory_ota_image(tmp_path, kind))
    assert code == 1
    assert "meshcore_identity_present" in failed(report)
    assert "mode" not in report


def test_the_meshcore_path_still_refuses_a_factory_app_layout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = meshcore_verify(capsys, factory_app_image(tmp_path))
    assert code == 1
    assert failed(report) == {"meshcore_identity_present"}


def test_the_launcher_path_still_refuses_a_launcher_layout_without_meshcore(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_read(tmp_path, "flash.bin", mcdata=other_spiffs(), guest=LITTLEFS_SUPERBLOCK)
    code, report, _ = meshcore_verify(
        capsys, image, "--resident", "mcdata", "--guest", "spiffs", "--guest-filesystem", "littlefs"
    )
    assert code == 1
    assert {"meshcore_identity_present", "meshcore_identity_in_resident"} <= failed(report)


# --- a MeshCore image is never a baseline ---


def test_a_standalone_meshcore_image_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = baseline(capsys, write_image(tmp_path))
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    check = next(c for c in report["checks"] if c["name"] == "meshcore_identity_absent")
    assert "spiffs" in check["detail"]
    assert "without --baseline" in check["detail"]
    assert report["data_partitions"][0]["meshcore_identity"] is True
    assert "meshcore" not in report
    assert_no_secrets(text)


def test_a_launcher_meshcore_image_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_read(tmp_path, "flash.bin", guest=LITTLEFS_SUPERBLOCK)
    code, report, text = baseline(capsys, image)
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    assert [p["meshcore_identity"] for p in report["data_partitions"]] == [True, False]
    assert_no_secrets(text)


def test_a_meshcore_identity_in_a_later_spiffs_partition_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Every SPIFFS-subtype partition is searched, not only the first.
    image = launcher_read(tmp_path, "flash.bin", mcdata=other_spiffs(), guest=node_spiffs())
    code, report, _ = baseline(capsys, image)
    assert code == 1
    assert [p["meshcore_identity"] for p in report["data_partitions"]] == [False, True]


@pytest.mark.parametrize(
    "offset", [0, 0x1234, SPIFFS_SIZE - len(IDENTITY_NAME)], ids=["start", "middle", "end"]
)
def test_an_identity_name_in_unreadable_data_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], offset: int
) -> None:
    # A damaged or residual MeshCore volume: not readable as SPIFFS, but the identity file's
    # name is still in its bytes (SPIFFS keeps a file's whole name in its object header).
    data = bytearray(data_bytes("unformatted"))
    data[offset : offset + len(IDENTITY_NAME)] = IDENTITY_NAME
    image = write_image(
        tmp_path, entries=default_8mb_entries(spiffs_size=SPIFFS_SIZE), spiffs=bytes(data)
    )
    code, report, _ = baseline(capsys, image)
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    assert report["data_partitions"][0]["filesystem"] == "unformatted"


def test_the_littlefs_fixture_stores_one_name_per_directory_level() -> None:
    # The shape the next tests rely on: the names apart, never the path; recognised as
    # LittleFS by its superblock (the first tag decodes to SUPERBLOCK, id 0, length 8).
    volume = littlefs_identity_volume()
    assert IDENTITY_NAME not in volume
    assert volume.count(b"identity") == 1
    assert volume.count(IDENTITY_LEAF) == 1
    assert volume[8:16] == b"littlefs"
    assert struct.unpack(">I", volume[4:8])[0] ^ 0xFFFFFFFF == (0x0FF << 20) | 8


@pytest.mark.parametrize("deleted", [False, True], ids=["live", "deleted"])
def test_a_littlefs_stored_identity_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], deleted: bool
) -> None:
    # Review S1: a MeshCore build that keeps its data on LittleFS in spiffs (this repo's
    # catalog lists one for the Cardputer ADV) stores the directory and the file name apart.
    image = write_image(tmp_path, spiffs=littlefs_identity_volume(deleted=deleted))
    code, report, text = baseline(capsys, image)
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    assert report["data_partitions"] == [
        {"label": "spiffs", "filesystem": "littlefs", "meshcore_identity": True}
    ]
    assert report["identity_search"]["found_in"] == ["spiffs"]
    assert_no_secrets(text)


# The data-type partitions of each fixture layout, in table order.
OTA_DATA = ["nvs", "otadata", "spiffs", "coredump"]
FACTORY_DATA = ["nvs", "phy_init", "ffat"]


@pytest.mark.parametrize(
    ("layout", "offset", "label", "name"),
    [
        ("ota", 0x9800, "nvs", IDENTITY_NAME),
        ("ota", 0x9800, "nvs", IDENTITY_LEAF),
        ("ota", 0x7F8000, "coredump", IDENTITY_LEAF),
        ("factory", 0xF800, "phy_init", IDENTITY_LEAF),
        ("factory", 0x320000, "ffat", IDENTITY_NAME),
        ("factory", 0x7F0000 - len(IDENTITY_LEAF), "ffat", IDENTITY_LEAF),
    ],
    ids=["nvs-path", "nvs-leaf", "coredump", "phy_init", "ffat-path", "ffat-end"],
)
def test_an_identity_name_in_any_data_partition_fails_as_a_baseline(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    layout: str,
    offset: int,
    label: str,
    name: bytes,
) -> None:
    # Review N3: a filesystem holding MeshCore's data is on a data-type partition, but not
    # always one of the SPIFFS subtype, so every data partition is searched.
    path = factory_ota_image(tmp_path) if layout == "ota" else factory_app_image(tmp_path)
    flash = bytearray(path.read_bytes())
    place(flash, offset, name)
    path.write_bytes(bytes(flash))
    code, report, _ = baseline(capsys, path)
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    assert report["identity_search"]["found_in"] == [label]
    check = next(c for c in report["checks"] if c["name"] == "meshcore_identity_absent")
    assert label in check["detail"]


def test_a_meshcore_volume_in_a_fat_subtype_partition_fails_as_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The review's probe B: an intact MeshCore SPIFFS volume whose table entry says FAT.
    entries = [
        Entry(e.type, 0x81 if e.subtype == 0x82 else e.subtype, e.offset, e.size, e.label)
        for e in default_8mb_entries(spiffs_size=SPIFFS_SIZE)
    ]
    code, report, _ = baseline(capsys, write_image(tmp_path, entries=entries))
    assert code == 1
    assert failed(report) == {"meshcore_identity_absent"}
    assert report["data_partitions"] == []  # no SPIFFS-subtype partition is left to classify
    assert report["identity_search"]["found_in"] == ["spiffs"]


def test_an_identity_name_outside_data_partitions_is_not_searched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # App partitions are not searched: an app's code can hold the name as a literal (MeshCore
    # 81dbae5's companion_radio DataStore.cpp has "/_main.id"), so an app slot could match
    # with no identity stored. Unpartitioned flash isn't searched either. Both limits are
    # documented: every baseline image is still treated as private.
    path = factory_app_image(tmp_path)
    flash = bytearray(path.read_bytes())
    place(flash, 0x210000, IDENTITY_NAME)  # inside the factory app partition
    place(flash, 0x7F8000, IDENTITY_NAME)  # unpartitioned tail
    path.write_bytes(bytes(flash))
    code, report, text = baseline(capsys, path)
    assert code == 0, text
    assert report["identity_search"] == {
        "name": "_main.id",
        "partitions": FACTORY_DATA,
        "found_in": [],
    }


def test_the_report_says_what_the_identity_search_covered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Review N2: meshcore_identity_absent is a name search in the data partitions, and the
    # report and the summary line say so, so it is not read as "no key bytes anywhere".
    code, report, text = baseline(capsys, factory_ota_image(tmp_path))
    assert code == 0, text
    assert report["identity_search"] == {"name": "_main.id", "partitions": OTA_DATA, "found_in": []}
    line = next(x for x in text.splitlines() if x.startswith("PASS meshcore_identity_absent"))
    assert "_main.id" in line
    assert "data partitions" in line
    assert "not searched" in line


# --- integrity: the same checks as the MeshCore path ---


def corrupt(path: Path, how: str) -> None:
    flash = bytearray(path.read_bytes())
    match how:
        case "bootloader":
            flash[0x40] ^= 0xFF
        case "bootloader-chip":
            place(flash, 0x0, esp_image(ImageSpec(segments=[(0x3FCD0000, b"bl" * 64)], chip_id=0)))
        case "table-md5":
            flash[TABLE_OFFSET + 4] ^= 0x01
        case "boot-app":
            flash[0x10000 + 0x200] ^= 0xFF
        case "boot-app-chip":
            other_chip = esp_image(ImageSpec(segments=[(0x3C000020, b"app" * 100)], chip_id=5))
            place(flash, 0x10000, other_chip)
        case "two-otadata":
            entries = [*default_8mb_entries(spiffs_size=SPIFFS_SIZE)]
            entries.insert(2, Entry(1, 0x00, 0x7E0000, 0x2000, "otadata2"))
            entries.sort(key=lambda e: e.offset)
            place(flash, TABLE_OFFSET, partition_table(entries))
    path.write_bytes(bytes(flash))


INTEGRITY = {
    "bootloader": "bootloader_valid",
    "bootloader-chip": "bootloader_chip_esp32s3",
    "table-md5": "partition_table_valid",
    "boot-app": "boot_app_valid",
    "boot-app-chip": "boot_app_chip_esp32s3",
    "two-otadata": "boot_app_valid",
}


@pytest.mark.parametrize("how", sorted(INTEGRITY))
def test_an_integrity_failure_fails_the_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], how: str
) -> None:
    image = factory_ota_image(tmp_path)
    corrupt(image, how)
    code, report, _ = baseline(capsys, image)
    assert code == 1
    assert INTEGRITY[how] in failed(report)


def test_a_changed_image_fails_its_checksum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = factory_ota_image(tmp_path)
    sums = sums_for(image)
    flash = bytearray(image.read_bytes())
    flash[0x7F8000] ^= 0x01  # inside coredump: only the checksum notices
    image.write_bytes(bytes(flash))
    code, report, _ = run(
        capsys, "image", "verify", str(image), "--sha256sums", str(sums), "--baseline"
    )
    assert code == 1
    assert failed(report) == {"image_sha256_matches_sums"}
    assert report["image"]["sha256_matches_sums"] is False


def test_a_checksum_file_without_this_image_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = factory_ota_image(tmp_path)
    sums = sums_for(image, name="other.bin")
    code, report, _ = run(
        capsys, "image", "verify", str(image), "--sha256sums", str(sums), "--baseline"
    )
    assert code == 1
    check = next(c for c in report["checks"] if c["name"] == "image_sha256_matches_sums")
    assert check["detail"] == "no entry for this file"


def test_a_short_image_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    image = factory_ota_image(tmp_path)
    image.write_bytes(image.read_bytes()[: FLASH_SIZE // 2])
    code, report, _ = baseline(capsys, image)
    assert code == 1
    assert "image_size_8mib" in failed(report)


def test_an_unreadable_table_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    image = factory_ota_image(tmp_path)
    flash = bytearray(image.read_bytes())
    flash[TABLE_OFFSET : TABLE_OFFSET + 0xC00] = b"\x00" * 0xC00
    image.write_bytes(bytes(flash))
    code, report, _ = baseline(capsys, image)
    assert code == 1
    assert "partition_table_readable" in failed(report)
    assert report["mode"] == "baseline"


# --- lockstep: the checks both modes make give the same verdicts ---


@pytest.mark.parametrize("how", [None, *sorted(INTEGRITY)])
@pytest.mark.parametrize("meshcore", [False, True], ids=["factory", "meshcore"])
def test_both_modes_judge_the_shared_checks_alike(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], how: str | None, meshcore: bool
) -> None:
    image = write_image(tmp_path) if meshcore else factory_ota_image(tmp_path)
    if how is not None:
        corrupt(image, how)
    _, plain, _ = meshcore_verify(capsys, image)
    _, base, _ = baseline(capsys, image)
    shared = verdicts(base).keys() - {"meshcore_identity_absent"}
    assert shared <= verdicts(plain).keys()
    assert {n: verdicts(plain)[n] for n in shared} == {n: verdicts(base)[n] for n in shared}
    for key in ("image", "bootloader", "partition_table", "apps", "boot_selection"):
        assert plain.get(key) == base.get(key), key
    # And the identity check is exactly the converse of the MeshCore path's presence check.
    if how is None:
        assert verdicts(base)["meshcore_identity_absent"] is not meshcore
        assert ("meshcore_identity_present" in failed(plain)) is not meshcore


# --- an explicit, exclusive mode ---


def test_baseline_needs_a_checksum_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, report, text = run(
        capsys, "image", "verify", str(factory_ota_image(tmp_path)), "--baseline"
    )
    assert code == 2
    assert report == {}
    assert "--baseline needs --sha256sums" in text


@pytest.mark.parametrize(
    "options",
    [
        # Each alone, so each exclusion is tested on its own; then a complete MeshCore context.
        ["--expect-pubkey-prefix", "1a2b"],
        ["--resident", "mcdata"],
        ["--resident-size", "0x10000"],
        ["--guest", "spiffs"],
        ["--guest-size", "0x10000"],
        ["--guest-filesystem", "littlefs"],
        ["--guest-sha256", "0" * 64],
        ["--deleting", "bitpir"],
        ["--deleting-spiffs-link", "none"],
        ["--deleting-spiffs-link", "spiffs"],
        ["--deleted", "bitpir"],
        ["--identity-source", "OTHER"],
        ["--identity-source-partition", "spiffs"],
        ["--resident", "mcdata", "--guest", "spiffs", "--guest-filesystem", "littlefs"],
    ],
    ids=lambda o: (
        "+".join(x for x in o if x.startswith("--")) + ("=" + o[1] if len(o) == 2 else "")
    ),
)
def test_baseline_refuses_every_meshcore_option(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    other = write_image(tmp_path, "other.bin")
    options = [str(other) if o == "OTHER" else o for o in options]
    code, report, text = baseline(capsys, factory_ota_image(tmp_path), *options)
    assert code == 2
    assert report == {}
    assert "--baseline" in text


def test_the_meshcore_report_is_unchanged_by_the_new_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The MeshCore path's report has no "mode" key: only a baseline report says what it is.
    code, report, _ = meshcore_verify(capsys, write_image(tmp_path))
    assert code == 0
    assert "mode" not in report
    assert report["meshcore"]["identity"]["present"] is True
