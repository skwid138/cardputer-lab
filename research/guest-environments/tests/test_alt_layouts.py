"""Regressions for the alternative lifecycle layouts R-data and D (#9, #77).

Run from the repository root (stdlib only, a few seconds):

    python3 -I -B -m unittest discover -s research/guest-environments/tests -p 'test_alt_layouts.py' -v

`lifecycle/alt_layouts.py` extends the Stage 0 model (`launcher_flows.py`, imported
unchanged) with fixed single-slot R-data and D layouts, the Stage 0 contract for one managed
slot, and a managed migration from C/S2 to R-data.  Every result is [model]: about the flows
as modelled, under Stage 0's fault assumptions (solid NOR faults, atomic NVS, SD durable after
a reboot, clean app exits), not about a device.  Synthetic images and states only.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lifecycle'))

import alt_layouts as alt  # noqa: E402
import launcher_flows as lf  # noqa: E402

F = lf.Design('hardened', slots='fixed')
FB = lf.Design('hardened', slots='fixed', barrier=True)
FM = alt.marked(F)
RD, D = 'R-data-fixed', 'D-fixed'
# Fast subset for the SD-revert checks: power-on, then the owner resumes (where the losses
# show); every reset class and mode, deep faults: lifecycle/alt_searches.py.
OWNER = dict(resets=('PO',), modes=('owner',))


def bad(out):
    return {k: v for k, v in out.items() if not k.startswith('ok')}


def cs2_in_use():
    st = lf.initial('C/S2', F)
    st, v = lf.do_step(st, F, ('use', 'bitpirate'))
    assert v is None
    return st


def cut(st, d, step, op_name, variant):
    """The state after power fails at `variant` of `op_name` during `step` (call inside `build`)."""
    st = alt.owner_intent(st, step)
    for t, _e, _s in alt.sessions(st, d, step[0], step[1:]):
        for sb, op in t:
            if op.name == op_name:
                for tag, s2 in lf.crash_variants(sb, op, lf.DEEP_PROG, lf.DEEP_ERASE):
                    if tag == variant:
                        return s2
    raise AssertionError(f'{op_name}/{variant} not in {step}')


def cut_then_owner(layout, st, d, step, op_name, variant, then, sd_revert=False):
    """Power fails at `variant` of `op_name` during `step`; the device powers on and the owner
    opens Launcher, which resumes, then carries on with `then`.  Returns (state, violation)."""
    with alt.build(layout):
        s2 = cut(st, d, step, op_name, variant)
        if sd_revert:
            s2.sd.revert('all')
        s3, v, _outcome = alt.after_cut(s2, d, 'PO', 'owner')
        return (s3, v) if v else alt.continue_scenario(s3, d, then)


class Layouts(unittest.TestCase):
    def test_capacities_on_stage0s_equal_assumptions(self):
        """Stage 0's prefix to 0x170000, `spiffs`/`mcdata` at 0x70000, 0x10000 kept at the end
        for the record region: R-data's slot is 0x5A0000 and D's 0x610000 [I arithmetic, as in
        Stage 0's table]; every modelled package fits; both tables parse."""
        for layout, size in ((RD, 0x5A0000), (D, 0x610000)):
            slot = next(e for e in alt.LAYOUTS[layout] if e[0] == alt.SLOT)
            self.assertEqual((slot[4], slot[3] + slot[4]), (size, 0x7F0000), layout)
            self.assertTrue(all(lf.PKG[a]['slot'] <= size for a in lf.APPS))
            with alt.build(layout):
                self.assertIsNotNone(lf.read_table(alt.initial(layout, F).fl), layout)

    def test_rdata_keeps_mcdata_the_first_and_lowest_spiffs_partition(self):
        """What cardlab's resident check requires (stock MeshCore mounts the first SPIFFS
        partition in table order), so the recovery tooling's resident rule still holds."""
        spiffs = [e for e in alt.LAYOUTS[RD] if e[1] == 1 and e[2] == 0x82]
        self.assertEqual(spiffs[0][0], 'mcdata')
        self.assertEqual(min(spiffs, key=lambda e: e[3])[0], 'mcdata')


class RdataMigration(unittest.TestCase):
    """R-data's one-time move of the identity's partition, against Stage 0's stock delete."""

    def test_copy_first_keeps_the_identity_listed_at_every_cut(self):
        out, first = alt.explore(RD, cs2_in_use(), F, ('migrate',), then=alt.AFTER_MIGRATION)
        self.assertEqual(set(bad(out)), {'STUCK:brick'})
        self.assertEqual(first['STUCK:brick'][1], 'writing-table')

    def test_writing_the_table_before_copying_leaves_the_identity_in_no_table(self):
        out, first = alt.explore(RD, cs2_in_use(), F, ('migrate-table-first',), then=alt.AFTER_MIGRATION)
        self.assertIn('INV2:meshcore-flash-unlisted', out)
        self.assertTrue(first['INV2:meshcore-flash-unlisted'][1].startswith('copy-mcdata'))

    def test_the_migration_writes_one_table_and_nothing_to_sd(self):
        trace, st, status = alt.sessions(cs2_in_use(), F, 'migrate', ())[-1]
        self.assertEqual(status, 'migrated')
        prims = [p for _sb, op in trace for p in op.prims]
        self.assertFalse([p for p in prims if p[0] == 'sdw'])
        self.assertEqual(sum(1 for p in prims if p == ('erase', lf.TABLE // lf.SECTOR)), 1)
        self.assertEqual(lf.findable(st, 'meshcore', F), 'flash')

    def test_no_app_runs_once_the_migration_has_started_copying(self):
        """Both old images are disabled before the first copy, so no reset can start an app
        that writes to a source whose copy is already taken (safety must not rest on the
        resume always copying again)."""
        trace, _st, _s = alt.sessions(cs2_in_use(), F, 'migrate', ())[-1]
        started = False
        for sb, op in trace:
            started = started or op.name.startswith('copy-')
            if not started:
                continue
            for tag, s2 in lf.crash_variants(sb, op):
                for reset in ('PO', 'SW'):
                    outcome = alt.after_cut(s2, F, reset, 'auto')[2]
                    self.assertTrue(outcome.startswith(('launcher:', 'STUCK')), (op.name, tag, reset, outcome))

    def test_the_new_slot_cannot_boot_whatever_its_first_sector_held(self):
        """The new slot starts inside MeshCore's retired app region; its first sector is erased
        before the table write, so even a leftover valid image there can't boot."""
        st = cs2_in_use()
        base = lf.maddr(next(e for e in alt.LAYOUTS[RD] if e[0] == alt.SLOT)[3])
        for i, u in enumerate(lf.image_units('meshtastic')):
            st.fl.apply(('erase', (base + i * lf.SECTOR) // lf.SECTOR))
            st.fl.apply(('prog', base + i * lf.SECTOR, u))
        _t, st2, status = alt.sessions(st, F, 'migrate', ())[-1]
        self.assertEqual(status, 'migrated')
        self.assertEqual(lf.boot(st2.copy(), 'SW'), 'L')

    def test_without_meshcores_package_the_migration_refuses_before_any_write(self):
        st = cs2_in_use()
        st.sd.present = False
        trace, _st, status = alt.sessions(st, F, 'migrate', ())[-1]
        self.assertEqual((status, trace), ('refused:no-sd', []))


class Rotation(unittest.TestCase):
    """The Stage 0 contract for one managed slot, MeshCore rotating with the guests."""

    def test_rdata_switches_never_touch_the_identity(self):
        for row in alt.switch_costs(RD, FB):
            self.assertEqual((row['table'], row['identity_sector_erases'], row['identity_sd_captures']), (0, 0, 0), row)
            self.assertEqual(row['meshcore_where'], 'flash')

    def test_d_moves_the_identity_through_sd_on_every_switch_away_from_meshcore(self):
        rows = alt.switch_costs(D, FB)
        self.assertEqual([r['identity_sd_captures'] for r in rows], [1, 0, 0, 1])
        self.assertEqual([r['meshcore_where'] for r in rows], ['sd', 'sd', 'flash', 'sd'])
        self.assertTrue(all(r['table'] == 0 and r['identity_sector_erases'] == 1 for r in rows))

    def test_every_single_cut_is_safe_with_durable_sd(self):
        # MeshCore's own direction per layout: R-data reinstalls it beside its `mcdata`; D
        # captures its identity.  Every switch, deep faults: results/alt-layouts.txt.
        for layout, idx in ((RD, 5), (D, 1)):
            st = alt.prefix_state(layout, F, alt.ROTATION[:idx])
            out, _f = alt.explore(layout, st, F, alt.ROTATION[idx], then=alt.ROTATION[idx + 1:])
            self.assertEqual(bad(out), {}, (layout, idx))

    def test_rdata_sd_reverts_lose_guest_data_but_never_the_identity(self):
        st = alt.prefix_state(RD, F, alt.ROTATION[:3])
        out, _f = alt.explore(RD, st, F, alt.ROTATION[3], then=alt.ROTATION[4:], sd_revert=True, **OWNER)
        self.assertEqual(set(bad(out)), {'INV2:bitpirate-lost'})

    def test_d_loses_the_identity_to_an_sd_revert_unless_the_barrier_holds(self):
        st = alt.prefix_state(D, F, alt.ROTATION[:1])
        out, _f = alt.explore(D, st, F, alt.ROTATION[1], then=alt.ROTATION[2:], sd_revert=True, **OWNER)
        self.assertEqual(set(bad(out)), {'INV2:meshcore-lost'})
        st = alt.prefix_state(D, FB, alt.ROTATION[:1])
        out, _f = alt.explore(D, st, FB, alt.ROTATION[1], then=alt.ROTATION[2:], sd_revert=True, **OWNER)
        self.assertEqual(bad(out), {})

    def test_the_data_owner_is_captured_not_the_slots_occupant(self):
        """R-data, MeshCore in the slot, Meshtastic fresh: `spiffs` belongs to Bit Pirate, so
        Bit Pirate's data is captured under Bit Pirate; MeshCore's `mcdata` is left alone."""
        st = alt.prefix_state(RD, F, (('use', 'meshcore'),))
        with alt.build(RD):
            st, v = alt.do_step(st, F, ('switch', 'meshtastic', 'fresh'))
        self.assertIsNone(v)
        self.assertEqual(sorted(n for n in st.sd.files if n.startswith('/lc/')), [
            '/lc/bitpirate/spiffs.1.bin', '/lc/bitpirate/spiffs.1.json'])
        self.assertEqual((lf.findable(st, 'bitpirate', F), lf.findable(st, 'meshcore', F)), ('sd', 'flash'))

    def test_an_interrupted_keep_finishes_without_any_generation(self):
        """R-data's return to MeshCore keeps `mcdata`, for which no generation exists or is
        needed: a cut after the image write must still finish on resume (Stage 0's liveness
        gap, for one slot)."""
        st = alt.prefix_state(RD, F, alt.ROTATION[:5])
        with alt.build(RD):
            s2 = cut(st, F, alt.ROTATION[5], 'rec-owner', 'before')
            s3, v, outcome = alt.after_cut(s2, F, 'PO', 'owner')
            self.assertEqual((v, outcome), (None, 'recover:replaced'))
            self.assertEqual(alt.use(s3, F, 'meshcore')[1:], ('used', None))

    def test_meshcore_on_another_apps_volume_is_a_finding(self):
        """D's shared slot holding Bit Pirate's files: Stage 0's oracle lets MeshCore refuse
        silently; this one reports it, since the lab build's behaviour there is [?]."""
        st = alt.prefix_state(D, F, alt.ROTATION[:3])
        self.assertIsNone(lf.run_app(st, 'meshcore', alt.SLOT)[1])
        with alt.build(D):
            self.assertEqual(alt.run_app(st, 'meshcore', alt.SLOT)[1], 'INV1:meshcore-ran-on-bitpirate-data')

    def test_unknown_owner_and_a_pending_op_are_refused(self):
        with alt.build(D):
            st = alt.initial(D, F)
            st.fl.apply(('erase', lf.REC[0] // lf.SECTOR))
            st.fl.apply(('prog', lf.REC[0], lf.record_bytes({'seq': 1, 'owners': {}, 'apps': {}, 'op': None})))
            self.assertEqual(lf.run(st, F, alt.slot_switch, 'bitpirate')[2], 'refused:unknown-owner')
            st = alt.initial(D, F)
            rec = dict(lf.Ctx(st, F).record(), op={'kind': 'switch', 'app': 'meshtastic', 'phase': 'leaving'})
            st.fl.apply(('erase', lf.REC[0] // lf.SECTOR))
            st.fl.apply(('prog', lf.REC[0], lf.record_bytes(rec)))
            self.assertEqual(lf.run(st, F, alt.slot_switch, 'bitpirate')[2], 'refused:op-pending')


class Availability(unittest.TestCase):
    """What MeshCore needs to come back, per layout."""

    def test_without_a_card_meshcore_cannot_come_back_in_rdata_or_d(self):
        for layout, where in ((RD, 'flash'), (D, 'sd')):
            st = alt.prefix_state(layout, F, alt.ROTATION[:3])
            st.sd.present = False
            with alt.build(layout):
                _t, st2, status = lf.run(st, F, alt.slot_switch, 'meshcore')
                st2.sd.present = True
                self.assertEqual((status, lf.findable(st2, 'meshcore', F)), ('refused:no-sd', where), layout)

    def test_the_c_s2_resident_needs_no_card(self):
        st = cs2_in_use()
        st.sd.present = False
        self.assertEqual(lf.run(st, F, lf.h_launch, 'meshco')[2], 'launched')

    def test_in_d_a_rotted_identity_generation_leaves_no_on_device_route(self):
        st = alt.prefix_state(D, F, alt.ROTATION[:3])
        with alt.build(D):
            st, _v = alt.do_step(st, F, ('rot', '/lc/meshcore/'))
            _t, st2, status = lf.run(st, F, alt.slot_switch, 'meshcore')
            self.assertEqual(status, 'refused:no-verified-generation')
            self.assertEqual(lf.check_kept(st2, F), 'INV2:meshcore-lost')


class SilentRollback(unittest.TestCase):
    """Without the barrier, an SD revert of the newest capture makes a later restore pick an
    older verified generation silently, in every layout where an app has one."""

    def test_the_stage0_c_s2_contract_rolls_back_silently_without_the_barrier(self):
        then = lf.MILESTONE[6:] + (('replace', 'bitpirate', 'restore'), ('use', 'bitpirate'))
        for d, expect in ((F, True), (FB, False)):
            st = lf.initial('C/S2', d)
            for step in lf.MILESTONE[:5]:
                st, v = lf.do_step(st, d, step)
                self.assertIsNone(v)
            out, _f = lf.explore_op(st, d, 'replace', ('meshtastic', 'restore'), resets=('PO',), modes=('owner',),
                                    then=then, sd_revert=True)
            self.assertEqual('INV1:bitpirate-ran-on-stale-version' in out, expect, d)
            if not expect:
                self.assertEqual(bad(out), {})

    def test_a_newest_generation_mark_turns_the_rollback_into_a_refusal(self):
        for d, expect in ((F, 'INV1:bitpirate-ran-on-stale-version'), (FM, 'INV2:bitpirate-lost')):
            st = alt.prefix_state(D, d, alt.ROTATION[:3])
            _s, v = cut_then_owner(D, st, d, alt.ROTATION[3], 'install-app-0', 'before', alt.ROTATION[4:], True)
            if v is None:
                with alt.build(D):
                    v = lf.check_kept(_s, d)
            self.assertEqual(v, expect, d)

    def test_the_marked_design_runs_the_rotation_and_fits_one_record_sector(self):
        for layout in (RD, D):
            st = alt.prefix_state(layout, FM, alt.ROTATION)
            with alt.build(layout):
                rec = lf.Ctx(st, FM).record()
                self.assertEqual(set(rec['marks']), {'bitpirate', 'meshtastic'} | ({'meshcore'} if layout == D else set()))
                self.assertIsNone(lf.check_kept(st, FM))
                self.assertTrue(lf.finished(st, FM, 'bitpirate'))


class Seeded(unittest.TestCase):
    def test_seeded_random_runs_with_the_barrier_find_nothing(self):
        for layout in (RD, D):
            out, example = alt.random_runs(layout, FB, 60, seed=7, sd_revert=True)
            self.assertEqual(bad(out), {}, (layout, example))
            self.assertGreater(out['ok:converged'], 50)


class Relabel(unittest.TestCase):
    def test_relabelling_the_shared_slot_is_a_table_write_that_can_brick(self):
        """D keeping MeshCore's strict `mcdata` label would rewrite the table on every switch to
        or from MeshCore; any cut inside that write leaves no valid table (#24)."""
        bricks, points = alt.relabel_brick_points(F)
        self.assertEqual(bricks, points - 1)                 # all but "before the write"


if __name__ == '__main__':
    unittest.main()
