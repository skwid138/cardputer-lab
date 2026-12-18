"""Package manifests and the lcrec decoder.

The record vectors in ``vectors/lcrec/vectors.json`` come from the Launcher fork's own encoder
(``gen_vectors.cpp``, fork 09a0674): each carries the fork's own ``RecordStore::load`` verdict and
decoded fields, which the decoder here must reproduce. Synthetic data only.
"""

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import pytest

from cardlab import lifecycle
from cardlab.cli import main

VECTORS = json.loads((Path(__file__).parent / "vectors/lcrec/vectors.json").read_text())
# kCardputerFingerprint in the fork's test/host/lifecycle/test_lifecycle.cpp at 09a0674
FORK_FINGERPRINT = "8b467cf8dd9ced1ade37ef251c4eccdd02c1dae1848cc93689727994fb2e23fa"
TRACKED_MANIFESTS = sorted(
    (Path(__file__).parents[3] / "fixtures/synthetic-guests/manifests").glob("*/manifest.json")
)
TRACKED_DECLARATIONS = Path(__file__).parents[3] / "fixtures/synthetic-guests/declarations"


def dump_of(vector: dict[str, Any]) -> bytes:
    out = b""
    for hexed in vector["sectors"]:
        copy = bytes.fromhex(hexed) if hexed else b""
        out += copy.ljust(lifecycle.SECTOR, b"\xff")
    return out


def reseal(copy: bytes) -> bytes:
    """Recompute a copy's trailing SHA-256 after a deliberate edit (so only the edit is wrong)."""
    payload = struct.unpack_from("<H", copy, 6)[0]
    body = copy[: lifecycle.HEADER + payload]
    return (body + hashlib.sha256(body).digest()).ljust(lifecycle.COPY_BYTES, b"\xff")


def vector(name: str) -> dict[str, Any]:
    return next(v for v in VECTORS["vectors"] if v["name"] == name)


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any] | None, str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out else None, captured.err


def test_the_fingerprint_matches_the_forks_pinned_value() -> None:
    assert lifecycle.cardputer_adv_fingerprint().hex() == FORK_FINGERPRINT
    assert VECTORS["layout_fingerprint"] == FORK_FINGERPRINT


@pytest.mark.parametrize("v", VECTORS["vectors"], ids=lambda v: v["name"])
def test_the_decoder_reaches_the_forks_verdict(v: dict[str, Any]) -> None:
    got = lifecycle.decode_region(dump_of(v), VECTORS["ring_sectors"])
    assert got["status"] == v["fork_load"]
    if v["fork_load"] != "ok":
        assert "record" not in got
        return
    want, rec = v["fork_record"], got["record"]
    assert rec["seq"] == want["seq"]
    assert rec["next_gen"] == want["next_gen"]
    assert rec["slot"]["app"] == want["slot_app"]
    assert rec["data"]["owner"] == want["data_owner"]
    assert lifecycle._PHASE.index(rec["op"]["phase"]) == want["phase"]
    assert lifecycle._CHOICE.index(rec["op"]["choice"]) == want["choice"]
    assert rec["op"]["target"] == want["target"]
    assert rec["op"]["restore"]["gen"] == want["restore_gen"]
    assert rec["marks"] == want["marks"]


def test_the_wrapped_ring_names_the_newest_copy_and_each_apps_latest_generation() -> None:
    got = lifecycle.decode_region(dump_of(vector("wrapped_ring_pending_restore")))
    assert got["active_sector"] == 2  # 11 writes round-robin over 8 sectors: sector (11 - 1) % 8
    assert [e["state"] for e in got["entries"]].count("valid") == 8
    assert got["latest_generation_per_app"] == {"alpha": 3, "bravo": 5}
    assert got["record"]["op"]["phase"] == "writing"
    assert got["record"]["op"]["choice"] == "restore"


def test_a_copy_with_an_unknown_version_is_never_decoded_even_with_a_good_hash() -> None:
    dump = bytearray(dump_of(vector("one_record")))
    copy = bytearray(dump[: lifecycle.COPY_BYTES])
    struct.pack_into("<H", copy, 4, 2)
    dump[: lifecycle.COPY_BYTES] = reseal(bytes(copy))
    got = lifecycle.decode_region(bytes(dump))
    assert got["entries"][0]["state"] == "invalid"
    assert "unsupported record version 2" in got["entries"][0]["reason"]
    assert got["status"] == "blank"  # the fork's reading of a lone bad sector 0 (a cut first write)
    # ...but with another record present it is a corrupt region, never a silent pick.
    other = bytearray(dump_of(vector("one_record")))
    dump[lifecycle.SECTOR * 3 : lifecycle.SECTOR * 3 + lifecycle.COPY_BYTES] = other[
        : lifecycle.COPY_BYTES
    ]
    dump[lifecycle.SECTOR * 3 + 4 : lifecycle.SECTOR * 3 + 6] = b"\x02\x00"
    assert lifecycle.decode_region(bytes(dump))["status"] == "corrupt"


# Offsets in a copy: seq at 8, fingerprint at 12, next_gen at 44, slot state at 48, slot app at 49.
@pytest.mark.parametrize(
    ("what", "offset", "value"),
    [
        ("slot state out of range", 48, 7),
        ("app id with a capital", 50, ord("A")),
        ("bytes after the text terminator", 60, 1),
    ],
)
def test_a_resealed_copy_with_a_bad_field_is_invalid(what: str, offset: int, value: int) -> None:
    dump = bytearray(dump_of(vector("one_record")))
    copy = bytearray(dump[: lifecycle.COPY_BYTES])
    copy[offset] = value
    dump[: lifecycle.COPY_BYTES] = reseal(bytes(copy))
    # a second written sector keeps the first-write-cut rule from reading this as blank
    dump[lifecycle.SECTOR : lifecycle.SECTOR + lifecycle.COPY_BYTES] = (
        b"\x00" * lifecycle.COPY_BYTES
    )
    got = lifecycle.decode_region(bytes(dump))
    assert got["entries"][0]["state"] == "invalid", what
    assert got["status"] == "corrupt"


def test_a_resealed_copy_with_a_longer_payload_than_the_fields_is_invalid() -> None:
    dump = bytearray(dump_of(vector("one_record")))
    copy = bytearray(dump[: lifecycle.COPY_BYTES])
    payload = struct.unpack_from("<H", copy, 6)[0]
    longer = bytearray(copy[: lifecycle.HEADER + payload]) + b"\x00"  # one byte past the last field
    struct.pack_into("<H", longer, 6, payload + 1)
    dump[: lifecycle.COPY_BYTES] = (bytes(longer) + hashlib.sha256(longer).digest()).ljust(
        lifecycle.COPY_BYTES, b"\xff"
    )
    dump[lifecycle.SECTOR : lifecycle.SECTOR + lifecycle.COPY_BYTES] = (
        b"\x00" * lifecycle.COPY_BYTES
    )
    got = lifecycle.decode_region(bytes(dump))
    assert got["entries"][0]["state"] == "invalid"
    assert "trailing" in got["entries"][0]["reason"]


def test_a_short_dump_is_refused_and_extra_bytes_are_ignored() -> None:
    with pytest.raises(ValueError, match="at least 8 sectors"):
        lifecycle.decode_region(b"\xff" * (7 * lifecycle.SECTOR))
    full = dump_of(vector("one_record")) + b"\xff" * 0x8000  # a whole 64 KiB lcrec partition
    assert lifecycle.decode_region(full)["status"] == "ok"


def test_the_decoder_never_reports_ok_without_a_valid_unambiguous_copy() -> None:
    for v in VECTORS["vectors"]:
        got = lifecycle.decode_region(dump_of(v))
        if got["status"] == "ok":
            assert sum(e["state"] == "valid" for e in got["entries"]) >= 1
            assert "active_sector" in got
        else:
            assert "latest_generation_per_app" not in got


def test_cli_lcrec_decode_reports_json_version_1_and_the_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = tmp_path / "good.bin"
    good.write_bytes(dump_of(vector("one_record")))
    code, report, _ = run(capsys, "lcrec", "decode", str(good))
    assert code == 0
    assert report
    assert report["version"] == 1
    assert report["status"] == "ok"
    bad = tmp_path / "ambiguous.bin"
    bad.write_bytes(dump_of(vector("ambiguous_same_seq")))
    code, report, err = run(capsys, "lcrec", "decode", str(bad))
    assert code == 1
    assert report
    assert report["passed"] is False
    assert report["status"] == "ambiguous"
    assert "FAILED" in err
    blank = tmp_path / "blank.bin"
    blank.write_bytes(dump_of(vector("blank")))
    assert run(capsys, "lcrec", "decode", str(blank))[0] == 0
    short = tmp_path / "short.bin"
    short.write_bytes(b"\xff" * 100)
    assert run(capsys, "lcrec", "decode", str(short))[0] == 2
    assert run(capsys, "lcrec", "decode", str(tmp_path / "missing.bin"))[0] == 2


def image_bytes(size: int = 5000, chip: int = 9) -> bytes:
    return bytes([0xE9, 3, 2, 0x20]) + b"\0" * 8 + struct.pack("<H", chip) + b"\0" * (size - 14)


ADMITTED = {"fs_only": True, "nvs_state": False, "raw_flash": False, "self_update": False}


def declaration(image: bytes, app_id: str = "fixture-a", **changes: Any) -> dict[str, Any]:
    """A complete admission declaration for ``image``; ``changes`` replace keys (None drops one)."""
    doc: dict[str, Any] = {
        "schema": 1,
        "app_id": app_id,
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "admission": dict(ADMITTED),
        "basis": "synthetic test declaration",
    }
    for key, value in changes.items():
        if value is None:
            doc.pop(key, None)
        else:
            doc[key] = value
    return doc


def other_digest(image: bytes) -> str:
    """A digest that differs from ``image``'s in its last hex digit only."""
    sha = hashlib.sha256(image).hexdigest()
    return sha[:-1] + ("0" if sha[-1] != "0" else "1")


def write_declaration(tmp_path: Path, doc: Any, name: str = "declaration.json") -> Path:
    path = tmp_path / name
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


def test_generated_manifest_passes_the_forks_parse_rules_and_matches_the_image(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = tmp_path / "firmware.bin"
    image.write_bytes(image_bytes())
    out = tmp_path / "manifest.json"
    decl = write_declaration(tmp_path, declaration(image.read_bytes()))
    args = [
        "pkg",
        "manifest",
        str(image),
        "--app-id",
        "fixture-a",
        "--version",
        "0.1.0",
        "--format",
        "fixture-lfs-1",
        "--declaration",
        str(decl),
    ]
    code, report, _ = run(capsys, *args, "--output", str(out))
    assert code == 0
    assert report
    assert report["version"] == 1
    doc = json.loads(out.read_text())
    assert doc == report["manifest"]
    assert doc["image"] == {
        "file": "fixture-a-0.1.0.bin",
        "size": 5000,
        "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
    }
    assert doc["data"] == {
        "label": "spiffs",
        "subtype": 130,
        "size": 0x70000,
        "fs": "littlefs",
        "format": "fixture-lfs-1",
    }
    assert doc["admission"] == {
        "fs_only": True,
        "nvs_state": False,
        "raw_flash": False,
        "self_update": False,
    }
    assert lifecycle.manifest_problems(out.read_text(), "fixture-a") == []
    checked = ["pkg", "check", str(out), "--image", str(image), "--dir-name", "fixture-a"]
    code, report, _ = run(capsys, *checked, "--declaration", str(decl))
    assert code == 0
    assert report
    assert report["claims_admitted"] is True
    assert report["declared"] is True
    # never overwrites
    assert run(capsys, *args, "--output", str(out))[0] == 2


@pytest.mark.parametrize(
    ("override", "expect"),
    [
        (["--app-id", "Fixture-A"], "app_id invalid"),
        (["--app-id", "a" * 49], "app_id invalid"),
        (["--format", "bad format"], "data.format invalid"),
        (["--name", "n" * 33], "name must be"),
        (["--image-file", "../x.bin"], "image.file invalid"),
        (["--image-file", "x.img"], "image.file invalid"),
    ],
)
def test_generator_refuses_what_launcher_would(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], override: list[str], expect: str
) -> None:
    image = tmp_path / "firmware.bin"
    image.write_bytes(image_bytes())
    base = {"--app-id": "fixture-a", "--version": "1", "--format": "fixture-lfs-1"}
    for key, value in zip(override[::2], override[1::2], strict=True):
        base[key] = value
    decl = write_declaration(tmp_path, declaration(image.read_bytes(), base["--app-id"]))
    base["--declaration"] = str(decl)
    argv = ["pkg", "manifest", str(image)] + [x for kv in base.items() for x in kv]
    code, report, _ = run(capsys, *argv)
    assert code == 1
    assert report
    assert any(expect in p for p in report["problems"])


def test_generator_refuses_a_wrong_chip_and_an_image_that_does_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, blob, needle in (
        ("c3.bin", image_bytes(chip=5), "another chip"),
        ("text.bin", b"hello world, not an image at all", "magic"),
        ("big.bin", image_bytes(lifecycle.APP_SLOT_SIZE + 1), "exceeds the managed app slot"),
    ):
        path = tmp_path / name
        path.write_bytes(blob)
        decl = write_declaration(tmp_path, declaration(blob, "x1"), f"{name}.json")
        code, report, _ = run(
            capsys,
            "pkg",
            "manifest",
            str(path),
            "--app-id",
            "x1",
            "--version",
            "1",
            "--format",
            "f1",
            "--declaration",
            str(decl),
        )
        assert code == 1, name
        assert report
        assert any(needle in p for p in report["problems"]), name


# --- admission declarations: a binary cannot show its own admission, so someone must declare it --


def generate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], decl: Any, *extra: str
) -> tuple[int, dict[str, Any] | None, Path]:
    """``pkg manifest`` on a 5000-byte synthetic image with ``decl`` (a dict, raw text or None)."""
    image = tmp_path / "firmware.bin"
    image.write_bytes(image_bytes())
    out = tmp_path / "manifest.json"
    argv = ["pkg", "manifest", str(image), "--app-id", "fixture-a", "--version", "0.1.0"]
    argv += ["--format", "fixture-lfs-1", "--output", str(out), *extra]
    if decl is not None:
        argv += ["--declaration", str(write_declaration(tmp_path, decl))]
    code, report, _ = run(capsys, *argv)
    return code, report, out


def test_a_manifest_is_never_generated_without_a_declaration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exited:
        generate(tmp_path, capsys, None)
    assert exited.value.code == 2  # usage error: the declaration is a required input
    assert not (tmp_path / "manifest.json").exists()


def test_an_unreadable_declaration_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = tmp_path / "firmware.bin"
    image.write_bytes(image_bytes())
    argv = ["pkg", "manifest", str(image), "--app-id", "fixture-a", "--version", "1"]
    argv += ["--format", "f1", "--declaration", str(tmp_path / "absent.json")]
    assert run(capsys, *argv)[0] == 2


def test_the_manifest_carries_the_declaration_and_the_report_names_its_basis(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    decl = declaration(image_bytes(), basis="source review, synthetic")
    code, report, out = generate(tmp_path, capsys, decl)
    assert code == 0
    assert report
    assert report["claims_admitted"] is True
    assert report["manifest"]["admission"] == ADMITTED
    assert json.loads(out.read_text())["admission"] == ADMITTED
    raw = (tmp_path / "declaration.json").read_bytes()
    assert report["declaration"] == {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "basis": "source review, synthetic",
    }


def test_generation_is_deterministic_whatever_the_declarations_key_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    decl = declaration(image_bytes())
    reordered = dict(reversed(list(decl.items())))
    reordered["admission"] = dict(reversed(list(decl["admission"].items())))
    outputs = []
    for name, doc in (("first", decl), ("again", decl), ("reordered", reordered)):
        (tmp_path / name).mkdir()
        code, _, out = generate(tmp_path / name, capsys, doc)
        assert code == 0
        outputs.append(out.read_bytes())
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.parametrize("claim", sorted(ADMITTED))
def test_a_declaration_missing_any_claim_generates_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], claim: str
) -> None:
    claims = {k: v for k, v in ADMITTED.items() if k != claim}
    code, report, out = generate(tmp_path, capsys, declaration(image_bytes(), admission=claims))
    assert code == 1
    assert report
    assert report["manifest"] is None
    assert report["claims_admitted"] is False
    assert any(claim in p for p in report["problems"])
    assert not out.exists()


@pytest.mark.parametrize("value", [0, 1, "false", "true", None, [], {}])
@pytest.mark.parametrize("claim", sorted(ADMITTED))
def test_a_claim_must_be_a_json_boolean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], claim: str, value: Any
) -> None:
    text = json.dumps(declaration(image_bytes())).replace(
        f'"{claim}": {json.dumps(ADMITTED[claim])}', f'"{claim}": {json.dumps(value)}'
    )
    assert text != json.dumps(declaration(image_bytes()))
    # The declaration itself is refused, not only the manifest generated from it (pkg check
    # reads a declaration with this check too).
    sha = hashlib.sha256(image_bytes()).hexdigest()
    assert f"declaration.admission.{claim} must be a JSON boolean" in (
        lifecycle.declaration_problems(text, "fixture-a", sha)
    )
    code, report, out = generate(tmp_path, capsys, text)
    assert code == 1
    assert report
    assert report["manifest"] is None
    assert any(p.startswith("declaration") and claim in p for p in report["problems"])
    assert not out.exists()


@pytest.mark.parametrize(
    ("claims", "named"),
    [
        ({**ADMITTED, "fs_only": False}, "fs_only"),
        ({**ADMITTED, "nvs_state": True}, "nvs_state"),
        ({**ADMITTED, "raw_flash": True}, "raw_flash"),
        ({**ADMITTED, "self_update": True}, "self_update"),
    ],
)
def test_a_declaration_that_is_not_admitted_generates_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], claims: dict[str, bool], named: str
) -> None:
    code, report, out = generate(tmp_path, capsys, declaration(image_bytes(), admission=claims))
    assert code == 1
    assert report
    assert report["claims_admitted"] is False
    assert report["manifest"] is None
    assert any("not admitted" in p and named in p for p in report["problems"])
    assert not out.exists()


@pytest.mark.parametrize(
    ("changes", "needle"),
    [
        ({"schema": None}, "schema"),
        ({"schema": 2}, "schema"),
        ({"schema": 1.0}, "schema"),
        ({"schema": True}, "schema"),
        ({"app_id": None}, "app_id"),
        ({"app_id": "fixture-b"}, "app_id"),
        ({"image_sha256": None}, "image_sha256"),
        ({"image_sha256": "0" * 64}, "image_sha256"),
        ({"image_sha256": other_digest(image_bytes())}, "image_sha256"),  # the whole digest binds
        ({"image_sha256": hashlib.sha256(image_bytes()).hexdigest().upper()}, "image_sha256"),
        ({"basis": None}, "basis"),
        ({"basis": ""}, "basis"),
        ({"basis": "   "}, "basis"),
        ({"basis": 7}, "basis"),
        ({"admission": None}, "admission"),
        ({"admission": [True, False, False, False]}, "admission"),
        ({"extra": 1}, "unknown keys"),
        ({"admission": {**ADMITTED, "ble_bonds": False}}, "unknown keys"),
    ],
)
def test_a_declaration_for_another_app_or_image_or_without_a_basis_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], changes: dict[str, Any], needle: str
) -> None:
    code, report, out = generate(tmp_path, capsys, declaration(image_bytes(), **changes))
    assert code == 1
    assert report
    assert report["manifest"] is None
    assert any(needle in p for p in report["problems"]), report["problems"]
    assert not out.exists()


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        # a duplicated key is ambiguous: refuse rather than let the last one win
        '{"schema": 1, "app_id": "fixture-a", "image_sha256": "SHA", "basis": "b", '
        '"admission": {"fs_only": true, "nvs_state": true, "nvs_state": false, '
        '"raw_flash": false, "self_update": false}}',
        '{"schema": 1, "schema": 1, "app_id": "fixture-a", "image_sha256": "SHA", "basis": "b", '
        '"admission": {"fs_only": true, "nvs_state": false, "raw_flash": false, '
        '"self_update": false}}',
    ],
    ids=["not-json", "not-an-object", "duplicate-claim", "duplicate-top-level-key"],
)
def test_a_malformed_or_ambiguous_declaration_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    text = text.replace("SHA", hashlib.sha256(image_bytes()).hexdigest())
    code, report, out = generate(tmp_path, capsys, text)
    assert code == 1
    assert report
    assert report["manifest"] is None
    assert report["problems"]
    assert not out.exists()


def test_a_declaration_that_is_not_utf8_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = json.dumps(declaration(image_bytes(), basis="bé"), ensure_ascii=False).encode()
    latin1 = good.replace("bé".encode(), b"b\xe9")
    assert latin1 != good
    image = tmp_path / "firmware.bin"
    image.write_bytes(image_bytes())
    path = tmp_path / "declaration.json"
    path.write_bytes(latin1)
    argv = ["pkg", "manifest", str(image), "--app-id", "fixture-a", "--version", "1"]
    argv += ["--format", "f1", "--declaration", str(path)]
    code, report, _ = run(capsys, *argv)
    assert code == 1
    assert report
    assert report["manifest"] is None


@pytest.mark.parametrize(
    ("option", "value", "needle"),
    [
        # An undecodable command-line byte reaches Python as a lone surrogate (\udcff).
        ("--name", "x\udcff", "name must be 1..32 bytes of UTF-8 text, no NUL"),
        ("--version", "v\udcff", "version must be UTF-8 text, no NUL"),
    ],
    ids=["name", "version"],
)
def test_generator_reports_text_that_is_not_utf8(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str, value: str, needle: str
) -> None:
    code, report, out = generate(
        tmp_path, capsys, declaration(image_bytes()), "--image-file", "a.bin", option, value
    )
    assert code == 1
    assert report  # a report on stdout, not an internal error
    assert report["manifest"] is None
    assert needle in report["problems"]
    assert not out.exists()


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        (b'"name": "A"', b'"name": "\\ud800"', "name must be 1..32 bytes of UTF-8 text, no NUL"),
        (b'"version": "1"', b'"version": "v\\udcff"', "version must be UTF-8 text, no NUL"),
        (
            b'"label": "spiffs"',
            b'"label": "\\udfff"',
            "data.label must be 1..16 bytes of UTF-8 text, no NUL",
        ),
        (b'"name": "A"', b'"name": "A\xff"', "manifest: not UTF-8"),
        (b'"name": "A"', b'"name": "A\xed\xa0\x80"', "manifest: not UTF-8"),  # encoded surrogate
    ],
    ids=["name-escape", "version-escape", "label-escape", "raw-byte", "raw-surrogate"],
)
def test_check_reports_a_manifest_that_is_not_utf8_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], old: bytes, new: bytes, needle: str
) -> None:
    """No reader can tell what such text says (a lone surrogate is no character at all), though
    the fork accepts some of it: refused as a reported problem, not an internal error."""
    image = image_bytes()
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", image, "f1", ADMITTED)
    raw = json.dumps(doc).encode()
    assert raw.count(old) == 1
    path = tmp_path / "fixture-a" / "manifest.json"
    path.parent.mkdir()
    path.write_bytes(raw.replace(old, new))
    decl = write_declaration(tmp_path, declaration(image))
    code, report, _ = run(capsys, "pkg", "check", str(path), "--declaration", str(decl))
    assert code == 1
    assert report  # a report on stdout, not an internal error
    assert report["problems"] == [needle]


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        (b'"name": "A"', b'"name": "A\\u0000B"', "name must be 1..32 bytes of UTF-8 text, no NUL"),
        (b'"version": "1"', b'"version": "1\\u0000x"', "version must be UTF-8 text, no NUL"),
    ],
    ids=["name", "version"],
)
def test_check_refuses_a_nul_where_the_fork_would_cut_the_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], old: bytes, new: bytes, needle: str
) -> None:
    """The fork copies these strings up to their first NUL, so it would show "A" where cardlab
    reads "A\\0B" (checked with the fork's own loadManifest): refused, not read two ways."""
    image = image_bytes()
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", image, "f1", ADMITTED)
    raw = json.dumps(doc).encode()
    assert raw.count(old) == 1
    path = tmp_path / "fixture-a" / "manifest.json"
    path.parent.mkdir()
    path.write_bytes(raw.replace(old, new))
    decl = write_declaration(tmp_path, declaration(image))
    code, report, _ = run(capsys, "pkg", "check", str(path), "--declaration", str(decl))
    assert code == 1
    assert report
    assert report["problems"] == [needle]


def test_check_refuses_a_manifest_that_repeats_a_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = json.dumps(
        lifecycle.build_manifest("a1", "n", "1", "a1.bin", image_bytes(), "f1", ADMITTED)
    )
    # The fork's ArduinoJson takes the last copy, so this one would be admitted there.
    for old, new in (
        ('"nvs_state": false', '"nvs_state": true, "nvs_state": false'),
        ('"schema": 1', '"schema": 2, "schema": 1'),
    ):
        hidden = good.replace(old, new)
        assert hidden != good
        path = tmp_path / "manifest.json"
        path.write_text(hidden)
        code, report, _ = run(capsys, "pkg", "check", str(path), "--dir-name", "a1")
        assert code == 1
        assert report
        assert report["claims_admitted"] is False
        assert any("duplicate" in p for p in report["problems"])
        # what else it needs is named at once
        assert any("no admission declaration" in p for p in report["problems"])


def test_the_library_builder_takes_the_admission_it_is_given() -> None:
    declared = {**ADMITTED, "nvs_state": True}
    doc = lifecycle.build_manifest("a1", "n", "1", "a1.bin", image_bytes(), "f1", declared)
    assert doc["admission"] == declared
    assert lifecycle.admitted(doc) is False
    declared["raw_flash"] = True  # the manifest holds a copy, not the caller's dict
    assert doc["admission"]["raw_flash"] is False


def test_check_catches_what_the_loader_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image = image_bytes()
    good = lifecycle.build_manifest(
        "fixture-a", "Fixture A", "1", "fixture-a.bin", image, "fixture-lfs-1", ADMITTED
    )

    decl = write_declaration(tmp_path, declaration(image))

    def check(doc: Any, *extra: str) -> tuple[int, dict[str, Any]]:
        path = tmp_path / "fixture-a" / "manifest.json"  # its package directory
        path.parent.mkdir(exist_ok=True)
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
        code, report, _ = run(capsys, "pkg", "check", str(path), "--declaration", str(decl), *extra)
        assert report
        return code, report

    assert check(good)[0] == 0
    unknown = {**good, "extra": 1}
    assert check(unknown)[0] == 1
    for nested in ("image", "data", "admission"):  # as parseManifest: unknown keys at every level
        code, report = check({**good, nested: {**good[nested], "extra": 1}})
        assert code == 1
        assert report["problems"] == [f"{nested}: unknown keys ['extra']"], nested
    assert check({**good, "schema": 2})[0] == 1
    assert check({k: v for k, v in good.items() if k != "admission"})[0] == 1
    for flag in ("nvs_state", "raw_flash", "self_update"):  # parses, but the guest is not admitted
        code, report = check({**good, "admission": {**good["admission"], flag: True}})
        assert code == 1
        assert report["claims_admitted"] is False
    code, report = check({**good, "admission": {**good["admission"], "fs_only": False}})
    assert code == 1
    wrong_shape = {**good, "data": {**good["data"], "size": 0x20000}}
    assert check(wrong_shape)[0] == 1
    assert (
        check({**good, "admission": {**good["admission"], "fs_only": 1}})[0] == 1
    )  # not a JSON boolean
    assert check("not json")[0] == 1
    assert (
        check(json.dumps(good).replace("fixture-lfs-1", "x" * 1100))[0] == 1
    )  # over the loader's buffer
    # The loader refuses a file that fills its 1024-byte buffer, whatever else is right: pad a
    # valid manifest (two-byte characters in its name, so bytes and characters differ).
    wide = json.dumps({**good, "name": "\u00e9" * 16}, ensure_ascii=False)
    for size, code in ((1023, 0), (1024, 1)):
        padded = "{" + " " * (size - len(wide.encode())) + wide[1:]
        assert len(padded.encode()) == size
        got, report = check(padded)
        assert got == code, size
        if code:
            assert report["problems"] == ["manifest exceeds 1023 bytes (the loader's buffer)"]
    assert check(good, "--dir-name", "fixture-b")[0] == 1
    other = tmp_path / "other.bin"
    other.write_bytes(image_bytes() + b"\0")
    assert check(good, "--image", str(other))[0] == 1
    # Another build of the same size (fixture-a and fixture-b are both 582,496 bytes): only the
    # digest tells them apart.
    rebuilt = tmp_path / "rebuilt.bin"
    rebuilt.write_bytes(image[:-1] + bytes([image[-1] ^ 1]))
    code, report = check(good, "--image", str(rebuilt))
    assert code == 1
    assert report["problems"] == ["image SHA-256 differs from the manifest"]
    same = tmp_path / "same.bin"
    same.write_bytes(image)
    assert check(good, "--image", str(same))[0] == 0
    assert run(capsys, "pkg", "check", str(tmp_path / "missing.json"))[0] == 2


def test_check_compares_the_app_id_with_the_manifests_own_directory_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fork always compares the app id with the package directory, so pkg check does too:
    by default with the directory MANIFEST is in."""
    image = image_bytes()
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", image, "f1", ADMITTED)
    decl = write_declaration(tmp_path, declaration(image))
    for folder, extra, code, dir_name in (
        ("fixture-a", [], 0, "fixture-a"),
        ("fixture-b", [], 1, "fixture-b"),
        ("download", [], 1, "download"),
        ("download", ["--dir-name", "fixture-a"], 0, "fixture-a"),
        ("fixture-a", ["--dir-name", "fixture-b"], 1, "fixture-b"),
    ):
        path = tmp_path / folder / "manifest.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(doc))
        argv = ["pkg", "check", str(path), "--declaration", str(decl), *extra]
        got, report, _ = run(capsys, *argv)
        assert report
        assert (got, report["dir_name"]) == (code, dir_name), (folder, extra)
        if code:
            assert report["problems"] == ["app_id differs from its package directory"]


@pytest.mark.parametrize(
    ("decl", "needle"),
    [
        (None, "no admission declaration"),
        ({"image_sha256": "0" * 64}, "names another image"),
        ({"image_sha256": other_digest(image_bytes())}, "names another image"),
        ({"app_id": "fixture-b"}, "app_id"),
        ({"basis": " "}, "basis"),
        ("not json", "declaration: not JSON"),
        (  # valid JSON but for one Latin-1 byte: a lenient decode would accept it
            json.dumps(declaration(image_bytes(), basis="b\u00e9"), ensure_ascii=False)
            .encode()
            .replace("b\u00e9".encode(), b"b\xe9"),
            "declaration: not UTF-8",
        ),
        *[
            ({"admission": {**ADMITTED, claim: not ADMITTED[claim]}}, f"admission.{claim}")
            for claim in sorted(ADMITTED)
        ],
    ],
    ids=[
        "none",
        "another-image",
        "last-digit",
        "another-app",
        "no-basis",
        "not-json",
        "not-utf8",
        *[f"claims-differ-{claim}" for claim in sorted(ADMITTED)],
    ],
)
def test_check_passes_an_admitted_manifest_only_with_its_own_declaration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], decl: Any, needle: str
) -> None:
    """A manifest's claims rest on a declaration for its app and image: a hand-made or hand-edited
    manifest (new digest, old claims) is otherwise indistinguishable from a generated one."""
    image = image_bytes()
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", image, "f1", ADMITTED)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc))
    (tmp_path / "firmware.bin").write_bytes(image)
    argv = ["pkg", "check", str(path), "--image", str(tmp_path / "firmware.bin")]
    argv += ["--dir-name", "fixture-a"]
    good = write_declaration(tmp_path, declaration(image), "good.json")
    code, report, _ = run(capsys, *argv, "--declaration", str(good))
    assert code == 0
    assert report
    assert report["declared"] is True
    assert report["declaration"] == {
        "sha256": hashlib.sha256(good.read_bytes()).hexdigest(),
        "basis": "synthetic test declaration",
    }
    if decl is not None:
        bad = tmp_path / "bad.json"
        if isinstance(decl, bytes):
            bad.write_bytes(decl)
        else:
            write_declaration(
                tmp_path, decl if isinstance(decl, str) else declaration(image, **decl), "bad.json"
            )
        argv += ["--declaration", str(bad)]
    code, report, _ = run(capsys, *argv)
    assert code == 1
    assert report
    assert report["passed"] is False
    assert report["declared"] is False
    assert report["declaration"] is None
    # The manifest's claims alone are admitted, and it still fails: the field says only that.
    assert report["claims_admitted"] is True
    assert "admitted" not in report
    assert any(needle in p for p in report["problems"]), report["problems"]


def test_check_does_not_judge_what_a_basis_says(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Runtime writes are admitted only as listed for the runtime a basis names, but that policy
    binds a declaration's author and reviewer: cardlab requires a non-empty basis and reads
    nothing in it, as its README says. A check of it would change this test and that text."""
    image = image_bytes()
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", image, "f1", ADMITTED)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc))
    decl = write_declaration(tmp_path, declaration(image, basis="unknown runtime; no review"))
    argv = ["pkg", "check", str(path), "--dir-name", "fixture-a", "--declaration", str(decl)]
    code, report, _ = run(capsys, *argv)
    assert code == 0
    assert report
    assert (report["passed"], report["declared"], report["claims_admitted"]) == (True, True, True)


def test_check_refuses_a_manifest_edited_for_a_rebuild_with_its_old_declaration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The PoC's packing precondition: a rebuilt image (same size, one byte differs) under a
    manifest whose digest was edited to match, with the old build's declaration."""
    old = image_bytes()
    new = old[:-1] + b"\x01"
    assert len(new) == len(old)
    doc = lifecycle.build_manifest("fixture-a", "A", "1", "fixture-a.bin", new, "f1", ADMITTED)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc))
    (tmp_path / "firmware.bin").write_bytes(new)
    stale = write_declaration(tmp_path, declaration(old))
    argv = ["pkg", "check", str(path), "--image", str(tmp_path / "firmware.bin")]
    code, report, _ = run(capsys, *argv, "--dir-name", "fixture-a", "--declaration", str(stale))
    assert code == 1
    assert report
    assert report["problems"] == [
        f"declaration.image_sha256 names another image (this image is {doc['image']['sha256']})"
    ]
    fresh = write_declaration(tmp_path, declaration(new), "fresh.json")
    argv += ["--dir-name", "fixture-a", "--declaration", str(fresh)]
    assert run(capsys, *argv)[0] == 0
    assert run(capsys, "pkg", "check", str(path), "--declaration", str(tmp_path / "absent"))[0] == 2


@pytest.mark.skipif(not TRACKED_MANIFESTS, reason="no tracked fixture manifests")
@pytest.mark.parametrize("path", TRACKED_MANIFESTS, ids=lambda p: p.parent.name)
def test_tracked_fixture_manifests_are_valid_admitted_and_fit_the_managed_slot(
    path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app = path.parent.name
    decl = TRACKED_DECLARATIONS / f"{app}.json"
    argv = ["pkg", "check", str(path), "--dir-name", app, "--declaration", str(decl)]
    code, report, _ = run(capsys, *argv)
    assert code == 0
    assert report
    assert report["claims_admitted"] is True
    assert report["declared"] is True  # its declaration names this app and image, same claims
    doc = json.loads(path.read_text())
    assert doc["image"]["size"] <= lifecycle.APP_SLOT_SIZE
    assert doc["data"]["format"] == "fixture-lfs-1"


def test_tracked_manifests_name_distinct_apps_and_images() -> None:
    docs = [json.loads(p.read_text()) for p in TRACKED_MANIFESTS]
    assert len(docs) == 2
    assert len({d["app_id"] for d in docs}) == 2
    assert len({d["image"]["sha256"] for d in docs}) == 2


def test_every_tracked_fixture_manifest_has_its_own_declaration_and_no_other() -> None:
    declared = sorted(p.stem for p in TRACKED_DECLARATIONS.glob("*.json"))
    assert declared == sorted(p.parent.name for p in TRACKED_MANIFESTS)


def test_require_ok_fails_a_blank_region_and_a_pending_operation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def decode(name: str, *extra: str) -> tuple[int, dict[str, Any]]:
        path = tmp_path / f"{name}.bin"
        path.write_bytes(dump_of(vector(name)))
        code, report, _ = run(capsys, "lcrec", "decode", str(path), *extra)
        assert report
        return code, report

    assert decode("blank")[0] == 0  # a plain inspection accepts a blank region
    code, report = decode("blank", "--require", "ok")
    assert code == 1
    assert report["status"] == "blank"
    assert report["requirement"] == {"require": "ok", "met": False}
    code, report = decode("one_record", "--require", "ok")
    assert code == 0
    assert report["pending_operation"] is False
    assert report["requirement"]["met"] is True
    code, report = decode("wrapped_ring_pending_restore", "--require", "ok")
    assert code == 1
    assert report["status"] == "ok"
    assert report["pending_operation"] is True
    assert decode("wrapped_ring_pending_restore")[0] == 0  # still a valid record without --require
    for name in ("ambiguous_same_seq", "foreign_layout", "corrupt_no_valid_copy"):
        assert decode(name, "--require", "ok")[0] == 1


def test_a_float_or_boolean_schema_is_not_schema_1() -> None:
    good = lifecycle.build_manifest("a1", "n", "1", "a1.bin", image_bytes(), "f1", ADMITTED)
    assert lifecycle.manifest_problems(json.dumps(good), "a1") == []
    for bad in (1.0, True):
        problems = lifecycle.manifest_problems(json.dumps({**good, "schema": bad}), "a1")
        assert any("schema" in p for p in problems)


def test_manifest_problems_reports_text_with_a_lone_surrogate() -> None:
    """The library check never raises on a ``str``: text that has no UTF-8 form is a problem."""
    good = lifecycle.build_manifest("a1", "n", "1", "a1.bin", image_bytes(), "f1", ADMITTED)
    text = json.dumps(good, ensure_ascii=False).replace('"n"', '"n\udcff"')
    assert lifecycle.manifest_problems(text, "a1") == ["manifest: not UTF-8"]


def test_manifest_problems_refuses_an_oversized_text_for_its_size_alone() -> None:
    """Like the loader, which reads no more than its buffer holds: text over 1023 bytes is refused
    for its size, unparsed, so nesting or keys beyond that bound cost nothing (Python's JSON
    decoder would hit its recursion limit on the first, and the repeated-key check work on all)."""
    size_only = ["manifest exceeds 1023 bytes (the loader's buffer)"]
    assert lifecycle.manifest_problems("[" * 200_000 + "]" * 200_000) == size_only
    many_keys = "{" + ",".join(f'"k{i}":0' for i in range(20_000)) + "}"
    assert lifecycle.manifest_problems(many_keys) == size_only
    assert lifecycle.manifest_problems('{"a":1,"a":2}' + " " * 1024) == size_only
