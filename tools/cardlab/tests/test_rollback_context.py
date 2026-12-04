"""The layout contexts that rgate verifies a rollback image with (tools/recovery, #47).

recovery.sh's ``_session_verify`` runs exactly these ``cardlab image verify`` argument lists,
and tools/recovery/tests/rgate-session.bats stubs cardlab on the behaviour pinned here:

- a standalone image verifies without a context, has exactly one SPIFFS partition (named
  ``spiffs``), and fails with a Launcher context;
- a mixed (Launcher) image verifies with exactly its context, which always names the
  resident. Without one it fails when the guest's LittleFS sits over residual SPIFFS headers
  (#37). With a clean guest a plain verify passes today (#52 makes it fail, since the
  identity's partition is then ambiguous); rgate's standalone context therefore also
  requires the standalone shape, which no mixed image has, so it fails closed either way;
- a wrong context value, or a byte changed after the checksums were recorded, fails.

All contents are synthetic; the mixed layout is the rehearsal device's, the bytes are not.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    LITTLEFS_OVER_RESIDUE,
    LITTLEFS_SUPERBLOCK,
    SPIFFS_SIZE,
    assert_no_secrets,
    run,
    write_image,
)
from test_compare_context import launcher_read

SIZE = hex(SPIFFS_SIZE)
RECOVERY = Path(__file__).resolve().parents[2] / "recovery" / "recovery.sh"


def launcher_context(
    *,
    resident: str = "mcdata",
    resident_size: str = SIZE,
    guest: str = "spiffs",
    guest_size: str = SIZE,
    guest_filesystem: str = "littlefs",
) -> list[str]:
    """The flags in the order _session_verify passes them."""
    return [
        *("--resident", resident, "--resident-size", resident_size),
        *("--guest", guest, "--guest-size", guest_size),
        *("--guest-filesystem", guest_filesystem),
    ]


def with_sums(image: Path) -> Path:
    """A backup dir's SHA256SUMS listing the image by its own name, as rbind expects."""
    sums = image.parent / "SHA256SUMS"
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    sums.write_text(f"{digest}  {image.name}\n")
    return sums


def verify(
    capsys: pytest.CaptureFixture[str], image: Path, *context: str
) -> tuple[int, dict[str, Any], str]:
    return run(
        capsys, "image", "verify", str(image), "--sha256sums", str(with_sums(image)), *context
    )


def spiffs_labels(report: dict[str, Any]) -> list[str]:
    """What rgate's standalone shape check reads from the report."""
    return [
        p["label"]
        for p in report["partition_table"]["partitions"]
        if p["type"] == "data" and p["subtype"] == "spiffs"
    ]


def test_a_standalone_image_passes_without_a_context_and_has_the_standalone_shape(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, text = verify(capsys, write_image(tmp_path))
    assert code == 0, text
    assert spiffs_labels(report) == ["spiffs"]
    assert_no_secrets(text)


def test_a_standalone_image_fails_with_a_launcher_context(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, _ = verify(capsys, write_image(tmp_path), *launcher_context())
    assert code == 1


def test_a_mixed_image_passes_with_its_context_and_not_without(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=LITTLEFS_OVER_RESIDUE)
    code, report, text = verify(capsys, image, *launcher_context())
    assert code == 0, text
    assert spiffs_labels(report) == ["mcdata", "spiffs"]
    assert_no_secrets(text)
    code, _, _ = verify(capsys, image)
    assert code == 1


def test_a_mixed_image_with_a_clean_guest_never_has_the_standalone_shape(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Whether a plain verify passes here (before #52) or fails (after it), the report still
    # carries the table, and its shape is what makes rgate refuse a standalone binding.
    image = launcher_read(tmp_path, "flash-current.bin", guest=LITTLEFS_SUPERBLOCK)
    code, report, text = verify(capsys, image)
    assert code in (0, 1), text
    assert spiffs_labels(report) == ["mcdata", "spiffs"]


@pytest.mark.parametrize(
    "context",
    [
        launcher_context(guest_filesystem="erased"),
        launcher_context(resident_size=hex(2 * SPIFFS_SIZE)),
        launcher_context(guest_size=hex(2 * SPIFFS_SIZE)),
        launcher_context(guest="vfs"),
        launcher_context(resident="app0"),
    ],
    ids=["guest-filesystem", "resident-size", "guest-size", "guest-label", "resident-label"],
)
def test_a_mixed_image_fails_with_a_wrong_context_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], context: list[str]
) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=LITTLEFS_OVER_RESIDUE)
    code, _, _ = verify(capsys, image, *context)
    assert code == 1


def test_a_mixed_image_changed_after_its_checksums_were_recorded_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=LITTLEFS_OVER_RESIDUE)
    sums = with_sums(image)
    data = bytearray(image.read_bytes())
    data[0x7F0000] ^= 0x01  # free space: only the checksum can notice
    image.write_bytes(bytes(data))
    code, report, _ = run(
        capsys, "image", "verify", str(image), "--sha256sums", str(sums), *launcher_context()
    )
    assert code == 1
    assert report["image"]["sha256_matches_sums"] is False


# --- the real argv: recovery.sh's _session_verify, run against the real cardlab ---


def session_verify(tmp_path: Path, image: Path, layout: str, **context: str) -> int:
    """Run rgate's _session_load and _session_verify (bash, jq) on a complete session for
    ``image``; cardlab is this package, so the argument list under test is exactly the one
    the gate builds from the loaded session."""
    with_sums(image)
    session = tmp_path / "session.json"
    session.write_text(
        json.dumps(
            {
                "version": 1,
                "kind": "cardputer-lab recovery session",
                "created_utc": "20261203T000000Z",
                "phase": "migration",
                "device_mac": "02:00:00:00:00:01",
                "backup_dir": str(image.parent.resolve()),
                "image": str(image.resolve()),
                "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                "layout": layout,
                **context,
            }
        )
    )
    script = (
        'source "$1" && cardlab() { "$PYTHON" -m cardlab "$@"; } && '
        '_session_load "$2" && _session_verify "$3"'
    )
    env = dict(os.environ, IMG=str(image), B=str(image.parent), PYTHON=sys.executable)
    proc = subprocess.run(
        ["bash", "-c", script, "bash", str(RECOVERY), str(session), str(tmp_path / "report.json")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode


LAUNCHER = {
    "resident": "mcdata",
    "resident_size": SIZE,
    "guest": "spiffs",
    "guest_size": SIZE,
    "guest_filesystem": "littlefs",
}


@pytest.mark.parametrize(
    "guest", [LITTLEFS_OVER_RESIDUE, LITTLEFS_SUPERBLOCK], ids=["residue", "clean"]
)
def test_the_gate_passes_a_mixed_image_with_its_launcher_session(
    tmp_path: Path, guest: bytes
) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=guest)
    assert session_verify(tmp_path, image, "launcher", **LAUNCHER) == 0


@pytest.mark.parametrize(
    "guest", [LITTLEFS_OVER_RESIDUE, LITTLEFS_SUPERBLOCK], ids=["residue", "clean"]
)
def test_the_gate_refuses_a_mixed_image_bound_as_standalone(tmp_path: Path, guest: bytes) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=guest)
    assert session_verify(tmp_path, image, "standalone") != 0


def test_the_gate_passes_a_standalone_image_with_a_standalone_session(tmp_path: Path) -> None:
    assert session_verify(tmp_path, write_image(tmp_path), "standalone") == 0


def test_the_gate_refuses_a_standalone_image_bound_with_a_launcher_context(tmp_path: Path) -> None:
    assert session_verify(tmp_path, write_image(tmp_path), "launcher", **LAUNCHER) != 0


def test_the_gate_refuses_a_launcher_context_that_differs_from_the_image(tmp_path: Path) -> None:
    image = launcher_read(tmp_path, "flash-current.bin", guest=LITTLEFS_OVER_RESIDUE)
    wrong = {**LAUNCHER, "guest_filesystem": "erased"}
    assert session_verify(tmp_path, image, "launcher", **wrong) != 0
