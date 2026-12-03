"""cardlab fw: manifest validation, inspect, check and fetch, through the command line."""

import json
from pathlib import Path
from typing import Any

import pytest

from cardlab.cli import main

from builders import Entry
from firmware_builders import (
    LITTLEFS_BY_LABEL,
    MANIFEST_SOURCE,
    RESIDENT_LAYOUT,
    SPIFFS_DATA,
    SPIFFS_FIRST,
    app_blob,
    entry,
    http_server,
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


def bit_pirate_like(**kwargs: Any) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "app_slot": 0x3E0000,
        "data": SPIFFS_DATA,
        "mounts": LITTLEFS_BY_LABEL,
    }
    return entry("guest", merged_blob(), **(defaults | kwargs))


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
    # Source assessment and hardware validation stay separate fields.
    assert by_id["bit-pirate"]["source_assessment"]["verdict"] == "safe"
    hw = by_id["bit-pirate"]["hardware_validation"]
    assert [h["layout"] for h in hw] == ["launcher-3.0.0-resident"]
    assert hw[0]["not_validated"]
    assert hw[0]["open_issues"]
    assert by_id["bruce"]["hardware_validation"] == []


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
        (f"{GUEST}.source.asset", "evil/x.bin", "asset is malformed"),
        (f"{GUEST}.format", "elf", "format must be one of"),
        (f"{GUEST}.assessment", _DELETE, "assessment is missing"),
        (f"{GUEST}.assessment.verdict", "probably-fine", "verdict must be one of"),
        (f"{GUEST}.install.app_slot", 0x3E1000, "multiple of 64 KiB"),
        (f"{GUEST}.install.data", [{"label": "x", "subtype": "nvs", "size": 1}], "subtype must be"),
        (f"{GUEST}.mounts", [{"filesystem": "littlefs", "locate": "label"}], "label is missing"),
        (f"{GUEST}.sd", "yes", "sd must be true or false"),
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


def test_duplicate_entries_and_digests_are_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = manifest([bit_pirate_like(), bit_pirate_like()])
    path = write_manifest(tmp_path, document)
    code, _, err = run(capsys, "fw", "list", "--manifest", str(path))
    assert code == 2
    assert "guest@v1.0 is listed more than once" in err
    assert "pinned by more than one entry" in err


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
        "guest@v1.0_source_assessment": True,
    }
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
    ("verdict", "passes"),
    [("unsafe", False), ("unassessed", False), ("conditional", True), ("safe", True)],
)
def test_check_requires_a_safe_or_conditional_source_assessment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], verdict: str, passes: bool
) -> None:
    path = setup(tmp_path, [bit_pirate_like(verdict=verdict)])
    code, report, _ = check(capsys, path, "guest")
    assert checks(report)["guest@v1.0_source_assessment"] is passes
    assert code == (0 if passes else 1)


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
    path = setup(tmp_path, [bit_pirate_like(hardware=hardware)])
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


def fetch_setup(tmp_path: Path, base: str, blob: bytes) -> Path:
    guest = entry(
        "guest", blob, url=f"{base}/dl/guest.bin", mounts=LITTLEFS_BY_LABEL, data=SPIFFS_DATA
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


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ("flip", "sha256"),  # same size, one byte different
        ("short", "sha256"),  # truncated
        ("long", "larger than the pinned"),  # the right bytes plus more
    ],
)
def test_fetch_fails_closed_on_digest_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str, detail: str
) -> None:
    blob = merged_blob()
    body = {
        "flip": blob[:-1] + bytes([blob[-1] ^ 1]),
        "short": blob[:-1],
        "long": blob + b"extra",
    }[change]
    with http_server({"/dl/guest.bin": body}) as base:
        path = fetch_setup(tmp_path, base, blob)
        code, report, _ = fetch(capsys, path, "guest")
    assert code == 1
    assert report["artifacts"][0]["state"] == "digest-mismatch"
    assert detail in report["artifacts"][0]["detail"]
    assert leftovers(tmp_path) == []  # nothing kept, not even a partial file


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
