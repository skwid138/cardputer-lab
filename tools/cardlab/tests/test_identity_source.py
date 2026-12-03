"""``image verify --identity-source``: the identity file compared byte for byte (#49).

The migration's acceptance needs the complete 96-byte MeshCore identity file in the
device's resident partition to equal the one in the authoritative source image (P1), at
several checkpoints. The comparison reports only equal or not, plus allow-listed metadata
(partition labels, sizes, presence), and fails closed on anything it can't establish. All
contents are synthetic; no output may carry identity bytes or anything derived from them.
"""

import base64
import hashlib
from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    FAKE_EXPANDED,
    FAKE_PUBLIC,
    GUEST,
    LITTLEFS_SUPERBLOCK,
    SPIFFS_SIZE,
    check_guest,
    device_image,
    failed_checks,
    layout_image,
    node_spiffs,
    resident,
    run,
    spiffs_without_identity,
    write_image,
)
from test_compare_context import other_identity

from builders import Entry, default_8mb_entries, place
from spiffs_builder import SpiffsBuilder

CHECK = "identity_matches_source"
IDENTITY = FAKE_PUBLIC + FAKE_EXPANDED


def flipped(identity: bytes, position: int) -> bytes:
    out = bytearray(identity)
    out[position] ^= 0x01
    return bytes(out)


# Every identity any test writes; none of them may appear in any output, in any encoding.
IDENTITIES = [IDENTITY, other_identity(), *(flipped(IDENTITY, i) for i in (0, 31, 32, 95))]


def assert_no_identity_material(text: str) -> None:
    for identity in IDENTITIES:
        digest = hashlib.sha256(identity).digest()
        for blob in (identity, identity[:32], identity[32:], identity[32:64], digest):
            for encoded in (
                blob.hex(),
                blob.hex().upper(),
                base64.b64encode(blob).decode(),
                base64.urlsafe_b64encode(blob).decode().rstrip("="),
            ):
                assert encoded not in text
        assert hashlib.md5(identity).hexdigest() not in text
        assert hashlib.sha1(identity).hexdigest() not in text


def source_image(tmp_path: Path, spiffs: bytes | None = None, name: str = "p1.bin") -> Path:
    """A standalone read like P1: one SPIFFS partition, labelled spiffs."""
    return write_image(tmp_path, name, spiffs=spiffs if spiffs is not None else node_spiffs())


def target_image(tmp_path: Path, mcdata: bytes | None = None) -> Path:
    """A Launcher read after the migration: the identity in mcdata, a guest above it."""
    path = device_image(tmp_path, guest=GUEST)
    if mcdata is not None:
        flash = bytearray(path.read_bytes())
        place(flash, 0x2E0000, mcdata)
        path.write_bytes(bytes(flash))
    return path


def verify(
    capsys: pytest.CaptureFixture[str], image: Path, source: Path, *options: str
) -> tuple[int, dict[str, Any], str]:
    code, report, text = run(
        capsys, "image", "verify", str(image), "--identity-source", str(source), *options
    )
    assert_no_identity_material(text)
    return code, report, text


def detail(report: dict[str, Any]) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == CHECK)
    return found


# --- Equal ---


@pytest.mark.parametrize("extra", [[], ["--identity-source-partition", "spiffs"]])
def test_the_same_identity_file_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    source, image = source_image(tmp_path), target_image(tmp_path)
    before = {p: p.read_bytes() for p in (source, image)}
    code, report, text = verify(capsys, image, source, *check_guest(), *extra)
    assert code == 0, text
    assert report["identity_source"] == {
        "partition": "mcdata",
        "present": True,
        "size": 96,
        "source_partition": "spiffs",
        "source_present": True,
        "source_size": 96,
        "equal": True,
    }
    assert f"PASS {CHECK}" in text
    # Read-only: nothing written beside the inputs, and the inputs are unchanged.
    assert sorted(tmp_path.iterdir()) == sorted(before)
    assert all(path.read_bytes() == blob for path, blob in before.items())


def test_a_standalone_image_is_compared_in_its_only_spiffs_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = source_image(tmp_path)
    image = write_image(tmp_path, "restored.bin")
    code, report, text = verify(capsys, image, source)
    assert code == 0, text
    assert report["identity_source"]["partition"] == "spiffs"
    assert report["identity_source"]["equal"] is True


# --- Not equal ---


@pytest.mark.parametrize("position", [0, 31, 32, 95])
def test_one_differing_byte_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], position: int
) -> None:
    # The source differs, so the image itself stays a valid, self-consistent node.
    source = source_image(tmp_path, node_spiffs(identity=flipped(IDENTITY, position)))
    code, report, text = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert report["identity_source"]["equal"] is False
    assert detail(report) == "the identity files differ"
    assert f"FAIL {CHECK}: the identity files differ" in text


def test_another_valid_identity_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = source_image(tmp_path, node_spiffs(identity=other_identity()))
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}


# --- Missing, damaged or incomplete identity files ---


def test_a_source_without_an_identity_file_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = source_image(tmp_path, spiffs_without_identity())
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert report["identity_source"]["source_present"] is False
    assert report["identity_source"]["equal"] is None
    assert detail(report) == "no identity file in the source's spiffs"


def test_an_image_without_an_identity_file_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = target_image(tmp_path, mcdata=spiffs_without_identity())
    code, report, _ = verify(capsys, image, source_image(tmp_path), *check_guest())
    assert code == 1
    assert CHECK in failed_checks(report)
    assert report["identity_source"]["present"] is False
    assert detail(report) == "no identity file in mcdata"


@pytest.mark.parametrize("length", [0, 64, 95, 97])
def test_identity_files_that_are_not_96_bytes_fail_even_when_equal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], length: int
) -> None:
    short = (IDENTITY * 2)[:length]
    source = source_image(tmp_path, node_spiffs(identity=short))
    image = target_image(tmp_path, mcdata=node_spiffs(identity=short))
    code, report, _ = verify(capsys, image, source, *check_guest())
    assert code == 1
    assert CHECK in failed_checks(report)
    assert report["identity_source"]["equal"] is None
    assert report["identity_source"]["size"] == report["identity_source"]["source_size"] == length
    assert detail(report) == f"the identity file in mcdata is {length} bytes, not 96"


def two_identity_files(identity: bytes = IDENTITY) -> bytes:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", identity)
    builder.add_file("/identity/_main.id", identity)
    return builder.build()


def duplicated_identity_header() -> bytes:
    """Valid magic, but the identity's header page is live twice (an interrupted rewrite)."""
    builder = SpiffsBuilder(SPIFFS_SIZE)
    pages = builder.add_file("/identity/_main.id", IDENTITY)
    builder.duplicate_page(pages[0])
    return builder.build()


def damaged_identity_file() -> bytes:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    pages = builder.add_file("/identity/_main.id", IDENTITY)
    builder.set_index_entry(pages[0], 0, 0xFFFF)  # its data page is no longer indexed
    return builder.build()


@pytest.mark.parametrize(
    ("spiffs", "expected"),
    [
        (two_identity_files(), "2 identity files in the source's spiffs"),
        (damaged_identity_file(), "the identity file in the source's spiffs is damaged"),
        (b"\xff" * SPIFFS_SIZE, "the source's spiffs is not a readable SPIFFS volume"),
        (duplicated_identity_header(), "the source's spiffs is not an intact SPIFFS volume"),
        (
            node_spiffs(size=SPIFFS_SIZE // 2).ljust(SPIFFS_SIZE, b"\xff"),
            "the source's spiffs is not an intact SPIFFS volume",
        ),
        (
            LITTLEFS_SUPERBLOCK.ljust(SPIFFS_SIZE, b"\xff"),
            "the source's spiffs is not a readable SPIFFS volume",
        ),
    ],
    ids=[
        "duplicate-identity-files",
        "damaged",
        "erased",
        "duplicate-live-header-page",
        "formatted-for-another-size",
        "littlefs",
    ],
)
def test_a_source_identity_that_cannot_be_established_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], spiffs: bytes, expected: str
) -> None:
    source = source_image(tmp_path, spiffs)
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert report["identity_source"]["equal"] is None
    assert detail(report) == expected


def test_duplicate_identity_files_in_the_image_fail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = target_image(tmp_path, mcdata=two_identity_files())
    code, report, _ = verify(capsys, image, source_image(tmp_path), *check_guest())
    assert code == 1
    assert CHECK in failed_checks(report)
    assert detail(report) == "2 identity files in mcdata"


# --- Which partition: roles, duplicates and ambiguity ---


def test_without_resident_a_launcher_image_is_ambiguous(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = verify(capsys, target_image(tmp_path), source_image(tmp_path))
    assert code == 1
    assert {CHECK, "identity_partition_unambiguous"} <= failed_checks(report)
    assert report["identity_source"]["partition"] is None
    assert detail(report) == "2 SPIFFS partitions in the image and no --resident"


def test_only_the_resident_counts_even_when_the_guest_holds_the_source_identity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guest = (0x82, 0x730000, SPIFFS_SIZE, node_spiffs())
    image = device_image(tmp_path, guest=guest)
    flash = bytearray(image.read_bytes())
    place(flash, 0x2E0000, node_spiffs(identity=other_identity()))
    image.write_bytes(bytes(flash))
    code, report, _ = verify(capsys, image, source_image(tmp_path), *resident())
    assert code == 1
    assert CHECK in failed_checks(report)
    assert report["identity_source"]["partition"] == "mcdata"
    assert report["identity_source"]["equal"] is False


def test_a_duplicated_resident_label_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(tmp_path, [("mcdata", 0x2E0000, node_spiffs()), ("mcdata", 0x300000, b"")])
    code, report, _ = verify(capsys, image, source_image(tmp_path), *resident())
    assert code == 1
    assert CHECK in failed_checks(report)
    assert detail(report) == "2 SPIFFS partitions labelled mcdata in the image"


def multi_spiffs_source(tmp_path: Path, labels: tuple[str, str]) -> Path:
    entries = default_8mb_entries(spiffs_size=SPIFFS_SIZE)
    entries.append(Entry(1, 0x82, 0x690000, SPIFFS_SIZE, labels[1]))
    for entry in entries:
        if entry.label == "spiffs":
            entries[entries.index(entry)] = Entry(1, 0x82, entry.offset, entry.size, labels[0])
    path = write_image(tmp_path, "p1.bin", entries=entries, spiffs=None)
    flash = bytearray(path.read_bytes())
    place(flash, 0x670000, node_spiffs())
    place(flash, 0x690000, node_spiffs())
    path.write_bytes(bytes(flash))
    return path


@pytest.mark.parametrize(
    ("labels", "extra", "expected"),
    [
        (
            ("spiffs", "vfs"),
            [],
            "2 SPIFFS partitions in the source and no --identity-source-partition",
        ),
        (
            # A duplicated label makes the table itself invalid, which is checked first.
            ("spiffs", "spiffs"),
            ["--identity-source-partition", "spiffs"],
            "the source's partition table is invalid",
        ),
    ],
    ids=["ambiguous-source", "duplicated-source-label"],
)
def test_a_source_partition_that_is_not_unique_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    labels: tuple[str, str],
    extra: list[str],
    expected: str,
) -> None:
    source = multi_spiffs_source(tmp_path, labels)
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest(), *extra)
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert report["identity_source"]["source_partition"] is None
    assert detail(report) == expected


def test_a_named_source_partition_resolves_an_ambiguous_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = multi_spiffs_source(tmp_path, ("spiffs", "vfs"))
    code, report, text = verify(
        capsys, target_image(tmp_path), source, *check_guest(), "--identity-source-partition", "vfs"
    )
    assert code == 0, text
    assert report["identity_source"]["source_partition"] == "vfs"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("nvs", "0 SPIFFS partitions labelled nvs in the source"),
        ("app0", "0 SPIFFS partitions labelled app0 in the source"),
        ("absent", "0 SPIFFS partitions labelled absent in the source"),
    ],
)
def test_a_source_partition_of_the_wrong_kind_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], label: str, expected: str
) -> None:
    code, report, _ = verify(
        capsys,
        target_image(tmp_path),
        source_image(tmp_path),
        *check_guest(),
        "--identity-source-partition",
        label,
    )
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert detail(report) == expected


def test_an_unreadable_source_table_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "noise.bin"
    source.write_bytes(b"\x5a" * (8 * 1024 * 1024))
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert detail(report) == "the source's partition table is unreadable"


def test_an_invalid_source_table_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = source_image(tmp_path)
    flash = bytearray(source.read_bytes())
    flash[0x8000 + 44] ^= 0x01  # a label byte: the table still parses, its MD5 no longer matches
    source.write_bytes(bytes(flash))
    code, report, _ = verify(capsys, target_image(tmp_path), source, *check_guest())
    assert code == 1
    assert failed_checks(report) == {CHECK}
    assert detail(report) == "the source's partition table is invalid"


# --- Usage ---


@pytest.mark.parametrize(
    "options",
    [
        ["--identity-source-partition", "spiffs"],
        ["--identity-source", "/nonexistent/p1.bin"],
        ["--identity-source", "SOURCE", "--identity-source-partition", "bad label"],
    ],
    ids=["partition-without-source", "unreadable-source", "bad-label"],
)
def test_bad_identity_source_arguments_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    source = str(source_image(tmp_path))
    args = [source if o == "SOURCE" else o for o in options]
    image = str(target_image(tmp_path))
    try:
        code, _, _ = run(capsys, "image", "verify", image, *args)
    except SystemExit as exit_info:
        code = int(exit_info.code or 0)
    assert code == 2
    assert capsys.readouterr().out == ""
