"""cardlab command line. Follows the owner's script conventions:

- ``-h/--help`` prints usage to stdout and exits 0;
- results are JSON on stdout with a top-level ``"version": 1``; a short human summary
  goes to stderr;
- exit codes: 0 all checks passed, 1 a check failed or an internal error occurred,
  2 usage error or unreadable input;
- every command is read-only.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from cardlab import image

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
            "and a short public-key prefix)."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    verify.add_argument("image", type=Path, help="full flash image (e.g. an 8 MiB read)")
    verify.add_argument("--sha256sums", type=Path, help="checksum file listing the image")
    verify.add_argument(
        "--expect-pubkey-prefix",
        type=_hex_prefix,
        help="public-key prefix shown on the device; fails if the image's differs",
    )

    compare = commands.add_parser(
        "compare",
        help="compare two reads of the same device",
        description=(
            "Report which regions differ. Passes only when both images pass verify on their "
            "own, are complete 8 MiB reads, have identical bootloader, partition table, apps "
            "and boot slot, and hold the same MeshCore identity. Messages, contacts and prefs "
            "may differ."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    compare.add_argument("first", type=Path)
    compare.add_argument("second", type=Path)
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "verify":
            sums = _read_text(args.sha256sums) if args.sha256sums else None
            report = image.verify(
                _read(args.image),
                image_name=args.image.name,
                sums_text=sums,
                expected_prefix=args.expect_pubkey_prefix,
            )
        else:
            report = image.compare(_read(args.first), _read(args.second))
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
