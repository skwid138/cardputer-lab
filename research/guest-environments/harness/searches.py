#!/usr/bin/env python3
"""Byte-level harness searches behind results/byte-harness.txt.  RESEARCH ONLY.

Manual (about twelve minutes on one core); timings go to stderr so stdout can be diffed.
Deterministic: exhaustive DFS in a fixed order, and random runs with fixed seeds.

    cd research/guest-environments/harness
    python3 -I searches.py > ../results/byte-harness.txt
    python3 -I searches.py --suite premise-b      # one suite
    python3 -I searches.py --suite deep           # opt-in, about fourteen minutes

Every result describes the protocol *as modelled at byte level* [model]; none is
evidence about silicon, an SD card, or the GD25Q64-class part on the device.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import codec  # noqa: E402
import differential as df  # noqa: E402
import system as sy  # noqa: E402

K = 1024
P = sy.Policy


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def safety(first):
    return sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))


def run(label, pol, depth, full=False, show=True):
    """Exhaustive search; full=True counts every outcome, else stop at the first safety finding."""
    t = time.time()
    out, _obs, first, n = sy.explore(pol, depth=depth, stop_first=not full, stop_on_stuck=False)
    log(f'  {label}: {time.time() - t:.1f}s')
    bad = safety(first)
    print(f'{label} | {pol} | depth={depth} nodes={n}')
    if full:
        print(f'   outcomes: {sy.fmt(out)}')
    else:
        print(f'   safety: {", ".join(bad) if bad else "clean"}')
    if show and bad:
        print(f'   first {bad[0]}:')
        for line in first[bad[0]]:
            print('      ', line)
    return bad


def suite_differential():
    print('== differential: byte model (oracle decisions, abstract faults) vs txn_model')
    for kw in (dict(slots=3), dict(slots=8, pick='next'), dict(slots=8, reserve=1)):
        pol, cfg = df.pair(**kw)
        print(f'traces {kw}: {df.trace_diff(pol, cfg) or "identical (6 switches)"}')
    for kw, depth in ((dict(slots=3), 3), (dict(slots=3, conservative=True), 2), (dict(slots=4, pick='next'), 2)):
        pol, cfg = df.pair(**kw)
        t = time.time()
        r = df.verdict_diff(pol, cfg, depth)
        log(f'  verdicts {kw}: {time.time() - t:.1f}s')
        print(f'verdicts {kw} depth={depth}: byte nodes={r["byte_nodes"]} abstract nodes={r["abstract_nodes"]}')
        print(f'   outcome kinds only in byte: {r["byte_only"] or "none"}; only in abstract: {r["abstract_only"] or "none"}')
        print(f'   byte:     {sy.fmt(r["byte"])}')
        print(f'   abstract: {sy.fmt(r["abstract"])}')


def suite_premise_b():
    print('== premise B: a record slot that reads blank may later read valid (marginal record, R-CORR)')
    print('   1txn = record programmed in one transaction; 2txn = two 64-byte transactions, check word last')
    for blank in ('oracle', 'ff', 'scrub-all', 'gc-all'):
        run(f'3 slots 1txn blank={blank}', P(slots=3, rec_chunk=128, blank=blank), 4)
    run('3 slots 2txn blank=ff', P(slots=3, rec_chunk=64, blank='ff'), 4)
    run('4 slots 1txn blank=ff', P(slots=4, rec_chunk=128, blank='ff'), 4)
    run('4 slots rotating 1txn blank=ff', P(slots=4, pick='next', rec_chunk=128, blank='ff'), 4)
    run('8 slots rotating 1txn blank=ff', P(slots=8, pick='next', rec_chunk=128, blank='ff'), 4)
    run('8 slots rotating 1txn blank=scrub-all', P(slots=8, pick='next', rec_chunk=128, blank='scrub-all'), 4)


def suite_disable():
    print('== P3 disable rule with a marginal magic byte (R-CORR)')
    run('disable=read-check', P(slots=3, disable='read-check', rec_erase_faults=()), 2)
    run('disable=always', P(slots=3, disable='always', rec_erase_faults=()), 3)


def suite_skip():
    print('== verified-skip (G4) with marginal cells in staged units (lite faults)')
    run('skip=content', P(slots=3, skip='content', faults='lite', rec_erase_faults=()), 1)
    run('skip=oracle', P(slots=3, skip='oracle', faults='lite', rec_erase_faults=()), 2)
    run('skip=never', P(slots=3, skip='never', faults='lite', rec_erase_faults=()), 2)
    print('   rewrite-on-resume versus G5\' with one unreadable generation (gen_rot=1)')
    run('skip=never, gen_rot=1', P(slots=3, skip='never', gen_rot=1, faults='lite'), 2)
    run('skip=never, gen_rot=1, g5_recapture', P(slots=3, skip='never', gen_rot=1, faults='lite', g5_recapture=True), 3)


def suite_an500():
    print('== Renesas AN500 erase interruption (pre-program, over-erase) and BITLINE leakage')
    run('AN500 faults, no BITLINE', P(slots=3, faults='an500'), 2, full=True, show=False)
    run('AN500 + BITLINE 256K, contiguous slots (G1c as specified)', P(slots=3, faults='an500', phys_block=256 * K), 2,
        full=True)
    run('AN500 + BITLINE 256K, contiguous, recover_blank=abnormal',
        P(slots=3, faults='an500', phys_block=256 * K, recover_blank='abnormal'), 2, full=True, show=False)
    run('AN500 + BITLINE 256K, contiguous, F1 (blank=scrub-all)',
        P(slots=3, faults='an500', phys_block=256 * K, blank='scrub-all'), 2, full=True, show=False)
    run('AN500 + BITLINE 256K, slots 256K apart', P(slots=3, faults='an500', phys_block=256 * K,
                                                   rec_base=0x700000, rec_stride=256 * K), 2, full=True, show=False)
    run('AN500, F1 (blank=scrub-all), 1txn', P(slots=3, faults='an500', rec_chunk=128, blank='scrub-all'), 3)


def suite_bitline_units():
    print('== BITLINE on staged units: a leak from an interrupted image-unit erase makes live data misread')
    base = dict(slots=3, rec_chunk=64, blank='scrub-all', disable='always', skip='never', kill_hash=True,
                sd_barrier=True, g3c_absent=True, g5_recapture=True, gen_rot=1, faults='an500',
                phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K)
    run('3-slot candidate rules, slots spread, 1 unreadable generation', P(**base), 1)
    run('... plus g3c_late (G3c just before the first data unit)', P(**base, g3c_late=True), 2)


def suite_reads():
    print('== read models beyond R-CORR')
    run('R-THRESH, byte faults (G1c as specified)', P(slots=3, faults='byte', reads='thresh'), 1, full=True, show=False)
    run('R-BIT (magic reads 0xE9 first), lite faults', P(slots=3, faults='lite', reads='bit'), 2)
    run('R-BIT, lite faults, kill_hash', P(slots=3, faults='lite', reads='bit', kill_hash=True), 2)
    run('kill_hash, abstract faults (no new stop kinds)', P(slots=3, kill_hash=True), 3, full=True, show=False)


def suite_sd():
    print('== SD-REVERT: synced, read-back writes of the interrupted session revert at the power cut')
    run('SD-REVERT, unique ids', P(slots=3, sd_revert=1), 2)
    run('SD-REVERT, sd-counter ids', P(slots=3, sd_revert=1, gid='sd-counter'), 2, show=False)
    run('SD-REVERT + sd_barrier', P(slots=3, sd_revert=1, sd_barrier=True), 2)
    run('SD-REVERT + g3c_absent', P(slots=3, sd_revert=1, g3c_absent=True), 2, show=False)
    run('SD-REVERT + sd_barrier + g3c_absent', P(slots=3, sd_revert=1, sd_barrier=True, g3c_absent=True), 3)


def suite_codec():
    print('== torn-record study (codec.torn_study, 20000 random tears, seed 1)')
    for check, (_f, desc) in codec.CHECKS.items():
        for chunk in (64, 128):
            r = codec.torn_study(check, chunk, samples=20000, seed=1)
            states = {k: v for k, v in sorted(r.items()) if '-state:' in k or k.startswith(('random', 'all-00'))}
            print(f'check={check} rec_chunk={chunk}: {sy.fmt(states)}')
        print(f'   ({desc})')


CANDIDATE = dict(slots=8, reserve=1, pick='next', rec_chunk=64, blank='scrub-all', disable='always', skip='never',
                 kill_hash=True, sd_barrier=True, g3c_absent=True, g5_recapture=True, faults='byte', gen_rot=1,
                 sd_revert=1)


def suite_random():
    print('== seeded random storms: the candidate rule set, 8 + 1 rotating slots')
    print(f'   candidate: {CANDIDATE}')
    for label, extra, seed in (('R-CORR', {}, 7), ('R-THRESH', {'reads': 'thresh'}, 8),
                               ('AN500 + BITLINE, slots 256K apart', dict(faults='an500', phys_block=256 * K,
                                                                          rec_base=0x580000, rec_stride=256 * K), 9)):
        pol = P(**{**CANDIDATE, **extra})
        t = time.time()
        bad, ex = sy.random_runs(pol, 20000, 8, seed=seed)
        log(f'  random {label}: {time.time() - t:.1f}s')
        print(f'{label} (20000 runs, <= 8 faults, seed {seed}): {sy.fmt(bad)}')
        for v, (run_no, tr) in sorted(ex.items()):
            print(f'   example {v} (run {run_no}):')
            for line in tr:
                print('      ', line)


def suite_deep():
    """Opt-in (not in 'all'; about fourteen minutes): two-transaction records with the
    natural blank rule, deeper and under R-THRESH with finer erase faults."""
    print('== deep: two-transaction records, natural blank rule')
    run('3 slots 2txn blank=ff', P(slots=3, rec_chunk=64, blank='ff'), 5)
    run('3 slots 2txn blank=ff, R-THRESH, erases weak1-3',
        P(slots=3, rec_chunk=64, blank='ff', reads='thresh', rec_erase_faults=('weak1', 'weak2', 'weak3')), 4)


SUITES = {'differential': suite_differential, 'premise-b': suite_premise_b, 'disable': suite_disable,
          'skip': suite_skip, 'an500': suite_an500, 'bitline-units': suite_bitline_units, 'reads': suite_reads, 'sd': suite_sd, 'codec': suite_codec,
          'random': suite_random}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--suite', default='all', choices=['all', 'deep'] + list(SUITES))
    args = ap.parse_args()
    t0 = time.time()
    for name, fn in SUITES.items():
        if args.suite in ('all', name):
            log(f'suite {name}')
            fn()
    if args.suite == 'deep':
        suite_deep()
    log(f'total {time.time() - t0:.0f}s')


if __name__ == '__main__':
    sys.exit(main())
