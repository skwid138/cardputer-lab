"""Command line for the fixed-slot lifecycle files: ``cardlab pkg ...`` and ``cardlab lcrec ...``.

Read-only: ``pkg manifest`` prints a manifest (and writes it only to a new local file when asked);
``lcrec decode`` reads a record-region dump file. Same contract as the other commands: JSON with
``"version": 1`` on stdout, a summary on stderr; exit 0 passed, 1 a check failed, 2 usage error or
unreadable input.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from cardlab import lifecycle

GROUPS = ("pkg", "lcrec")
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

_EPILOG = """\
exit codes: 0 passed, 1 a check failed (or an internal error), 2 usage error or unreadable input.
Nothing here reads or writes a device. Synthetic or sanitised files only: never point lcrec decode
at a real device read.
"""


class UsageError(Exception):
    pass


def _size(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected an integer such as 8") from error


def register(groups: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    def command(parent: Any, name: str, summary: str, description: str) -> argparse.ArgumentParser:
        parser: argparse.ArgumentParser = parent.add_parser(
            name,
            help=summary,
            description=description,
            epilog=_EPILOG,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        return parser

    pkg = groups.add_parser("pkg", help="fixed-slot lifecycle package manifests")
    pkg_commands = pkg.add_subparsers(dest="command", required=True)
    gen = command(
        pkg_commands,
        "manifest",
        "generate a package manifest from a built app image",
        "Produces the manifest the fork's lifecycle expects for a guest whose only persistent "
        "state is the managed data partition (label spiffs, LittleFS, 0x70000 bytes): app id, "
        "image size and SHA-256 taken from IMAGE, and the admission flags of an admitted guest "
        "(fs_only true, nvs_state, raw_flash and self_update false). Refuses an image that is not "
        "an ESP32-S3 image or does not fit the managed app slot, and any field Launcher would "
        "refuse. The manifest is printed in the report; --output also writes it to a new file "
        "(never overwrites), named manifest.json by convention.",
    )
    gen.add_argument("image", type=Path, help="the app image (firmware.bin)")
    gen.add_argument("--app-id", required=True, help="stable app id, 1..48 of [a-z0-9._-]")
    gen.add_argument("--name", help="display name, at most 32 bytes (default: the app id)")
    gen.add_argument("--version", required=True, help="free-form version string")
    gen.add_argument("--format", required=True, help="state format token, e.g. fixture-lfs-1")
    gen.add_argument(
        "--image-file", help="file name the package keeps the image under (default: ID-VERSION.bin)"
    )
    gen.add_argument("--output", type=Path, help="also write the manifest to this new file")
    check = command(
        pkg_commands,
        "check",
        "check a package manifest, and optionally its image",
        "Checks MANIFEST the way the fork's parseManifest would (unknown keys, field rules, the "
        "1 KiB loader buffer), that the guest is admitted, and that its data requirements match "
        "the managed data slot. With --image also the image's size, SHA-256, ESP32-S3 header and "
        "fit in the managed app slot. With --dir-name the app id must equal the package directory.",
    )
    check.add_argument("manifest", type=Path)
    check.add_argument("--image", type=Path)
    check.add_argument("--dir-name", help="the package directory's name (the app id)")

    lcrec = groups.add_parser("lcrec", help="the lifecycle record region")
    lcrec_commands = lcrec.add_subparsers(dest="command", required=True)
    decode = command(
        lcrec_commands,
        "decode",
        "decode a record-region dump file",
        "Reads DUMP (the lcrec partition's bytes, at least --ring-sectors 4 KiB sectors) and "
        "classifies it as the fork's RecordStore::load does: ok, blank, corrupt, ambiguous or "
        "foreign (a record written for another layout). Prints each ring sector's state, the "
        "record in force and each app's latest generation. Fails closed: an unknown version, a "
        "bad length or hash, trailing bytes or an out-of-range field make a copy invalid, and "
        "only ok and blank pass. The layout is the Cardputer ADV managed policy.",
    )
    decode.add_argument("dump", type=Path)
    decode.add_argument("--ring-sectors", type=_size, default=lifecycle.CARDPUTER_ADV_RING_SECTORS)
    decode.add_argument(
        "--require",
        choices=["ok"],
        help="exit 1 unless the region is ok (a valid record in force) with no operation pending "
        "and no slot or data in flux; a blank region then fails. Without it, a blank region "
        "(never written, or a cut first write) passes as a plain inspection.",
    )


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise UsageError(f"cannot read {path}: {error.strerror}") from error


def _report(passed: bool, **fields: Any) -> dict[str, Any]:
    return {"version": 1, "passed": passed, **fields}


def _dispatch(args: argparse.Namespace) -> dict[str, Any]:
    if args.group == "lcrec":
        try:
            decoded = lifecycle.decode_region(_read(args.dump), args.ring_sectors)
        except ValueError as error:
            raise UsageError(str(error)) from error
        passed = decoded["status"] in ("ok", "blank")
        if args.require == "ok":
            met = decoded["status"] == "ok" and decoded["pending_operation"] is False
            decoded["requirement"] = {"require": "ok", "met": met}
            passed = met
        return _report(passed, **decoded)
    if args.command == "manifest":
        image = _read(args.image)
        name = args.name or args.app_id
        file = args.image_file or f"{args.app_id}-{args.version}.bin"
        doc = lifecycle.build_manifest(args.app_id, name, args.version, file, image, args.format)
        text = json.dumps(doc, indent=2) + "\n"
        problems = lifecycle.manifest_problems(text, args.app_id)
        if not problems:
            problems = lifecycle.image_problems(image, doc) + lifecycle.data_shape_problems(doc)
        if args.output and not problems:
            try:
                with args.output.open("x", encoding="utf-8") as handle:
                    handle.write(text)
            except OSError as error:
                raise UsageError(f"cannot write {args.output}: {error.strerror}") from error
        return _report(not problems, problems=problems, manifest=None if problems else doc)
    text = _read(args.manifest).decode("utf-8", "replace")
    problems = lifecycle.manifest_problems(text, args.dir_name)
    admitted = False
    if not problems:
        doc = json.loads(text)
        admitted = lifecycle.admitted(doc)
        problems += [] if admitted else ["guest is not admitted (state outside the data partition)"]
        problems += lifecycle.data_shape_problems(doc)
        if args.image:
            problems += lifecycle.image_problems(_read(args.image), doc)
    return _report(not problems, problems=problems, admitted=admitted)


def run(args: argparse.Namespace) -> int:
    try:
        report = _dispatch(args)
    except UsageError as error:
        print(f"usage: {error}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as error:  # a bug or an unanticipated input: fail closed, briefly
        print(f"error: internal error ({type(error).__name__}): {error}", file=sys.stderr)
        return EXIT_FAILED
    print(json.dumps(report, indent=2))
    for problem in report.get("problems", []):
        print(f"FAIL {problem}", file=sys.stderr)
    if "status" in report:
        print(f"lcrec status: {report['status']}", file=sys.stderr)
    print("passed" if report["passed"] else "FAILED", file=sys.stderr)
    return EXIT_OK if report["passed"] else EXIT_FAILED
