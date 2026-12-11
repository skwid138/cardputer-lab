"""Deeper, slower searches over the lifecycle fault model (manual; about a minute).

Run from the repository root; prints the tracked results file:

    python3 -I -B research/guest-environments/lifecycle/searches.py > research/guest-environments/lifecycle/results/searches.txt

Timings go to stderr.  Every number is [model]: about the flows as modelled in
`launcher_flows.py` under its named fault assumptions, not about a device.
"""
from __future__ import annotations

import hashlib
import platform
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import launcher_flows as lf  # noqa: E402

FAULTS = dict(prog=lf.DEEP_PROG, erase=lf.DEEP_ERASE)
DESIGNS = {
    'hardened, dynamic slots': lf.HARDENED,
    'hardened, fixed slots': lf.HARDENED_FIXED,
    'hardened, fixed slots + barrier': lf.Design('hardened', slots='fixed', barrier=True),
}


def bad(out):
    return {k: v for k, v in sorted(out.items()) if not k.startswith('ok')}


def line(label, out, first):
    total = sum(out.values())
    b = bad(out)
    print(f'- {label}: {total} cut schedules; findings: {b or "none"}')
    for k, w in sorted(first.items()):
        print(f'    first {k}: op #{w[0]} {w[1]} [{w[2]}] next boot {w[3]}, owner {w[4]} -> {w[5]}')


def seq(st, d, steps):
    for step in steps:
        st, v = lf.do_step(st, d, step)
        assert v is None, (step, v)
    return st


def timed(label):
    class T:
        def __enter__(self):
            self.t = time.time()

        def __exit__(self, *a):
            print(f'{label}: {time.time() - self.t:.1f} s', file=sys.stderr)
    return T()


def main():
    model = (HERE / 'launcher_flows.py').read_bytes()
    print('# Lifecycle Stage 0 searches [model]')
    print()
    print(f'- Python {platform.python_version()}; launcher_flows.py SHA-256 {hashlib.sha256(model).hexdigest()}')
    print('- Launcher 3.0.0 `4b06de6`; keyboot myLibBuilder `0e6e513`; ESP-IDF v5.5.4 boot selection')
    print(f'- NOR faults: program {FAULTS["prog"]}, erase {FAULTS["erase"]} (solid only); SD: torn writes, '
          'optional SD-REVERT of the session\'s writes at the cut')
    print('- Next boot: power-on class (PO) or software class (SW); then nobody touches the device (auto) or the '
          'owner opens Launcher (owner). Deterministic: no seeds except section 5')
    print()

    print('## 1. Stock Launcher 3.0.0, one power cut per schedule')
    print()
    s = lf.STOCK
    base = lf.initial('C/S2', s)
    backed = seq(base, s, [('backup', 'bitpir'), ('use', 'bitpirate'), ('backup', 'bitpir')])
    deleted = seq(backed, s, [('delete', 'bitpir', 'backup')])
    cases = [
        ('"Backup Data" (Bit Pirate tile)', base, ('backup', 'bitpir'), ()),
        ('"Restore Last Data" (Bit Pirate tile)', seq(backed, s, [('launch', 'bitpir')]), ('restore', 'bitpir'), ()),
        ('delete Bit Pirate, backup chosen (C/S2)', backed, ('delete', 'bitpir', 'backup'), ()),
        ('reinstall Bit Pirate with "Restore Data"', deleted, ('install', 'bitpirate', 'restore'), ()),
        ('R-data first offload: delete MeshCore\'s app with Bit Pirate installed', base, ('delete', 'meshco', 'remove'), ()),
    ]
    for label, st, step, then in cases:
        with timed(label):
            for revert in (False, True):
                out, first = lf.explore_op(st, s, step[0], step[1:], then=then, sd_revert=revert, **FAULTS)
                line(label + (' + SD-REVERT' if revert else ''), out, first)
    st, v = lf.do_step(base, s, lf.MILESTONE[0])
    st, v = lf.do_step(st, s, lf.MILESTONE[1])
    print(f'- milestone without any fault: {v} (gap b: "Fresh Install" reuses `spiffs`)')
    print()

    print('## 2. Safeguards, one power cut per schedule, over the milestone\'s replaces')
    print()
    for name, d in DESIGNS.items():
        st = seq(lf.initial('C/S2', d), d, lf.MILESTONE[:1])
        with timed(name):
            for idx in (1, 3, 5):
                step = lf.MILESTONE[idx]
                for revert in (False, True):
                    out, first = lf.explore_op(st, d, step[0], step[1:], then=lf.MILESTONE[idx + 1:],
                                               sd_revert=revert, **FAULTS)
                    line(f'{name}: {step}' + (' + SD-REVERT' if revert else ''), out, first)
                st = seq(st, d, lf.MILESTONE[idx:idx + 2])
    print()

    print('## 3. Boot gate x layout (restore of an older generation, fixed slots, one cut)')
    print()
    print('| Layout | gate=magic (disable image) | gate=otadata (clear selection) | gate=none (stock order) |')
    print('|---|---|---|---|')
    for layout in ('C/S2', 'R-data', 'D'):
        row = []
        for gate in ('magic', 'otadata', 'none'):
            d = lf.Design('hardened', gate=gate, slots='fixed')
            st = seq(lf.initial(layout, d), d, [('use', 'bitpirate')])
            _t, st, _s = lf.run(st, d, lf.h_capture, 'bitpirate', 'spiffs')
            st = seq(st, d, [('use', 'bitpirate')])
            out, _f = lf.explore_op(st, d, 'restore', ('bitpirate', 1), then=(('use', 'bitpirate'),), **FAULTS)
            b = bad(out)
            row.append(', '.join(f'{k} {v}' for k, v in b.items()) or f'none of {sum(out.values())}')
        print(f'| {layout} | ' + ' | '.join(row) + ' |')
    print()

    print('## 4. Where ownership is recorded (a guest erases NVS, then the owner switches)')
    print()
    for label, d in (('record in NVS, unknown owner = free', lf.Design('hardened', record='nvs', unknown='free', slots='fixed')),
                     ('record in NVS, unknown owner = refuse', lf.Design('hardened', record='nvs', unknown='refuse', slots='fixed')),
                     ('dedicated record region', lf.HARDENED_FIXED)):
        st = lf.initial('C/S2', d, guest='meshtastic')
        blob = b''.join(lf.data_unit('bitpirate', st.ctr, i) for i in range(7))
        st.sd.files['/lc/bitpirate/spiffs.1.bin'] = blob
        st.sd.files['/lc/bitpirate/spiffs.1.json'] = lf.sidecar_bytes('bitpirate', 'spiffs', 1, blob)
        st.set_g('bitpirate', (st.ctr, True, False))
        st.ctr += 1
        st, v = lf.do_step(st, d, ('use', 'meshtastic', 'nvs_erase'))
        fn, a = lf.launcher_op(d, 'replace', 'bitpirate', 'restore')
        _t, st2, status = lf.run(st, d, fn, *a)
        print(f'- {label}: replace -> {status}; Meshtastic\'s data: {lf.findable(st2, "meshtastic", d)}')
    print()

    print('## 5. Seeded random schedules over the milestone (up to 4 cuts per run, owner recovers between steps)')
    print()
    for name, d in [('stock', lf.STOCK)] + list(DESIGNS.items()):
        for revert in (False, True):
            with timed(f'random {name} {revert}'):
                out, example = lf.random_runs(d, 2000, seed=7, max_faults=4, sd_revert=revert)
            print(f'- {name}' + (' + SD-REVERT' if revert else '') + f': {dict(sorted(out.items()))}')
            for k, (i, trail) in sorted(example.items())[:2]:
                print(f'    e.g. {k}: run {i}: {" / ".join(trail)}')
    print()

    print('## 6. Flash wear per replace (uninterrupted; erases of each real 4 KiB sector)')
    print()
    print('| Design | Step | 4 KiB erases (app images modelled as 192 KiB) | Hottest region: erases per sector | Table erases | otadata erases | Record erases |')
    print('|---|---|---|---|---|---|---|')
    for name, d in [('stock (delete + install)', lf.STOCK)] + list(DESIGNS.items())[:2]:
        st = seq(lf.initial('C/S2', d), d, lf.MILESTONE[:1])
        steps = lf.MILESTONE[1:4] if d.hardened else ((('replace', 'meshtastic', 'fresh'),))
        for step in steps:
            if step[0] != 'replace':
                st, _v = lf.do_step(st, d, step)
                continue
            counts = Counter()
            st = lf.owner_intent(st, step)
            runs = lf.sessions(st, d, step[0], step[1:])
            for t, _e, _s in runs:
                for _sb, op in t:
                    for p in op.prims:
                        if p[0] == 'erase':
                            counts[p[1]] += 1
            table = lf.read_table(st.fl)
            total = sum(c * (16 if lf.region_name(i, table) not in ('table', 'otadata', 'record') else 1)
                        for i, c in counts.items())
            hot = max(counts.items(), key=lambda kv: kv[1]) if counts else (0, 0)
            special = {r: sum(c for i, c in counts.items() if lf.region_name(i, table) == r)
                       for r in ('table', 'otadata', 'record')}
            print(f'| {name} | {step} | {total} | {lf.region_name(hot[0], table)}: {hot[1]} | {special["table"]} | '
                  f'{special["otadata"]} | {special["record"]} |')
            st, _v = lf.do_step(st, d, step) if d.hardened else (runs[-1][1], None)
    print()
    print('Model sectors other than the table, otadata and the record stand for 16 real sectors each (64 KiB). '
          'Real installs also erase the whole app image (Meshtastic about 0x220000, Bit Pirate about 0x3E0000), '
          'once per sector, so totals here undercount; per-sector maxima and the table, otadata and record '
          'counts do not depend on the scale.')


if __name__ == '__main__':
    main()
