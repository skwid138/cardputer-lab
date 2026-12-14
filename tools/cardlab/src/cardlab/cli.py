"""cardlab command line. Follows the owner's script conventions:

- ``-h/--help`` prints usage to stdout and exits 0;
- results are JSON on stdout with a top-level ``"version": 1``; a short human summary
  goes to stderr;
- exit codes: 0 all checks passed, 1 a check failed or an internal error occurred,
  2 usage error or unreadable input;
- nothing is written to a device or SD card. Two commands write local files on purpose
  (`image extract-spiffs`, `spiffs pack`); both refuse to overwrite anything and keep their
  output private (0700 directories, 0600 files).
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from cardlab import image, library_cli, reclaim, slot, spiffsgen, transplant, unallocated
from cardlab.partitions import PartitionTableError

EXIT_OK, EXIT_CHECK_FAILED, EXIT_USAGE = 0, 1, 2

_EPILOG = """\
exit codes: 0 all checks passed, 1 a check failed (or an internal error), 2 usage error or
unreadable input.
Output never contains key material, channel secrets, contact data or message contents.
"""


def _hex_prefix(value: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{2,64}", value):
        raise argparse.ArgumentTypeError("expected 2-64 hexadecimal characters")
    return value.lower()


def _label(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", value):
        raise argparse.ArgumentTypeError("expected a partition label of 1-15 characters")
    return value


def _resident_label(value: str) -> str:
    _label(value)
    if value == "spiffs":
        # Launcher installs and LittleFS guests also use this label, so it is never private.
        raise argparse.ArgumentTypeError("the resident partition must not be labelled spiffs")
    return value


def _link_label(value: str) -> str | None:
    return None if value == "none" else _label(value)


def _sha256(value: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise argparse.ArgumentTypeError("expected a SHA-256 digest of 64 hexadecimal characters")
    return value.lower()


def _size(value: str) -> int:
    try:
        size = int(value, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a size such as 0x70000") from error
    if size <= 0:
        raise argparse.ArgumentTypeError("size must be positive")
    return size


def _expected_range(value: str) -> tuple[int, int]:
    offset_text, colon, length_text = value.partition(":")
    try:
        offset, length = int(offset_text, 0), int(length_text, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected OFFSET:LENGTH, e.g. 0x730000:0xd0000") from error
    if not colon:
        raise argparse.ArgumentTypeError("expected OFFSET:LENGTH, e.g. 0x730000:0xd0000")
    problem = unallocated.check_expected_range(offset, length)
    if problem:
        raise argparse.ArgumentTypeError(problem)
    return offset, length


def _command(
    parent: "argparse._SubParsersAction[argparse.ArgumentParser]",
    name: str,
    summary: str,
    description: str,
) -> argparse.ArgumentParser:
    return parent.add_parser(
        name,
        help=summary,
        description=description,
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cardlab",
        description="Offline, read-only tools for the cardputer-lab Cardputer.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    groups = parser.add_subparsers(dest="group", required=True)
    image_group = groups.add_parser("image", help="inspect full flash images")
    commands = image_group.add_subparsers(dest="command", required=True)

    verify = commands.add_parser(
        "verify",
        help="check a full flash image and its MeshCore identity",
        description=(
            "Check image size and checksum, bootloader, partition table, boot app, SPIFFS "
            "data partitions and, if present, the MeshCore identity (key-pair consistency "
            "and a short public-key prefix). With several SPIFFS partitions, which one holds "
            "the identity is ambiguous, and fails, unless --resident names it. --baseline "
            "selects another mode, for an image that holds no MeshCore identity."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    verify.add_argument("image", type=Path, help="full flash image (e.g. an 8 MiB read)")
    verify.add_argument("--sha256sums", type=Path, help="checksum file listing the image")
    verify.add_argument(
        "--baseline",
        action="store_true",
        help=(
            "baseline mode, for a development unit's factory or as-found image that holds no "
            "MeshCore identity: the image, bootloader, partition table and boot app checks "
            "only, and it fails if a data partition holds the name of MeshCore's identity "
            "file (_main.id; app partitions and unpartitioned flash are not searched). Needs "
            "--sha256sums and no MeshCore option; the report says mode baseline"
        ),
    )
    verify.add_argument(
        "--expect-pubkey-prefix",
        type=_hex_prefix,
        help="public-key prefix shown on the device; fails if the image's differs",
    )
    verify.add_argument(
        "--resident",
        type=_resident_label,
        metavar="LABEL",
        help=(
            "MeshCore's own data partition under Launcher (e.g. mcdata); fails unless it is "
            "the first and lowest-offset SPIFFS partition and holds the MeshCore identity"
        ),
    )
    verify.add_argument(
        "--resident-size",
        type=_size,
        metavar="SIZE",
        help="expected size of the resident partition, e.g. 0x70000 (needs --resident)",
    )
    verify.add_argument(
        "--guest",
        type=_label,
        metavar="LABEL",
        help=(
            "the guest's own data partition (e.g. spiffs), checked before the guest first uses "
            "it: exactly one, data/spiffs, above the resident, overlapping nothing; its "
            "contents are reported, not judged (needs --resident)"
        ),
    )
    verify.add_argument(
        "--guest-size",
        type=_size,
        metavar="SIZE",
        help="expected size of the guest partition, e.g. 0x70000 (needs --guest)",
    )
    verify.add_argument(
        "--guest-filesystem",
        choices=["erased", "littlefs", "spiffs", "unformatted"],
        help="what the guest partition must hold, e.g. littlefs once it has saved data",
    )
    verify.add_argument(
        "--guest-sha256",
        type=_sha256,
        metavar="DIGEST",
        help=(
            "the guest partition's sha256 from an earlier checkpoint (its report's "
            "guest.sha256); fails if the guest's bytes have changed since (needs --guest)"
        ),
    )
    verify.add_argument(
        "--deleting",
        type=_label,
        metavar="APP",
        help=(
            "an app about to be deleted in Launcher: fails unless the registry is fully "
            "established, holds the expected association for APP, and Launcher's delete "
            "would neither erase nor move the resident (needs --resident and "
            "--deleting-spiffs-link)"
        ),
    )
    verify.add_argument(
        "--deleting-spiffs-link",
        type=_link_label,
        metavar="LABEL",
        default=argparse.SUPPRESS,
        help="the data link the registry must hold for --deleting's app, or none",
    )
    verify.add_argument(
        "--deleted",
        type=_label,
        metavar="APP",
        help=(
            "an app just deleted in Launcher: fails unless no partition has its label and "
            "the fully established registry holds no key for it (needs --resident)"
        ),
    )
    verify.add_argument(
        "--identity-source",
        type=Path,
        metavar="SOURCE",
        help=(
            "the authoritative full flash image (e.g. P1's): fails unless the complete identity "
            "file in this image's --resident (or its only SPIFFS partition) equals SOURCE's, "
            "byte for byte; reports only equal or not, labels, sizes and presence"
        ),
    )
    verify.add_argument(
        "--identity-source-partition",
        type=_label,
        metavar="LABEL",
        help=(
            "SOURCE's SPIFFS partition holding the identity, e.g. spiffs; without it SOURCE "
            "must have exactly one SPIFFS partition (needs --identity-source)"
        ),
    )

    compare = commands.add_parser(
        "compare",
        help="compare two reads of the same device",
        description=(
            "Report which regions differ. Passes only when both images pass verify on their "
            "own, are complete 8 MiB reads, have identical bootloader, partition table, apps "
            "and boot slot, and hold the same MeshCore identity. Messages, contacts and prefs "
            "may differ. The identity is compared in the --resident, or else in the only SPIFFS "
            "partition: with several and no --resident, it fails as ambiguous.\n\n"
            "For two reads of a Launcher layout, give the layout with --resident (and "
            "--guest): both images are then verified with it, the guest is classified rather "
            "than read as SPIFFS, MeshCore's files are compared in the resident only, and the "
            "pass/fail conditions are listed as named checks. A boot-slot change still fails, "
            "as its own check (boot_slot_identical), unless --expect-boot-b names the app the "
            "second read's otadata must select."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    compare.add_argument("first", type=Path)
    compare.add_argument("second", type=Path)
    compare.add_argument(
        "--resident",
        type=_resident_label,
        metavar="LABEL",
        help="MeshCore's own data partition under Launcher (e.g. mcdata), as for verify",
    )
    compare.add_argument(
        "--resident-size",
        type=_size,
        metavar="SIZE",
        help="expected size of the resident partition, e.g. 0x70000 (needs --resident)",
    )
    compare.add_argument(
        "--guest",
        type=_label,
        metavar="LABEL",
        help="the guest's data partition (e.g. spiffs), as for verify (needs --resident)",
    )
    compare.add_argument(
        "--guest-size",
        type=_size,
        metavar="SIZE",
        help="expected size of the guest partition, e.g. 0x70000 (needs --guest)",
    )
    compare.add_argument(
        "--guest-filesystem",
        choices=["erased", "littlefs", "spiffs", "unformatted"],
        help="what the guest partition must hold in both reads (needs --guest)",
    )
    compare.add_argument(
        "--expect-boot-b",
        type=_label,
        metavar="APP",
        help=(
            "the OTA app partition (e.g. bitpir) that the second read's otadata must select, "
            "for reads around a launch in Launcher; replaces boot_slot_identical with "
            "b_boots_expected_app, and every other check stays (needs --resident)"
        ),
    )

    free = _command(
        commands,
        "compare-unallocated",
        "compare the unallocated flash of two reads of one layout",
        "Passes only when OLDER and NEWER are complete 8 MiB reads with valid, byte-identical "
        "partition tables, every byte outside the bootloader and table area and outside every "
        "partition is unchanged, except inside an --expect-erased range, where NEWER must "
        "hold 0xFF, and each --expect-erased range covers some unallocated flash. Partition "
        "bytes are image compare's to judge. Reports offsets, lengths, sector counts and "
        "whether ranges are all 0xFF, never contents.",
    )
    free.add_argument("older", type=Path, help="the earlier full read")
    free.add_argument("newer", type=Path, help="the later full read of the same layout")
    free.add_argument(
        "--expect-erased",
        type=_expected_range,
        action="append",
        default=[],
        metavar="OFFSET:LENGTH",
        help=(
            "a range whose unallocated bytes NEWER must hold as 0xFF, e.g. the sanitation "
            "erase 0x730000:0xd0000 (4 KiB aligned; repeatable)"
        ),
    )

    extract = _command(
        commands,
        "extract-spiffs",
        "write a SPIFFS partition's files into a new private directory",
        "Write every file of the image's SPIFFS partition into OUTPUT, a new directory "
        "(0700, files 0600) that must be outside any git work tree. Refuses damaged volumes "
        "and unsafe file names, and prints only counts, sizes and known file names.",
    )
    extract.add_argument("image", type=Path)
    extract.add_argument("--partition", required=True, help="partition label, e.g. spiffs")
    extract.add_argument("--output", type=Path, required=True, help="new directory to create")

    spiffs_group = groups.add_parser("spiffs", help="build and check SPIFFS partition images")
    spiffs_commands = spiffs_group.add_subparsers(dest="command", required=True)
    volume_verify = _command(
        spiffs_commands,
        "verify",
        "prove a repacked volume holds exactly an image partition's files",
        "Pass only if VOLUME has the expected size, valid magic, no damage, exactly the same "
        "files and contents as the image's partition, and a consistent, unchanged identity.",
    )
    volume_verify.add_argument("volume", type=Path)
    volume_verify.add_argument("--against", type=Path, required=True, help="source flash image")
    volume_verify.add_argument("--partition", required=True, help="source partition label")
    volume_verify.add_argument("--expect-size", type=_size, required=True)

    pack = _command(
        spiffs_commands,
        "pack",
        "pack a directory with Espressif's spiffsgen.py and check the result",
        f"Run spiffsgen.py (ESP-IDF {spiffsgen.ESP_IDF_COMMIT[:7]}, SHA-256 pinned) on FROM "
        "with the arduino-esp32 2.0.17 SPIFFS settings, then read the image back and delete "
        f"it unless every file matches. Download the script from {spiffsgen.SPIFFSGEN_URL}",
    )
    pack.add_argument("--spiffsgen", type=Path, required=True, help="path to spiffsgen.py")
    pack.add_argument("--from", dest="source", type=Path, required=True, help="directory")
    pack.add_argument("--size", type=_size, required=True, help="partition size, e.g. 0x70000")
    pack.add_argument("--output", type=Path, required=True, help="new image file")

    table_group = groups.add_parser("table", help="inspect partition tables")
    table_commands = table_group.add_subparsers(dest="command", required=True)
    show = _command(
        table_commands,
        "show",
        "print a partition table from a table dump or a full image",
        "Accepts a raw dump of 0x8000-0x8FFF (esptool read-flash 0x8000 0x1000) or a full "
        "flash image. Fails if the table's MD5 or layout is invalid.",
    )
    show.add_argument("file", type=Path)
    library_cli.register(groups)

    # Single app-slot writes (#48): fgate's host-side checks. Read-only; files only.
    slot_group = groups.add_parser("slot", help="check one application-slot write")
    slot_commands = slot_group.add_subparsers(dest="command", required=True)
    slot_plan = _command(
        slot_commands,
        "plan",
        "check the target slot, the artifact and the erase range before a write",
        "Passes only when PREWRITE (a full read) has a valid table with exactly one partition "
        "of this label, an app of exactly this subtype, offset and size; the artifact has "
        "this SHA-256 and is one valid ESP32-S3 app image; and the 4 KiB sectors the write "
        "erases stay inside the slot, clear of the bootloader, the table and every other "
        "partition.",
    )
    slot_plan.add_argument("prewrite", type=Path, help="full read taken just before the write")
    slot_verify = _command(
        slot_commands,
        "verify-write",
        "check a post-write read against the pre-write read",
        "Recomputes the plan, then passes only when POSTWRITE holds exactly the artifact at "
        "the slot, 0xFF for the rest of the erased sectors, and PREWRITE's bytes everywhere "
        "else.",
    )
    slot_verify.add_argument("prewrite", type=Path, help="full read taken just before the write")
    slot_verify.add_argument("postwrite", type=Path, help="full read taken after the write")
    for command in (slot_plan, slot_verify):
        command.add_argument("--label", type=_label, required=True, help="target partition")
        command.add_argument("--subtype", choices=slot.APP_SUBTYPES, required=True)
        command.add_argument("--offset", type=_size, required=True, help="e.g. 0x170000")
        command.add_argument("--size", type=_size, required=True, help="e.g. 0x170000")
        command.add_argument("--artifact", type=Path, required=True, help="the app image")
        command.add_argument("--artifact-sha256", type=_sha256, required=True, metavar="DIGEST")

    # One-time sanitation of reclaimed flash (#50, B6): egate's host-side checks. Read-only.
    region_group = groups.add_parser(
        "region", help="plan and check the one-time erase of reclaimed flash"
    )
    region_commands = region_group.add_subparsers(dest="command", required=True)
    region_plan = _command(
        region_commands,
        "plan",
        "compute and check the reclaimed ranges before an erase",
        "Reclaimed: the bytes SOURCE (a standalone layout) kept in a data partition that "
        "PREERASE (a Launcher layout) gives to the guest's new data partition or leaves "
        "unallocated. Passes only when both tables are valid, SOURCE holds one SPIFFS volume "
        "and otherwise only apps and nvs/otadata/phy/coredump, PREERASE holds exactly the "
        "stated resident and guest and otherwise only apps and nvs/otadata/phy/coredump, the "
        "guest shows no filesystem signature, every range is 4 KiB aligned, clear of the "
        "bootloader, the table and every partition but the guest, and consistent with "
        "SOURCE's bytes or their erasure, and the source data PREERASE keeps lies in the "
        "guest app, which holds exactly the app Launcher installs from the pinned artifact, "
        "and is 0xFF past it (SOURCE's nvs/otadata/phy kept in place as the very same "
        "partition are neither erased nor verified). The checks read the flash as it is: "
        "that the guest has not "
        "used its storage is the procedure's to establish. Reports addresses, lengths, "
        "labels and block roles, never contents.",
    )
    region_plan.add_argument("source", type=Path, help="the standalone source image (P1)")
    region_plan.add_argument("preerase", type=Path, help="full read taken just before the erase")
    region_verify = _command(
        region_commands,
        "verify-erase",
        "check a post-erase read against the pre-erase read",
        "Recomputes the plan, then passes only when POSTERASE is 0xFF in every planned range "
        "and equal to PREERASE everywhere else. A failing region names its first differing "
        "address, never the bytes.",
    )
    region_verify.add_argument("source", type=Path, help="the standalone source image (P1)")
    region_verify.add_argument("preerase", type=Path, help="full read taken just before the erase")
    region_verify.add_argument("posterase", type=Path, help="full read taken after the erase")
    for command in (region_plan, region_verify):
        command.add_argument("--resident", type=_resident_label, required=True)
        command.add_argument("--resident-size", type=_size, required=True, help="e.g. 0x70000")
        command.add_argument("--guest", type=_label, required=True, help="e.g. spiffs")
        command.add_argument("--guest-size", type=_size, required=True, help="e.g. 0x70000")
        command.add_argument(
            "--guest-app", type=_label, required=True, help="the guest's app partition, e.g. bitpir"
        )
        command.add_argument(
            "--guest-artifact",
            type=Path,
            required=True,
            help="the pinned firmware file Launcher installed into it",
        )
        command.add_argument(
            "--guest-artifact-sha256", type=_sha256, required=True, metavar="DIGEST"
        )
    return parser


def _read_text(path: Path) -> str:
    try:
        return _read(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise _UsageError(f"{path} is not a UTF-8 checksum file") from error


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise _UsageError(f"cannot read {path}: {error.strerror}") from error


class _UsageError(Exception):
    pass


def _same_file(first: Path, second: Path) -> bool:
    try:
        return first.samefile(second)
    except OSError:
        return False


def _summarize(report: dict[str, Any]) -> None:
    for check in report.get("checks", []):
        status = "PASS" if check["passed"] else "FAIL"
        detail = f": {check['detail']}" if check["detail"] else ""
        print(f"{status} {check['name']}{detail}", file=sys.stderr)
    for side in ("a", "b"):
        for name in report.get(side, {}).get("failed_checks", []):
            print(f"FAIL {side.upper()} {name}", file=sys.stderr)
    for region in report.get("regions", []):
        if not region["equal"]:
            print(f"DIFF {region['name']}", file=sys.stderr)
    if "error" in report:
        print(f"ERROR {report['error']}", file=sys.stderr)
    print("passed" if report.get("passed") else "FAILED", file=sys.stderr)


def _table_report(blob: bytes) -> dict[str, Any]:
    try:
        table = transplant.table_of(blob)
    except PartitionTableError as error:
        return {"version": 1, "error": str(error), "passed": False}
    return {
        "version": 1,
        "md5_valid": table.md5_valid,
        "problems": table.problems,
        "partitions": [
            {
                "label": p.label,
                "type": p.type_name,
                "subtype": p.subtype_name,
                "offset": f"0x{p.offset:x}",
                "size": f"0x{p.size:x}",
                "offset_bytes": p.offset,  # numeric copies for jq, which cannot parse hex
                "size_bytes": p.size,
            }
            for p in table.partitions
        ],
        "passed": table.valid,
    }


def _verify_baseline(args: argparse.Namespace) -> dict[str, Any]:
    """``image verify --baseline``: its own mode, so no MeshCore option can be combined with
    it (each would ask for a check the mode does not make)."""
    for flag, value in (
        ("--expect-pubkey-prefix", args.expect_pubkey_prefix),
        ("--resident", args.resident),
        ("--resident-size", args.resident_size),
        ("--guest", args.guest),
        ("--guest-size", args.guest_size),
        ("--guest-filesystem", args.guest_filesystem),
        ("--guest-sha256", args.guest_sha256),
        ("--deleting", args.deleting),
        ("--deleted", args.deleted),
        ("--identity-source", args.identity_source),
        ("--identity-source-partition", args.identity_source_partition),
    ):
        if value is not None:
            raise _UsageError(f"--baseline excludes {flag}, a MeshCore check")
    if hasattr(args, "deleting_spiffs_link"):  # set only when given (its value may be none)
        raise _UsageError("--baseline excludes --deleting-spiffs-link, a MeshCore check")
    if args.sha256sums is None:
        raise _UsageError("--baseline needs --sha256sums (the image's recorded digest)")
    return image.verify_baseline(
        _read(args.image), image_name=args.image.name, sums_text=_read_text(args.sha256sums)
    )


def _dispatch(args: argparse.Namespace) -> dict[str, Any]:
    match (args.group, args.command):
        case ("image", "verify") if args.baseline:
            return _verify_baseline(args)
        case ("image", "verify"):
            if args.resident is None:
                for flag, value in (
                    ("--resident-size", args.resident_size),
                    ("--guest", args.guest),
                    ("--deleting", args.deleting),
                    ("--deleted", args.deleted),
                ):
                    if value is not None:
                        raise _UsageError(f"{flag} needs --resident")
            for flag, value in (
                ("--guest-size", args.guest_size),
                ("--guest-filesystem", args.guest_filesystem),
                ("--guest-sha256", args.guest_sha256),
            ):
                if value is not None and args.guest is None:
                    raise _UsageError(f"{flag} needs --guest")
            has_link = hasattr(args, "deleting_spiffs_link")
            if args.deleting is not None and not has_link:
                raise _UsageError("--deleting needs --deleting-spiffs-link (a label, or none)")
            if has_link and args.deleting is None:
                raise _UsageError("--deleting-spiffs-link needs --deleting")
            if args.guest is not None and args.guest == args.resident:
                raise _UsageError("--guest and --resident must name different partitions")
            if args.identity_source_partition is not None and args.identity_source is None:
                raise _UsageError("--identity-source-partition needs --identity-source")
            identity_source = None
            if args.identity_source is not None:
                identity_source = image.IdentitySource(
                    _read(args.identity_source), args.identity_source_partition
                )
                if _same_file(args.identity_source, args.image):
                    # Comparing an image with itself always passes, so it proves nothing.
                    raise _UsageError("--identity-source must be another file than the image")
            sums = _read_text(args.sha256sums) if args.sha256sums else None
            return image.verify(
                _read(args.image),
                image_name=args.image.name,
                sums_text=sums,
                expected_prefix=args.expect_pubkey_prefix,
                resident=args.resident,
                resident_size=args.resident_size,
                guest=args.guest,
                guest_size=args.guest_size,
                guest_filesystem=args.guest_filesystem,
                guest_sha256=args.guest_sha256,
                deleting=args.deleting,
                deleting_spiffs_link=getattr(args, "deleting_spiffs_link", None),
                deleted=args.deleted,
                identity_source=identity_source,
            )
        case ("image", "compare"):
            if args.resident is None:
                for flag, value in (
                    ("--resident-size", args.resident_size),
                    ("--guest", args.guest),
                    ("--expect-boot-b", args.expect_boot_b),
                ):
                    if value is not None:
                        raise _UsageError(f"{flag} needs --resident")
            for flag, value in (
                ("--guest-size", args.guest_size),
                ("--guest-filesystem", args.guest_filesystem),
            ):
                if value is not None and args.guest is None:
                    raise _UsageError(f"{flag} needs --guest")
            if args.guest is not None and args.guest == args.resident:
                raise _UsageError("--guest and --resident must name different partitions")
            context = None
            if args.resident is not None:
                context = image.CompareContext(
                    resident=args.resident,
                    resident_size=args.resident_size,
                    guest=args.guest,
                    guest_size=args.guest_size,
                    guest_filesystem=args.guest_filesystem,
                )
            return image.compare(
                _read(args.first), _read(args.second), context, expect_boot_b=args.expect_boot_b
            )
        case ("image", "compare-unallocated"):
            return unallocated.compare_unallocated(
                _read(args.older), _read(args.newer), args.expect_erased
            )
        case ("image", "extract-spiffs"):
            try:
                report = transplant.extract(_read(args.image), args.partition, args.output)
            except transplant.TransplantError as error:
                if error.usage:
                    raise _UsageError(str(error)) from error
                return {"version": 1, "error": str(error), "passed": False}
            return report | {"passed": True}
        case ("spiffs", "verify"):
            try:
                return transplant.verify_volume(
                    _read(args.volume), _read(args.against), args.partition, args.expect_size
                )
            except transplant.TransplantError as error:
                if error.usage:
                    raise _UsageError(str(error)) from error
                return {"version": 1, "error": str(error), "passed": False}
        case ("spiffs", "pack"):
            try:
                report = spiffsgen.pack(args.spiffsgen, args.source, args.size, args.output)
            except spiffsgen.SpiffsgenUsageError as error:
                raise _UsageError(str(error)) from error
            except spiffsgen.SpiffsgenError as error:
                return {"version": 1, "error": str(error), "passed": False}
            return report | {"passed": True}
        case ("table", "show"):
            return _table_report(_read(args.file))
        case ("slot", "plan" | "verify-write"):
            request = slot.SlotRequest(
                args.label, args.subtype, args.offset, args.size, args.artifact_sha256
            )
            artifact = _read(args.artifact)
            if args.command == "plan":
                return slot.plan(_read(args.prewrite), artifact, request)
            return slot.verify_write(_read(args.prewrite), _read(args.postwrite), artifact, request)
        case ("region", "plan" | "verify-erase"):
            if len({args.guest, args.resident, args.guest_app}) != 3:
                raise _UsageError(
                    "--guest, --resident and --guest-app must be different partitions"
                )
            if _same_file(args.source, args.preerase):
                raise _UsageError("SOURCE and PREERASE must be different reads")
            regions = reclaim.RegionRequest(
                args.resident,
                args.resident_size,
                args.guest,
                args.guest_size,
                args.guest_app,
                args.guest_artifact_sha256,
            )
            artifact = _read(args.guest_artifact)
            if args.command == "plan":
                return reclaim.plan(_read(args.source), _read(args.preerase), artifact, regions)
            if _same_file(args.preerase, args.posterase):
                raise _UsageError("POSTERASE must be a new read, not PREERASE")
            return reclaim.verify_erase(
                _read(args.source), _read(args.preerase), _read(args.posterase), artifact, regions
            )
    raise _UsageError(f"unknown command {args.group} {args.command}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.group in library_cli.GROUPS:
        return library_cli.run(args)
    try:
        report = _dispatch(args)
    except _UsageError as error:
        print(f"usage: {error}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as error:  # a bug or an input we did not anticipate: fail closed, briefly
        print(f"error: internal error ({type(error).__name__}): {error}", file=sys.stderr)
        return EXIT_CHECK_FAILED
    print(json.dumps(report, indent=2))
    _summarize(report)
    return EXIT_OK if report["passed"] else EXIT_CHECK_FAILED


if __name__ == "__main__":
    sys.exit(main())
