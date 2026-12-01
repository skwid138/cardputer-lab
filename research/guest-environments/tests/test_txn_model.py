"""Fast, deterministic regression checks for the guest-environment transaction model.

Run from the repository root (stdlib only, a few seconds):

    python3 -m unittest discover -s research/guest-environments/tests -v

Deeper exhaustive and random runs stay manual (models/deep_runs.py).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'models'))

import txn_model as tm  # noqa: E402


def leaving_state(cfg, *, a_capture_corrupt):
    """A has written ('A', 5) and has a committed capture of exactly that data.

    Launcher already wrote LEAVING(A->B) and disabled A (magic 0x00).
    """
    s = tm.initial_state(cfg)
    a0 = tm.gen_by_id(s, ('g', 'A0'))
    live = ('A', 5)
    cap = tm.Gen(('g', 'A5'), 'A', live, live, a0.gid)
    leaving = tm.Rec(2, 'LEAVING', 'A', a0.gid, 'B', None, 2)
    return s._replace(
        magic='00', data=live, nvs=live, lra=(s.lra[0], leaving),
        gens=s.gens | {cap}, heads=(('A', cap.gid), ('B', ('g', 'B0'))),
        ghost=(('A', (live, live)), ('B', (('B', 0), ('B', 0)))), ver=6, sdseq=2,
        corrupt=frozenset({cap.gid}) if a_capture_corrupt else frozenset(),
    ), cap


def staging_records(trace, s_end):
    """Every STAGING record the session programmed, in order."""
    out = []
    for i, (_s, op) in enumerate(trace):
        if op.name.startswith('prog-lra') and ':STAGING' in op.name:
            nxt = trace[i + 1][0] if i + 1 < len(trace) else s_end
            slot = int(op.name[len('prog-lra')])
            out.append(nxt.lra[slot])
    return out


class CorruptGenerations(unittest.TestCase):
    """Review item (b): a generation's existence is not its integrity."""

    def test_leave_does_not_reuse_an_unreadable_capture(self):
        cfg = tm.Cfg('P')
        s, cap = leaving_state(cfg, a_capture_corrupt=True)
        trace, s_end, status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(status, 'switched')
        recs = staging_records(trace, s_end)
        self.assertTrue(recs, 'the session should have written STAGING')
        self.assertNotEqual(recs[0].gen, cap.gid, 'STAGING must not reference an unreadable generation')
        self.assertIn('sd-commit', [op.name for _s, op in trace], 'live data must be captured again')

    def test_leave_reuses_an_intact_capture(self):
        cfg = tm.Cfg('P')
        s, cap = leaving_state(cfg, a_capture_corrupt=False)
        trace, s_end, status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(status, 'switched')
        self.assertEqual(staging_records(trace, s_end)[0].gen, cap.gid)
        self.assertNotIn('sd-commit', [op.name for _s, op in trace])

    def test_rot_only_forgets_writes_whose_only_copy_it_destroyed(self):
        cfg = tm.Cfg('P')
        s, cap = leaving_state(cfg, a_capture_corrupt=False)
        overwritten = s._replace(data=('B', 0), nvs=('B', 0))   # cap is now A's only copy
        spare = tm.Gen(('g', 'A5b'), 'A', ('A', 5), ('A', 5), cap.gid)
        with_spare = overwritten._replace(gens=overwritten.gens | {spare})
        rotten, lost = tm.rot(with_spare, cap.gid)               # a second copy survives
        self.assertEqual(lost, [])
        self.assertEqual(dict(rotten.ghost)['A'], (('A', 5), ('A', 5)))
        rotten, lost = tm.rot(s, cap.gid)                        # A's data is still live
        self.assertEqual(lost, [])
        rotten, lost = tm.rot(overwritten, ('g', 'B0'))           # unrelated generation
        self.assertEqual(lost, [])
        self.assertIsNotNone(dict(rotten.ghost)['A'])
        rotten, lost = tm.rot(overwritten, cap.gid)              # the only copy
        self.assertEqual(lost, ['A'])
        self.assertIsNone(dict(rotten.ghost)['A'])
        self.assertIsNone(tm.check_inv3(rotten))

    def test_inv3_does_not_count_an_unreadable_copy(self):
        cfg = tm.Cfg('P')
        s, cap = leaving_state(cfg, a_capture_corrupt=True)
        overwritten = s._replace(data=('B', 0), nvs=('B', 0))
        self.assertIsNotNone(tm.check_inv3(overwritten))
        intact = overwritten._replace(corrupt=frozenset())
        self.assertIsNone(tm.check_inv3(intact))


def staging_state(cfg, *, a_live, a_gen_corrupt, b_staged, b_gen_corrupt):
    """STAGING(A@g' -> B@B0) is authoritative; A is disabled.

    a_live: A's data, captured as g'.  b_staged: B's image, data and nvs are already
    fully staged, with only the commit missing.
    """
    s = tm.initial_state(cfg)
    gA = tm.Gen(('g', 'A5'), 'A', a_live, a_live, ('g', 'A0'))
    b0 = ('B', 0)
    staging = tm.Rec(3, 'STAGING', 'A', gA.gid, 'B', ('g', 'B0'), 3)
    leaving = tm.Rec(2, 'LEAVING', 'A', ('g', 'A0'), 'B', None, 2)
    corrupt = set()
    if a_gen_corrupt:
        corrupt.add(gA.gid)
    if b_gen_corrupt:
        corrupt.add(('g', 'B0'))
    kw = dict(magic='00', data=a_live, nvs=a_live)
    if b_staged:
        kw = dict(magic='FF', hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0)
    return s._replace(
        lra=(staging, leaving), gens=s.gens | {gA}, heads=(('A', gA.gid), ('B', ('g', 'B0'))),
        ghost=(('A', (a_live, a_live)), ('B', (b0, b0))), ver=6, sdseq=3,
        corrupt=frozenset(corrupt), **kw)


class UnreadableGenerationsDuringStaging(unittest.TestCase):
    """2026-12-01 hardening guards G3c and G5' (each has a mutant below)."""

    def test_fully_staged_target_rolls_forward_when_its_file_becomes_unreadable(self):
        cfg = tm.Cfg('P')
        s = staging_state(cfg, a_live=('A', 5), a_gen_corrupt=False, b_staged=True, b_gen_corrupt=True)
        trace, s_end, status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(status, 'switched')
        self.assertEqual((s_end.data, s_end.nvs), (('B', 0), ('B', 0)))
        self.assertIsNone(tm.check_inv3(s_end))

    def test_researched_rule_rolls_back_over_the_only_readable_copy(self):
        cfg = tm.Cfg('P', mutants=['strict_source'])
        s = staging_state(cfg, a_live=('A', 5), a_gen_corrupt=False, b_staged=True, b_gen_corrupt=True)
        _trace, s_end, _status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(tm.check_inv3(s_end), 'INV3:writes-of-B-only-in-unreadable-generation')

    def test_unreadable_outgoing_capture_is_replaced_before_any_data_is_overwritten(self):
        cfg = tm.Cfg('P')
        s = staging_state(cfg, a_live=('A', 5), a_gen_corrupt=True, b_staged=False, b_gen_corrupt=False)
        trace, s_end, status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(status, 'switched')
        names = [op.name for _s, op in trace]
        self.assertLess(names.index('sd-commit'), names.index("data:=('B', 0)"))
        self.assertIsNone(tm.check_inv3(s_end))

    def test_without_reverify_the_outgoing_writes_are_lost(self):
        cfg = tm.Cfg('P', mutants=['no_reverify'])
        s = staging_state(cfg, a_live=('A', 5), a_gen_corrupt=True, b_staged=False, b_gen_corrupt=False)
        _trace, s_end, _status = tm.run_session(s, cfg, {}, 'B')
        self.assertEqual(tm.check_inv3(s_end), 'INV3:writes-of-A-only-in-unreadable-generation')


class Baseline(unittest.TestCase):
    """Small-bound versions of the published results (the full runs are in results/)."""

    def violations(self, cfg, depth, intents=('B', 'A')):
        _out, _obs, first, _nodes = tm.explore(cfg, intents=intents, depth=depth, stop_first=False)
        return sorted(k for k in first if k.startswith(('INV', 'STUCK', 'error')))

    def test_p_is_clean(self):
        self.assertEqual(self.violations(tm.Cfg('P'), 3), [])

    def test_p_with_target_corrupted_mid_switch_is_clean(self):
        self.assertEqual(self.violations(tm.Cfg('P', corrupt_mid=True), 3), [])

    def test_p_with_resident_needs_b1_prime(self):
        self.assertEqual(self.violations(tm.Cfg('P', keyboot='B1p', resident=True), 3), [])
        self.assertTrue(self.violations(tm.Cfg('P', keyboot='B1', resident=True), 2))

    def test_d_loses_writes_under_marginal_records(self):
        v = self.violations(tm.Cfg('D'), 3)
        self.assertIn('INV3:lost-writes-of-A', v)
        self.assertIn('INV1:B-ran-on-wrong-or-torn-data', v)

    def test_d_is_clean_when_torn_writes_read_invalid(self):
        self.assertEqual(self.violations(tm.Cfg('D', unstable=False), 3), [])

    def test_hardened_p_is_clean_with_one_unreadable_generation(self):
        self.assertEqual(self.violations(tm.Cfg('P', gen_rot=1), 3), [])

    def test_hardened_p_only_stops_for_the_owner_when_two_generations_are_unreadable(self):
        v = self.violations(tm.Cfg('P', gen_rot=2), 3)
        self.assertEqual(v, ['STUCK:recovery:rollback-source-unavailable'])

    def test_researched_p_loses_writes_once_generations_can_become_unreadable(self):
        researched = ['reuse_unreadable', 'strict_source', 'no_reverify']
        self.assertTrue(self.violations(tm.Cfg('P', corrupt_mid=True, mutants=researched), 2))


class Mutants(unittest.TestCase):
    """Every guard of P, removed in turn, must produce a violation (targeted mutation checks)."""

    KILLED = [
        (['no_RP'], {}), (['rp_other_slot'], {}), (['enable_before_commit'], {}),
        (['no_invalidate'], {}), (['stale_capture'], {}), (['skip_unverified'], {}),
        (['restage_in_active'], {}), (['lowest_seq'], {}), (['slot0_first'], {}),
        (['no_precheck', 'fresh_on_missing'], {'gen_corrupt': True}),
        (['fresh_on_missing'], {'corrupt_mid': True}),
        (['no_weak_refuse'], {'weak': True}),
        (['no_scrub', 'noskip'], {}),
        (['reuse_unreadable'], {'gen_rot': 1}),
        (['strict_source'], {'gen_rot': 1}),
        (['no_reverify'], {'gen_rot': 1}),
    ]

    def test_each_guard_is_needed(self):
        for mutants, kw in self.KILLED:
            with self.subTest(mutants=mutants):
                _out, _obs, first, _n = tm.explore(tm.Cfg('P', mutants=mutants, **kw), depth=3, stop_first=True)
                self.assertTrue(first, f'mutant {mutants} survived to depth 3')

    def test_documented_equivalent_mutants_survive_alone(self):
        for m in ('noskip', 'no_scrub'):
            with self.subTest(mutant=m):
                _out, _obs, first, _n = tm.explore(tm.Cfg('P', mutants=[m]), depth=3, stop_first=True)
                self.assertFalse(first)


if __name__ == '__main__':
    unittest.main()
