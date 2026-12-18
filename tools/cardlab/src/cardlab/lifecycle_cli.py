"""Command line for the fixed-slot lifecycle files: ``cardlab pkg ...`` and ``cardlab lcrec ...``.

Read-only: ``pkg manifest`` prints a manifest (and writes it only to a new local file when asked);
``lcrec decode`` reads a record-region dump file. Same contract as the other commands: JSON with
``"version": 1`` on stdout, a summary on stderr; exit 0 passed, 1 a check failed, 2 usage error or
unreadable input.

``claims_admitted`` in a pkg report says only that the manifest's four claims are the ones the
managed slot admits (the fork's ``admitted()``). It can be true in a report that fails, for
example when the image or the declaration does not match: only ``passed`` means every check
passed.
"""

import argparse
import hashlib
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
        "Produces the manifest the fork's lifecycle expects for a guest in the managed data "
        "partition's shape (label spiffs, LittleFS, 0x70000 bytes): app id, image size and SHA-256 "
        "taken from IMAGE, and the admission flags copied from --declaration. An image cannot show "
        "where it keeps state or whether it writes flash outside its data partition, uses NVS or "
        "updates itself, so those claims are never assumed: the declaration states each one for "
        "this exact image and what it rests on, and the command fails closed without it. The "
        "claims describe application persistence only: what the guest's own code and the "
        "libraries it links keep and write. The platform runtime's own writes (for Arduino-ESP32 "
        "4.0.0: NVS initialisation and its erase of the whole nvs partition on two errors, the "
        "rollback mark-valid in otadata, a core dump on a panic) are outside the claims. By "
        "policy they are admitted only one by one as the cardlab README lists them for a pinned "
        "runtime the guest is built on, with no general NVS or flash exemption; that rule is for "
        "the declaration's author and reviewer, since the command checks only that the basis is "
        "non-empty. The command checks the declaration's form and its binding to the image, not "
        "whether the claims are true: a claim covers what its basis says. Only an admitted guest "
        "gets a "
        "manifest (fs_only true; nvs_state, raw_flash and self_update false). Refuses an image "
        "that is not an ESP32-S3 image or does not fit the managed app slot, and any field "
        "Launcher would refuse. The manifest is printed in the report; --output also writes it to "
        "a new file (never overwrites), named manifest.json by convention. The same inputs always "
        "give the same bytes.\n\n"
        "DECLARATION is a JSON object with exactly these keys (no others, none repeated):\n"
        '  "schema": 1, "app_id": the --app-id, "image_sha256": IMAGE\'s SHA-256 (lowercase),\n'
        '  "admission": {"fs_only", "nvs_state", "raw_flash", "self_update"}: JSON booleans,\n'
        '  "basis": what the claims rest on (source review at a revision, a desk check, ...)\n'
        "  and the listed runtime the guest is built on (non-empty; what it says is not checked).",
    )
    gen.add_argument("image", type=Path, help="the app image (firmware.bin)")
    gen.add_argument(
        "--declaration",
        type=Path,
        required=True,
        help="the admission declaration made for this image (required; see above)",
    )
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
        "check a package manifest against its declaration, and optionally its image",
        "Refuses a MANIFEST the fork's loader refuses (unknown keys, field rules, the 1 KiB "
        "buffer), and also repeated keys, text that is not UTF-8, a NUL in a string, JSON beyond "
        "RFC 8259 and trailing content, which fork builds before its strict manifest reader "
        "(957f73a among them) accept. Checks that the guest is admitted "
        "and that its data requirements match the managed data slot. A manifest's claims rest on "
        "its declaration, so it passes only with --declaration: one that pkg manifest would accept "
        "for the manifest's app id and image SHA-256, and that declares exactly the manifest's "
        "claims (reported as declared). With --image also the image's size, SHA-256, ESP32-S3 "
        "header and fit in the managed app slot, which ties the image, the manifest and the "
        "declaration together. The app id must equal the package directory's name, as the fork "
        "requires: by default the name of the directory MANIFEST is in, or --dir-name.",
    )
    check.add_argument("manifest", type=Path)
    check.add_argument(
        "--declaration",
        type=Path,
        help="the admission declaration made for the manifest's image (without it the check fails)",
    )
    check.add_argument("--image", type=Path)
    check.add_argument(
        "--dir-name",
        help="the package directory's name, which must be the app id (default: the name of the "
        "directory MANIFEST is in)",
    )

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
        return _manifest(args)
    return _check(args)


_NO_DECLARATION = (
    "no admission declaration given (--declaration): a manifest passes only with the "
    "declaration made for its image"
)


def _check(args: argparse.Namespace) -> dict[str, Any]:
    manifest = _read(args.manifest)
    raw = _read(args.declaration) if args.declaration else None
    # The fork reads /lc/pkg/<app id>/manifest.json and always compares the two.
    dir_name = args.dir_name if args.dir_name is not None else args.manifest.absolute().parent.name
    try:
        text = manifest.decode("utf-8")  # strict: then its UTF-8 length is the file's length
    except UnicodeDecodeError:
        text, problems = "", ["manifest: not UTF-8"]
    else:
        problems = lifecycle.manifest_problems(text, dir_name)
    admitted = False
    declaration = None
    if not problems:
        doc = json.loads(text)
        refusals = lifecycle.admission_refusals(doc["admission"])
        admitted = not refusals
        problems += refusals
        problems += lifecycle.data_shape_problems(doc)
        if args.image:
            problems += lifecycle.image_problems(_read(args.image), doc)
        unbound, declaration = _declared(raw, doc)
        problems += unbound
    elif raw is None:
        problems.append(_NO_DECLARATION)
    return _report(
        not problems,
        problems=problems,
        claims_admitted=admitted,
        declared=declaration is not None,
        declaration=declaration,
        dir_name=dir_name,
    )


def _declared(raw: bytes | None, doc: dict[str, Any]) -> tuple[list[str], dict[str, Any] | None]:
    """Whether ``raw`` is the declaration for the parsed manifest ``doc``: usable for its app id
    and image SHA-256 (as ``pkg manifest`` requires) and declaring exactly its claims. Returns
    the problems, and the declaration's digest and basis when there are none."""
    if raw is None:
        return [_NO_DECLARATION], None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["declaration: not UTF-8"], None
    problems = lifecycle.declaration_problems(text, doc["app_id"], doc["image"]["sha256"])
    if problems:
        return problems, None
    decl = json.loads(text)
    if problems := lifecycle.claims_differ(decl["admission"], doc["admission"]):
        return problems, None
    return [], {"sha256": hashlib.sha256(raw).hexdigest(), "basis": decl["basis"]}


def _manifest(args: argparse.Namespace) -> dict[str, Any]:
    image = _read(args.image)
    raw = _read(args.declaration)
    refused = {"claims_admitted": False, "manifest": None, "declaration": None}
    try:
        declared = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _report(False, problems=["declaration: not UTF-8"], **refused)
    sha = hashlib.sha256(image).hexdigest()
    problems = lifecycle.declaration_problems(declared, args.app_id, sha)
    if problems:
        return _report(False, problems=problems, **refused)
    decl = json.loads(declared)
    name = args.name or args.app_id
    file = args.image_file or f"{args.app_id}-{args.version}.bin"
    doc = lifecycle.build_manifest(
        args.app_id, name, args.version, file, image, args.format, decl["admission"]
    )
    text = json.dumps(doc, indent=2) + "\n"
    refusals = lifecycle.admission_refusals(doc["admission"])
    problems = lifecycle.manifest_problems(text, args.app_id)
    admitted = not problems and not refusals  # as pkg check: only a manifest that parses
    if not problems:
        problems = (
            refusals + lifecycle.image_problems(image, doc) + lifecycle.data_shape_problems(doc)
        )
    if args.output and not problems:
        try:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as error:
            raise UsageError(f"cannot write {args.output}: {error.strerror}") from error
    return _report(
        not problems,
        problems=problems,
        claims_admitted=admitted,
        manifest=None if problems else doc,
        declaration={"sha256": hashlib.sha256(raw).hexdigest(), "basis": decl["basis"]},
    )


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
