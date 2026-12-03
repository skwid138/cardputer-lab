"""Minimized finding-8 counterexamples as deterministic regression cases (A.4, 2026-12-02).

RESEARCH ONLY [model].  Run from the parent directory:

    python3 -I -m unittest discover -s tests

W1: PR #36 finding 8 at depth 1 (+ one unreadable generation): an over-erasing body
    erase leaks onto the outgoing environment's live nvs; G3c reads it as "already
    overwritten" and staging destroys the only readable copy of B's writes.
W2: depth 2 (+ one unreadable generation): a torn ACTIVE record program, then an
    over-erasing body erase on the resumed STAGING session; G5' misreads the target's
    live units and the rollback overwrites the only copy of A's writes.
Storm witnesses: minimized schedules from the seed-9 storm (see results/), replayed
    step by step through a4.replay(..., retarget=True), the replay they were minimized
    with (their recorded trace indices are the original runs').
Replay: a freshly recorded schedule replays at its recorded trace indices, and a
    crash step that does not name the op at its index is refused (added 2026-12-03).
"""
import ast
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import a4  # noqa: E402

sy = a4.sy


def verdict(witness, extra):
    pol = sy.Policy(**{**a4.UNITS, **extra})
    s, r = witness(pol)
    legal = {}
    for idx, how in r.items():
        opts = {x for rr in sy.resolutions(s, pol) for k, x in rr.items() if k == idx}
        legal[idx] = how if how in opts else 1
    return a4.finish(s, pol, legal, 'A')


class Finding8Witnesses(unittest.TestCase):
    def test_w1_baseline_loses_b(self):
        self.assertIn('INV3:writes-of-B-only-in-unreadable-generation', verdict(a4.w1, {}))

    def test_w2_baseline_and_g3c_late_lose_a(self):
        for extra in ({}, dict(g3c_late=True)):
            self.assertIn('INV3:writes-of-A-only-in-unreadable-generation', verdict(a4.w2, extra))

    def test_w1_w2_closed_by_erase_first(self):
        for w in (a4.w1, a4.w2):
            self.assertNotIn('-> INV', verdict(w, dict(erase_first=True)))

    def test_w1_w2_closed_by_sd_intent(self):
        for w in (a4.w1, a4.w2):
            self.assertNotIn('-> INV', verdict(w, dict(intent='sd')))

    def test_w1_w2_stop_under_refuse_torn(self):
        self.assertTrue(verdict(a4.w1, dict(refuse_torn=True)).startswith('recovery:outgoing-copy-unreadable'))
        self.assertTrue(verdict(a4.w2, dict(refuse_torn=True)).startswith('recovery:target-copy-unreadable'))

    def test_w1_w2_closed_by_witness_copy(self):
        for w in (a4.w1, a4.w2):
            self.assertNotIn('-> INV', verdict(w, dict(witness=True)))

    def test_mutants_reopen_each_mitigation(self):
        # Targeted mutation check: disabling each guarded condition brings the loss back.
        self.assertIn('-> INV3', verdict(a4.w2, dict(erase_first=True, mutants=('no_erase_first',))))
        self.assertIn('-> INV3', verdict(a4.w2, dict(intent='sd', mutants=('no_intent_recover',))))
        self.assertIn('-> INV3', verdict(a4.w1, dict(refuse_torn=True, mutants=('no_refuse',))))
        self.assertIn('-> INV3', verdict(a4.w2, dict(refuse_torn=True, mutants=('no_refuse',))))


STORM = sorted((HERE / 'results').glob('witnesses-storm-seed*.json'))


def storm_case(c):
    return sy.Policy(**{**a4.CANDIDATE, **a4.STORM9, **c['extra']}), [ast.literal_eval(x) for x in c['minimized']]


@unittest.skipUnless(STORM, 'run a4.py classify first')
class StormWitnesses(unittest.TestCase):
    """Minimized seed-9 storm failures; each must still fail on the candidate rules."""

    def test_each_minimized_schedule_replays_its_violation(self):
        cases = [c for f in STORM for c in json.loads(f.read_text())]
        self.assertTrue(cases)
        for c in cases:
            pol, sched = storm_case(c)
            with self.subTest(seed=c['seed'], run=c['run'], mitigation=c['mitigation']):
                self.assertEqual(a4.replay(pol, sched, retarget=True), c['verdict'])

    def test_a_minimized_schedule_keeps_stale_indices(self):
        # Seed 9, erase_first, run 5637: minimization moved the gc-lra4 crash's op from
        # ops[17] to ops[15], so only the retargeting replay reproduces it.
        c = next(c for f in STORM for c in json.loads(f.read_text())
                 if (c['seed'], c['run'], c['mitigation']) == (9, 5637, 'erase_first'))
        pol, sched = storm_case(c)
        with self.assertRaises(a4.ReplayMismatch):
            a4.replay(pol, sched)
        self.assertEqual(a4.replay(pol, sched, retarget=True), c['verdict'])


class Replay(unittest.TestCase):
    """replay() re-executes a recorded schedule at its recorded trace indices."""

    def setUp(self):
        # Run 90 is the first failing run of the seed-9 storm (results/classify-seed9-none.txt).
        self.pol = sy.Policy(**{**a4.CANDIDATE, **a4.STORM9})
        _bad, recs = a4.random_runs_rec(self.pol, 91, 8, seed=9)
        self.verdict, _tr, self.sched, _faults = recs[90]

    def test_a_recorded_schedule_replays_its_violation(self):
        self.assertTrue(any(st[0] == 'crash' for st in self.sched))
        self.assertEqual(a4.replay(self.pol, self.sched), self.verdict)

    def test_a_crash_step_that_does_not_match_its_index_is_refused(self):
        j = next(j for j, st in enumerate(self.sched) if st[0] == 'crash')
        st = self.sched[j]
        for bad in (st[:6] + ('no-such-op',) + st[7:], st[:7] + (10_000,) + st[8:]):
            with self.subTest(step=bad[6:8]), self.assertRaises(a4.ReplayMismatch):
                a4.replay(self.pol, self.sched[:j] + [bad] + self.sched[j + 1:])


if __name__ == '__main__':
    unittest.main()
