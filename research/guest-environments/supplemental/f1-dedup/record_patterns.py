#!/usr/bin/env python3
"""Per-switch record-slot erase patterns of the record-store candidates [model].  RESEARCH ONLY.

Writes the JSON that the full-system endurance model's candidate study reads
(`research/guest-environments/results/record-patterns.json`, PR #34).  Each pattern is
one period of the steady cycle of uninterrupted A<->B switches, measured with
`record_costs.measure()` on the byte harness: G1c as published (cleanup on true slot
contents, premise B), F1 (`blank='scrub-all'`) and F1 + dedup (the guarded `f1_dedup`
change in `system.patch`), at 8 + 1 and 4 + 1 rotating slots, one-transaction records.

Run inside a layout built by `materialize.py f1-dedup` (it needs `variants/harness/`,
the patched copy; with `mutants=()` it behaves exactly like the tracked harness):

    python3 -I -B record_patterns.py > record-patterns.json

Deterministic: no randomness; 48 switches from the initial state.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'variants' / 'harness'))
sys.path.insert(0, str(HERE))
import record_costs as rc  # noqa: E402
import system as sy  # noqa: E402

CANDIDATES = (
    # key, label, slots, reserve, Policy kwargs
    ('g1c-8+1-published', 'G1c 8 + 1 as published (cleanup on true slot contents; premise B)', 8, 1,
     dict(blank='oracle', rec_chunk=128)),
    ('g1c-8+1-f1', 'G1c 8 + 1 + F1 (scrub-all)', 8, 1, dict(blank='scrub-all', rec_chunk=128)),
    ('g1c-8+1-f1-dedup', 'G1c 8 + 1 + F1 + dedup', 8, 1,
     dict(blank='scrub-all', rec_chunk=128, mutants=('f1_dedup',))),
    ('g1c-4+1-f1', 'G1c 4 + 1 + F1 (scrub-all)', 4, 1, dict(blank='scrub-all', rec_chunk=128)),
    ('g1c-4+1-f1-dedup', 'G1c 4 + 1 + F1 + dedup', 4, 1,
     dict(blank='scrub-all', rec_chunk=128, mutants=('f1_dedup',))),
)
SWITCHES = 48


def period_of(pattern):
    for p in range(1, len(pattern)):
        if all(pattern[i] == pattern[i + p] for i in range(len(pattern) - p)):
            return p
    raise SystemExit('no period within the measured window')


def main():
    out = []
    for key, label, slots, reserve, kw in CANDIDATES:
        m = rc.measure(sy, slots, 'next', kw, switches=SWITCHES, reserve=reserve)
        pat = m['pattern']
        p = period_of(pat)
        n = slots + reserve
        rows = [[c.get(i, 0) for i in range(n)] for c in pat[:p]]
        tot = Counter()
        for c in pat:
            tot.update(c)
        out.append(dict(key=key, label=label, slots=slots, reserve=reserve, pick='next',
                        policy=m['policy'], erases_per_switch=m['erases_per_switch'],
                        hottest_slot_per_switch=m['hottest_slot_per_switch'],
                        program_txns_per_switch=m['rec_prog_txns_per_switch'], period=rows))
    doc = dict(
        version=1,
        description=('Record-slot erases per uninterrupted A<->B switch, one period of the steady cycle '
                     '[model]. Row = one switch; column k = record slot k; with a reserve, the last '
                     'column is the reserve slot. Statements about the byte harness, not about silicon.'),
        provenance=dict(
            date='2026-12-02',
            harness='research/guest-environments/harness/system.py (PR #36) SHA-256 '
                    '3b3470f16a341dce52894da9669803fcf13c00e25e539e1d075f2cc63322aec0, at commit '
                    '2d4d8461670f9522a0cfd6b3c6d63f82988af8c6',
            dedup='F1 + dedup rows: the same file plus supplemental/f1-dedup/system.patch (mutant f1_dedup)',
            method=f'record_costs.measure(): {SWITCHES} uninterrupted switches A<->B from the initial state, '
                   'a guest run between switches; erases landing on record sectors per switch',
            generator='research/guest-environments/supplemental/f1-dedup/record_patterns.py (PR #36)',
            python='CPython 3.15.2, standard library only; deterministic',
        ),
        candidates=out,
    )
    text = json.dumps(doc, indent=1)
    # one switch per line: collapse the innermost integer lists
    text = re.sub(r'\[\s*(\d+(?:,\s*\d+)*)\s*\]',
                  lambda m: '[' + ', '.join(x.strip() for x in m.group(1).split(',')) + ']', text)
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
