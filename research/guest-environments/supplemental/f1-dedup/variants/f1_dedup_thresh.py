#!/usr/bin/env python3
"""F1+dedup vs F1 under R-THRESH reads and the 'byte' fault set (every nor.py fault), depth 3.  [model]
    timeout 600 python3 -I variants/f1_dedup_thresh.py
"""
import sys
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'harness'))
sys.path.insert(0, str(HERE.parent / 'upstream36' / 'research' / 'guest-environments' / 'models'))
import system as sy  # noqa: E402
for label, kw, depth in (
    ('R-THRESH byte faults F1+dedup 1txn', dict(mutants=('f1_dedup',)), 3),
    ('R-THRESH byte faults F1 1txn (reference)', dict(), 3),
):
    t = time.time()
    pol = sy.Policy(slots=3, blank='scrub-all', rec_chunk=128, reads='thresh', faults='byte', **kw)
    out, _o, first, n = sy.explore(pol, depth=depth, stop_first=False, stop_on_stuck=False)
    bad = sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))
    print(f'{label} | {pol} | depth={depth} nodes={n} | {time.time() - t:.0f}s', flush=True)
    print(f'   safety: {", ".join(bad) if bad else "clean"}\n   outcomes: {sy.fmt(out)}', flush=True)
