import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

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


def node_spiffs(*, identity: bytes | None = None, msgs: bytes = b"hello") -> bytes:
    builder = SpiffsBuilder(SPIFFS_SIZE)
    builder.add_file(
        "/identity/_main.id", identity if identity is not None else FAKE_PUBLIC + FAKE_EXPANDED
    )
    builder.add_file("/contacts3", bytes(152 * 3))
    channels = bytes(4) + b"fake".ljust(32, b"\x00") + FAKE_CHANNEL_SECRET
    builder.add_file("/channels2", channels + bytes(68 * 7))
    builder.add_file("/prefs.json", b'{"name":"fake-node"}')
    builder.add_file("/msgs", msgs)
    builder.add_file("/bl/0a1b2c3d", b"blob")
    return builder.build()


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
