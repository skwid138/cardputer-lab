#!/usr/bin/env python3
"""Deeper, slower runs behind the B8 findings (manual; about two minutes).

Consolidates the ad-hoc run scripts used during the 2026-12-01 research so the
§2.2 results table in docs/research/guest-environments.md can be regenerated.
Deterministic: exhaustive DFS plus random runs with a fixed seed. Timings go to
stderr so stdout can be diffed.

    python3 deep_runs.py > ../results/deep-runs.txt
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from txn_model import Cfg, explore, fmt, random_runs  # noqa: E402

# P as researched on 2026-12-01, before the hardening guards G3c/G5' and the
# find_committed integrity fix (see the README).
RESEARCHED = ['reuse_unreadable', 'strict_source', 'no_reverify']

EXHAUSTIVE = [
    # (label, cfg, depth, intents)
    ('D, torn reads always invalid', Cfg('D', unstable=False), 4, ('B', 'A')),
    ('D, torn reads always invalid', Cfg('D', unstable=False), 5, ('B', 'A')),
    ('D, torn reads always invalid, §2.8 store_seq rule', Cfg('D', unstable=False, store_seq_rule=True), 4, ('B', 'A')),
    ('D, marginal cells', Cfg('D'), 3, ('B', 'A')),
    ('D + in-place RP only', Cfg('D', mutants=['d_rp']), 4, ('B', 'A')),
    ('P, marginal cells', Cfg('P'), 6, ('B', 'A')),
    ('P, marginal cells', Cfg('P'), 7, ('B', 'A')),
    ('P, target generation corrupted mid-switch', Cfg('P', corrupt_mid=True), 5, ('B', 'A')),
    ('P, 3 body blocks, B->A->B', Cfg('P', nb=3), 5, ('B', 'A', 'B')),
    ('P + resident + B1p, otadata -> guest', Cfg('P', keyboot='B1p', resident=True), 6, ('B', 'A')),
    ('P + resident + B1p, otadata -> resident', Cfg('P', keyboot='B1p', resident=True, otadata='R'), 4, ('B', 'A')),
    # 2026-12-01 hardening (review item b): generations can become unreadable.
    ('P as researched, 1 unreadable generation', Cfg('P', gen_rot=1, mutants=RESEARCHED), 4, ('B', 'A')),
    ('P hardened, 1 unreadable generation', Cfg('P', gen_rot=1), 5, ('B', 'A')),
    ('P hardened, 2 unreadable generations', Cfg('P', gen_rot=2), 4, ('B', 'A')),
    # 2026-12-01 hardening (review item a): record-slot operations.
    ('P, torn record-slot erases', Cfg('P', erase_torn=True), 7, ('B', 'A')),
    ('P hardened profile', Cfg('P', erase_torn=True, gen_rot=1), 5, ('B', 'A')),
    ('P hardened profile + resident + B1p', Cfg('P', erase_torn=True, gen_rot=1, keyboot='B1p', resident=True), 4, ('B', 'A')),
    ('P without premise R', Cfg('P', reprogram_torn='marginal'), 3, ('B', 'A')),
]

RANDOM = [
    ('D', Cfg('D')),
    ('P', Cfg('P')),
    ('P, target generation corrupted mid-switch', Cfg('P', corrupt_mid=True)),
    ('P + resident + B1p', Cfg('P', keyboot='B1p', resident=True)),
    ('P hardened, 1 unreadable generation', Cfg('P', gen_rot=1)),
    ('P hardened, 2 unreadable generations', Cfg('P', gen_rot=2)),
    ('P hardened profile', Cfg('P', erase_torn=True, gen_rot=1)),
    ('P without premise R', Cfg('P', reprogram_torn='marginal')),
]


def main():
    print('== exhaustive (stop_first=False); outcomes are counted per schedule end')
    for label, cfg, depth, intents in EXHAUSTIVE:
        t = time.time()
        out, _obs, first, nodes = explore(cfg, intents=intents, depth=depth, stop_first=False, max_nodes=8_000_000)
        bad = sorted(k for k in first if k.startswith(('INV', 'STUCK', 'error')))
        print(f'{label} | {cfg} depth={depth} intents={"".join(intents)}: nodes={nodes} {fmt(out)}', flush=True)
        print(f'{label}: {time.time() - t:.0f}s', file=sys.stderr)
        print(f'   violation kinds: {bad or "none"}')
    print('== random: 100k runs, <=12 faults, 4 intents each, seed=7')
    for label, cfg in RANDOM:
        t = time.time()
        bad, _ex = random_runs(cfg, 100_000, 12, seed=7)
        print(f'{label} | {cfg}: {fmt(bad)}', flush=True)
        print(f'{label}: {time.time() - t:.0f}s', file=sys.stderr)


if __name__ == '__main__':
    main()
