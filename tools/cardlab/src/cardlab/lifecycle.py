"""Fixed-slot lifecycle files, read-only: package manifests and the ``lcrec`` record region.

Mirrors the Launcher fork's formats at ``skwid138/Launcher`` 09a0674
(``src/lifecycle/lc_store.cpp`` ``parseManifest`` and ``src/lifecycle/lc_record.cpp``
``RecordStore``; ``parseManifest``, its helpers and ``loadManifest`` are unchanged up to the
core branch at 791c63e). The fork's ``feat/managed-fixed-slots-strict-manifest`` makes its
``parseManifest`` refuse the ambiguous text this module refuses; the shared corpus in
``tests/vectors/manifest-corpus`` pins the same verdict from both. Nothing here reads a device:
the inputs are files. Anything this module does not recognise is refused rather than guessed at
(fail closed). Admission flags are never assumed: a manifest is generated only from an explicit
declaration (``declaration_problems``).
"""

import hashlib
import json
import re
import struct
from collections import Counter
from typing import Any

# --- package manifests (lc_store.cpp) ---------------------------------------------------------

MANIFEST_MAX_BYTES = (
    1023  # Library::loadManifest reads into a 1024-byte buffer and refuses a full one
)
APP_SLOT_SIZE = 0x3E0000  # the Cardputer ADV policy's managed app region (bitpir)
GUEST_DATA = {"label": "spiffs", "subtype": 0x82, "size": 0x70000}  # the managed data region
ESP32_S3_CHIP_ID = 9
_APP_ID = re.compile(r"[a-z0-9]([a-z0-9._-]{0,46}[a-z0-9_-])?")
_FORMAT = re.compile(r"[A-Za-z0-9._+-]{1,32}")
_IMAGE_FILE = re.compile(r"[A-Za-z0-9._+-]{5,64}")
_MANIFEST_KEYS = ["schema", "app_id", "name", "version", "image", "data", "admission"]
_IMAGE_KEYS = ["file", "size", "sha256"]
_DATA_KEYS = ["label", "subtype", "size", "fs", "format"]
_ADMISSION_KEYS = ["fs_only", "nvs_state", "raw_flash", "self_update"]
_FS = ("littlefs", "spiffs", "fat")


def valid_app_id(value: object) -> bool:
    return isinstance(value, str) and len(value) <= 48 and _APP_ID.fullmatch(value) is not None


def _u32(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0xFFFFFFFF


def _utf8(value: object) -> bytes | None:
    """``value``'s UTF-8 bytes; None unless it is a string of Unicode characters. A lone
    surrogate (from a ``\\udcff`` JSON escape, or an undecodable command-line byte) has no UTF-8
    form, so no reader can tell what it says, although fork builds before its strict manifest
    reader (957f73a among them) accept some (``"v\\udcff"`` as a version)."""
    if not isinstance(value, str):
        return None
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError:
        return None


def _string(value: object) -> bytes | None:
    """``value``'s UTF-8 bytes when the fork reads all of it (None otherwise): its ``copyText``
    and ``strlen`` stop at the first NUL, so it would read less than is written."""
    encoded = _utf8(value)
    return encoded if encoded is not None and b"\0" not in encoded else None


def _text(value: object, cap: int) -> bool:
    encoded = _string(value)
    return encoded is not None and 0 < len(encoded) < cap


class DuplicateKey(ValueError):
    pass


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    counts = Counter(key for key, _ in pairs)
    if dupes := sorted(key for key, count in counts.items() if count > 1):
        raise DuplicateKey(f"duplicate keys {dupes}")
    return dict(pairs)


def strict_json(text: str) -> Any:
    """``json.loads`` that refuses a repeated key in any object. ArduinoJson 7.4.3 (like Python)
    silently takes the last copy, so the fork before its strict manifest reader reads
    ``"nvs_state": true, "nvs_state": false`` as admitted: ambiguous to a reader, so refused here
    (and by the strict reader)."""
    return json.loads(text, object_pairs_hook=_unique_keys)


def manifest_problems(text: str, app_dir: str | None = None) -> list[str]:
    """Why ``text`` is not an acceptable manifest (empty: it is). ``app_dir`` is the package
    directory name.

    It refuses everything the fork's ``loadManifest`` refuses (its ``parseManifest`` and the
    1 KiB buffer it reads into), and also repeated keys (ArduinoJson takes the last), text that
    is not UTF-8, a NUL in a string (the fork reads up to it), JSON beyond RFC 8259 (single
    quotes, unquoted keys, ``+1``, ``01``, raw control characters) and trailing content. Fork
    builds before its strict manifest reader (957f73a among them) accept those; the strict reader
    refuses them too, and ``tests/vectors/manifest-corpus`` pins the same verdict from both. Each
    would make what a reader sees differ from what the device reads, so keep the strictness:
    never loosen this to match a fork build."""
    encoded = _utf8(text)
    if encoded is None:
        return ["manifest: not UTF-8"]
    if len(encoded) > MANIFEST_MAX_BYTES:  # the loader reads no further either
        return [f"manifest exceeds {MANIFEST_MAX_BYTES} bytes (the loader's buffer)"]
    try:
        doc = strict_json(text)
    except DuplicateKey as error:
        return [f"ambiguous: {error} (the fork would take the last of each)"]
    except ValueError:
        return ["not JSON"]
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    problems: list[str] = []
    for name, keys, obj in (
        ("manifest", _MANIFEST_KEYS, doc),
        ("image", _IMAGE_KEYS, doc.get("image")),
        ("data", _DATA_KEYS, doc.get("data")),
        ("admission", _ADMISSION_KEYS, doc.get("admission")),
    ):
        if not isinstance(obj, dict):
            problems.append(f"{name}: missing or not an object")
        elif extra := sorted(set(obj) - set(keys)):
            problems.append(f"{name}: unknown keys {extra}")
    if problems:
        return problems
    image, data, adm = doc["image"], doc["data"], doc["admission"]

    def need(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    need(type(doc.get("schema")) is int and doc["schema"] == 1, "schema must be the integer 1")
    need(valid_app_id(doc.get("app_id")), "app_id invalid")
    if app_dir is not None:
        need(doc.get("app_id") == app_dir, "app_id differs from its package directory")
    need(_text(doc.get("name"), 33), "name must be 1..32 bytes of UTF-8 text, no NUL")
    need(_string(doc.get("version")) is not None, "version must be UTF-8 text, no NUL")
    file = image.get("file")
    need(
        isinstance(file, str)
        and _IMAGE_FILE.fullmatch(file) is not None
        and file.endswith(".bin")
        and not file.startswith("."),
        "image.file invalid",
    )
    need(_u32(image.get("size")) and image["size"] > 0, "image.size must be a positive u32")
    need(
        isinstance(image.get("sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", image["sha256"]) is not None,
        "image.sha256 must be 64 lowercase hex digits",
    )
    need(_text(data.get("label"), 17), "data.label must be 1..16 bytes of UTF-8 text, no NUL")
    need(_u32(data.get("subtype")) and data["subtype"] <= 0xFE, "data.subtype must be 0..254")
    need(_u32(data.get("size")), "data.size must be a u32")
    need(data.get("fs") in _FS, "data.fs must be littlefs, spiffs or fat")
    need(
        isinstance(data.get("format"), str) and _FORMAT.fullmatch(data["format"]) is not None,
        "data.format invalid",
    )
    for key in _ADMISSION_KEYS:
        need(isinstance(adm.get(key), bool), f"admission.{key} must be a boolean")
    return problems


# The values the fork's ``admitted()`` requires (``fsOnly && !nvsState && !rawFlash &&
# !selfUpdate``): the only guests the first increment admits.
ADMITTED_CLAIMS = {"fs_only": True, "nvs_state": False, "raw_flash": False, "self_update": False}


def admitted(doc: dict[str, Any]) -> bool:
    return not admission_refusals(doc["admission"])


def admission_refusals(admission: dict[str, Any]) -> list[str]:
    """The claims that keep a guest out, one message each (empty: admitted). Only a JSON
    boolean equal to the admitted value passes."""
    return [
        f"guest is not admitted: {key} is declared {json.dumps(admission[key])}, the managed "
        f"slot admits only {key} {json.dumps(want)}"
        for key, want in ADMITTED_CLAIMS.items()
        if admission[key] is not want
    ]


# --- admission declarations -------------------------------------------------------------------
#
# A manifest's admission flags are claims about behaviour no image check can establish: an
# image's size and header say nothing about where it keeps state, whether it writes flash outside
# its data partition, uses NVS or updates itself. So ``pkg manifest`` never invents them: it
# copies them from a declaration a person made for this exact image, and says what they rest on.
# The checks here establish a declaration's form and its binding to one image, never that its
# claims are true: a claim covers what its basis says it covers.
#
# The claims describe application persistence only: the state the guest's own code, and the
# libraries it links, keep (fs_only: all of it in the declared data partition, mounted by its
# label; nvs_state: some in NVS; raw_flash: that code writes flash outside the data partition;
# self_update: it changes an app image or the boot selection). The platform runtime's own writes
# are outside them. By policy they are admitted only one by one as the README's "What the claims
# cover" lists them for a pinned runtime (for Arduino-ESP32 4.0.0: NVS initialisation and its
# whole-partition erase on two errors, the rollback mark-valid, a core dump on a panic), for a
# guest built on that runtime; no other runtime write, and no unlisted runtime, is admitted. That
# policy binds a declaration's author and reviewer; it is not checked here: declaration_problems
# requires only a non-empty basis, and the device reads only the four claims.

_DECLARATION_KEYS = ["schema", "app_id", "image_sha256", "admission", "basis"]


def declaration_problems(text: str, app_id: str, image_sha256: str) -> list[str]:
    """Why ``text`` is not a usable admission declaration for ``app_id``'s image with SHA-256
    ``image_sha256`` (empty: usable). Every key is required, unknown and repeated keys are
    refused, every claim must be a JSON boolean, and the declaration names the app and the
    exact image it was made for."""
    try:
        doc = strict_json(text)
    except DuplicateKey as error:
        return [f"declaration is ambiguous: {error}"]
    except ValueError:
        return ["declaration: not JSON"]
    if not isinstance(doc, dict):
        return ["declaration: not a JSON object"]
    problems: list[str] = []
    if missing := [key for key in _DECLARATION_KEYS if key not in doc]:
        problems.append(f"declaration: missing keys {missing}")
    if extra := sorted(set(doc) - set(_DECLARATION_KEYS)):
        problems.append(f"declaration: unknown keys {extra}")
    if "schema" in doc and not (type(doc["schema"]) is int and doc["schema"] == 1):
        problems.append("declaration.schema must be the integer 1")
    if "app_id" in doc and doc["app_id"] != app_id:
        problems.append(f"declaration.app_id is {doc['app_id']!r}, not the app id {app_id!r}")
    if "image_sha256" in doc:
        sha = doc["image_sha256"]
        if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
            problems.append("declaration.image_sha256 must be 64 lowercase hex digits")
        elif sha != image_sha256:
            problems.append(
                f"declaration.image_sha256 names another image (this image is {image_sha256})"
            )
    if "basis" in doc and not (isinstance(doc["basis"], str) and doc["basis"].strip()):
        problems.append("declaration.basis must say what the claims rest on (non-empty text)")
    if "admission" in doc:
        adm = doc["admission"]
        if not isinstance(adm, dict):
            problems.append("declaration.admission: missing or not an object")
        else:
            if missing := [key for key in _ADMISSION_KEYS if key not in adm]:
                problems.append(f"declaration.admission: missing claims {missing}")
            if extra := sorted(set(adm) - set(_ADMISSION_KEYS)):
                problems.append(f"declaration.admission: unknown keys {extra}")
            problems += [
                f"declaration.admission.{key} must be a JSON boolean"
                for key in _ADMISSION_KEYS
                if key in adm and not isinstance(adm[key], bool)
            ]
    return problems


def claims_differ(declared: dict[str, Any], stated: dict[str, Any]) -> list[str]:
    """The manifest's claims (``stated``) that are not exactly its declaration's (both already
    checked to be JSON booleans), one message each (empty: the same claims)."""
    return [
        f"admission.{key} is {json.dumps(stated[key])}, its declaration declares "
        f"{json.dumps(declared[key])}"
        for key in _ADMISSION_KEYS
        if stated[key] is not declared[key]
    ]


def data_shape_problems(doc: dict[str, Any]) -> list[str]:
    """``dataShapeMatches`` against the Cardputer ADV managed data region."""
    data = doc["data"]
    return [
        f"data.{key} is {data[key]!r}, the managed data slot has {want!r}"
        for key, want in GUEST_DATA.items()
        if data[key] != want
    ]


def image_problems(image: bytes, doc: dict[str, Any]) -> list[str]:
    """The image against its manifest and the engine's cheap pre-checks (size, ESP32-S3 header)."""
    problems: list[str] = []
    if len(image) != doc["image"]["size"]:
        problems.append(f"image is {len(image)} bytes, the manifest says {doc['image']['size']}")
    if hashlib.sha256(image).hexdigest() != doc["image"]["sha256"]:
        problems.append("image SHA-256 differs from the manifest")
    if len(image) > APP_SLOT_SIZE:
        problems.append(f"image exceeds the managed app slot ({APP_SLOT_SIZE:#x} bytes)")
    if len(image) < 24 or image[0] != 0xE9:
        problems.append("not an ESP image (magic 0xE9 missing)")
    elif struct.unpack_from("<H", image, 12)[0] != ESP32_S3_CHIP_ID:
        problems.append("image header names another chip than the ESP32-S3")
    return problems


def build_manifest(
    app_id: str,
    name: str,
    version: str,
    image_file: str,
    image: bytes,
    fmt: str,
    admission: dict[str, bool],
) -> dict[str, Any]:
    """A manifest for ``image`` in the managed data slot's shape. ``admission`` is the declared
    claims, copied as given (no defaults: whether the guest is admitted is for the caller)."""
    return {
        "schema": 1,
        "app_id": app_id,
        "name": name,
        "version": version,
        "image": {
            "file": image_file,
            "size": len(image),
            "sha256": hashlib.sha256(image).hexdigest(),
        },
        "data": {**GUEST_DATA, "fs": "littlefs", "format": fmt},
        "admission": {key: admission[key] for key in _ADMISSION_KEYS},
    }


# --- the record region (lc_record.cpp) ----------------------------------------------------------

SECTOR = 0x1000
COPY_BYTES = 2048  # RecordStore::kBytes: one encoded copy per ring sector
HEADER = 12
MAGIC = b"LCR1"
VERSION = 1
CARDPUTER_ADV_RING_SECTORS = 8
# lc_layout.cpp kCardputerAdv: (label, type, subtype, offset, size, role) of the app, data and
# record regions
_CARDPUTER_REGIONS = (
    ("bitpir", 0x00, 0x11, 0x350000, 0x3E0000, 3),
    ("spiffs", 0x01, 0x82, 0x730000, 0x70000, 4),
    ("lcrec", 0x40, 0x00, 0x7F0000, 0x10000, 5),
)
_PHASE = ["none", "leaving", "captured", "writing", "enabling"]
_CHOICE = ["none", "restore", "fresh", "keep"]
_SLOT_STATE = ["empty", "installed", "in_flux"]
_DATA_STATE = ["empty", "owned", "in_flux"]


def cardputer_adv_fingerprint(ring_sectors: int = CARDPUTER_ADV_RING_SECTORS) -> bytes:
    """``layoutFingerprint`` (lc_engine.cpp) of the Cardputer ADV managed layout."""
    buf = b""
    for label, typ, subtype, offset, size, role in _CARDPUTER_REGIONS:
        buf += (
            label.encode().ljust(16, b"\0")
            + bytes([typ, subtype])
            + struct.pack("<II", offset, size)
        )
        buf += bytes([role, 0])
    digest: bytes = hashlib.sha256(buf + struct.pack("<I", ring_sectors)).digest()
    return digest


class _Cursor:
    def __init__(self, raw: bytes, pos: int, end: int) -> None:
        self.raw, self.pos, self.end, self.ok = raw, pos, end, True

    def take(self, n: int) -> bytes:
        if self.pos + n > self.end:
            self.ok = False
            return b"\0" * n
        out = self.raw[self.pos : self.pos + n]
        self.pos += n
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def u32(self) -> int:
        value: int = struct.unpack("<I", self.take(4))[0]
        return value

    def enum(self, maximum: int) -> int:
        value = self.u8()
        if value > maximum:
            self.ok = False
        return value

    def text(self, cap: int, validator: Any) -> str:
        """Bounded NUL-terminated text: terminated, valid when non-empty, zero after the NUL."""
        raw = self.take(cap + 1)
        if not self.ok:
            return ""
        end = raw.index(0) if 0 in raw else cap
        if raw[cap] != 0 or any(raw[end:]):
            self.ok = False
            return ""
        try:
            value = raw[:end].decode("ascii")
        except UnicodeDecodeError:
            self.ok = False
            return ""
        if value and not validator(value):
            self.ok = False
        return value

    def gen(self) -> dict[str, Any]:
        number = self.u32()
        return {"gen": number, "sha256": self.take(32).hex()}


def _valid_format(value: str) -> bool:
    return _FORMAT.fullmatch(value) is not None


def _decode_copy(raw: bytes, fingerprint: bytes) -> tuple[str, dict[str, Any], str]:
    """(state, record, reason): state is valid, foreign or invalid. Never decodes an unknown
    version, a length that overruns the copy, or a copy whose SHA-256 does not match."""
    if raw[:4] != MAGIC:
        return "invalid", {}, "bad magic"
    version, payload = struct.unpack_from("<HH", raw, 4)
    if version != VERSION:
        return "invalid", {}, f"unsupported record version {version}"
    if HEADER + payload + 32 > COPY_BYTES:
        return "invalid", {}, "payload length overruns the copy"
    if (
        hashlib.sha256(raw[: HEADER + payload]).digest()
        != raw[HEADER + payload : HEADER + payload + 32]
    ):
        return "invalid", {}, "SHA-256 mismatch"
    cur = _Cursor(raw, 8, HEADER + payload)
    rec: dict[str, Any] = {"seq": cur.u32()}
    fp = cur.take(32)
    rec["next_gen"] = cur.u32()
    rec["slot"] = {
        "state": cur.enum(2),
        "app": cur.text(48, valid_app_id),
        "image_sha256": cur.take(32).hex(),
        "image_size": cur.u32(),
    }
    rec["data"] = {
        "state": cur.enum(2),
        "owner": cur.text(48, valid_app_id),
        "format": cur.text(32, _valid_format),
    }
    op: dict[str, Any] = {
        "phase": cur.enum(4),
        "choice": cur.enum(3),
        "target": cur.text(48, valid_app_id),
    }
    op["target_image_sha256"] = cur.take(32).hex()
    op["target_image_size"] = cur.u32()
    op["target_format"] = cur.text(32, _valid_format)
    op["outgoing"] = cur.text(48, valid_app_id)
    op["outgoing_image_sha256"] = cur.take(32).hex()
    op["outgoing_image_size"] = cur.u32()
    op["capture"] = cur.gen()
    op["capture_session"] = cur.u32()
    op["restore"] = cur.gen()
    rec["op"] = op
    marks = []
    for _ in range(8):
        app = cur.text(48, valid_app_id)
        mark = cur.gen()
        if app:
            marks.append({"app": app, **mark})
    rec["marks"] = marks
    if not cur.ok or cur.pos != cur.end:
        return "invalid", {}, "fields malformed or trailing bytes"
    if fp != fingerprint:
        return "foreign", {"layout_fingerprint": fp.hex()}, "written for another layout"
    # Present the enums by name, after the structural checks.
    rec["slot"]["state"] = _SLOT_STATE[rec["slot"]["state"]]
    rec["data"]["state"] = _DATA_STATE[rec["data"]["state"]]
    op["phase"], op["choice"] = _PHASE[op["phase"]], _CHOICE[op["choice"]]
    return "valid", rec, ""


def decode_region(dump: bytes, ring_sectors: int = CARDPUTER_ADV_RING_SECTORS) -> dict[str, Any]:
    """Classify a record-region dump as ``RecordStore::load`` does; decode the record in force.

    The dump must hold at least ``ring_sectors`` 4 KiB sectors from the region's start. The result
    ``status`` is one of ok, blank, corrupt, ambiguous or foreign; only ok and blank pass.
    """
    if ring_sectors < 2 or len(dump) < ring_sectors * SECTOR:
        raise ValueError(f"the dump must hold at least {ring_sectors} sectors of {SECTOR} bytes")
    fingerprint = cardputer_adv_fingerprint(ring_sectors)
    entries: list[dict[str, Any]] = []
    best: tuple[int, int] | None = None  # (seq, sector)
    best_raw = b""
    ambiguous = foreign = False
    non_blank = 0
    first_non_blank = -1
    for sector in range(ring_sectors):
        raw = dump[sector * SECTOR : sector * SECTOR + COPY_BYTES]
        if raw == b"\xff" * COPY_BYTES:
            entries.append({"sector": sector, "state": "blank"})
            continue
        non_blank += 1
        first_non_blank = sector if first_non_blank < 0 else first_non_blank
        state, rec, reason = _decode_copy(raw, fingerprint)
        entry: dict[str, Any] = {"sector": sector, "state": state}
        if state == "valid":
            entry["seq"] = rec["seq"]
            entry["record"] = rec
            if best is None or rec["seq"] > best[0]:
                best, best_raw, ambiguous = (rec["seq"], sector), raw, False
            elif rec["seq"] == best[0] and raw != best_raw:
                ambiguous = True
        else:
            entry["reason"] = reason
            foreign = foreign or state == "foreign"
        entries.append(entry)
    first_write_cut = best is None and not foreign and non_blank == 1 and first_non_blank == 0
    if foreign:
        status = "foreign"
    elif non_blank == 0 or first_write_cut:
        status = "blank"
    elif best is None:
        status = "corrupt"
    elif ambiguous:
        status = "ambiguous"
    else:
        status = "ok"
    result: dict[str, Any] = {
        "status": status,
        "ring_sectors": ring_sectors,
        "layout": "cardputer-adv",
        "layout_fingerprint": fingerprint.hex(),
        "entries": entries,
    }
    if status == "ok" and best is not None:
        record = next(e["record"] for e in entries if e["sector"] == best[1])
        result["active_sector"] = best[1]
        result["pending_operation"] = (
            record["op"]["phase"] != "none"
            or record["slot"]["state"] == "in_flux"
            or record["data"]["state"] == "in_flux"
        )
        result["record"] = record
        result["latest_generation_per_app"] = {m["app"]: m["gen"] for m in record["marks"]}
    return result
