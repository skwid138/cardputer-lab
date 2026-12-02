"""Inspect ESP32-S3 firmware release images as data, and plan their M5Launcher 3.0.0 SD install.

Research helper for the firmware compatibility catalog (#6, #9). Standard library only.
It never executes, flashes or modifies an image; it only reads bytes.

For each image it reports:
- size, SHA-256, merged (partition table at 0x8000) or app-only;
- the embedded partition table and the ESP-IDF app description (chip, IDF version);
- the app size and the data partitions M5Launcher 3.0.0 would create, using Launcher's own rules;
- whether the install fits beside the resident layout without Launcher's layout menu, and where
  every SPIFFS-subtype partition would land relative to the resident `mcdata`.

The Launcher rules mirrored here (bmorcelli/Launcher 3.0.0, 4b06de691df15b0fe6a9f09f56d1d107bbf32b12):
- merged iff bytes 0x8000..0x8002 are AA 50 01; the app entry is the first app entry with subtype
  factory, ota_0 or test (src/sd_functions.cpp updateFromSD);
- the app size is the measured image when it fits in the file, else the file tail
  (measureSdEspImage, effectiveSdAppSize); the app slot is that size rounded up to 64 KiB;
- SPIFFS/LittleFS entries: an empty label becomes `spiffs`; an empty payload (first 16 bytes all
  0xFF or all 0x00, or past the end of the file) with a declared size <= 0x500000 gets 0x70000;
  otherwise a non-`spiffs` label declared larger than 0x70000 keeps its size; otherwise a declared
  size > 0x500000 means "use remaining space"; otherwise 0x70000;
- FAT entries: `sys`/`system` take their payload size, every other label the default 0x70000;
- an existing data partition with the same label is reused (SPIFFS/LittleFS: same subtype, any
  size; FAT: same subtype and at least the requested size), never erased;
- free space is allocated first-fit from the lowest offset (launcherPartitionFindFreeRange);
- data entries are placed fixed-size SPIFFS/LittleFS first, then FAT, then "use remaining" entries,
  which drop a same-label entry (without erasing it) and take the largest free range;
- the install tries app-then-data, then data-then-app; if neither fits, Launcher shows its layout
  menu (partition_install_layout.cpp launcherSelectInstallLayout).
The layout menu itself is reported, not emulated.

Usage:
    python3 -I research/firmware-catalog/inspect_images.py IMAGE [IMAGE ...]
Prints one JSON document ("version": 1) on stdout. Exit codes: 0 ok, 2 usage or unreadable input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

SPIFFS_DEFAULT = 0x70000
FAT_DEFAULT = 0x70000
SPIFFS_THRESHOLD = 0x500000  # Cardputer build flag LAUNCHER_DEFAULT_SPIFFS_THRESHOLD
APP_ALIGN = 0x10000
SECTOR = 0x1000
FLASH_SIZE = 0x800000
TABLE_END = 0x9000

APP_SUBTYPES = {0x00: 'factory', 0x20: 'test', **{0x10 + i: f'ota_{i}' for i in range(16)}}
DATA_SUBTYPES = {
    0x00: 'ota', 0x01: 'phy', 0x02: 'nvs', 0x03: 'coredump', 0x04: 'nvs_keys', 0x05: 'efuse',
    0x06: 'undefined', 0x80: 'esphttpd', 0x81: 'fat', 0x82: 'spiffs', 0x83: 'littlefs',
}
FLASH_SIZES = {0: '1MB', 1: '2MB', 2: '4MB', 3: '8MB', 4: '16MB', 5: '32MB'}
CHIPS = {0: 'esp32', 2: 'esp32s2', 5: 'esp32c3', 9: 'esp32s3', 12: 'esp32c2', 13: 'esp32c6'}

# The resident layout after the migration (docs/guides/m5launcher-migration.md): Launcher 3.0.0's
# own entries, MeshCore in ota_0, and its renamed data partition `mcdata`.
# (label, type, subtype, offset, size); type 0 = app, 1 = data.
RESIDENT_LAYOUT = [
    ('nvs', 1, 0x02, 0x9000, 0x5000),
    ('otadata', 1, 0x00, 0xE000, 0x2000),
    ('app0', 0, 0x20, 0x10000, 0x150000),
    ('coredump', 1, 0x03, 0x160000, 0x10000),
    ('meshco', 0, 0x10, 0x170000, 0x170000),
    ('mcdata', 1, 0x82, 0x2E0000, 0x70000),
]
# After a guest that declared `spiffs` was deleted: Launcher never deletes `spiffs`, and
# compaction moves it down next to `mcdata` (app_registry.cpp launcherDeleteAppByLabel).
LATER_GUEST_LAYOUT = [*RESIDENT_LAYOUT, ('spiffs', 1, 0x82, 0x350000, 0x70000)]
RESIDENT_LABEL = 'mcdata'


def align(value: int, alignment: int) -> int:
    return (value + alignment - 1) & ~(alignment - 1)


def measure_image(data: bytes, off: int) -> dict | None:
    """ESP image header walk, as Launcher's measureSdEspImage does it."""
    if off + 24 > len(data) or data[off] != 0xE9:
        return None
    seg_count = data[off + 1]
    flash_byte = data[off + 3]
    chip_id = struct.unpack_from('<H', data, off + 12)[0]
    hash_appended = data[off + 23]
    cursor = off + 24
    first_seg = None
    for _ in range(seg_count):
        if cursor + 8 > len(data):
            return None
        size = struct.unpack_from('<I', data, cursor + 4)[0]
        if first_seg is None:
            first_seg = cursor + 8
        cursor += 8 + size
        if cursor > len(data):
            return None
    end = align(cursor, 16) + 1
    if hash_appended:
        end += 32
    end = align(end, 16)
    desc = None
    if first_seg is not None and first_seg + 144 <= len(data):
        if struct.unpack_from('<I', data, first_seg)[0] == 0xABCD5432:

            def text(o: int, n: int) -> str:
                return data[first_seg + o : first_seg + o + n].split(b'\0')[0].decode('ascii', 'replace')

            desc = {'version': text(16, 32), 'project_name': text(48, 32), 'idf_ver': text(112, 32)}
    return {
        'measured_size': end - off,
        'chip': CHIPS.get(chip_id, chip_id),
        'header_flash_size': FLASH_SIZES.get(flash_byte >> 4, flash_byte >> 4),
        'hash_appended': bool(hash_appended),
        'app_desc': desc,
    }


def payload_empty(data: bytes, off: int) -> bool:
    if off == 0 or len(data) <= off:
        return True
    head = data[off : off + 16]
    return all(b == 0xFF for b in head) or all(b == 0 for b in head)


def parse_table(data: bytes) -> list[tuple[str, int, int, int, int]]:
    entries = []
    for i in range(0, 0xC00, 32):
        raw = data[0x8000 + i : 0x8000 + i + 32]
        if raw[:2] != b'\xaa\x50':
            break
        ptype, subtype = raw[2], raw[3]
        offset, size = struct.unpack_from('<II', raw, 4)
        label = raw[12:28].split(b'\0')[0].decode('ascii', 'replace')
        entries.append((label, ptype, subtype, offset, size))
    return entries


def describe(entry: tuple[str, int, int, int, int]) -> dict:
    label, ptype, subtype, offset, size = entry
    names = APP_SUBTYPES if ptype == 0 else DATA_SUBTYPES
    return {
        'label': label,
        'type': {0: 'app', 1: 'data'}.get(ptype, ptype),
        'subtype': names.get(subtype, hex(subtype)),
        'offset': hex(offset),
        'size': hex(size),
    }


def launcher_data_plan(data: bytes, table: list) -> list[dict]:
    """Data partitions Launcher would create or reuse, in table order (sd_functions.cpp)."""
    plan = []
    for label, ptype, subtype, offset, declared in table:
        if ptype != 1:
            continue
        if subtype in (0x82, 0x83):
            label = label or 'spiffs'
            empty = payload_empty(data, offset)
            if empty and declared <= SPIFFS_THRESHOLD:
                size: int | str = SPIFFS_DEFAULT
            elif label != 'spiffs' and declared > SPIFFS_DEFAULT:
                size = declared
            elif declared > SPIFFS_THRESHOLD:
                size = 'use-remaining'
            else:
                size = SPIFFS_DEFAULT
            plan.append({'label': label, 'subtype': subtype, 'size': size, 'payload': not empty})
        elif subtype == 0x81:
            available = len(data) - offset if offset and len(data) > offset else 0
            if label in ('sys', 'system'):
                size = min(declared, available) or FAT_DEFAULT
            else:
                size = FAT_DEFAULT
            plan.append({'label': label, 'subtype': subtype, 'size': size, 'payload': available > 0})
    return plan


def free_ranges(layout: list) -> list[tuple[int, int]]:
    ranges, cursor = [], TABLE_END
    for _, _, _, offset, size in sorted(layout, key=lambda e: e[3]):
        if offset > cursor:
            ranges.append((cursor, offset - cursor))
        cursor = max(cursor, offset + size)
    if FLASH_SIZE > cursor:
        ranges.append((cursor, FLASH_SIZE - cursor))
    return ranges


def first_fit(layout: list, size: int, alignment: int) -> int | None:
    for start, length in free_ranges(layout):
        aligned = align(start, alignment)
        if length >= aligned - start and length - (aligned - start) >= size:
            return aligned
    return None


def try_install(layout: list, app_slot: int, data_plan: list, app_first: bool) -> tuple[list, str] | None:
    layout = list(layout)
    ota_index = sum(1 for e in layout if e[1] == 0 and 0x10 <= e[2] < 0x20)

    def add_app() -> bool:
        off = first_fit(layout, app_slot, APP_ALIGN)
        if off is None:
            return False
        layout.append(('guest', 0, 0x10 + ota_index, off, app_slot))
        return True

    def add_data() -> bool:
        # launcherPrepareInstallDataPartitions: fixed-size SPIFFS/LittleFS, then FAT, then
        # "use remaining" entries, which replace a same-label entry (without erasing it) and
        # take the largest free range.
        fixed = [dp for dp in data_plan if dp['subtype'] != 0x81 and dp['size'] != 'use-remaining']
        fat = [dp for dp in data_plan if dp['subtype'] == 0x81]
        remaining = [dp for dp in data_plan if dp['size'] == 'use-remaining']
        for dp in fixed + fat:
            existing = next((e for e in layout if e[0] == dp['label']), None)
            if existing:
                if existing[1] != 1 or existing[2] != dp['subtype']:
                    return False  # "Partition X is incompatible" / "too small or incompatible"
                if dp['subtype'] == 0x81 and existing[4] < dp['size']:
                    return False
                continue
            off = first_fit(layout, align(dp['size'], SECTOR), SECTOR)
            if off is None:
                return False
            layout.append((dp['label'], 1, dp['subtype'], off, align(dp['size'], SECTOR)))
        for dp in remaining:
            existing = next((e for e in layout if e[0] == dp['label']), None)
            if existing:
                if existing[1] != 1 or existing[2] != dp['subtype']:
                    return False
                layout.remove(existing)
            ranges = [(align(s, SECTOR), (n - (align(s, SECTOR) - s)) & ~(SECTOR - 1)) for s, n in free_ranges(layout)]
            best = max(ranges, key=lambda r: r[1], default=(0, 0))
            if best[1] == 0:
                return False
            layout.append((dp['label'], 1, dp['subtype'], best[0], best[1]))
        return True

    steps = (add_app, add_data) if app_first else (add_data, add_app)
    if all(step() for step in steps):
        return sorted(layout, key=lambda e: e[3]), 'app-then-data' if app_first else 'data-then-app'
    return None


def plan_beside_resident(layout: list, app_slot: int, data_plan: list) -> dict:
    result = try_install(layout, app_slot, data_plan, True) or try_install(layout, app_slot, data_plan, False)
    free = sum(length for _, length in free_ranges(layout))
    needed = app_slot + sum(
        dp['size'] for dp in data_plan
        if isinstance(dp['size'], int) and not any(e[0] == dp['label'] for e in layout)
    )
    out: dict = {'free': hex(free), 'needed': hex(needed)}
    if result is None:
        out['outcome'] = 'layout-menu'
        return out
    new_layout, order = result
    spiffs = [e for e in new_layout if e[1] == 1 and e[2] == 0x82]
    out['outcome'] = 'fits'
    out['order'] = order
    out['resident_still_first_spiffs'] = bool(spiffs) and spiffs[0][0] == RESIDENT_LABEL
    out['created'] = [describe(e) for e in new_layout if e not in layout]
    return out


def inspect(path: Path) -> dict:
    data = path.read_bytes()
    out: dict = {
        'file': path.name,
        'size': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
    }
    merged = data[0x8000:0x8003] == b'\xaa\x50\x01'
    table = parse_table(data) if merged else []
    if merged:
        out['kind'] = 'merged'
        out['table'] = [describe(e) for e in table]
        app = next((e for e in table if e[1] == 0 and e[2] in (0x00, 0x10, 0x20)), None)
        if app is None:
            out['launcher'] = {'error': 'no factory/ota_0/test app entry'}
            return out
        app_off, declared = app[3], app[4]
        app_size = len(data) - app_off if len(data) < app_off + declared else declared
        nvs = next((e for e in table if e[1] == 1 and e[2] == 0x02), None)
        if nvs:
            region = data[nvs[3] : nvs[3] + nvs[4]]
            out['nvs_region'] = 'absent' if not region else ('erased' if set(region) == {0xFF} else 'content')
    elif data[:1] == b'\xe9':
        out['kind'] = 'app-only'
        app_off, app_size = 0, len(data)
    else:
        out['kind'] = 'unknown'
        return out
    img = measure_image(data, app_off)
    out['app'] = img
    if img and img['measured_size'] < app_size and app_off + img['measured_size'] <= len(data):
        app_size = img['measured_size']
    app_slot = align(app_size, APP_ALIGN)
    data_plan = launcher_data_plan(data, table)
    out['launcher'] = {
        # Launcher installs exactly one app; any other app entries in the image are dropped.
        'apps_not_installed': [e[0] for e in table if e[1] == 0 and e[3] != app_off],
        'app_offset_in_image': hex(app_off),
        'app_size': hex(app_size),
        'app_slot': hex(app_slot),
        'data': [
            {
                'label': dp['label'],
                'subtype': DATA_SUBTYPES[dp['subtype']],
                'size': dp['size'] if isinstance(dp['size'], str) else hex(dp['size']),
                'payload_copied': dp['payload'],
            }
            for dp in data_plan
        ],
        'first_guest': plan_beside_resident(RESIDENT_LAYOUT, app_slot, data_plan),
        'later_guest': plan_beside_resident(LATER_GUEST_LAYOUT, app_slot, data_plan),
    }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('images', nargs='+', type=Path)
    args = parser.parse_args(argv)
    results = []
    for path in args.images:
        try:
            results.append(inspect(path))
        except OSError as exc:
            print(f'cannot read {path}: {exc}', file=sys.stderr)
            return 2
    json.dump({'version': 1, 'images': results}, sys.stdout, indent=1)
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
