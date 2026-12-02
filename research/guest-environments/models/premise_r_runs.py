#!/usr/bin/env python3
"""Designing out premise R: the slower runs behind the G1c results (manual; minutes).

Premise R: an interrupted in-place re-program of identical bytes never makes a
record read worse.  P's guard G1 (re-persist the authoritative record in place)
depends on it.  G1c (firm='copy') never re-programs a written record: it scrubs
torn slots, appends a copy of the authoritative record to a blank slot, and erases
older slots only after that copy was programmed completely in the same session.
With no blank slot it stops safely (status wait:no-blank-record-slot).

Every G1c configuration below drops premise R (reprogram_torn='invalid'); in copy
mode that fault class has no operation to act on, which the tests check.
Deterministic: exhaustive DFS plus random runs with a fixed seed.  Timings go to
stderr so stdout can be diffed.

    python3 -I premise_r_runs.py > ../results/premise-r-runs.txt
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from txn_model import Cfg, explore, fmt, livelock, random_runs  # noqa: E402

NO_R = dict(reprogram_torn='invalid')
G1C = dict(firm='copy', **NO_R)
CONSERVATIVE = dict(erase_torn=True, gen_rot=1)

EXHAUSTIVE = [
    # (label, cfg, depth, intents)
    ('P, G1 in place, without premise R (reference)', Cfg('P', **NO_R), 3, ('B', 'A')),
    ('P + B1p keyboot, G1 in place, without premise R', Cfg('P', keyboot='B1p', **NO_R), 3, ('B', 'A')),
    ('G1c, 3 slots', Cfg('P', slots=3, **G1C), 5, ('B', 'A')),
    ('G1c, 4 slots', Cfg('P', slots=4, **G1C), 5, ('B', 'A')),
    ('G1c, 3 slots, conservative profile', Cfg('P', slots=3, **CONSERVATIVE, **G1C), 4, ('B', 'A')),
    ('G1c, 4 slots, conservative profile', Cfg('P', slots=4, **CONSERVATIVE, **G1C), 5, ('B', 'A')),
    ('G1c, 3 slots, conservative + resident + B1p',
     Cfg('P', slots=3, keyboot='B1p', resident=True, **CONSERVATIVE, **G1C), 4, ('B', 'A')),
    ('G1c, 3 slots, target corrupted mid-switch', Cfg('P', slots=3, corrupt_mid=True, **G1C), 4, ('B', 'A')),
    ('G1c, 3 slots, 3 body blocks, B->A->B', Cfg('P', slots=3, nb=3, **G1C), 4, ('B', 'A', 'B')),
]

MUTANTS = [
    # (label, mutants, depth): safety guards must produce INV violations; the
    # liveness guards only add stops.
    ('no_RP: act without firming', ['no_RP'], 3),
    ('reclaim_valid: erase a valid record to make room', ['reclaim_valid'], 3),
    ('copy_no_scrub: append without scrubbing torn slots', ['copy_no_scrub'], 4),
    ('no_gc: never erase superseded records', ['no_gc'], 4),
]

RANDOM = [
    ('G1c, 3 slots, conservative profile', Cfg('P', slots=3, **CONSERVATIVE, **G1C)),
    ('G1c, 4 slots, conservative profile', Cfg('P', slots=4, **CONSERVATIVE, **G1C)),
    ('G1c, 8 slots, conservative profile', Cfg('P', slots=8, **CONSERVATIVE, **G1C)),
]


def kinds(outcomes, prefixes):
    return {k: v for k, v in outcomes.items() if str(k).startswith(prefixes)}


def main():
    print('== exhaustive (stop_first=False); INV/error = safety, STUCK = stops needing the owner')
    for label, cfg, depth, intents in EXHAUSTIVE:
        t = time.time()
        out, _obs, _first, nodes = explore(cfg, intents=intents, depth=depth, stop_first=False, max_nodes=8_000_000)
        print(f'{label} | {cfg} depth={depth} intents={"".join(intents)}: nodes={nodes}', flush=True)
        print(f'   safety violations: {fmt(kinds(out, ("INV", "error"))) or "none"}')
        print(f'   stops: {fmt(kinds(out, ("STUCK",))) or "none"}')
        print(f'{label}: {time.time() - t:.0f}s', file=sys.stderr)

    print('== fewest faults before G1c stops (exhaustive, first stop)')
    for profile, kw in (('marginal programs', {}), ('conservative profile', CONSERVATIVE)):
        for slots in (2, 3, 4, 5):
            t = time.time()
            found = None
            for depth in range(0, 6):
                _out, _obs, first, _n = explore(Cfg('P', slots=slots, **kw, **G1C), depth=depth, stop_first=True)
                if first:
                    found = f'{depth} faults ({", ".join(sorted(first))})'
                    break
            print(f'{profile}, {slots} slots: {found or "none up to 5 faults"}', flush=True)
            print(f'min-depth {profile} {slots}: {time.time() - t:.0f}s', file=sys.stderr)

    print('== targeted mutants of G1c (3 slots)')
    for label, mutants, depth in MUTANTS:
        t = time.time()
        out, _obs, _first, nodes = explore(Cfg('P', slots=3, mutants=mutants, **G1C), depth=depth, stop_first=False)
        unsafe = kinds(out, ('INV', 'error'))
        verdict = 'KILLED (safety)' if unsafe else 'safety-equivalent (stops only)'
        print(f'[{verdict}] {label}: depth={depth} nodes={nodes}', flush=True)
        print(f'   safety violations: {fmt(unsafe) or "none"}')
        print(f'   stops: {fmt(kinds(out, ("STUCK",))) or "none"}')
        print(f'mutant {label}: {time.time() - t:.0f}s', file=sys.stderr)

    print('== random: 100k runs, <=12 faults, 4 intents each, seed=7 (a stop is retried with fresh reads)')
    for label, cfg in RANDOM:
        t = time.time()
        bad, _ex = random_runs(cfg, 100_000, 12, seed=7)
        print(f'{label} | {cfg}: {fmt(bad)}', flush=True)
        print(f'random {label}: {time.time() - t:.0f}s', file=sys.stderr)

    print('== livelock: power cut after every k ops; sessions to converge (None = never)')
    for nb in (2, 8):
        for label, cfg in (('P (G1)', Cfg('P', nb=nb, unstable=False)),
                           ('G1c x3', Cfg('P', nb=nb, unstable=False, slots=3, **G1C)),
                           ('G1c x8', Cfg('P', nb=nb, unstable=False, slots=8, **G1C))):
            row = ' '.join(f'k={k}:{livelock(cfg, k)}' for k in (2, 3, 4, 6, 8, 12, 16, 24, 48))
            print(f'nb={nb} {label}: {row}', flush=True)


if __name__ == '__main__':
    main()
