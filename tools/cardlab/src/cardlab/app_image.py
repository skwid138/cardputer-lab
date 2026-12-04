"""Validate ESP32 firmware images (bootloader or app) the way the ROM and bootloader do.

Layout (ESP-IDF esp_image_format.h): a 24-byte header (magic 0xE9, segment count, ...,
chip id at byte 12, hash-appended flag at byte 23), then segments (load address, length,
data). Padding follows so that a one-byte XOR checksum (seeded with 0xEF, over all segment
data) ends a 16-byte block. When the hash flag is set, a SHA-256 of everything up to and
including the checksum follows. Apps carry an esp_app_desc_t at the start of their first
segment.
"""

import hashlib
import struct
from dataclasses import dataclass

_HEADER = struct.Struct("<BBBBIB3sHBHH4sB")
_SEGMENT = struct.Struct("<II")
_IMAGE_MAGIC = 0xE9
_CHECKSUM_SEED = 0xEF
_MAX_SEGMENTS = 16
_APP_DESC_MAGIC = 0xABCD5432
_APP_DESC = struct.Struct("<IIII32s32s16s16s32s32s")


class AppImageError(ValueError):
    """The bytes are not a readable ESP image."""


@dataclass(frozen=True)
class AppDescription:
    version: str
    project_name: str
    compile_time: str
    compile_date: str
    idf_version: str


@dataclass(frozen=True)
class EspImage:
    chip_id: int
    segment_count: int
    length: int
    checksum_valid: bool
    sha256_valid: bool | None
    description: AppDescription | None

    @property
    def valid(self) -> bool:
        return self.checksum_valid and self.sha256_valid is not False


def _text(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def _description(blob: bytes) -> AppDescription | None:
    offset = _HEADER.size + _SEGMENT.size
    raw = blob[offset : offset + _APP_DESC.size]
    if len(raw) < _APP_DESC.size:
        return None
    magic, _, _, _, version, project, time, date, idf, _ = _APP_DESC.unpack(raw)
    if magic != _APP_DESC_MAGIC:
        return None
    return AppDescription(_text(version), _text(project), _text(time), _text(date), _text(idf))


def parse_esp_image(blob: bytes, *, expect_app_description: bool = True) -> EspImage:
    """Parse and verify an ESP image at the start of ``blob`` (extra trailing bytes are fine)."""
    if len(blob) < _HEADER.size:
        raise AppImageError("image is truncated (shorter than its header)")
    if blob[0] != _IMAGE_MAGIC:
        if blob[:32] == b"\xff" * 32:
            raise AppImageError("region is erased; no image present")
        raise AppImageError(f"bad image magic 0x{blob[0]:02x} (expected 0xe9)")

    header = _HEADER.unpack(blob[: _HEADER.size])
    # ESP-IDF reads the flag as a boolean (esp_image_format.c, process_image_header), so any
    # nonzero value means a digest follows and the bootloader checks it.
    segment_count, chip_id, hash_appended = header[1], header[7], header[12] != 0
    if not 0 < segment_count <= _MAX_SEGMENTS:
        raise AppImageError(f"implausible segment count {segment_count}")

    position = _HEADER.size
    checksum = _CHECKSUM_SEED
    for index in range(segment_count):
        if position + _SEGMENT.size > len(blob):
            raise AppImageError(f"image is truncated in segment {index} header")
        _, length = _SEGMENT.unpack(blob[position : position + _SEGMENT.size])
        position += _SEGMENT.size
        if position + length > len(blob):
            raise AppImageError(f"image is truncated in segment {index} data")
        for byte in blob[position : position + length]:
            checksum ^= byte
        position += length

    checksum_offset = position + (15 - position % 16)
    end = checksum_offset + 1 + (32 if hash_appended else 0)
    if end > len(blob):
        raise AppImageError("image is truncated before its checksum or hash")

    sha256_valid: bool | None = None
    if hash_appended:
        digest = hashlib.sha256(blob[: checksum_offset + 1]).digest()
        sha256_valid = digest == blob[checksum_offset + 1 : end]

    return EspImage(
        chip_id=chip_id,
        segment_count=segment_count,
        length=end,
        checksum_valid=blob[checksum_offset] == checksum,
        sha256_valid=sha256_valid,
        description=_description(blob) if expect_app_description else None,
    )
