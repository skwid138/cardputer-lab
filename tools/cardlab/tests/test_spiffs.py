import hashlib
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


def test_erased_partition_is_an_error() -> None:
    with pytest.raises(SpiffsError, match="erased"):
        read_spiffs(b"\xff" * SIZE)


def test_non_spiffs_bytes_are_an_error() -> None:
    with pytest.raises(SpiffsError, match="not SPIFFS"):
        read_spiffs(bytes(range(256)) * (SIZE // 256))


def test_size_must_be_whole_blocks() -> None:
    with pytest.raises(SpiffsError, match="block"):
        read_spiffs(b"\xff" * (BLOCK + 1))


ORACLE = Path(__file__).parent / "fixtures" / "meshcore-node.spiffs.bin"


@pytest.mark.skipif(not ORACLE.exists(), reason="spiffsgen fixtures not generated")
def test_reads_espressif_spiffsgen_image() -> None:
    from fixtures.make_fixtures import meshcore_node_files

    volume = read_spiffs(ORACLE.read_bytes())
    expected = {f"/{name}": data for name, data in meshcore_node_files().items()}
    assert volume.magic_valid is True
    assert {f.name: f.data for f in volume.files} == expected
