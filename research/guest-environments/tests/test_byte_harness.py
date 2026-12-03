"""Fast, deterministic regression checks for the byte-level fault harness.

Run from the repository root (stdlib only, a few seconds):

    python3 -m unittest discover -s research/guest-environments/tests -v

Each counterexample the harness found is replayed here as a fixed schedule (the
witness the exhaustive search printed; see results/byte-harness.txt), and each
candidate mitigation is checked from the same byte state.  Every result is about
the protocol as modelled at byte level [model], under the named fault assumptions
in harness/nor.py and harness/sdcard.py; none is evidence about real hardware.
Deeper searches stay manual (harness/searches.py).
"""

import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1] / 'harness'
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS.parent / 'models'))

import codec  # noqa: E402
import differential as df  # noqa: E402
import system as sy  # noqa: E402
from nor import LEVELS, Flash  # noqa: E402
from sdcard import SD, SDAbsent  # noqa: E402

K = 1024
LO, HI = 1, LEVELS


def res(pol, **regions):
    """A boot's read resolution by region name: lra<i>, s0, nvs, data -> 'lo'/'hi'/'leak'/value."""
    out = {}
    for name, how in regions.items():
        if name.startswith('lra'):
            idx = sy.rec_sector(pol, int(name[3:]))
        elif name.startswith('body'):
            idx = (sy.BODY + int(name[4:]) * sy.SECTOR) // sy.SECTOR
        else:
            idx = {'s0': sy.S0, 'nvs': sy.NVS, 'data': sy.DATA}[name] // sy.SECTOR
        out[idx] = {'lo': LO, 'hi': HI}.get(how, how)
    return out


def crash(st, pol, r, intent, op_name, variant, sd_absent=False):
    """Run a Launcher session and cut power during `op_name` with fault `variant`."""
    s_in = st.copy()
    if sd_absent:
        s_in.sd.present = False
    trace, _s, _status = sy.run_session(s_in, pol, r, intent)
    for sb, op in trace:
        if op.name == op_name:
            for vname, s2 in sy.crash_variants(pol, sb, op):
                if vname == variant:
                    s2.sd.present = True
                    return s2
    raise AssertionError(f'{op_name} / {variant} not in {[op.name for _s, op in trace]}')


def switched(tc, st, pol, r, intent):
    _trace, st, status = sy.run_session(st, pol, r, intent)
    tc.assertEqual(status, 'switched')
    return st


class NorSemantics(unittest.TestCase):
    def test_program_only_clears_bits_and_erase_sets_ff(self):
        f = Flash()
        f.apply(('prog', 0x1000, b'\xe9\x0f'))
        f.apply(('prog', 0x1000, b'\x00\xf0'))
        self.assertEqual(f.read(0x1000, 3), b'\x00\x00\xff')
        f.apply(('erase', 1))
        self.assertEqual(f.read(0x1000, 3), b'\xff\xff\xff')
        self.assertTrue(f.pristine(1))

    def test_transactions_are_at_most_64_bytes_and_never_cross_a_page(self):
        tx = Flash().transactions(0xF0, bytes(128))
        self.assertEqual([(a, len(d)) for _k, a, d in tx], [(0xF0, 16), (0x100, 64), (0x140, 48)])

    def test_a_weak_program_reads_as_intended_or_as_erased(self):
        f = Flash()
        f.tear(('prog', 0, b'LRA1'), 'weak2')
        self.assertEqual((f.read(0, 4, LO), f.read(0, 4, HI)), (b'LRA1', b'\xff' * 4))
        self.assertFalse(f.pristine(0))
        f.apply(('prog', 0, b'LRA1'))                       # a completed program firms it
        self.assertFalse(f.is_weak(0))

    def test_an_interrupted_erase_can_look_erased_and_read_old_content_later(self):
        f = Flash()
        f.apply(('prog', 0, b'\x12\x34'))
        f.tear(('erase', 0), 'weak2')
        self.assertEqual((f.read(0, 2, HI), f.read(0, 2, LO)), (b'\xff\xff', b'\x12\x34'))

    def test_an500_preprogram_interruption_programs_extra_bits(self):
        f = Flash(span=32)
        f.tear(('erase', 0), 'preprog')                    # AN500 6.2a: some cells programmed
        self.assertEqual(f.read(0, 32), bytes(16) + b'\xff' * 16)

    def test_an500_overerase_leaks_into_its_physical_block_until_a_completed_erase(self):
        f = Flash(phys_block=256 * K)
        f.apply(('prog', 0x1000, b'LRA1'))
        f.tear(('erase', 0), 'overerase')
        self.assertEqual(f.leak_victims(), [1])
        self.assertNotEqual(f.read(0x1000, 4, leak=True), b'LRA1')
        far = Flash(phys_block=256 * K)
        far.apply(('prog', 0x40000, b'LRA1'))
        far.tear(('erase', 0), 'overerase')
        self.assertEqual(far.leak_victims(), [])          # another physical block
        f.apply(('erase', 0))
        self.assertEqual((f.leak_victims(), f.read(0x1000, 4, leak=True)), ([], b'LRA1'))

    def test_an_8_mib_backing_file_round_trips(self):
        f = Flash()
        f.apply(('prog', 0x7F0000, b'LRA1'))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'flash.bin'
            f.save(p)
            self.assertEqual(p.stat().st_size, 8 * 1024 * 1024)
            self.assertEqual(Flash.load(p).read(0x7F0000, 5), b'LRA1\xff')


class SdStore(unittest.TestCase):
    def test_revert_tear_rot_and_absence(self):
        sd = SD({'a': b'old'})
        sd.write('a', b'new')
        sd.write('b', b'bbb')
        self.assertEqual(sd.read('a'), b'new')            # the read-back succeeds
        sd.revert('all')
        self.assertEqual((sd.read('a'), sd.read('b')), (b'old', None))
        sd.tear('c', b'cccc')
        self.assertEqual(sd.read('c'), b'cc')
        sd.rot('a')
        self.assertNotEqual(sd.read('a'), b'old')
        sd.present = False
        with self.assertRaises(SDAbsent):
            sd.read('a')


class HarnessInvariants(unittest.TestCase):
    def test_writes_held_only_by_marginal_cells_are_not_a_copy(self):
        """INV3 counts live data only when it reads the same at every threshold."""
        pol = sy.Policy(slots=3)
        s, _v = sy.guest_run(sy.initial_state(pol), pol, {}, 'A')    # A's latest: live only
        self.assertIsNone(sy.check_inv3(s))
        s.flash.tear(('erase', sy.DATA // sy.SECTOR), 'weak2')       # still reads 'lo' as A's
        self.assertEqual(sy.live(s.flash, {})[0], dict(s.ghost)['A'][0])
        self.assertEqual(sy.check_inv3(s), 'INV3:lost-writes-of-A')


class Differential(unittest.TestCase):
    """With the abstract model's own decisions and faults, both models agree."""

    def test_uninterrupted_switch_traces_match_txn_model(self):
        for kw in (dict(slots=3), dict(slots=8, pick='next'), dict(slots=8, reserve=1)):
            with self.subTest(**kw):
                self.assertIsNone(df.trace_diff(*df.pair(**kw)))

    def test_exhaustive_verdicts_match_txn_model(self):
        for kw in (dict(slots=3), dict(slots=3, conservative=True)):
            with self.subTest(**kw):
                r = df.verdict_diff(*df.pair(**kw), depth=2)
                self.assertEqual((r['byte_only'], r['abstract_only']), ([], []))
                stuck = 'STUCK:wait:no-blank-record-slot'
                self.assertEqual(r['byte'][stuck], r['abstract'][stuck])


class PremiseB(unittest.TestCase):
    """A record slot that reads blank can later read valid (independently found by
    track A as "premise B").  With the README's rule "a slot that reads 0xFF is
    blank", such a copy escapes scrub and cleanup and later outranks the commit."""

    POL = dict(slots=3, rec_chunk=128)          # one-transaction records, torn erases on

    def witness_until_commit(self, pol):
        s = sy.initial_state(pol)
        s = crash(s, pol, {}, 'B', 'gc-lra1', 'torn-prim0:weak2')
        s = crash(s, pol, res(pol, lra1='lo'), 'B', 'prog-lra2:STAGINGA->B', 'torn-prim0:weak2', sd_absent=True)
        s = crash(s, pol, res(pol, lra1='hi', lra2='lo'), 'B', 'prog-lra1:STAGINGA->B', 'torn-prim0:weak2',
                  sd_absent=True)
        return crash(s, pol, res(pol, lra1='lo', lra2='hi'), 'B', 'prog-lra2:STAGINGA->B', 'torn-prim0:weak2',
                     sd_absent=True)

    def finish(self, s, pol):
        r5 = res(pol, lra1='hi', lra2='hi')        # both torn copies read as erased
        s = switched(self, s, pol, r5, 'B')
        s, v = sy.guest_run(s, pol, r5, 'B')
        self.assertIsNone(v)
        r6 = {k: LO for k in s.flash.weak_sectors()}   # the hidden copy now reads valid
        _tr, s, status = sy.run_session(s, pol, r6, 'A')
        return status, sy.check_inv3(s)

    def test_witness_a_blank_reading_copy_outranks_the_commit(self):
        pol = sy.Policy(blank='ff', **self.POL)
        s4 = self.witness_until_commit(pol)
        hidden = sy.read_store(s4.flash, pol, {k: LO for k in s4.flash.weak_sectors()})[2][1]
        self.assertEqual((hidden.state, hidden.seq), ('STAGING', 6))
        self.assertEqual(sy.read_store(s4.flash, pol, res(pol, lra1='hi', lra2='hi'))[2][0], 'blank')
        self.assertEqual(self.finish(s4, pol), ('switched', 'INV3:lost-writes-of-B'))

    def test_f1_gc_all_and_the_oracle_rule_erase_the_hidden_copy(self):
        s4 = self.witness_until_commit(sy.Policy(blank='ff', **self.POL))
        for blank in ('scrub-all', 'gc-all', 'oracle'):
            with self.subTest(blank=blank):
                status, inv3 = self.finish(s4, sy.Policy(blank=blank, **self.POL))
                self.assertIsNone(inv3)

    def test_two_transaction_records_remove_the_torn_program_source_but_not_torn_erases(self):
        two, one = codec.torn_study('crc32', 64, samples=0), codec.torn_study('crc32', 128, samples=0)
        self.assertNotIn('prog-state:blank+exact', two)
        self.assertGreater(one['prog-state:blank+exact'], 0)
        self.assertGreater(two['erase-state:blank+exact'], 0)


class DisableReadBack(unittest.TestCase):
    """P3 "read back, re-program until stable" skips the disable when a marginal magic
    reads 0x00; the outgoing guest later boots under STAGING (2 faults, R-CORR)."""

    def witness(self, pol):
        s = switched(self, sy.initial_state(pol), pol, {}, 'B')
        s, _v = sy.guest_run(s, pol, {}, 'B')
        s = crash(s, pol, {}, 'A', 'magic:=00', 'torn-prim0:weak2')
        self.assertEqual(sy.keyboot(s, pol, 'O', res(pol, s0='hi')), ('G', 'B'))
        s, v = sy.guest_run(s, pol, res(pol, s0='hi'), 'B')        # allowed: LEAVING(B->A)
        self.assertIsNone(v)
        return crash(s, pol, res(pol, s0='lo'), 'A', 'erase-s0', 'crash-before')

    def test_witness_read_check_lets_the_guest_run_under_staging(self):
        pol = sy.Policy(slots=3, disable='read-check', rec_erase_faults=())
        s = self.witness(pol)
        self.assertEqual(sy.guest_run(s, pol, res(pol, s0='hi'), 'B')[1], 'INV2:B-ran-while-record-STAGING')

    def test_programming_0x00_unconditionally_firms_the_magic(self):
        pol = sy.Policy(slots=3, disable='always', rec_erase_faults=())
        s = self.witness(pol)
        self.assertFalse(s.flash.is_weak(sy.S0 // sy.SECTOR))
        self.assertEqual(sy.keyboot(s, pol, 'O', {}), 'L')


class VerifiedSkipOnMarginalUnits(unittest.TestCase):
    """G4 skips a unit that reads equal; a torn program can read complete on one boot
    (not modelled by txn_model: "marginal cells in data blocks")."""

    def witness(self, pol):
        s = switched(self, sy.initial_state(pol), pol, {}, 'B')
        s, _v = sy.guest_run(s, pol, {}, 'B')
        return crash(s, pol, {}, 'A', "nvs:=('A', 0)", 'torn-prim1:weak2')

    def test_witness_content_skip_commits_over_a_marginal_unit(self):
        pol = sy.Policy(slots=3, skip='content', faults='lite', rec_erase_faults=())
        s = switched(self, self.witness(pol), pol, res(pol, nvs='lo'), 'A')
        self.assertEqual(sy.guest_run(s, pol, res(pol, nvs='lo'), 'A')[1], 'INV1w:A-ran-on-marginal-cells')
        self.assertEqual(sy.guest_run(s, pol, res(pol, nvs='hi'), 'A')[1], 'INV1:A-ran-on-wrong-or-torn-data')

    def test_rewriting_every_unit_leaves_no_marginal_cells(self):
        pol = sy.Policy(slots=3, skip='never', faults='lite', rec_erase_faults=())
        s = switched(self, self.witness(pol), pol, res(pol, nvs='lo'), 'A')
        self.assertEqual(sy.marginal_cells(s.flash, pol.nb), [])
        self.assertIsNone(sy.guest_run(s, pol, {}, 'A')[1])


class RewriteOnResumeVersusG5Prime(unittest.TestCase):
    """The fix for verified-skip (rewrite every unit) conflicts with G5': when the
    target file is unreadable, the live units are its only readable copy, and a torn
    rewrite destroys them (2 faults).  txn_model avoids it only by disabling G5' under
    noskip, which is its killed strict_source mutant once generations can rot."""

    def witness(self, pol):
        s = switched(self, sy.initial_state(pol), pol, {}, 'B')
        s, _v = sy.guest_run(s, pol, {}, 'B')
        s = crash(s, pol, {}, 'A', 'prog-lra0:ACTIVEA->', 'torn-prim1:weak2')
        s, lost = sy.rot(s, ('g', 'A0'))                    # A's data is still live: not a media loss
        self.assertEqual(lost, [])
        return s

    def test_witness_rewriting_the_only_copy_loses_it(self):
        pol = sy.Policy(slots=3, skip='never', gen_rot=1, faults='lite')
        s = crash(self.witness(pol), pol, res(pol, lra0='hi'), 'A', "nvs:=('A', 0)", 'torn-prim1:weak2')
        self.assertEqual(sy.check_inv3(s), 'INV3:writes-of-A-only-in-unreadable-generation')

    def test_recapturing_before_the_rewrite_keeps_a_readable_copy(self):
        pol = sy.Policy(slots=3, skip='never', gen_rot=1, faults='lite', g5_recapture=True)
        s = crash(self.witness(pol), pol, res(pol, lra0='hi'), 'A', "nvs:=('A', 0)", 'torn-prim1:weak2')
        self.assertIsNone(sy.check_inv3(s))


class An500Bitline(unittest.TestCase):
    """Renesas AN500 6.2 (vendor statement, generic NOR, no data for this part): an
    over-erased sector leaks onto its physical block.  One interrupted cleanup erase
    makes the committed record misread, so the store reads empty."""

    def witness(self, pol):
        return crash(sy.initial_state(pol), pol, {}, 'B', 'gc-lra0', 'torn-prim0:overerase')

    def test_witness_one_fault_empties_the_store_for_that_boot(self):
        pol = sy.Policy(slots=3, faults='an500', phys_block=256 * K)
        s = self.witness(pol)
        r = res(pol, lra0='hi', lra1='leak')
        self.assertEqual(sy.run_session(s, pol, r, 'B')[2], 'recovery:no-record')
        self.assertEqual(sy.keyboot(s, pol, 'O', r), ('G', 'A'))
        self.assertEqual(sy.guest_run(s, pol, r, 'A')[1], 'INV2m:A-ran-while-its-record-misread')

    def test_slots_in_separate_physical_blocks_are_not_victims(self):
        pol = sy.Policy(slots=3, faults='an500', phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K)
        self.assertEqual(self.witness(pol).flash.leak_victims(), [])

    def test_re_erasing_blank_looking_slots_clears_the_leak(self):
        pol = sy.Policy(slots=3, faults='an500', phys_block=256 * K, recover_blank='abnormal')
        s = self.witness(pol)
        trace, s_end, status = sy.run_session(s, pol, res(pol, lra0='hi', lra1='leak'), 'B')
        self.assertEqual(trace[0][1].name, 'reerase-lra0')
        self.assertEqual(status, 'switched')
        self.assertEqual(s_end.flash.leaky, frozenset())


class BitlineFoolsLiveDataChecks(unittest.TestCase):
    """AN500 BITLINE on staged units, with one unreadable generation: an interrupted,
    over-erasing image-unit erase makes the outgoing environment's still-live nvs
    misread, so G3c concludes the data was already overwritten and staging destroys
    the only readable copy.  G3c just before the first data unit closes this window
    (the image erases have completed by then), but the same leak can fool G5' one
    step later; see results/byte-harness.txt.  Open [model]."""

    BASE = dict(slots=3, rec_chunk=64, blank='scrub-all', disable='always', skip='never', kill_hash=True,
                sd_barrier=True, g3c_absent=True, g5_recapture=True, gen_rot=1, faults='an500',
                phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K)

    def witness(self, pol):
        s = switched(self, sy.initial_state(pol), pol, {}, 'B')
        s, _v = sy.guest_run(s, pol, {}, 'B')
        _tr, s, status = sy.run_session(s, pol, {}, 'A')
        self.assertEqual(status, 'pause:sd-durability-barrier')     # B captured as gen 2
        s = crash(s, pol, {}, 'A', 'body1:=A', 'torn-prim0:overerase')
        s, lost = sy.rot(s, ('g', 2))
        self.assertEqual(lost, [])                                  # B's writes are still live
        return s

    def test_witness_a_leak_makes_g3c_stage_over_the_only_copy(self):
        pol = sy.Policy(**self.BASE)
        s = self.witness(pol)
        r = res(pol, nvs='leak', s0='lo', body0='lo', body1='lo')
        _tr, s, status = sy.run_session(s, pol, r, 'A')
        self.assertEqual(status, 'switched')
        self.assertEqual(sy.check_inv3(s), 'INV3:writes-of-B-only-in-unreadable-generation')

    def test_g3c_after_the_image_units_recaptures_first(self):
        pol = sy.Policy(**self.BASE, g3c_late=True)
        s = self.witness(pol)
        r = res(pol, nvs='leak', s0='lo', body0='lo', body1='lo')
        _tr, s, status = sy.run_session(s, pol, r, 'A')
        self.assertEqual(status, 'pause:sd-durability-barrier')     # re-captured B, then paused
        self.assertIsNone(sy.check_inv3(s))


class BitwiseMagicResurrection(unittest.TestCase):
    """R-BIT (per-bit adversarial reads): a torn erase of sector 0 can read as the
    outgoing image intact with its magic as 0xE9, so it boots under STAGING."""

    def witness(self, pol):
        return crash(sy.initial_state(pol), pol, {}, 'B', 'erase-s0', 'torn-prim0:weak2')

    def e9(self, s):
        return {sy.S0 // sy.SECTOR: (LO, s.flash.weak_mask(sy.S0 // sy.SECTOR) & 0xE9)}

    def test_witness_the_outgoing_image_boots_under_staging(self):
        pol = sy.Policy(slots=3, faults='lite', reads='bit')
        s = self.witness(pol)
        for t in (LO, HI):                                   # correlated reads never boot it
            self.assertEqual(sy.keyboot(s, pol, 'O', {sy.S0 // sy.SECTOR: t}), 'L')
        self.assertEqual(sy.keyboot(s, pol, 'O', self.e9(s)), ('G', 'A'))
        self.assertEqual(sy.guest_run(s, pol, self.e9(s), 'A')[1], 'INV2:A-ran-while-record-STAGING')

    def test_a_second_kill_byte_in_the_hash_sector_keeps_it_invalid(self):
        pol = sy.Policy(slots=3, faults='lite', reads='bit', kill_hash=True)
        s = self.witness(pol)
        self.assertEqual(sy.keyboot(s, pol, 'O', self.e9(s)), 'L')


class SdRevert(unittest.TestCase):
    """SD-REVERT: the card reverts the writes of the interrupted session (synced and
    read back), so one power cut after staging began loses the outgoing writes."""

    def test_witness_one_power_cut_loses_the_outgoing_writes(self):
        pol = sy.Policy(slots=3, sd_revert=1)
        s, _v = sy.guest_run(sy.initial_state(pol), pol, {}, 'A')
        s = crash(s, pol, {}, 'B', 'magic:=E9', 'torn-prim0:weak2')
        self.assertIsNone(sy.check_inv3(s))
        self.assertEqual(sy.check_inv3(sy.revert(s, 'all')), 'INV3:lost-writes-of-A')

    def test_barrier_and_g3c_absent_recapture_before_any_overwrite(self):
        pol = sy.Policy(slots=3, sd_revert=1, sd_barrier=True, g3c_absent=True)
        s, _v = sy.guest_run(sy.initial_state(pol), pol, {}, 'A')
        trace, s, status = sy.run_session(s, pol, {}, 'B')
        self.assertEqual(status, 'pause:sd-durability-barrier')
        self.assertFalse([op for _s, op in trace if op.name.startswith(('data:', 'nvs:', 'erase-s0'))])
        s = sy.revert(s, 'all')                               # the capture never became durable
        self.assertIsNone(sy.check_inv3(s))
        _tr, s, status = sy.run_session(s, pol, {}, 'B')    # G3c re-captures, then pauses again
        self.assertEqual(status, 'pause:sd-durability-barrier')
        s = switched(self, s, pol, {}, 'B')
        self.assertIsNone(sy.check_inv3(s))


class TornRecordAcceptance(unittest.TestCase):
    """Premise 3 (a torn record never reads as different valid content) holds for the
    CRC32 checks on every modelled tear, and fails without a check."""

    def test_crc32_never_accepts_a_tear_as_another_record(self):
        for check in ('crc32', 'crc32-raw'):
            r = codec.torn_study(check, 64, samples=2000)
            self.assertFalse([k for k in r if k.endswith(':OTHER')], check)
            self.assertEqual(r['all-00:torn'], 1)

    def test_magic_alone_accepts_torn_content(self):
        self.assertGreater(codec.torn_study('none', 64, samples=200)['random:OTHER'], 0)


if __name__ == '__main__':
    unittest.main()
