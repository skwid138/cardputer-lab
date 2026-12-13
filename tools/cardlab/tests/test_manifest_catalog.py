"""The committed manifest agrees with the merged firmware catalog and its inspector results.

The catalog (``docs/ecosystem/firmware-compatibility.md``) is the reviewed source of every class
under policy A2; the manifest must not drift from it. To stay robust without parsing prose:
- the class and level vocabularies are the catalog's definition tables: each bold name, spelled
  in lower case with hyphens, is the manifest's value, in the same order, and the classes whose
  "In the daily-use library?" cell starts with "Yes" are exactly the manifest's daily-use classes;
- a catalog row is found by the pinned SHA-256 prefix in its first cell (exactly one row);
- only the leading bold class and the leading validation level of a row are read;
- a compatible-with-conditions entry's conditions must equal the catalog's text after the class,
  split at "; ", word for word and in number, so an added, dropped, merged or reworded condition
  fails (a catalog condition must therefore not itself contain "; ");
- the binary facts (size, asset, format, app slot, data partitions) come from the inspector's
  JSON (``research/firmware-catalog/results/images.json``), not from the table.
A change to the table's columns or to these conventions fails here rather than passing quietly.
The hardware-validation scope is prose and is cross-checked by hand.
"""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from cardlab import launcher
from cardlab.manifest import (
    CLASSES,
    DAILY_USE_CLASSES,
    HELD_OUT,
    VALIDATION_LEVELS,
    Firmware,
    Manifest,
    load,
)

from firmware_builders import MANIFEST_SOURCE, entry, manifest, merged_blob, sha256, write_manifest

REPO = MANIFEST_SOURCE.parents[1]
CATALOG = REPO / "docs" / "ecosystem" / "firmware-compatibility.md"
IMAGES = REPO / "research" / "firmware-catalog" / "results" / "images.json"

COLUMNS = [
    "Firmware · version · asset (SHA-256 prefix)",
    "Install beside the resident",
    "Finds its data",
    "Formats",
    "Other hazards",
    "Class and conditions",
    "Validation",
]
LEVELS = {
    "Source-assessed": "source-assessed",
    "Binary-inspected": "binary-inspected",
    "Hardware-validated": "hardware-validated",
}
CLASS_HEADER = "| Class | Meaning | In the daily-use library? |"
_CLASS_CELL = re.compile(r"\*\*(?P<name>[^*]+)\*\*(?P<rest>.*)")
_LEVEL_CELL = re.compile(r"\**(?P<name>Source-assessed|Binary-inspected|Hardware-validated)\b")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _definitions(text: str, header: str) -> list[list[str]]:
    """The rows of the catalog's definition table that starts with ``header``."""
    lines = text.splitlines()
    start = lines.index(header)
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append(_cells(line))
    assert rows, f"the definition table {header!r} is empty"
    return rows


def _value(cell: str) -> str:
    """The bold name a definition row starts with, as the manifest spells it: Compatible with
    conditions is compatible-with-conditions. Text after the bold name, such as "(scope)", is
    not part of it."""
    name = re.match(r"\*\*(?P<name>[^*]+)\*\*", cell)
    assert name is not None, f"no bold name in {cell!r}"
    return name["name"].lower().replace(" ", "-")


@cache
def catalog_classes() -> dict[str, str]:
    """Each class the catalog defines, as its rows write it (bold), and as the manifest does."""
    text = CATALOG.read_text(encoding="utf-8")
    rows = _definitions(text, CLASS_HEADER)
    return {row[0].strip("*"): _value(row[0]) for row in rows}


def taxonomy_problems(text: str) -> list[str]:
    """Every way the catalog's class and level definitions differ from the manifest's."""
    problems = []
    classes = _definitions(text, CLASS_HEADER)
    defined = [_value(row[0]) for row in classes]
    if defined != list(CLASSES):
        problems.append(f"classes: catalog {defined}, manifest {list(CLASSES)}")
    daily = [_value(row[0]) for row in classes if row[2].startswith("Yes")]
    if daily != list(DAILY_USE_CLASSES):
        problems.append(f"daily-use classes: catalog {daily}, manifest {list(DAILY_USE_CLASSES)}")
    levels = [_value(row[0]) for row in _definitions(text, "| Level | Meaning |")]
    if ["none", *levels] != list(VALIDATION_LEVELS):
        problems.append(f"levels: catalog {levels}, manifest {list(VALIDATION_LEVELS)}")
    return problems


def test_the_catalogs_classes_and_levels_are_the_manifests() -> None:
    assert taxonomy_problems(CATALOG.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        # A class the catalog defines and the manifest doesn't know.
        (
            "| **Incompatible** | Automatic",
            "| **Quarantined** | Synthetic | No |\n| **Incompatible** | Automatic",
            "classes:",
        ),
        # The daily-use column flipped for a class.
        ("| Yes, at that exact asset |", "| No |", "daily-use classes:"),
        # A level renamed.
        ("| **Binary-inspected** |", "| **Image-inspected** |", "levels:"),
    ],
)
def test_the_taxonomy_check_catches_a_catalog_that_disagrees(
    old: str, new: str, expected: str
) -> None:
    text = CATALOG.read_text(encoding="utf-8")
    assert text.count(old) == 1
    problems = taxonomy_problems(text.replace(old, new))
    assert [p[: len(expected)] for p in problems] == [expected], problems


def guest_table() -> list[list[str]]:
    lines = CATALOG.read_text(encoding="utf-8").splitlines()
    start = lines.index("## Guest catalog under the resident layout")
    header = next(i for i in range(start, len(lines)) if lines[i].startswith("| Firmware"))
    assert _cells(lines[header]) == COLUMNS, "the guest table's columns changed; update this test"
    rows = []
    for line in lines[header + 2 :]:
        if not line.startswith("|"):
            break
        cells = _cells(line)
        assert len(cells) == len(COLUMNS), f"a guest-table row has {len(cells)} cells: {line}"
        rows.append(cells)
    assert rows, "the guest table is empty"
    return rows


def catalog_row(firmware: Firmware, rows: list[list[str]]) -> list[str] | None:
    """The one row naming this asset's SHA-256 prefix, or None when the catalog doesn't rate it."""
    prefix = f"`{firmware.source.sha256[:8]}`"
    matches = [row for row in rows if prefix in row[0]]
    assert len(matches) <= 1, f"{firmware.key}: {len(matches)} catalog rows name {prefix}"
    return matches[0] if matches else None


def class_disagreements(manifest: Manifest, rows: list[list[str]]) -> list[str]:
    """Every guest whose class, conditions or validation level differ from its catalog row."""
    problems = []
    for guest in (f for f in manifest.firmware if manifest.role(f) == "guest"):
        assert guest.assessment is not None
        klass, level = guest.assessment.compatibility_class, guest.assessment.validation
        row = catalog_row(guest, rows)
        if row is None:
            # "Unassessed: anything not rated here at that exact asset."
            if (klass, level) != ("unassessed", "none"):
                problems.append(f"{guest.key}: no catalog row, so it must be unassessed")
            continue
        cell = _CLASS_CELL.match(row[5])
        if cell is None:
            problems.append(f"{guest.key}: no bold class in {row[5]!r}")
            continue
        if catalog_classes().get(cell["name"]) != klass:
            problems.append(f"{guest.key}: class {klass}, catalog {cell['name']}")
        elif klass == "compatible-with-conditions":
            named = cell["rest"].removeprefix(": ").split("; ")
            if not cell["rest"].startswith(": ") or named != list(guest.assessment.conditions):
                problems.append(f"{guest.key}: conditions differ from {cell['rest']!r}")
        elif klass == "compatible" and cell["rest"]:
            problems.append(f"{guest.key}: the catalog adds {cell['rest']!r}")
        found = _LEVEL_CELL.match(row[6])
        if found is None or LEVELS[found["name"]] != level:
            problems.append(f"{guest.key}: validation {level}, catalog {row[6][:40]!r}")
    return problems


@pytest.fixture(scope="module")
def committed() -> Manifest:
    return load(MANIFEST_SOURCE)


@pytest.fixture(scope="module")
def images() -> dict[str, dict[str, Any]]:
    document = json.loads(IMAGES.read_text(encoding="utf-8"))
    return {image["sha256"]: image for image in document["images"]}


def test_every_guest_class_and_level_agrees_with_the_catalog(committed: Manifest) -> None:
    assert any(committed.role(f) == "guest" for f in committed.firmware)
    assert class_disagreements(committed, guest_table()) == []


def row_problems(rows: list[list[str]]) -> list[str]:
    """Every guest-table row, in the manifest or not, without a defined class and level, or held
    out yet hardware-validated. The resident's row and a "Not available" row rate no guest."""
    problems = []
    for row in rows:
        if row[5] == "Resident" or row[0].startswith("*Not available:*"):
            continue
        cell, level = _CLASS_CELL.match(row[5]), _LEVEL_CELL.match(row[6])
        klass = catalog_classes().get(cell["name"]) if cell else None
        if klass not in CLASSES or level is None:
            problems.append(f"{row[0][:40]}: no defined class and level in {row[5][:40]!r}")
        elif klass == HELD_OUT and LEVELS[level["name"]] == "hardware-validated":
            problems.append(f"{row[0][:40]}: held out, so never hardware-validated")
    return problems


def test_every_guest_row_has_a_defined_class_and_level() -> None:
    assert row_problems(guest_table()) == []


@pytest.mark.parametrize(
    ("cell", "level", "expected"),
    [
        ("**Held out**: open question", "Binary-inspected", []),
        ("**Held out**", "**Hardware-validated**: one run", ["held out, so never"]),
        ("**Held-out**", "Binary-inspected", ["no defined class"]),
        ("**Compatible**", "Inspected", ["no defined class"]),
    ],
)
def test_the_row_check_catches_an_undefined_class_or_a_validated_hold(
    cell: str, level: str, expected: list[str]
) -> None:
    problems = row_problems([["**Guest** (`00000000`)", "", "", "", "", cell, level]])
    found = [p.removeprefix("**Guest** (`00000000`): ") for p in problems]
    assert [f[: len(e)] for f, e in zip(found, expected, strict=True)] == expected


MESHTASTIC_2_7_26 = "`fcac1774`"  # the ADV factory.bin inside the release zip; not a manifest pin


def test_meshtastic_2_7_26_is_held_out() -> None:
    """Owner direction (2026-12-11): a runtime-unverified candidate, outside the daily-use library
    until a first run in a disposable test configuration. An inspection is not admission."""
    [row] = [r for r in guest_table() if MESHTASTIC_2_7_26 in r[0]]
    cell, level = _CLASS_CELL.match(row[5]), _LEVEL_CELL.match(row[6])
    assert cell is not None
    assert level is not None
    assert (cell["name"], level["name"]) == ("Held out", "Binary-inspected")


BIT_PIRATE_CONDITION = "never use its USB mass-storage mode (it hands the raw SD card to the host)"


BRUCE_SHA256 = "e0a06966e601fecdb78470168b423690392f5ca14502a703588d4d14d0722033"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        # A dropped explanation, i.e. a reworded condition.
        (
            BIT_PIRATE_CONDITION,
            "never use its USB mass-storage mode",
            "bit-pirate@v1.8: conditions",
        ),
        # An extra condition the catalog doesn't name.
        (
            f'"{BIT_PIRATE_CONDITION}",',
            f'"{BIT_PIRATE_CONDITION}", "never use its web terminal",',
            "bit-pirate@v1.8: conditions",
        ),
        (
            'validation = "binary-inspected"',
            'validation = "source-assessed"',
            "bruce@1.16.1: validation",
        ),
        # A pinned asset the catalog doesn't rate must be unassessed.
        (BRUCE_SHA256, "f" * 64, "bruce@1.16.1: no catalog row"),
    ],
)
def test_the_drift_check_catches_a_manifest_that_disagrees(
    tmp_path: Path, old: str, new: str, expected: str
) -> None:
    text = MANIFEST_SOURCE.read_text(encoding="utf-8")
    assert text.count(old) >= 1
    path = tmp_path / "firmware.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    problems = class_disagreements(load(path), guest_table())
    assert any(p.startswith(expected) for p in problems), problems


def test_the_drift_check_catches_merged_conditions(tmp_path: Path) -> None:
    """Two catalog conditions written as one manifest condition would print one CONDITION line."""
    text = MANIFEST_SOURCE.read_text(encoding="utf-8")
    old = (
        '"no Bruce radio features while the Cap LoRa is attached",\n'
        '  "never use Mass Storage, and never choose it as the startup app",'
    )
    assert text.count(old) == 1
    merged = (
        '"no Bruce radio features while the Cap LoRa is attached; never use Mass Storage, and '
        'never choose it as the startup app",'
    )
    path = tmp_path / "firmware.toml"
    path.write_text(text.replace(old, merged), encoding="utf-8")
    problems = class_disagreements(load(path), guest_table())
    assert [p.split(":")[0] for p in problems] == ["bruce@1.16.1"]


@pytest.mark.parametrize(
    ("cell", "level", "expected"),
    [
        ("**Compatible**", "Binary-inspected", []),
        ("**Compatible**: never do X", "Binary-inspected", ["guest@v1.0: the catalog adds"]),
        ("**Compatible**", "Source-assessed", ["guest@v1.0: validation"]),
        ("Compatible", "Binary-inspected", ["guest@v1.0: no bold class"]),
    ],
)
def test_the_drift_check_on_a_compatible_guest(
    tmp_path: Path, cell: str, level: str, expected: list[str]
) -> None:
    """No committed guest is plain compatible, so this branch is tested on a synthetic row."""
    blob = merged_blob()
    path = write_manifest(tmp_path, manifest([entry("guest", blob)]))
    rows = [[f"**Guest** · `guest.bin` (`{sha256(blob)[:8]}`)", "", "", "", "", cell, level]]
    problems = class_disagreements(load(path), rows)
    assert [p[: len(e)] for p, e in zip(problems, expected, strict=True)] == expected


def test_the_drift_check_catches_a_wrong_class(tmp_path: Path) -> None:
    """Bit Pirate rated compatible (no conditions) would contradict the catalog."""
    text = MANIFEST_SOURCE.read_text(encoding="utf-8")
    block = text[text.index('id = "bit-pirate"') :]
    start = block.index('class = "compatible-with-conditions"')
    end = block.index('validation = "hardware-validated"')
    path = tmp_path / "firmware.toml"
    path.write_text(text.replace(block[start:end], 'class = "compatible"\n', 1), encoding="utf-8")
    problems = class_disagreements(load(path), guest_table())
    assert problems == ["bit-pirate@v1.8: class compatible, catalog Compatible with conditions"]


def test_the_resident_and_launcher_are_the_catalogs(committed: Manifest) -> None:
    resident = committed.select(committed.layout.resident)
    row = catalog_row(resident, guest_table())
    assert row is not None
    assert row[5] == "Resident"
    assert resident.source.asset in row[0]
    launcher_entry = committed.select(committed.layout.launcher)
    text = CATALOG.read_text(encoding="utf-8")
    section = text[text.index("## The assessed layout") : text.index("## What makes a guest")]
    assert f"`{launcher_entry.source.asset}`" in section
    assert f"`{launcher_entry.source.sha256[:8]}" in section


def test_binary_facts_agree_with_the_inspector_results(
    committed: Manifest, images: dict[str, dict[str, Any]]
) -> None:
    for firmware in committed.firmware:
        image = images.get(firmware.source.sha256)
        assert image is not None, f"{firmware.key}: its pinned digest is not in images.json"
        assert (image["file"], image["size"], image["kind"]) == (
            firmware.source.asset,
            firmware.source.size,
            firmware.format,
        ), firmware.key
        if firmware.install is None:
            continue  # Launcher: flashed over USB, never installed from SD
        plan = image["launcher"]
        assert int(plan["app_slot"], 16) == firmware.install.app_slot, firmware.key
        derived = [
            (d["label"], launcher.subtype_of(d["subtype"]), int(d["size"], 16))
            for d in plan["data"]
        ]
        declared = [(d.label, d.subtype, d.size) for d in firmware.install.data]
        assert derived == declared, firmware.key
