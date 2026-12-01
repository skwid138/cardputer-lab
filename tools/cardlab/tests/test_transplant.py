"""Tests for moving MeshCore node data between partitions: extract, pack, verify, table.

All data is fake. These commands handle real key material in the migration, so the tests
cover the refusals (unsafe destinations, damaged or hostile volumes) as much as success.
"""

import hashlib
import os
import stat
import sys
from pathlib import Path

import pytest
from test_cli import (
    FAKE_EXPANDED,
    FAKE_PUBLIC,
    SPIFFS_SIZE,
    assert_no_secrets,
    node_spiffs,
    run,
    write_image,
)

from cardlab import spiffsgen
from cardlab.spiffs import read_spiffs

from builders import default_8mb_entries, partition_table
from spiffs_builder import SpiffsBuilder


def node_files(image_spiffs: bytes) -> dict[str, bytes]:
    return {f.name: f.data for f in read_spiffs(image_spiffs).files}


# --- image extract-spiffs ---


def test_extract_writes_every_file_privately(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path)
    out = tmp_path / "private" / "node-files"
    out.parent.mkdir()
    code, report, text = run(
        capsys, "image", "extract-spiffs", str(image), "--partition", "spiffs", "--output", str(out)
    )
    assert code == 0, text
    expected = node_files(node_spiffs())
    for name, data in expected.items():
        path = out / name.lstrip("/")
        assert path.read_bytes() == data
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    assert stat.S_IMODE((out / "identity").stat().st_mode) == 0o700
    assert report["files"] == len(expected)
    assert report["other_files"] == {"count": 1, "bytes": 4}
    assert_no_secrets(text)
    assert "0a1b2c3d" not in text  # unrecognised (blob) file names are not printed


def test_extract_refuses_an_existing_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "exists"
    out.mkdir()
    code, _, _ = run(
        capsys,
        "image",
        "extract-spiffs",
        str(write_image(tmp_path)),
        "--partition",
        "spiffs",
        "--output",
        str(out),
    )
    assert code == 2
    assert list(out.iterdir()) == []


def test_extract_refuses_a_destination_inside_a_git_work_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "sub").mkdir()
    out = repo / "sub" / "node-files"
    code, _, text = run(
        capsys,
        "image",
        "extract-spiffs",
        str(write_image(tmp_path)),
        "--partition",
        "spiffs",
        "--output",
        str(out),
    )
    assert code == 2
    assert "git" in text
    assert not out.exists()


def test_extract_refuses_a_damaged_volume_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path, spiffs=node_spiffs(corrupt="prefs"))
    out = tmp_path / "node-files"
    code, _, _ = run(
        capsys, "image", "extract-spiffs", str(image), "--partition", "spiffs", "--output", str(out)
    )
    assert code == 1
    assert not out.exists()


@pytest.mark.parametrize("hostile", ["/../escape", "/a/../../escape", "/./x", "//x", "relative"])
def test_extract_refuses_unsafe_file_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], hostile: str
) -> None:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", FAKE_PUBLIC + FAKE_EXPANDED)
    builder.add_file(hostile, b"payload")
    image = write_image(tmp_path, spiffs=builder.build())
    out = tmp_path / "deep" / "node-files"
    out.parent.mkdir()
    code, _, _ = run(
        capsys, "image", "extract-spiffs", str(image), "--partition", "spiffs", "--output", str(out)
    )
    assert code == 1
    assert not out.exists()
    assert not (tmp_path / "escape").exists()
    assert not (tmp_path / "deep" / "escape").exists()


def test_extract_unknown_partition_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, _ = run(
        capsys,
        "image",
        "extract-spiffs",
        str(write_image(tmp_path)),
        "--partition",
        "nope",
        "--output",
        str(tmp_path / "out"),
    )
    assert code == 2


# --- spiffs verify --against ---


def repack(files: dict[str, bytes], size: int) -> bytes:
    """Same files, written in reverse order: different bytes, same content."""
    builder = SpiffsBuilder(size)
    for name, data in reversed(list(files.items())):
        builder.add_file(name, data)
    return builder.build()


def verify_volume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], volume: bytes, size: int = 0x20000
) -> tuple[int, dict[str, object], str]:
    image = write_image(tmp_path)
    vol = tmp_path / "volume.bin"
    vol.write_bytes(volume)
    return run(
        capsys,
        "spiffs",
        "verify",
        str(vol),
        "--against",
        str(image),
        "--partition",
        "spiffs",
        "--expect-size",
        hex(size),
    )


def test_verify_accepts_a_faithful_repack_at_a_new_size(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = node_files(node_spiffs())
    code, report, text = verify_volume(tmp_path, capsys, repack(files, 0x20000))
    assert code == 0, text
    assert report["files"] == {
        "source": len(files),
        "volume": len(files),
        "missing": 0,
        "extra": 0,
        "differing": 0,
    }
    assert_no_secrets(text)


@pytest.mark.parametrize(
    ("change", "counter"),
    [("drop", "missing"), ("add", "extra"), ("alter", "differing")],
)
def test_verify_rejects_any_file_difference(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str, counter: str
) -> None:
    files = node_files(node_spiffs())
    if change == "drop":
        del files["/msgs"]
    elif change == "add":
        files["/extra"] = b"x"
    else:
        files["/channels2"] = bytes(len(files["/channels2"]))
    code, report, _ = verify_volume(tmp_path, capsys, repack(files, 0x20000))
    assert code == 1
    assert report["files"][counter] == 1  # type: ignore[index]


def test_verify_rejects_the_wrong_size(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    volume = repack(node_files(node_spiffs()), 0x20000)
    code, report, _ = verify_volume(tmp_path, capsys, volume, size=0x70000)
    assert code == 1
    assert report["size_ok"] is False


def test_verify_rejects_a_volume_formatted_for_another_size(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builder = SpiffsBuilder(0x20000, magic_block_count=0x10)
    for name, data in node_files(node_spiffs()).items():
        builder.add_file(name, data)
    code, report, _ = verify_volume(tmp_path, capsys, builder.build())
    assert code == 1
    assert report["magic_valid"] is False


def test_verify_rejects_a_replaced_identity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from cardlab.ed25519 import expand_seed, public_key_from_expanded

    other = expand_seed(bytes([0x22] * 32))
    files = node_files(node_spiffs())
    files["/identity/_main.id"] = public_key_from_expanded(other) + other
    code, report, _ = verify_volume(tmp_path, capsys, repack(files, 0x20000))
    assert code == 1
    assert report["identity"]["matches_source"] is False  # type: ignore[index]


# --- table show ---


def test_table_show_reads_a_raw_table_dump(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dump = tmp_path / "table.bin"
    dump.write_bytes(partition_table(default_8mb_entries()).ljust(0x1000, b"\xff"))
    code, report, _ = run(capsys, "table", "show", str(dump))
    assert code == 0
    labels = [p["label"] for p in report["partitions"]]
    assert labels == ["nvs", "otadata", "app0", "app1", "spiffs", "coredump"]


def test_table_show_reads_the_table_inside_a_full_image(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = run(capsys, "table", "show", str(write_image(tmp_path)))
    assert code == 0
    assert report["md5_valid"] is True


def test_table_show_fails_on_a_corrupt_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = bytearray(partition_table(default_8mb_entries()).ljust(0x1000, b"\xff"))
    blob[4] ^= 0x01
    dump = tmp_path / "table.bin"
    dump.write_bytes(bytes(blob))
    code, report, _ = run(capsys, "table", "show", str(dump))
    assert code == 1
    assert report["passed"] is False


# --- spiffs pack (orchestration around Espressif's spiffsgen.py) ---


FAKE_SPIFFSGEN = """
import sys
from pathlib import Path
sys.path.insert(0, {tests!r})
from spiffs_builder import SpiffsBuilder
size, root, out = int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
builder = SpiffsBuilder(size)
for path in sorted(p for p in root.rglob("*") if p.is_file()):
    data = path.read_bytes()
    if {tamper!r} and path.name == "msgs":
        data = data[:-1]
    builder.add_file("/" + path.relative_to(root).as_posix(), data)
out.write_bytes(builder.build())
"""


def fake_spiffsgen(tmp_path: Path, *, tamper: bool = False) -> tuple[Path, str]:
    script = tmp_path / "fake_spiffsgen.py"
    script.write_text(FAKE_SPIFFSGEN.format(tests=str(Path(__file__).parent), tamper=tamper))
    return script, hashlib.sha256(script.read_bytes()).hexdigest()


def source_dir(tmp_path: Path) -> Path:
    root = tmp_path / "src"
    for name, data in node_files(node_spiffs()).items():
        path = root / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def test_pack_refuses_an_unpinned_spiffsgen(tmp_path: Path) -> None:
    script, _ = fake_spiffsgen(tmp_path)
    with pytest.raises(spiffsgen.SpiffsgenError, match="SHA-256"):
        spiffsgen.pack(script, source_dir(tmp_path), 0x20000, tmp_path / "out.bin")


def test_pack_verifies_the_result_against_the_source(tmp_path: Path) -> None:
    script, digest = fake_spiffsgen(tmp_path)
    out = tmp_path / "out.bin"
    report = spiffsgen.pack(script, source_dir(tmp_path), 0x20000, out, expected_sha256=digest)
    assert report["matches_source"] is True
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_pack_deletes_a_result_that_does_not_match(tmp_path: Path) -> None:
    script, digest = fake_spiffsgen(tmp_path, tamper=True)
    out = tmp_path / "out.bin"
    with pytest.raises(spiffsgen.SpiffsgenError, match="differ"):
        spiffsgen.pack(script, source_dir(tmp_path), 0x20000, out, expected_sha256=digest)
    assert not out.exists()


def test_pack_refuses_to_overwrite(tmp_path: Path) -> None:
    script, digest = fake_spiffsgen(tmp_path)
    out = tmp_path / "out.bin"
    out.write_bytes(b"keep me")
    with pytest.raises(spiffsgen.SpiffsgenError, match="exists"):
        spiffsgen.pack(script, source_dir(tmp_path), 0x20000, out, expected_sha256=digest)
    assert out.read_bytes() == b"keep me"


def test_pack_cli_refuses_an_unpinned_script(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script, _ = fake_spiffsgen(tmp_path)
    code, _, _ = run(
        capsys,
        "spiffs",
        "pack",
        "--spiffsgen",
        str(script),
        "--from",
        str(source_dir(tmp_path)),
        "--size",
        "0x20000",
        "--output",
        str(tmp_path / "out.bin"),
    )
    assert code == 2


def test_python_used_for_spiffsgen_is_isolated() -> None:
    argv = spiffsgen.command(Path("s.py"), Path("d"), 0x1000, Path("o"))
    assert argv[:2] == [sys.executable, "-I"]


def test_extract_refuses_names_that_collide_as_file_and_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", FAKE_PUBLIC + FAKE_EXPANDED)
    builder.add_file("/a", b"file")
    builder.add_file("/a/b", b"nested")
    out = tmp_path / "node-files"
    code, _, text = run(
        capsys,
        "image",
        "extract-spiffs",
        str(write_image(tmp_path, spiffs=builder.build())),
        "--partition",
        "spiffs",
        "--output",
        str(out),
    )
    assert code == 1
    assert "collide" in text
    assert not out.exists()


def test_extract_removes_partial_output_when_a_write_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_fdopen = os.fdopen
    calls = {"n": 0}

    def failing_fdopen(fd: int, mode: str) -> object:
        calls["n"] += 1
        if calls["n"] == 3:
            os.close(fd)
            raise OSError("disk full (injected)")
        return real_fdopen(fd, mode)

    monkeypatch.setattr(os, "fdopen", failing_fdopen)
    out = tmp_path / "node-files"
    code, _, _ = run(
        capsys,
        "image",
        "extract-spiffs",
        str(write_image(tmp_path)),
        "--partition",
        "spiffs",
        "--output",
        str(out),
    )
    assert code == 1
    assert calls["n"] == 3
    assert not out.exists()


def test_table_show_includes_numeric_offsets_for_scripts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, report, _ = run(capsys, "table", "show", str(write_image(tmp_path)))
    spiffs = next(p for p in report["partitions"] if p["label"] == "spiffs")
    assert (spiffs["offset_bytes"], spiffs["size_bytes"]) == (0x670000, SPIFFS_SIZE)


def test_table_show_checks_the_cardputer_flash_size_for_raw_dumps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from builders import Entry

    dump = tmp_path / "table.bin"
    entries = [*default_8mb_entries()[:4], Entry(1, 0x82, 0x7F0000, 0x20000, "tail")]
    dump.write_bytes(partition_table(entries).ljust(0x1000, b"\xff"))
    code, report, _ = run(capsys, "table", "show", str(dump))
    assert code == 1
    assert any("beyond the end of flash" in p for p in report["problems"])


def test_table_show_keeps_table_entry_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # ESP-IDF iterates partitions in entry order (partition.c load_partitions), which is
    # what label-less SPIFFS.begin() uses, so the order must survive into the report.
    from builders import Entry

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x82, 0x300000, 0x70000, "spiffs"),
        Entry(1, 0x82, 0x200000, 0x70000, "mcdata"),
    ]
    dump = tmp_path / "table.bin"
    dump.write_bytes(partition_table(entries).ljust(0x1000, b"\xff"))
    _, report, _ = run(capsys, "table", "show", str(dump))
    assert [p["label"] for p in report["partitions"]] == ["nvs", "spiffs", "mcdata"]


def test_verify_refuses_a_source_image_with_an_invalid_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = bytearray(write_image(tmp_path).read_bytes())
    image[0x8000 + 4] ^= 0x01  # corrupt the first entry: the table's MD5 no longer matches
    source = tmp_path / "bad-table.bin"
    source.write_bytes(bytes(image))
    vol = tmp_path / "volume.bin"
    vol.write_bytes(repack(node_files(node_spiffs()), 0x20000))
    code, report, _ = run(
        capsys,
        "spiffs",
        "verify",
        str(vol),
        "--against",
        str(source),
        "--partition",
        "spiffs",
        "--expect-size",
        "0x20000",
    )
    assert code != 0
    assert report.get("passed") is not True
