"""Write a synthetic 8 MiB flash image that holds only the manifest layout's partition table.

Usage: synthetic-prewrite.py CARDLAB_SRC MANIFEST LABEL OUTPUT

mc-test-build.sh runs `cardlab slot plan` against this image. A deployment candidate thus gets
the same artifact and slot checks that fgate (#48) applies before a real write: one valid
ESP32-S3 app image (segments, checksum, appended SHA-256, app description, no trailing bytes),
and a write whose erased sectors stay inside the target slot and clear of every other partition.

The image is not a device read. Apart from the table at 0x8000 every byte is 0xFF. The table
is encoded here (ESP-IDF partition entries plus the MD5 entry). cardlab's own parser then reads
it back, and it must reproduce the manifest's layout exactly, with a valid MD5 and no layout
problems, or nothing is written. Prints a JSON summary of the layout and the LABEL slot.
"""

import hashlib
import json
import struct
import sys
from pathlib import Path

_ENTRY = struct.Struct("<2sBBII16sI")  # magic, type, subtype, offset, size, label, flags


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    cardlab_src, manifest_path, label, output = argv
    sys.path.insert(0, cardlab_src)
    from cardlab.manifest import load
    from cardlab.partitions import TABLE_MAX_LENGTH, TABLE_OFFSET, parse_partition_table

    layout = load(Path(manifest_path)).layout
    entries = b"".join(
        _ENTRY.pack(
            b"\xaa\x50", p.type, p.subtype, p.offset, p.size, p.label.encode("ascii"), p.flags
        )
        for p in layout.partitions
    )
    table = entries + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(entries).digest()
    if len(table) > TABLE_MAX_LENGTH:
        print("error: the layout does not fit a partition table", file=sys.stderr)
        return 1
    image = bytearray(b"\xff" * layout.flash_size)
    image[TABLE_OFFSET : TABLE_OFFSET + len(table)] = table

    parsed = parse_partition_table(
        bytes(image[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH]), flash_size=len(image)
    )

    def fields(p: object) -> tuple[object, ...]:
        return tuple(getattr(p, f) for f in ("label", "type", "subtype", "offset", "size", "flags"))

    if (
        parsed.md5_valid is not True
        or parsed.problems
        or [fields(p) for p in parsed.partitions] != [fields(p) for p in layout.partitions]
    ):
        print("error: cardlab does not read back the manifest layout", file=sys.stderr)
        return 1
    targets = [p for p in layout.partitions if p.label == label]
    if len(targets) != 1:
        print(f"error: the layout has {len(targets)} partitions labelled {label}", file=sys.stderr)
        return 1
    target = targets[0]
    Path(output).write_bytes(bytes(image))
    summary = {
        "version": 1,
        "layout": layout.name,
        "flash_size": layout.flash_size,
        "slot": {
            "label": target.label,
            "type": target.type_name,
            "subtype": target.subtype_name,
            "offset": target.offset,
            "size": target.size,
        },
        "table_sha256": hashlib.sha256(table).hexdigest(),
    }
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
