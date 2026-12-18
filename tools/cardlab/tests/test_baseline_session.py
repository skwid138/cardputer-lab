"""A baseline binding through the real gate code (tools/recovery, #9).

recovery.sh's ``_session_load`` and ``_session_verify`` run here against this package's real
cardlab, as test_rollback_context.py does for the MeshCore layouts; the bats stub in
tools/recovery/tests/baseline.bats models exactly what these tests pin:

- a session with ``layout: baseline`` verifies its image with ``--baseline``, and passes only
  a non-MeshCore image whose report says ``mode: baseline``;
- it refuses every MeshCore image (standalone or Launcher), whatever else is right;
- the MeshCore sessions (standalone, launcher) still refuse a baseline image;
- a baseline session carries no layout context: one with any context key is invalid.

All contents are synthetic.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_baseline_verify import (
    factory_app_image,
    factory_ota_image,
    littlefs_identity_volume,
    other_spiffs,
)
from test_cli import LITTLEFS_SUPERBLOCK, write_image
from test_compare_context import launcher_read
from test_rollback_context import LAUNCHER, RECOVERY, with_sums


def gate_verify(
    tmp_path: Path, image: Path, layout: str, *, sums_text: str | None = None, **context: str
) -> tuple[int, dict[str, Any] | None, str]:
    """Load a session binding ``image`` and run ``_session_verify``: its status, the report
    it wrote (None if none) and its stderr. SHA256SUMS lists the image as it is now, or holds
    ``sums_text``."""
    sums = with_sums(image)
    if sums_text is not None:
        sums.write_text(sums_text)
    session = tmp_path / "session.json"
    session.write_text(
        json.dumps(
            {
                "version": 1,
                "kind": "cardputer-lab recovery session",
                "created_utc": "20261213T000000Z",
                "phase": "rehearsal",
                "device_mac": "02:00:00:00:00:01",
                "backup_dir": str(image.parent.resolve()),
                "image": str(image.resolve()),
                "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                "layout": layout,
                **context,
            }
        )
    )
    report = tmp_path / "report.json"
    report.unlink(missing_ok=True)
    script = (
        'source "$1" && cardlab() { "$PYTHON" -m cardlab "$@"; } && '
        '_session_load "$2" && _session_verify "$3"'
    )
    env = dict(os.environ, IMG=str(image), B=str(image.parent), PYTHON=sys.executable)
    proc = subprocess.run(
        ["bash", "-c", script, "bash", str(RECOVERY), str(session), str(report)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    written = json.loads(report.read_text()) if report.exists() else None
    return proc.returncode, written, proc.stderr


def launcher_without_meshcore(tmp_path: Path) -> Path:
    return launcher_read(tmp_path, "flash.bin", mcdata=other_spiffs(), guest=LITTLEFS_SUPERBLOCK)


@pytest.mark.parametrize("kind", ["erased", "littlefs", "other-spiffs", "unformatted"])
def test_a_baseline_session_passes_a_factory_image(tmp_path: Path, kind: str) -> None:
    code, report, err = gate_verify(tmp_path, factory_ota_image(tmp_path, kind), "baseline")
    assert code == 0, err
    assert report is not None
    assert report["mode"] == "baseline"
    assert report["passed"] is True


def test_a_baseline_session_passes_a_factory_app_layout(tmp_path: Path) -> None:
    code, _, err = gate_verify(tmp_path, factory_app_image(tmp_path), "baseline")
    assert code == 0, err


def test_a_baseline_session_passes_a_launcher_layout_without_meshcore(tmp_path: Path) -> None:
    code, _, err = gate_verify(tmp_path, launcher_without_meshcore(tmp_path), "baseline")
    assert code == 0, err


def test_a_baseline_session_refuses_a_standalone_meshcore_image(tmp_path: Path) -> None:
    code, report, _ = gate_verify(tmp_path, write_image(tmp_path), "baseline")
    assert code != 0
    assert report is not None
    assert report["passed"] is False


def test_a_baseline_session_refuses_a_launcher_meshcore_image(tmp_path: Path) -> None:
    image = launcher_read(tmp_path, "flash.bin", guest=LITTLEFS_SUPERBLOCK)
    code, _, _ = gate_verify(tmp_path, image, "baseline")
    assert code != 0


def test_a_baseline_session_refuses_a_changed_image(tmp_path: Path) -> None:
    image = factory_ota_image(tmp_path)
    recorded = with_sums(image).read_text()
    flash = bytearray(image.read_bytes())
    flash[0x7F8000] ^= 0x01  # inside coredump: only the checksum notices
    image.write_bytes(bytes(flash))
    code, report, _ = gate_verify(tmp_path, image, "baseline", sums_text=recorded)
    assert code != 0
    assert report is not None
    assert report["image"]["sha256_matches_sums"] is False


@pytest.mark.parametrize(
    "image_of",
    [factory_ota_image, factory_app_image, launcher_without_meshcore],
    ids=["factory-ota", "factory-app", "launcher"],
)
def test_the_meshcore_sessions_still_refuse_a_baseline_image(tmp_path: Path, image_of: Any) -> None:
    image = image_of(tmp_path)
    assert gate_verify(tmp_path, image, "standalone")[0] != 0
    assert gate_verify(tmp_path, image, "launcher", **LAUNCHER)[0] != 0
    assert gate_verify(tmp_path, image, "baseline")[0] == 0


@pytest.mark.parametrize("key", sorted(LAUNCHER))
def test_a_baseline_session_with_a_layout_context_is_invalid(tmp_path: Path, key: str) -> None:
    code, report, _ = gate_verify(
        tmp_path, factory_ota_image(tmp_path), "baseline", **{key: LAUNCHER[key]}
    )
    assert code != 0
    assert report is None  # refused when the session was loaded, before cardlab ran


@pytest.mark.parametrize("layout", ["Baseline", "baseline ", "factory", "none", ""])
def test_another_layout_name_is_invalid(tmp_path: Path, layout: str) -> None:
    code, report, _ = gate_verify(tmp_path, factory_ota_image(tmp_path), layout)
    assert code != 0
    assert report is None


def rbind_baseline(backup: Path) -> tuple[int, str, Path]:
    """The real ``rbind --phase rehearsal --baseline`` with this package's real cardlab, for
    the image ``backup/flash.bin`` in a backup root of its own: its status, its output and
    the session path."""
    image = backup / "flash.bin"
    (backup / "mac.txt").write_text("02:00:00:00:00:01\n")
    with_sums(image)
    script = (
        'source "$1" && cardlab() { "$PYTHON" -m cardlab "$@"; } && '
        "rbind --phase rehearsal --baseline"
    )
    env = dict(
        os.environ, BK=str(backup.parent), B=str(backup), IMG=str(image), PYTHON=sys.executable
    )
    proc = subprocess.run(
        ["bash", "-c", script, "bash", str(RECOVERY)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr, backup.parent / "recovery-session.json"


def backup_dir(tmp_path: Path) -> Path:
    backup = tmp_path / "root" / "dx0"
    backup.mkdir(parents=True)
    return backup


def test_rbind_baseline_binds_a_factory_image(tmp_path: Path) -> None:
    # The control for the refusal below: this harness can bind.
    backup = backup_dir(tmp_path)
    factory_ota_image(backup)
    code, out, session = rbind_baseline(backup)
    assert code == 0, out
    assert "RBIND-OK phase rehearsal: baseline rollback image" in out
    assert json.loads(session.read_text())["layout"] == "baseline"


@pytest.mark.parametrize("deleted", [False, True], ids=["live", "deleted"])
def test_rbind_baseline_refuses_a_littlefs_stored_identity(tmp_path: Path, deleted: bool) -> None:
    # Review S1, end to end: the identity's directory and file names are stored apart.
    backup = backup_dir(tmp_path)
    write_image(backup, spiffs=littlefs_identity_volume(deleted=deleted))
    code, out, session = rbind_baseline(backup)
    assert code != 0
    assert "FAIL meshcore_identity_absent" in out
    assert "nothing was bound" in out
    assert not session.exists()
