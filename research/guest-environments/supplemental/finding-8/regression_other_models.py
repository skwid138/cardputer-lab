#!/usr/bin/env python3
"""Does erase_first regress anything outside BITLINE?  RESEARCH ONLY [model].

    python3 -I -u regression_other_models.py storms   > results/regression-storms.txt
    python3 -I -u regression_other_models.py skip      > results/regression-skip.txt

storms: PR #36's candidate storms for R-CORR (seed 7) and R-THRESH (seed 8), with and
        without erase_first (20,000 runs, <= 8 faults, byte fault set).
skip:   PR #36 suite 'skip' last line (3 slots, skip=never, gen_rot=1, lite faults,
        g5_recapture; clean to depth 3 in byte-harness.txt), with erase_first, depth 3.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a4  # noqa: E402

sy = a4.sy
what = sys.argv[1] if len(sys.argv) > 1 else 'storms'
if what == 'storms':
    for label, extra, seed in (('R-CORR', {}, 7), ('R-THRESH', {'reads': 'thresh'}, 8)):
        for mname in ('none', 'erase_first'):
            pol = sy.Policy(**{**a4.CANDIDATE, **extra, **a4.MITIGATIONS[mname]})
            t = time.time()
            bad, _ex = sy.random_runs(pol, 20000, 8, seed=seed)
            inv = sum(v for k, v in bad.items() if str(k).startswith(('INV', 'error')))
            print(f'{label} seed={seed} {mname:12s} {time.time() - t:5.0f}s violations={inv} | {sy.fmt(bad)}', flush=True)
else:
    for mname in ('none', 'erase_first'):
        pol = sy.Policy(slots=3, skip='never', gen_rot=1, faults='lite', g5_recapture=True, **a4.MITIGATIONS[mname])
        t = time.time()
        out, _o, first, n = sy.explore(pol, depth=3, stop_first=True, stop_on_stuck=False)
        bad = sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))
        print(f'skip suite depth=3 {mname:12s} nodes={n} {time.time() - t:.0f}s safety: {", ".join(bad) or "clean"}', flush=True)
