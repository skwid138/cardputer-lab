"""Which SPIFFS partition's identity counts, in ``image verify`` and ``image compare`` (#44).

Under Launcher a guest's data partition shares MeshCore's SPIFFS subtype, and which partition
MeshCore mounts depends on the build. So without a role context (``--resident``) a layout
with more than one SPIFFS-subtype partition never says whose identity is MeshCore's, and the
identity judgement fails closed. With ``--resident`` it is exactly that partition. All
contents are synthetic.
"""

from pathlib import Path

import pytest
from test_cli import (
    FAKE_EXPANDED,
    FAKE_PUBLIC,
    LITTLEFS_SUPERBLOCK,
    SPIFFS_SIZE,
    assert_no_secrets,
    failed_checks,
    layout_image,
    node_spiffs,
    run,
    spiffs_without_identity,
)
from test_compare_context import (
    CONTEXT,
    compare,
    differing_regions,
    failed_conditions,
    launcher_read,
    other_identity,
)

from spiffs_builder import SpiffsBuilder

AMBIGUOUS = "identity_partition_unambiguous"
UNIQUE = "identity_file_unique"


def two_identity_files(first: bytes) -> bytes:
    """One volume holding two objects named /identity/_main.id; the second is the node's."""
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", first)
    builder.add_file("/identity/_main.id", FAKE_PUBLIC + FAKE_EXPANDED)
    builder.add_file("/msgs", b"hello")
    return builder.build()


def layout_read(tmp_path: Path, name: str, data: list[tuple[str, int, bytes]]) -> Path:
    folder = tmp_path / name
    folder.mkdir()
    return layout_image(folder, data)


# --- compare: the original fail-open ---


@pytest.mark.parametrize("changed", ["mcdata", "vfs"])
def test_standalone_compare_fails_when_either_of_two_identities_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], changed: str
) -> None:
    # Before #44 the partition whose label sorts last decided: with mcdata replaced and vfs
    # unchanged, compare reported identity_identical true and passed.
    replaced = node_spiffs(identity=other_identity())
    a = launcher_read(tmp_path, "a.bin", guest=None, other=node_spiffs())
    b = launcher_read(
        tmp_path,
        "b.bin",
        guest=None,
        mcdata=replaced if changed == "mcdata" else None,
        other=replaced if changed == "vfs" else node_spiffs(),
    )
    code, report, text = compare(capsys, a, b)
    assert code == 1
    assert report["passed"] is False
    assert report["identity_identical"] is None
    for side in ("a", "b"):
        assert report[side]["failed_checks"] == [AMBIGUOUS]
    assert differing_regions(report) == [f"partition:{changed}"]
    assert f"FAIL A {AMBIGUOUS}" in text
    assert_no_secrets(text)


def test_with_a_resident_only_the_resident_identity_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", other=node_spiffs())
    b = launcher_read(
        tmp_path, "b.bin", mcdata=node_spiffs(identity=other_identity()), other=node_spiffs()
    )
    code, report, _ = compare(capsys, a, b, *CONTEXT)
    assert code == 1
    assert report["identity_identical"] is False
    assert failed_conditions(report) == {"identity_identical"}


def test_standalone_compare_of_identical_multi_spiffs_reads_still_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=LITTLEFS_SUPERBLOCK)
    b = launcher_read(tmp_path, "b.bin", guest=LITTLEFS_SUPERBLOCK)
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["identical"] is True
    assert report["identity_identical"] is None
    for side in ("a", "b"):
        assert report[side]["failed_checks"] == [AMBIGUOUS]


def test_the_same_reads_pass_with_the_resident_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = launcher_read(tmp_path, "a.bin", guest=LITTLEFS_SUPERBLOCK)
    b = launcher_read(tmp_path, "b.bin", guest=LITTLEFS_SUPERBLOCK)
    code, report, text = compare(capsys, a, b, "--resident", "mcdata")
    assert code == 0, text
    assert report["identity_identical"] is True


def test_a_duplicated_resident_label_leaves_the_identity_uncompared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = [("mcdata", 0x2E0000, node_spiffs()), ("mcdata", 0x300000, node_spiffs())]
    a, b = layout_read(tmp_path, "a", data), layout_read(tmp_path, "b", data)
    code, report, _ = compare(capsys, a, b, "--resident", "mcdata")
    assert code == 1
    assert report["identity_identical"] is None
    assert "identity_identical" in failed_conditions(report)


def test_standalone_compare_of_a_single_spiffs_partition_is_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = layout_read(tmp_path, "a", [("spiffs", 0x2E0000, node_spiffs(msgs=b"one"))])
    b = layout_read(tmp_path, "b", [("spiffs", 0x2E0000, node_spiffs(msgs=b"two"))])
    code, report, text = compare(capsys, a, b)
    assert code == 0, text
    assert report["identity_identical"] is True
    assert {f["name"] for f in report["meshcore_files"] if not f["equal"]} == {"/msgs"}


@pytest.mark.parametrize(
    ("a_data", "b_data", "expected"),
    [
        (spiffs_without_identity(), spiffs_without_identity(), None),
        (node_spiffs(), spiffs_without_identity(), False),
        (spiffs_without_identity(), node_spiffs(), False),
    ],
    ids=["absent-from-both", "lost-in-b", "appeared-in-b"],
)
def test_an_identity_file_absent_from_a_read_is_never_identical(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    a_data: bytes,
    b_data: bytes,
    expected: bool | None,
) -> None:
    # Absent from both is unknown (None), not "equal"; absent from one is a difference.
    a = layout_read(tmp_path, "a", [("spiffs", 0x2E0000, a_data)])
    b = layout_read(tmp_path, "b", [("spiffs", 0x2E0000, b_data)])
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["identity_identical"] is expected


def test_a_second_read_that_gained_a_spiffs_partition_leaves_the_identity_uncompared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a = layout_read(tmp_path, "a", [("spiffs", 0x2E0000, node_spiffs())])
    b = layout_read(
        tmp_path, "b", [("spiffs", 0x2E0000, node_spiffs()), ("mcdata", 0x300000, node_spiffs())]
    )
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["identity_identical"] is None
    assert report["b"]["failed_checks"] == [AMBIGUOUS]


@pytest.mark.parametrize(
    ("a_data", "b_data", "failing"),
    [
        (two_identity_files(other_identity()), two_identity_files(FAKE_PUBLIC * 3), ("a", "b")),
        (node_spiffs(), two_identity_files(other_identity()), ("b",)),
        (two_identity_files(other_identity()), node_spiffs(), ("a",)),
    ],
    ids=["both-reads", "second-read-only", "first-read-only"],
)
def test_two_identity_files_in_one_volume_leave_the_identity_uncompared(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    a_data: bytes,
    b_data: bytes,
    failing: tuple[str, ...],
) -> None:
    # Which of two same-named files the firmware opens depends on its lookup order, so
    # neither is judged, even where the last copies (what a last-wins reader sees) agree.
    a = layout_read(tmp_path, "a", [("spiffs", 0x2E0000, a_data)])
    b = layout_read(tmp_path, "b", [("spiffs", 0x2E0000, b_data)])
    code, report, _ = compare(capsys, a, b)
    assert code == 1
    assert report["identity_identical"] is None
    for side in ("a", "b"):
        assert report[side]["failed_checks"] == ([UNIQUE] if side in failing else [])


def test_verify_fails_two_identity_files_in_one_volume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(tmp_path, [("spiffs", 0x2E0000, two_identity_files(other_identity()))])
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert failed_checks(report) == {UNIQUE}
    detail = next(c["detail"] for c in report["checks"] if c["name"] == UNIQUE)
    assert detail == "2 identity files in spiffs"


# --- verify: the same rule ---


def test_plain_verify_of_two_spiffs_partitions_fails_only_the_ambiguity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(
        tmp_path, [("mcdata", 0x2E0000, node_spiffs()), ("spiffs", 0x300000, LITTLEFS_SUPERBLOCK)]
    )
    code, report, text = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert failed_checks(report) == {AMBIGUOUS}
    detail = next(c["detail"] for c in report["checks"] if c["name"] == AMBIGUOUS)
    assert detail == "2 SPIFFS partitions (mcdata, spiffs) and no --resident"
    filesystems = {d["label"]: d["filesystem"] for d in report["data_partitions"]}
    assert filesystems == {"mcdata": "spiffs", "spiffs": "littlefs"}
    code, report, text = run(capsys, "image", "verify", str(image), "--resident", "mcdata")
    assert code == 0, text
    assert AMBIGUOUS not in {c["name"] for c in report["checks"]}


def test_plain_verify_no_longer_vouches_for_a_stale_identity_in_the_first_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The first SPIFFS partition in table order holds an identity with the expected prefix;
    # the partition a build may mount by label holds another. Before #44 this passed.
    image = layout_image(
        tmp_path,
        [
            ("spiffs", 0x2E0000, node_spiffs()),
            ("mcdata", 0x300000, node_spiffs(identity=other_identity())),
        ],
    )
    prefix = FAKE_PUBLIC.hex()[:8]
    code, report, _ = run(capsys, "image", "verify", str(image), "--expect-pubkey-prefix", prefix)
    assert code == 1
    assert failed_checks(report) == {AMBIGUOUS}


def test_plain_verify_of_a_single_spiffs_partition_has_no_ambiguity_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(tmp_path, [("spiffs", 0x2E0000, node_spiffs())])
    code, report, text = run(capsys, "image", "verify", str(image))
    assert code == 0, text
    assert AMBIGUOUS not in {c["name"] for c in report["checks"]}


def test_a_resident_resolves_the_ambiguity_but_keeps_its_own_checks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(
        tmp_path, [("spiffs", 0x2E0000, node_spiffs()), ("mcdata", 0x300000, node_spiffs())]
    )
    code, report, _ = run(capsys, "image", "verify", str(image), "--resident", "mcdata")
    assert code == 1
    assert AMBIGUOUS not in failed_checks(report)
    assert "resident_first_spiffs_in_table_order" in failed_checks(report)
