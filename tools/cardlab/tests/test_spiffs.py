import hashlib
import os
from pathlib import Path

import pytest

from cardlab.spiffs import SpiffsError, read_spiffs

from spiffs_builder import BLOCK, PAGE, SpiffsBuilder

SIZE = 64 * 1024


def test_reads_files_back_exactly() -> None:
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/identity/_main.id", bytes(range(96)))
    builder.add_file("/prefs.json", b'{"name":"x"}')
    volume = read_spiffs(builder.build())

    assert volume.magic_valid is True
    assert volume.formatted_size == SIZE
    files = {f.name: f for f in volume.files}
    assert files["/identity/_main.id"].data == bytes(range(96))
    assert files["/prefs.json"].data == b'{"name":"x"}'
    assert all(f.problems == [] for f in volume.files)


def test_reads_file_spanning_object_index_pages() -> None:
    content = bytes(i % 251 for i in range(26_000))  # needs more than the header's 103 entries
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/msgs", content)
    (msgs,) = read_spiffs(builder.build()).files
    assert msgs.size == 26_000
    assert hashlib.sha256(msgs.data).digest() == hashlib.sha256(content).digest()


def test_empty_file() -> None:
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/quick", b"")
    (quick,) = read_spiffs(builder.build()).files
    assert (quick.size, quick.data, quick.problems) == (0, b"", [])


def test_deleted_files_are_ignored() -> None:
    builder = SpiffsBuilder(SIZE)
    old_pages = builder.add_file("/prefs", b"old")
    for page in old_pages:
        builder.mark_deleted(page)
    builder.add_file("/prefs", b"new")
    (prefs,) = read_spiffs(builder.build()).files
    assert prefs.data == b"new"


def test_corrupted_data_page_is_reported() -> None:
    builder = SpiffsBuilder(SIZE)
    pages = builder.add_file("/contacts3", b"c" * 600)
    image = bytearray(builder.build())
    image[pages[2] * PAGE] ^= 0x01  # break the second data page's object id
    (contacts,) = read_spiffs(bytes(image)).files
    assert any("data page" in p for p in contacts.problems)


def test_filesystem_formatted_for_another_size_is_detected() -> None:
    builder = SpiffsBuilder(2 * SIZE, magic_block_count=SIZE // BLOCK)
    builder.add_file("/identity/_main.id", bytes(96))
    volume = read_spiffs(builder.build())
    assert volume.magic_valid is False
    assert volume.formatted_size == SIZE
    # The diagnosis matters for migrations: it names the size the data was formatted for.
    assert any(f"formatted for {SIZE} bytes" in p for p in volume.problems)


def test_erased_partition_is_an_error() -> None:
    with pytest.raises(SpiffsError, match="erased"):
        read_spiffs(b"\xff" * SIZE)


def test_non_spiffs_bytes_are_an_error() -> None:
    with pytest.raises(SpiffsError, match="not SPIFFS"):
        read_spiffs(bytes(range(256)) * (SIZE // 256))


def test_size_must_be_whole_blocks() -> None:
    with pytest.raises(SpiffsError, match="block"):
        read_spiffs(b"\xff" * (BLOCK + 1))


# --- independent oracle: images written by Espressif's spiffsgen.py, not by our builder ---

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _oracle_specs() -> list[tuple[str, dict[str, bytes], int]]:
    from fixtures.make_fixtures import fixture_specs

    return fixture_specs()


@pytest.mark.parametrize(("name", "files", "size"), _oracle_specs(), ids=lambda v: str(v)[:40])
def test_reads_espressif_spiffsgen_images(name: str, files: dict[str, bytes], size: int) -> None:
    path = FIXTURE_DIR / name
    if not path.exists():
        if os.environ.get("REQUIRE_SPIFFS_ORACLE") or os.environ.get("CI"):
            pytest.fail(f"{name} missing; run tests/fixtures/make_fixtures.py (see README)")
        pytest.skip("spiffsgen fixtures not generated")
    volume = read_spiffs(path.read_bytes())
    assert volume.size == volume.formatted_size == size
    assert volume.magic_valid is True
    assert volume.problems == []
    assert {f.name: f.data for f in volume.files} == {f"/{n}": d for n, d in files.items()}


def test_never_written_file_reads_as_empty_without_problems() -> None:
    # SPIFFS creates files with size 0xFFFFFFFF and keeps it until data is written;
    # the runtime reports such a file as empty (spiffs_hydrogen.c).
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/contacts3", b"", header_size=0xFFFFFFFF)
    (contacts,) = read_spiffs(builder.build()).files
    assert (contacts.size, contacts.data, contacts.problems) == (0, b"", [])


@pytest.mark.parametrize(("lookup", "flag"), [(True, False), (False, True)])
def test_either_deletion_marker_alone_hides_a_file(lookup: bool, flag: bool) -> None:
    builder = SpiffsBuilder(SIZE)
    pages = builder.add_file("/prefs", b"old")
    builder.mark_deleted(pages[0], lookup=lookup, flag=flag)
    assert read_spiffs(builder.build()).files == []


@pytest.mark.parametrize("flags", [0xFA, 0xB8])  # not finalised; index-deleted (IXDELE)
def test_header_pages_that_are_not_live_are_ignored(flags: int) -> None:
    builder = SpiffsBuilder(SIZE)
    pages = builder.add_file("/prefs", b"x")
    builder.set_flags(pages[0], flags)
    assert read_spiffs(builder.build()).files == []


@pytest.mark.parametrize("bad_page", [0x7FFF, 16])  # past the volume; a lookup page
def test_bad_index_entry_is_a_file_problem_not_a_crash(bad_page: int) -> None:
    builder = SpiffsBuilder(SIZE)
    pages = builder.add_file("/prefs", b"x" * 300)
    builder.set_index_entry(pages[0], 0, bad_page)
    (prefs,) = read_spiffs(builder.build()).files
    assert prefs.problems


def test_duplicate_live_index_pages_are_reported() -> None:
    builder = SpiffsBuilder(SIZE)
    pages = builder.add_file("/msgs", bytes(26_000))
    builder.duplicate_page(pages[-1])  # the span-1 object index page
    volume = read_spiffs(builder.build())
    assert any("duplicate" in p for p in volume.problems)


def test_one_block_with_wrong_magic_is_only_a_warning() -> None:
    # SPIFFS tolerates exactly one such block (an erase interrupted during GC) and
    # repairs it at mount; two or more make the mount fail (spiffs_nucleus.c).
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/prefs", b"x")
    builder.set_magic(3, 0x1234)
    volume = read_spiffs(builder.build())
    assert volume.magic_valid is True
    assert volume.formatted_size == SIZE
    assert volume.problems == []
    assert len(volume.warnings) == 1


def test_two_blocks_with_wrong_magic_fail() -> None:
    builder = SpiffsBuilder(SIZE)
    builder.add_file("/prefs", b"x")
    builder.set_magic(3, 0x1234)
    builder.set_magic(5, 0x4321)
    volume = read_spiffs(builder.build())
    assert volume.magic_valid is False
    assert any("2 blocks" in p for p in volume.problems)
