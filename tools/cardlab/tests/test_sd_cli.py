"""cardlab sd status and sd plan on fake SD card trees: read-only, library files only."""

import hashlib
import json
import os
import stat
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from cardlab import sdcard
from cardlab.cli import main

from firmware_builders import (
    LITTLEFS_BY_LABEL,
    SPIFFS_DATA,
    app_blob,
    entry,
    malformed_app,
    manifest,
    merged_blob,
    write_manifest,
)

RESIDENT = merged_blob(app=app_blob(0xA00))
GUEST = merged_blob()
OTHER = merged_blob(app=app_blob(0x333))
INCOMPATIBLE = merged_blob(app=app_blob(0x444))
UNASSESSED = merged_blob(app=app_blob(0x555))
PRIVATE_NAMES = [
    "wd-20261201-101010.csv",
    "my-private-notes.txt",
    "SPIFFS.spiffs.0.bin",
    "my-private-tool.bin",
]


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any], str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    for name in PRIVATE_NAMES:  # names outside /firmware are never reported
        assert name not in out
        assert name not in err
    return code, (json.loads(out) if out.strip() else {}), err


def checks(report: dict[str, Any]) -> dict[str, bool]:
    return {c["name"]: c["passed"] for c in report["checks"]}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    guest = entry("guest", GUEST, app_slot=0x10000, data=SPIFFS_DATA, mounts=LITTLEFS_BY_LABEL)
    # Catalogued and admitted, but not wanted on the card.
    other = entry("other", OTHER, sd=False, klass="compatible-with-conditions")
    incompatible = entry("incompatible", INCOMPATIBLE, sd=False, klass="incompatible")
    unassessed = entry("unassessed", UNASSESSED, sd=False, klass="unassessed")
    guests = [guest, other, incompatible, unassessed]
    return write_manifest(tmp_path / "repo", manifest(guests, resident_blob=RESIDENT))


def put(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def card(tmp_path: Path, *, library: bool = True) -> Path:
    """A card as Launcher, MeshCore and macOS leave it, plus the library if asked."""
    root = tmp_path / "card"
    put(root, "config.conf", b'{"fake": true}')
    put(root, "config.conf.old", b"{}")
    put(root, "Launcher_error.log", b"fake log")
    put(root, "bkp/backupData.json", b"{}")
    put(root, "bkp/a1b2c3d4-Fake/SPIFFS.spiffs.0.bin", b"\x00" * 64)
    put(root, "downloads/fw.bin", b"\xe9" + b"\x00" * 63)
    put(root, "meshcore/wd-20261201-101010.csv", b"fake,track")
    put(root, ".Spotlight-V100/Store-V2/x", b"index")
    put(root, ".metadata_never_index", b"")
    put(root, "my-private-notes.txt", b"unknown file")
    if library:
        put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
        put(root, "firmware/guest/v1.0/guest.bin", GUEST)
    return root


def cache_with(repo: Path, *blobs: tuple[str, bytes]) -> Path:
    cache = repo.parent.parent / "cache"
    for ident, blob in blobs:
        put(cache, f"{ident}/v1.0/{ident}.bin", blob)
    return cache


def sd(
    capsys: pytest.CaptureFixture[str], repo: Path, *args: str
) -> tuple[int, dict[str, Any], str]:
    return run(capsys, "sd", *args, "--manifest", str(repo))


def snapshot(root: Path) -> dict[str, tuple[str, int, str]]:
    state = {}
    for path in sorted(root.rglob("*")):
        info = path.lstat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
        state[str(path.relative_to(root))] = (stat.filemode(info.st_mode), info.st_mtime_ns, digest)
    return state


# --- status ----------


def test_status_of_a_complete_card(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0, err
    assert report["version"] == 1
    states = {e["path"]: e["state"] for e in report["library"]}
    assert states == {
        "/firmware/meshcore/v1.0/meshcore.bin": "verified",
        "/firmware/guest/v1.0/guest.bin": "verified",
    }
    assert report["preserved"] == {
        "launcher": 6,
        "meshcore": 1,
        "system": 1,  # /.metadata_never_index; /.Spotlight-V100 is never entered
        "appledouble": 0,
        "unmanaged": 1,
    }
    assert report["unmanaged_in_library"] == []
    assert report["other_versions_in_library"] == []
    assert report["outside_daily_use_library"] == []
    assert any("read-only" in n for n in report["notes"])
    # Each library entry carries its class; the resident has none and isn't a library guest.
    rated = {e["id"]: (e["class"], e["daily_use_library"]) for e in report["library"]}
    assert rated == {"meshcore": (None, None), "guest": ("compatible", True)}


def test_status_reports_missing_and_modified_files(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path, library=False)
    put(root, "firmware/guest/v1.0/guest.bin", GUEST[:-1] + bytes([GUEST[-1] ^ 1]))
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 1
    states = {e["id"]: e["state"] for e in report["library"]}
    assert states == {"meshcore": "missing", "guest": "modified"}
    assert checks(report) == {
        "library_files_verified": False,
        "library_complete": False,
        "no_appledouble_files": True,
    }
    assert "FAIL library_complete: /firmware/meshcore/v1.0/meshcore.bin" in err


def test_status_after_an_interrupted_copy(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    put(root, "firmware/guest/v1.0/guest.bin", GUEST[: len(GUEST) // 2])  # truncated
    put(root, "firmware/guest/v1.0/.guest.bin.partial", GUEST[:100])  # a copier's leftover
    code, report, _ = sd(capsys, repo, "status", str(root))
    assert code == 1
    guest = next(e for e in report["library"] if e["id"] == "guest")
    assert guest["state"] == "modified"
    assert report["unmanaged_in_library"] == ["/firmware/guest/v1.0/.guest.bin.partial"]


def test_status_flags_appledouble_files_everywhere(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    put(root, "firmware/guest/v1.0/._guest.bin", b"\x00\x05\x16\x07")
    put(root, "._config.conf", b"\x00\x05\x16\x07")
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 1
    assert checks(report)["no_appledouble_files"] is False
    assert report["preserved"]["appledouble"] == 2
    # Only library paths are named; the rest is counted.
    assert report["appledouble_in_library"] == ["/firmware/guest/v1.0/._guest.bin"]
    assert "remove exactly those by hand" in err


def test_appledouble_cleanup_advice_is_targeted_and_needs_approval(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R46.4 (B7): the named library files only, by hand, with the owner's approval; never a
    card-wide cleanup that reaches Launcher's backups or MeshCore's data."""
    root = card(tmp_path)
    put(root, "firmware/guest/v1.0/._guest.bin", b"\x00\x05\x16\x07")
    put(root, "meshcore/._wd-20261201-101010.csv", b"\x00\x05\x16\x07")
    put(root, "bkp/._backupData.json", b"\x00\x05\x16\x07")
    before = snapshot(root)
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 1
    assert report["appledouble_in_library"] == ["/firmware/guest/v1.0/._guest.bin"]
    assert report["preserved"]["appledouble"] == 3
    assert "dot_clean -m" not in err
    assert (
        "NOTE 1 AppleDouble (._*) file(s) under /firmware (appledouble_in_library): with the "
        "owner's approval, remove exactly those by hand" in err
    )
    assert (
        "2 more outside /firmware, beside application data (counted, not named): review them "
        "with the owner before any change, and never clean up the whole card" in err
    )
    assert snapshot(root) == before


def test_status_keeps_other_versions_and_catalogued_entries(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    put(root, "firmware/guest/v0.9/guest.bin", b"previous known-working version")
    put(root, "firmware/meshcore/v0.4/meshcore.bin", b"an older resident")
    put(root, "firmware/some-tool/1.0/tool.bin", b"not in the manifest at all")
    put(root, "firmware/other/v1.0/other.bin", OTHER)  # in the manifest, but sd = false
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0
    other = next(e for e in report["library"] if e["id"] == "other")
    assert (other["state"], other["selected"]) == ("verified", False)
    assert report["unmanaged_in_library"] == [
        "/firmware/guest/v0.9/guest.bin",
        "/firmware/meshcore/v0.4/meshcore.bin",
        "/firmware/some-tool/1.0/tool.bin",
    ]
    # Versions the manifest doesn't list, of firmware it does: unassessed, reported, kept.
    assert report["other_versions_in_library"] == [
        "/firmware/guest/v0.9/guest.bin",
        "/firmware/meshcore/v0.4/meshcore.bin",
    ]
    assert "NOTE 2 file(s) of firmware versions the manifest doesn't list" in err


def test_status_reports_research_firmware_on_the_card_without_removing_it(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Incompatible or unassessed firmware copied to the card by hand is named, not hidden."""
    root = card(tmp_path)
    put(root, "firmware/incompatible/v1.0/incompatible.bin", INCOMPATIBLE)
    put(root, "firmware/unassessed/v1.0/unassessed.bin", UNASSESSED)
    before = snapshot(root)
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0, err  # the library itself is complete; the rest is for the owner to decide
    outside = [
        "/firmware/incompatible/v1.0/incompatible.bin",
        "/firmware/unassessed/v1.0/unassessed.bin",
    ]
    assert report["outside_daily_use_library"] == outside
    rated = {e["id"]: (e["class"], e["daily_use_library"]) for e in report["library"]}
    assert rated["incompatible"] == ("incompatible", False)
    assert rated["unassessed"] == ("unassessed", False)
    assert "NOTE on the card but outside the daily-use library" in err
    assert "cardlab never deletes" in err
    code, report, _ = sd(capsys, repo, "plan", str(root))
    assert actions(report) == {"meshcore": "skip", "guest": "skip"}
    assert report["outside_daily_use_library"] == outside
    assert snapshot(root) == before


def test_status_matches_paths_case_insensitively_like_fat(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path, library=False)
    # One spelling of /firmware: firmware/ beside FIRMWARE/ would be an ambiguous directory
    # on a case-sensitive filesystem (R46.1), which this test is not about.
    put(root, "FIRMWARE/meshcore/v1.0/meshcore.bin", RESIDENT)
    put(root, "FIRMWARE/Guest/V1.0/GUEST.BIN", GUEST)
    code, report, err = sd(capsys, repo, "status", str(root))
    guest = next(e for e in report["library"] if e["id"] == "guest")
    assert (guest["state"], guest["case_differs"]) == ("verified", True)
    assert code == 0, err


def _case_sensitive(directory: Path) -> bool:
    (directory / "probe").write_bytes(b"")
    sensitive = not (directory / "PROBE").exists()
    (directory / "probe").unlink()
    return sensitive


def test_names_differing_only_in_case_are_ambiguous(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    if not _case_sensitive(root):
        pytest.skip("needs a case-sensitive filesystem (CI's ext4)")
    put(root, "firmware/guest/v1.0/GUEST.bin", b"a second file")
    code, report, _ = sd(capsys, repo, "status", str(root))
    assert code == 1
    assert next(e for e in report["library"] if e["id"] == "guest")["state"] == "ambiguous"
    code, report, _ = sd(capsys, repo, "plan", str(root))
    assert next(a for a in report["actions"] if a["id"] == "guest")["action"] == "conflict"


def add_case_twin(root: Path, twin: str, monkeypatch: pytest.MonkeyPatch, listing: str) -> None:
    """Put ``twin`` beside the library, in directories that differ from it only in case.

    ``real`` needs a case-sensitive filesystem (CI's ext4). ``simulated`` lists the twin's
    directories and file as a case-sensitive directory would, on any filesystem; the twin file
    is never opened (it is no library path), so it needn't exist.
    """
    if listing == "real":
        if not _case_sensitive(root):
            pytest.skip("needs a case-sensitive filesystem (CI's ext4)")
        put(root, twin, b"beside the library")
        return
    parts = PurePosixPath(twin).parts
    extra = [sdcard.Item("/".join(parts[:i]), "dir", 0) for i in range(1, len(parts))]
    extra.append(sdcard.Item(twin, "file", 18))
    real_walk = sdcard._walk

    def walk(directory: Path) -> list[sdcard.Item]:
        items = real_walk(directory)
        found = {i.path for i in items}
        return sorted([*items, *(i for i in extra if i.path not in found)], key=lambda i: i.path)

    monkeypatch.setattr(sdcard, "_walk", walk)


@pytest.mark.parametrize("listing", ["real", "simulated"])
@pytest.mark.parametrize(
    ("twin", "ambiguous"),
    [
        ("FIRMWARE/notes.txt", "/firmware"),
        ("firmware/Guest/v1.0/notes.txt", "/firmware/guest"),
        ("firmware/guest/V1.0/notes.txt", "/firmware/guest/v1.0"),
    ],
)
def test_ancestors_differing_only_in_case_are_ambiguous(
    tmp_path: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    twin: str,
    ambiguous: str,
    listing: str,
) -> None:
    """R46.1: the library file's own name is unique, but a directory above it isn't on FAT."""
    root = card(tmp_path)
    add_case_twin(root, twin, monkeypatch, listing)
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 1
    guest = next(e for e in report["library"] if e["id"] == "guest")
    assert guest["state"] == "ambiguous"
    # Catalogued entries that aren't on the card stay unlisted, ambiguous directory or not.
    assert {e["id"] for e in report["library"]} == {"meshcore", "guest"}
    assert "FAIL library_files_verified: " in err
    code, report, _ = sd(capsys, repo, "plan", str(root))
    action = next(a for a in report["actions"] if a["id"] == "guest")
    assert action["action"] == "conflict"
    assert (
        f"{ambiguous} differs only in case or trailing dots from another name" in action["reason"]
    )


def test_a_trailing_dot_twin_is_ambiguous_too(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding: FAT drops trailing dots and spaces (FatFs create_name), so v1.0. and
    v1.0 would be one directory on the card."""
    root = card(tmp_path)
    put(root, "firmware/guest/v1.0./notes.txt", b"beside the library")
    code, report, _ = sd(capsys, repo, "status", str(root))
    assert code == 1
    assert next(e for e in report["library"] if e["id"] == "guest")["state"] == "ambiguous"
    code, report, _ = sd(capsys, repo, "plan", str(root))
    action = next(a for a in report["actions"] if a["id"] == "guest")
    assert action["action"] == "conflict"


@pytest.mark.parametrize("listing", ["real", "simulated"])
def test_plan_never_copies_into_a_directory_that_differs_only_in_case(
    tmp_path: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    listing: str,
) -> None:
    """R46.1: the file is missing, but which of two case twins it would land in is not known."""
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    put(root, "firmware/guest/readme.txt", b"an unmanaged file")
    add_case_twin(root, "firmware/GUEST/other.txt", monkeypatch, listing)
    cache = cache_with(repo, ("guest", GUEST))
    code, report, _ = sd(capsys, repo, "status", str(root))
    guest = next(e for e in report["library"] if e["id"] == "guest")
    assert guest["state"] == "ambiguous"  # not merely missing: where it belongs is unclear
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "skip", "guest": "conflict"}
    assert report["bytes_to_copy"] == 0


# --- plan ----------


def actions(report: dict[str, Any]) -> dict[str, str]:
    return {a["id"]: a["action"] for a in report["actions"]}


def test_plan_copies_missing_files_from_the_verified_cache(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    cache = cache_with(repo, ("guest", GUEST))
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0, err
    assert report["dry_run"] is True
    assert actions(report) == {"meshcore": "skip", "guest": "copy"}
    copy = next(a for a in report["actions"] if a["action"] == "copy")
    assert copy["path"] == "/firmware/guest/v1.0/guest.bin"
    assert copy["bytes"] == len(GUEST)
    assert report["bytes_to_copy"] == len(GUEST)
    assert not (root / "firmware" / "guest").exists()  # a plan writes nothing
    assert "COPY /firmware/guest/v1.0/guest.bin" in err


def test_plan_blocks_when_the_artifact_is_not_cached_or_wrong(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path, library=False)
    cache = cache_with(repo, ("meshcore", RESIDENT[:-1]))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "blocked", "guest": "blocked"}
    reasons = {a["id"]: a["reason"] for a in report["actions"]}
    assert "cached artifact mismatch" in reasons["meshcore"]
    assert "run cardlab fw fetch guest@v1.0" in reasons["guest"]
    assert checks(report)["artifacts_available"] is False


def test_plan_never_copies_a_malformed_artifact_even_when_its_digest_is_pinned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R45.1: the cache holds the pinned bytes, but the app image fails its checksum."""
    broken = merged_blob(app=malformed_app("checksum"))
    guest = entry("guest", broken, app_slot=0x10000, data=SPIFFS_DATA, mounts=LITTLEFS_BY_LABEL)
    repo = write_manifest(tmp_path / "repo", manifest([guest], resident_blob=RESIDENT))
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    cache = cache_with(repo, ("guest", broken))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "skip", "guest": "blocked"}
    reason = next(a["reason"] for a in report["actions"] if a["id"] == "guest")
    assert reason == (
        "cached artifact invalid (app checksum is invalid); review its pin in the manifest"
    )
    assert checks(report)["artifacts_available"] is False


WRONG_CHIP = merged_blob(app=app_blob(chip_id=0))  # an ESP32 build, otherwise sound


def test_plan_never_proposes_an_artifact_built_for_another_chip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R64.1: sound, correctly pinned and admitted by class, but its app is for the ESP32."""
    guest = entry("guest", WRONG_CHIP, app_slot=0x10000, data=SPIFFS_DATA, mounts=LITTLEFS_BY_LABEL)
    repo = write_manifest(tmp_path / "repo", manifest([guest], resident_blob=RESIDENT))
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    cache = cache_with(repo, ("guest", WRONG_CHIP))
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "skip", "guest": "blocked"}
    reason = "its app is built for esp32 (chip id 0), not the Cardputer's ESP32-S3 (chip id 9)"
    assert next(a["reason"] for a in report["actions"] if a["id"] == "guest") == reason
    assert checks(report)["selection_allowed"] is False
    assert checks(report)["artifacts_available"] is True
    assert report["bytes_to_copy"] == 0
    assert f"BLOCKED /firmware/guest/v1.0/guest.bin: {reason}" in err
    # Already on the card (copied by hand, say): still never kept as part of the library.
    put(root, "firmware/guest/v1.0/guest.bin", WRONG_CHIP)
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert (code, actions(report)) == (1, {"meshcore": "skip", "guest": "blocked"})
    code, report, _ = sd(capsys, repo, "status", str(root))
    state, blockers = readiness(report)
    assert state == "not-ready"
    assert "built for another chip: /firmware/guest/v1.0/guest.bin" in blockers


def test_plan_never_copies_from_a_symlinked_cache_directory(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R45.3: the pinned file, but reached through a symlink below the cache root."""
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    put(tmp_path / "outside", "v1.0/guest.bin", GUEST)
    cache = cache_with(repo)
    cache.mkdir(parents=True)
    (cache / "guest").symlink_to(tmp_path / "outside")
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "skip", "guest": "blocked"}
    reason = next(a["reason"] for a in report["actions"] if a["id"] == "guest")
    assert reason.startswith("cached artifact mismatch (guest in the cache is a symlink")


def test_plan_never_overwrites_or_writes_through_anything(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", b"modified by hand")
    put(root, "firmware/guest", b"a file where a directory must be")
    cache = cache_with(repo, ("meshcore", RESIDENT), ("guest", GUEST))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report) == {"meshcore": "conflict", "guest": "conflict"}
    reasons = {a["id"]: a["reason"] for a in report["actions"]}
    assert "never overwritten" in reasons["meshcore"]
    assert "/firmware/guest is a file, not a directory" in reasons["guest"]
    assert {a["action"] for a in report["actions"]} <= {"copy", "skip", "conflict", "blocked"}


def test_plan_refuses_a_symlinked_library_path(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    target = root / "firmware" / "guest" / "v1.0" / "guest.bin"
    target.unlink()
    target.symlink_to(tmp_path / "elsewhere.bin")
    cache = cache_with(repo, ("guest", GUEST))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert actions(report)["guest"] == "conflict"
    assert "not-a-file" in next(a for a in report["actions"] if a["id"] == "guest")["reason"]


def test_plan_on_a_full_card(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = card(tmp_path, library=False)
    cache = cache_with(repo, ("meshcore", RESIDENT), ("guest", GUEST))
    block = 32 * 1024
    # Room for the files' own clusters but not for the three new directories.
    files = sum(-(-len(b) // block) * block for b in (RESIDENT, GUEST))
    monkeypatch.setattr(sdcard, "free_space", lambda _root: (files + block, block))
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1
    assert checks(report)["fits_free_space"] is False
    assert report["bytes_needed_estimate"] > report["free_bytes"]
    assert "FAIL fits_free_space" in err
    monkeypatch.setattr(sdcard, "free_space", lambda _root: (10 * files, block))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0


@pytest.mark.parametrize(
    ("ident", "blob", "reason"),
    [
        ("launcher", app_blob(0x900), "Launcher is flashed over USB"),
        (
            "incompatible",
            INCOMPATIBLE,
            "it is incompatible (binary-inspected), outside the daily-use library",
        ),
        ("unassessed", UNASSESSED, "it is unassessed (none), outside the daily-use library"),
        ("other", OTHER, "sd = false in the manifest"),
    ],
)
def test_plan_refuses_entries_that_must_not_go_on_the_card(
    tmp_path: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    ident: str,
    blob: bytes,
    reason: str,
) -> None:
    """Review finding 2: named explicitly, these are blocked, never copied (cache or not)."""
    root = card(tmp_path)
    version = "v1.0"
    cache = repo.parent.parent / "cache"
    put(cache, f"{ident}/{version}/{ident}.bin", blob)
    code, report, err = sd(capsys, repo, "plan", str(root), ident, "--cache", str(cache))
    assert code == 1
    assert actions(report) == {ident: "blocked"}
    assert reason in report["actions"][0]["reason"]
    if ident in ("incompatible", "unassessed"):
        assert report["actions"][0]["class"] == ident
        assert report["actions"][0]["daily_use_library"] is False
    # A blocked entry goes nowhere, so its conditions (other has one) aren't listed.
    assert report["conditions"] == []
    assert "CONDITION" not in err
    assert checks(report)["selection_allowed"] is False
    assert checks(report)["artifacts_available"] is True
    assert f"BLOCKED /firmware/{ident}/{version}/{ident}.bin: {reason}" in err


def test_a_refused_entry_already_on_the_card_is_still_refused(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    put(root, "firmware/incompatible/v1.0/incompatible.bin", INCOMPATIBLE)  # by hand, say
    code, report, _ = sd(capsys, repo, "plan", str(root), "incompatible")
    assert code == 1
    assert actions(report) == {"incompatible": "blocked"}


def test_default_plan_covers_only_entries_selected_for_the_card(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = card(tmp_path)
    cache = cache_with(repo, ("other", OTHER), ("incompatible", INCOMPATIBLE))
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0
    assert actions(report) == {"meshcore": "skip", "guest": "skip"}
    assert checks(report)["selection_allowed"] is True


def test_plan_surfaces_the_conditions_of_guests_it_keeps_or_copies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    condition = "never use its synthetic mass-storage mode"
    guest = entry(
        "guest",
        GUEST,
        app_slot=0x10000,
        data=SPIFFS_DATA,
        mounts=LITTLEFS_BY_LABEL,
        klass="compatible-with-conditions",
        conditions=[condition],
    )
    repo = write_manifest(tmp_path / "repo", manifest([guest], resident_blob=RESIDENT))
    root = card(tmp_path)
    code, report, err = sd(capsys, repo, "plan", str(root))
    assert code == 0, err
    assert actions(report) == {"meshcore": "skip", "guest": "skip"}
    assert report["conditions"] == [{"firmware": "guest@v1.0", "condition": condition}]
    assert f"CONDITION guest@v1.0: {condition}" in err


def readiness(report: dict[str, Any]) -> tuple[str, list[str]]:
    verdict = report["daily_use_readiness"]
    return verdict["state"], verdict["blockers"]


def test_a_passing_plan_is_not_daily_use_readiness(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R46.3: the additive copies can be made, but the card also holds firmware nobody has
    assessed for daily use. Both are reported, separately; nothing is planned away."""
    root = card(tmp_path, library=False)
    put(root, "firmware/meshcore/v1.0/meshcore.bin", RESIDENT)
    put(root, "firmware/incompatible/v1.0/incompatible.bin", INCOMPATIBLE)
    put(root, "firmware/guest/v0.9/guest.bin", b"an older version")
    put(root, "firmware/guest/v1.0/notes.txt", b"an unknown file")
    put(root, "firmware/guest/v1.0/._notes.txt", b"\x00\x05\x16\x07")
    put(root, "my-private-tool.bin", b"\xe9 an unknown binary")  # plus the fixture's /downloads
    before = snapshot(root)
    cache = cache_with(repo, ("guest", GUEST))
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0, err  # the copy plan itself is fine
    assert actions(report) == {"meshcore": "skip", "guest": "copy"}
    state, blockers = readiness(report)
    assert state == "not-ready"
    assert blockers == [
        "held-out, incompatible or unassessed firmware: "
        "/firmware/incompatible/v1.0/incompatible.bin",
        "versions the manifest doesn't list (unassessed): /firmware/guest/v0.9/guest.bin",
        "unknown files under /firmware: /firmware/guest/v1.0/notes.txt",
        "1 AppleDouble (._*) file(s)",
        "2 .bin file(s) outside /firmware (counted, not named; unassessed, and Launcher may "
        "offer them)",
    ]
    assert report["bin_files_outside_library"] == 2
    assert "READINESS not-ready: held-out, incompatible or unassessed firmware" in err
    assert "passed means only that the additive copies can be made" in err
    # Reported, not removed: the plan still proposes only the copy.
    assert {a["action"] for a in report["actions"]} == {"skip", "copy"}
    assert snapshot(root) == before


def test_readiness_is_never_more_than_a_call_for_owner_review(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R46.3: with nothing found against it, the card still needs the owner's review."""
    root = card(tmp_path)
    (root / "downloads" / "fw.bin").unlink()
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0, err
    assert readiness(report) == ("needs-owner-review", [])
    assert "owner reviews" in report["daily_use_readiness"]["basis"]
    assert "READINESS needs-owner-review" in err


def test_readiness_counts_library_files_a_plan_does_not_fix(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Status counts a missing library file against readiness; a plan that copies it doesn't,
    but a conflict it can't resolve still counts."""
    root = card(tmp_path, library=False)
    (root / "downloads" / "fw.bin").unlink()
    put(root, "firmware/meshcore/v1.0/meshcore.bin", b"modified by hand")
    cache = cache_with(repo, ("guest", GUEST))
    code, report, _ = sd(capsys, repo, "status", str(root))
    assert code == 1
    missing = "/firmware/guest/v1.0/guest.bin"
    modified = "/firmware/meshcore/v1.0/meshcore.bin"
    assert readiness(report) == (
        "not-ready",
        [f"library files not verified: {modified}, {missing}"],
    )
    code, report, _ = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 1  # the conflict fails the plan
    assert actions(report) == {"meshcore": "conflict", "guest": "copy"}
    assert readiness(report) == ("not-ready", [f"library files not verified: {modified}"])


def test_plan_never_proposes_a_removal(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Older versions, unknown files, backups and app data are reported, never planned away."""
    root = card(tmp_path, library=False)
    put(root, "firmware/guest/v0.9/guest.bin", b"previous known-working version")
    put(root, "firmware/guest/v1.0/notes.txt", b"beside a planned copy")
    cache = cache_with(repo, ("meshcore", RESIDENT), ("guest", GUEST))
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0, err
    assert actions(report) == {"meshcore": "copy", "guest": "copy"}
    planned = {a["path"] for a in report["actions"]}
    assert planned == {"/firmware/meshcore/v1.0/meshcore.bin", "/firmware/guest/v1.0/guest.bin"}
    assert report["unmanaged_in_library"] == [
        "/firmware/guest/v0.9/guest.bin",
        "/firmware/guest/v1.0/notes.txt",
    ]
    assert report["other_versions_in_library"] == ["/firmware/guest/v0.9/guest.bin"]
    assert report["preserved"]["launcher"] == 6
    assert report["preserved"]["meshcore"] == 1
    assert "the plan proposes no removals" in err


@pytest.fixture
def read_only_card(tmp_path: Path) -> Iterator[Path]:
    root = card(tmp_path)
    put(root, "firmware/guest/v1.0/._guest.bin", b"\x00\x05\x16\x07")
    paths = [*sorted(root.rglob("*"), reverse=True), root]
    for path in paths:
        path.chmod(path.stat().st_mode & ~0o222)
    yield root
    for path in paths:
        path.chmod(path.stat().st_mode | 0o200)


def test_status_and_plan_leave_the_card_untouched(
    read_only_card: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root ignores file permissions")
    before = snapshot(read_only_card)
    cache = cache_with(repo, ("meshcore", RESIDENT), ("guest", GUEST))
    code, report, err = sd(capsys, repo, "status", str(read_only_card))
    assert (code, checks(report)["no_appledouble_files"]) == (1, False), err
    code, report, err = sd(capsys, repo, "plan", str(read_only_card), "--cache", str(cache))
    assert code == 0, err
    assert actions(report) == {"meshcore": "skip", "guest": "skip"}
    assert snapshot(read_only_card) == before


def refuse_directories(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Make opening any directory with one of these names (any case) fail as macOS refuses a
    card's .Spotlight-V100 to a process without Full Disk Access: EPERM, whatever its mode."""
    real = os.scandir
    refused = {n.casefold() for n in names}

    def scandir(path: Any = ".") -> Any:
        if Path(path).name.casefold() in refused:
            raise PermissionError(1, "Operation not permitted", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)  # the module sdcard reads it from


def test_system_metadata_directories_are_listed_but_never_entered(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Found on the real card (2026-12-06): sd status and sd plan stopped with an internal
    # PermissionError at /.Spotlight-V100 instead of reporting.
    root = card(tmp_path)
    put(root, ".fseventsd/fseventsd-uuid", b"x")
    put(root, ".TRASHES/501/._x.bin", b"\x00\x05\x16\x07")
    refuse_directories(monkeypatch, ".Spotlight-V100", ".fseventsd", ".Trashes")
    cache = cache_with(repo, ("meshcore", RESIDENT), ("guest", GUEST))
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0, err
    # Their files go uncounted: only /.metadata_never_index is a system file outside them.
    assert (report["preserved"]["system"], report["preserved"]["appledouble"]) == (1, 0)
    code, report, err = sd(capsys, repo, "plan", str(root), "--cache", str(cache))
    assert code == 0, err
    assert actions(report) == {"meshcore": "skip", "guest": "skip"}


def test_only_top_level_system_directories_go_unread(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Under /firmware a name like .fseventsd is just another unknown directory.
    root = card(tmp_path)
    put(root, "firmware/.fseventsd/x.bin", b"\x00")
    code, report, err = sd(capsys, repo, "status", str(root))
    assert code == 0, err
    assert report["unmanaged_in_library"] == ["/firmware/.fseventsd/x.bin"]


def test_another_unreadable_directory_still_stops_the_scan(
    tmp_path: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Anything outside the system metadata may hide library files or .bin files Launcher would
    # offer, so it is never skipped: no report, and a failing exit code.
    root = card(tmp_path)
    refuse_directories(monkeypatch, "bkp")
    code, report, err = sd(capsys, repo, "status", str(root))
    assert (code, report, "PermissionError" in err) == (1, {}, True)


def test_sd_usage_errors(tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = card(tmp_path)
    code, _, err = sd(capsys, repo, "status", str(tmp_path / "missing"))
    assert (code, "is not a directory" in err) == (2, True)
    code, _, err = sd(capsys, repo, "plan", str(root), "nobody")
    assert (code, "nobody is not in the manifest" in err) == (2, True)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("config.conf", "launcher"),
        ("config.conf.old", "launcher"),
        ("CONFIG.CONF", "launcher"),
        ("Launcher_error.log", "launcher"),
        ("bkp/a/SPIFFS.spiffs.0.bin", "launcher"),
        ("Downloads/fw.bin", "launcher"),
        ("meshcore/wd-1.csv", "meshcore"),
        (".Spotlight-V100/x", "system"),
        (".metadata_never_index", "system"),
        ("firmware/.DS_Store", "system"),
        ("._x.bin", "appledouble"),
        ("bkp/._x.bin", "appledouble"),
        ("firmware/a/b/c.bin", "library"),
        ("Firmware/a/b/c.bin", "library"),
        ("firmware", "unmanaged"),
        ("sub/config.conf", "unmanaged"),
        ("firmware.bin", "unmanaged"),
        ("bkpx/file", "unmanaged"),
    ],
)
def test_path_categories(path: str, expected: str) -> None:
    assert sdcard.category(path) == expected
