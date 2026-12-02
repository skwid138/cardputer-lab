"""Fast, deterministic regression checks for the guest-environment transaction model.

Run from the repository root (stdlib only, a few seconds):

    python3 -m unittest discover -s research/guest-environments/tests -v

Deeper exhaustive and random runs stay manual (models/deep_runs.py).
"""

import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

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


def g1c_enable_pending(slots):
    """firm='copy': ACTIVE(B) (slot 0, completely programmed) over STAGING(A->B)
    (slot 1), other slots blank; B fully staged; a torn enable left B's magic
    marginal.  The premise-R counterexample's starting point."""
    cfg = tm.Cfg('P', firm='copy', slots=slots, reprogram_torn='invalid')
    s = tm.initial_state(cfg)
    b0 = ('B', 0)
    active = tm.Rec(4, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)
    staging = tm.Rec(3, 'STAGING', 'A', ('g', 'A0'), 'B', ('g', 'B0'), 3)
    return cfg, s._replace(magic=('U', 'E9', 'XE'), hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0,
                           lra=(active, staging) + (None,) * (slots - 2),
                           ghost=(('A', (('A', 0),) * 2), ('B', (b0, b0))), sdseq=3)


def stop_kinds(first):
    return sorted(k for k in first if k.startswith('STUCK'))


def safety_kinds(first):
    return sorted(k for k in first if k.startswith(('INV', 'error')))


class PremiseRDesignOut(unittest.TestCase):
    """G1c (firm='copy'): firm by appending a copy, never by re-programming in place."""

    def test_g1c_firms_by_copy_into_a_blank_slot(self):
        cfg, s = g1c_enable_pending(3)
        trace, s_end, status = tm.run_session(s, cfg, {'magic': False}, 'B')
        names = [op.name for _s, op in trace]
        self.assertEqual(status, 'enabled')
        self.assertFalse([n for n in names if n.startswith('reprog-lra')])
        self.assertEqual(names[:4], ['erase-lra2', 'prog-lra2:ACTIVEB->', 'gc-lra0', 'gc-lra1'])
        self.assertEqual([r is not None for r in s_end.lra], [False, False, True])

    def test_a_torn_copy_leaves_the_committed_record_untouched(self):
        """The premise-R counterexample replayed under G1c: no guest runs under STAGING."""
        cfg, s = g1c_enable_pending(3)
        trace, _s, _status = tm.run_session(s, cfg, {'magic': False}, 'B')
        before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra2'))
        self.assertEqual(len(prog.torn), 2)
        for torn in prog.torn:
            after = torn(before)
            self.assertEqual(after.lra[:2], s.lra[:2])
            for res in tm.resolutions(after):
                target = tm.keyboot(after, cfg, 'O', res)
                if target not in ('L', 'R'):
                    self.assertIsNone(tm.guest_run(after, cfg, res, target[1], None)[1])

    def test_g1c_stops_rather_than_erase_a_valid_record(self):
        cfg, s = g1c_enable_pending(3)
        copy = tm.Rec(5, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)
        full = s._replace(lra=(s.lra[0], s.lra[1], ('U', copy)))   # a torn copy that reads valid
        trace, s_end, status = tm.run_session(full, cfg, {'magic': False}, 'B')
        self.assertEqual(status, 'wait:no-blank-record-slot')
        self.assertEqual((trace, s_end), ([], full))

    def test_g1c_is_safe_without_premise_r(self):
        for label, cfg, depth in (
                ('marginal programs', tm.Cfg('P', firm='copy', slots=3, reprogram_torn='invalid'), 3),
                ('conservative profile', tm.Cfg('P', firm='copy', slots=3, reprogram_torn='invalid',
                                                erase_torn=True, gen_rot=1), 2),
                ('resident + B1p', tm.Cfg('P', firm='copy', slots=3, reprogram_torn='invalid',
                                          keyboot='B1p', resident=True), 2)):
            with self.subTest(label):
                _out, _obs, first, _n = tm.explore(cfg, depth=depth, stop_first=False)
                self.assertEqual(safety_kinds(first), [])
                self.assertIn(stop_kinds(first), ([], ['STUCK:wait:no-blank-record-slot']))

    def test_the_reprogram_fault_class_has_nothing_to_act_on_in_copy_mode(self):
        runs = [tm.explore(tm.Cfg('P', firm='copy', slots=3, reprogram_torn=m), depth=2, stop_first=False)[0]
                for m in ('none', 'invalid')]
        self.assertEqual(runs[0], runs[1])

    def test_each_record_slot_buys_one_more_fault_before_a_stop(self):
        for slots in (2, 3, 4):
            with self.subTest(slots=slots):
                cfg = tm.Cfg('P', firm='copy', slots=slots, reprogram_torn='invalid')
                self.assertFalse(tm.explore(cfg, depth=slots - 2, stop_first=True)[2])
                first = tm.explore(cfg, depth=slots - 1, stop_first=True)[2]
                self.assertEqual(sorted(first), ['STUCK:wait:no-blank-record-slot'])

    def test_repeated_interrupted_firming_converges_once_a_session_completes(self):
        cfg, s = g1c_enable_pending(8)
        for n in range(5):                                       # five torn copies in a row
            trace, _s, _status = tm.run_session(s, cfg, {'magic': False}, 'B')
            before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra'))
            s = prog.torn[1](before)                             # marginal, reads valid
            for res in tm.resolutions(s):                        # whatever boots next is safe
                target = tm.keyboot(s, cfg, 'O', res)
                if target not in ('L', 'R'):
                    self.assertIsNone(tm.guest_run(s, cfg, res, target[1], None)[1])
        self.assertEqual(sum(r is not None for r in s.lra), 7)
        _trace, s_end, status = tm.run_session(s, cfg, {'magic': False}, 'B')   # one uninterrupted session
        self.assertEqual(status, 'enabled')
        self.assertEqual(sum(r is not None for r in s_end.lra), 1)
        self.assertTrue(tm.stable_for(s_end, cfg, 'B'))
        self.assertIsNone(tm.check_inv3(s_end))

    def test_torn_copies_that_read_invalid_are_scrubbed_and_never_fill_the_store(self):
        cfg, s = g1c_enable_pending(3)
        res = {'magic': False, ('lra', 2): False}                # the torn copy reads invalid
        for n in range(10):                                      # ten torn copies in a row
            trace, _s, _status = tm.run_session(s, cfg, res, 'B')
            names = [op.name for _s, op in trace]
            expected = (['scrub-lra2'] if n else []) + ['erase-lra2', 'prog-lra2:ACTIVEB->']
            self.assertEqual(names[:len(expected)], expected)
            before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra'))
            s = prog.torn[1](before)
        trace, s_end, status = tm.run_session(s, cfg, res, 'B')  # one uninterrupted session
        self.assertEqual(trace[0][1].name, 'scrub-lra2')
        self.assertEqual(status, 'enabled')
        self.assertTrue(tm.stable_for(s_end, cfg, 'B'))


class StoppedStateHarness(unittest.TestCase):
    """explore() must keep checking a device that Launcher left stopped (G1c wait)."""

    def explore_with_sessions(self, sessions):
        cfg = tm.Cfg('P', firm='copy', slots=3)
        calls = iter(sessions)
        with mock.patch.object(tm, 'run_session', lambda s, *_a, **_k: next(calls)(s)):
            return tm.explore(cfg, depth=0, stop_first=False)[2]

    def test_every_boot_out_of_a_stopped_state_is_checked(self):
        def stop_in_an_unsafe_state(s):
            b = ('B', 1)
            staging = tm.Rec(3, 'STAGING', 'A', ('g', 'A0'), 'B', ('g', 'B0'), 3)
            return [], s._replace(magic='E9', hdr='B', body=('B',) * 2, data=b, nvs=b,
                                  lra=(staging, None, None)), 'wait:no-blank-record-slot'
        first = self.explore_with_sessions([stop_in_an_unsafe_state] * 3)
        self.assertIn('INV2:B-ran-while-record-STAGING', first)

    def test_launcher_is_retried_after_a_stop_that_changed_flash(self):
        first = self.explore_with_sessions([
            lambda s: ([], s._replace(ver=s.ver + 1), 'wait:no-blank-record-slot'),
            lambda s: ([], s, 'error:retried'),
        ])
        self.assertIn('error:retried', first)


G1C_NO_R = dict(firm='copy', reprogram_torn='invalid')
ACTIVE_B = tm.Rec(4, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)


def enable_pending(cfg, lra):
    """g1c_enable_pending's device state (B staged, torn enable) with any record store."""
    s = tm.initial_state(cfg)
    b0 = ('B', 0)
    return s._replace(magic=('U', 'E9', 'XE'), hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0,
                      lra=tuple(lra), ghost=(('A', (('A', 0),) * 2), ('B', (b0, b0))), sdseq=3)


def op_names(trace):
    return [op.name for _s, op in trace]


class SlotStudy(unittest.TestCase):
    """2026-12-01 slot study (owner-adopted G1c, eight-slot research baseline)."""

    def test_variants_are_g1c_only_and_off_by_default(self):
        self.assertEqual(repr(tm.Cfg('P', firm='copy', slots=8)),
                         'P/kb=stock/res=0G/weak=0/nb=2/unst=1/mut=-/records=copyx8')
        for kw in (dict(slots=4, per_sector=2), dict(reserve=1), dict(pick='next'), dict(reread=True),
                   dict(disturb=True)):
            with self.subTest(**kw), self.assertRaises(AssertionError):
                tm.Cfg('P', **kw)

    # ---- owner-assisted recovery: reserve slots
    def test_a_full_store_stops_and_an_owner_confirmed_session_may_use_a_reserve_slot(self):
        cfg = tm.Cfg('P', slots=3, reserve=1, **G1C_NO_R)
        full = enable_pending(cfg, (ACTIVE_B, ('U', ACTIVE_B._replace(seq=5)), ('U', ACTIVE_B._replace(seq=6)), None))
        res = {'magic': False}
        self.assertEqual(tm.run_session(full, cfg, res, 'B'), ([], full, 'wait:no-blank-record-slot'))
        trace, s_end, status = tm.run_session(full, cfg, res, 'B', owner=True)
        self.assertEqual(status, 'enabled')
        self.assertEqual(op_names(trace)[:2], ['erase-lra3', 'prog-lra3:ACTIVEB->'])
        self.assertEqual([r is not None for r in s_end.lra], [False, False, False, True])
        self.assertTrue(tm.stable_for(s_end, cfg, 'B'))

    def test_the_owner_resolves_every_automatic_stop_until_s_plus_v_minus_1_faults(self):
        cfg = tm.Cfg('P', slots=2, reserve=1, **G1C_NO_R)
        out, _obs, first, _n = tm.explore(cfg, depth=1, stop_first=False)
        self.assertGreater(out['owner-checkpoint'], 0)   # the two automatic slots stop after one fault
        self.assertEqual(safety_kinds(first) + stop_kinds(first), [])
        self.assertEqual(stop_kinds(tm.explore(cfg, depth=2, stop_first=True)[2]),
                         ['STUCK:wait:no-blank-record-slot'])

    def test_reserve_policy_mutants(self):
        auto = tm.Cfg('P', slots=2, reserve=1, mutants=['reserve_auto'], **G1C_NO_R)
        self.assertEqual(tm.explore(auto, depth=1, stop_first=False)[0]['owner-checkpoint'], 0)
        unused = tm.Cfg('P', slots=2, reserve=1, mutants=['reserve_unused'], **G1C_NO_R)
        self.assertEqual(stop_kinds(tm.explore(unused, depth=1, stop_first=True)[2]),
                         ['STUCK:wait:no-blank-record-slot'])

    def test_random_runs_let_the_owner_confirm_after_a_stop(self):
        bad, _ex = tm.random_runs(tm.Cfg('P', slots=2, reserve=1, **G1C_NO_R), 300, 6, seed=3)
        self.assertGreater(bad['owner-confirmed'], 0)
        self.assertEqual([k for k in bad if str(k).startswith(('INV', 'error'))], [])

    # ---- wear levelling
    def test_rotation_spreads_record_erases_and_stays_safe(self):
        def erases(cfg):
            s, hits = tm.initial_state(cfg), Counter()
            for n in range(8):
                trace, s, status = tm.run_session(s, cfg, {}, 'BA'[n % 2])
                self.assertEqual(status, 'switched')
                hits.update(int(op.name.split('-lra')[1]) for _s, op in trace
                            if op.name.startswith(('erase-lra', 'gc-lra')))
            return hits
        self.assertEqual(sorted(erases(tm.Cfg('P', slots=4, **G1C_NO_R))), [0, 1])
        spread = erases(tm.Cfg('P', slots=4, pick='next', **G1C_NO_R))
        self.assertEqual(sorted(spread), [0, 1, 2, 3])
        self.assertEqual(len(set(spread.values())), 1)
        cfg = tm.Cfg('P', slots=3, pick='next', erase_torn=True, **G1C_NO_R)
        self.assertEqual(safety_kinds(tm.explore(cfg, depth=2, stop_first=False)[2]), [])

    # ---- liveness: re-read scrub
    def test_reread_scrubs_a_torn_record_that_reads_valid_but_never_a_solid_one(self):
        cfg = tm.Cfg('P', slots=3, reread=True, **G1C_NO_R)
        full = enable_pending(cfg, (ACTIVE_B, ('U', ACTIVE_B._replace(seq=5)), ('U', ACTIVE_B._replace(seq=6))))
        self.assertIn('reread', next(tm.resolutions(full, cfg)))
        self.assertEqual(tm.run_session(full, cfg, {'magic': False, 'reread': False}, 'B')[2],
                         'wait:no-blank-record-slot')
        trace, s_end, status = tm.run_session(full, cfg, {'magic': False, 'reread': True}, 'B')
        self.assertEqual(op_names(trace)[:3], ['scrub-lra1', 'erase-lra1', 'prog-lra1:ACTIVEB->'])
        self.assertEqual(status, 'enabled')
        self.assertTrue(tm.stable_for(s_end, cfg, 'B'))
        safe = tm.Cfg('P', slots=3, reread=True, erase_torn=True, **G1C_NO_R)
        self.assertEqual(safety_kinds(tm.explore(safe, depth=2, stop_first=False)[2]), [])
        any_record = tm.Cfg('P', slots=3, reread=True, mutants=['reread_any'], **G1C_NO_R)
        self.assertTrue(safety_kinds(tm.explore(any_record, depth=2, stop_first=False)[2]))

    # ---- log-structured packing
    def test_packing_orders_a_new_entry_after_an_unreadable_one(self):
        """Counterexample regression: with G1c's "authoritative seq + 1", a copy ties a
        torn entry that shares the authoritative sector and so cannot be scrubbed; a
        later boot can then regress to the torn decision and re-stage over B's writes."""
        torn = ('U', tm.Rec(5, 'LEAVING', 'B', ('g', 'B0'), 'A', None, 3))
        for mutants, seq in (([], 6), (['pack_seq_readable'], 5)):
            with self.subTest(mutants=mutants):
                cfg = tm.Cfg('P', slots=4, per_sector=2, mutants=mutants, **G1C_NO_R)
                s = enable_pending(cfg, (ACTIVE_B, torn, None, None))
                trace, s_end, status = tm.run_session(s, cfg, {'magic': False, ('lra', 1): False}, 'B')
                self.assertEqual(op_names(trace)[:3], ['erase-sec1', 'prog-lra2:ACTIVEB->', 'gc-sec0'])
                self.assertEqual((status, s_end.lra[2].seq), ('enabled', seq))
        tie = tm.Cfg('P', slots=8, per_sector=4, mutants=['pack_seq_readable'], **G1C_NO_R)
        self.assertIn('INV3:lost-writes-of-B', tm.explore(tie, depth=3, stop_first=True)[2])

    def test_packing_scrubs_a_sector_only_when_every_record_in_it_is_torn(self):
        cfg = tm.Cfg('P', slots=4, per_sector=2, **G1C_NO_R)
        older = tm.Rec(3, 'STAGING', 'A', ('g', 'A0'), 'B', ('g', 'B0'), 3)
        torn = ('U', tm.Rec(2, 'LEAVING', 'A', ('g', 'A0'), 'B', None, 2))
        res = {'magic': False, ('lra', 3): False}
        s = enable_pending(cfg, (ACTIVE_B, None, older, torn))
        self.assertNotIn('scrub-sec1', op_names(tm.run_session(s, cfg, res, 'B')[0]))
        s = enable_pending(cfg, (ACTIVE_B, None, None, torn))
        self.assertEqual(op_names(tm.run_session(s, cfg, res, 'B')[0])[0], 'scrub-sec1')

    def test_packing_never_scrubs_the_authoritative_sector_even_after_a_reread(self):
        cfg = tm.Cfg('P', slots=4, per_sector=2, reread=True, **G1C_NO_R)
        s = enable_pending(cfg, (('U', ACTIVE_B), None, None, None))   # marginal, reads valid now
        trace, s_end, status = tm.run_session(s, cfg, {'magic': False, 'reread': True}, 'B')
        self.assertEqual(op_names(trace)[0], 'prog-lra1:ACTIVEB->')
        self.assertEqual(status, 'enabled')

    def test_a_torn_sector_erase_leaves_every_record_in_it_marginal(self):
        cfg = tm.Cfg('P', slots=4, per_sector=2, erase_torn=True, **G1C_NO_R)
        s = enable_pending(cfg, (ACTIVE_B, None, ACTIVE_B._replace(seq=2), ACTIVE_B._replace(seq=3)))
        (torn,) = tm.sector_erase_torn(cfg, 1)
        self.assertEqual(torn(s).lra, (ACTIVE_B, None, ('U', s.lra[2]), ('U', s.lra[3])))

    def test_program_disturb_forces_one_record_per_sector(self):
        cfg = tm.Cfg('P', slots=4, per_sector=2, disturb=True, **G1C_NO_R)
        s = tm.initial_state(cfg)
        for n in range(4):
            trace, s, status = tm.run_session(s, cfg, {}, 'BA'[n % 2])
            for before, op in trace:
                if op.name.startswith('prog-lra'):
                    k = int(op.name[len('prog-lra')]) // 2
                    self.assertEqual(before.lra[2 * k:2 * k + 2], (None, None))
        same = tm.Cfg('P', slots=4, per_sector=2, disturb=True, mutants=['same_sector_append'], **G1C_NO_R)
        self.assertTrue(safety_kinds(tm.explore(same, depth=1, stop_first=False)[2]))

    def test_packing_fault_bound_is_k_minus_1_times_e_without_disturb_and_k_minus_1_with_it(self):
        for disturb, bound in ((False, 2), (True, 1)):
            with self.subTest(disturb=disturb):
                cfg = tm.Cfg('P', slots=4, per_sector=2, disturb=disturb, **G1C_NO_R)
                self.assertFalse(tm.explore(cfg, depth=bound - 1, stop_first=True)[2])
                self.assertEqual(stop_kinds(tm.explore(cfg, depth=bound, stop_first=True)[2]),
                                 ['STUCK:wait:no-blank-record-slot'])


PREFERRED = dict(slots=8, reserve=1, pick='next', **G1C_NO_R)


def torn_fill(cfg, s, n, intent='B', res=None):
    """n sessions, each cut during its first record program, leaving a torn record that reads valid."""
    for _ in range(n):
        trace, _s, _status = tm.run_session(s, cfg, res or {'magic': False}, intent)
        before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra'))
        s = prog.torn[1](before)
    return s


def full_store(cfg):
    """S - 1 torn copies that read valid fill the ordinary slots: automatic G1c stops."""
    s = enable_pending(cfg, (ACTIVE_B,) + (None,) * (cfg.slots + cfg.reserve - 1))
    return torn_fill(cfg, s, cfg.slots - 1)


def worst_reads(s):
    """Every torn record reads valid; the torn enable reads pending."""
    return {k: k != 'magic' for k in next(tm.resolutions(s))}


def held(s):
    return [i for i, v in enumerate(s.lra) if v is not None]


def no_boot_violation(s, cfg):
    return tm.check_stopped(s, cfg, Counter()) is None


class PreferredConfiguration(unittest.TestCase):
    """Owner decision 2026-12-01: G1c, 8 automatic slots + 1 owner-confirmed reserve, rotation."""

    def test_rotation_spreads_record_erases_over_the_ordinary_slots_and_never_touches_the_reserve(self):
        cfg = tm.Cfg('P', **PREFERRED)
        s, hits = tm.initial_state(cfg), Counter()
        for n in range(8):                                   # 8 switches = 24 records = 3 laps of 8 slots
            trace, s, status = tm.run_session(s, cfg, {}, 'BA'[n % 2])
            self.assertEqual(status, 'switched')
            hits.update(int(op.name.split('-lra')[1]) for _s, op in trace
                        if op.name.startswith(('erase-lra', 'gc-lra', 'scrub-lra')))
        self.assertEqual(dict(hits), {i: 6 for i in range(8)})   # 0.75 erases per switch each; slot 8 none

    def test_initiation_a_full_store_stops_without_writing_and_only_the_owner_session_uses_the_reserve(self):
        cfg = tm.Cfg('P', **PREFERRED)
        full = full_store(cfg)
        self.assertEqual(held(full), list(range(8)))
        res = worst_reads(full)
        self.assertEqual(tm.run_session(full, cfg, res, 'B'), ([], full, 'wait:no-blank-record-slot'))
        self.assertTrue(no_boot_violation(full, cfg))
        trace, s_end, status = tm.run_session(full, cfg, res, 'B', owner=True)
        self.assertEqual(status, 'enabled')
        self.assertEqual(op_names(trace), ['erase-lra8', 'prog-lra8:ACTIVEB->']
                         + [f'gc-lra{i}' for i in range(8)] + ['magic:=E9'])
        self.assertEqual(held(s_end), [8])
        self.assertTrue(tm.stable_for(s_end, cfg, 'B'))

    def test_an_owner_session_takes_an_ordinary_slot_its_own_scrub_freed_and_keeps_the_reserve(self):
        cfg = tm.Cfg('P', **PREFERRED)
        full = full_store(cfg)
        res = {**worst_reads(full), ('lra', 3): False}   # this session reads slot 3 as torn
        trace, s_end, status = tm.run_session(full, cfg, res, 'B', owner=True)
        self.assertEqual(op_names(trace)[:3], ['scrub-lra3', 'erase-lra3', 'prog-lra3:ACTIVEB->'])
        self.assertEqual((status, held(s_end)), ('enabled', [3]))

    def test_an_interrupted_reserve_write_is_safe_and_only_consumes_the_reserve_once_a_copy_reads_valid(self):
        cfg = tm.Cfg('P', erase_torn=True, **PREFERRED)         # erases can be torn too
        full = full_store(cfg)
        trace, _s, _status = tm.run_session(full, cfg, worst_reads(full), 'B', owner=True)
        outcome = {}
        for sb, op in trace:
            for name, f in [('crash-before', None)] + [(f'torn#{k}', g) for k, g in enumerate(op.torn)]:
                s = sb if f is None else f(sb)
                self.assertTrue(no_boot_violation(s, cfg), (op.name, name))
                res = worst_reads(s)
                _t, s1, auto = tm.run_session(s, cfg, res, 'B')
                if auto.startswith('wait:'):
                    owner_trace, _s2, owner = tm.run_session(s1, cfg, res, 'B', owner=True)
                    stopped = owner.startswith('wait:')
                    outcome[op.name, name] = 'unresolved' if stopped else 'owner-again'
                    if stopped:
                        self.assertEqual(owner_trace, [], 'a stopped owner session writes nothing')
                else:
                    outcome[op.name, name] = 'automatic'
        again, unresolved = 'owner-again', 'unresolved'
        expected = {('erase-lra8', 'crash-before'): again, ('erase-lra8', 'torn#0'): again,
                    ('prog-lra8:ACTIVEB->', 'crash-before'): again,
                    ('prog-lra8:ACTIVEB->', 'torn#0'): again,             # the copy reads invalid
                    ('prog-lra8:ACTIVEB->', 'torn#1'): unresolved,        # the copy reads valid
                    ('gc-lra0', 'crash-before'): unresolved,              # complete copy, no cleanup yet
                    ('gc-lra0', 'torn#0'): unresolved}
        self.assertEqual({k: v for k, v in outcome.items() if v != 'automatic'}, expected)

    def test_the_reserve_is_rearmed_by_the_cleanup_after_the_next_completed_record(self):
        cfg = tm.Cfg('P', **PREFERRED)
        full = full_store(cfg)
        _t, recovered, _st = tm.run_session(full, cfg, worst_reads(full), 'B', owner=True)
        used, _v = tm.guest_run(recovered, cfg, {}, 'B', Counter())
        trace, s_end, status = tm.run_session(used, cfg, {}, 'A')
        self.assertEqual(op_names(trace)[:3], ['erase-lra0', 'prog-lra0:LEAVINGB->A', 'gc-lra8'])
        self.assertEqual(status, 'switched')
        self.assertIsNone(s_end.lra[8])

    def test_no_usable_reserve_every_session_stops_without_writing_and_every_boot_stays_safe(self):
        cfg = tm.Cfg('P', **PREFERRED)
        full = full_store(cfg)
        trace, _s, _st = tm.run_session(full, cfg, worst_reads(full), 'B', owner=True)
        # (a) S + V - 1 = 8 faults: 7 torn copies, then a torn reserve copy that reads valid.
        consumed = next(op.torn[1](sb) for sb, op in trace if op.name.startswith('prog-lra8'))
        # (b) the same count in the window before re-arming: recovered, then 8 torn records in the next switch.
        _t, recovered, _st = tm.run_session(full, cfg, worst_reads(full), 'B', owner=True)
        used, _v = tm.guest_run(recovered, cfg, {}, 'B', Counter())
        window = torn_fill(cfg, used, 8, intent='A', res={})
        for label, s, intent in (('reserve consumed', consumed, 'B'), ('window', window, 'A')):
            with self.subTest(label):
                self.assertEqual(held(s), list(range(9)))
                res = worst_reads(s)
                for owner in (False, True):
                    self.assertEqual(tm.run_session(s, cfg, res, intent, owner=owner), ([], s, 'wait:no-blank-record-slot'))
                self.assertTrue(no_boot_violation(s, cfg))
        # Not necessarily permanent: a later boot on which a torn copy reads invalid scrubs it and proceeds.
        res = {**worst_reads(consumed), ('lra', 4): False}
        self.assertEqual(tm.run_session(consumed, cfg, res, 'B')[2], 'enabled')
        # A torn reserve copy that reads invalid is scrubbed like any other, and the owner may confirm again.
        res = {**worst_reads(consumed), ('lra', 8): False}
        trace, scrubbed, status = tm.run_session(consumed, cfg, res, 'B')
        self.assertEqual((op_names(trace), status), (['scrub-lra8'], 'wait:no-blank-record-slot'))
        self.assertEqual(tm.run_session(scrubbed, cfg, res, 'B', owner=True)[2], 'enabled')

    def test_combined_rules_exhaustively_where_owner_checkpoints_are_reachable(self):
        for slots in (2, 3):
            with self.subTest(slots=slots):
                cfg = tm.Cfg('P', slots=slots, reserve=1, pick='next', erase_torn=True, **G1C_NO_R)
                out, _obs, first, _n = tm.explore(cfg, depth=slots, stop_first=False)
                self.assertGreater(out['owner-checkpoint'], 0)
                self.assertEqual(safety_kinds(first), [])
                self.assertEqual(stop_kinds(first), ['STUCK:wait:no-blank-record-slot'])
                self.assertFalse(tm.explore(cfg, depth=slots - 1, stop_first=True)[2])   # S + V - 1 = S

    def test_out_of_a_stopped_store_the_owner_resolves_every_stop_unless_another_fault_lands(self):
        cfg = tm.Cfg('P', slots=3, reserve=1, pick='next', erase_torn=True, gen_rot=1, **G1C_NO_R)
        full = full_store(cfg)
        out, _obs, first, n_any = tm.explore(cfg, depth=0, stop_first=False, s0=full, mode='O')
        self.assertGreater(out['owner-checkpoint'], 0)
        self.assertEqual(sorted(first), [])
        n_launcher = tm.explore(cfg, depth=0, stop_first=False, s0=full, mode='L')[3]
        self.assertGreater(n_any, n_launcher)                  # 'O' also boots the guest first
        _out, _obs, first, _n = tm.explore(cfg, depth=1, stop_first=False, s0=full, mode='O')
        self.assertEqual(safety_kinds(first), [])
        self.assertEqual(stop_kinds(first), ['STUCK:wait:no-blank-record-slot'])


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

    def test_g1c_safety_guards_are_needed(self):
        for m in ('no_RP', 'reclaim_valid'):
            with self.subTest(mutant=m):
                cfg = tm.Cfg('P', firm='copy', slots=3, reprogram_torn='invalid', mutants=[m])
                self.assertTrue(safety_kinds(tm.explore(cfg, depth=3, stop_first=False)[2]))

    def test_g1c_liveness_guards_only_add_stops(self):
        """Removing scrub or GC never breaks safety (nothing valid is erased); it only
        fills the store sooner.  Documented as safety-equivalent mutants."""
        for m in ('copy_no_scrub', 'no_gc'):
            with self.subTest(mutant=m):
                cfg = tm.Cfg('P', firm='copy', slots=3, mutants=[m])
                self.assertEqual(safety_kinds(tm.explore(cfg, depth=3, stop_first=False)[2]), [])
        no_gc = tm.Cfg('P', firm='copy', slots=3, mutants=['no_gc'])
        self.assertEqual(sorted(tm.explore(no_gc, depth=0, stop_first=True)[2]), ['STUCK:wait:no-blank-record-slot'])
        cfg, s = g1c_enable_pending(3)
        no_scrub = tm.Cfg('P', firm='copy', slots=3, reprogram_torn='invalid', mutants=['copy_no_scrub'])
        copy = tm.Rec(5, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)
        torn = s._replace(lra=(s.lra[0], s.lra[1], ('U', copy)))
        res = {'magic': False, ('lra', 2): False}                # the torn copy reads invalid
        self.assertEqual(tm.run_session(torn, cfg, res, 'B')[2], 'enabled')
        self.assertEqual(tm.run_session(torn, no_scrub, res, 'B')[2], 'wait:no-blank-record-slot')


if __name__ == '__main__':
    unittest.main()
