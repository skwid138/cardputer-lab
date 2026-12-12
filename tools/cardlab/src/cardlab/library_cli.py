"""Command line for the firmware library: ``cardlab fw ...`` and ``cardlab sd ...``.

Registered from :mod:`cardlab.cli`, and kept here so the image commands and these evolve
independently. Same contract: JSON with ``"version": 1`` on stdout, a summary on stderr.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from cardlab import firmware, sdcard
from cardlab.manifest import Firmware, Manifest, ManifestError, find_manifest, load

GROUPS = ("fw", "sd")
EXIT_USAGE = 2

_EPILOG = """\
exit codes: 0 passed, 1 a check failed (or an internal error), 2 usage error, unreadable input
or an invalid manifest, 5 a download failed (fw fetch only; worth retrying).
The manifest defaults to the nearest manifests/firmware.toml above the current directory, and
the cache to .cache/firmware beside it (git-ignored). Nothing here writes to a device or an SD
card; sd status and sd plan only read the directory they are given.
"""


class UsageError(Exception):
    pass


def _label(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", value):
        raise argparse.ArgumentTypeError("expected a partition label of 1-15 characters")
    return value


def _command(
    parent: "argparse._SubParsersAction[argparse.ArgumentParser]",
    name: str,
    summary: str,
    description: str,
) -> argparse.ArgumentParser:
    command = parent.add_parser(
        name,
        help=summary,
        description=description,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    command.add_argument("--manifest", type=Path, help="manifest file (default: discovered)")
    return command


def register(groups: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    fw = groups.add_parser("fw", help="firmware manifest, compatibility checks and cache")
    commands = fw.add_subparsers(dest="command", required=True)

    listing = _command(
        commands,
        "list",
        "list the manifest's firmware, its validation records and cache state",
        "List every firmware in the manifest: pinned source and digest, SD destination, "
        "compatibility class and conditions, validation level, whether it is in the daily-use "
        "library, hardware validation records with their scope, and whether the cache holds the "
        "exact file.",
    )
    listing.add_argument("--cache", type=Path, help="artifact cache directory")

    inspect = _command(
        commands,
        "inspect",
        "report a firmware file's format, partition table, chip and Launcher install",
        "Report, for each file: merged or app-only, the embedded partition table, the chip and "
        "app description, and what Launcher 3.0.0 would install from it (app slot, data "
        "partitions). Reads bytes only. Fails if a file is not an installable ESP32-S3 image.",
    )
    inspect.add_argument("files", type=Path, nargs="+", metavar="FILE")

    check = _command(
        commands,
        "check",
        "assess installing guests beside the resident layout (admission, fit, collisions)",
        "Assess installing the named guests, in order, beside the manifest's resident layout "
        "under Launcher 3.0.0: whether each is in the daily-use library (class compatible or "
        "compatible-with-conditions; the conditions are printed), whether each fits without the "
        "layout menu, whether the resident still mounts its own data partition, and whether any "
        "partition would be mounted by two firmwares (a storage collision). Also fails on a "
        "cached artifact that contradicts the declared install requirements. This rests on the "
        "manifest's classes and an emulation, not on a hardware observation.",
    )
    check.add_argument("firmware", nargs="+", metavar="ID[@VERSION]", help="guests to install")
    check.add_argument("--cache", type=Path, help="artifact cache directory")
    check.add_argument(
        "--require-artifacts",
        action="store_true",
        help="fail unless every guest's artifact is cached and cross-checked",
    )
    check.add_argument(
        "--resident-label",
        type=_label,
        metavar="LABEL",
        help=(
            "what-if: the resident's data partition carries LABEL instead (e.g. spiffs, as when "
            "a rename was never applied in rehearsal attempt 1)"
        ),
    )

    fetch = _command(
        commands,
        "fetch",
        "download pinned artifacts into the cache, verifying size and SHA-256",
        "Download each named firmware into the cache; by default Launcher, the resident and the "
        "daily-use library. A named held-out, incompatible or unassessed firmware is fetched too, "
        "for research in a disposable test configuration, with no extra flag. Every download is "
        "kept only if its size and SHA-256 match the manifest; anything else is deleted and fails. "
        "An already cached file is verified, never overwritten. Downloading never admits a "
        "firmware to the daily-use library: only its class in the manifest does.",
    )
    fetch.add_argument("firmware", nargs="*", metavar="ID[@VERSION]")
    fetch.add_argument("--cache", type=Path, help="artifact cache directory")
    fetch.add_argument("--dry-run", action="store_true", help="report what would be downloaded")

    sd = groups.add_parser("sd", help="read-only SD firmware library status and dry-run plans")
    sd_commands = sd.add_subparsers(dest="command", required=True)
    status = _command(
        sd_commands,
        "status",
        "report the SD firmware library: verified, modified, missing and unmanaged files",
        "Inspect DIR (a mounted card or a staging directory) without writing to it. Library "
        "files (/firmware/<id>/<version>/<asset> for manifest entries) are hashed and reported "
        "verified, modified or missing. Everything else is preserved and only counted: Launcher's "
        "files (/config.conf*, /bkp, /downloads, /Launcher_error.log), MeshCore's (/meshcore), "
        "filesystem metadata and unknown files. Names, without failing, held-out, incompatible "
        "or unassessed manifest firmware and unlisted versions found under /firmware. Fails on "
        "modified or missing library files and on AppleDouble (._*) files. Reports, separately "
        "and without changing the exit code, daily-use readiness: not-ready with what stands "
        "against it, or needs-owner-review (never ready).",
    )
    status.add_argument("dir", type=Path, metavar="DIR")
    plan = _command(
        sd_commands,
        "plan",
        "dry run: what a sync would copy, skip or refuse (never deletes)",
        "Plan bringing DIR's firmware library up to the manifest (default: entries with sd = "
        "true). Each file is copied from the verified cache, skipped when verified, or refused: a "
        "modified file or something in the way is a conflict, never overwritten; an artifact not "
        "in the cache is blocked; Launcher, and any guest outside the daily-use library (held-out, "
        "incompatible or unassessed), is blocked even when named. Kept or copied guests' "
        "conditions are printed. Also estimates the space needed. Never proposes a removal. Writes "
        "nothing; there is no apply step yet. A passing plan means only that the copies can be "
        "made: daily-use readiness of the card is reported separately.",
    )
    plan.add_argument("dir", type=Path, metavar="DIR")
    plan.add_argument("firmware", nargs="*", metavar="ID[@VERSION]")
    plan.add_argument("--cache", type=Path, help="artifact cache directory")


def _manifest(args: argparse.Namespace) -> Manifest:
    path = args.manifest or find_manifest(Path.cwd())
    if path is None:
        raise UsageError("no manifests/firmware.toml above the current directory; use --manifest")
    return _load(path)


def _load(path: Path) -> Manifest:
    try:
        return load(path)
    except ManifestError as error:
        problems = "\n".join(f"  - {p}" for p in error.problems)
        raise UsageError(f"invalid manifest {path}:\n{problems}") from error


def _root(manifest: Manifest) -> Path:
    return manifest.path.resolve().parent.parent


def _cache(args: argparse.Namespace, manifest: Manifest) -> Path:
    cache: Path = args.cache or _root(manifest) / ".cache" / "firmware"
    return cache


def _select(manifest: Manifest, specs: list[str]) -> list[Firmware]:
    selected = []
    for spec in specs:
        try:
            chosen = manifest.select(spec)
        except KeyError as error:
            raise UsageError(str(error.args[0])) from error
        if chosen in selected:
            raise UsageError(f"{chosen.key} is named twice")
        selected.append(chosen)
    return selected


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise UsageError(f"cannot read {path}: {error.strerror}") from error


def _dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], int | None]:
    if args.command == "inspect":
        # The manifest only annotates known digests here, so inspect works without one.
        found = args.manifest or find_manifest(Path.cwd())
        files = [(path.name, _read(path)) for path in args.files]
        return firmware.inspect_files(files, _load(found) if found else None), None
    manifest = _manifest(args)
    if args.group == "sd":
        directory: Path = args.dir
        if not directory.is_dir():
            raise UsageError(f"{directory} is not a directory")
        if args.command == "status":
            return sdcard.status(directory, manifest), None
        selected = _select(manifest, args.firmware) if args.firmware else None
        cache = _cache(args, manifest)
        return sdcard.plan(directory, manifest, cache, _root(manifest), selected), None
    match args.command:
        case "list":
            return firmware.list_firmware(manifest, _cache(args, manifest), _root(manifest)), None
        case "check":
            guests = _select(manifest, args.firmware)
            for guest in guests:
                role = manifest.role(guest)
                if role != "guest":
                    raise UsageError(f"{guest.key} is the {role}, not a guest")
            label = args.resident_label
            others = [p.label for p in manifest.layout.partitions]
            if label is not None and label != manifest.layout.resident_data and label in others:
                raise UsageError(f"--resident-label {label} names another partition in the layout")
            return firmware.check(
                manifest,
                guests,
                _cache(args, manifest),
                resident_label=label,
                require_artifacts=args.require_artifacts,
            ), None
        case "fetch":
            selected = _select(manifest, args.firmware) if args.firmware else None
            return firmware.fetch(
                manifest, selected, _cache(args, manifest), _root(manifest), dry_run=args.dry_run
            )
    raise UsageError(f"unknown command fw {args.command}")


def _summarize(report: dict[str, Any]) -> None:
    for item in report.get("files", []):
        for c in item["checks"]:
            if not c["passed"]:
                print(f"FAIL {item['file']} {c['name']} {c['detail']}".rstrip(), file=sys.stderr)
    for action in report.get("actions", []):
        detail = f": {action['reason']}" if action.get("reason") else ""
        print(f"{action['action'].upper()} {action['path']}{detail}", file=sys.stderr)
    for artifact in report.get("artifacts", []):
        detail = f": {artifact['detail']}" if artifact["detail"] else ""
        print(f"{artifact['state'].upper()} {artifact['path']}{detail}", file=sys.stderr)
    for c in report.get("checks", []):
        status = "PASS" if c["passed"] else "FAIL"
        detail = f": {c['detail']}" if c["detail"] else ""
        print(f"{status} {c['name']}{detail}", file=sys.stderr)
    for condition in report.get("conditions", []):
        print(f"CONDITION {condition['firmware']}: {condition['condition']}", file=sys.stderr)
    for note in report.get("notes", []):
        print(f"NOTE {note}", file=sys.stderr)
    if verdict := report.get("daily_use_readiness"):
        found = "; ".join(verdict["blockers"]) or "cardlab found nothing against daily use"
        print(f"READINESS {verdict['state']}: {found}", file=sys.stderr)
    print("passed" if report.get("passed") else "FAILED", file=sys.stderr)


def run(args: argparse.Namespace) -> int:
    try:
        report, code = _dispatch(args)
    except UsageError as error:
        print(f"usage: {error}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as error:  # a bug or an unanticipated input: fail closed, briefly
        print(f"error: internal error ({type(error).__name__}): {error}", file=sys.stderr)
        return firmware.EXIT_FAILED
    print(json.dumps(report, indent=2))
    _summarize(report)
    if code is not None:
        return code
    return firmware.EXIT_OK if report["passed"] else firmware.EXIT_FAILED
