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


class RecordSlotFaults(unittest.TestCase):
    """Review item (a): record-slot operations the baseline treated as atomic."""

    def committed_enable_pending(self, cfg):
        """ACTIVE(B) (slot 0) over STAGING(A->B) (slot 1); B fully staged; a torn
        enable left B's magic marginal (reads 0xE9 on some boots)."""
        s = tm.initial_state(cfg)
        b0 = ('B', 0)
        active = tm.Rec(4, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)
        staging = tm.Rec(3, 'STAGING', 'A', ('g', 'A0'), 'B', ('g', 'B0'), 3)
        return s._replace(magic=('U', 'E9', 'XE'), hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0,
                          lra=(active, staging), ghost=(('A', (('A', 0),) * 2), ('B', (b0, b0))), sdseq=3)

    def test_rp_has_no_torn_variant_under_premise_r(self):
        cfg = tm.Cfg('P')
        trace, _s, _status = tm.run_session(self.committed_enable_pending(cfg), cfg, {'magic': False}, 'B')
        rp = [op for _s, op in trace if op.name.startswith('reprog-lra')]
        self.assertEqual([op.torn for op in rp], [()])

    def test_without_premise_r_a_torn_rp_lets_the_guest_run_under_an_older_record(self):
        cfg = tm.Cfg('P', reprogram_torn='marginal')
        s = self.committed_enable_pending(cfg)
        trace, _s, _status = tm.run_session(s, cfg, {'magic': False}, 'B')
        before, rp = next((sb, op) for sb, op in trace if op.name.startswith('reprog-lra'))
        torn = rp.torn[0](before)                     # power cut during the re-program
        res = {('lra', 0): False, 'magic': True}      # next boot: ACTIVE reads invalid, magic 0xE9
        self.assertEqual(tm.keyboot(torn, cfg, 'O', res), ('G', 'B'))
        _s2, violation = tm.guest_run(torn, cfg, res, 'B', None)
        self.assertEqual(violation, 'INV2:B-ran-while-record-STAGING')

    def test_both_record_degradations_are_injected_when_premise_r_is_dropped(self):
        cfg = tm.Cfg('P', reprogram_torn='invalid')
        s = self.committed_enable_pending(cfg)
        trace, _s, _status = tm.run_session(s, cfg, {'magic': False}, 'B')
        before, rp = next((sb, op) for sb, op in trace if op.name.startswith('reprog-lra'))
        self.assertEqual([f(before).lra[0] for f in rp.torn], [('U', before.lra[0]), None])

    def test_scrub_erase_can_be_torn(self):
        cfg = tm.Cfg('P', erase_torn=True)
        s = self.committed_enable_pending(cfg)
        s = s._replace(lra=(s.lra[0], ('U', s.lra[1])))
        trace, _s, _status = tm.run_session(s, cfg, {'magic': False, ('lra', 1): False}, 'B')
        before, scrub = next((sb, op) for sb, op in trace if op.name.startswith('scrub-lra'))
        self.assertEqual(scrub.name, 'scrub-lra1')
        self.assertEqual([f(before).lra[1] for f in scrub.torn], [before.lra[1]])

    def test_torn_slot_erase_leaves_the_old_record_marginal(self):
        cfg = tm.Cfg('P', erase_torn=True)
        s = tm.initial_state(cfg)
        ctx = tm.Ctx(s, cfg, {}, 'B')
        erase = next(tm.write_record(ctx, tm.Rec(0, 'LEAVING', 'A', ('g', 'A0'), 'B', None, 0)))
        self.assertEqual(erase.name, 'erase-lra1')
        s1 = s._replace(lra=(s.lra[0], s.lra[0]))
        self.assertEqual(erase.torn[0](s1).lra[1], ('U', s.lra[0]))
        self.assertEqual(tm.slot_erase_torn(tm.Cfg('P', erase_torn=True, unstable=False), 1), ())

    def test_p_is_clean_with_torn_slot_erases(self):
        _out, _obs, first, _n = tm.explore(tm.Cfg('P', erase_torn=True, gen_rot=1), depth=3, stop_first=False)
        self.assertEqual(sorted(first), [])

    def test_p_depends_on_premise_r(self):
        for mode in ('marginal', 'invalid'):
            with self.subTest(reprogram_torn=mode):
                _out, _obs, first, _n = tm.explore(tm.Cfg('P', reprogram_torn=mode), depth=2, stop_first=True)
                self.assertTrue(first)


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
