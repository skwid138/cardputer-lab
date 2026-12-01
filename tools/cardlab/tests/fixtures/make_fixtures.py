"""Regenerate the synthetic SPIFFS fixtures with Espressif's own spiffsgen.py.

Using an independent SPIFFS writer keeps the reader honest: the tests check cardlab
against Espressif's implementation, not against a writer of our own. All content is fake.

    uv run python tests/fixtures/make_fixtures.py --spiffsgen /path/to/spiffsgen.py

spiffsgen.py comes from ESP-IDF v4.4.7
(commit 38eeba213aa695aabfd6d89aa9f5078dbe5a94c3) (the IDF inside arduino-esp32 2.0.17, which
zbruceli MeshCore v0.5.0 builds with). Its expected SHA-256 is pinned below. The flags
match that build's sdkconfig: 256-byte pages, 4 KiB blocks, 32-byte names, 4-byte
metadata, magic with length, unaligned object index tables.
"""

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

from cardlab.ed25519 import expand_seed, public_key_from_expanded

SPIFFSGEN_SHA256 = "5779792a4d98a12383233267511735769a201b5c2c79b582186a40c22b7c6466"
FIXTURES = Path(__file__).parent
SMALL = 64 * 1024
LAUNCHER_DATA = 0x70000  # the data-partition size Launcher 3.0.0 creates; the migration target

# Recognisable fake secrets. Tests assert these never appear in any output.
FAKE_SEED = bytes([0x11] * 32)
FAKE_CHANNEL_SECRET = bytes([0xC5] * 16) + bytes(16)


def meshcore_node_files() -> dict[str, bytes]:
    expanded = expand_seed(FAKE_SEED)
    public = public_key_from_expanded(expanded)
    contacts = b"".join(
        bytes([0xA0 + n] * 32) + f"fake contact {n}".encode().ljust(32, b"\x00") + bytes(88)
        for n in range(3)
    )
    channels = b"".join(
        bytes(4)
        + (b"fake channel" if n == 1 else b"").ljust(32, b"\x00")
        + (FAKE_CHANNEL_SECRET if n == 1 else bytes(32))
        for n in range(8)
    )
    return {
        "identity/_main.id": public + expanded,
        "contacts3": contacts,
        "channels2": channels,
        "prefs.json": b'{"name":"fake-node","freq":915.0}',
        "msgs": bytes(i % 251 for i in range(26_000)),
        "bl/0a1b2c3d": b"fake blob\n",
    }


def build(spiffsgen: Path, files: dict[str, bytes], output: Path, image_size: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        subprocess.run(
            [
                sys.executable,
                "-I",
                str(spiffsgen),
                str(image_size),
                str(root),
                str(output),
                "--page-size",
                "256",
                "--block-size",
                "4096",
                "--obj-name-len",
                "32",
                "--meta-len",
                "4",
                "--use-magic",
                "--use-magic-len",
            ],
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spiffsgen", type=Path, required=True)
    args = parser.parse_args()
    digest = hashlib.sha256(args.spiffsgen.read_bytes()).hexdigest()
    if digest != SPIFFSGEN_SHA256:
        sys.exit(f"spiffsgen.py SHA-256 {digest} does not match the pinned {SPIFFSGEN_SHA256}")
    for name, files, size in fixture_specs():
        build(args.spiffsgen, files, FIXTURES / name, size)


def fixture_specs() -> list[tuple[str, dict[str, bytes], int]]:
    return [
        ("meshcore-node.spiffs.bin", meshcore_node_files(), SMALL),
        ("meshcore-node-448k.spiffs.bin", meshcore_node_files(), LAUNCHER_DATA),
        ("empty.spiffs.bin", {}, SMALL),
    ]


if __name__ == "__main__":
    main()
