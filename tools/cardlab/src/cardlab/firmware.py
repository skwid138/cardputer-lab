"""Firmware library commands: list, inspect, check and fetch (#6).

Three kinds of state are kept apart:
- **declarations** in Git (``manifests/firmware.toml``, read by :mod:`cardlab.manifest`);
- **reproducible artifacts** in an ignored cache (``.cache/firmware/<id>/<version>/<asset>``),
  only ever accepted when their size and SHA-256 match the manifest and they are sound images,
  never read or written through a symlink below the cache, and never overwritten;
- **mutable device and application state**, which nothing here reads or writes.

``check`` is an assessment from the declarations plus emulation of Launcher 3.0.0's install code.
It is never a hardware observation; hardware validation records are reported next to it, with
their scope and date, and are never inferred.

Admission to the daily-use library comes only from a guest's compatibility class in the manifest
(compatible or compatible-with-conditions, at the pinned asset). ``fetch`` downloads whatever it
is explicitly asked for, held-out, incompatible and unassessed firmware included (for research in a
disposable test configuration), and says so: a download never admits anything.
"""

import contextlib
import errno
import hashlib
import http.client
import os
import secrets
import stat
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlsplit

from cardlab import launcher
from cardlab.app_image import AppImageError, parse_esp_image
from cardlab.image import ESP32S3_CHIP_ID
from cardlab.manifest import LOOPBACK_HOSTS, Firmware, Manifest, Mount
from cardlab.partitions import TABLE_OFFSET, Partition, PartitionTableError, parse_partition_table

EXIT_OK, EXIT_FAILED, EXIT_UPSTREAM = 0, 1, 5
CHIPS = {0: "esp32", 2: "esp32s2", 5: "esp32c3", 9: "esp32s3", 12: "esp32c2", 13: "esp32c6"}
BASIS = (
    "the manifest's compatibility classes (desk research unless hardware-validated, and then "
    "only within each record's scope) and an emulation of Launcher 3.0.0's install code; not a "
    "hardware observation (see hardware_validation for what was observed on the device)"
)
ADMISSION = (
    "downloading verifies an artifact but never admits it to the daily-use library: only a "
    "compatible or compatible-with-conditions class in the manifest, at the pinned asset, does"
)
_CHUNK = 1 << 16


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""


def _checks(checks: list[Check]) -> list[dict[str, Any]]:
    return [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks]


def _hex(value: int) -> str:
    return f"0x{value:x}"


def _size(value: int | str) -> str:
    return value if isinstance(value, str) else _hex(value)


def _describe(p: Partition) -> dict[str, Any]:
    return {
        "label": p.label,
        "type": p.type_name,
        "subtype": p.subtype_name,
        "offset": _hex(p.offset),
        "size": _hex(p.size),
    }


def display_path(path: Path, root: Path) -> str:
    """A path relative to the repository when it is inside it, so reports carry no home paths."""
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


# --- cache ----------


def cache_path(cache: Path, firmware: Firmware) -> Path:
    return cache / firmware.id / firmware.version / firmware.source.asset


def embedded_table(blob: bytes) -> tuple[dict[str, Any], Check]:
    """A merged image's partition table as reported, and whether it is structurally valid.

    The verdict is the strict reading every cardlab gate shares (``PartitionTable.valid``: an
    MD5 entry that matches, and no problem from the parser, whose layout rules mirror
    Launcher's own validation). It
    says whether the input is sound, apart from what Launcher would attempt to install from it.
    """
    try:
        table = parse_partition_table(blob[TABLE_OFFSET:])
    except PartitionTableError as error:
        return {"error": str(error)}, Check("partition_table_valid", False, str(error))
    valid = table.valid
    report = {
        "valid": valid,
        "md5_valid": table.md5_valid,
        "problems": table.problems,
        "partitions": [_describe(p) for p in table.partitions],
    }
    return report, Check("partition_table_valid", valid, "; ".join(table.problems))


def integrity_problems(blob: bytes) -> list[str]:
    """Why a firmware file is not a sound image, whatever its digest: empty when it is.

    A pinned digest proves only that the bytes are the ones pinned, and a release can be
    broken. A merged image's embedded partition table must be structurally valid, and the app
    Launcher would install (the whole file when it is app-only) must pass its checksum, and
    its appended SHA-256 when the image has one.
    """
    problems = []
    if launcher.is_merged(blob):
        _, table = embedded_table(blob)
        if not table.passed:
            problems.append(f"embedded partition table is not valid: {table.detail}")
    try:
        plan = launcher.install_plan(blob)
    except launcher.LauncherError as error:
        return [*problems, f"no app image to check: {error}"]
    return [*problems, *app_problems(blob, plan)]


def app_problems(blob: bytes, plan: launcher.InstallPlan) -> list[str]:
    """Why the app Launcher would install is not sound: empty when it is.

    Its checksum, its appended SHA-256 when it has one, and its extent: the whole parsed app
    must lie inside its declared partition and inside the bytes Launcher installs. Parsing
    from the app's offset could otherwise read on into the next partition. Padding and data
    payloads after the app are not part of it, so they don't count.
    """
    try:
        image = parse_esp_image(blob[plan.app_offset :])
    except AppImageError as error:
        return [f"app image at {_hex(plan.app_offset)}: {error}"]
    problems = []
    if not image.checksum_valid:
        problems.append("app checksum is invalid")
    if image.sha256_valid is False:
        problems.append("app's appended SHA-256 is invalid")
    size = _hex(image.length)
    partition = plan.app_partition_size
    if partition is not None and image.length > partition:
        problems.append(f"the app ({size} bytes) runs past its {_hex(partition)}-byte partition")
    if image.length > plan.app_size:
        problems.append(
            f"the app ({size} bytes) runs past the {_hex(plan.app_size)} bytes Launcher would "
            "install"
        )
    return problems


def target_problem(blob: bytes) -> str | None:
    """Why the app is not for the Cardputer's ESP32-S3, the way image verify's
    boot_app_chip_esp32s3 judges a boot app: None when it is, or when there is no app to read.
    """
    try:
        offset = launcher.install_plan(blob).app_offset
        chip = parse_esp_image(blob[offset:]).chip_id
    except (launcher.LauncherError, AppImageError):
        return None  # not a sound image at all: integrity_problems says why
    if chip == ESP32S3_CHIP_ID:
        return None
    name = CHIPS.get(chip, "an unknown chip")
    return (
        f"its app is built for {name} (chip id {chip}), not the Cardputer's ESP32-S3 "
        f"(chip id {ESP32S3_CHIP_ID})"
    )


def _accept(firmware: Firmware, blob: bytes) -> tuple[str, str]:
    """verified, mismatch (not the pinned bytes) or invalid (pinned bytes, not a sound image)."""
    pinned = (firmware.source.size, firmware.source.sha256)
    if (len(blob), hashlib.sha256(blob).hexdigest()) != pinned:
        return "mismatch", ""
    problems = integrity_problems(blob)
    return ("invalid", "; ".join(problems)) if problems else ("verified", "")


class CacheLayoutError(Exception):
    """Something other than a real directory stands where the cache needs one."""


# O_NOFOLLOW refuses a symlink: ELOOP, or ENOTDIR with O_DIRECTORY on macOS.
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NOT_FOLLOWED = (errno.ELOOP, errno.ENOTDIR)


def _subdirectory(parent: int, part: str, name: str) -> int | None:
    """A descriptor for ``part`` inside ``parent``, never through a symlink; None if missing."""
    try:
        return os.open(part, _DIRECTORY, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno not in _NOT_FOLLOWED:
            raise
        try:
            link = stat.S_ISLNK(os.stat(part, dir_fd=parent, follow_symlinks=False).st_mode)
        except OSError:
            link = False
        kind = "a symlink, not a directory" if link else "not a directory"
        raise CacheLayoutError(f"{name} in the cache is {kind}") from error


@contextlib.contextmanager
def _artifact_directory(cache: Path, firmware: Firmware, *, create: bool) -> Iterator[int | None]:
    """A descriptor for ``<cache>/<id>/<version>``, never reached through a symlink below it.

    The cache root may itself be a symlink: pointing the cache at another disk is a deliberate
    choice of location. Each directory below it must be a real one, or CacheLayoutError is
    raised and nothing is read or written through it. Each level is opened relative to the one
    before, so a component swapped after the check can't redirect anything either. Yields None
    when a level is missing and ``create`` is false.
    """
    if create:
        cache.mkdir(parents=True, exist_ok=True)
    try:
        current = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        yield None
        return
    except NotADirectoryError as error:
        raise CacheLayoutError("the cache is not a directory") from error
    opened = [current]
    try:
        walked: list[str] = []
        for part in (firmware.id, firmware.version):
            walked.append(part)
            name = "/".join(walked)
            child = _subdirectory(current, part, name)
            if child is None and create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o777, dir_fd=current)
                child = _subdirectory(current, part, name)
            if child is None:
                yield None
                return
            opened.append(child)
            current = child
        yield current
    finally:
        for descriptor in opened:
            os.close(descriptor)


def read_cached(cache: Path, firmware: Firmware) -> tuple[str, bytes | None, str]:
    """(state, the verified bytes or None, detail) for one entry's cached artifact.

    The state is missing, verified, mismatch (anything present that is not exactly the pinned
    file, including one reached through a symlink) or invalid (the pinned bytes, but not a
    sound image). Bytes come back only when verified, so callers use exactly the bytes that
    were checked.
    """
    asset = firmware.source.asset
    try:
        with _artifact_directory(cache, firmware, create=False) as directory:
            if directory is None:
                return "missing", None, ""
            try:
                # O_NONBLOCK: a FIFO in the cache must not hang the open.
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                descriptor = os.open(asset, flags, dir_fd=directory)
            except FileNotFoundError:
                return "missing", None, ""
            except OSError as error:
                if error.errno == errno.ELOOP:
                    return "mismatch", None, "the cached file is a symlink"
                # A socket or device, say: anything that won't open as a file is not the file.
                return "mismatch", None, f"the cached file can't be read ({error.strerror})"
            # Checked on the descriptor, before any file object: Python refuses a directory.
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                return "mismatch", None, "the cached file is not a regular file"
            with os.fdopen(descriptor, "rb") as handle:
                blob = handle.read(firmware.source.size + 1)  # one byte more shows a longer file
    except CacheLayoutError as error:
        return "mismatch", None, f"{error}; nothing is read through it"
    state, detail = _accept(firmware, blob)
    return state, (blob if state == "verified" else None), detail


def cache_state(cache: Path, firmware: Firmware) -> str:
    """missing, verified, mismatch or invalid: see :func:`read_cached`."""
    return read_cached(cache, firmware)[0]


# --- list ----------


def _assessment(firmware: Firmware) -> dict[str, Any] | None:
    a = firmware.assessment
    if a is None:
        return None
    return {
        "class": a.compatibility_class,
        "conditions": list(a.conditions),
        "validation": a.validation,
        "date": a.date,
        "summary": a.summary,
        "sources": list(a.sources),
    }


def daily_use_library(manifest: Manifest, firmware: Firmware) -> bool | None:
    """True or false for a guest; None for the launcher and the resident (not guests)."""
    if manifest.role(firmware) != "guest":
        return None
    return manifest.in_daily_use_library(firmware)


def rating(firmware: Firmware) -> str:
    """The class with its validation level, as the glossary says a class is always stated."""
    a = firmware.assessment
    if a is None or a.compatibility_class is None:
        return "unrated"
    return f"{a.compatibility_class} ({a.validation})"


def _not_admitted_note(firmware: Firmware) -> str:
    return (
        f"{firmware.key} is {rating(firmware)}: not in the daily-use library; explore it only "
        "in a disposable test configuration"
    )


def _hardware(firmware: Firmware) -> list[dict[str, Any]]:
    return [
        {
            "date": h.date,
            "layout": h.layout,
            "result": h.result,
            "scope": list(h.scope),
            "not_validated": list(h.not_validated),
            "open_issues": list(h.open_issues),
            "evidence": h.evidence,
        }
        for h in firmware.hardware
    ]


def list_firmware(manifest: Manifest, cache: Path, root: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    invalid: list[str] = []
    for f in manifest.firmware:
        state, _, detail = read_cached(cache, f)
        if state == "invalid":
            invalid.append(f"{f.key} ({detail})")
        entries.append(
            {
                "id": f.id,
                "name": f.name,
                "version": f.version,
                "role": manifest.role(f),
                "license": f.license,
                "chip": f.chip,
                "board": f.board,
                "format": f.format,
                "source": {
                    "repo": f.source.repo,
                    "tag": f.source.tag,
                    "commit": f.source.commit,
                    "asset": f.source.asset,
                    "url": f.source.url,
                    "size": f.source.size,
                    "sha256": f.source.sha256,
                    "upstream_digest": f.source.upstream_digest,
                },
                "sd": f.sd,
                "sd_path": "/" + f.sd_path if f.sd else None,
                "cache": {"path": display_path(cache_path(cache, f), root), "state": state},
                "assessment": _assessment(f),
                "daily_use_library": daily_use_library(manifest, f),
                "hardware_validation": _hardware(f),
            }
        )
    mismatched = [
        e["id"] + "@" + e["version"] for e in entries if e["cache"]["state"] == "mismatch"
    ]
    checks = [
        Check("cache_has_no_mismatched_artifacts", not mismatched, ", ".join(mismatched)),
        # The pinned bytes, but not a sound image: the pin itself needs review.
        Check("cache_has_no_invalid_artifacts", not invalid, ", ".join(invalid)),
    ]
    return {
        "version": 1,
        "manifest": display_path(manifest.path, root),
        "layout": manifest.layout.name,
        "firmware": entries,
        "checks": _checks(checks),
        "passed": all(c.passed for c in checks),
    }


# --- inspect ----------


def _app_summary(blob: bytes, offset: int) -> dict[str, Any]:
    try:
        image = parse_esp_image(blob[offset:])
    except AppImageError as error:
        return {"offset": _hex(offset), "error": str(error)}
    summary: dict[str, Any] = {
        "offset": _hex(offset),
        "chip": CHIPS.get(image.chip_id, f"unknown ({image.chip_id})"),
        "checksum_valid": image.checksum_valid,
        "sha256_valid": image.sha256_valid,
    }
    if image.description is not None:
        # Arduino builds carry the prebuilt libraries' version and project name, not the
        # firmware's; only idf_version is meaningful for them.
        summary |= {
            "project": image.description.project_name,
            "version": image.description.version,
            "idf_version": image.description.idf_version,
        }
    return summary


def _plan_summary(plan: launcher.InstallPlan) -> dict[str, Any]:
    return {
        "app_offset": _hex(plan.app_offset),
        "app_size": _hex(plan.app_size),
        "app_slot": _hex(plan.app_slot),
        "apps_not_installed": list(plan.apps_not_installed),
        "data": [
            {
                "label": d.label,
                "subtype": d.subtype_name,
                "size": _size(d.size),
                "payload_copied": d.payload,
            }
            for d in plan.data
        ],
    }


def inspect_blob(blob: bytes, name: str, manifest: Manifest | None) -> dict[str, Any]:
    """Binary facts about a firmware file, and what Launcher 3.0.0 would install from it."""
    digest = hashlib.sha256(blob).hexdigest()
    report: dict[str, Any] = {"file": name, "bytes": len(blob), "sha256": digest}
    known = manifest.by_sha256(digest) if manifest is not None else None
    report["manifest"] = {"id": known.id, "version": known.version} if known else None
    merged = launcher.is_merged(blob)
    kind = "merged" if merged else ("app-only" if blob[:1] == b"\xe9" else "unknown")
    report["format"] = kind
    report["partition_table"] = None
    checks = [Check("recognised", kind != "unknown", "" if kind != "unknown" else "no ESP image")]
    if merged:
        # Whether the input is sound; launcher_install below is what Launcher would attempt.
        report["partition_table"], table_check = embedded_table(blob)
        checks.append(table_check)
    plan: launcher.InstallPlan | None = None
    if kind != "unknown":
        try:
            plan = launcher.install_plan(blob)
            report["launcher_install"] = _plan_summary(plan)
        except launcher.LauncherError as error:
            report["launcher_install"] = {"error": str(error)}
        checks.append(Check("launcher_installable", plan is not None))
        app = _app_summary(blob, plan.app_offset if plan else 0)
        report["app"] = app
        if plan is not None:
            # Sound, and wholly inside its partition and the bytes Launcher installs.
            problems = app_problems(blob, plan)
            checks.append(Check("app_image_valid", not problems, "; ".join(problems)))
        else:
            valid = (
                "error" not in app and app["checksum_valid"] and app["sha256_valid"] is not False
            )
            checks.append(Check("app_image_valid", bool(valid), app.get("error", "")))
        checks.append(Check("chip_esp32s3", app.get("chip") == "esp32s3", str(app.get("chip"))))
    report["checks"] = _checks(checks)
    report["passed"] = all(c.passed for c in checks)
    return report


def inspect_files(files: list[tuple[str, bytes]], manifest: Manifest | None) -> dict[str, Any]:
    reports = [inspect_blob(blob, name, manifest) for name, blob in files]
    return {"version": 1, "files": reports, "passed": all(r["passed"] for r in reports)}


# --- check ----------


def _resolve(layout: Iterable[Partition], mount: Mount) -> Partition | None:
    """The partition a mount opens: by label, or the first of its subtype in table order.

    Launcher keeps its table sorted by offset, so table order is offset order. A label lookup
    matches any data partition with that label: more matches can only flag more collisions.
    """
    ordered = sorted(layout, key=lambda p: p.offset)
    if mount.locate == "label":
        return next((p for p in ordered if p.type == 0x01 and p.label == mount.label), None)
    assert mount.subtype is not None
    code = launcher.subtype_of(mount.subtype)
    return next((p for p in ordered if p.type == 0x01 and p.subtype == code), None)


def _hardware_notes(
    firmware: Firmware, records: list[Any], layout: str, *, what_if: bool
) -> list[str]:
    """What the hardware records in the assessed layout say, worded by their results."""
    if what_if:
        return [f"{firmware.key}: no hardware validation in this what-if layout"]
    results = {h.result for h in records}
    notes = []
    if "passed" in results:
        notes.append(
            f"{firmware.key}: hardware-validated in layout {layout} only within the recorded "
            "scope (hardware_validation[].scope); everything else is unvalidated"
        )
    for result in ("partial", "failed"):
        if result in results:
            notes.append(
                f"{firmware.key}: a {result} hardware record in layout {layout}; see "
                "hardware_validation"
            )
    if not results:
        notes.append(f"{firmware.key}: no hardware validation in layout {layout}")
    return notes


def _artifact_checks(
    firmware: Firmware, cache: Path, checks: list[Check], notes: list[str], *, require: bool
) -> str:
    """Cross-check the declared install requirements against the cached release binary."""
    state, blob, problem = read_cached(cache, firmware)
    key = firmware.key
    if state == "missing" and require:
        checks.append(Check(f"{key}_artifact_verified", False, "not cached"))
        return state
    if state == "missing":
        notes.append(
            f"{key}: artifact not cached, so its declared install requirements were not "
            "cross-checked against the binary (run cardlab fw fetch)"
        )
        return state
    detail = f"{state}: {problem}" if problem else state
    checks.append(Check(f"{key}_artifact_verified", state == "verified", detail))
    if blob is None or firmware.install is None:
        return state
    differences = []
    try:
        plan = launcher.install_plan(blob)
    except launcher.LauncherError as error:
        checks.append(Check(f"{key}_install_matches_artifact", False, str(error)))
        return state
    if plan.format != firmware.format:
        differences.append(f"format {plan.format}")
    chip = _app_summary(blob, plan.app_offset).get("chip")
    if chip != firmware.chip:
        differences.append(f"chip {chip}")
    if plan.app_slot != firmware.install.app_slot:
        differences.append(f"app_slot {_hex(plan.app_slot)}")
    derived = [(d.label, d.subtype, d.size) for d in plan.data]
    declared = [(d.label, d.subtype, d.size) for d in firmware.install.data]
    if derived != declared:
        differences.append(
            "data "
            + (
                ", ".join(
                    f"{label} {launcher.subtype_name(s)} {_size(z)}" for label, s, z in derived
                )
                or "none"
            )
        )
    detail = "binary has " + "; ".join(differences) if differences else ""
    checks.append(Check(f"{key}_install_matches_artifact", not differences, detail))
    return state


def _payload(firmware: Firmware, label: str, cache: Path) -> bool | None:
    """Whether Launcher would copy the image's payload into ``label``; None if not verified."""
    _, blob, _ = read_cached(cache, firmware)
    if blob is None:
        return None
    try:
        plan = launcher.install_plan(blob)
    except launcher.LauncherError:
        return None
    return any(d.payload for d in plan.data if d.label == label)


def _collisions(mounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Partitions mounted by more than one firmware: a storage collision."""
    by_partition: dict[str, list[dict[str, Any]]] = {}
    for mount in mounts:
        if mount["partition"] is not None:
            by_partition.setdefault(mount["partition"], []).append(mount)
    collisions = []
    for label, users in by_partition.items():
        firmware = sorted({u["firmware"] for u in users})
        if len(firmware) < 2:
            continue
        filesystems = {u["filesystem"] for u in users}
        formats = len(filesystems) > 1 and any(u["format_on_fail"] != "never" for u in users)
        collisions.append(
            {
                "partition": label,
                "firmware": firmware,
                "filesystems": sorted(filesystems),
                # Different filesystems plus format-on-fail: one firmware formats the other's data.
                "effect": "formats" if formats else "shares",
            }
        )
    return collisions


def check(
    manifest: Manifest,
    guests: list[Firmware],
    cache: Path,
    *,
    resident_label: str | None = None,
    require_artifacts: bool = False,
) -> dict[str, Any]:
    """Assess installing ``guests`` (in order) beside the manifest's resident layout."""
    layout_decl = manifest.layout
    resident_data = resident_label or layout_decl.resident_data
    # A what-if layout is hypothetical: no hardware record can have been made in it.
    what_if = resident_data != layout_decl.resident_data
    layout = [
        Partition(p.type, p.subtype, p.offset, p.size, resident_data, p.flags)
        if p.label == layout_decl.resident_data
        else p
        for p in layout_decl.partitions
    ]
    original = set(layout)
    checks: list[Check] = []
    notes: list[str] = []
    resident = manifest.select(layout_decl.resident)
    placed: list[Firmware] = []
    firmware_reports = []
    for guest in guests:
        assert guest.install is not None
        free = launcher.free_bytes(layout, layout_decl.flash_size)
        placement = launcher.place(
            layout,
            guest.install.app_slot,
            guest.install.data,
            app_label=guest.id[:15],
            flash_size=layout_decl.flash_size,
        )
        detail = (
            f"order {placement.order}"
            if placement
            else f"Launcher would show its layout menu ({_hex(free)} free)"
        )
        checks.append(Check(f"{guest.key}_fits", placement is not None, detail))
        if placement is not None:
            layout = list(placement.layout)
            placed.append(guest)
        if any(d.label == "spiffs" for d in guest.install.data):
            notes.append(
                f"{guest.key}: Launcher reuses an existing spiffs without erasing it, so after an "
                "earlier guest's deletion this guest inherits that guest's files"
            )
    ordered = sorted(layout, key=lambda p: p.offset)

    mounts = []
    for firmware in (resident, *placed):
        for mount in firmware.mounts:
            target = _resolve(ordered, mount)
            mounts.append(
                {
                    "firmware": firmware.key,
                    "partition": target.label if target else None,
                    "filesystem": mount.filesystem,
                    "locate": mount.locate,
                    "format_on_fail": mount.format_on_fail,
                }
            )
    notes.extend(
        f"{m['firmware']}: a {m['filesystem']} mount finds no partition"
        for m in mounts
        if m["partition"] is None
    )
    # Some resident mount must reach its data partition (an extra mount, say for assets, may
    # legitimately point elsewhere); anyone else reaching that partition is a collision below.
    resident_targets = [m["partition"] for m in mounts if m["firmware"] == resident.key]
    own = any(t == resident_data for t in resident_targets)
    detail = "" if own else f"it would mount {', '.join(str(t) for t in resident_targets)}"
    checks.append(Check("resident_mounts_its_own_data", own, detail))
    collisions = _collisions(mounts)
    detail = "; ".join(
        f"{c['partition']}: {' and '.join(c['firmware'])} ({c['effect']})" for c in collisions
    )
    checks.append(Check("no_storage_collision", not collisions, detail))
    # Launcher adopts an existing partition with a declared label, without erasing it, and may
    # copy the image's payload into it: an install that declares the resident's data label takes
    # that partition over whatever the guest later mounts.
    adoptions = [
        {"firmware": g.key, "partition": d.label, "payload_copied": _payload(g, d.label, cache)}
        for g in placed
        if g.install is not None
        for d in g.install.data
        if d.label == resident_data
    ]
    detail = ", ".join(f"{a['firmware']} declares {a['partition']}" for a in adoptions)
    checks.append(Check("no_guest_install_adopts_resident_data", not adoptions, detail))

    if len(guests) > 1:
        # Catalog, "The assessed layout": a class doesn't carry over to two guests at once.
        checks.append(
            Check(
                "one_guest_at_a_time",
                False,
                "each class was rated with that guest as the only one; this combination of "
                f"{len(guests)} guests is unassessed",
            )
        )
    conditions: list[dict[str, str]] = []
    for firmware in (resident, *guests):
        role = manifest.role(firmware)
        artifact = None
        if role == "guest":
            # Admission is the class alone; fit, collisions and artifacts are separate checks.
            admitted = manifest.in_daily_use_library(firmware)
            checks.append(Check(f"{firmware.key}_in_daily_use_library", admitted, rating(firmware)))
            if not admitted:
                notes.append(_not_admitted_note(firmware))
            elif firmware.assessment is not None:
                conditions.extend(
                    {"firmware": firmware.key, "condition": c}
                    for c in firmware.assessment.conditions
                )
            artifact = _artifact_checks(firmware, cache, checks, notes, require=require_artifacts)
        here = [h for h in firmware.hardware if h.layout == layout_decl.name and not what_if]
        in_layout = [h for h in here if h.result == "passed"]
        if role == "guest":
            notes.extend(_hardware_notes(firmware, here, layout_decl.name, what_if=what_if))
        firmware_reports.append(
            {
                "id": firmware.id,
                "version": firmware.version,
                "role": role,
                "assessment": _assessment(firmware),
                "daily_use_library": daily_use_library(manifest, firmware),
                "hardware_validation": _hardware(firmware),
                "hardware_validated_in_layout": bool(in_layout),
                "artifact": artifact,
            }
        )
    return {
        "version": 1,
        "basis": BASIS,
        "layout": {
            "name": layout_decl.name,
            "resident": resident.key,
            "resident_data": resident_data,
            "what_if": what_if,
        },
        "firmware": firmware_reports,
        "planned_layout": [_describe(p) | {"new": p not in original} for p in ordered],
        "mounts": mounts,
        "collisions": collisions,
        "adoptions": adoptions,
        "conditions": conditions,
        "checks": _checks(checks),
        "notes": notes,
        "passed": all(c.passed for c in checks),
    }


# --- fetch ----------

Opener = Callable[[urllib.request.Request, float], BinaryIO]


class _NoDowngrade(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never from https to plain http (except to a loopback host)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        target = urlsplit(newurl)
        if (
            urlsplit(req.full_url).scheme == "https"
            and target.scheme != "https"
            and target.hostname not in LOOPBACK_HOSTS
        ):
            raise urllib.error.URLError(f"refused a redirect from https to {target.scheme}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(request: urllib.request.Request, timeout: float) -> BinaryIO:
    response: BinaryIO = urllib.request.build_opener(_NoDowngrade).open(request, timeout=timeout)
    return response


def _download(firmware: Firmware, cache: Path, opener: Opener) -> tuple[str, str]:
    """Download into the entry's cache directory; keep the file only if it verifies.

    Returns (state, detail): downloaded, digest-mismatch (the wrong bytes, or more than the
    pinned size: a definite no), invalid (the pinned bytes, but not a sound image: a definite
    no), mismatch (a symlink or file where a cache directory must be: nothing is written),
    taken (a file appeared at the artifact's path during the download: left untouched),
    publish-failed (the cache's filesystem has no hard links: a definite no) or
    download-failed (network, HTTP, a short transfer or a local write error: worth retrying).
    Nothing but a verified file is ever published, and nothing is ever overwritten.
    """
    try:
        with _artifact_directory(cache, firmware, create=True) as directory:
            if directory is None:  # created, then gone before it could be opened
                return "download-failed", "the cache directory vanished while it was created"
            return _download_into(directory, firmware, opener)
    except CacheLayoutError as error:
        return "mismatch", f"{error}; nothing was written through it"
    except OSError as error:
        return "download-failed", f"{type(error).__name__}: {error}"


def _download_into(directory: int, firmware: Firmware, opener: Opener) -> tuple[str, str]:
    asset = firmware.source.asset
    temporary = f".{asset}.{secrets.token_hex(8)}.partial"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    handle = os.open(temporary, flags, 0o600, dir_fd=directory)
    expected = firmware.source.size
    try:
        received = bytearray()
        request = urllib.request.Request(firmware.source.url, headers={"User-Agent": "cardlab"})
        with os.fdopen(handle, "wb") as out, opener(request, 60.0) as response:
            while chunk := response.read(_CHUNK):
                if len(received) + len(chunk) > expected:
                    return "digest-mismatch", f"larger than the pinned {expected} bytes"
                received += chunk
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(), 0o644)
        if len(received) < expected:
            return "download-failed", f"short transfer: {len(received)} of {expected} bytes"
        state, problem = _accept(firmware, bytes(received))
        if state == "mismatch":
            actual = hashlib.sha256(received).hexdigest()
            return "digest-mismatch", f"got {len(received)} bytes, sha256 {actual}"
        if state == "invalid":
            return "invalid", f"the pinned bytes, but {problem}; not cached (review the pin)"
        try:
            # link() never replaces an existing name, unlike rename(): a file that appeared
            # since the cache was checked is left as it is.
            os.link(temporary, asset, src_dir_fd=directory, dst_dir_fd=directory)
        except FileExistsError:
            return "taken", ""
        except OSError as error:
            # FAT, exFAT and some network shares have no hard links: retrying can't help.
            return "publish-failed", (
                f"the cache can't publish with a hard link ({error.strerror}); put the cache on "
                "a filesystem with hard links"
            )
        with contextlib.suppress(OSError):
            os.fsync(directory)  # the file is published either way; this only adds durability
        return "downloaded", ""
    except urllib.error.URLError as error:
        return "download-failed", str(error.reason)
    except (http.client.HTTPException, OSError) as error:
        # A dropped connection, a mid-stream TLS error, or a full disk: fail, retryably.
        return "download-failed", f"{type(error).__name__}: {error}"
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=directory)


def _taken(cache: Path, firmware: Firmware) -> tuple[str, str]:
    """What took the artifact's path during the download, judged like any cached file."""
    state, _, problem = read_cached(cache, firmware)
    if state == "verified":
        return state, "the pinned file appeared during the download; the download was discarded"
    detail = "a file appeared during the download and was left untouched"
    return state, f"{detail} ({problem})" if problem else detail


def default_fetch(manifest: Manifest) -> tuple[list[Firmware], list[Firmware]]:
    """What ``fw fetch`` brings in when nothing is named, and what it leaves out.

    By default: Launcher, the resident and the daily-use library. Other guests (held-out,
    incompatible or unassessed) are fetched only when named explicitly, for research.
    """
    wanted: list[Firmware] = []
    left_out: list[Firmware] = []
    for f in manifest.firmware:
        (left_out if daily_use_library(manifest, f) is False else wanted).append(f)
    return wanted, left_out


def fetch(
    manifest: Manifest,
    selected: list[Firmware] | None,
    cache: Path,
    root: Path,
    *,
    dry_run: bool = False,
    opener: Opener | None = None,
) -> tuple[dict[str, Any], int]:
    """Bring each selected artifact into the cache, verified. Never overwrites a cached file.

    ``selected`` is what was named (any class; there is no override flag), or None for the
    default set. Every download passes the same source, size and SHA-256 checks whatever its
    class, and none is admitted to the daily-use library by being downloaded.
    """
    left_out: list[Firmware] = []
    if selected is None:
        selected, left_out = default_fetch(manifest)
    artifacts = []
    notes = [ADMISSION]
    for firmware in selected:
        destination = cache_path(cache, firmware)
        state, _, problem = read_cached(cache, firmware)
        detail = ""
        if state == "mismatch":
            detail = (
                f"{problem}; left untouched"
                if problem
                else "a different file is cached here; it was left untouched (remove it to refetch)"
            )
        elif state == "invalid":
            detail = f"the cached file is the pinned bytes, but {problem}; left untouched"
        elif state == "missing":
            if dry_run:
                state = "would-download"
            else:
                state, detail = _download(firmware, cache, opener or _open)
                if state == "taken":
                    state, detail = _taken(cache, firmware)
        admitted = daily_use_library(manifest, firmware)
        if admitted is False:
            notes.append(_not_admitted_note(firmware) + "; a download is for research only")
        artifacts.append(
            {
                "id": firmware.id,
                "version": firmware.version,
                "role": manifest.role(firmware),
                "class": (firmware.assessment.compatibility_class if firmware.assessment else None),
                "daily_use_library": admitted,
                "url": firmware.source.url,
                "path": display_path(destination, root),
                "sha256": firmware.source.sha256,
                "state": state,
                "detail": detail,
            }
        )
    if left_out:
        notes.append(
            "not fetched by default, being outside the daily-use library: "
            + ", ".join(f.key for f in left_out)
            + " (name one to fetch it for research)"
        )
    states = {a["state"] for a in artifacts}
    good = {"verified", "downloaded", "would-download"}
    report = {
        "version": 1,
        "cache": display_path(cache, root),
        "dry_run": dry_run,
        "admission": ADMISSION,
        "artifacts": artifacts,
        "not_fetched_by_default": [
            {
                "id": f.id,
                "version": f.version,
                "class": f.assessment.compatibility_class if f.assessment else None,
            }
            for f in left_out
        ],
        "notes": notes,
        "passed": states <= good,
    }
    if states <= good:
        return report, EXIT_OK
    # A wrong or broken file is a definite "no"; a network failure is worth retrying.
    if states & {"mismatch", "digest-mismatch", "invalid", "publish-failed"}:
        return report, EXIT_FAILED
    return report, EXIT_UPSTREAM
