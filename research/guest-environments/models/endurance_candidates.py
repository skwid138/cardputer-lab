#!/usr/bin/env python3
"""Whole-system wear with the premise-B record-store candidates (#9).  RESEARCH ONLY.

Added 2026-12-02.  The byte-level fault harness (PR #36) showed that G1c's published
cleanup relies on premise B: `txn_model.py` decides which record slots to erase from
their true contents, so it assumes a slot that reads blank holds no record.  Rules that
decide from reads alone (F1, and F1 without same-session re-erases, "dedup") erase more
record sectors per switch.  This script asks whether that changes the whole-system
answer of `endurance_model.py`.

It adds no model.  `endurance_model.System` already takes the record store as a
per-switch pattern of slot erases (`records=`).  Its default pattern comes from
`txn_model.py` (8 rotating slots, cleanup on true contents).  Here the same workloads
run with patterns measured on the byte harness and stored, with their provenance, in
`../results/record-patterns.json`.  This file holds data only; it never imports the
harness.

Like the rest of the endurance model this counts erases.  It says how often the
protocol *as modelled* erases a sector, never how long a real sector survives, and
nothing in it is a measured or hardware-validated figure.

    python3 -I endurance_candidates.py > ../results/endurance-candidates.txt
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import endurance_model as em  # noqa: E402

PATTERNS = HERE.parent / 'results' / 'record-patterns.json'
TXN_MODEL = 'txn-model-8'   # the endurance model's own default pattern (txn_model.py)


def load_patterns(path=PATTERNS):
    """{key: candidate dict with 'pattern' as a tuple of Counters (slot -> erases)}."""
    doc = json.loads(Path(path).read_text())
    if doc.get('version') != 1:
        raise ValueError(f'{path}: unsupported version {doc.get("version")!r}')
    out = {TXN_MODEL: dict(key=TXN_MODEL, slots=8, reserve=0,
                           label='G1c 8 rotating, as published (txn_model.py; premise B)',
                           pattern=em.record_pattern())}
    for c in doc['candidates']:
        width = c['slots'] + c['reserve']
        if any(len(row) != width for row in c['period']):
            raise ValueError(f'{c["key"]}: every row needs {width} slots')
        c = dict(c, pattern=tuple(Counter({i: n for i, n in enumerate(row) if n}) for row in c['period']))
        out[c['key']] = c
    return out


def per_slot(pattern):
    """Erases per switch of each record slot over one period."""
    tot = Counter()
    for c in pattern:
        tot.update(c)
    return {k: v / len(pattern) for k, v in tot.items()}


def with_record_slots(layout, n):
    """The model's layouts hold 8 record sectors.  An 8 + 1 store needs 9: take the extra
    sector from the start of `lnvs`, which follows the record store.  Illustrative, like
    the layouts themselves [I]; `lnvs` is not written by this model."""
    out = []
    for r in layout:
        if r.name == 'records':
            out.append(em.Region('records', r.offset, n * em.SECTOR))
        elif r.name == 'lnvs':
            extra = n * em.SECTOR - 0x8000
            out.append(em.Region('lnvs', r.offset + extra, r.size - extra))
        else:
            out.append(r)
    return tuple(out)


RES = with_record_slots(em.RESIDENT_LAYOUT, 9)
NORES = with_record_slots(em.NO_RESIDENT_LAYOUT, 9)

# key, layout, sequence, staging policy, System kwargs, description
WORKLOADS = (
    ('two guests', RES, ('L', 'M'), 'unit', {}, 'L <-> M through the shared slot (P\'s 64 KiB verified skip)'),
    ('two guests, no skip', RES, ('L', 'M'), 'naive', {},
     'as above with Launcher 3.0.0 primitives; approximates dropping the verified skip (PR #36 finding 3)'),
    ('mixed', RES, ('L', 'R', 'M', 'R'), 'unit', {}, 'L, resident, M, resident, ...'),
    ('resident<->guest, nvs swapped', RES, ('L', 'R'), 'unit', dict(nvs_swap=True),
     'MeshCore resident <-> L already staged; each side keeps its own nvs'),
    ('no resident: MC<->L', NORES, ('MC', 'L'), 'unit', {}, 'MeshCore and L both staged'),
)
ORDER = (TXN_MODEL, 'g1c-8+1-published', 'g1c-8+1-f1', 'g1c-8+1-f1-dedup', 'g1c-4+1-f1', 'g1c-4+1-f1-dedup')
RATES = (5, 20, 100)


def run(workload, cand):
    _key, layout, seq, policy, kw, _desc = workload
    sysm, rate, n = em.run(layout, policy, seq, records=cand['pattern'], **kw)
    sm = em.summarise(layout, sysm, rate, n)
    rec = list(em.sectors({r.name: r for r in layout}['records']))
    ordinary = rec[:cand['slots']]
    reserve = rec[cand['slots']:cand['slots'] + cand['reserve']]
    return dict(sm=sm, rec_ordinary=max(rate.get(s, 0) for s in ordinary),
                rec_reserve=max((rate.get(s, 0) for s in reserve), default=None),
                rec_total=sum(rate.get(s, 0) for s in rec))


def report(out=sys.stdout, cands=None):
    p = lambda *a: print(*a, file=out)  # noqa: E731
    cands = cands or load_patterns()
    p('# Whole-system wear with the premise-B record-store candidates (research only; counts erases)')
    p()
    p('Record-store patterns: txn-model-8 from txn_model.py (the endurance model\'s default); the')
    p('others measured on the byte harness (PR #36), see results/record-patterns.json for provenance.')
    p('Layouts: endurance_model.py\'s, with a ninth record sector taken from lnvs [I]. Family spec')
    p('(100k cycles) unless stated; "10k" = derated sensitivity [A]. All rates are [model].')
    p()
    p('## 1. Record store alone (uninterrupted switches) [model]')
    p('| candidate | record erases/switch | hottest ordinary slot | reserve slot | switches to 100k (hottest) |')
    p('|---|---|---|---|---|')
    for key in ORDER:
        c = cands[key]
        ps = per_slot(c['pattern'])
        ordinary = max(ps.get(i, 0) for i in range(c['slots']))
        res = f'{ps.get(c["slots"], 0):.2f}' if c['reserve'] else '-'
        p(f'| {c["label"]} | {sum(ps.values()):.2f} | {ordinary:.3f} | {res} | '
          f'{em.FAMILY.endurance / ordinary:,.0f} |')
    for w in WORKLOADS:
        key, _layout, seq, policy, _kw, desc = w
        p()
        p(f'## {key}: {desc}; sequence {"->".join(seq)}; policy {policy}')
        p('| candidate | hottest region: sector (erases/switch) | records: ordinary / reserve | gdata | '
          'guest | nvs | total erases/switch | erase s typ/max | years @5/20/100 per day | 10k @20/day |')
        p('|---|---|---|---|---|---|---|---|---|---|')
        for ck in ORDER:
            c = cands[ck]
            r = run(w, c)
            sm = r['sm']
            peak_name, (peak, peak_s) = sm['peak']
            h = lambda name: f'{sm["hottest"].get(name, (0, 0))[0]:.2f}'  # noqa: E731
            res = '-' if r['rec_reserve'] is None else f'{r["rec_reserve"]:.2f}'
            ys = '/'.join(em.fmt_years(em.years(peak, d)).strip() for d in RATES)
            y10 = em.fmt_years(em.years(peak, 20, em.DERATED)).strip()
            p(f'| {c["label"]} | {peak_name}: {peak_s * em.SECTOR:#x} ({peak:.2f}) | '
              f'{r["rec_ordinary"]:.2f} / {res} | {h("gdata")} | {h("guest")} | {h("nvs")} | '
              f'{sm["total"]:.1f} | {sm["erase_s"][0]:.1f}/{em.fmt_s(sm["erase_s"][1])} | {ys} | {y10} |')
    p()
    p('Notes: uninterrupted switches only; recovery sessions after faults add record erases not')
    p('counted here. "two guests, no skip" approximates staging without the verified skip by')
    p('Launcher\'s erase-the-extent primitives; it is not the byte harness\'s exact rule [I].')


if __name__ == '__main__':
    report()
