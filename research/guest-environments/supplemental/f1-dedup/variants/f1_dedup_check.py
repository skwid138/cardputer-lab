#!/usr/bin/env python3
"""Cost and bounded exhaustive safety of 'F1 + skip redundant same-session re-erase' [model].

Uses variants/harness/system.py (PR #36's system.py plus one guarded change; see
system-f1-dedup.diff).  Prints costs, then exhaustive searches at the depths PR #36 used
for F1.  RESEARCH ONLY.   python3 -I variants/f1_dedup_check.py
"""
import sys
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'harness'))
sys.path.insert(0, str(HERE.parent / 'upstream36' / 'research' / 'guest-environments' / 'models'))
sys.path.insert(0, str(HERE.parent))
import system as sy  # noqa: E402
import record_costs as rc  # noqa: E402

K = 1024
print('## costs (uninterrupted)')
for slots, res in ((8, 1), (8, 0), (4, 1), (3, 0)):
    for mut in ((), ('f1_dedup',)):
        r = rc.measure(sy, slots, 'next', dict(blank='scrub-all', rec_chunk=128, mutants=mut), reserve=res)
        print(f"{slots}+{res} F1 {'+dedup' if mut else '      '}: {r['erases_per_switch']:.2f} erases/switch, "
              f"hottest {r['hottest_slot_per_switch']:.2f}", flush=True)
print('## bounded exhaustive safety (stop at first safety finding)')
runs = (
    ('3 slots 1txn F1+dedup', sy.Policy(slots=3, rec_chunk=128, blank='scrub-all', mutants=('f1_dedup',)), 4),
    ('3 slots 1txn F1 (reference)', sy.Policy(slots=3, rec_chunk=128, blank='scrub-all'), 4),
    ('8 rotating 1txn F1+dedup', sy.Policy(slots=8, pick='next', rec_chunk=128, blank='scrub-all',
                                           mutants=('f1_dedup',)), 4),
    ('AN500 3 slots 1txn F1+dedup', sy.Policy(slots=3, faults='an500', rec_chunk=128, blank='scrub-all',
                                              mutants=('f1_dedup',)), 3),
    ('AN500+BITLINE 256K contiguous F1+dedup (full outcomes)',
     sy.Policy(slots=3, faults='an500', phys_block=256 * K, blank='scrub-all', mutants=('f1_dedup',)), 2),
)
for label, pol, depth in runs:
    t = time.time()
    full = 'full' in label
    out, _obs, first, n = sy.explore(pol, depth=depth, stop_first=not full, stop_on_stuck=False)
    bad = sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))
    print(f'{label} | {pol} | depth={depth} nodes={n} | {time.time() - t:.0f}s', flush=True)
    print(f'   safety: {", ".join(bad) if bad else "clean"}', flush=True)
    if full:
        print(f'   outcomes: {sy.fmt(out)}', flush=True)
    if bad:
        for line in first[bad[0]]:
            print('      ', line)
