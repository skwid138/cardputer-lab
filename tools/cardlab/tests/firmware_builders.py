"""Synthetic firmware files, manifests and a local HTTP server for the fw and sd tests.

Everything is fake: tiny ESP32-S3 images, made-up repositories and digests of test bytes.
"""

import hashlib
import http.server
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from builders import (
    Entry,
    ImageSpec,
    app_description,
    bootloader_image,
    esp_image,
    partition_table,
)

COMMIT = "0123456789abcdef0123456789abcdef01234567"
MANIFEST_SOURCE = Path(__file__).resolve().parents[3] / "manifests" / "firmware.toml"

# The resident layout of manifests/firmware.toml.
RESIDENT_LAYOUT: list[dict[str, Any]] = [
    {"label": "nvs", "type": "data", "subtype": "nvs", "offset": 0x9000, "size": 0x5000},
    {"label": "otadata", "type": "data", "subtype": "ota", "offset": 0xE000, "size": 0x2000},
    {"label": "app0", "type": "app", "subtype": "test", "offset": 0x10000, "size": 0x150000},
    {
        "label": "coredump",
        "type": "data",
        "subtype": "coredump",
        "offset": 0x160000,
        "size": 0x10000,
    },
    {"label": "meshco", "type": "app", "subtype": "ota_0", "offset": 0x170000, "size": 0x170000},
    {"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": 0x2E0000, "size": 0x70000},
]

# A Bit Pirate-like merged image: factory app, an empty spiffs declared at 0x3E0000.
GUEST_TABLE = [
    Entry(1, 0x02, 0x9000, 0x6000, "nvs"),
    Entry(1, 0x01, 0xF000, 0x1000, "phy_init"),
    Entry(0, 0x00, 0x10000, 0x400000, "factory"),
    Entry(1, 0x82, 0x410000, 0x3E0000, "spiffs"),
    Entry(1, 0x03, 0x7F0000, 0x10000, "coredump"),
]


def app_blob(payload: int = 0x800, chip_id: int = 9, *, hash_appended: bool = True) -> bytes:
    segment = app_description(version="v9.9.9", project="fake_guest") + b"\x11" * payload
    spec = ImageSpec(segments=[(0x3C000020, segment)], chip_id=chip_id, hash_appended=hash_appended)
    return esp_image(spec)


def malformed_app(part: str, payload: int = 0x800) -> bytes:
    """A deliberately malformed app: only its checksum, or only its appended SHA-256, is wrong.

    A wrong checksum gets a recomputed SHA-256, so that the hash still matches and the checksum
    is the one thing broken.
    """
    body = bytearray(app_blob(payload))
    if part == "checksum":
        body[-33] ^= 0xFF  # the checksum byte ends the block before the 32-byte hash
        body[-32:] = hashlib.sha256(body[:-32]).digest()
    elif part == "sha256":
        body[-1] ^= 0xFF
    else:
        raise ValueError(part)
    return bytes(body)


def merged_blob(
    entries: list[Entry] | None = None,
    app: bytes | None = None,
    extra: dict[int, bytes] | None = None,
) -> bytes:
    entries = entries if entries is not None else GUEST_TABLE
    app = app if app is not None else app_blob()
    app_offset = next(e.offset for e in entries if e.type == 0)
    image = bytearray(b"\xff" * (app_offset + len(app)))
    boot = bootloader_image()
    image[: len(boot)] = boot
    image[0x8000 : 0x8000 + 0xC00] = partition_table(entries)
    image[app_offset : app_offset + len(app)] = app
    for offset, payload in (extra or {}).items():
        if len(image) < offset + len(payload):
            image.extend(b"\xff" * (offset + len(payload) - len(image)))
        image[offset : offset + len(payload)] = payload
    return bytes(image)


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


# --- TOML ----------


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return hex(value) if value >= 0x1000 else str(value)
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_value(v)}" for k, v in value.items()) + " }"
    raise TypeError(value)


def _is_table_array(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def _table(name: str, table: dict[str, Any], header: str, inline_arrays: tuple[str, ...]) -> str:
    lines = [header] if header else []
    nested: list[tuple[str, Any]] = []
    for key, value in table.items():
        is_array = _is_table_array(value) and key not in inline_arrays
        if isinstance(value, dict) or is_array:
            nested.append((key, value))
        else:
            lines.append(f"{key} = {_value(value)}")
    out = "\n".join(lines) + "\n"
    for key, value in nested:
        path = f"{name}.{key}" if name else key
        if isinstance(value, dict):
            out += "\n" + _table(path, value, f"[{path}]", inline_arrays)
        else:
            for item in value:
                out += "\n" + _table(path, item, f"[[{path}]]", inline_arrays)
    return out


def toml(document: dict[str, Any]) -> str:
    """A minimal TOML writer for test manifests (the stdlib only reads TOML)."""
    return _table("", document, "", ("partitions", "data"))


# --- manifests ----------


def entry(
    ident: str,
    blob: bytes,
    *,
    url: str = "",
    version: str = "v1.0",
    fmt: str = "merged",
    sd: bool = True,
    app_slot: int = 0x10000,
    data: list[dict[str, Any]] | None = None,
    mounts: list[dict[str, Any]] | None = None,
    klass: str | None = "compatible",
    validation: str | None = None,
    conditions: list[str] | None = None,
    hardware: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A manifest entry. ``klass`` None makes it unrated (the launcher and the resident).

    ``validation`` defaults to none for an unassessed guest and binary-inspected otherwise, and
    a compatible-with-conditions guest gets one synthetic condition unless ``conditions`` says.
    """
    asset = f"{ident}.bin"
    digest = sha256(blob)
    firmware: dict[str, Any] = {
        "id": ident,
        "name": f"Fake {ident}",
        "version": version,
        "license": "MIT",
        "chip": "esp32s3",
        "board": "cardputer-adv",
        "format": fmt,
        "sd": sd,
        "source": {
            "repo": f"example/{ident}",
            "tag": version,
            "commit": COMMIT,
            "asset": asset,
            "url": url or f"https://example.invalid/{ident}/{version}/{asset}",
            "size": len(blob),
            "sha256": digest,
            "upstream_digest": f"sha256:{digest}",
        },
        "install": {
            "app_slot": app_slot,
            "data": data if data is not None else [],
        },
        "mounts": mounts if mounts is not None else [],
        "assessment": {
            "date": "2026-12-01",
            "summary": "synthetic",
            "sources": ["tests"],
        },
    }
    if klass is not None:
        assessment = firmware["assessment"]
        assessment["class"] = klass
        if conditions is None and klass == "compatible-with-conditions":
            conditions = ["never use its synthetic factory reset"]
        if conditions:
            assessment["conditions"] = conditions
        default = "none" if klass == "unassessed" else "binary-inspected"
        assessment["validation"] = validation or default
    if hardware:
        firmware["hardware"] = hardware
    return firmware


SPIFFS_DATA = [{"label": "spiffs", "subtype": "spiffs", "size": 0x70000}]
LITTLEFS_BY_LABEL = [
    {
        "filesystem": "littlefs",
        "locate": "label",
        "label": "spiffs",
        "format_on_fail": "at-boot",
        "evidence": "synthetic",
    }
]
SPIFFS_FIRST = [
    {
        "filesystem": "spiffs",
        "locate": "first-of-subtype",
        "subtype": "spiffs",
        "format_on_fail": "at-boot",
        "evidence": "synthetic",
    }
]


def manifest(
    guests: list[dict[str, Any]],
    *,
    layout: list[dict[str, Any]] | None = None,
    resident_blob: bytes | None = None,
) -> dict[str, Any]:
    launcher = entry("launcher", app_blob(0x900), sd=False, klass=None)
    del launcher["install"]
    resident = entry(
        "meshcore",
        resident_blob or merged_blob(app=app_blob(0xA00)),
        app_slot=0x170000,
        data=SPIFFS_DATA,
        mounts=SPIFFS_FIRST,
        klass=None,
    )
    return {
        "schema": 1,
        "layout": {
            "name": "test-resident",
            "description": "synthetic resident layout",
            "launcher": "launcher",
            "resident": "meshcore",
            "resident_data": "mcdata",
            "flash_size": 0x800000,
            "partitions": layout if layout is not None else RESIDENT_LAYOUT,
        },
        "firmware": [launcher, resident, *guests],
    }


def write_manifest(directory: Path, document: dict[str, Any]) -> Path:
    path = directory / "manifests" / "firmware.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(toml(document))
    return path


# --- a local HTTP server ----------


@contextmanager
def http_server(
    files: dict[str, bytes], *, promise: int | None = None, redirects: dict[str, str] | None = None
) -> Iterator[str]:
    """Serve ``files`` (path -> bytes) on 127.0.0.1; yields the base URL. 404 for anything else.

    ``promise`` sends that Content-Length instead of the real one (then hangs up early), and
    ``redirects`` answers those paths with a 302 to another path.
    """

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if redirects and self.path in redirects:
                self.send_response(302)
                self.send_header("Location", redirects[self.path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = files.get(self.path)
            if body is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(promise or len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
