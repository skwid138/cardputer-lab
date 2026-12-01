"""Pack a directory into a SPIFFS image with Espressif's own spiffsgen.py, then prove it.

The migration moves the MeshCore identity into a smaller partition, so the image must be
rebuilt rather than copied. Building it with Espressif's tool (the same one ESP-IDF uses for
`spiffs_create_partition_image`) avoids trusting cardlab's own writer for real key
material. cardlab still reads the result back and refuses it unless every file matches.

The script is third-party code: it runs only if its SHA-256 matches the pinned copy from
ESP-IDF v4.4.7, the IDF inside arduino-esp32 2.0.17 that zbruceli MeshCore v0.5.0 uses.
"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from cardlab.spiffs import BLOCK_SIZE, SpiffsError, read_spiffs

ESP_IDF_COMMIT = "38eeba213aa695aabfd6d89aa9f5078dbe5a94c3"
SPIFFSGEN_SHA256 = "5779792a4d98a12383233267511735769a201b5c2c79b582186a40c22b7c6466"
SPIFFSGEN_URL = (
    f"https://raw.githubusercontent.com/espressif/esp-idf/{ESP_IDF_COMMIT}"
    "/components/spiffs/spiffsgen.py"
)
# arduino-esp32 2.0.17 esp32s3 sdkconfig: 256 B pages, 4 KiB blocks, 32 B names, 4 B
# metadata, magic with length; SPIFFS_ALIGNED_OBJECT_INDEX_TABLES is 0 (flag omitted).
FLAGS = [
    "--page-size", "256", "--block-size", "4096", "--obj-name-len", "32",
    "--meta-len", "4", "--use-magic", "--use-magic-len",
]  # fmt: skip


class SpiffsgenError(Exception):
    """Packing failed or produced an image that does not match its source."""


class SpiffsgenUsageError(SpiffsgenError):
    """The request itself is wrong: unpinned script, existing output, bad size."""


def command(script: Path, source_dir: Path, size: int, output: Path) -> list[str]:
    # -I: the script must not import anything from its own directory or the CWD.
    return [sys.executable, "-I", str(script), str(size), str(source_dir), str(output), *FLAGS]


def files_from_dir(root: Path) -> dict[str, bytes]:
    """The SPIFFS names spiffsgen gives a directory's files: "/" + the relative path."""
    return {
        "/" + path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def pack(
    script: Path,
    source_dir: Path,
    size: int,
    output: Path,
    *,
    expected_sha256: str = SPIFFSGEN_SHA256,
) -> dict[str, Any]:
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise SpiffsgenUsageError(
            f"spiffsgen.py SHA-256 {digest} does not match the pinned {expected_sha256}"
        )
    if output.exists():
        raise SpiffsgenUsageError(f"{output} exists; refusing to overwrite it")
    if size <= 0 or size % BLOCK_SIZE:
        raise SpiffsgenUsageError(f"size {size:#x} is not a whole number of 4 KiB blocks")

    result = subprocess.run(
        command(script, source_dir, size, output), capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        output.unlink(missing_ok=True)
        raise SpiffsgenError(f"spiffsgen.py failed: {result.stderr.strip()[-500:]}")
    os.chmod(output, 0o600)

    source = files_from_dir(source_dir)
    try:
        volume = read_spiffs(output.read_bytes())
        packed = {f.name: f.data for f in volume.files}
        intact = volume.magic_valid and not volume.problems and len(volume.files) == len(packed)
    except SpiffsError:
        packed, intact = {}, False
    if not intact or packed != source:
        output.unlink()
        raise SpiffsgenError("the packed volume's files differ from the source; deleted it")
    return {
        "version": 1,
        "size": f"{size:#x}",
        "files": len(source),
        "bytes": sum(len(data) for data in source.values()),
        "matches_source": True,
    }
