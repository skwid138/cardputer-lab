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
    step by step through a4.replay().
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


@unittest.skipUnless(STORM, 'run a4.py classify first')
class StormWitnesses(unittest.TestCase):
    """Minimized seed-9 storm failures; each must still fail on the candidate rules."""

    def test_each_minimized_schedule_replays_its_violation(self):
        cases = [c for f in STORM for c in json.loads(f.read_text())]
        self.assertTrue(cases)
        for c in cases:
            pol = sy.Policy(**{**a4.CANDIDATE, **a4.STORM9, **c['extra']})
            sched = [ast.literal_eval(x) for x in c['minimized']]
            with self.subTest(seed=c['seed'], run=c['run'], mitigation=c['mitigation']):
                self.assertEqual(a4.replay(pol, sched), c['verdict'])


if __name__ == '__main__':
    unittest.main()
