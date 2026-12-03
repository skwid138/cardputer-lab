#!/usr/bin/env python3
"""Reference for E4's last row: AN500 + BITLINE, contiguous slots, F1 with and without dedup,
full outcome counts at depth 2 (and F1+dedup vs F1 at depth 3 with slots 256K apart).  [model]
    python3 -I variants/f1_bitline_reference.py
"""
import sys
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'harness'))
sys.path.insert(0, str(HERE.parent / 'upstream36' / 'research' / 'guest-environments' / 'models'))
import system as sy  # noqa: E402
K = 1024
for label, kw, depth in (
    ('contiguous F1', dict(phys_block=256 * K), 2),
    ('contiguous F1+dedup', dict(phys_block=256 * K, mutants=('f1_dedup',)), 2),
    ('256K apart F1', dict(phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K), 2),
    ('256K apart F1+dedup', dict(phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K, mutants=('f1_dedup',)), 2),
):
    t = time.time()
    pol = sy.Policy(slots=3, faults='an500', blank='scrub-all', **kw)
    out, _o, first, n = sy.explore(pol, depth=depth, stop_first=False, stop_on_stuck=False)
    print(f'{label} | depth={depth} nodes={n} | {time.time() - t:.0f}s\n   outcomes: {sy.fmt(out)}', flush=True)
