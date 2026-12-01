"""Builders for synthetic ESP32 flash structures used by the tests.

Everything here is fake data. The formats follow ESP-IDF's documentation and source
(partition table entries, esp_image_header_t, esp_app_desc_t, esp_ota_select_entry_t).
"""

import hashlib
import struct
import zlib
from dataclasses import dataclass, field

FLASH_SIZE = 8 * 1024 * 1024
TABLE_OFFSET = 0x8000
TABLE_MAX = 0xC00
ESP32S3_CHIP_ID = 9


@dataclass(frozen=True)
class Entry:
    type: int
    subtype: int
    offset: int
    size: int
    label: str
    flags: int = 0


def partition_entry(entry: Entry) -> bytes:
    label = entry.label.encode().ljust(16, b"\x00")
    return struct.pack(
        "<2sBBII16sI",
        b"\xaa\x50",
        entry.type,
        entry.subtype,
        entry.offset,
        entry.size,
        label,
        entry.flags,
    )


def partition_table(entries: list[Entry], *, with_md5: bool = True) -> bytes:
    body = b"".join(partition_entry(e) for e in entries)
    if with_md5:
        body += b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(body).digest()
    return body.ljust(TABLE_MAX, b"\xff")


# arduino-esp32 default_8MB.csv, except the data partition can be resized for small fixtures.
def default_8mb_entries(spiffs_size: int = 0x180000) -> list[Entry]:
    return [
        Entry(1, 0x02, 0x9000, 0x5000, "nvs"),
        Entry(1, 0x00, 0xE000, 0x2000, "otadata"),
        Entry(0, 0x10, 0x10000, 0x330000, "app0"),
        Entry(0, 0x11, 0x340000, 0x330000, "app1"),
        Entry(1, 0x82, 0x670000, spiffs_size, "spiffs"),
        Entry(1, 0x03, 0x7F0000, 0x10000, "coredump"),
    ]


def app_description(
    *, version: str = "v0.5.0", project: str = "fake_project", idf: str = "v4.4.7"
) -> bytes:
    return struct.pack(
        "<IIII32s32s16s16s32s32s",
        0xABCD5432,
        0,
        0,
        0,
        version.encode(),
        project.encode(),
        b"00:00:00",
        b"Jan  1 2026",
        idf.encode(),
        bytes(32),
    ).ljust(256, b"\x00")


@dataclass
class ImageSpec:
    segments: list[tuple[int, bytes]] = field(default_factory=list)
    chip_id: int = ESP32S3_CHIP_ID
    hash_appended: bool = True


def esp_image(spec: ImageSpec) -> bytes:
    header = struct.pack(
        "<BBBBIB3sHBHH4sB",
        0xE9,
        len(spec.segments),
        2,
        0x3F,
        0x40370000,
        0xEE,
        b"\x00\x00\x00",
        spec.chip_id,
        0,
        0,
        0xFFFF,
        b"\x00" * 4,
        1 if spec.hash_appended else 0,
    )
    body = bytearray(header)
    checksum = 0xEF
    for load_addr, data in spec.segments:
        body += struct.pack("<II", load_addr, len(data)) + data
        for byte in data:
            checksum ^= byte
    padding = 15 - (len(body) % 16)
    body += b"\x00" * padding + bytes([checksum])
    if spec.hash_appended:
        body += hashlib.sha256(body).digest()
    return bytes(body)


def app_image(*, version: str = "v0.5.0", project: str = "fake_project") -> bytes:
    return esp_image(
        ImageSpec(
            segments=[
                (0x3C000020, app_description(version=version, project=project) + b"rodata" * 40),
                (0x40380000, b"\x01\x02\x03\x04" * 64),
            ]
        )
    )


def bootloader_image() -> bytes:
    return esp_image(ImageSpec(segments=[(0x3FCD0000, b"bootloader" * 30)]))


def ota_select_entry(seq: int, state: int = 0xFFFFFFFF) -> bytes:
    crc = zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF
    return struct.pack("<I20sII", seq, b"\xff" * 20, state, crc)


def otadata(
    sequences: tuple[int | None, int | None] = (None, None),
    states: tuple[int, int] = (0xFFFFFFFF, 0xFFFFFFFF),
) -> bytes:
    sectors = []
    for seq, state in zip(sequences, states, strict=True):
        entry = ota_select_entry(seq, state) if seq is not None else b""
        sector = entry.ljust(0x1000, b"\xff")
        sectors.append(sector)
    return b"".join(sectors)


def place(flash: bytearray, offset: int, data: bytes) -> None:
    flash[offset : offset + len(data)] = data


def flash_image(
    *,
    entries: list[Entry] | None = None,
    spiffs: bytes | None = None,
    ota: tuple[int | None, int | None] = (None, None),
    app: bytes | None = None,
) -> bytearray:
    entries = entries if entries is not None else default_8mb_entries()
    flash = bytearray(b"\xff" * FLASH_SIZE)
    place(flash, 0x0, bootloader_image())
    place(flash, TABLE_OFFSET, partition_table(entries))
    by_label = {e.label: e for e in entries}
    place(flash, by_label["otadata"].offset, otadata(ota))
    place(flash, by_label["app0"].offset, app if app is not None else app_image())
    if spiffs is not None:
        place(flash, by_label["spiffs"].offset, spiffs)
    return flash
