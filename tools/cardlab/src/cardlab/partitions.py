"""Parse an ESP-IDF partition table (the 0xC00-byte region at flash offset 0x8000).

Format: 32-byte entries (magic AA 50, type, subtype, offset, size, 16-byte label, flags),
optionally followed by an MD5 entry (EB EB, 14 x FF, then the MD5 of all prior entries),
then erased bytes (FF). Reference: ESP-IDF gen_esp32part.py and the partition-tables guide.

This is the one strict reading every cardlab gate uses (R62.4): ``PartitionTable.valid`` is
the verdict, and ``problems`` says why it is False. Its readers disagree about what follows
the MD5 entry. ESP-IDF v4.4.7's bootloader (flash_partitions.c, esp_partition_table_verify)
reads on to an end marker and accepts entries there, while the running app (partition.c,
load_partitions), M5Launcher 3.0.0 (partition_table_model.cpp,
launcherPartitionParseInternal) and the MD5 stop at the MD5 entry. gen_esp32part.py
(to_binary) and Launcher (launcherPartitionBuild) write only 0xFF after it, leaving room for
an end marker, so anything else there is a problem.
"""

import hashlib
import itertools
import struct
from dataclasses import dataclass, field

TABLE_OFFSET = 0x8000
TABLE_MAX_LENGTH = 0xC00
_ENTRY = struct.Struct("<2sBBII16sI")
_ENTRY_MAGIC = b"\xaa\x50"
_MD5_MAGIC = b"\xeb\xeb" + b"\xff" * 14
_APP_ALIGNMENT = 0x10000

_TYPE_NAMES = {0x00: "app", 0x01: "data"}
_APP_SUBTYPES = {0x00: "factory", 0x20: "test", **{0x10 + n: f"ota_{n}" for n in range(16)}}
_DATA_SUBTYPES = {
    0x00: "ota",
    0x01: "phy",
    0x02: "nvs",
    0x03: "coredump",
    0x04: "nvs_keys",
    0x05: "efuse",
    0x06: "undefined",
    0x80: "esphttpd",
    0x81: "fat",
    0x82: "spiffs",
    0x83: "littlefs",
}


def type_code(name: str) -> int | None:
    """The partition type for a name such as ``app`` or ``data``."""
    return next((code for code, n in _TYPE_NAMES.items() if n == name), None)


def subtype_code(type_: int, name: str) -> int | None:
    """The subtype for a name such as ``ota_0`` (apps) or ``spiffs`` (data)."""
    names = _APP_SUBTYPES if type_ == 0x00 else _DATA_SUBTYPES
    return next((code for code, n in names.items() if n == name), None)


class PartitionTableError(ValueError):
    """The bytes are not a readable partition table."""


@dataclass(frozen=True)
class Partition:
    type: int
    subtype: int
    offset: int
    size: int
    label: str
    flags: int

    @property
    def type_name(self) -> str:
        return _TYPE_NAMES.get(self.type, f"0x{self.type:02x}")

    @property
    def subtype_name(self) -> str:
        names = _APP_SUBTYPES if self.type == 0x00 else _DATA_SUBTYPES
        return names.get(self.subtype, f"0x{self.subtype:02x}")

    @property
    def end(self) -> int:
        return self.offset + self.size


@dataclass
class PartitionTable:
    partitions: list[Partition]
    md5_valid: bool | None
    problems: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        """The strict verdict: an MD5 entry that matches, and no problem at all."""
        return self.md5_valid is True and not self.problems

    def labelled(self, label: str) -> list[Partition]:
        """Every entry carrying ``label``, in table order.

        Launcher lets an OTA app share its label with another partition (``layout_problems``),
        so a label alone may name several. That table is valid, but such a label selects
        nothing: anything that picks a partition by label must find exactly one here.
        """
        return [p for p in self.partitions if p.label == label]

    def by_label(self, label: str) -> Partition | None:
        """The one partition labelled ``label``; None when no entry, or more than one, has it."""
        matches = self.labelled(label)
        return matches[0] if len(matches) == 1 else None

    def app_partitions(self) -> list[Partition]:
        return [p for p in self.partitions if p.type == 0x00]

    def ota_app_partitions(self) -> list[Partition]:
        """OTA app slots in subtype order (ota_0, ota_1, ...), as the bootloader indexes them."""
        slots = [p for p in self.partitions if p.type == 0x00 and 0x10 <= p.subtype <= 0x1F]
        return sorted(slots, key=lambda p: p.subtype)


def parse_partition_table(blob: bytes, *, flash_size: int | None = None) -> PartitionTable:
    """Parse a partition table and report structural problems without raising for them."""
    data = blob[:TABLE_MAX_LENGTH]
    if len(data) < TABLE_MAX_LENGTH:
        raise PartitionTableError(
            f"partition table region is truncated ({len(data)} of {TABLE_MAX_LENGTH} bytes)"
        )
    if data[:2] not in (_ENTRY_MAGIC, _MD5_MAGIC[:2]):
        if data.count(0xFF) == len(data):
            raise PartitionTableError("the partition table region is erased (all 0xFF)")
        raise PartitionTableError(
            "no partition table at this offset; the flash may be encrypted or this is not "
            "an ESP32 flash image"
        )

    partitions: list[Partition] = []
    problems: list[str] = []
    md5_valid: bool | None = None
    position = 0
    while position + _ENTRY.size <= len(data):
        chunk = data[position : position + _ENTRY.size]
        if chunk[:2] == _ENTRY_MAGIC:
            _, type_, subtype, offset, size, label, flags = _ENTRY.unpack(chunk)
            name = label.split(b"\x00", 1)[0].decode("ascii", errors="replace")
            partitions.append(Partition(type_, subtype, offset, size, name, flags))
        elif chunk[:16] == _MD5_MAGIC:
            md5_valid = chunk[16:] == hashlib.md5(data[:position]).digest()
            if not md5_valid:
                problems.append("partition table MD5 does not match its entries")
            problems.extend(_after_md5_problems(data, position + _ENTRY.size))
            break
        elif chunk == b"\xff" * _ENTRY.size:
            break
        else:
            problems.append(f"unexpected bytes at table offset 0x{position:x}")
            break
        position += _ENTRY.size

    if md5_valid is None:
        problems.append("no MD5 entry; the table cannot be checked for corruption")
    problems.extend(layout_problems(partitions, flash_size))
    return PartitionTable(partitions, md5_valid, problems)


def flash_table(image: bytes) -> PartitionTable:
    """The partition table of a full flash image, its partitions bounded by the image's size.

    Raises PartitionTableError when no table can be read; judge the rest by ``valid``.
    """
    return parse_partition_table(
        image[TABLE_OFFSET : TABLE_OFFSET + TABLE_MAX_LENGTH], flash_size=len(image)
    )


def _after_md5_problems(data: bytes, start: int) -> list[str]:
    """Everything after the MD5 entry must be erased, with room for an end marker.

    ESP-IDF v4.4.7's bootloader would read an entry there that the MD5, the running app and
    Launcher never see, refuses a second MD5 entry or a zero magic, and refuses a table with
    no end marker in its 0xC00 bytes. gen_esp32part.py and Launcher write none of these.
    """
    rest = data[start:]
    if not rest:
        return [
            "no end-of-table marker after the MD5 entry; ESP-IDF's bootloader rejects the table"
        ]
    erased = len(rest) - len(rest.lstrip(b"\xff"))
    if erased == len(rest):
        return []
    return [
        f"bytes after the MD5 entry are not erased (first at table offset 0x{start + erased:x}); "
        "ESP-IDF's bootloader reads on past the MD5 entry, the MD5 and the running app don't"
    ]


_SECTOR = 0x1000
_FIRST_PARTITION_OFFSET = TABLE_OFFSET + 0x1000  # bootloader + table occupy 0x0-0x8FFF


def _is_ota_app(p: Partition) -> bool:
    return p.type == 0x00 and 0x10 <= p.subtype <= 0x1F


def layout_problems(partitions: list[Partition], flash_size: int | None) -> list[str]:
    """Structural rules, mirroring M5Launcher 3.0.0's launcherPartitionValidate
    (src/partition_table_model.cpp:274-340 @ 4b06de6), so cardlab rejects what Launcher would.
    """
    problems = []
    for p in partitions:
        name = p.label or f"entry at 0x{p.offset:x}"
        if not p.label:
            problems.append(f"partition at 0x{p.offset:x} has an empty label")
        if p.size == 0:
            problems.append(f"partition '{name}' has zero size")
        if p.offset % _SECTOR or p.size % _SECTOR:
            problems.append(f"partition '{name}' offset or size is not 4 KiB aligned")
        if p.offset < _FIRST_PARTITION_OFFSET:
            problems.append(f"partition '{name}' overlaps the bootloader or partition table area")
        if p.type == 0x00 and p.offset % _APP_ALIGNMENT:
            problems.append(f"app partition '{name}' is not 64 KiB aligned")
        if flash_size is not None and p.end > flash_size:
            problems.append(f"partition '{name}' extends beyond the end of flash")
    ordered = sorted(partitions, key=lambda p: p.offset)
    for previous, current in itertools.pairwise(ordered):
        if current.offset < previous.end:
            problems.append(f"partition '{current.label}' overlaps '{previous.label}'")
    for i, a in enumerate(partitions):
        for b in partitions[i + 1 :]:
            if a.label and a.label == b.label and not (_is_ota_app(a) or _is_ota_app(b)):
                problems.append(f"duplicate partition label '{a.label}'")
    return problems
