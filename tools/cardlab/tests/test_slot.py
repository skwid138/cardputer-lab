"""``slot plan`` and ``slot verify-write``: fgate's host-side checks for one app-slot write (#48).

The pre-write image is the rehearsal device's Launcher layout (synthetic bytes): Launcher
(test) at 0x10000, MeshCore's slot app0 (ota_0) at 0x170000, mcdata, Bit Pirate's slot
bitpir (ota_1) at 0x350000 and the guest's spiffs. Artifacts are synthetic ESP32-S3 app
images built to exact lengths, so the 4 KiB rounding of the erase range can be pinned.
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from test_cli import SPIFFS_SIZE, assert_no_secrets, run
from test_compare_context import launcher_read

from cardlab import slot
from cardlab.partitions import Partition

from builders import ImageSpec, app_description, bootloader_image, esp_image

APP0, APP0_SIZE = 0x170000, 0x170000
BITPIR, BITPIR_SIZE = 0x350000, 0x3E0000
SECTOR = 0x1000


def artifact(length: int = 0x2000, *, chip_id: int = 9, hash_appended: bool = True) -> bytes:
    """A valid app image of exactly ``length`` bytes (a multiple of 16, at least 0x200)."""
    overhead = 24 + 8 + 1 + (32 if hash_appended else 0)  # header, segment header, checksum, hash
    data_length = length - overhead  # with data_length % 16 == 15 there is no padding
    assert length % 16 == 0
    assert data_length % 16 == 15
    data = app_description(project="new_app").ljust(data_length, b"\x5a")
    image = esp_image(ImageSpec([(0x3C000020, data)], chip_id=chip_id, hash_appended=hash_appended))
    assert len(image) == length
    return image


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def request(blob: bytes, **changes: Any) -> slot.SlotRequest:
    fields: dict[str, Any] = {
        "label": "app0",
        "subtype": "ota_0",
        "offset": APP0,
        "size": APP0_SIZE,
        "artifact_sha256": sha(blob),
    }
    fields.update(changes)
    return slot.SlotRequest(**fields)


@pytest.fixture
def prewrite(tmp_path: Path) -> bytes:
    """The pre-write read; the slots hold non-erased old app bytes, so any erase shows."""
    flash = bytearray(launcher_read(tmp_path, "flash-current.bin").read_bytes())
    flash[APP0 : APP0 + APP0_SIZE] = bytes([0xA5]) * APP0_SIZE
    flash[BITPIR : BITPIR + BITPIR_SIZE] = bytes([0x3C]) * BITPIR_SIZE
    return bytes(flash)


def failed(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["passed"]}


def written(prewrite: bytes, image: bytes, offset: int = APP0, erase: int | None = None) -> bytes:
    """What esptool leaves: the sectors covering the image erased, then the image written."""
    end = offset + (erase if erase is not None else -(-len(image) // SECTOR) * SECTOR)
    flash = bytearray(prewrite)
    flash[offset:end] = b"\xff" * (end - offset)
    flash[offset : offset + len(image)] = image
    return bytes(flash)


# --- plan ---


def test_plan_passes_and_reports_the_exact_erase_range(prewrite: bytes) -> None:
    image = artifact(0x2010)
    report = slot.plan(prewrite, image, request(image))
    assert report["passed"], failed(report)
    assert report["version"] == 1
    assert report["target"] == {
        "label": "app0",
        "type": "app",
        "subtype": "ota_0",
        "offset": "0x170000",
        "size": "0x170000",
    }
    assert report["write"] == {
        "offset": "0x170000",
        "length": 0x2010,
        "erase_end": "0x173000",
        "erase_bytes": 0x3000,
    }
    assert report["prewrite"]["sha256"] == sha(prewrite)
    assert report["artifact"]["sha256"] == sha(image)
    assert report["artifact"]["project"] == "new_app"


@pytest.mark.parametrize(
    ("length", "erase_bytes"),
    [
        (0x200, 0x1000),
        (0x1000, 0x1000),
        (0x1010, 0x2000),
        (0x10000, 0x10000),
        (APP0_SIZE, APP0_SIZE),
    ],
)
def test_the_erase_range_is_the_artifact_rounded_up_to_whole_sectors(
    prewrite: bytes, length: int, erase_bytes: int
) -> None:
    image = artifact(length)
    report = slot.plan(prewrite, image, request(image))
    assert report["passed"], failed(report)
    assert report["write"]["erase_bytes"] == erase_bytes
    assert report["write"]["erase_end"] == hex(APP0 + erase_bytes)


def test_an_artifact_larger_than_the_slot_fails(prewrite: bytes) -> None:
    image = artifact(APP0_SIZE + 16)
    report = slot.plan(prewrite, image, request(image))
    assert not report["passed"]
    assert {"artifact_fits_slot", "erase_range_inside_target"} <= failed(report)


def test_the_other_slot_can_be_targeted_exactly(prewrite: bytes) -> None:
    image = artifact()
    req = request(image, label="bitpir", subtype="ota_1", offset=BITPIR, size=BITPIR_SIZE)
    report = slot.plan(prewrite, image, req)
    assert report["passed"], failed(report)
    assert report["write"]["offset"] == "0x350000"


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        ({"label": "nothere"}, "target_unique"),
        ({"label": "mcdata", "subtype": "spiffs"}, "target_is_app"),
        ({"subtype": "ota_1"}, "target_subtype"),
        ({"offset": BITPIR}, "target_offset"),
        ({"size": APP0_SIZE - SECTOR}, "target_size"),
        ({"artifact_sha256": "0" * 64}, "artifact_sha256_matches"),
    ],
    ids=["missing", "data-partition", "subtype", "offset", "size", "digest"],
)
def test_a_request_that_does_not_match_exactly_fails(
    prewrite: bytes, changes: dict[str, Any], check: str
) -> None:
    image = artifact()
    report = slot.plan(prewrite, image, request(image, **changes))
    assert not report["passed"]
    assert check in failed(report)
    assert "write" not in report


def test_a_duplicated_target_label_fails(tmp_path: Path) -> None:
    # Launcher's validator allows duplicate labels on OTA apps; the gate must not pick one.
    from builders import Entry, partition_table, place

    flash = bytearray(launcher_read(tmp_path, "flash-current.bin").read_bytes())
    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x10, APP0, APP0_SIZE, "app0"),
        Entry(0, 0x11, BITPIR, BITPIR_SIZE, "app0"),
    ]
    place(flash, 0x8000, partition_table(entries))
    image = artifact()
    report = slot.plan(bytes(flash), image, request(image))
    assert "target_unique" in failed(report)


@pytest.mark.parametrize(
    ("make", "check"),
    [
        (lambda: b"\x00" * 0x1000, "artifact_is_esp_image"),
        (lambda: b"\xff" * 0x1000, "artifact_is_esp_image"),
        (lambda: artifact()[:-40], "artifact_is_esp_image"),
        (lambda: artifact(chip_id=0), "artifact_chip_esp32s3"),
        (lambda: artifact(hash_appended=False), "artifact_valid"),
        (lambda: bootloader_image(), "artifact_is_app"),
        (lambda: artifact() + b"\xff" * 16, "artifact_is_one_image"),
        (lambda: bootloader_image().ljust(0x8000, b"\xff") + artifact(), "artifact_is_app"),
    ],
    ids=[
        "zeros",
        "erased",
        "truncated",
        "esp32-chip",
        "no-hash",
        "bootloader",
        "trailing-bytes",
        "merged-image",
    ],
)
def test_an_artifact_that_is_not_exactly_one_valid_esp32s3_app_fails(
    prewrite: bytes, make: Any, check: str
) -> None:
    image = make()
    report = slot.plan(prewrite, image, request(image))
    assert not report["passed"]
    assert check in failed(report)
    assert "write" not in report


def test_a_bad_checksum_fails_even_under_a_matching_appended_hash(prewrite: bytes) -> None:
    image = bytearray(artifact(0x400))
    image[-33] ^= 0x01  # the checksum byte; then re-hash, so only the checksum is wrong
    image[-32:] = hashlib.sha256(bytes(image[:-32])).digest()
    report = slot.plan(prewrite, bytes(image), request(bytes(image)))
    assert "artifact_valid" in failed(report)
    assert report["artifact"]["sha256"] == sha(bytes(image))


@pytest.mark.parametrize("where", ["checksum", "hash"])
def test_a_corrupted_artifact_fails_even_with_its_own_digest(prewrite: bytes, where: str) -> None:
    image = bytearray(artifact(0x400))
    image[-33 if where == "checksum" else -1] ^= 0x01
    report = slot.plan(prewrite, bytes(image), request(bytes(image)))
    assert "artifact_valid" in failed(report)


def test_a_prewrite_image_that_is_not_a_complete_read_fails(prewrite: bytes) -> None:
    image = artifact()
    report = slot.plan(prewrite[:-SECTOR], image, request(image))
    assert "prewrite_size_8mib" in failed(report)


def test_a_prewrite_image_with_a_damaged_table_fails(prewrite: bytes) -> None:
    flash = bytearray(prewrite)
    flash[0x8000 + 40] ^= 0x01  # inside an entry: the table's MD5 no longer matches
    image = artifact()
    report = slot.plan(bytes(flash), image, request(image))
    assert "partition_table_valid" in failed(report)
    assert "write" not in report


def test_a_prewrite_image_without_a_table_fails_without_raising(prewrite: bytes) -> None:
    flash = bytearray(prewrite)
    flash[0x8000:0x9000] = b"\xff" * 0x1000
    image = artifact()
    report = slot.plan(bytes(flash), image, request(image))
    assert "partition_table_readable" in failed(report)
    assert not report["passed"]


# --- the range rules on their own (a valid table cannot express these layouts) ---


def part(label: str, offset: int, size: int, type_: int = 0x00, subtype: int = 0x10) -> Partition:
    return Partition(type_, subtype, offset, size, label, 0)


def test_the_erase_range_rounds_up_to_sectors() -> None:
    assert slot.erase_range(0x170000, 1) == (0x170000, 0x171000)
    assert slot.erase_range(0x170000, 0x1000) == (0x170000, 0x171000)
    assert slot.erase_range(0x170000, 0x1001) == (0x170000, 0x172000)


@pytest.mark.parametrize(
    ("others", "start", "end", "expected"),
    [
        ([], 0x10000, 0x20000, []),
        ([part("nvs", 0x9000, 0x5000, 0x01, 0x02)], 0x10000, 0x20000, []),
        ([part("next", 0x20000, 0x10000)], 0x10000, 0x20000, []),
        ([part("next", 0x1F000, 0x10000)], 0x10000, 0x20000, ["next"]),
        ([part("nvs", 0x9000, 0x8000, 0x01, 0x02)], 0x10000, 0x20000, ["nvs"]),
        ([part("inside", 0x12000, 0x1000, 0x01, 0x82)], 0x10000, 0x20000, ["inside"]),
        ([], 0x8000, 0x10000, ["bootloader and partition table"]),
        ([], 0x0, 0x1000, ["bootloader and partition table"]),
    ],
    ids=[
        "none",
        "below",
        "touching",
        "overlapping",
        "nvs-reaching-in",
        "inside",
        "table",
        "bootloader",
    ],
)
def test_conflicts_name_every_protected_region_the_range_touches(
    others: list[Partition], start: int, end: int, expected: list[str]
) -> None:
    target = part("target", start, end - start)
    assert slot.conflicts(start, end, target, [target, *others]) == expected


def test_the_target_itself_is_never_a_conflict_but_a_same_named_twin_is() -> None:
    target = part("app0", 0x10000, 0x10000)
    twin = part("app0", 0x10000, 0x10000, subtype=0x11)
    assert slot.conflicts(0x10000, 0x20000, target, [target]) == []
    assert slot.conflicts(0x10000, 0x20000, target, [target, twin]) == ["app0"]


# --- verify-write ---


def test_verify_write_passes_for_exactly_what_esptool_writes(prewrite: bytes) -> None:
    image = artifact(0x2010)
    report = slot.verify_write(prewrite, written(prewrite, image), image, request(image))
    assert report["passed"], failed(report)
    assert report["write"]["erase_end"] == "0x173000"
    assert report["postwrite"]["sha256"] == sha(written(prewrite, image))


@pytest.mark.parametrize(
    ("address", "check"),
    [
        (0x0, "unchanged_before_range"),
        (0x8000 + 4, "unchanged_before_range"),
        (0x9000, "unchanged_before_range"),
        (APP0 - 1, "unchanged_before_range"),
        (0x173000, "unchanged_after_range"),
        (APP0 + APP0_SIZE, "unchanged_after_range"),
        (BITPIR + 0x100, "unchanged_after_range"),
        (0x7FFFFF, "unchanged_after_range"),
        (APP0, "slot_holds_artifact"),
        (APP0 + 0x2010 - 1, "slot_holds_artifact"),
        (APP0 + 0x2010, "erased_tail"),
        (0x172FFF, "erased_tail"),
    ],
)
def test_verify_write_fails_on_any_byte_outside_what_was_authorized(
    prewrite: bytes, address: int, check: str
) -> None:
    image = artifact(0x2010)
    post = bytearray(written(prewrite, image))
    post[address] ^= 0x01
    report = slot.verify_write(prewrite, bytes(post), image, request(image))
    assert not report["passed"]
    assert failed(report) == {check}
    region = {c["name"]: c for c in report["checks"]}[check]
    assert region["detail"] == f"first difference at 0x{address:x}"


def test_verify_write_fails_when_an_extra_sector_was_erased(prewrite: bytes) -> None:
    image = artifact(0x2010)
    report = slot.verify_write(
        prewrite, written(prewrite, image, erase=0x4000), image, request(image)
    )
    assert failed(report) == {"unchanged_after_range"}


def test_verify_write_fails_when_the_slot_was_written_without_an_erase(prewrite: bytes) -> None:
    image = artifact(0x2010)
    post = bytearray(prewrite)
    post[APP0 : APP0 + len(image)] = image  # the old bytes after the image survive
    report = slot.verify_write(prewrite, bytes(post), image, request(image))
    assert failed(report) == {"erased_tail"}


def test_verify_write_fails_when_the_plan_no_longer_holds(prewrite: bytes) -> None:
    image = artifact()
    report = slot.verify_write(
        prewrite, written(prewrite, image), image, request(image, artifact_sha256="1" * 64)
    )
    assert not report["passed"]
    assert "plan_passed" in failed(report)
    assert "artifact_sha256_matches" in failed(report)


def test_verify_write_fails_on_an_incomplete_post_write_read(prewrite: bytes) -> None:
    image = artifact()
    report = slot.verify_write(prewrite, written(prewrite, image)[:-1], image, request(image))
    assert "postwrite_size_8mib" in failed(report)
    assert not report["passed"]


# --- command line ---

PLAN = ["--label", "app0", "--subtype", "ota_0", "--offset", "0x170000", "--size", "0x170000"]


def files(tmp_path: Path, prewrite: bytes, image: bytes) -> tuple[Path, Path, Path]:
    pre, post, fw = tmp_path / "pre.bin", tmp_path / "post.bin", tmp_path / "fw.bin"
    pre.write_bytes(prewrite)
    post.write_bytes(written(prewrite, image))
    fw.write_bytes(image)
    return pre, post, fw


def test_cli_plan_and_verify_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], prewrite: bytes
) -> None:
    image = artifact()
    pre, post, fw = files(tmp_path, prewrite, image)
    digest = ["--artifact", str(fw), "--artifact-sha256", sha(image).upper()]
    code, report, text = run(capsys, "slot", "plan", str(pre), *PLAN, *digest)
    assert code == 0, text
    assert report["version"] == 1
    assert report["write"]["offset"] == "0x170000"
    assert_no_secrets(text)
    code, report, text = run(capsys, "slot", "verify-write", str(pre), str(post), *PLAN, *digest)
    assert code == 0, text
    assert_no_secrets(text)
    code, report, _ = run(capsys, "slot", "verify-write", str(pre), str(pre), *PLAN, *digest)
    assert code == 1
    assert not report["passed"]


def test_cli_rejects_bad_arguments_and_unreadable_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], prewrite: bytes
) -> None:
    image = artifact()
    pre, _, fw = files(tmp_path, prewrite, image)
    digest = ["--artifact", str(fw), "--artifact-sha256", sha(image)]
    code, _, _ = run(capsys, "slot", "plan", str(tmp_path / "missing.bin"), *PLAN, *digest)
    assert code == 2
    code, _, _ = run(
        capsys, "slot", "plan", str(pre), *PLAN, "--artifact", str(tmp_path / "no.bin"),
        "--artifact-sha256", sha(image),
    )  # fmt: skip
    assert code == 2
    for bad in (["--subtype", "spiffs"], ["--offset", "zero"], ["--artifact-sha256", "abc"]):
        args = [*PLAN, *digest]
        args[args.index(bad[0]) + 1] = bad[1]
        with pytest.raises(SystemExit) as exit_info:
            run(capsys, "slot", "plan", str(pre), *args)
        assert exit_info.value.code == 2


def test_the_fixture_layout_is_the_rehearsal_device_layout(prewrite: bytes) -> None:
    # Guards the assumptions above: app0 and bitpir where the rehearsal device has them.
    assert SPIFFS_SIZE == 0x10000
    report = slot.plan(prewrite, artifact(), request(artifact()))
    assert report["target"]["offset"] == "0x170000"
