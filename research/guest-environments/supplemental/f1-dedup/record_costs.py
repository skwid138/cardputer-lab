#!/usr/bin/env python3
"""Record-store flash costs per uninterrupted switch, measured with PR #36's byte harness.

RESEARCH ONLY.  Imports the harness and txn_model.py from an *unmodified* extracted copy of
origin/research/9-byte-level-flash-harness (see README for the SHA and file hashes) and
counts, per Launcher session that performs one switch, the erases and program
transactions that land on record-store sectors.  Nothing here models faults: it is the
steady-state cost of each implementable cleanup rule ('blank' policy) [model].

    python3 -I record_costs.py [--harness DIR] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT = HERE / 'upstream36' / 'research' / 'guest-environments'

# (name, Policy kwargs) -- rec_chunk 128: one program transaction per 128 B record;
# rec_chunk 64: two transactions per record (the harness's default; PR #36 finding 1a).
CONFIGS = (
    ('G1c as published (oracle cleanup; premise B implicit)', dict(blank='oracle', rec_chunk=128)),
    ("G1c, 'ff' rule (README wording; unsound, finding 1)", dict(blank='ff', rec_chunk=128)),
    ('G1c + F1 (scrub-all), 1 txn', dict(blank='scrub-all', rec_chunk=128)),
    ('G1c + F1 (scrub-all), 2 txn', dict(blank='scrub-all', rec_chunk=64)),
    ('G1c + gc-all, 1 txn', dict(blank='gc-all', rec_chunk=128)),
    ('G1c + erase-all (F1 + gc-all), 1 txn', dict(blank='erase-all', rec_chunk=128)),
    ("G1c, 'ff' rule, 2 txn (finding 1a: torn-program source only)", dict(blank='ff', rec_chunk=64)),
)


def measure(sy, slots, pick, kw, switches=48, reserve=0):
    pol = sy.Policy(slots=slots, pick=pick, reserve=reserve, **kw)
    st = sy.initial_state(pol)
    rec_secs = {sy.rec_sector(pol, i): i for i in range(pol.n)}
    per_switch = []
    progs = other_erases = 0
    for n in range(switches):
        intent = 'B' if n % 2 == 0 else 'A'
        tr, st, status = sy.run_session(st, pol, {}, intent)
        assert status == 'switched', (kw, status)
        c = Counter()
        for _snap, op in tr:
            for p in op.prims:
                if p[0] == 'erase':
                    if p[1] in rec_secs:
                        c[rec_secs[p[1]]] += 1
                    else:
                        other_erases += 1
                elif p[0] == 'prog' and (p[1] // sy.SECTOR) in rec_secs:
                    progs += 1
        per_switch.append(dict(c))
        st, v = sy.guest_run(st, pol, {}, intent)
        assert v is None, v
    tot = Counter()
    for c in per_switch:
        tot.update(c)
    return dict(slots=slots, reserve=reserve, pick=pick, policy=repr(pol),
                erases_per_switch=sum(tot.values()) / switches,
                hottest_slot_per_switch=max(tot.values()) / switches,
                rec_prog_txns_per_switch=progs / switches,
                pattern=per_switch)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--harness', default=str(DEFAULT))
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    root = Path(a.harness)
    sys.path.insert(0, str(root / 'harness'))
    sys.path.insert(0, str(root / 'models'))
    import system as sy  # noqa: E402
    out = []
    for slots, reserve, pick in ((8, 0, 'next'), (8, 1, 'next'), (4, 0, 'next'), (4, 1, 'next'),
                                 (3, 0, 'next'), (8, 0, 'first')):
        for name, kw in CONFIGS:
            r = measure(sy, slots, pick, kw, reserve=reserve)
            r['name'] = name
            out.append(r)
    if a.json:
        json.dump(dict(version=1, results=out), sys.stdout, indent=1, default=str)
        print()
        return 0
    print('# Record-store cost per uninterrupted switch (byte harness, PR #36) [model]')
    print('| slots+reserve | pick | rule | record erases/switch | hottest slot erases/switch | '
          'record program txns/switch | switches to 100k on hottest slot |')
    print('|---|---|---|---|---|---|---|')
    for r in out:
        h = r['hottest_slot_per_switch']
        print(f"| {r['slots']}+{r['reserve']} | {r['pick']} | {r['name']} | {r['erases_per_switch']:.2f} | {h:.2f} | "
              f"{r['rec_prog_txns_per_switch']:.2f} | {100_000 / h:,.0f} |")
    return 0


if __name__ == '__main__':
    sys.exit(main())
