"""Move MeshCore node data from one SPIFFS partition to another without exposing it.

``extract`` writes a volume's files into a new private directory, the input for
Espressif's spiffsgen.py. ``verify_volume`` proves a repacked volume holds exactly the
source partition's files. Both handle real key material, so they refuse unsafe
destinations, damaged volumes and hostile file names before writing anything, and report
only counts, sizes and known file names.
"""

import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from cardlab import meshcore
from cardlab.partitions import (
    TABLE_MAX_LENGTH,
    TABLE_OFFSET,
    PartitionTable,
    PartitionTableError,
    parse_partition_table,
)
from cardlab.spiffs import SpiffsError, SpiffsVolume, read_spiffs

_SUBTYPE_SPIFFS = 0x82
CARDPUTER_FLASH_SIZE = 8 * 1024 * 1024  # ESP32-S3FN8: embedded 8 MB flash (JEDEC C8 4017)


class TransplantError(Exception):
    """The operation was refused. ``usage`` distinguishes bad requests from bad data."""

    def __init__(self, message: str, *, usage: bool = False) -> None:
        super().__init__(message)
        self.usage = usage


def table_of(blob: bytes) -> PartitionTable:
    """Parse a partition table from a raw table dump or from a full flash image, checking
    every partition against the Cardputer's real flash capacity."""
    start = TABLE_OFFSET if len(blob) > TABLE_OFFSET else 0
    return parse_partition_table(
        blob[start : start + TABLE_MAX_LENGTH], flash_size=CARDPUTER_FLASH_SIZE
    )


def _volume(image: bytes, label: str) -> SpiffsVolume:
    try:
        table = table_of(image)
    except PartitionTableError as error:
        raise TransplantError(f"cannot read the partition table: {error}", usage=True) from error
    if not table.valid:
        raise TransplantError(f"the image's partition table is invalid: {table.problems}")
    partition = table.by_label(label)  # None too when the label names several partitions
    if partition is None or partition.type != 0x01 or partition.subtype != _SUBTYPE_SPIFFS:
        count = len(table.labelled(label))
        raise TransplantError(
            f"no single SPIFFS partition labelled '{label}' ({count} partitions carry it)",
            usage=True,
        )
    try:
        return read_spiffs(image[partition.offset : partition.end])
    except SpiffsError as error:
        raise TransplantError(f"partition '{label}' is unreadable: {error}") from error


def _intact(volume: SpiffsVolume) -> bool:
    return volume.magic_valid and not volume.problems and not any(f.problems for f in volume.files)


def _git_work_tree(path: Path) -> Path | None:
    for parent in [path, *path.parents]:
        if (parent / ".git").exists():
            return parent
    return None


def _relative_path(name: str) -> PurePosixPath:
    """Map a SPIFFS name ("/identity/_main.id") to a path that cannot leave the output."""
    parts = name[1:].split("/") if name.startswith("/") else []
    if not parts or "\x00" in name or any(p in ("", ".", "..") for p in parts):
        raise TransplantError("the volume contains an unsafe file name; refusing to extract")
    return PurePosixPath(*parts)


def _summary(volume: SpiffsVolume) -> dict[str, Any]:
    known = [f for f in volume.files if f.name in meshcore.KNOWN_FILES]
    others = [f for f in volume.files if f.name not in meshcore.KNOWN_FILES]
    return {
        "files": len(volume.files),
        "bytes": sum(f.size for f in volume.files),
        "known": [{"name": f.name, "size": f.size} for f in known],
        "other_files": {"count": len(others), "bytes": sum(f.size for f in others)},
    }


def extract(image: bytes, label: str, output: Path) -> dict[str, Any]:
    output = output.absolute()
    if output.exists():
        raise TransplantError(f"{output} exists; refusing to write into it", usage=True)
    if not output.parent.is_dir():
        raise TransplantError(f"{output.parent} does not exist", usage=True)
    repo = _git_work_tree(output.parent.resolve())
    if repo is not None:
        raise TransplantError(
            f"{output} is inside the git work tree {repo}; secrets must stay outside it",
            usage=True,
        )

    volume = _volume(image, label)
    if not _intact(volume):
        raise TransplantError(f"partition '{label}' is damaged; refusing to extract it")
    targets = [(_relative_path(f.name), f.data) for f in volume.files]
    files = {relative for relative, _ in targets}
    if any(parent in files for relative in files for parent in relative.parents):
        raise TransplantError("file and directory names collide; refusing to extract")

    os.mkdir(output, 0o700)
    os.chmod(output, 0o700)  # mkdir's mode is filtered by the umask
    try:
        for relative, data in targets:
            path = output.joinpath(*relative.parts)
            for directory in reversed(path.relative_to(output).parents[:-1]):
                target = output / directory
                if not target.exists():
                    os.mkdir(target, 0o700)
                    os.chmod(target, 0o700)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(data)
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise
    return {"version": 1, "partition": label, **_summary(volume)}


def verify_volume(
    volume_blob: bytes, image: bytes, label: str, expected_size: int
) -> dict[str, Any]:
    """Prove a repacked volume holds exactly the files of the image's partition ``label``."""
    source = _volume(image, label)
    report: dict[str, Any] = {
        "version": 1,
        "size": f"{len(volume_blob):#x}",
        "size_ok": len(volume_blob) == expected_size,
        "source_intact": _intact(source),
    }
    try:
        volume = read_spiffs(volume_blob)
    except SpiffsError as error:
        report |= {"error": f"volume unreadable: {error}", "passed": False}
        return report

    a = {f.name: f.data for f in source.files}
    b = {f.name: f.data for f in volume.files}
    differing = [n for n in a.keys() & b.keys() if a[n] != b[n]]
    identity = meshcore.summarize(volume)["identity"]
    report |= {
        "magic_valid": volume.magic_valid,
        "consistent": _intact(volume),
        "files": {
            "source": len(a),
            "volume": len(b),
            "missing": len(a.keys() - b.keys()),
            "extra": len(b.keys() - a.keys()),
            "differing": len(differing),
        },
        "known_files": [
            {"name": n, "equal": a.get(n) == b.get(n)}
            for n in sorted((a.keys() | b.keys()) & meshcore.KNOWN_FILES)
        ],
        # Identity equality and magic validity are also implied by file equality and by
        # "consistent"; they stay explicit because they are what this check exists for.
        "identity": {
            "present": identity["present"],
            "keypair_consistent": identity.get("keypair_consistent") is True,
            "matches_source": meshcore.IDENTITY in a
            and a.get(meshcore.IDENTITY) == b.get(meshcore.IDENTITY),
        },
    }
    files = report["files"]
    report["passed"] = (
        report["size_ok"]
        and report["source_intact"]
        and report["magic_valid"]
        and report["consistent"]
        and files["missing"] == files["extra"] == files["differing"] == 0
        and report["identity"]["keypair_consistent"]
        and report["identity"]["matches_source"]
    )
    return report
