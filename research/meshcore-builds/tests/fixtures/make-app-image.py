"""Test fixture for the stub pio: write a structurally valid ESP32-S3 app image.

Usage: make-app-image.py BUILDERS_DIR OUTPUT SPLASH_VERSION STOCK_VERSION APP_VERSION EPOCH

The image is built with cardlab's own test builders (tools/cardlab/tests/builders.py), so the
tests use one image encoder: a header, a first segment that starts with an esp_app_desc_t and
holds the strings mc-test-build.sh looks for, a second segment, the XOR checksum and the
appended SHA-256, and nothing after it. Each STUB_* variable below breaks exactly one property,
for the refusal tests:

  STUB_BAD_CHECKSUM  wrong checksum byte (the appended SHA-256 is recomputed, so only it fails)
  STUB_BAD_HASH      wrong appended SHA-256
  STUB_BAD_SEGMENT   first segment's length runs past the end of the file
  STUB_TRAILING      16 bytes after the image
  STUB_WRONG_CHIP    chip id 0 (ESP32) instead of 9 (ESP32-S3)
  STUB_NO_APP_DESC   no esp_app_desc_t
  STUB_OVERSIZE      an extra 0x170000-byte segment: valid, but larger than the meshco slot
  STUB_STOCK_SPLASH_TOO  also holds the stock splash string
  STUB_NO_APP_VERSION    lacks the app-reported version string
"""

import hashlib
import os
import struct
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    builders_dir, output, splash, stock, app_version, epoch = argv
    sys.path.insert(0, builders_dir)
    from builders import ESP32S3_CHIP_ID, ImageSpec, app_description, esp_image

    env = os.environ
    strings = [f"MeshCore Cardputer v{splash}"]
    if env.get("STUB_STOCK_SPLASH_TOO"):
        strings.append(f"MeshCore Cardputer v{stock}")
    if not env.get("STUB_NO_APP_VERSION"):
        strings.append(app_version)
    strings.append(f"epoch {epoch}")
    rodata = b"".join(s.encode() + b"\0" for s in strings)
    description = (
        b""
        if env.get("STUB_NO_APP_DESC")
        else app_description(version="esp-idf: v4.4.7", project="arduino-lib-builder")
    )
    segments = [(0x3C000020, description + rodata), (0x40380000, b"\x01\x02\x03\x04" * 64)]
    if env.get("STUB_OVERSIZE"):
        segments.append((0x42000020, bytes(0x170000)))
    chip = 0 if env.get("STUB_WRONG_CHIP") else ESP32S3_CHIP_ID
    image = bytearray(esp_image(ImageSpec(segments=segments, chip_id=chip)))
    if env.get("STUB_BAD_CHECKSUM"):
        image[-33] ^= 0xFF
        image[-32:] = hashlib.sha256(image[:-32]).digest()
    if env.get("STUB_BAD_HASH"):
        image[-1] ^= 0xFF
    if env.get("STUB_BAD_SEGMENT"):
        struct.pack_into("<I", image, 24 + 4, 0x7FFFFFF0)
    if env.get("STUB_TRAILING"):
        image += b"\xff" * 16
    Path(output).write_bytes(bytes(image))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
