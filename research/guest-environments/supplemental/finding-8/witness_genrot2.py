#!/usr/bin/env python3
"""E7: does the backup witness only move finding 8 to two media faults?  RESEARCH ONLY [model].

    python3 -I -u witness_genrot2.py > results/witness-genrot2.txt

Bitline-units rules with witness=True and gen_rot=2 (two unreadable FILES allowed),
exhaustive to depth 2, stopping at the first safety finding.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a4  # noqa: E402

sy = a4.sy
for name, extra in (('witness gen_rot=2', dict(witness=True, gen_rot=2)),
                    ('witness+erase_first gen_rot=2', dict(witness=True, erase_first=True, gen_rot=2))):
    pol = sy.Policy(**{**a4.UNITS, **extra})
    t = time.time()
    out, _o, first, n = sy.explore(pol, depth=2, stop_first=True, stop_on_stuck=False)
    bad = sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))
    print(f'{name}: depth=2 nodes={n} {time.time() - t:.1f}s first safety: {bad[0] if bad else "clean"}')
    if bad:
        for line in first[bad[0]]:
            print('    ', line)
