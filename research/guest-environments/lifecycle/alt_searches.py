"""Deeper searches over the alternative layouts R-data and D (manual; a few minutes).

Run from the repository root; prints the tracked results file:

    python3 -I -B research/guest-environments/lifecycle/alt_searches.py > research/guest-environments/lifecycle/results/alt-layouts.txt

Timings go to stderr.  Every number is [model]: about the flows as modelled in
`alt_layouts.py` and `launcher_flows.py` under Stage 0's fault assumptions, not about a device.
"""
from __future__ import annotations

import hashlib
import platform
import sys
import time

from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import alt_layouts as alt  # noqa: E402
import launcher_flows as lf  # noqa: E402

FAULTS = dict(prog=lf.DEEP_PROG, erase=lf.DEEP_ERASE)
F = lf.Design('hardened', slots='fixed')
DESIGNS = {
    'fixed': F,
    'fixed + barrier': lf.Design('hardened', slots='fixed', barrier=True),
    'fixed + mark': alt.marked(F),
    'fixed + barrier + mark': alt.marked(lf.Design('hardened', slots='fixed', barrier=True)),
}
LAYOUTS = ('R-data-fixed', 'D-fixed')


def bad(out):
    return {k: v for k, v in sorted(out.items()) if not k.startswith('ok')}


def line(label, out, first):
    b = bad(out)
    print(f'- {label}: {sum(out.values())} cut schedules; findings: {b or "none"}')
    for k, w in sorted(first.items()):
        print(f'    first {k}: op #{w[0]} {w[1]} [{w[2]}] next boot {w[3]}, owner {w[4]} -> {w[5]}')


class timed:
    def __init__(self, label):
        self.label = label

    def __enter__(self):
        self.t = time.time()

    def __exit__(self, *a):
        print(f'{self.label}: {time.time() - self.t:.1f} s', file=sys.stderr)


def main():
    print('# Alternative layouts R-data and D [model]')
    print()
    print(f'- Python {platform.python_version()}')
    for name in ('alt_layouts.py', 'launcher_flows.py'):
        print(f'- {name} SHA-256 {hashlib.sha256((HERE / name).read_bytes()).hexdigest()}')
    print(f'- NOR faults: program {FAULTS["prog"]}, erase {FAULTS["erase"]} (solid only); SD: torn writes, '
          'optional SD-REVERT of the session\'s writes at the cut')
    print('- Next boot: power-on class (PO) or software class (SW); then nobody touches the device (auto) or the '
          'owner opens Launcher and resumes (owner). Deterministic: no seeds except section 5')
    print('- Designs: Stage 0\'s hardened contract with fixed slots, magic-byte gate and a dedicated record; '
          '"barrier" re-verifies a capture after a reboot; "mark" records each app\'s newest committed '
          'generation in the record')
    print()

    print('## 1. Capacity on Stage 0\'s equal assumptions')
    print()
    print('| Layout | Managed app slot | Data | Record reservation |')
    print('|---|---|---|---|')
    for layout in LAYOUTS:
        t = alt.LAYOUTS[layout]
        slot = next(e for e in t if e[0] == alt.SLOT)
        data = ', '.join(f'`{e[0]}` 0x{e[4]:X}' for e in t if e[1] == 1 and e[3] >= 0x170000)
        print(f'| {layout} | 0x{slot[4]:X} at 0x{slot[3]:X} | {data} | 0x{0x800000 - slot[3] - slot[4]:X} at the end |')
    print()
    print('Packages modelled: ' + ', '.join(f'{a} 0x{lf.PKG[a]["slot"]:X}' for a in lf.APPS) + '; all fit both slots.')
    print()

    print('## 2. R-data\'s one-time migration from C/S2, one power cut per schedule')
    print()
    base = lf.initial('C/S2', F)
    base, _v = lf.do_step(base, F, ('use', 'bitpirate'))
    with timed('migration'):
        out, first = lf.explore_op(lf.initial('C/S2', lf.STOCK), lf.STOCK, 'delete', ('meshco', 'remove'), **FAULTS)
        line('Stage 0 reference: stock delete of MeshCore\'s app (Launcher 3.0.0)', out, first)
        for kind, label in (('migrate', 'managed, copy-first (copy + verify, one table write)'),
                            ('migrate-table-first', 'managed, table written before the copies')):
            out, first = alt.explore('R-data-fixed', base, F, (kind,), then=alt.AFTER_MIGRATION, **FAULTS)
            line(label + ', then MeshCore and Bit Pirate back', out, first)
    print()

    print('## 3. One managed slot, one power cut per schedule, over the rotation')
    print()
    print('Rotation: ' + ' / '.join(':'.join(s) for s in alt.ROTATION))
    print()
    for layout in LAYOUTS:
        for name, d in DESIGNS.items():
            with timed(f'{layout} {name}'):
                for idx in (1, 3, 5, 7):
                    st = alt.prefix_state(layout, d, alt.ROTATION[:idx])
                    step = alt.ROTATION[idx]
                    for revert in (False, True):
                        out, first = alt.explore(layout, st, d, step, then=alt.ROTATION[idx + 1:], sd_revert=revert,
                                                 **FAULTS)
                        line(f'{layout}, {name}: {":".join(step)}' + (' + SD-REVERT' if revert else ''), out, first)
    print()

    print('## 4. Cross-check on Stage 0\'s C/S2 contract (launcher_flows.py, unchanged)')
    print()
    print('The milestone extended by one more restore of Bit Pirate, so that an older generation exists when its '
          'newest capture is reverted; one cut during the third replace.')
    print()
    then = lf.MILESTONE[6:] + (('replace', 'bitpirate', 'restore'), ('use', 'bitpirate'))
    for name, d in (('C/S2 fixed', F), ('C/S2 fixed + barrier', DESIGNS['fixed + barrier'])):
        st = lf.initial('C/S2', d)
        for step in lf.MILESTONE[:5]:
            st, _v = lf.do_step(st, d, step)
        with timed(name):
            out, first = lf.explore_op(st, d, 'replace', ('meshtastic', 'restore'), then=then, sd_revert=True,
                                       **FAULTS)
        line(f'{name}: replace:meshtastic:restore + SD-REVERT', out, first)
    print()

    print('## 5. Seeded random schedules over the rotation (1,000 runs, seed 7, up to 4 cuts per run)')
    print()
    for layout in LAYOUTS:
        for name, d in DESIGNS.items():
            for revert in (False, True):
                with timed(f'random {layout} {name} {revert}'):
                    out, example = alt.random_runs(layout, d, 1000, seed=7, sd_revert=revert)
                print(f'- {layout}, {name}' + (' + SD-REVERT' if revert else '') + f': {dict(sorted(out.items()))}')
                for k, (i, trail) in sorted(example.items())[:2]:
                    print(f'    e.g. {k}: run {i}: {" / ".join(trail)}')
    print()

    print('## 6. Costs per switch (uninterrupted, fixed + barrier)')
    print()
    print('Erases are of each real 4 KiB sector; "identity" is the partition holding MeshCore\'s data '
          '(`mcdata`; in D the shared slot). A capture is one 448 KiB partition image on SD.')
    print()
    print('| Layout | Step | Sessions | Table erases | Record erases | Identity sector erases | SD captures '
          '(identity) | MeshCore\'s data afterwards |')
    print('|---|---|---|---|---|---|---|---|')
    d = DESIGNS['fixed + barrier']
    rows = [('C/S2', r) for r in alt.cs2_costs(d)] + [(lay, r) for lay in LAYOUTS for r in alt.switch_costs(lay, d)]
    for lay, r in rows:
        print(f'| {lay} | {":".join(r["step"])} | {r["sessions"]} | {r["table"]} | {r["record"]} | '
              f'{r["identity_sector_erases"]} | {r["sd_captures"]} ({r["identity_sd_captures"]}) | '
              f'{r["meshcore_where"]} |')
    print()

    print('## 7. D keeping MeshCore\'s strict `mcdata` label: a relabel per MeshCore switch')
    print()
    bricks, points = alt.relabel_brick_points(F)
    print(f'- One relabel is one partition-table write: {bricks} of its {points} cut points leave no valid table '
          '(USB recovery, #24). Two per MeshCore round trip; fixed D with a shared label needs none.')
    print()

    print('## 8. What MeshCore needs to come back (fixed, after switching to Bit Pirate)')
    print()
    for layout in ('C/S2',) + LAYOUTS:
        if layout == 'C/S2':
            st = lf.initial('C/S2', F)
            st.sd.present = False
            status = lf.run(st, F, lf.h_launch, 'meshco')[2]
            where = lf.findable(st, 'meshcore', F)
            rot = 'n/a (never on SD)'
        else:
            st = alt.prefix_state(layout, F, alt.ROTATION[:3])
            with alt.build(layout):
                st.sd.present = False
                status = lf.run(st, F, alt.slot_switch, 'meshcore')[2]
                st.sd.present = True
                where = lf.findable(st, 'meshcore', F)
                st2, _v = alt.do_step(st, F, ('rot', '/lc/meshcore/'))
                rot = lf.run(st2, F, alt.slot_switch, 'meshcore')[2]
        print(f'- {layout}: no card -> {status}; MeshCore\'s data is in {where}; its SD generation rotted -> {rot}')


if __name__ == '__main__':
    main()
