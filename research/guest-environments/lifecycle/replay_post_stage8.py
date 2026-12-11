"""Replay Launcher 3.0.0 placement for a guest swap sequence on the post-Stage-8 layout.

Research scratch script (2026-12-10). Reads image bytes only; writes JSON to stdout.
Reuses, read-only, the repository's own Launcher emulation:
- research/firmware-catalog/inspect_images.py (install sizing and first-fit placement, 4b06de6 rules);
- tools/cardlab/src/cardlab/image.py _compacted_offsets (delete compaction, 4b06de6 rules).
Delete semantics mirrored from Launcher 3.0.0 app_registry.cpp:404-500: the app and its linked
non-`spiffs` data partitions are erased; `spiffs` always survives; everything compacts.

Usage: python3 -I -B replay_post_stage8.py REPO MESHTASTIC_FACTORY_BIN BITPIRATE_BIN

Refactored 2026-12-10 (after the unchanged original was committed) into `replay()`, so
tests can run it on synthetic images; the CLI output is unchanged. `normalize_ota=True`
also applies Launcher's OTA renumbering after a delete (normalizeOtaSubtypes,
app_registry.cpp:138-144, 482 @ 4b06de6), which the original omits: offsets are the same,
only app subtypes differ.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


def load(repo: Path):
    spec = importlib.util.spec_from_file_location('inspect_images', repo / 'research/firmware-catalog/inspect_images.py')
    ii = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ii)
    sys.path.insert(0, str(repo / 'tools/cardlab/src'))
    from cardlab import image as cl_image  # noqa: E402
    from cardlab.partitions import Partition  # noqa: E402
    return ii, cl_image, Partition


def h(v):
    return hex(v) if isinstance(v, int) else v


def show(layout):
    return [
        {'label': l, 'type': 'app' if t == 0 else 'data', 'subtype': hex(s), 'offset': hex(o), 'size': hex(z), 'end': hex(o + z)}
        for l, t, s, o, z in sorted(layout, key=lambda e: e[3])
    ]


def replay(repo: Path, mt_path: Path, bp_path: Path, normalize_ota: bool = False) -> dict:
    ii, cl_image, Partition = load(repo)

    def plan(path: Path):
        info = ii.inspect(path)
        L = info['launcher']
        app_slot = int(L['app_slot'], 16)
        data = ii.launcher_data_plan(path.read_bytes(), ii.parse_table(path.read_bytes()))
        return info, app_slot, data

    def compact(layout):
        parts = [Partition(t, s, o, z, l, 0) for l, t, s, o, z in layout]
        moved = cl_image._compacted_offsets(parts, ii.FLASH_SIZE)
        if moved is None:
            return None, []
        out, moves = [], []
        for l, t, s, o, z in layout:
            n = moved[o]
            out.append((l, t, s, n, z))
            if n != o:
                moves.append({'label': l, 'from': hex(o), 'to': hex(n), 'size': hex(z), 'overlaps_source': n + z > o})
        return out, moves

    def delete(layout, app_label, linked_data=None):
        # Launcher erases the app and its linked data unless the link is `spiffs`.
        erase = {app_label}
        if linked_data and linked_data != 'spiffs':
            erase.add(linked_data)
        remaining = [e for e in layout if e[0] not in erase]
        if normalize_ota:
            ota = iter(range(0x10, 0x20))
            remaining = [(l, t, next(ota) if t == 0 and 0x10 <= s < 0x20 else s, o, z)
                         for l, t, s, o, z in sorted(remaining, key=lambda e: e[3])]
        after, moves = compact(remaining)
        return after, moves, sorted(erase)

    def install(layout, app_slot, data, label):
        # inspect_images labels the new app 'guest'; rename to a readable label.
        res = ii.try_install(layout, app_slot, data, True) or ii.try_install(layout, app_slot, data, False)
        if res is None:
            free = sum(n for _, n in ii.free_ranges(layout))
            return None, {'outcome': 'layout-menu', 'free': hex(free)}
        new_layout, order = res
        new_layout = [(label if e[0] == 'guest' else e[0], *e[1:]) for e in new_layout]
        reused = [dp['label'] for dp in data if any(e[0] == dp['label'] for e in layout)]
        created = [e for e in new_layout if e not in layout and e[0] not in [x[0] for x in layout]]
        return new_layout, {'outcome': 'fits', 'order': order, 'reused_data_labels': reused,
                            'created': show(created)}

    mt_info, mt_slot, mt_data = plan(mt_path)
    bp_info, bp_slot, bp_data = plan(bp_path)

    # Post-Stage-8 layout (the migrated device's table, R4): resident MeshCore + Bit Pirate guest.
    R4 = [
        ('nvs', 1, 0x02, 0x9000, 0x5000),
        ('otadata', 1, 0x00, 0xE000, 0x2000),
        ('app0', 0, 0x20, 0x10000, 0x150000),
        ('coredump', 1, 0x03, 0x160000, 0x10000),
        ('meshco', 0, 0x10, 0x170000, 0x170000),
        ('mcdata', 1, 0x82, 0x2E0000, 0x70000),
        ('bitpir', 0, 0x11, 0x350000, 0x3E0000),
        ('spiffs', 1, 0x82, 0x730000, 0x70000),
    ]
    steps = []

    # C/S2: replace Bit Pirate with Meshtastic and back.
    lay, rep = install(R4, mt_slot, mt_data, 'mshtst')
    steps.append({'arch': 'C/S2', 'step': '1 install Meshtastic beside Bit Pirate (R4)', **rep})
    lay1, moves, erased = delete(R4, 'bitpir', 'spiffs')  # R4 registry: s_bitpir = spiffs
    steps.append({'arch': 'C/S2', 'step': '2 delete Bit Pirate (s_bitpir = spiffs)', 'erased': erased,
                  'moves': moves, 'layout': show(lay1)})
    lay2, rep = install(lay1, mt_slot, mt_data, 'mshtst')
    steps.append({'arch': 'C/S2', 'step': '3 install Meshtastic', **rep, 'layout': show(lay2) if lay2 else None})
    lay3, moves, erased = delete(lay2, 'mshtst', 'spiffs')
    steps.append({'arch': 'C/S2', 'step': '4 delete Meshtastic', 'erased': erased, 'moves': moves, 'layout': show(lay3)})
    lay4, rep = install(lay3, bp_slot, bp_data, 'bitpir')
    steps.append({'arch': 'C/S2', 'step': '5 reinstall Bit Pirate', **rep, 'layout': show(lay4) if lay4 else None})

    # R-data: offload the MeshCore app too (s_meshco = spiffs in R4, so mcdata is not linked).
    r1, moves, erased = delete(lay1, 'meshco', 'spiffs')
    steps.append({'arch': 'R-data', 'step': 'a delete MeshCore app after Bit Pirate (s_meshco = spiffs)', 'erased': erased,
                  'moves': moves, 'layout': show(r1)})
    r1b, moves_b, erased_b = delete(R4, 'meshco', 'spiffs')
    steps.append({'arch': 'R-data', 'step': 'a\' delete MeshCore app first, Bit Pirate still installed', 'erased': erased_b,
                  'moves': moves_b, 'layout': show(r1b)})
    free = sum(n for _, n in ii.free_ranges(r1))
    steps.append({'arch': 'R-data', 'step': 'b free space with only Launcher + mcdata + spiffs', 'free': hex(free),
                  'largest_app_with_existing_spiffs': hex(max((n for _, n in ii.free_ranges(r1)), default=0))})
    r2, rep = install(r1, mt_slot, mt_data, 'mshtst')
    steps.append({'arch': 'R-data', 'step': 'c install Meshtastic with MeshCore offloaded', **rep,
                  'layout': show(r2) if r2 else None})

    # D: no mcdata in flash at all (identity on SD while a guest runs).
    D0 = [e for e in r1 if e[0] != 'mcdata']
    D0, _ = compact(D0)
    steps.append({'arch': 'D', 'step': 'free space with only Launcher + one spiffs', 'layout': show(D0),
                  'free': hex(sum(n for _, n in ii.free_ranges(D0)))})

    return {'version': 1,
            'inputs': {'meshtastic': {'file': mt_info['file'], 'sha256': mt_info['sha256'], 'app_slot': hex(mt_slot),
                                      'data': mt_info['launcher']['data']},
                       'bit_pirate': {'file': bp_info['file'], 'sha256': bp_info['sha256'], 'app_slot': hex(bp_slot),
                                      'data': bp_info['launcher']['data']}},
            'steps': steps}


def main() -> int:
    repo, mt_path, bp_path = (Path(a) for a in sys.argv[1:4])
    json.dump(replay(repo, mt_path, bp_path), sys.stdout, indent=1)
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
