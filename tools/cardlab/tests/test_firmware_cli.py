"""cardlab fw: manifest validation, inspect, check and fetch, through the command line."""

import http.client
import io
import json
import ssl
from pathlib import Path
from typing import Any

import pytest

from cardlab.cli import main

from builders import Entry
from firmware_builders import (
    GUEST_TABLE,
    LITTLEFS_BY_LABEL,
    MANIFEST_SOURCE,
    RESIDENT_LAYOUT,
    SPIFFS_DATA,
    SPIFFS_FIRST,
    app_blob,
    entry,
    http_server,
    malformed_app,
    manifest,
    merged_blob,
    sha256,
    toml,
    write_manifest,
)


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any], str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, (json.loads(out) if out.strip() else {}), err


def checks(report: dict[str, Any]) -> dict[str, bool]:
    return {c["name"]: c["passed"] for c in report["checks"]}


def bit_pirate_like(blob: bytes | None = None, **kwargs: Any) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "app_slot": 0x3E0000,
        "data": SPIFFS_DATA,
        "mounts": LITTLEFS_BY_LABEL,
    }
    return entry("guest", blob or merged_blob(), **(defaults | kwargs))


def setup(tmp_path: Path, guests: list[dict[str, Any]], **kwargs: Any) -> Path:
    return write_manifest(tmp_path, manifest(guests, **kwargs))


# --- the committed manifest ----------


def test_committed_manifest_is_valid_and_lists_roles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, _ = run(
        capsys, "fw", "list", "--manifest", str(MANIFEST_SOURCE), "--cache", str(tmp_path)
    )
    assert code == 0
    assert report["version"] == 1
    roles = {f["id"]: f["role"] for f in report["firmware"]}
    assert roles == {
        "launcher": "launcher",
        "zbruceli-meshcore": "resident",
        "bit-pirate": "guest",
        "bruce": "guest",
    }
    pinned = {f["id"]: f["source"]["sha256"][:8] for f in report["firmware"]}
    assert pinned == {
        "launcher": "de1f3f28",
        "zbruceli-meshcore": "f84e4a48",
        "bit-pirate": "822f66b8",
        "bruce": "e0a06966",
    }
    by_id = {f["id"]: f for f in report["firmware"]}
    assert (
        by_id["bit-pirate"]["sd_path"]
        == "/firmware/bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin"
    )
    assert by_id["launcher"]["sd_path"] is None
    assert all(f["cache"]["state"] == "missing" for f in report["firmware"])
    # The class, its validation level and the hardware records' scope stay separate fields.
    bit_pirate = by_id["bit-pirate"]["assessment"]
    assert bit_pirate["class"] == "compatible-with-conditions"
    assert bit_pirate["conditions"] == [
        "never use its USB mass-storage mode (it hands the raw SD card to the host)"
    ]
    assert bit_pirate["validation"] == "hardware-validated"
    hw = by_id["bit-pirate"]["hardware_validation"]
    assert [(h["date"], h["layout"]) for h in hw] == [
        ("2026-12-02", "launcher-3.0.0-resident"),
        ("2026-12-10", "launcher-3.0.0-resident"),
    ]
    assert all("USB mass storage" in h["not_validated"] for h in hw)
    assert hw[0]["open_issues"]
    # Stage 8 ran beside the deployed lab build, not the stock asset this manifest pins as the
    # resident, so that record's scope names the build.
    assert any("0.5.0-lab.1+8f9fc03b" in s for s in hw[1]["scope"])
    # Its install (8d) came before the lab build and the real identity: the scope keeps them apart.
    assert any("(8d)" in s and "temporary identity" in s for s in hw[1]["scope"])
    assert not any("(8d)" in s and "beside the real identity" in s for s in hw[1]["scope"])
    # The records keep their dates and sessions: rehearsal, disposable session S1, Stage 8.
    assert [h["date"] for h in by_id["launcher"]["hardware_validation"]] == [
        "2026-12-02",
        "2026-12-10",
    ]
    assert [h["date"] for h in by_id["zbruceli-meshcore"]["hardware_validation"]] == [
        "2026-12-02",
        "2026-12-02",
        "2026-12-06",
    ]
    assert by_id["bruce"]["assessment"]["validation"] == "binary-inspected"
    assert by_id["bruce"]["hardware_validation"] == []
    library = {f["id"]: f["daily_use_library"] for f in report["firmware"]}
    assert library == {
        "launcher": None,
        "zbruceli-meshcore": None,
        "bit-pirate": True,
        "bruce": True,
    }
    assert by_id["zbruceli-meshcore"]["assessment"]["class"] is None


def test_committed_manifest_flags_meshcore_plus_bruce_when_meshcore_keeps_spiffs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Issue #6's minimum: zbruceli MeshCore + Bruce collide where MeshCore's data is `spiffs`."""
    args = ("fw", "check", "--manifest", str(MANIFEST_SOURCE), "--cache", "/nonexistent")
    code, report, _ = run(capsys, *args, "bruce", "--resident-label", "spiffs")
    assert code == 1
    assert checks(report)["no_storage_collision"] is False
    assert report["collisions"] == [
        {
            "partition": "spiffs",
            "firmware": ["bruce@1.16.1", "zbruceli-meshcore@v0.5.0"],
            "filesystems": ["littlefs", "spiffs"],
            "effect": "formats",
        }
    ]
    assert report["layout"]["what_if"] is True


def test_committed_manifest_reproduces_rehearsal_attempt_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Attempt 1: the rename was never written, so Bit Pirate shared MeshCore's spiffs."""
    args = ("fw", "check", "--manifest", str(MANIFEST_SOURCE), "--cache", "/nonexistent")
    code, report, _ = run(capsys, *args, "bit-pirate", "--resident-label", "spiffs")
    assert code == 1
    assert report["collisions"][0]["firmware"] == ["bit-pirate@v1.8", "zbruceli-meshcore@v0.5.0"]
    # A what-if layout is hypothetical, so no hardware record applies to it.
    bp = next(f for f in report["firmware"] if f["id"] == "bit-pirate")
    assert bp["hardware_validated_in_layout"] is False
    assert any("no hardware validation in this what-if layout" in n for n in report["notes"])
    # Naming the real label is not a what-if.
    code, report, _ = run(capsys, *args, "bit-pirate", "--resident-label", "mcdata")
    assert (code, report["layout"]["what_if"]) == (0, False)
    code, report, err = run(capsys, *args, "bit-pirate")
    assert code == 0, err
    new = {p["label"]: p["offset"] for p in report["planned_layout"] if p["new"]}
    # Where Bit Pirate's spiffs landed on the device in rehearsal attempt 2 (checkpoint F).
    assert new == {"bit-pirate": "0x350000", "spiffs": "0x730000"}
    assert "not a hardware observation" in report["basis"]
    bp = next(f for f in report["firmware"] if f["id"] == "bit-pirate")
    assert bp["hardware_validated_in_layout"] is True
    assert bp["daily_use_library"] is True
    # Its condition is surfaced, in the report and on stderr, and the scope bounds its validation.
    condition = "never use its USB mass-storage mode (it hands the raw SD card to the host)"
    assert report["conditions"] == [{"firmware": "bit-pirate@v1.8", "condition": condition}]
    assert f"CONDITION bit-pirate@v1.8: {condition}" in err
    assert any("only within the recorded scope" in n for n in report["notes"])
    assert bp["artifact"] == "missing"
    assert any("not cached" in n for n in report["notes"])


def test_committed_manifest_bit_pirate_and_bruce_do_not_fit_together(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = ("fw", "check", "--manifest", str(MANIFEST_SOURCE), "--cache", "/nonexistent")
    code, report, _ = run(capsys, *args, "bit-pirate", "bruce")
    assert code == 1
    assert checks(report)["bit-pirate@v1.8_fits"] is True
    assert checks(report)["bruce@1.16.1_fits"] is False
    assert checks(report)["one_guest_at_a_time"] is False
    # Bruce isn't placed, so its mounts aren't counted: no collision on Bit Pirate's spiffs.
    assert checks(report)["no_storage_collision"] is True
    mounted = [m["firmware"] for m in report["mounts"]]
    assert mounted == ["zbruceli-meshcore@v0.5.0", "bit-pirate@v1.8"]


# --- manifest validation ----------


def valid_document() -> dict[str, Any]:
    return manifest([bit_pirate_like()])


def _set(document: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    target: Any = document
    keys = path.split(".")
    for key in keys[:-1]:
        target = target[int(key)] if isinstance(target, list) else target[key]
    if value is _DELETE:
        del target[keys[-1]]
    else:
        target[keys[-1]] = value
    return document


_DELETE = object()
GUEST = "firmware.2"
PASSED_HERE = {
    "date": "2026-12-02",
    "layout": "test-resident",
    "result": "passed",
    "scope": ["installed"],
    "evidence": "synthetic",
}


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (f"{GUEST}.formats_on_fail", "at-boot", "is not a known field"),
        (f"{GUEST}.source.sha256", "ABC", "sha256 is malformed"),
        (f"{GUEST}.source.upstream_digest", "sha256:" + "0" * 64, "disagrees with the pinned"),
        (f"{GUEST}.source.upstream_digest", "md5:abc", "must be sha256:"),
        (f"{GUEST}.source.url", "http://example.com/x/guest.bin", "must be https"),
        (f"{GUEST}.source.url", "https://example.com/x/other.bin", "must end in /guest.bin"),
        (f"{GUEST}.source.size", 0, "size must be a positive integer"),
        (f"{GUEST}.source.commit", "abc123", "commit is malformed"),
        (f"{GUEST}.id", "../evil", "id is malformed"),
        (f"{GUEST}.version", "..", "version is malformed"),
        # FAT drops a trailing dot, so v1.0. would be v1.0 on the card.
        (f"{GUEST}.version", "v1.0.", "version is malformed"),
        (f"{GUEST}.id", "guest.", "id is malformed"),
        (f"{GUEST}.source.asset", "evil/x.bin", "asset is malformed"),
        (f"{GUEST}.format", "elf", "format must be one of"),
        (f"{GUEST}.assessment", _DELETE, "assessment is missing"),
        # The retired vocabulary is rejected, as a key and as a class.
        (f"{GUEST}.assessment.verdict", "safe", "verdict is not a known field"),
        (f"{GUEST}.assessment.class", "safe", "class must be one of"),
        (f"{GUEST}.assessment.class", "conditional", "class must be one of"),
        (f"{GUEST}.assessment.class", _DELETE, "class is missing"),
        (f"{GUEST}.assessment.validation", _DELETE, "validation is missing"),
        (f"{GUEST}.assessment.validation", "hardware-tested", "validation must be one of"),
        (f"{GUEST}.assessment.validation", "none", "must be none exactly when the class is"),
        (
            f"{GUEST}.assessment.class",
            "compatible-with-conditions",
            "compatible-with-conditions needs at least one condition",
        ),
        (
            f"{GUEST}.assessment.conditions",
            ["never use it"],
            "conditions applies only to class compatible-with-conditions",
        ),
        (
            f"{GUEST}.assessment.validation",
            "hardware-validated",
            "hardware-validated needs a passed hardware record in layout test-resident",
        ),
        (f"{GUEST}.hardware", [PASSED_HERE], "in layout test-resident makes it hardware-valid"),
        ("firmware.1.assessment.class", "compatible", "class applies only to guests"),
        ("firmware.0.assessment.validation", "source-assessed", "applies only to guests"),
        ("firmware.1.assessment.conditions", ["x"], "conditions applies only to guests"),
        (f"{GUEST}.install.app_slot", 0x3E1000, "multiple of 64 KiB"),
        (f"{GUEST}.install.data", [{"label": "x", "subtype": "nvs", "size": 1}], "subtype must be"),
        (f"{GUEST}.mounts", [{"filesystem": "littlefs", "locate": "label"}], "label is missing"),
        (f"{GUEST}.sd", "yes", "sd must be true or false"),
        (f"{GUEST}.mounts", _DELETE, "mounts is missing"),
        (f"{GUEST}.assessment.class", "incompatible", "sd = true puts it in the daily-use"),
        (f"{GUEST}.assessment.class", "unassessed", "sd = true puts it in the daily-use"),
        (f"{GUEST}.assessment.class", "held-out", "sd = true puts it in the daily-use"),
        ("firmware.0.sd", True, "Launcher is flashed over USB"),
        ("layout.resident_data", "nvs", "must name exactly one data/spiffs partition"),
        ("layout.resident", "nobody", "layout.resident must name exactly one"),
        ("schema", 2, "schema must be 1"),
        (
            "layout.partitions",
            [
                *RESIDENT_LAYOUT,
                {
                    "label": "x",
                    "type": "data",
                    "subtype": "fat",
                    "offset": 0x2F0000,
                    "size": 0x10000,
                },
            ],
            "overlaps",
        ),
    ],
)
def test_malformed_manifest_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], path: str, value: Any, message: str
) -> None:
    path_ = write_manifest(tmp_path, _set(valid_document(), path, value))
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path_), "--cache", str(tmp_path)
    )
    assert code == 2
    assert report == {}  # nothing on stdout for a manifest that cannot be used
    assert message in err


def test_a_held_out_guest_with_a_passed_record_is_re_rated_before_it_loads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Held out means its run as a guest is unverified. A passed record in the assessed layout
    answers that, so the catalog re-rates it (the owner's decision) before the manifest loads."""
    passed = bit_pirate_like(
        klass="held-out", sd=False, validation="hardware-validated", hardware=[PASSED_HERE]
    )
    code, report, err = run(capsys, "fw", "list", "--manifest", str(setup(tmp_path, [passed])))
    assert (code, report) == (2, {})
    assert "class held-out means its run as a guest is unverified, but a passed" in err
    # A record from another layout (a disposable configuration's, say) leaves it held out.
    elsewhere = bit_pirate_like(
        klass="held-out", sd=False, hardware=[PASSED_HERE | {"layout": "disposable"}]
    )
    code, report, err = run(capsys, "fw", "list", "--manifest", str(setup(tmp_path, [elsewhere])))
    assert code == 0, err
    guest = next(f for f in report["firmware"] if f["id"] == "guest")
    assert guest["daily_use_library"] is False


def test_fat_use_remaining_is_rejected_on_load_not_at_placement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R45.5: Launcher sizes FAT itself and never gives one the remaining space."""
    fat = [{"label": "vfs", "subtype": "fat", "size": "use-remaining"}]
    path = setup(tmp_path, [bit_pirate_like(data=fat)])
    code, report, err = check(capsys, path, "guest")
    assert (code, report) == (2, {})
    assert "data[0].size use-remaining applies only to spiffs and littlefs" in err
    assert "internal error" not in err
    # The same declaration for SPIFFS or LittleFS is valid.
    path = setup(tmp_path, [bit_pirate_like(data=[fat[0] | {"subtype": "littlefs"}])])
    code, _, err = check(capsys, path, "guest")
    assert code == 0, err


def test_duplicate_entries_and_digests_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = manifest([bit_pirate_like(), bit_pirate_like()])
    path = write_manifest(tmp_path, document)
    code, _, err = run(capsys, "fw", "list", "--manifest", str(path))
    assert code == 2
    assert "guest@v1.0 is listed more than once" in err
    assert "pinned by more than one entry" in err


@pytest.mark.parametrize("asset", ["guest.bin", "other.bin"])
def test_entries_sharing_an_sd_directory_on_fat_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], asset: str
) -> None:
    """R46.2: two distinct entries, but one directory on the case-insensitive FAT card.

    With the same asset they are one file there; with different assets, one version directory.
    """
    upper = entry("guest", merged_blob(app=app_blob(0x222)), version="V1.0", sd=False)
    upper["source"] |= {"asset": asset, "url": f"https://example.invalid/V1.0/{asset}"}
    path = setup(tmp_path, [bit_pirate_like(), upper])
    code, report, err = run(capsys, "fw", "list", "--manifest", str(path))
    assert (code, report) == (2, {})
    assert "guest@V1.0 and guest@v1.0 share one SD directory (/firmware/guest/v1.0/)" in err
    code, _, err = run(capsys, "sd", "status", str(tmp_path), "--manifest", str(path))
    assert code == 2
    assert "share one SD directory" in err


def test_unparseable_or_missing_manifest_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text("schema = [unclosed\n")
    code, _, err = run(capsys, "fw", "list", "--manifest", str(bad))
    assert (code, "not valid TOML" in err) == (2, True)
    monkeypatch.chdir(tmp_path)
    code, _, err = run(capsys, "fw", "list")
    assert (code, "no manifests/firmware.toml" in err) == (2, True)


def test_manifest_is_discovered_above_the_working_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    setup(tmp_path, [bit_pirate_like()])
    nested = tmp_path / "tools" / "x"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    code, report, _ = run(capsys, "fw", "list")
    assert code == 0
    assert report["manifest"] == "manifests/firmware.toml"
    # The default cache sits beside the manifest, reported relative to the repository.
    guest = report["firmware"][2]
    assert guest["cache"]["path"] == ".cache/firmware/guest/v1.0/guest.bin"


def test_list_fails_on_a_mismatched_cached_artifact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    path = setup(tmp_path, [bit_pirate_like()])
    cached = tmp_path / "cache" / "guest" / "v1.0" / "guest.bin"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(blob)
    code, report, _ = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 0
    assert report["firmware"][2]["cache"]["state"] == "verified"
    cached.write_bytes(blob[:-1] + b"\x00")
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 1
    assert report["firmware"][2]["cache"]["state"] == "mismatch"
    assert "FAIL cache_has_no_mismatched_artifacts: guest@v1.0" in err


def cache_file(tmp_path: Path, blob: bytes, ident: str = "guest") -> Path:
    cached = tmp_path / "cache" / ident / "v1.0" / f"{ident}.bin"
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(blob)
    return cached


@pytest.mark.parametrize(
    ("part", "problem"),
    [("checksum", "app checksum is invalid"), ("sha256", "app's appended SHA-256 is invalid")],
)
def test_a_malformed_artifact_is_never_verified_even_when_its_digest_is_pinned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], part: str, problem: str
) -> None:
    """R45.1: the pinned size and SHA-256 match, but the app image itself is broken."""
    blob = merged_blob(app=malformed_app(part))
    path = setup(tmp_path, [bit_pirate_like(blob, app_slot=0x10000)])
    cache_file(tmp_path, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 1
    assert report["firmware"][2]["cache"]["state"] == "invalid"
    assert checks(report) == {
        "cache_has_no_mismatched_artifacts": True,
        "cache_has_no_invalid_artifacts": False,
    }
    assert f"FAIL cache_has_no_invalid_artifacts: guest@v1.0 ({problem})" in err
    code, report, _ = check(capsys, path, "guest", "--require-artifacts")
    assert code == 1
    failed = {name for name, passed in checks(report).items() if not passed}
    assert failed == {"guest@v1.0_artifact_verified"}
    assert report["firmware"][1]["artifact"] == "invalid"


def test_an_app_without_an_appended_hash_can_be_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The SHA-256 is checked only when the image says one is appended."""
    blob = merged_blob(app=app_blob(hash_appended=False))
    path = setup(tmp_path, [bit_pirate_like(blob, app_slot=0x10000)])
    cache_file(tmp_path, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 0, err
    assert report["firmware"][2]["cache"]["state"] == "verified"


# --- inspect ----------


def test_inspect_merged_image(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    image = tmp_path / "guest.bin"
    image.write_bytes(merged_blob())
    code, report, _ = run(capsys, "fw", "inspect", "--manifest", str(MANIFEST_SOURCE), str(image))
    assert code == 0
    item = report["files"][0]
    assert item["format"] == "merged"
    assert item["manifest"] is None
    assert item["app"]["chip"] == "esp32s3"
    assert item["app"]["checksum_valid"] is True
    labels = [p["label"] for p in item["partition_table"]["partitions"]]
    assert labels == ["nvs", "phy_init", "factory", "spiffs", "coredump"]
    install = item["launcher_install"]
    assert install["app_offset"] == "0x10000"
    assert install["app_slot"] == "0x10000"
    # An empty spiffs declared at 0x3E0000 gets Launcher's default 0x70000, nothing copied.
    assert install["data"] == [
        {"label": "spiffs", "subtype": "spiffs", "size": "0x70000", "payload_copied": False}
    ]


MD5_DIGEST = 0x8000 + 32 * len(GUEST_TABLE) + 16  # the stored MD5 after GUEST_TABLE's entries


def broken_table(kind: str) -> bytes:
    """A merged image whose embedded table is structurally invalid; its app is sound."""
    if kind == "md5":
        blob = bytearray(merged_blob())
        blob[MD5_DIGEST] ^= 0xFF
        return bytes(blob)
    if kind == "overlap":  # a valid MD5 over entries where spiffs overlaps the factory app
        overlapping = [*GUEST_TABLE[:3], Entry(1, 0x82, 0x400000, 0x3E0000, "spiffs")]
        return merged_blob(overlapping)
    raise ValueError(kind)


@pytest.mark.parametrize(
    ("kind", "problem"),
    [
        ("md5", "partition table MD5 does not match its entries"),
        ("overlap", "partition 'spiffs' overlaps 'factory'"),
    ],
)
def test_inspect_fails_an_invalid_embedded_table_but_still_reports_the_install(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str, problem: str
) -> None:
    """R45.2: whether the input is sound and what Launcher would attempt stay separate."""
    image = tmp_path / "guest.bin"
    image.write_bytes(broken_table(kind))
    code, report, err = run(capsys, "fw", "inspect", str(image))
    assert code == 1
    item = report["files"][0]
    result = {c["name"]: c["passed"] for c in item["checks"]}
    assert result == {
        "recognised": True,
        "partition_table_valid": False,
        "launcher_installable": True,
        "app_image_valid": True,
        "chip_esp32s3": True,
    }
    assert item["partition_table"]["valid"] is False
    assert problem in item["partition_table"]["problems"]
    assert item["launcher_install"]["app_slot"] == "0x10000"  # still reported
    assert f"FAIL guest.bin partition_table_valid {problem}" in err


def test_a_pinned_artifact_with_an_invalid_embedded_table_is_never_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R45.2: the table is part of the cached artifact's validation verdict too."""
    blob = broken_table("md5")
    path = setup(tmp_path, [bit_pirate_like(blob, app_slot=0x10000)])
    cache_file(tmp_path, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 1
    assert report["firmware"][2]["cache"]["state"] == "invalid"
    assert (
        "FAIL cache_has_no_invalid_artifacts: guest@v1.0 (embedded partition table is not "
        "valid: partition table MD5 does not match its entries)" in err
    )


def overrunning_app() -> bytes:
    """A merged image whose app is sound but longer than its 64 KiB partition: its last bytes
    lie in the next partition, beyond what Launcher would install."""
    table = [
        Entry(1, 0x02, 0x9000, 0x6000, "nvs"),
        Entry(0, 0x00, 0x10000, 0x10000, "factory"),
        Entry(1, 0x82, 0x20000, 0x70000, "spiffs"),
    ]
    return merged_blob(table, app=app_blob(0x10400))


def test_inspect_fails_an_app_that_runs_past_its_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R64.2: the app parses and its checksum holds, but only by reading past its partition."""
    image = tmp_path / "guest.bin"
    image.write_bytes(overrunning_app())
    code, report, err = run(capsys, "fw", "inspect", str(image))
    assert code == 1
    item = report["files"][0]
    failed = {c["name"] for c in item["checks"] if not c["passed"]}
    assert failed == {"app_image_valid"}
    assert item["app"]["checksum_valid"] is True
    assert item["partition_table"]["valid"] is True
    assert item["launcher_install"]["app_size"] == "0x10000"  # still reported
    assert "runs past its 0x10000-byte partition" in err
    assert "runs past the 0x10000 bytes Launcher would install" in err


def test_a_pinned_artifact_whose_app_runs_past_its_partition_is_never_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R64.2: the same bound applies to a cached artifact's validation verdict."""
    blob = overrunning_app()
    path = setup(tmp_path, [bit_pirate_like(blob, app_slot=0x10000)])
    cache_file(tmp_path, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 1
    assert report["firmware"][2]["cache"]["state"] == "invalid"
    assert "runs past its 0x10000-byte partition" in err


def test_an_app_that_exactly_fills_its_partition_is_sound(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R64.2, boundary: an app ending exactly at its partition's end is legitimate."""
    table = [
        Entry(1, 0x02, 0x9000, 0x6000, "nvs"),
        Entry(0, 0x00, 0x10000, 0x10000, "factory"),
        Entry(1, 0x82, 0x20000, 0x70000, "spiffs"),
    ]
    app = app_blob(0xFEB0)
    assert len(app) == 0x10000  # header, segment, padding, checksum and hash: exactly 64 KiB
    blob = merged_blob(table, app=app)
    image = tmp_path / "guest.bin"
    image.write_bytes(blob)
    code, report, err = run(capsys, "fw", "inspect", str(image))
    assert code == 0, err
    assert report["files"][0]["launcher_install"]["app_size"] == "0x10000"
    path = setup(tmp_path, [bit_pirate_like(blob, app_slot=0x10000)])
    cache_file(tmp_path, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert (code, report["firmware"][2]["cache"]["state"]) == (0, "verified"), err


def test_fetch_still_caches_a_pinned_artifact_built_for_another_chip(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R64.1, control: a fetch verifies and keeps what was pinned, for research; the chip is an
    admission question, which fw check and sd plan answer (no)."""
    blob = merged_blob(app=app_blob(chip_id=0))
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob, klass="unassessed", sd=False)
        code, report, err = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (0, "downloaded"), err
    code, report, err = check(capsys, path, "guest", "--require-artifacts")
    assert code == 1
    assert checks(report)["guest@v1.0_install_matches_artifact"] is False
    assert "chip esp32" in err


def test_inspect_names_a_known_artifact(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blob = merged_blob()
    path = setup(tmp_path, [bit_pirate_like()])
    image = tmp_path / "download.bin"
    image.write_bytes(blob)
    code, report, _ = run(capsys, "fw", "inspect", "--manifest", str(path), str(image))
    assert code == 0
    assert report["files"][0]["manifest"] == {"id": "guest", "version": "v1.0"}
    assert report["files"][0]["sha256"] == sha256(blob)


def test_inspect_app_only_and_payload_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app_only = tmp_path / "app.bin"
    app_only.write_bytes(app_blob(0x18000))
    named = tmp_path / "named.bin"
    entries = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(0, 0x10, 0x10000, 0x200000, "app0"),
        Entry(1, 0x82, 0x210000, 0x100000, "assets"),
        Entry(1, 0x81, 0x310000, 0x500000, "vfs"),
    ]
    named.write_bytes(merged_blob(entries, extra={0x210000: b"\x01" * 64}))
    code, report, _ = run(capsys, "fw", "inspect", str(app_only), str(named))
    assert code == 0
    first, second = report["files"]
    assert first["format"] == "app-only"
    assert first["partition_table"] is None
    assert first["launcher_install"]["app_slot"] == "0x20000"
    assert first["launcher_install"]["data"] == []
    assert second["launcher_install"]["data"] == [
        # A named SPIFFS with a payload keeps its declared size and is copied.
        {"label": "assets", "subtype": "spiffs", "size": "0x100000", "payload_copied": True},
        # A FAT not labelled sys/system gets Launcher's default size.
        {"label": "vfs", "subtype": "fat", "size": "0x70000", "payload_copied": False},
    ]


def test_inspect_fails_closed_on_unrecognised_or_foreign_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = tmp_path / "notes.bin"
    text.write_bytes(b"not firmware" * 100)
    esp32 = tmp_path / "esp32.bin"
    esp32.write_bytes(app_blob(chip_id=0))
    no_app = tmp_path / "noapp.bin"
    no_app.write_bytes(
        merged_blob(
            [Entry(1, 0x02, 0x9000, 0x5000, "nvs"), Entry(0, 0x11, 0x10000, 0x100000, "app1")]
        )
    )
    code, report, err = run(capsys, "fw", "inspect", str(text), str(esp32), str(no_app))
    assert code == 1
    results = [{c["name"]: c["passed"] for c in f["checks"]} for f in report["files"]]
    assert results[0] == {"recognised": False}
    assert results[1]["chip_esp32s3"] is False
    assert results[2]["launcher_installable"] is False
    assert "FAIL notes.bin recognised" in err


def test_inspect_unreadable_file_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, "fw", "inspect", str(tmp_path / "missing.bin"))
    assert code == 2
    assert "cannot read" in err


# --- check ----------


def check(
    capsys: pytest.CaptureFixture[str], path: Path, *args: str
) -> tuple[int, dict[str, Any], str]:
    cache = path.parent.parent / "cache"
    return run(capsys, "fw", "check", "--manifest", str(path), "--cache", str(cache), *args)


def test_check_passes_a_guest_with_its_own_partition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = setup(tmp_path, [bit_pirate_like()])
    code, report, err = check(capsys, path, "guest")
    assert code == 0, err
    assert checks(report) == {
        "guest@v1.0_fits": True,
        "resident_mounts_its_own_data": True,
        "no_storage_collision": True,
        "no_guest_install_adopts_resident_data": True,
        "guest@v1.0_in_daily_use_library": True,
    }
    assert report["conditions"] == []
    mounts = {m["firmware"]: m["partition"] for m in report["mounts"]}
    assert mounts == {"meshcore@v1.0": "mcdata", "guest@v1.0": "spiffs"}
    assert any("inherits" in n for n in report["notes"])
    assert any("no hardware validation" in n for n in report["notes"])


def test_check_flags_a_guest_that_mounts_the_first_spiffs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Marauder-like guest: app-only, SPIFFS without a label, so it opens mcdata."""
    marauder = entry("marauder", app_blob(), fmt="app-only", mounts=SPIFFS_FIRST)
    path = setup(tmp_path, [marauder])
    code, report, err = check(capsys, path, "marauder")
    assert code == 1
    assert checks(report)["no_storage_collision"] is False
    assert checks(report)["resident_mounts_its_own_data"] is True
    assert report["collisions"][0]["partition"] == "mcdata"
    assert report["collisions"][0]["effect"] == "shares"
    assert "FAIL no_storage_collision: mcdata: marauder@v1.0 and meshcore@v1.0" in err


def test_check_flags_a_guest_partition_that_lands_below_the_resident(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With free space below mcdata, a guest's spiffs would become the first SPIFFS partition."""
    layout = [dict(p) for p in RESIDENT_LAYOUT]
    layout[-1]["offset"] = 0x360000  # leaves 0x80000 free at 0x2E0000
    path = setup(tmp_path, [bit_pirate_like(app_slot=0x100000)], layout=layout)
    code, report, _ = check(capsys, path, "guest")
    assert code == 1
    assert checks(report)["resident_mounts_its_own_data"] is False
    spiffs = next(p for p in report["planned_layout"] if p["label"] == "spiffs")
    assert spiffs["offset"] == "0x2e0000"


def test_check_accepts_a_resident_mount_that_points_elsewhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only one resident mount has to reach its data partition; an extra one may not."""
    assets = {
        "filesystem": "littlefs",
        "locate": "label",
        "label": "assets",
        "format_on_fail": "never",
        "evidence": "synthetic",
    }
    document = manifest([bit_pirate_like()])
    document["firmware"][1]["mounts"] = [*SPIFFS_FIRST, assets]
    path = write_manifest(tmp_path, document)
    code, report, err = check(capsys, path, "guest")
    assert code == 0, err
    assert checks(report)["resident_mounts_its_own_data"] is True


def test_check_flags_a_guest_install_that_adopts_the_resident_data_without_mounting_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding 1a: Launcher takes over an existing same-label partition at install time,
    whatever the guest mounts later. With MeshCore's data still labelled spiffs, a guest that
    declares spiffs (and mounts nothing) adopts it: what the migration guide forbids."""
    path = setup(tmp_path, [bit_pirate_like(mounts=[])])
    code, report, _ = check(capsys, path, "guest")
    assert code == 0
    code, report, err = check(capsys, path, "guest", "--resident-label", "spiffs")
    assert code == 1
    assert checks(report)["no_guest_install_adopts_resident_data"] is False
    assert checks(report)["no_storage_collision"] is True  # no runtime mount: not a collision
    assert report["adoptions"] == [
        {"firmware": "guest@v1.0", "partition": "spiffs", "payload_copied": None}
    ]
    assert "FAIL no_guest_install_adopts_resident_data: guest@v1.0 declares spiffs" in err


def test_check_flags_a_guest_declaring_the_resident_label_and_mounting_elsewhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding 1b: a guest that declares mcdata itself but mounts storage."""
    storage = [
        {
            "filesystem": "littlefs",
            "locate": "label",
            "label": "storage",
            "format_on_fail": "at-boot",
            "evidence": "synthetic",
        }
    ]
    data = [{"label": "mcdata", "subtype": "spiffs", "size": 0x70000}]
    path = setup(tmp_path, [bit_pirate_like(data=data, mounts=storage)])
    code, report, err = check(capsys, path, "guest")
    assert code == 1
    assert checks(report)["no_guest_install_adopts_resident_data"] is False
    reused = [p for p in report["planned_layout"] if p["label"] == "mcdata"]
    assert reused == [
        {
            "label": "mcdata",
            "type": "data",
            "subtype": "spiffs",
            "offset": "0x2e0000",
            "size": "0x70000",
            "new": False,
        }
    ]
    assert "NOTE guest@v1.0: a littlefs mount finds no partition" in err


def test_check_records_whether_an_adopting_install_copies_a_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from builders import Entry

    table = [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(0, 0x00, 0x10000, 0x100000, "factory"),
        Entry(1, 0x82, 0x110000, 0x70000, "mcdata"),
    ]
    blob = merged_blob(table, extra={0x110000: b"\x01" * 64})
    data = [{"label": "mcdata", "subtype": "spiffs", "size": 0x70000}]
    guest = entry("payload", blob, app_slot=0x10000, data=data, mounts=[])
    path = setup(tmp_path, [guest])
    cached = tmp_path / "cache" / "payload" / "v1.0" / "payload.bin"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(blob)
    code, report, _ = check(capsys, path, "payload")
    assert code == 1
    assert report["adoptions"][0]["payload_copied"] is True


def test_require_artifacts_fails_closed_on_an_uncached_guest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = setup(tmp_path, [bit_pirate_like()])
    code, report, _ = check(capsys, path, "guest", "--require-artifacts")
    assert code == 1
    assert checks(report)["guest@v1.0_artifact_verified"] is False


def test_check_flags_two_guests_sharing_spiffs_and_a_guest_that_does_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    small = [
        entry(
            "one",
            merged_blob(app=app_blob(0x100)),
            app_slot=0x100000,
            data=SPIFFS_DATA,
            mounts=LITTLEFS_BY_LABEL,
        ),
        entry(
            "two",
            merged_blob(app=app_blob(0x200)),
            app_slot=0x100000,
            data=SPIFFS_DATA,
            mounts=LITTLEFS_BY_LABEL,
        ),
        entry("huge", merged_blob(app=app_blob(0x300)), app_slot=0x400000),
    ]
    path = setup(tmp_path, small)
    code, report, _ = check(capsys, path, "one", "two", "huge")
    assert code == 1
    result = checks(report)
    assert (result["one@v1.0_fits"], result["two@v1.0_fits"], result["huge@v1.0_fits"]) == (
        True,
        True,
        False,
    )
    assert report["collisions"] == [
        {
            "partition": "spiffs",
            "firmware": ["one@v1.0", "two@v1.0"],
            "filesystems": ["littlefs"],
            "effect": "shares",
        }
    ]


@pytest.mark.parametrize(
    ("klass", "admitted"),
    [
        ("compatible", True),
        ("compatible-with-conditions", True),
        ("held-out", False),
        ("incompatible", False),
        ("unassessed", False),
    ],
)
def test_check_admits_only_the_daily_use_library(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], klass: str, admitted: bool
) -> None:
    # sd = false: the manifest itself refuses sd = true outside the daily-use library.
    path = setup(tmp_path, [bit_pirate_like(klass=klass, sd=False)])
    code, report, err = check(capsys, path, "guest")
    assert code == (0 if admitted else 1)
    # Admission is the only thing that differs: the guest fits and collides with nothing.
    failed = {name for name, passed in checks(report).items() if not passed}
    assert failed == (set() if admitted else {"guest@v1.0_in_daily_use_library"})
    guest = report["firmware"][1]
    assert (guest["daily_use_library"], guest["assessment"]["class"]) == (admitted, klass)
    if klass == "compatible-with-conditions":
        condition = "never use its synthetic factory reset"
        assert report["conditions"] == [{"firmware": "guest@v1.0", "condition": condition}]
        assert f"CONDITION guest@v1.0: {condition}" in err
    else:
        assert report["conditions"] == []
        assert "CONDITION" not in err
    # The class is always stated with its validation level.
    level = "none" if klass == "unassessed" else "binary-inspected"
    assert f"_in_daily_use_library: {klass} ({level})" in err
    not_admitted = f"guest@v1.0 is {klass} ({level}): not in the daily-use library"
    assert (not_admitted in err) is not admitted


def test_two_guests_at_once_are_unassessed_even_when_each_is_admitted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Catalog: each row is rated as the only guest; a class doesn't carry over to two."""
    small = [
        entry("one", merged_blob(app=app_blob(0x100)), app_slot=0x100000),
        entry("two", merged_blob(app=app_blob(0x200)), app_slot=0x100000),
    ]
    path = setup(tmp_path, small)
    code, report, err = check(capsys, path, "one", "two")
    assert code == 1
    failed = {name for name, passed in checks(report).items() if not passed}
    assert failed == {"one_guest_at_a_time"}
    assert "FAIL one_guest_at_a_time: each class was rated with that guest as the only one" in err
    code, report, _ = check(capsys, path, "one")
    assert code == 0
    assert "one_guest_at_a_time" not in checks(report)


@pytest.mark.parametrize("klass", ["compatible", "compatible-with-conditions"])
def test_a_failed_hardware_record_contradicts_a_daily_use_class(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], klass: str
) -> None:
    failed = PASSED_HERE | {"result": "failed"}
    path = setup(tmp_path, [bit_pirate_like(klass=klass, hardware=[failed])])
    code, _, err = check(capsys, path, "guest")
    assert code == 2
    assert f"failed hardware record in layout test-resident contradicts class {klass}" in err
    # Recorded against an incompatible guest it is consistent, and reported as failed.
    path = setup(tmp_path, [bit_pirate_like(klass="incompatible", sd=False, hardware=[failed])])
    code, _, err = check(capsys, path, "guest")
    assert code == 1
    assert "NOTE guest@v1.0: a failed hardware record in layout test-resident" in err
    # A failure elsewhere (a disposable configuration, say) doesn't touch the class.
    elsewhere = failed | {"layout": "disposable"}
    path = setup(tmp_path, [bit_pirate_like(klass=klass, hardware=[elsewhere])])
    code, _, err = check(capsys, path, "guest")
    assert code == 0, err


def test_hardware_records_elsewhere_do_not_raise_the_validation_level(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A record in another layout (standalone, a disposable configuration) or a partial one
    leaves the level where it is; only a passed record in the assessed layout validates."""
    elsewhere = PASSED_HERE | {"layout": "elsewhere"}
    partial = PASSED_HERE | {"result": "partial"}
    path = setup(tmp_path, [bit_pirate_like(hardware=[elsewhere, partial])])
    code, report, err = check(capsys, path, "guest")
    assert code == 0, err
    assert report["firmware"][1]["assessment"]["validation"] == "binary-inspected"
    assert report["firmware"][1]["hardware_validated_in_layout"] is False
    # Said as it is: a partial record in the layout is not "no hardware validation".
    assert "NOTE guest@v1.0: a partial hardware record in layout test-resident" in err
    assert "no hardware validation" not in err
    path = setup(tmp_path, [bit_pirate_like(validation="hardware-validated", hardware=[elsewhere])])
    code, _, err = check(capsys, path, "guest")
    assert code == 2
    assert "needs a passed hardware record in layout test-resident" in err


def test_check_cross_checks_the_cached_artifact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    good = bit_pirate_like(app_slot=0x10000)
    wrong = entry(
        "wrong",
        merged_blob(app=app_blob(0x400)),
        app_slot=0x20000,
        data=[],
        mounts=LITTLEFS_BY_LABEL,
    )
    path = setup(tmp_path, [good, wrong])
    for ident, data in (("guest", blob), ("wrong", merged_blob(app=app_blob(0x400)))):
        cached = tmp_path / "cache" / ident / "v1.0" / f"{ident}.bin"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(data)
    code, report, _ = check(capsys, path, "guest")
    assert code == 0
    assert checks(report)["guest@v1.0_install_matches_artifact"] is True
    code, report, err = check(capsys, path, "wrong")
    assert code == 1
    assert checks(report)["wrong@v1.0_install_matches_artifact"] is False
    assert "binary has app_slot 0x10000; data spiffs spiffs 0x70000" in err
    (tmp_path / "cache" / "guest" / "v1.0" / "guest.bin").write_bytes(blob + b"tampered")
    code, report, _ = check(capsys, path, "guest")
    assert code == 1
    assert checks(report)["guest@v1.0_artifact_verified"] is False
    assert "guest@v1.0_install_matches_artifact" not in checks(report)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["meshcore"], "is the resident, not a guest"),
        (["launcher"], "is the launcher, not a guest"),
        (["nobody"], "nobody is not in the manifest"),
        (["guest", "guest"], "is named twice"),
        (["guest", "--resident-label", "nvs"], "names another partition"),
        (["many"], "has several versions"),
    ],
)
def test_check_usage_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str], message: str
) -> None:
    guests = [
        bit_pirate_like(),
        entry("many", merged_blob(app=app_blob(0x111)), version="v1"),
        entry("many", merged_blob(app=app_blob(0x222)), version="v2"),
    ]
    path = setup(tmp_path, guests)
    code, _, err = check(capsys, path, *args)
    assert code == 2
    assert message in err
    code, report, _ = check(capsys, path, "many@v2")
    assert code == 0
    assert report["firmware"][1]["version"] == "v2"


def test_check_reports_hardware_validation_separately(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hardware = [
        {
            "date": "2026-12-02",
            "layout": "test-resident",
            "result": "passed",
            "scope": ["installed"],
            "evidence": "synthetic",
        },
        {
            "date": "2026-12-02",
            "layout": "elsewhere",
            "result": "passed",
            "scope": ["installed"],
            "evidence": "synthetic",
        },
    ]
    path = setup(tmp_path, [bit_pirate_like(validation="hardware-validated", hardware=hardware)])
    code, report, _ = check(capsys, path, "guest")
    guest = report["firmware"][1]
    assert guest["hardware_validated_in_layout"] is True
    assert len(guest["hardware_validation"]) == 2
    hardware[0]["result"] = "partial"
    path = setup(tmp_path, [bit_pirate_like(hardware=hardware)])
    code, report, _ = check(capsys, path, "guest")
    assert code == 0  # hardware records are reported, never inferred or required
    assert report["firmware"][1]["hardware_validated_in_layout"] is False


# --- fetch ----------


def fetch_setup(tmp_path: Path, base: str, blob: bytes, **kwargs: Any) -> Path:
    guest = entry(
        "guest",
        blob,
        url=f"{base}/dl/guest.bin",
        mounts=LITTLEFS_BY_LABEL,
        data=SPIFFS_DATA,
        **kwargs,
    )
    document = manifest([guest])
    return write_manifest(tmp_path, document)


def fetch(
    capsys: pytest.CaptureFixture[str], path: Path, *args: str
) -> tuple[int, dict[str, Any], str]:
    return run(
        capsys,
        "fw",
        "fetch",
        "--manifest",
        str(path),
        "--cache",
        str(path.parent.parent / "cache"),
        *args,
    )


def leftovers(tmp_path: Path) -> list[str]:
    cache = tmp_path / "cache"
    return (
        sorted(str(p.relative_to(cache)) for p in cache.rglob("*") if p.is_file())
        if cache.exists()
        else []
    )


def test_fetch_downloads_verifies_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert code == 0
    assert report["artifacts"][0]["state"] == "downloaded"
    cached = tmp_path / "cache" / "guest" / "v1.0" / "guest.bin"
    assert cached.read_bytes() == blob
    assert leftovers(tmp_path) == ["guest/v1.0/guest.bin"]
    # The server is gone: a verified cached file needs no network.
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (0, "verified")


@pytest.mark.parametrize("klass", ["compatible", "incompatible", "unassessed"])
@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ("flip", "sha256"),  # same size, one byte different
        ("long", "larger than the pinned"),  # the right bytes plus more
    ],
)
def test_fetch_fails_closed_on_digest_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str, detail: str, klass: str
) -> None:
    """Research downloads get exactly the same verification as daily-use ones."""
    blob = merged_blob()
    body = {
        "flip": blob[:-1] + bytes([blob[-1] ^ 1]),
        "long": blob + b"extra",
    }[change]
    with http_server({"/dl/guest.bin": body}) as base:
        path = fetch_setup(tmp_path, base, blob, klass=klass, sd=False)
        code, report, _ = fetch(capsys, path, "guest")
    assert code == 1
    assert report["artifacts"][0]["state"] == "digest-mismatch"
    assert detail in report["artifacts"][0]["detail"]
    assert leftovers(tmp_path) == []  # nothing kept, not even a partial file


def test_fetch_never_caches_a_malformed_download_even_when_its_digest_is_pinned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R45.1: the right bytes, by the pin, but a broken app image: a definite no, nothing kept."""
    blob = merged_blob(app=malformed_app("checksum"))
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, err = fetch(capsys, path, "guest")
    assert code == 1
    artifact = report["artifacts"][0]
    assert artifact["state"] == "invalid"
    assert "app checksum is invalid" in artifact["detail"]
    assert "INVALID cache/guest/v1.0/guest.bin" in err
    assert leftovers(tmp_path) == []


def test_fetch_treats_short_or_broken_transfers_as_retryable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding 3: a short transfer or a dropped connection exits 5, caching nothing."""
    blob = merged_blob()
    with http_server({"/dl/guest.bin": blob[:-1]}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (5, "download-failed")
    assert "short transfer" in report["artifacts"][0]["detail"]
    # The server promises every byte, sends 100, then hangs up: http.client returns a short
    # read for a sized read rather than raising.
    with http_server({"/dl/guest.bin": blob[:100]}, promise=len(blob)) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (5, "download-failed")
    assert "short transfer: 100 of" in report["artifacts"][0]["detail"]
    assert leftovers(tmp_path) == []


@pytest.mark.parametrize(
    ("error", "name"),
    [
        (ssl.SSLError("decryption failed or bad record mac"), "SSLError"),  # an OSError
        (OSError(28, "No space left on device"), "OSError"),
        (http.client.IncompleteRead(b"partial"), "IncompleteRead"),  # an HTTPException
    ],
)
def test_fetch_survives_an_error_mid_stream(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    name: str,
) -> None:
    """Fault injection: the transfer fails after the first chunk."""
    from cardlab import firmware

    class Failing(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell():
                raise error
            return super().read(size)

    blob = merged_blob()
    monkeypatch.setattr(firmware, "_open", lambda request, timeout: Failing(blob))
    path = fetch_setup(tmp_path, "https://example.invalid", blob)
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (5, "download-failed")
    assert report["artifacts"][0]["detail"].startswith(name)
    assert leftovers(tmp_path) == []


def test_fetch_follows_redirects_but_never_downgrades_https(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import urllib.error
    import urllib.request
    from email.message import Message

    from cardlab import firmware

    blob = merged_blob()
    with http_server(
        {"/real/guest.bin": blob}, redirects={"/dl/guest.bin": "/real/guest.bin"}
    ) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (0, "downloaded")
    handler = firmware._NoDowngrade()
    request = urllib.request.Request("https://example.invalid/a.bin")
    with pytest.raises(urllib.error.URLError, match="from https to http"):
        handler.redirect_request(request, None, 302, "Found", Message(), "http://example.org/a.bin")
    allowed = handler.redirect_request(
        request, None, 302, "Found", Message(), "https://cdn.example.invalid/a.bin"
    )
    assert allowed is not None
    loopback = handler.redirect_request(
        request, None, 302, "Found", Message(), "http://127.0.0.1:8000/a.bin"
    )
    assert loopback is not None


def test_fetch_reports_upstream_failures_with_exit_5(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    with http_server({}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (5, "download-failed")
    assert "Not Found" in report["artifacts"][0]["detail"]
    # The server has stopped: connection refused.
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (5, "download-failed")
    assert leftovers(tmp_path) == []


def test_fetch_never_overwrites_a_mismatched_cached_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        cached = tmp_path / "cache" / "guest" / "v1.0" / "guest.bin"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b"someone else's file")
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch")
    assert cached.read_bytes() == b"someone else's file"


@pytest.mark.parametrize(
    ("appears", "state", "code"),
    [
        (b"someone else's file", "mismatch", 1),
        (None, "verified", 0),  # another fetch published the pinned file first
    ],
)
def test_fetch_never_overwrites_a_file_that_appears_during_the_download(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    appears: bytes | None,
    state: str,
    code: int,
) -> None:
    """R45.4: the destination was free when checked, but is taken before publication."""
    from cardlab import firmware

    blob = merged_blob()
    cached = tmp_path / "cache" / "guest" / "v1.0" / "guest.bin"
    content = appears if appears is not None else blob

    class Racing(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if not cached.exists():
                cached.write_bytes(content)  # arrives after the check, before publication
            return super().read(size)

    monkeypatch.setattr(firmware, "_open", lambda request, timeout: Racing(blob))
    path = fetch_setup(tmp_path, "https://example.invalid", blob)
    code_, report, err = fetch(capsys, path, "guest")
    artifact = report["artifacts"][0]
    assert (code_, artifact["state"]) == (code, state), err
    assert "appeared during the download" in artifact["detail"]
    assert cached.read_bytes() == content
    assert leftovers(tmp_path) == ["guest/v1.0/guest.bin"]


def test_a_symlink_in_the_cache_is_never_trusted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    real = tmp_path / "elsewhere.bin"
    real.write_bytes(blob)
    path = fetch_setup(tmp_path, "http://127.0.0.1:9", blob)
    cached = tmp_path / "cache" / "guest" / "v1.0" / "guest.bin"
    cached.parent.mkdir(parents=True)
    cached.symlink_to(real)
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch")
    assert cached.is_symlink()


def test_a_directory_at_the_artifact_path_is_a_mismatch_not_a_crash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding: a non-regular file where the artifact belongs is reported, not raised."""
    blob = merged_blob()
    path = fetch_setup(tmp_path, "http://127.0.0.1:9", blob)
    (tmp_path / "cache" / "guest" / "v1.0" / "guest.bin").mkdir(parents=True)
    code, report, err = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch"), err
    assert "not a regular file" in report["artifacts"][0]["detail"]
    code, report, _ = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert (code, report["firmware"][2]["cache"]["state"]) == (1, "mismatch")


@pytest.mark.parametrize(
    ("error", "state", "code"),
    [
        (PermissionError(1, "Operation not permitted"), "publish-failed", 1),
        (FileExistsError(17, "File exists"), "verified", 0),  # see the R45.4 tests
    ],
)
def test_a_cache_without_hard_links_is_a_definite_failure_not_a_retry(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    error: OSError,
    state: str,
    code: int,
) -> None:
    """Review finding: publication needs link(); where the filesystem refuses it, retrying
    can never help, so it exits 1 and says why, leaving nothing behind."""
    import os

    blob = merged_blob()
    real_link = os.link

    def link(src: str, dst: str, **kwargs: Any) -> None:
        if isinstance(error, FileExistsError):
            real_link(src, dst, **kwargs)  # the pinned file got there first
        raise error

    monkeypatch.setattr(os, "link", link)
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code_, report, err = fetch(capsys, path, "guest")
    assert (code_, report["artifacts"][0]["state"]) == (code, state), err
    if state == "publish-failed":
        assert "hard link" in report["artifacts"][0]["detail"]
        assert leftovers(tmp_path) == []


def outside_cache(tmp_path: Path, component: str, blob: bytes | None) -> Path:
    """Make ``component`` of cache/guest/v1.0 a symlink to a directory outside the cache.

    With ``blob``, the outside directory holds the pinned file where the link leads.
    """
    outside = tmp_path / "outside"
    target = outside / "v1.0" if component == "guest" else outside
    target.mkdir(parents=True)
    if blob is not None:
        (target / "guest.bin").write_bytes(blob)
    link = tmp_path / "cache" / ("guest" if component == "guest" else "guest/v1.0")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    return outside


def files_under(directory: Path) -> list[str]:
    return sorted(str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file())


@pytest.mark.parametrize("component", ["guest", "version"])
def test_a_symlinked_cache_directory_is_never_read_through(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], component: str
) -> None:
    """R45.3: the pinned file, but reached through a symlinked directory below the cache."""
    blob = merged_blob()
    path = setup(tmp_path, [bit_pirate_like(app_slot=0x10000)])
    outside_cache(tmp_path, component, blob)
    code, report, err = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    assert code == 1
    assert report["firmware"][2]["cache"]["state"] == "mismatch"
    assert "FAIL cache_has_no_mismatched_artifacts: guest@v1.0" in err
    code, report, _ = check(capsys, path, "guest", "--require-artifacts")
    assert code == 1
    assert checks(report)["guest@v1.0_artifact_verified"] is False


def test_a_file_where_a_cache_directory_must_be_is_a_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blob = merged_blob()
    path = fetch_setup(tmp_path, "http://127.0.0.1:9", blob)
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "guest").write_bytes(b"not a directory")
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch")
    assert (tmp_path / "cache" / "guest").read_bytes() == b"not a directory"


@pytest.mark.parametrize("component", ["guest", "version"])
def test_fetch_never_writes_through_a_symlinked_cache_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], component: str
) -> None:
    """R45.3: a download never lands outside the cache through a symlinked directory."""
    blob = merged_blob()
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        outside = outside_cache(tmp_path, component, None)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch")
    assert "not a directory" in report["artifacts"][0]["detail"]
    assert files_under(outside) == []


def test_fetch_refuses_a_symlinked_cache_directory_that_appears_after_the_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R45.3, fault injection: the cache looked empty when checked, then a directory below it
    became a symlink before the download wrote anything. The write path refuses it too."""
    from cardlab import firmware

    blob = merged_blob()
    real_read = firmware.read_cached
    checked: list[str] = []

    def stale_check(cache: Path, entry: Any) -> tuple[str, bytes | None, str]:
        if not checked:
            checked.append(entry.key)
            outside_cache(tmp_path, "guest", None)  # the layout changes after this check
            return "missing", None, ""
        return real_read(cache, entry)

    monkeypatch.setattr(firmware, "read_cached", stale_check)
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (1, "mismatch")
    assert "nothing was written through it" in report["artifacts"][0]["detail"]
    assert files_under(tmp_path / "outside") == []


def test_the_cache_root_itself_may_be_a_symlink(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pointing --cache (or .cache) at another disk is a deliberate choice of location."""
    blob = merged_blob()
    real = tmp_path / "elsewhere"
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob)
        real.mkdir()
        (tmp_path / "cache").symlink_to(real)
        code, report, err = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (0, "downloaded"), err
    assert files_under(real) == ["guest/v1.0/guest.bin"]
    code, report, _ = fetch(capsys, path, "guest")
    assert (code, report["artifacts"][0]["state"]) == (0, "verified")


@pytest.mark.parametrize("klass", ["incompatible", "unassessed"])
def test_fetch_downloads_named_research_firmware_without_admitting_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], klass: str
) -> None:
    """Owner decision A7: an explicitly named incompatible or unassessed firmware is fetched
    with no override flag, verified like any other, and stays outside the daily-use library."""
    blob = merged_blob()
    with http_server({"/dl/guest.bin": blob}) as base:
        path = fetch_setup(tmp_path, base, blob, klass=klass, sd=False)
        code, report, err = fetch(capsys, path, "guest")
    assert code == 0, err
    artifact = report["artifacts"][0]
    assert (artifact["state"], artifact["class"]) == ("downloaded", klass)
    assert artifact["daily_use_library"] is False
    assert "never admits it to the daily-use library" in report["admission"]
    level = "none" if klass == "unassessed" else "binary-inspected"
    assert f"NOTE guest@v1.0 is {klass} ({level}): not in the daily-use library" in err
    assert "a download is for research only" in err
    assert leftovers(tmp_path) == ["guest/v1.0/guest.bin"]
    # The verified download changes nothing about admission: check still refuses the guest.
    code, report, _ = check(capsys, path, "guest", "--require-artifacts")
    assert code == 1
    result = checks(report)
    assert result["guest@v1.0_artifact_verified"] is True
    assert result["guest@v1.0_in_daily_use_library"] is False
    code, report, _ = run(
        capsys, "fw", "list", "--manifest", str(path), "--cache", str(tmp_path / "cache")
    )
    guest = report["firmware"][2]
    assert (guest["cache"]["state"], guest["daily_use_library"]) == ("verified", False)


def test_default_fetch_is_the_daily_use_library_and_leaves_research_firmware_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing named: Launcher, the resident and admitted guests; the rest are listed."""
    guests = [
        entry("kept", merged_blob(app=app_blob(0x111)), klass="compatible-with-conditions"),
        entry("bad", merged_blob(app=app_blob(0x222)), klass="incompatible", sd=False),
        entry("new", merged_blob(app=app_blob(0x333)), klass="unassessed", sd=False),
    ]
    path = setup(tmp_path, guests)
    code, report, err = fetch(capsys, path, "--dry-run")
    assert code == 0
    fetched = [(a["id"], a["daily_use_library"]) for a in report["artifacts"]]
    assert fetched == [("launcher", None), ("meshcore", None), ("kept", True)]
    assert report["not_fetched_by_default"] == [
        {"id": "bad", "version": "v1.0", "class": "incompatible"},
        {"id": "new", "version": "v1.0", "class": "unassessed"},
    ]
    assert "not fetched by default" in err
    assert "bad@v1.0, new@v1.0 (name one to fetch it for research)" in err
    # Named, they are fetched (here: planned), with no flag.
    code, report, _ = fetch(capsys, path, "--dry-run", "bad", "new")
    assert code == 0
    assert [a["state"] for a in report["artifacts"]] == ["would-download"] * 2
    assert report["not_fetched_by_default"] == []


def test_fetch_dry_run_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blob = merged_blob()
    path = fetch_setup(tmp_path, "http://127.0.0.1:9", blob)
    code, report, _ = fetch(capsys, path, "--dry-run")
    assert code == 0
    assert {a["state"] for a in report["artifacts"]} == {"would-download"}
    assert len(report["artifacts"]) == 3  # every entry by default
    assert not (tmp_path / "cache").exists()


def test_toml_writer_round_trips() -> None:
    import tomllib

    document = valid_document()
    assert tomllib.loads(toml(document)) == document
