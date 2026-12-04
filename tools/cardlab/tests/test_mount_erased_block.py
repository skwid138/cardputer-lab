"""Files in the block SPIFFS erases at mount (#57, gap 1).

SPIFFS tolerates exactly one block whose magic is wrong (an erase interrupted by power loss)
and erases that block when it mounts (SPIFFS 0.3.7 at 0dbb3f71, spiffs_nucleus.c,
spiffs_obj_lu_scan). Whatever live page that block holds is gone after the next boot, so
plain ``verify`` and ``compare`` must not accept a file that has one there. A wrong-magic
block that holds no live page loses nothing and stays a warning. All contents are synthetic.
"""

from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    FAKE_EXPANDED,
    FAKE_PUBLIC,
    SPIFFS_SIZE,
    assert_no_secrets,
    check_guest,
    device_image,
    failed_checks,
    run,
    write_image,
)
from test_compare_context import CONTEXT, compare, failed_conditions, launcher_read

from cardlab.spiffs import read_spiffs

from builders import place
from spiffs_builder import PAGES_PER_BLOCK, SpiffsBuilder

IDENTITY = FAKE_PUBLIC + FAKE_EXPANDED
FILLER_PAGES = 13  # with its header page, the filler leaves block 0 one free page
PROBLEM = "a page of this file is in the block SPIFFS erases at mount"


def volume(bad: str | None = None) -> bytes:
    """A MeshCore volume laid out block by block, optionally with one wrong-magic block.

    Block 0: /filler, then the identity's data page. Block 1: the identity's header page,
    then /filler2. Block 2: /contacts3. ``bad`` gives one block a wrong magic: "data"
    (block 0), "header" (block 1), "contacts" (block 2) or "empty" (a block holding no page).
    """
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/filler", b"f" * (FILLER_PAGES * 251))
    identity = builder.add_file("/identity/_main.id", IDENTITY)
    builder.add_file("/filler2", b"g" * (FILLER_PAGES * 251))
    contacts = builder.add_file("/contacts3", bytes(152))
    blocks = {
        "data": identity[1] // PAGES_PER_BLOCK,
        "header": identity[0] // PAGES_PER_BLOCK,
        "contacts": contacts[0] // PAGES_PER_BLOCK,
        "empty": 9,
    }
    assert blocks == {"data": 0, "header": 1, "contacts": 2, "empty": 9}
    assert {p // PAGES_PER_BLOCK for p in contacts} == {2}
    if bad is not None:
        builder.set_magic(blocks[bad], 0x1234)
    return builder.build()


def verify(capsys: pytest.CaptureFixture[str], *args: object) -> tuple[int, dict[str, Any], str]:
    return run(capsys, "image", "verify", *map(str, args))


IDENTITY_DAMAGED = {"identity_size_valid", "identity_keypair_consistent"}


def check_detail(report: dict[str, Any], name: str) -> str:
    found: str = next(c["detail"] for c in report["checks"] if c["name"] == name)
    return found


def identity_problems(report: dict[str, Any]) -> list[str]:
    files = report["meshcore"]["files"]
    found: list[str] = next(f["problems"] for f in files if f["name"] == "/identity/_main.id")
    return found


# --- The reader ---


@pytest.mark.parametrize("bad", ["header", "data"])
def test_the_reader_marks_a_file_with_a_page_in_the_block_erased_at_mount(bad: str) -> None:
    read = read_spiffs(volume(bad))
    assert read.magic_valid is True
    assert read.problems == []
    assert len(read.warnings) == 1
    damaged = {f.name for f in read.files if f.problems == [PROBLEM]}
    assert {f.name for f in read.files if f.problems} == damaged
    # Every file with a page in the erased block, and only those.
    expected = {"data": {"/filler"}, "header": {"/filler2"}}[bad] | {"/identity/_main.id"}
    assert damaged == expected


def test_a_file_whose_only_page_there_is_a_continuation_index_page_is_marked() -> None:
    # 104 data pages need a second index page (the header lists 103). They fill blocks 0-6
    # but one page, the header takes that page, and the span-1 index page opens block 7.
    builder = SpiffsBuilder(SPIFFS_SIZE)
    pages = builder.add_file("/big", b"b" * (104 * 251))
    header, index = pages[0], pages[-1]
    assert (header // PAGES_PER_BLOCK, index // PAGES_PER_BLOCK) == (6, 7)
    assert all(p // PAGES_PER_BLOCK < 7 for p in pages[:-1])
    builder.set_magic(7, 0x1234)
    (big,) = read_spiffs(builder.build()).files
    assert big.problems == [PROBLEM]


def test_a_file_without_data_pages_whose_header_is_there_is_marked() -> None:
    # Created but never written (as MeshCore leaves /contacts3): only its header page exists,
    # and the next mount erases it with the block.
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/filler", b"f" * (14 * 251))  # 14 data pages and a header: block 0
    (header,) = builder.add_file("/contacts3", b"", header_size=0xFFFFFFFF)
    assert header // PAGES_PER_BLOCK == 1
    builder.set_magic(1, 0x1234)
    by_name = {f.name: f for f in read_spiffs(builder.build()).files}
    assert by_name["/contacts3"].problems == [PROBLEM]
    assert by_name["/filler"].problems == []


def test_a_wrong_magic_block_without_live_pages_marks_no_file() -> None:
    read = read_spiffs(volume("empty"))
    assert len(read.warnings) == 1
    assert all(not f.problems for f in read.files)


# --- Plain verify ---


def test_the_baseline_volume_verifies(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, text = verify(capsys, write_image(tmp_path, spiffs=volume()))
    assert code == 0, text


@pytest.mark.parametrize("bad", ["header", "data"])
def test_plain_verify_fails_an_identity_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    code, report, text = verify(capsys, write_image(tmp_path, spiffs=volume(bad)))
    assert code == 1
    # The magic check passes: one such block is tolerated. The key pair can't be checked.
    assert failed_checks(report) == IDENTITY_DAMAGED | {"data_partition_spiffs_consistent"}
    assert check_detail(report, "identity_size_valid") == "the identity file is damaged"
    assert identity_problems(report) == [PROBLEM]
    assert report["meshcore"]["identity"]["size_valid"] is False
    assert_no_secrets(text)


def test_identity_size_valid_says_why_it_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Only the size is named: never the bytes. (The damaged case is checked above.)
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", IDENTITY[:95])
    code, report, text = verify(capsys, write_image(tmp_path, spiffs=builder.build()))
    assert code == 1
    assert check_detail(report, "identity_size_valid") == "95 bytes, not 96"
    assert_no_secrets(text)


def test_plain_verify_still_passes_a_wrong_magic_block_without_live_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = verify(capsys, write_image(tmp_path, spiffs=volume("empty")))
    assert code == 0, text
    assert len(report["data_partitions"][0]["warnings"]) == 1


def test_plain_verify_fails_another_file_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path, spiffs=volume("contacts"))
    code, report, _ = verify(capsys, image)
    assert code == 1
    assert failed_checks(report) == {"data_partition_spiffs_consistent", "contacts_size_valid"}
    assert report["data_partitions"][0]["files_with_problems"] == 1


def test_verify_with_a_launcher_context_fails_an_identity_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, b""))
    flash = bytearray(image.read_bytes())
    place(flash, 0x2E0000, volume("header"))
    image.write_bytes(bytes(flash))
    code, report, _ = verify(capsys, image, *check_guest())
    assert code == 1
    assert failed_checks(report) == IDENTITY_DAMAGED | {"data_partition_mcdata_consistent"}
    assert report["meshcore"]["partition"] == "mcdata"


# --- compare ---


@pytest.mark.parametrize(
    ("a_bad", "b_bad"),
    [(None, "header"), ("header", "header"), (None, "data"), ("header", None)],
    ids=["only-b", "both-identical", "only-b-data-page", "only-a"],
)
def test_plain_compare_fails_an_identity_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], a_bad: str | None, b_bad: str | None
) -> None:
    a = write_image(tmp_path, "a.bin", spiffs=volume(a_bad))
    b = write_image(tmp_path, "b.bin", spiffs=volume(b_bad))
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["passed"] is False
    for side, bad in (("a", a_bad), ("b", b_bad)):
        assert report[side]["valid"] is (bad is None)
        assert ("identity_size_valid" in report[side]["failed_checks"]) is (bad is not None)
    # Equal bytes don't make the identity established: the next mount erases them.
    assert report["identity_identical"] is None


def test_compare_with_a_launcher_context_fails_an_identity_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", mcdata=volume())
    b = launcher_read(tmp_path, "b.bin", mcdata=volume("header"))
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert failed_conditions(report) == {"b_passes_verify", "identity_identical"}
    assert "identity_size_valid" in report["b"]["failed_checks"]
    assert report["identity_identical"] is None
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "identity_identical")
    assert detail == "could not be compared"


def test_extract_refuses_a_volume_with_a_file_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Such a file counts as damaged everywhere the shared reader is used, extract included.
    image = write_image(tmp_path, spiffs=volume("header"))
    out = tmp_path / "node-files"
    args = ("image", "extract-spiffs", image, "--partition", "spiffs", "--output", out)
    code, report, _ = run(capsys, *map(str, args))
    assert code == 1
    assert report["error"] == "partition 'spiffs' is damaged; refusing to extract it"
    assert not out.exists()


def test_spiffs_verify_refuses_a_source_with_a_file_in_the_block_erased_at_mount(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # pgate's volume check: the repacked volume holds every file, but the source partition's
    # identity would not survive its own next mount, so the source is not intact.
    image = write_image(tmp_path, spiffs=volume("header"))
    repacked = tmp_path / "volume.bin"
    repacked.write_bytes(volume())
    args = ("spiffs", "verify", repacked, "--against", image, "--partition", "spiffs")
    code, report, _ = run(capsys, *map(str, args), "--expect-size", hex(SPIFFS_SIZE))
    assert code == 1
    assert report["source_intact"] is False
    assert report["consistent"] is True
    assert report["files"]["differing"] == 0


def test_identity_source_keeps_its_stricter_whole_volume_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # #53: with --identity-source any wrong-magic block in the volume fails, with its own
    # detail, even one holding no live page.
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, b""))
    flash = bytearray(image.read_bytes())
    place(flash, 0x2E0000, volume("empty"))
    image.write_bytes(bytes(flash))
    source = write_image(tmp_path, "source.bin", spiffs=volume())
    code, report, _ = verify(capsys, image, *check_guest(), "--identity-source", source)
    assert code == 1
    assert failed_checks(report) == {"identity_matches_source"}
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "identity_matches_source")
    assert detail == "mcdata has a block that SPIFFS would erase at mount"
