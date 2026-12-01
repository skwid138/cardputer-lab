"""Regenerate the synthetic SPIFFS fixtures with Espressif's own spiffsgen.py.

Using an independent SPIFFS writer keeps the reader honest: the tests check cardlab
against Espressif's implementation, not against a writer of our own. All content is fake.

    uv run python tests/fixtures/make_fixtures.py --spiffsgen /path/to/spiffsgen.py

spiffsgen.py comes from ESP-IDF v4.4.7 (commit 38eeba213aa695aabfd6d89aa9f5078dbe5a94c3),
the IDF inside arduino-esp32 2.0.17, which zbruceli MeshCore v0.5.0 builds with. Its SHA-256
and flags are pinned in ``cardlab.spiffsgen`` and match that build's sdkconfig: 256-byte
pages, 4 KiB blocks, 32-byte names, 4-byte metadata, magic with length, unaligned object
index tables.
"""

import argparse
import sys
import tempfile
from pathlib import Path

from cardlab import spiffsgen
from cardlab.ed25519 import expand_seed, public_key_from_expanded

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


def build(script: Path, files: dict[str, bytes], output: Path, image_size: int) -> None:
    """Pack ``files`` with spiffsgen via cardlab's pinned wrapper, which verifies the result."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        output.unlink(missing_ok=True)  # regenerating is the point of this script
        spiffsgen.pack(script, root, image_size, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spiffsgen", type=Path, required=True)
    args = parser.parse_args()
    try:
        for name, files, size in fixture_specs():
            build(args.spiffsgen, files, FIXTURES / name, size)
    except spiffsgen.SpiffsgenError as error:
        sys.exit(str(error))


def fixture_specs() -> list[tuple[str, dict[str, bytes], int]]:
    return [
        ("meshcore-node.spiffs.bin", meshcore_node_files(), SMALL),
        ("meshcore-node-448k.spiffs.bin", meshcore_node_files(), LAUNCHER_DATA),
        ("empty.spiffs.bin", {}, SMALL),
    ]


if __name__ == "__main__":
    main()
