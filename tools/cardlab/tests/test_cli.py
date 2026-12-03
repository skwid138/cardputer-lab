import base64
import hashlib
import json
import os
import struct
from pathlib import Path
from typing import Any

import pytest
from nvs_builder import NvsBuilder

from cardlab.cli import main
from cardlab.ed25519 import expand_seed, public_key_from_expanded

from builders import app_image, default_8mb_entries, flash_image
from spiffs_builder import SpiffsBuilder

FAKE_SEED = bytes([0x11] * 32)
FAKE_EXPANDED = expand_seed(FAKE_SEED)
FAKE_PUBLIC = public_key_from_expanded(FAKE_EXPANDED)
FAKE_CHANNEL_SECRET = bytes([0xC5] * 16) + bytes([0x3A] * 16)
SPIFFS_SIZE = 64 * 1024
SECRETS = [FAKE_EXPANDED, FAKE_EXPANDED[:32], FAKE_EXPANDED[32:], FAKE_CHANNEL_SECRET]


def node_spiffs(
    *,
    identity: bytes | None = None,
    msgs: bytes = b"hello",
    contacts: bytes | None = bytes(152 * 3),
    size: int = SPIFFS_SIZE,
    corrupt: str | None = None,
) -> bytes:
    builder = SpiffsBuilder(size)
    builder.add_file(
        "/identity/_main.id", identity if identity is not None else FAKE_PUBLIC + FAKE_EXPANDED
    )
    if contacts is None:
        builder.add_file("/contacts3", b"", header_size=0xFFFFFFFF)  # created, never written
    else:
        builder.add_file("/contacts3", contacts)
    channels = bytes(4) + b"fake".ljust(32, b"\x00") + FAKE_CHANNEL_SECRET
    builder.add_file("/channels2", channels + bytes(68 * 7))
    pages = builder.add_file("/prefs.json", b'{"name":"fake-node"}' * 20)
    builder.add_file("/msgs", msgs)
    builder.add_file("/bl/0a1b2c3d", b"blob")
    image = bytearray(builder.build())
    if corrupt == "prefs":
        image[pages[2] * 256] ^= 0x01  # break the second data page of /prefs.json
    return bytes(image)


def write_image(tmp_path: Path, name: str = "flash.bin", **kwargs: object) -> Path:
    kwargs.setdefault("entries", default_8mb_entries(spiffs_size=SPIFFS_SIZE))
    kwargs.setdefault("spiffs", node_spiffs())
    path = tmp_path / name
    path.write_bytes(bytes(flash_image(**kwargs)))  # type: ignore[arg-type]
    return path


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any], str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, (json.loads(out) if out.strip() else {}), out + err


def assert_no_secrets(text: str) -> None:
    for secret in SECRETS:
        for encoded in (secret.hex(), secret.hex().upper(), base64.b64encode(secret).decode()):
            assert encoded not in text
    assert FAKE_PUBLIC.hex() not in text  # only a short prefix of the public key is shown


def test_verify_good_image_passes_and_redacts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path)
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{hashlib.sha256(image.read_bytes()).hexdigest()}  flash.bin\n")

    code, report, text = run(
        capsys,
        "image",
        "verify",
        str(image),
        "--sha256sums",
        str(sums),
        "--expect-pubkey-prefix",
        FAKE_PUBLIC[:4].hex(),
    )

    assert code == 0, text
    assert report["version"] == 1
    assert report["passed"] is True
    meshcore = report["meshcore"]
    assert isinstance(meshcore, dict)
    assert meshcore["identity"]["keypair_consistent"] is True
    assert meshcore["identity"]["public_key_prefix"] == FAKE_PUBLIC[:4].hex()
    assert meshcore["contacts"]["records"] == 3
    assert meshcore["channels"]["configured"] == 1
    assert meshcore["other_files"] == {"count": 1, "bytes": 4}
    assert_no_secrets(text)


def test_verify_reports_each_failed_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken_identity = FAKE_PUBLIC + bytes(64)
    image = write_image(tmp_path, spiffs=node_spiffs(identity=broken_identity))
    sums = tmp_path / "SHA256SUMS"
    sums.write_text("0" * 64 + "  flash.bin\n")

    code, report, text = run(
        capsys,
        "image",
        "verify",
        str(image),
        "--sha256sums",
        str(sums),
        "--expect-pubkey-prefix",
        "deadbeef",
    )

    assert code == 1
    failed = {c["name"] for c in report["checks"] if c["passed"] is False}
    assert {
        "image_sha256_matches_sums",
        "identity_keypair_consistent",
        "identity_matches_expected_prefix",
    } <= failed
    assert_no_secrets(text)


def test_verify_detects_spiffs_formatted_for_wrong_size(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path, entries=default_8mb_entries(spiffs_size=2 * SPIFFS_SIZE))
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    failed = {c["name"] for c in report["checks"] if c["passed"] is False}
    assert "data_partition_spiffs_magic" in failed


def test_verify_corrupt_app_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = bytearray(app_image())
    app[300] ^= 0x01
    image = write_image(tmp_path, app=bytes(app))
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert report["boot_app"]["checksum_valid"] is False


def test_verify_wrong_size_image_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "short.bin"
    path.write_bytes(
        bytes(flash_image(entries=default_8mb_entries(spiffs_size=SPIFFS_SIZE)))[: 4 * 1024 * 1024]
    )
    code, report, _ = run(capsys, "image", "verify", str(path))
    assert code == 1
    failed = {c["name"] for c in report["checks"] if c["passed"] is False}
    assert "image_size_8mib" in failed


def test_verify_encrypted_looking_image_fails_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "noise.bin"
    path.write_bytes(hashlib.sha256(b"seed").digest() * (8 * 1024 * 1024 // 32))
    code, _, text = run(capsys, "image", "verify", str(path))
    assert code == 1
    assert "encrypted" in text


def test_compare_separates_data_changes_from_code_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_image(tmp_path, "a.bin", spiffs=node_spiffs(msgs=b"one"))
    second = write_image(tmp_path, "b.bin", spiffs=node_spiffs(msgs=b"two"))
    code, report, text = run(capsys, "image", "compare", str(first), str(second))

    assert code == 0
    assert report["code_identical"] is True
    assert report["identity_identical"] is True
    changed = {f["name"] for f in report["meshcore_files"] if not f["equal"]}
    assert changed == {"/msgs"}
    assert_no_secrets(text)


def test_compare_flags_identity_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = expand_seed(bytes([0x22] * 32))
    first = write_image(tmp_path, "a.bin")
    second = write_image(
        tmp_path, "b.bin", spiffs=node_spiffs(identity=public_key_from_expanded(other) + other)
    )
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["identity_identical"] is False


def test_missing_file_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, text = run(capsys, "image", "verify", str(tmp_path / "nope.bin"))
    assert code == 2
    assert "nope.bin" in text


def test_help_goes_to_stdout_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["image", "verify", "--help"])
    assert exit_info.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_bad_prefix_is_a_usage_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    image = write_image(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        main(["image", "verify", str(image), "--expect-pubkey-prefix", "xyz"])
    assert exit_info.value.code == 2


def failed_checks(report: dict[str, Any]) -> set[str]:
    return {c["name"] for c in report["checks"] if c["passed"] is False}


def test_verify_accepts_node_with_never_written_contacts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path, spiffs=node_spiffs(contacts=None))
    code, report, text = run(capsys, "image", "verify", str(image))
    assert code == 0, text
    assert report["meshcore"]["contacts"]["records"] == 0


def test_verify_fails_on_corrupted_non_identity_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = write_image(tmp_path, spiffs=node_spiffs(corrupt="prefs"))
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert "data_partition_spiffs_consistent" in failed_checks(report)


@pytest.mark.parametrize("length", [2, 8, 12, 64])
def test_expected_prefix_of_any_length_is_checked_against_the_full_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], length: int
) -> None:
    image = write_image(tmp_path)
    good = FAKE_PUBLIC.hex()[:length]
    code, _, text = run(capsys, "image", "verify", str(image), "--expect-pubkey-prefix", good)
    assert code == 0
    bad = ("0" if good[-1] != "0" else "1").join([good[:-1], ""])
    code, _, text = run(capsys, "image", "verify", str(image), "--expect-pubkey-prefix", bad)
    assert code == 1
    assert_no_secrets(text)


def test_verify_reports_no_per_file_digests(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, report, _ = run(capsys, "image", "verify", str(write_image(tmp_path)))
    assert all("sha256" not in f for f in report["meshcore"]["files"])


def test_verify_boots_factory_when_otadata_is_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from builders import Entry

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x00, 0x10000, 0x330000, "app0"),  # factory, labelled app0 for the builder
        Entry(0, 0x10, 0x340000, 0x330000, "ota_0"),
        Entry(1, 0x82, 0x670000, SPIFFS_SIZE, "spiffs"),
    ]
    code, report, text = run(capsys, "image", "verify", str(write_image(tmp_path, entries=entries)))
    assert code == 0, text
    assert report["boot_app"]["partition"] == "app0"


def test_non_utf8_sums_file_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sums = tmp_path / "SHA256SUMS"
    sums.write_bytes(b"\xff\xfe\x00garbage")
    code, _, _ = run(
        capsys, "image", "verify", str(write_image(tmp_path)), "--sha256sums", str(sums)
    )
    assert code == 2


def test_out_of_range_spiffs_page_reports_instead_of_crashing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/identity/_main.id", FAKE_PUBLIC + FAKE_EXPANDED)
    pages = builder.add_file("/prefs.json", b"x" * 300)
    builder.set_index_entry(pages[0], 1, 0x7FFF)
    code, report, _ = run(
        capsys, "image", "verify", str(write_image(tmp_path, spiffs=builder.build()))
    )
    assert code == 1
    assert "data_partition_spiffs_consistent" in failed_checks(report)


@pytest.mark.parametrize(
    "second_spiffs",
    [b"\xff" * SPIFFS_SIZE, "formatted-for-half"],
    ids=["erased", "wrong-size"],
)
def test_compare_fails_when_second_read_lost_the_data_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], second_spiffs: object
) -> None:
    if second_spiffs == "formatted-for-half":
        half = node_spiffs(size=SPIFFS_SIZE // 2)
        second_spiffs = half + b"\xff" * (SPIFFS_SIZE // 2)
    assert isinstance(second_spiffs, bytes)
    first = write_image(tmp_path, "a.bin")
    second = write_image(tmp_path, "b.bin", spiffs=second_spiffs)
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["passed"] is False


def test_compare_fails_when_boot_slot_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_image(tmp_path, "a.bin", ota=(1, None))
    second = write_image(tmp_path, "b.bin", ota=(1, 2))
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["boot_slot_identical"] is False


def test_compare_fails_on_truncated_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_image(tmp_path, "a.bin")
    second = tmp_path / "b.bin"
    second.write_bytes(first.read_bytes()[: -64 * 1024])
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["same_size"] is False


def test_compare_region_names_cannot_collide_with_partition_labels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_image(tmp_path, "a.bin")
    _, report, _ = run(capsys, "image", "compare", str(first), str(first))
    names = [r["name"] for r in report["regions"]]
    assert "partition:spiffs" in names
    assert len(names) == len(set(names))


def test_unexpected_internal_error_exits_one_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from cardlab import image as image_module

    def explode(*args: object, **kwargs: object) -> None:
        raise struct.error("synthetic")

    monkeypatch.setattr(image_module, "verify", explode)
    code, _, text = run(capsys, "image", "verify", str(write_image(tmp_path)))
    assert code == 1
    assert "internal error" in text
    assert "Traceback" not in text


# --- compare must not equate "unknown" or "identically broken" with success ---


def spiffs_without_identity() -> bytes:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/prefs.json", b'{"name":"fake-node"}')
    return builder.build()


@pytest.mark.parametrize(
    "spiffs",
    [spiffs_without_identity(), b"\xff" * SPIFFS_SIZE, node_spiffs(corrupt="prefs")],
    ids=["no-identity", "unreadable-spiffs", "damaged-file"],
)
def test_compare_fails_when_both_reads_share_a_defect(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], spiffs: bytes
) -> None:
    first = write_image(tmp_path, "a.bin", spiffs=spiffs)
    second = write_image(tmp_path, "b.bin", spiffs=spiffs)
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["passed"] is False


def test_compare_fails_when_second_read_has_damaged_files_despite_valid_magic(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = write_image(tmp_path, "a.bin")
    second = write_image(tmp_path, "b.bin", spiffs=node_spiffs(corrupt="prefs"))
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["b"]["valid"] is False


def test_compare_fails_for_identically_corrupted_images(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = bytearray(app_image())
    app[300] ^= 0x01
    first = write_image(tmp_path, "a.bin", app=bytes(app))
    second = write_image(tmp_path, "b.bin", app=bytes(app))
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert code == 1
    assert report["identical"] is True
    assert report["a"]["valid"] is False


def test_compare_reports_failed_checks_of_each_image(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = FAKE_PUBLIC + bytes(64)
    first = write_image(tmp_path, "a.bin")
    second = write_image(tmp_path, "b.bin", spiffs=node_spiffs(identity=broken))
    _, report, text = run(capsys, "image", "compare", str(first), str(second))
    assert "identity_keypair_consistent" in report["b"]["failed_checks"]
    assert report["a"]["failed_checks"] == []
    assert_no_secrets(text)


def test_verify_accepts_an_espressif_packed_448k_identity_volume(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """End-to-end check of the migration target: an identity volume packed by spiffsgen at the
    0x70000 size Launcher creates, verified inside a full image."""
    fixture = Path(__file__).parent / "fixtures" / "meshcore-node-448k.spiffs.bin"
    if not fixture.exists():
        if os.environ.get("REQUIRE_SPIFFS_ORACLE") or os.environ.get("CI"):
            pytest.fail("meshcore-node-448k.spiffs.bin missing; run make_fixtures.py")
        pytest.skip("spiffsgen fixtures not generated")
    from fixtures.make_fixtures import FAKE_SEED

    image = write_image(
        tmp_path, entries=default_8mb_entries(spiffs_size=0x70000), spiffs=fixture.read_bytes()
    )
    public = public_key_from_expanded(expand_seed(FAKE_SEED))
    code, report, text = run(
        capsys, "image", "verify", str(image), "--expect-pubkey-prefix", public.hex()[:8]
    )
    assert code == 0, text
    assert report["data_partitions"][0]["formatted_size"] == "0x70000"


def test_compare_fails_when_only_the_boot_slot_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both slots hold the same valid app, so only the boot-slot check can catch the switch."""
    from builders import place

    def with_app_in_both_slots(name: str, ota: tuple[int | None, int | None]) -> Path:
        path = write_image(tmp_path, name, ota=ota)
        flash = bytearray(path.read_bytes())
        place(flash, 0x340000, app_image())
        path.write_bytes(bytes(flash))
        return path

    first = with_app_in_both_slots("a.bin", (1, None))
    second = with_app_in_both_slots("b.bin", (1, 2))
    code, report, _ = run(capsys, "image", "compare", str(first), str(second))
    assert report["a"]["valid"]
    assert report["b"]["valid"]
    assert report["boot_slot_identical"] is False
    assert code == 1


# --- Launcher layouts: MeshCore in mcdata, a guest's LittleFS (or nothing yet) in spiffs ---

LITTLEFS_SUPERBLOCK = (b"\x01\x00\x00\x00" + b"\x00\x00\x10\x20" + b"littlefs").ljust(4096, b"\xff")


def launcher_image(tmp_path: Path, guest_data: bytes, mcdata: bytes | None = None) -> Path:
    from builders import Entry, place

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),  # MeshCore, labelled app0 for the builder
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
        Entry(1, 0x82, 0x300000, SPIFFS_SIZE, "spiffs"),
    ]
    path = write_image(
        tmp_path, "launcher.bin", entries=entries, spiffs=guest_data.ljust(SPIFFS_SIZE, b"\xff")
    )
    flash = bytearray(path.read_bytes())
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x2E0000, mcdata if mcdata is not None else node_spiffs())
    path.write_bytes(bytes(flash))
    return path


@pytest.mark.parametrize("guest", [LITTLEFS_SUPERBLOCK, b""], ids=["littlefs", "erased"])
def test_verify_accepts_a_launcher_layout_with_a_guest_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], guest: bytes
) -> None:
    image = str(launcher_image(tmp_path, guest))
    code, report, text = run(capsys, "image", "verify", image, "--resident", "mcdata")
    assert code == 0, text
    assert report["meshcore"]["partition"] == "mcdata"
    filesystems = {d["label"]: d["filesystem"] for d in report["data_partitions"]}
    assert filesystems == {"mcdata": "spiffs", "spiffs": "littlefs" if guest else "erased"}
    # Without --resident the guest is still reported, not failed; only whose identity counts
    # is left open, and that fails closed (#44).
    code, report, _ = run(capsys, "image", "verify", image)
    assert code == 1
    assert failed_checks(report) == {"identity_partition_unambiguous"}
    assert {d["label"]: d["filesystem"] for d in report["data_partitions"]} == filesystems


def test_verify_fails_when_meshcore_data_was_reformatted_as_littlefs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_image(
        tmp_path, LITTLEFS_SUPERBLOCK, mcdata=LITTLEFS_SUPERBLOCK.ljust(SPIFFS_SIZE, b"\xff")
    )
    code, report, _ = run(capsys, "image", "verify", str(image))
    assert code == 1
    assert "meshcore_identity_present" in failed_checks(report)


def test_verify_still_fails_on_an_unrecognisable_data_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    garbage = hashlib.sha256(b"x").digest() * (SPIFFS_SIZE // 32)
    code, report, _ = run(capsys, "image", "verify", str(launcher_image(tmp_path, garbage)))
    assert code == 1
    assert "data_partition_spiffs_readable" in failed_checks(report)


# --- Resident partition (--resident): MeshCore's own data partition under Launcher (#5) ---
# NULL-label SPIFFS.begin() mounts the first SPIFFS-subtype entry in table order, and
# Launcher installs reuse any partition labelled spiffs, so the resident must be the first
# and lowest-offset SPIFFS entry, must hold the identity, and must not be labelled spiffs.

RESIDENT_CHECKS = {
    "resident_partition_present",
    "resident_first_spiffs_in_table_order",
    "resident_lowest_spiffs_offset",
    "resident_size",
    "meshcore_identity_in_resident",
}


def layout_image(tmp_path: Path, data: list[tuple[str, int, bytes]]) -> Path:
    """A Launcher layout whose SPIFFS-subtype partitions are listed in the given order."""
    from builders import Entry, place

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),  # MeshCore, labelled app0 for the builder
    ] + [Entry(1, 0x82, offset, SPIFFS_SIZE, label) for label, offset, _ in data]
    path = write_image(tmp_path, "layout.bin", entries=entries, spiffs=None)
    flash = bytearray(path.read_bytes())
    place(flash, 0x10000, app_image(project="launcher"))
    for _, offset, blob in data:
        place(flash, offset, blob.ljust(SPIFFS_SIZE, b"\xff"))
    path.write_bytes(bytes(flash))
    return path


def resident(size: int = SPIFFS_SIZE) -> list[str]:
    return ["--resident", "mcdata", "--resident-size", hex(size)]


def test_resident_checks_pass_on_the_intended_layout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_image(tmp_path, LITTLEFS_SUPERBLOCK)
    code, report, text = run(capsys, "image", "verify", str(image), *resident())
    assert code == 0, text
    assert {c["name"] for c in report["checks"]} >= RESIDENT_CHECKS
    assert report["resident"] == {
        "label": "mcdata",
        "offset": "0x2e0000",
        "size": "0x10000",
        "first_in_table_order": True,
        "lowest_offset": True,
    }
    assert_no_secrets(text)


def rehearsal_1_image(tmp_path: Path) -> Path:
    """The layout read after rehearsal attempt 1 (2026-12-01, #5), with synthetic contents.

    The Stage 3 rename to mcdata never reached flash, so Bit Pirate's install reused
    MeshCore's partition, still labelled spiffs, as its own.
    """
    from builders import Entry

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(1, 0x03, 0x160000, 0x10000, "coredump"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),  # MeshCore ("meshco" on the device)
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "spiffs"),
        Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"),
    ]
    return write_image(tmp_path, "rehearsal1.bin", entries=entries)


def test_rehearsal_1_layout_passes_a_plain_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Why --resident exists: without it the shared layout looks like a healthy node.
    code, report, _ = run(capsys, "image", "verify", str(rehearsal_1_image(tmp_path)))
    assert code == 0
    assert report["meshcore"]["partition"] == "spiffs"


def test_resident_checks_fail_on_the_rehearsal_1_layout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = rehearsal_1_image(tmp_path)
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {"resident_partition_present", "meshcore_identity_in_resident"}
    assert report["resident"] is None


def test_resident_checks_fail_when_another_spiffs_entry_comes_first_in_table_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(
        tmp_path,
        [("spiffs", 0x300000, LITTLEFS_SUPERBLOCK), ("mcdata", 0x2E0000, node_spiffs())],
    )
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {"resident_first_spiffs_in_table_order"}


def test_resident_checks_fail_when_another_spiffs_entry_has_a_lower_offset(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(
        tmp_path,
        [("mcdata", 0x300000, node_spiffs()), ("spiffs", 0x2E0000, LITTLEFS_SUPERBLOCK)],
    )
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {"resident_lowest_spiffs_offset"}


def test_resident_checks_fail_when_the_identity_is_in_another_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(tmp_path, [("mcdata", 0x2E0000, b""), ("spiffs", 0x300000, node_spiffs())])
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {"meshcore_identity_in_resident"}


def test_resident_checks_fail_on_a_size_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_image(tmp_path, LITTLEFS_SUPERBLOCK)
    code, report, _ = run(capsys, "image", "verify", str(image), *resident(SPIFFS_SIZE * 2))
    assert code == 1
    assert failed_checks(report) == {"resident_size"}


def test_resident_checks_fail_on_a_duplicated_resident_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(tmp_path, [("mcdata", 0x2E0000, node_spiffs()), ("mcdata", 0x300000, b"")])
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert "resident_partition_present" in failed_checks(report)


def test_resident_size_is_optional(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    image = launcher_image(tmp_path, LITTLEFS_SUPERBLOCK)
    code, report, text = run(capsys, "image", "verify", str(image), "--resident", "mcdata")
    assert code == 0, text
    assert "resident_size" not in {c["name"] for c in report["checks"]}


@pytest.mark.parametrize(
    "args",
    [["--resident", "spiffs"], ["--resident-size", "0x70000"]],
    ids=["shared-label", "size-without-resident"],
)
def test_bad_resident_arguments_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    image = launcher_image(tmp_path, LITTLEFS_SUPERBLOCK)
    try:
        code = main(["image", "verify", str(image), *args])
    except SystemExit as exit_info:
        code = int(exit_info.code or 0)
    assert code == 2
    assert capsys.readouterr().out == ""


# --- Stage-specific checks: Launcher registry, the guest partition, and a planned delete ---
# Built like the device after rehearsal attempt 1's rename: Launcher, MeshCore (ota_0) and
# mcdata packed from 0x9000, Bit Pirate's app above them, and a registry in NVS that also
# holds secret-bearing records.

NVS_WIFI_SECRET = b"WIFI-PASSWORD-SECRET-0123456789"
NVS_BLE_SECRET = b"BLE-IRK-SECRET-" + bytes(range(16))


def registry_builder(links: dict[str, str]) -> NvsBuilder:
    b = NvsBuilder()
    b.namespace("l_wifi")
    b.string("l_wifi", "p_0000ABCD", NVS_WIFI_SECRET)
    b.namespace("bt_config.conf")
    b.blob_data("bt_config.conf", "bt_cfg_key0", NVS_BLE_SECRET)
    b.namespace("l_apps")
    for key, value in links.items():
        b.string("l_apps", key, value.encode())
    return b


def registry_nvs(links: dict[str, str]) -> bytes:
    return registry_builder(links).build()


# Launcher registers each app under its partition label (display name), plus its links.
DEVICE_LINKS = {
    "app0": "meshcore-cardputer-v",
    "s_app0": "spiffs",
    "bitpir": "bit_pirate_18_cardpu",
    "s_bitpir": "spiffs",
}


def device_image(
    tmp_path: Path,
    *,
    links: dict[str, str] | None = None,
    guest: tuple[int, int, int, bytes] | None = None,
    coredump: bool = True,
    nvs: bool = True,
    nvs_bytes: bytes | None = None,
    bitpir: bool = True,
) -> Path:
    """guest = (subtype, offset, size, contents) of a partition labelled spiffs."""
    from builders import Entry, place

    entries = [Entry(1, 0x02, 0x9000, 0x5000, "nvs" if nvs else "nvx")]
    entries += [
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
    ]
    if coredump:
        entries.append(Entry(1, 0x03, 0x160000, 0x10000, "coredump"))
    entries += [
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),  # MeshCore ("meshco" on the device)
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
    ]
    if bitpir:
        entries.append(Entry(0, 0x11, 0x350000, 0x3E0000, "bitpir"))
    if guest is not None:
        entries.append(Entry(1, guest[0], guest[1], guest[2], "spiffs"))
    entries.sort(key=lambda e: e.offset)
    path = write_image(tmp_path, "device.bin", entries=entries, spiffs=None)
    flash = bytearray(path.read_bytes())
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x2E0000, node_spiffs())
    if nvs:
        registry = registry_nvs(DEVICE_LINKS if links is None else links)
        place(flash, 0x9000, registry if nvs_bytes is None else nvs_bytes)
    if guest is not None:
        place(flash, guest[1], guest[3].ljust(guest[2], b"\xff"))
    path.write_bytes(bytes(flash))
    return path


GUEST = (0x82, 0x730000, SPIFFS_SIZE, b"")
SPIFFS_LINK = ["--deleting-spiffs-link", "spiffs"]


def check_guest(*extra: str) -> list[str]:
    return [*resident(), "--guest", "spiffs", "--guest-size", hex(SPIFFS_SIZE), *extra]


def assert_no_nvs_secrets(text: str) -> None:
    for secret in (NVS_WIFI_SECRET, NVS_BLE_SECRET):
        assert secret.decode("latin-1") not in text
        assert secret.hex() not in text


def test_registry_is_reported_and_an_unlinked_resident_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = run(capsys, "image", "verify", str(device_image(tmp_path)), *resident())
    assert code == 0, text
    assert report["launcher_registry"] == {
        "established": True,
        "problems": [],
        "apps": {
            "app0": {"registered": True, "spiffs": "spiffs", "fat": []},
            "bitpir": {"registered": True, "spiffs": "spiffs", "fat": []},
        },
    }
    assert_no_nvs_secrets(text)


@pytest.mark.parametrize("key", ["s_bitpir", "f_bitpir"])
def test_a_resident_linked_to_an_app_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    image = device_image(tmp_path, links={**DEVICE_LINKS, key: "mcdata"})
    code, report, text = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {"resident_not_linked_to_an_app"}
    assert_no_nvs_secrets(text)


def test_a_missing_nvs_partition_fails_the_registry_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = run(
        capsys, "image", "verify", str(device_image(tmp_path, nvs=False)), *resident()
    )
    assert code == 1
    assert failed_checks(report) == {
        "launcher_registry_established",
        "resident_not_linked_to_an_app",
    }


def test_two_nvs_partitions_leave_the_registry_unknown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from builders import Entry, place

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(1, 0x02, 0x160000, 0x5000, "nvs"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),
        Entry(1, 0x82, 0x2E0000, SPIFFS_SIZE, "mcdata"),
    ]
    path = write_image(tmp_path, "two-nvs.bin", entries=entries, spiffs=None)
    flash = bytearray(path.read_bytes())
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x2E0000, node_spiffs())
    place(flash, 0x9000, registry_nvs(DEVICE_LINKS))
    path.write_bytes(bytes(flash))
    code, report, _ = run(capsys, "image", "verify", str(path), *resident())
    assert code == 1
    assert {"launcher_registry_established", "resident_not_linked_to_an_app"} <= failed_checks(
        report
    )
    assert report["launcher_registry"] is None


def damaged_registry() -> bytes:
    """The device's registry, with one header damaged in the Wi-Fi namespace."""
    image = bytearray(registry_nvs(DEVICE_LINKS))
    image[64 + 1 * 32 + 4] ^= 0x01  # slot 1: the Wi-Fi password's header CRC
    return bytes(image)


def test_a_damaged_registry_fails_instead_of_reading_as_no_links(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, links={"s_bitpir": "mcdata"}, nvs_bytes=damaged_registry())
    code, report, text = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert failed_checks(report) == {
        "launcher_registry_established",
        "resident_not_linked_to_an_app",
    }
    assert report["launcher_registry"]["established"] is False
    assert_no_nvs_secrets(text)


@pytest.mark.parametrize(
    ("contents", "filesystem"),
    [
        (b"", "erased"),
        (LITTLEFS_SUPERBLOCK, "littlefs"),
        (hashlib.sha256(b"stale").digest() * (SPIFFS_SIZE // 32), "unformatted"),
    ],
    ids=["erased", "littlefs", "stale-bytes"],
)
def test_the_guest_checkpoint_passes_whatever_an_unused_guest_partition_holds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], contents: bytes, filesystem: str
) -> None:
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, contents))
    code, report, text = run(capsys, "image", "verify", str(image), *check_guest())
    assert code == 0, text
    region = contents.ljust(SPIFFS_SIZE, b"\xff")
    assert report["guest"] == {
        "label": "spiffs",
        "subtype": "spiffs",
        "offset": "0x730000",
        "size": "0x10000",
        "filesystem": filesystem,
        "sha256": hashlib.sha256(region).hexdigest(),
    }
    guest_entry = next(d for d in report["data_partitions"] if d["label"] == "spiffs")
    assert guest_entry["filesystem"] == filesystem
    assert report["meshcore"]["partition"] == "mcdata"


def test_stale_guest_bytes_still_fail_a_verify_without_guest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = hashlib.sha256(b"stale").digest() * (SPIFFS_SIZE // 32)
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, stale))
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert "data_partition_spiffs_readable" in failed_checks(report)


def test_the_guest_checkpoint_fails_without_a_guest_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = run(capsys, "image", "verify", str(device_image(tmp_path)), *check_guest())
    assert code == 1
    assert failed_checks(report) == {"guest_partition_present"}
    assert report["guest"] is None


@pytest.mark.parametrize(
    ("guest", "failed"),
    [
        ((0x83, 0x730000, SPIFFS_SIZE, b""), {"guest_subtype_spiffs"}),
        ((0x82, 0x730000, SPIFFS_SIZE * 2, b""), {"guest_size"}),
    ],
    ids=["littlefs-subtype", "wrong-size"],
)
def test_the_guest_checkpoint_fails_on_a_wrong_guest_partition(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    guest: tuple[int, int, int, bytes],
    failed: set[str],
) -> None:
    code, report, _ = run(
        capsys, "image", "verify", str(device_image(tmp_path, guest=guest)), *check_guest()
    )
    assert code == 1
    assert failed_checks(report) == failed


def test_the_guest_checkpoint_fails_when_the_guest_is_below_the_resident(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Placed in the free gap at 0x160000 (no coredump), so it overlaps nothing.
    image = device_image(tmp_path, coredump=False, guest=(0x82, 0x160000, SPIFFS_SIZE, b""))
    code, report, _ = run(capsys, "image", "verify", str(image), *check_guest())
    assert code == 1
    assert failed_checks(report) == {
        "guest_above_resident",
        "resident_lowest_spiffs_offset",
        "resident_first_spiffs_in_table_order",
    }


def test_the_guest_checkpoint_fails_when_the_guest_overlaps_another_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    overlapping = (0x82, 0x720000, SPIFFS_SIZE, b"")  # inside Bit Pirate's app
    code, report, _ = run(
        capsys, "image", "verify", str(device_image(tmp_path, guest=overlapping)), *check_guest()
    )
    assert code == 1
    assert {"guest_no_overlap", "partition_table_valid"} <= failed_checks(report)


def test_the_guest_checkpoint_fails_on_a_duplicated_guest_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = layout_image(
        tmp_path,
        [("mcdata", 0x2E0000, node_spiffs()), ("spiffs", 0x300000, b""), ("spiffs", 0x320000, b"")],
    )
    code, report, _ = run(capsys, "image", "verify", str(image), *check_guest())
    assert code == 1
    assert "guest_partition_present" in failed_checks(report)


def test_deleting_keeps_the_resident_when_only_its_64k_alignment_holds_it_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Launcher compacts SPIFFS partitions to 64 KiB boundaries, so a resident that follows a
    # 4 KiB data partition stays put even though 4 KiB packing would move it down.
    from builders import Entry, place

    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x20, 0x10000, 0x150000, "launcher"),
        Entry(1, 0x03, 0x160000, 0x10000, "coredump"),
        Entry(0, 0x10, 0x170000, 0x170000, "app0"),
        Entry(1, 0x01, 0x2E0000, 0x1000, "phy"),
        Entry(1, 0x82, 0x2F0000, SPIFFS_SIZE, "mcdata"),
        Entry(0, 0x11, 0x300000, 0x3E0000, "bitpir"),
    ]
    path = write_image(tmp_path, "aligned.bin", entries=entries, spiffs=None)
    flash = bytearray(path.read_bytes())
    place(flash, 0x10000, app_image(project="launcher"))
    place(flash, 0x2F0000, node_spiffs())
    place(flash, 0x9000, registry_nvs({"bitpir": "b", "s_bitpir": "spiffs"}))
    path.write_bytes(bytes(flash))
    code, report, text = run(
        capsys, "image", "verify", str(path), *resident(), "--deleting", "bitpir", *SPIFFS_LINK
    )
    assert code == 0, text
    assert report["deleting"]["resident_moves"] is False


def test_deleting_the_guest_app_spares_the_resident(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = run(
        capsys,
        "image",
        "verify",
        str(device_image(tmp_path)),
        *resident(),
        "--deleting",
        "bitpir",
        *SPIFFS_LINK,
    )
    assert code == 0, text
    assert report["deleting"] == {"app": "bitpir", "erases": ["bitpir"], "resident_moves": False}


def test_deleting_an_app_linked_to_the_resident_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, links={**DEVICE_LINKS, "s_bitpir": "mcdata"})
    code, report, _ = run(
        capsys, "image", "verify", str(image), *resident(), "--deleting", "bitpir", *SPIFFS_LINK
    )
    assert code == 1
    assert failed_checks(report) == {
        "resident_not_linked_to_an_app",
        "deleting_registry_as_expected",
        "deleting_app_spares_resident",
        "deleting_app_keeps_resident_in_place",  # an erased resident is not kept anywhere
    }


def test_deleting_an_app_whose_link_is_unreadable_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, links={**DEVICE_LINKS, "s_bitpir": "not a label!"})
    code, report, _ = run(
        capsys, "image", "verify", str(image), *resident(), "--deleting", "bitpir", *SPIFFS_LINK
    )
    assert code == 1
    assert failed_checks(report) == REGISTRY_UNKNOWN


REGISTRY_UNKNOWN = {
    "launcher_registry_established",
    "resident_not_linked_to_an_app",
    "deleting_app_registered",
    "deleting_registry_as_expected",
}


def test_deleting_fails_closed_on_a_damaged_registry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, nvs_bytes=damaged_registry())
    code, report, text = run(
        capsys, "image", "verify", str(image), *resident(), "--deleting", "bitpir", *SPIFFS_LINK
    )
    assert code == 1
    assert failed_checks(report) == REGISTRY_UNKNOWN
    assert report["deleting"] is None
    assert_no_nvs_secrets(text)


@pytest.mark.parametrize(
    ("links", "failed"),
    [
        ({"s_app0": "spiffs", "s_bitpir": "spiffs"}, {"deleting_app_registered"}),
        ({"app0": "m", "bitpir": "b"}, set()),
        ({**DEVICE_LINKS, "f_bitpir": "vfs"}, set()),
        ({**DEVICE_LINKS, "s_bitpir": "other"}, set()),
    ],
    ids=["app-not-registered", "link-missing", "unexpected-fat-link", "other-link"],
)
def test_deleting_requires_the_expected_registry_association(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    links: dict[str, str],
    failed: set[str],
) -> None:
    # Absent or different registry entries are never read as "nothing else is erased".
    code, report, _ = run(
        capsys,
        "image",
        "verify",
        str(device_image(tmp_path, links=links)),
        *resident(),
        "--deleting",
        "bitpir",
        *SPIFFS_LINK,
    )
    assert code == 1
    assert failed_checks(report) == {"deleting_registry_as_expected", *failed}


def test_deleting_an_app_registered_without_a_data_link_passes_when_none_is_expected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    links = {"app0": "m", "s_app0": "spiffs", "bitpir": "b"}
    code, report, text = run(
        capsys,
        "image",
        "verify",
        str(device_image(tmp_path, links=links)),
        *resident(),
        "--deleting",
        "bitpir",
        "--deleting-spiffs-link",
        "none",
    )
    assert code == 0, text
    assert report["deleting"] == {"app": "bitpir", "erases": ["bitpir"], "resident_moves": False}


def test_deleting_with_a_gap_below_the_resident_fails_because_compaction_moves_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, coredump=False)  # free space at 0x160000
    code, report, _ = run(
        capsys, "image", "verify", str(image), *resident(), "--deleting", "bitpir", *SPIFFS_LINK
    )
    assert code == 1
    assert failed_checks(report) == {"deleting_app_keeps_resident_in_place"}
    assert report["deleting"]["resident_moves"] is True


def test_deleting_an_app_below_the_resident_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path)
    code, report, _ = run(
        capsys, "image", "verify", str(image), *resident(), "--deleting", "app0", *SPIFFS_LINK
    )
    assert code == 1
    assert failed_checks(report) == {"deleting_app_keeps_resident_in_place"}


def test_deleting_a_missing_app_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, report, _ = run(
        capsys,
        "image",
        "verify",
        str(device_image(tmp_path)),
        *resident(),
        "--deleting",
        "nope",
        *SPIFFS_LINK,
    )
    assert code == 1
    assert failed_checks(report) == {
        "deleting_app_present",
        "deleting_app_registered",
        "deleting_registry_as_expected",
    }


AFTER_DELETE = {"app0": "meshcore-cardputer-v", "s_app0": "spiffs"}


def test_the_deleted_app_is_gone_from_the_table_and_the_registry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, links=AFTER_DELETE, bitpir=False)
    code, report, text = run(
        capsys, "image", "verify", str(image), *resident(), "--deleted", "bitpir"
    )
    assert code == 0, text
    assert report["deleted"] == {"app": "bitpir", "in_table": False, "in_registry": False}


@pytest.mark.parametrize(
    ("kwargs", "failed"),
    [
        ({"links": AFTER_DELETE}, {"deleted_app_not_in_table"}),
        (
            {"links": {**AFTER_DELETE, "s_bitpir": "spiffs"}, "bitpir": False},
            {"deleted_app_not_in_registry"},
        ),
        (
            {"links": {**AFTER_DELETE, "n_bitpir": "0000cafe"}, "bitpir": False},
            {"deleted_app_not_in_registry"},
        ),
        (
            {"nvs_bytes": damaged_registry(), "bitpir": False},
            {
                "deleted_app_not_in_registry",
                "launcher_registry_established",
                "resident_not_linked_to_an_app",
            },
        ),
    ],
    ids=["app-partition-left", "link-left", "backup-number-left", "registry-damaged"],
)
def test_the_post_delete_check_fails_while_any_trace_of_the_app_remains(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kwargs: dict[str, Any], failed: set[str]
) -> None:
    image = device_image(tmp_path, **kwargs)
    code, report, _ = run(capsys, "image", "verify", str(image), *resident(), "--deleted", "bitpir")
    assert code == 1
    assert failed_checks(report) == failed


def test_a_saved_guest_must_hold_the_same_bytes_at_the_final_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    saved = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, LITTLEFS_SUPERBLOCK))
    code, report, text = run(
        capsys, "image", "verify", str(saved), *check_guest("--guest-filesystem", "littlefs")
    )
    assert code == 0, text
    digest = report["guest"]["sha256"]
    same = ["--guest-filesystem", "littlefs", "--guest-sha256", digest]
    code, _, text = run(capsys, "image", "verify", str(saved), *check_guest(*same))
    assert code == 0, text
    changed = LITTLEFS_SUPERBLOCK + b"\x00"
    later = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, changed))
    code, report, _ = run(capsys, "image", "verify", str(later), *check_guest(*same))
    assert code == 1
    assert failed_checks(report) == {"guest_unchanged"}


def test_a_guest_that_lost_its_filesystem_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, guest=GUEST)
    code, report, _ = run(
        capsys, "image", "verify", str(image), *check_guest("--guest-filesystem", "littlefs")
    )
    assert code == 1
    assert failed_checks(report) == {"guest_filesystem"}


@pytest.mark.parametrize(
    "args",
    [
        ["--guest", "spiffs"],
        ["--deleting", "bitpir"],
        ["--resident", "mcdata", "--guest-size", "0x10000"],
        ["--resident", "mcdata", "--guest", "mcdata"],
        ["--resident", "mcdata", "--guest", "bad label"],
        ["--resident", "mcdata", "--deleting", "bitpir"],
        ["--resident", "mcdata", "--deleting-spiffs-link", "spiffs"],
        ["--deleted", "bitpir"],
        ["--resident", "mcdata", "--guest-filesystem", "littlefs"],
        ["--resident", "mcdata", "--guest", "spiffs", "--guest-sha256", "abc"],
        ["--resident", "mcdata", "--guest-sha256", "0" * 64],
        ["--resident", "mcdata", "--guest", "spiffs", "--guest-filesystem", "fat"],
    ],
    ids=[
        "guest-alone",
        "deleting-alone",
        "guest-size-alone",
        "guest-is-resident",
        "bad-label",
        "deleting-without-expected-link",
        "expected-link-without-deleting",
        "deleted-alone",
        "guest-filesystem-alone",
        "bad-guest-digest",
        "guest-digest-alone",
        "unknown-guest-filesystem",
    ],
)
def test_bad_stage_check_arguments_are_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    try:
        code = main(["image", "verify", str(device_image(tmp_path)), *args])
    except SystemExit as exit_info:
        code = int(exit_info.code or 0)
    assert code == 2
    assert capsys.readouterr().out == ""


# --- Guest filesystem recognition over residual metadata (issue #37) ---
# Launcher never erases a new data partition, so a guest formats its LittleFS over whatever
# the partition held before. On the rehearsal device that was the per-block header (magic and
# erase count) of an older, larger SPIFFS volume. LittleFS rewrites only the blocks it uses
# (its superblock pair, blocks 0 and 1), so SPIFFS's reader still parses the untouched
# headers. The bytes here are synthetic; only the mechanism is the device's.

FOREIGN_SPIFFS_BLOCKS = 3 * (SPIFFS_SIZE // 4096)  # the older volume was larger


def residual_spiffs_headers() -> bytes:
    """Nothing but the block headers an older, larger SPIFFS volume left in this window."""
    return SpiffsBuilder(SPIFFS_SIZE, magic_block_count=FOREIGN_SPIFFS_BLOCKS).build()


def littlefs_block(revision: int) -> bytes:
    """A block opening with a LittleFS v2 superblock: revision, tag, then the magic."""
    return (struct.pack("<I", revision) + b"\x00\x00\x10\x20" + b"littlefs").ljust(4096, b"\xff")


def with_blocks(region: bytes, blocks: dict[int, bytes]) -> bytes:
    """Replace whole 4 KiB blocks; a short block is padded as erased, never shifts the rest."""
    out = bytearray(region)
    for index, block in blocks.items():
        assert len(block) <= 4096
        out[index * 4096 : (index + 1) * 4096] = block.ljust(4096, b"\xff")
    assert len(out) == len(region)
    return bytes(out)


LITTLEFS_OVER_RESIDUE = with_blocks(
    residual_spiffs_headers(), {0: littlefs_block(1), 1: littlefs_block(2)}
)


def guest_filesystem(tmp_path: Path, capsys: pytest.CaptureFixture[str], contents: bytes) -> str:
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, contents))
    code, report, text = run(capsys, "image", "verify", str(image), *check_guest())
    assert code == 0, text
    filesystem: str = report["guest"]["filesystem"]
    return filesystem


def test_a_littlefs_formatted_over_residual_spiffs_headers_is_littlefs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression for the 2026-12-02 saved-guest checkpoint: the residue parsed as SPIFFS (with
    # the wrong formatted size), so the LittleFS superblock was never looked for.
    assert guest_filesystem(tmp_path, capsys, LITTLEFS_OVER_RESIDUE) == "littlefs"


def test_the_saved_guest_checkpoint_passes_over_residual_spiffs_headers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, LITTLEFS_OVER_RESIDUE))
    code, report, text = run(
        capsys, "image", "verify", str(image), *check_guest("--guest-filesystem", "littlefs")
    )
    assert code == 0, text
    assert report["passed"] is True


def valid_guest_spiffs(text: bytes = b"profile=rehearsal") -> bytes:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file("/profile.txt", text)
    return builder.build()


def interrupted_erase(region: bytes, block: int) -> bytes:
    """One block's header wiped, which SPIFFS tolerates and repairs at mount."""
    return with_blocks(region, {block: b"\xff" * 4096})


ERASED_BLOCK = b"\xff" * 4096
SUPERBLOCK_1, SUPERBLOCK_2 = littlefs_block(1), littlefs_block(2)


@pytest.mark.parametrize(
    ("contents", "filesystem"),
    [
        (b"", "erased"),
        (LITTLEFS_SUPERBLOCK, "littlefs"),
        (LITTLEFS_OVER_RESIDUE, "littlefs"),
        # Mid-compaction: the newer superblock copy alone, the other block erased.
        (with_blocks(residual_spiffs_headers(), {0: ERASED_BLOCK, 1: SUPERBLOCK_2}), "littlefs"),
        # Formatted over a SPIFFS volume of this very size: the rewritten pair leaves two
        # blocks without SPIFFS magic, more than SPIFFS would repair.
        (with_blocks(valid_guest_spiffs(), {0: SUPERBLOCK_1, 1: SUPERBLOCK_2}), "littlefs"),
        (valid_guest_spiffs(), "spiffs"),
        (interrupted_erase(valid_guest_spiffs(), 3), "spiffs"),
        (valid_guest_spiffs(b"littlefs littlefs littlefs"), "spiffs"),
        (residual_spiffs_headers(), "unformatted"),
        (hashlib.sha256(b"stale").digest() * (SPIFFS_SIZE // 32), "unformatted"),
        # Misleading: the magic somewhere other than a superblock's place.
        (with_blocks(residual_spiffs_headers(), {2: littlefs_block(1)}), "unformatted"),
        (with_blocks(residual_spiffs_headers(), {0: b"\xff" * 16 + b"littlefs"}), "unformatted"),
        # Both signatures: a valid SPIFFS volume (one block short of its magic, which SPIFFS
        # repairs) whose block 0 opens with a LittleFS superblock. Neither is trusted.
        (with_blocks(valid_guest_spiffs(), {0: littlefs_block(1)}), "ambiguous"),
    ],
    ids=[
        "erased",
        "clean-littlefs",
        "littlefs-over-residual-spiffs-headers",
        "littlefs-superblock-in-block-1-only",
        "littlefs-over-same-size-spiffs",
        "valid-spiffs",
        "valid-spiffs-one-interrupted-erase",
        "valid-spiffs-whose-file-mentions-littlefs",
        "residual-spiffs-headers-only",
        "stale-bytes",
        "littlefs-block-outside-the-superblock-pair",
        "magic-at-the-wrong-offset",
        "valid-spiffs-and-a-littlefs-superblock",
    ],
)
def test_the_guest_filesystem_is_recognised_by_signature(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], contents: bytes, filesystem: str
) -> None:
    assert guest_filesystem(tmp_path, capsys, contents) == filesystem


@pytest.mark.parametrize("expected", ["littlefs", "spiffs"])
def test_an_ambiguous_guest_matches_no_expected_filesystem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], expected: str
) -> None:
    both = with_blocks(valid_guest_spiffs(), {0: littlefs_block(1)})
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, both))
    code, report, _ = run(
        capsys, "image", "verify", str(image), *check_guest("--guest-filesystem", expected)
    )
    assert code == 1
    assert failed_checks(report) == {"guest_filesystem"}


def test_without_guest_littlefs_over_residual_headers_still_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Unchanged by issue #37: a data partition that is not the named guest is read as SPIFFS,
    # and residue with the wrong formatted size fails its magic check.
    image = device_image(tmp_path, guest=(0x82, 0x730000, SPIFFS_SIZE, LITTLEFS_OVER_RESIDUE))
    code, report, _ = run(capsys, "image", "verify", str(image), *resident())
    assert code == 1
    assert "data_partition_spiffs_magic" in failed_checks(report)
