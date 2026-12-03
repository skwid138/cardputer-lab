"""Replayed witnesses for the premise-B mitigation study (2026-12-02).  RESEARCH ONLY.

    python3 -I -m unittest test_premise_b_variants -v      (from this directory)

Drives variant/harness (PR #36's byte harness plus the variant Policy options).
Every statement is about the model [model], not about silicon.
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'variant' / 'harness'))
sys.path.insert(0, str(HERE))

import system as sy  # noqa: E402
from nor import LEVELS  # noqa: E402

import pbm  # noqa: E402

LO, HI = 1, LEVELS


def res(pol, **regions):
    return {sy.rec_sector(pol, int(n[3:])): {'lo': LO, 'hi': HI}[h] for n, h in regions.items()}


def crash(st, pol, r, intent, op_name, variant, sd_absent=False):
    s_in = st.copy()
    if sd_absent:
        s_in.sd.present = False
    trace, _s, _status = sy.run_session(s_in, pol, r, intent)
    for sb, op in trace:
        if op.name.startswith(op_name):
            for vname, s2 in sy.crash_variants(pol, sb, op):
                if vname == variant:
                    s2.sd.present = True
                    return s2
    raise AssertionError(f'{op_name} / {variant} not in {[op.name for _s, op in trace]}')


def pol2(**kw):
    """4 rotating slots, two-transaction records, G1c's natural blank rule, and the
    abstract profile plus a 1-level torn erase."""
    base = dict(slots=4, pick='next', rec_chunk=64, blank='ff', rec_erase_faults=('weak1', 'weak2'))
    return sy.Policy(**{**base, **kw})


class TwoTxnTornEraseWitness(unittest.TestCase):
    """Two-transaction records alone: 5 faults (4 torn second transactions, 1 torn
    1-level scrub erase) leave a STAGING copy that reads blank during the commit session
    and valid afterwards, with a seq above the commit."""

    def build(self, pol):
        s = sy.initial_state(pol)
        s = crash(s, pol, {}, 'B', 'prog-lra3:ACTIVEB', 'torn-prim1:weak2')                  # f1
        s = crash(s, pol, res(pol, lra3='hi'), 'B', 'prog-lra3:STAGING', 'torn-prim1:weak2', True)  # f2 seq4
        s = crash(s, pol, res(pol, lra3='lo'), 'B', 'prog-lra0:STAGING', 'torn-prim1:weak2', True)  # f3 seq5
        s = crash(s, pol, res(pol, lra0='lo', lra3='lo'), 'B', 'prog-lra1:STAGING', 'torn-prim1:weak2', True)  # f4 seq6
        # f5: slot 1 reads torn, slot 0 valid: the scrub erase of slot 1 is cut early
        s = crash(s, pol, res(pol, lra0='lo', lra1='hi', lra3='lo'), 'B', 'scrub-lra1', 'torn-prim0:weak1', True)
        return s

    def finish(self, s, pol):
        r = {k: HI for k in s.flash.weak_sectors()}       # every marginal slot reads its 'hi' way
        _tr, s, status = sy.run_session(s, pol, r, 'B')
        self.assertEqual(status, 'switched')
        s, v = sy.guest_run(s, pol, r, 'B')
        self.assertIsNone(v)
        r2 = {k: LO for k in s.flash.weak_sectors()}
        _tr, s, status = sy.run_session(s, pol, r2, 'A')
        return status, sy.check_inv3(s), r2

    def test_hidden_copy_reads_blank_then_valid_with_higher_seq(self):
        pol = pol2()
        s = self.build(pol)
        hi = sy.read_store(s.flash, pol, {k: HI for k in s.flash.weak_sectors()})
        lo = sy.read_store(s.flash, pol, {k: LO for k in s.flash.weak_sectors()})
        self.assertEqual(hi[1][0], 'blank')
        self.assertEqual((lo[1][0], lo[1][1].state, lo[1][1].seq), ('valid', 'STAGING', 6))

    def test_two_transaction_records_alone_lose_writes(self):
        pol = pol2()
        status, inv3, _r = self.finish(self.build(pol), pol)
        self.assertEqual(inv3, 'INV3:lost-writes-of-B')

    def test_mitigations_from_the_same_state(self):
        """Continue from the witness state (built with G1c's rules) under each variant's
        rules: which ones erase, retire or outrank the hidden copy?"""
        s = self.build(pol2())
        for name, kw in (('F1', dict(blank='scrub-all')), ('gc-all', dict(blank='gc-all')),
                         ('tomb', dict(blank='tomb'))):
            with self.subTest(name):
                status, inv3, _r = self.finish(s, pol2(**kw))
                self.assertIsNone(inv3)
        with self.subTest('epoch'), pbm.epoch_patch(True):
            status, inv3, _r = self.finish(s, pol2())
            self.assertIsNone(inv3)

    def test_same_schedule_built_under_epoch_rules(self):
        """The same 5-fault schedule, every session run with the epoch rules: the hidden
        STAGING copy still forms (it reads blank, then valid with seq 6) but its epoch is
        below the commit's, so ranking by (epoch, seq) keeps the commit."""
        for mode in ('sd', 'flash'):
            with self.subTest(mode), pbm.epoch_patch(mode):
                pol = pol2()
                s = self.build(pol)
                lo = sy.read_store(s.flash, pol, {k: LO for k in s.flash.weak_sectors()})
                self.assertEqual((lo[1][1].state, lo[1][1].seq), ('STAGING', 6))
                status, inv3, _r = self.finish(s, pol)
                self.assertIsNone(inv3)

    def test_epoch_ranking_is_what_matters(self):
        """Mutation check: build under the flash epoch rules, finish with plain seq ranking."""
        pol = pol2()
        with pbm.epoch_patch('flash'):
            s = self.build(pol)
        _st, inv3, _r = self.finish(s, pol)
        self.assertEqual(inv3, 'INV3:lost-writes-of-B')


if __name__ == '__main__':
    unittest.main()
