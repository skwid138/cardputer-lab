"""Read-only inspection and dry-run planning for the SD card's firmware library (#7).

The library is the only part of a card cardlab manages: ``/firmware/<id>/<version>/<asset>``
for entries in the firmware manifest. Everything else is preserved and never read:
- Launcher's files: ``/config.conf*``, ``/bkp/**``, ``/downloads/**``, ``/Launcher_error.log``;
- zbruceli MeshCore's files: ``/meshcore/**`` (wardrive logs, ``src/wardrive.cpp:23`` @ a06ed3a);
- filesystem and macOS metadata (``.Spotlight-V100``, ``.fseventsd``, ``.Trashes`` and so on;
  those directories are listed at the card's root but never entered);
- anything unknown, including other versions under ``/firmware`` (previous known-working ones).

Nothing here writes, deletes, mounts or formats anything: ``status`` reports, and ``plan`` says
what a sync would copy, skip or refuse. Only candidate library files are opened (to hash them);
other files are listed by type only, and their names are reported only inside ``/firmware``.
FAT is case-insensitive, so paths are matched case-insensitively.

The plan only ever adds entries selected for the card (sd = true, or named) that may go there:
the resident and guests in the daily-use library (class compatible or compatible-with-conditions).
It never proposes a held-out, incompatible or unassessed guest, and never proposes removing
anything: other firmware versions, unmanaged files, backups and application data are reported and
kept.
A plan that can be made is not a card fit for daily use: daily-use readiness is a separate
verdict, never more than "needs owner review", which the owner reviews before real migration.
"""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from cardlab.firmware import daily_use_library, display_path, rating, read_cached, target_problem
from cardlab.manifest import Firmware, Manifest

LIBRARY = "firmware"
_SYSTEM_DIRS = (
    ".spotlight-v100",
    ".fseventsd",
    ".trashes",
    ".temporaryitems",
    ".documentrevisions-v100",
    "system volume information",
)
_SYSTEM_FILES = (".metadata_never_index", ".ds_store")
_LAUNCHER_DIRS = ("bkp", "downloads")
_LAUNCHER_FILES = ("launcher_error.log",)
_MESHCORE_DIRS = ("meshcore",)


@dataclass(frozen=True)
class Item:
    path: str  # relative to the card's root, POSIX, as found
    kind: str  # file, dir, symlink or other
    size: int


def _walk(root: Path) -> list[Item]:
    """Every entry under root, without following symlinks.

    The top-level system metadata directories are listed but never entered: their contents are
    preserved and never read, and macOS refuses a card's .Spotlight-V100 (EPERM) to a process
    without Full Disk Access. Any other directory that can't be read stops the scan.
    """
    items: list[Item] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                relative = Path(entry.path).relative_to(root).as_posix()
                if entry.is_symlink():
                    items.append(Item(relative, "symlink", 0))
                elif entry.is_dir(follow_symlinks=False):
                    items.append(Item(relative, "dir", 0))
                    if directory != root or entry.name.casefold() not in _SYSTEM_DIRS:
                        pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    items.append(Item(relative, "file", entry.stat(follow_symlinks=False).st_size))
                else:
                    items.append(Item(relative, "other", 0))
    return sorted(items, key=lambda i: i.path)


def category(path: str) -> str:
    """system, appledouble, launcher, meshcore, library (under /firmware) or unmanaged."""
    parts = PurePosixPath(path.casefold()).parts
    top, name = parts[0], parts[-1]
    if top in _SYSTEM_DIRS or (len(parts) == 1 and top in _SYSTEM_FILES) or name == ".ds_store":
        return "system"
    if name.startswith("._"):
        return "appledouble"  # Launcher would list ._*.bin as installable firmware
    if top in _LAUNCHER_DIRS or (
        len(parts) == 1 and (top.startswith("config.conf") or top in _LAUNCHER_FILES)
    ):
        return "launcher"
    if top in _MESHCORE_DIRS:
        return "meshcore"
    return "library" if top == LIBRARY and len(parts) > 1 else "unmanaged"


def fat_key(path: str) -> str:
    """The name FAT gives ``path``: without case, and without trailing dots or spaces in any
    component (FatFs create_name drops them, ESP-IDF v4.4.7 ff.c)."""
    return "/".join(part.rstrip(". ") for part in path.split("/")).casefold()


@dataclass
class Inventory:
    root: Path
    items: list[Item]

    def __post_init__(self) -> None:
        self.by_key = {fat_key(i.path): i for i in self.items}
        keys = [fat_key(i.path) for i in self.items]
        # On a staging directory two names can differ only in case or trailing dots; on the
        # FAT card they would be one, so which one is meant is ambiguous.
        self.ambiguous = {k for k in keys if keys.count(k) > 1}

    def find(self, path: str) -> Item | None:
        return self.by_key.get(fat_key(path))

    def ambiguous_at(self, path: str) -> str | None:
        """The first of ``path``'s directories, or ``path`` itself, that names two entries.

        Two directories that differ only in case (or trailing dots) are one on the FAT card, so
        what lies below them is ambiguous too, even where the file names themselves are unique.
        """
        pure = PurePosixPath(path)
        for candidate in (*reversed(pure.parents[:-1]), pure):
            if fat_key(str(candidate)) in self.ambiguous:
                return str(candidate)
        return None


def _library_state(
    inventory: Inventory, firmware: Firmware
) -> tuple[str, Item | None, bytes | None]:
    """verified, modified, missing, not-a-file or ambiguous, for one entry's library path,
    with the file's bytes when verified."""
    item = inventory.find(firmware.sd_path)
    if inventory.ambiguous_at(firmware.sd_path) is not None:
        return "ambiguous", item, None
    if item is None:
        return "missing", None, None
    if item.kind != "file":
        return "not-a-file", item, None
    if item.size != firmware.source.size:
        return "modified", item, None
    blob = (inventory.root / item.path).read_bytes()  # the pinned size, checked above
    if hashlib.sha256(blob).hexdigest() != firmware.source.sha256:
        return "modified", item, None
    return "verified", item, blob


def _blocking_ancestor(inventory: Inventory, path: str) -> Item | None:
    """A file, symlink or other non-directory where a directory of ``path`` must be."""
    parents = PurePosixPath(path).parents
    for parent in reversed([p for p in parents if str(p) != "."]):
        item = inventory.find(str(parent))
        if item is not None and item.kind != "dir":
            return item
    return None


def _scan(root: Path, manifest: Manifest) -> tuple[Inventory, list[dict[str, Any]]]:
    inventory = Inventory(root, _walk(root))
    library: list[dict[str, Any]] = []
    for firmware in manifest.firmware:
        state, item, blob = _library_state(inventory, firmware)
        if item is None and not firmware.sd:
            continue  # catalogued only, not wanted on the card, and not there
        library.append(
            {
                "path": "/" + (item.path if item else firmware.sd_path),
                "id": firmware.id,
                "version": firmware.version,
                "selected": firmware.sd,
                "class": (firmware.assessment.compatibility_class if firmware.assessment else None),
                "daily_use_library": daily_use_library(manifest, firmware),
                "state": state,
                "case_differs": item is not None and item.path != firmware.sd_path,
                "_firmware": firmware,
                # The pinned bytes, but for which chip: only the verified file can say.
                "_chip": target_problem(blob) if blob is not None else None,
            }
        )
    return inventory, library


def _summary(
    inventory: Inventory, library: list[dict[str, Any]], manifest: Manifest
) -> dict[str, Any]:
    managed = {entry["path"].casefold() for entry in library if entry["state"] != "missing"}
    # /firmware/<id>/<version>/ for a manifest id at a version the manifest doesn't list.
    ids = {f.id.casefold() for f in manifest.firmware}
    versions = {(f.id.casefold(), f.version.casefold()) for f in manifest.firmware}
    counts = {"launcher": 0, "meshcore": 0, "system": 0, "appledouble": 0, "unmanaged": 0}
    unmanaged_library: list[str] = []
    other_versions: list[str] = []
    appledouble_library: list[str] = []
    binaries = 0
    for item in inventory.items:
        if item.kind == "dir":
            continue
        kind = category(item.path)
        if item.kind == "file" and _unassessed_binary(item.path, kind):
            binaries += 1
        in_library = item.path.casefold().startswith(LIBRARY + "/")
        if kind == "library":
            if "/" + item.path.casefold() not in managed:
                counts["unmanaged"] += 1
                unmanaged_library.append("/" + item.path)
                parts = PurePosixPath(item.path.casefold()).parts
                if len(parts) > 3 and parts[1] in ids and (parts[1], parts[2]) not in versions:
                    other_versions.append("/" + item.path)
            continue
        counts[kind] += 1
        if kind == "appledouble" and in_library:
            appledouble_library.append("/" + item.path)
    outside = [
        e["path"] for e in library if e["state"] != "missing" and e["daily_use_library"] is False
    ]
    return {
        "preserved": counts,
        "unmanaged_in_library": unmanaged_library,
        "other_versions_in_library": other_versions,
        "outside_daily_use_library": outside,
        "appledouble_in_library": appledouble_library,
        "bin_files_outside_library": binaries,
    }


def _unassessed_binary(path: str, kind: str) -> bool:
    """A .bin file outside /firmware that Launcher may offer: in an unknown place or /downloads.

    Launcher's /downloads holds firmware it fetched; its /bkp holds partition backups and
    MeshCore's /meshcore holds app data, not firmware. Counted only: names outside /firmware
    can be private.
    """
    lowered = path.casefold()
    if not lowered.endswith(".bin"):
        return False
    return kind == "unmanaged" or (kind == "launcher" and lowered.startswith("downloads/"))


READINESS_BASIS = (
    "a read-only reading of /firmware against the manifest, and a count of .bin files "
    "elsewhere; FAT32/MBR, Spotlight, other files and the firmware's behaviour on the device "
    "are not checked. not-ready names what stands against daily use; needs-owner-review means "
    "cardlab found nothing, and the owner reviews daily-use readiness before any real "
    "migration. Nothing is deleted: any removal is a separate, owner-approved step"
)


def _readiness(
    summary: dict[str, Any], unverified: list[str], wrong_chip: list[str]
) -> dict[str, Any]:
    """Whether the card's contents stand against daily use, apart from any copy plan.

    Never "ready": cardlab can only find reasons against, and the owner reviews the rest.
    """
    blockers = []
    if unverified:
        blockers.append("library files not verified: " + ", ".join(unverified))
    if outside := summary["outside_daily_use_library"]:
        blockers.append("held-out, incompatible or unassessed firmware: " + ", ".join(outside))
    if wrong_chip:
        blockers.append("built for another chip: " + ", ".join(wrong_chip))
    others = summary["other_versions_in_library"]
    if others:
        blockers.append("versions the manifest doesn't list (unassessed): " + ", ".join(others))
    unknown = [p for p in summary["unmanaged_in_library"] if p not in others]
    if unknown:
        blockers.append("unknown files under /firmware: " + ", ".join(unknown))
    if appledouble := summary["preserved"]["appledouble"]:
        blockers.append(f"{appledouble} AppleDouble (._*) file(s)")
    if binaries := summary["bin_files_outside_library"]:
        blockers.append(
            f"{binaries} .bin file(s) outside /firmware (counted, not named; unassessed, and "
            "Launcher may offer them)"
        )
    return {
        "state": "not-ready" if blockers else "needs-owner-review",
        "blockers": blockers,
        "basis": READINESS_BASIS,
    }


def _public(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if not k.startswith("_")}


def _notes(inventory: Inventory, summary: dict[str, Any]) -> list[str]:
    preserved = summary["preserved"]
    notes = [
        "read-only: nothing was written, deleted or formatted; FAT32/MBR and the card's "
        "Spotlight state are not checked from a directory",
    ]
    if inventory.find(".metadata_never_index") is None:
        notes.append("no /.metadata_never_index: Spotlight may index the card (guide Stage 0)")
    # Targeted manual cleanup only (owner decision B7): name the library's own files, and
    # never suggest a card-wide sweep that reaches Launcher's backups or application data.
    named = summary["appledouble_in_library"]
    elsewhere = preserved["appledouble"] - len(named)
    if named:
        notes.append(
            f"{len(named)} AppleDouble (._*) file(s) under /firmware (appledouble_in_library): "
            "with the owner's approval, remove exactly those by hand (Launcher would list "
            "._*.bin as installers); cardlab never deletes"
        )
    if elsewhere:
        what = f"{elsewhere} more" if named else f"{elsewhere} AppleDouble (._*) file(s)"
        notes.append(
            f"{what} outside /firmware, beside application data (counted, not named): review "
            "them with the owner before any change, and never clean up the whole card"
        )

    if summary["outside_daily_use_library"]:
        notes.append(
            "on the card but outside the daily-use library (held-out, incompatible or "
            "unassessed): "
            + ", ".join(summary["outside_daily_use_library"])
            + "; Launcher can install it from the card, so if it should not be offered beside "
            "the real identity, move exactly those files off by hand, with the owner's approval "
            "(cardlab never deletes)"
        )
    if summary["other_versions_in_library"]:
        notes.append(
            f"{len(summary['other_versions_in_library'])} file(s) of firmware versions the "
            "manifest doesn't list (unassessed, so outside the daily-use library) are kept: "
            "see other_versions_in_library"
        )
    return notes


def _check(name: str, passed: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "passed": passed, "detail": detail}


def status(root: Path, manifest: Manifest) -> dict[str, Any]:
    """Library files missing, modified or verified, and what else is on the card (by count)."""
    inventory, library = _scan(root, manifest)
    summary = _summary(inventory, library, manifest)
    bad = [e["path"] for e in library if e["state"] in ("modified", "not-a-file", "ambiguous")]
    missing = [e["path"] for e in library if e["state"] == "missing"]
    appledouble = summary["preserved"]["appledouble"]
    checks = [
        _check("library_files_verified", not bad, ", ".join(bad)),
        _check("library_complete", not missing, ", ".join(missing)),
        _check(
            "no_appledouble_files", not appledouble, f"{appledouble} found" if appledouble else ""
        ),
    ]
    unverified = [e["path"] for e in library if e["state"] != "verified"]
    wrong_chip = [e["path"] for e in library if e["_chip"]]
    return {
        "version": 1,
        "root": str(root),
        "library": [_public(e) for e in library],
        **summary,
        "daily_use_readiness": _readiness(summary, unverified, wrong_chip),
        "checks": checks,
        "notes": [
            *_notes(inventory, summary),
            "passed means only that the library files are verified and complete; whether the "
            "card's contents suit daily use is daily_use_readiness",
        ],
        "passed": all(c["passed"] for c in checks),
    }


def _refusal(manifest: Manifest, firmware: Firmware) -> str | None:
    """Why a firmware must not go onto the card, whatever is cached: None when it may."""
    role = manifest.role(firmware)
    if role == "launcher":
        return "Launcher is flashed over USB, never installed from the SD card"
    if role == "guest" and not manifest.in_daily_use_library(firmware):
        return (
            f"it is {rating(firmware)}, outside the daily-use library; only compatible or "
            "compatible-with-conditions guests go on the card"
        )
    if not firmware.sd:
        return "sd = false in the manifest; review it and set sd = true to plan it"
    return None


def _cache_refusal(cached: tuple[str, bytes | None, str], firmware: Firmware) -> str | None:
    """Why the cached artifact can't be copied: None when it is verified."""
    state, _, problem = cached
    if state == "verified":
        return None
    if state == "invalid":
        # Fetching again brings the same bytes: the pin itself needs review.
        return f"cached artifact invalid ({problem}); review its pin in the manifest"
    if problem:
        # A symlink, or something else where the cache needs a directory or file: fetch
        # refuses it too, so it needs a look by hand.
        return f"cached artifact {state} ({problem}); inspect the cache by hand"
    return f"cached artifact {state}; run cardlab fw fetch {firmware.key}"


def free_space(root: Path) -> tuple[int, int]:
    """Free bytes for an unprivileged writer, and the allocation block size."""
    stats = os.statvfs(root)
    return stats.f_bavail * stats.f_frsize, stats.f_frsize or 4096


def _rounded(size: int, block: int) -> int:
    return -(-size // block) * block


def plan(
    root: Path,
    manifest: Manifest,
    cache: Path,
    repo_root: Path,
    selected: list[Firmware] | None = None,
    space: Callable[[Path], tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """What a sync would do. A dry run only: copy, skip, conflict or blocked; never delete.

    Only the resident and daily-use guests can be copied; anything else is blocked, named or
    not, cached or not. Nothing already on the card is ever proposed for removal.
    """
    inventory, library = _scan(root, manifest)
    wanted = selected if selected is not None else [f for f in manifest.firmware if f.sd]
    by_key = {e["_firmware"].key: e for e in library}
    actions: list[dict[str, Any]] = []
    copy_bytes = 0
    new_dirs: set[str] = set()
    refused: list[str] = []
    conditions: list[dict[str, str]] = []
    for firmware in wanted:
        entry = by_key.get(firmware.key)
        state = entry["state"] if entry else "missing"
        path = "/" + firmware.sd_path
        action: dict[str, Any] = {
            "path": path,
            "id": firmware.id,
            "version": firmware.version,
            "class": firmware.assessment.compatibility_class if firmware.assessment else None,
            "daily_use_library": daily_use_library(manifest, firmware),
        }
        # Which chip the pinned bytes are for, from the verified copy on the card, or else the
        # verified cache: an app for another chip never goes into the daily-use library.
        cached = read_cached(cache, firmware)
        if entry is not None and entry["state"] == "verified":
            target = entry["_chip"]
        else:
            target = target_problem(cached[1]) if cached[1] is not None else None
        refusal = _refusal(manifest, firmware) or target
        if refusal is None and firmware.assessment is not None:
            # A guest on the card is only usable while its conditions hold.
            conditions.extend(
                {"firmware": firmware.key, "condition": c} for c in firmware.assessment.conditions
            )
        if refusal:
            # Named explicitly or not, these are refused before anything about the card is.
            action |= {"action": "blocked", "reason": refusal}
            refused.append(path)
        elif state == "verified":
            action |= {"action": "skip", "reason": "verified against the pinned SHA-256"}
        elif (twin := inventory.ambiguous_at(firmware.sd_path)) is not None:
            action |= {
                "action": "conflict",
                "reason": f"ambiguous: /{twin} differs only in case or trailing dots from "
                "another name, and FAT would make them one; never written into; resolve it by "
                "hand",
            }
        elif state in ("modified", "not-a-file"):
            action |= {
                "action": "conflict",
                "reason": f"{state}: never overwritten; inspect and resolve it by hand",
            }
        elif blocker := _blocking_ancestor(inventory, firmware.sd_path):
            action |= {
                "action": "conflict",
                "reason": f"/{blocker.path} is a {blocker.kind}, not a directory",
            }
        elif (unavailable := _cache_refusal(cached, firmware)) is not None:
            action |= {"action": "blocked", "reason": unavailable}
        else:
            source = cache / firmware.id / firmware.version / firmware.source.asset
            action |= {
                "action": "copy",
                "bytes": firmware.source.size,
                "source": display_path(source, repo_root),
                "how": "copy without extended attributes, then verify the SHA-256 on the card",
            }
            copy_bytes += firmware.source.size
            for parent in PurePosixPath(firmware.sd_path).parents:
                if str(parent) != "." and inventory.find(str(parent)) is None:
                    new_dirs.add(str(parent).casefold())
        actions.append(action)
    free, block = (space or free_space)(root)
    needed = sum(
        _rounded(a["bytes"], block) for a in actions if a["action"] == "copy"
    ) + block * len(new_dirs)
    summary = _summary(inventory, library, manifest)
    # Readiness of the card as the plan would leave it: its copies count as done.
    copied = {a["path"].casefold() for a in actions if a["action"] == "copy"}
    unverified = [
        e["path"]
        for e in library
        if e["state"] != "verified" and e["path"].casefold() not in copied
    ]
    wrong_chip = [e["path"] for e in library if e["_chip"]]
    conflicts = [a["path"] for a in actions if a["action"] == "conflict"]
    blocked = [a["path"] for a in actions if a["action"] == "blocked" and a["path"] not in refused]
    checks = [
        _check("no_conflicts", not conflicts, ", ".join(conflicts)),
        _check("selection_allowed", not refused, ", ".join(refused)),
        _check("artifacts_available", not blocked, ", ".join(blocked)),
        _check("fits_free_space", needed <= free, f"needs about {needed} bytes, {free} free"),
    ]
    return {
        "version": 1,
        "root": str(root),
        "dry_run": True,
        "actions": actions,
        "bytes_to_copy": copy_bytes,
        "bytes_needed_estimate": needed,
        "free_bytes": free,
        **summary,
        "daily_use_readiness": _readiness(summary, unverified, wrong_chip),
        "conditions": conditions,
        "checks": checks,
        "notes": [
            *_notes(inventory, summary),
            "the plan proposes no removals: other firmware versions, unmanaged files, backups "
            "and application data stay; any cleanup is a separate, owner-approved step",
            "passed means only that the additive copies can be made; whether the card's "
            "contents suit daily use is daily_use_readiness",
        ],
        "passed": all(c["passed"] for c in checks),
    }
