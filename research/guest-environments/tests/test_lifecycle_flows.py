"""Deterministic regressions for the lifecycle Stage 0 fault model (#9, #77).

Run from the repository root (stdlib only, a few seconds):

    python3 -I -B -m unittest discover -s research/guest-environments/tests -v

`lifecycle/launcher_flows.py` models stock Launcher 3.0.0's data flows and a minimal set
of safeguards at byte level, reusing harness/nor.py, harness/sdcard.py, cardlab's table,
otadata and compaction logic, and the firmware-catalog placement.  Each stock
counterexample is replayed here as a fixed schedule, with the Launcher source it
demonstrates; each safeguard is checked from the same state.  Every result is [model]:
about the flows as modelled, under the fault assumptions in the model's docstring
(solid NOR faults, atomic NVS, SD durable after a reboot), not about a device.
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lifecycle'))

import launcher_flows as lf  # noqa: E402

S = lf.STOCK
H = lf.HARDENED_FIXED
HD = lf.HARDENED


def seq(st, d, steps):
    """Run scenario steps without faults; stop at the first violation."""
    for step in steps:
        st, v = lf.do_step(st, d, step)
        if v:
            return st, v
    return st, None


def act(st, d, *step):
    """One Launcher action in one session: (trace, end state, status)."""
    fn, a = lf.launcher_op(d, step[0], *step[1:])
    return lf.run(st, d, fn, *a)


def cut(st, d, step, op_name, variant='before', nth=0):
    """The state after power fails during `op_name` of `step` (`variant` from crash_variants)."""
    seen = 0
    names = []
    for trace, _e, _s in lf.sessions(st, d, step[0], step[1:]):
        for sb, op in trace:
            names.append(op.name)
            if op.name == op_name:
                if seen == nth:
                    for tag, s2 in lf.crash_variants(sb, op, lf.DEEP_PROG, lf.DEEP_ERASE):
                        if tag == variant:
                            return s2
                    raise AssertionError(f'{variant} not a variant of {op_name}')
                seen += 1
    raise AssertionError(f'{op_name} not in {names}')


def bad(out):
    return {k: v for k, v in out.items() if not k.startswith('ok')}


class UnwritableImagesSD(lf.SD):
    """A card whose image writes fail (full, write-protected or failing), index still readable."""
    __slots__ = ()

    def write(self, name, data):
        if name.endswith('.bin'):
            self.pending += ((name, self.files.get(name)),)
            return
        super().write(name, data)

    def copy(self):
        return UnwritableImagesSD(self.files, self.pending, self.present)


def erase_spiffs(st):
    """The live `spiffs` copy gone (a stand-in for the next guest reusing the partition)."""
    st = st.copy()
    e = lf.Ctx(st, S).entry('spiffs')
    for i in range(lf.nsec(e[4])):
        st.fl.apply(('erase', (lf.maddr(e[3]) + i * lf.SECTOR) // lf.SECTOR))
    return st


def seeded_bitpirate_backup(st):
    """Add a stock /bkp backup of Bit Pirate (as an earlier install would have left)."""
    st = st.copy()
    ver = st.ctr
    st.ctr += 1
    num = lf.app_num(lf.PKG['bitpirate']['path'])
    path = f'/bkp/{num}-bitpirate/SPIFFS.spiffs.0.bin'
    st.sd.files[path] = b''.join(lf.data_unit('bitpirate', ver, i) for i in range(7))
    idx = json.loads(st.sd.files['/bkp/backupData.json'].decode())['Installed']
    idx.append({'appNum': num, 'filepath': lf.PKG['bitpirate']['path'], 'appName': 'bitpirate',
                'data': [{'type': 'SPIFFS', 'label': 'spiffs', 'filepath': path}]})
    st.sd.files['/bkp/backupData.json'] = lf.index_doc(idx)
    st.set_g('bitpirate', (ver, True, False))
    return st


def seeded_generation(st, app, label='spiffs', n=1):
    """Add a verified hardened generation of `app` (file + sidecar)."""
    st = st.copy()
    ver = st.ctr
    st.ctr += 1
    blob = b''.join(lf.data_unit(app, ver, i) for i in range(7))
    st.sd.files[f'/lc/{app}/{label}.{n}.bin'] = blob
    st.sd.files[f'/lc/{app}/{label}.{n}.json'] = lf.sidecar_bytes(app, label, n, blob)
    st.set_g(app, (ver, True, False))
    return st


class ModelSanity(unittest.TestCase):
    def test_initial_layout_is_the_post_stage8_table(self):
        st = lf.initial('C/S2', S)
        self.assertEqual([e[0] for e in lf.read_table(st.fl)],
                         ['nvs', 'otadata', 'app0', 'coredump', 'meshco', 'mcdata', 'bitpir', 'spiffs'])
        for app in lf.APPS:
            self.assertIn(lf.findable(st, app, S), ('flash', 'n/a'))

    def test_every_design_runs_the_milestone_apart_from_stock(self):
        for d in (H, HD, lf.Design('hardened', barrier=True)):
            st, v = seq(lf.initial('C/S2', d), d, lf.MILESTONE)
            self.assertIsNone(v, d)
            self.assertIsNone(lf.check_kept(st, d), d)
            self.assertEqual(lf.findable(st, 'meshcore', d), 'flash')


class StockCounterexamples(unittest.TestCase):
    """Stock Launcher 3.0.0 (`4b06de6`): each test is a counterexample the model found."""

    def test_fresh_install_reuses_the_previous_guests_data(self):
        """Gap (b), H10: the new guest inherits `spiffs` (partition_install_layout.cpp:20-26;
        no payload is copied, sd_functions.cpp:701-721), even after a verified-looking delete."""
        st, v = seq(lf.initial('C/S2', S), S, lf.MILESTONE[:2])
        self.assertEqual(v, 'INV1:meshtastic-ran-on-bitpirate-data')

    def test_cut_during_install_restore_boots_the_guest_on_torn_data(self):
        """Gap (a): "Setting boot" (sd_functions.cpp:729-733) precedes the restore (:735-755),
        and a power-on's countdown reboots into otadata's choice (main.cpp:448-454)."""
        st, v = seq(lf.initial('C/S2', S), S, [('backup', 'bitpir'), ('use', 'bitpirate'), ('backup', 'bitpir'),
                                              ('delete', 'bitpir', 'backup')])
        self.assertIsNone(v)
        s2 = cut(st, S, ('install', 'bitpirate', 'restore'), 'restore-spiffs-3', 'torn0:partial')
        for reset, mode in (('PO', 'auto'), ('SW', 'auto')):
            _s, v, outcome = lf.after_cut(s2, S, reset, mode)
            self.assertEqual(v, 'INV1:bitpirate-ran-on-torn-data', (reset, outcome))

    def test_cut_during_restore_last_data_boots_the_guest_on_torn_data(self):
        """"Restore Last Data" erases the whole partition first (backup_manager.cpp:434) and
        leaves the guest selected; nothing marks the restore as incomplete."""
        st, v = seq(lf.initial('C/S2', S), S, [('launch', 'bitpir'), ('backup', 'bitpir'), ('use', 'bitpirate')])
        self.assertIsNone(v)
        s2 = cut(st, S, ('restore', 'bitpir'), 'restore-write-spiffs-2')
        for reset in ('PO', 'SW'):
            _s, v, _o = lf.after_cut(s2, S, reset, 'auto')
            self.assertEqual(v, 'INV1:bitpirate-ran-on-torn-data', reset)

    def test_gap_a_does_not_depend_on_the_countdown(self):
        """With `bootToApp` off, power-on stays in Launcher, but any software-class reset
        still boots the selected guest on torn data (the keyboot alone)."""
        d = lf.Design(boot_to_app=False)
        st, v = seq(lf.initial('C/S2', d), d, [('launch', 'bitpir'), ('backup', 'bitpir'), ('use', 'bitpirate')])
        s2 = cut(st, d, ('restore', 'bitpir'), 'restore-write-spiffs-2')
        self.assertEqual(lf.after_cut(s2, d, 'PO', 'auto')[2], 'launcher:L')
        self.assertEqual(lf.after_cut(s2, d, 'SW', 'auto')[1], 'INV1:bitpirate-ran-on-torn-data')

    def test_without_auto_backup_delete_never_asks_and_install_restores_unasked(self):
        """`autoBackup` off (app_registry.cpp:438; sd_functions.cpp:678-689): the delete takes no
        backup even when the owner would choose one, and a reinstall restores without asking."""
        d = lf.Design(auto_backup=False)
        st, v = seq(lf.initial('C/S2', d), d, [('backup', 'bitpir'), ('use', 'bitpirate')])
        files = sorted(st.sd.files)
        _t, st, status = act(st, d, 'delete', 'bitpir', 'backup')
        self.assertEqual((status, sorted(st.sd.files)), ('deleted', files))
        _t, st, status = act(st, d, 'install', 'bitpirate', 'fresh')
        self.assertEqual(status, 'installed')
        self.assertEqual(lf.fs_state(lf.Ctx(st, d).units(lf.Ctx(st, d).entry('spiffs')))[:2], ('ok', 'bitpirate'))
        self.assertNotEqual(lf.fs_state(lf.Ctx(st, d).units(lf.Ctx(st, d).entry('spiffs')))[2], st.g('bitpirate')[0])

    def test_a_rotted_backup_is_restored_without_a_check(self):
        """#20: restore erases, then writes whatever the file holds (:434-465) and says
        "Data restored"; there is no hash to check."""
        st, v = seq(lf.initial('C/S2', S), S, [('backup', 'bitpir'), ('use', 'bitpirate'), ('rot', '/bkp/')])
        _t, st, status = act(st, S, 'restore', 'bitpir')
        self.assertEqual(status, 'restored')
        st, v = seq(st, S, [('use', 'bitpirate')])
        self.assertEqual(v, 'INV1:bitpirate-ran-on-torn-data')

    def test_a_short_backup_is_indexed_and_later_restored(self):
        """#19/#20: backupPartition ignores close() (:369) and advances the index (:371); an
        unreported short write [I] becomes the "last backup"."""
        st, v = seq(lf.initial('C/S2', S), S, [('backup', 'bitpir', True), ('use', 'bitpirate'),
                                              ('restore', 'bitpir'), ('use', 'bitpirate')])
        self.assertEqual(v, 'INV1:bitpirate-ran-on-torn-data')

    def test_a_torn_index_write_orphans_every_backup(self):
        """#19: the index is rewritten in place (backup_manager.cpp:54-62); a cut leaves it
        unparseable, so the tile's Backup/Restore and the reinstall prompt disappear
        (app_registry.cpp:595-603, sd_functions.cpp:669-691)."""
        s2 = cut(lf.initial('C/S2', S), S, ('backup', 'bitpir'), 'bkp-index', 'torn0:sd')
        self.assertIsNone(lf.Ctx(s2, S).stock_index())
        _t, _s, status = act(s2, S, 'restore', 'bitpir')
        self.assertEqual(status, 'no-option')
        # The delete asks nothing either, and once spiffs is reused the backup it took is
        # an orphaned file.
        _t, s3, status = act(s2, S, 'delete', 'bitpir', 'backup')
        self.assertEqual(status, 'deleted')
        self.assertEqual(sorted(s3.sd.files), sorted(s2.sd.files))
        self.assertEqual(lf.findable(erase_spiffs(s2), 'bitpirate', S), 'sd-orphan')

    def test_a_failed_backup_does_not_stop_the_delete(self):
        """#18: "Backup failed" is only displayed (app_registry.cpp:450-452); the delete goes
        on.  With no card at all the prompt never appears."""
        st, v = seq(lf.initial('C/S2', S), S, [('sd', False)])
        _t, st, status = act(st, S, 'delete', 'bitpir', 'backup')
        self.assertEqual(status, 'deleted')
        self.assertFalse([n for n in st.sd.files if n.startswith('/bkp/') and n.endswith('.bin')])
        st, v = seq(st, S, [('sd', True), ('install', 'meshtastic', 'restore')])
        self.assertEqual(v, 'INV1:meshtastic-ran-on-bitpirate-data')

    def test_a_backup_that_fails_after_the_prompt_does_not_stop_the_delete(self):
        """#18 with the prompt shown: the card is readable but the image can't be written
        (backup_manager.cpp:336-365 fail); the delete still erases and compacts."""
        st = lf.initial('C/S2', S)
        st.sd = UnwritableImagesSD(st.sd.files, st.sd.pending, st.sd.present)
        _t, st, status = act(st, S, 'delete', 'bitpir', 'backup')
        self.assertEqual(status, 'deleted')
        table = lf.read_table(st.fl)
        self.assertNotIn('bitpir', [e[0] for e in table])
        self.assertEqual(next(e for e in table if e[0] == 'spiffs')[3], 0x350000)
        self.assertFalse([n for n in st.sd.files if n.startswith('/bkp/') and n.endswith('.bin')])

    def test_meshcores_tile_backs_up_and_restores_the_guests_partition(self):
        """#77 owner mismatch: on R4 `s_meshco = spiffs` [V registry read]; with an index entry
        listing `spiffs` for MeshCore (synthetic here: the device's index wasn't read), the
        tile resolves partitions by label (backup_manager.cpp:289-305, 423-424), so MeshCore's
        "Restore Last Data" writes an older guest capture over the guest's newer data."""
        st, v = seq(lf.initial('C/S2', S), S, [('backup', 'meshco'), ('use', 'bitpirate')])
        num = lf.app_num(lf.PKG['meshcore']['path'])
        filed = [n for n in st.sd.files if n.startswith(f'/bkp/{num}')]
        self.assertEqual(lf.blob_state(st.sd.files[filed[0]], 7)[:2], ('ok', 'bitpirate'))
        _t, st, status = act(st, S, 'restore', 'meshco')
        self.assertEqual(status, 'restored')
        self.assertEqual(lf.findable(st, 'bitpirate', S), 'lost')
        st, v = seq(st, S, [('use', 'bitpirate')])
        self.assertEqual(v, 'INV1:bitpirate-ran-on-stale-version')

    def test_partition_manager_backup_is_filed_under_the_first_listing_app(self):
        """findAppNumByPartitionLabel (backup_manager.cpp:207-222) returns the first index
        entry that lists the label [V]; in this synthetic index that is MeshCore's (on the
        device only if its entry lists `spiffs` and comes first: the index wasn't read)."""
        _t, st, status = lf.run(lf.initial('C/S2', S), S, lf.stock_pm_backup, 'spiffs')
        self.assertEqual(status, 'filed:meshcore')
        self.assertEqual(lf.findable(erase_spiffs(st), 'bitpirate', S), 'sd-misfiled')

    def test_an_nvs_wipe_removes_the_delete_backup_prompt(self):
        """H5: the prompt and the tile actions need `l_apps/n_<label>` from NVS
        (app_registry.cpp:110-113, 437-440, 588-603); a guest's nvs_flash_erase removes it."""
        st = seeded_bitpirate_backup(lf.initial('C/S2', S, guest='meshtastic'))
        st, v = seq(st, S, [('use', 'meshtastic', 'nvs_erase')])
        self.assertIsNone(v)
        _t, _s, status = act(st, S, 'backup', 'mshtst')
        self.assertEqual(status, 'no-option')
        st, v = seq(st, S, [('delete', 'mshtst', 'backup'), ('install', 'bitpirate', 'restore'), ('use', 'bitpirate')])
        self.assertIsNone(v)
        # The delete's compaction leaves a stale copy at spiffs' old offset (moves don't erase
        # their source), but Bit Pirate's reinstall writes its whole image over it.
        self.assertEqual(lf.check_kept(st, S), 'INV2:meshtastic-lost')

    def test_with_nvs_intact_the_same_path_keeps_the_guests_data(self):
        st = seeded_bitpirate_backup(lf.initial('C/S2', S, guest='meshtastic'))
        st, v = seq(st, S, [('use', 'meshtastic'), ('delete', 'mshtst', 'backup'), ('install', 'bitpirate', 'restore')])
        self.assertIsNone(v)
        self.assertEqual(lf.findable(st, 'meshtastic', S), 'sd')

    def test_rdata_delete_cut_leaves_the_identity_in_no_table(self):
        """R-data's first offload (delete MeshCore's app with Bit Pirate installed): mcdata
        moves, then Bit Pirate moves over its own source and mcdata's old offset
        (partition_table_model.cpp:389-489), and the table is written last (:491-543).  A cut
        mid-move leaves the old table pointing at Bit Pirate's bytes; the identity's only
        intact copy is in flash no table lists (host forensics needed)."""
        st = lf.initial('C/S2', S)
        s2 = cut(st, S, ('delete', 'meshco', 'remove'), 'move-bitpir-16', 'torn0:partial')
        self.assertEqual(lf.findable(s2, 'meshcore', S), 'flash-unlisted')
        out, _first = lf.explore_op(st, S, 'delete', ('meshco', 'remove'))
        self.assertIn('INV2:meshcore-flash-unlisted', out)

    def test_cs2_guest_delete_cut_never_touches_the_identity(self):
        """Deleting the guest on R4 moves only `spiffs`, down into the guest's slot, without
        self-overlap; the old table stays valid until the end.  Only the table write itself
        can brick (#24)."""
        st = lf.initial('C/S2', S)
        out, first = lf.explore_op(st, S, 'delete', ('bitpir', 'remove'))
        self.assertEqual(set(bad(out)), {'STUCK:brick'})
        self.assertEqual(first['STUCK:brick'][1], 'writing-table')


class BootBehaviour(unittest.TestCase):
    """The keyboot (myLibBuilder `0e6e513`, bootloader_start.c:103-165) and ESP-IDF v5.5.4
    (bootloader_utility.c:379-470, 491-515, 579-629), as modelled."""

    def test_power_on_boots_launcher_and_other_resets_boot_otadatas_choice(self):
        st = lf.initial('C/S2', S, otadata_slot=1)
        self.assertEqual(lf.boot(st.copy(), 'PO'), 'L')
        self.assertEqual(lf.boot(st.copy(), 'SW'), ('G', 'bitpirate', 'bitpir'))

    def test_launcher_on_key_makes_power_on_boot_the_app_unless_held(self):
        st = lf.initial('C/S2', S, otadata_slot=1)
        st.nvs = tuple(sorted({**dict(st.nvs), ('launcher', 'LauncherOnKey'): 5}.items()))
        self.assertEqual(lf.boot(st.copy(), 'PO'), ('G', 'bitpirate', 'bitpir'))
        self.assertEqual(lf.boot(st.copy(), 'PO', key=True), 'L')
        st.nvs = ()                                     # a guest's nvs_flash_erase restores the default
        self.assertEqual(lf.boot(st.copy(), 'PO'), 'L')

    def test_cleared_otadata_boots_ota_0_and_the_bootloader_rewrites_otadata(self):
        """Clearing the boot selection is not "boot Launcher": with no valid entry and no
        factory app, the bootloader picks ota_0 and writes otadata[0] itself (erase + write),
        so otadata can hold no record of an interruption."""
        st = lf.initial('C/S2', S, otadata_slot=1)
        st.fl.apply(('erase', lf.OTA[0] // lf.SECTOR))
        st.fl.apply(('erase', lf.OTA[1] // lf.SECTOR))
        self.assertEqual(lf.boot(st, 'SW'), ('G', 'meshcore', 'meshco'))
        sel = lf.select_boot_slot(lf.ota_view(st.fl), ota_slot_count=2)
        self.assertEqual((sel.slot, sel.valid_entries), (0, 1))

    def test_an_invalid_ota_image_falls_back_to_the_others_then_launcher(self):
        st = lf.initial('C/S2', S, otadata_slot=1)
        st.fl.apply(('prog', lf.maddr(0x350000), b'\x00'))           # Bit Pirate disabled
        self.assertEqual(lf.boot(st.copy(), 'SW'), ('G', 'meshcore', 'meshco'))
        st.fl.apply(('prog', lf.maddr(0x170000), b'\x00'))           # MeshCore disabled too
        self.assertEqual(lf.boot(st.copy(), 'SW'), 'L')

    def test_a_stock_delete_reboots_into_the_resident(self):
        """The delete clears otadata (app_registry.cpp:486-489) and restarts (:519): the next
        software reset boots ota_0, the resident MeshCore, not Launcher."""
        _t, st, status = act(lf.initial('C/S2', S, otadata_slot=1), S, 'delete', 'bitpir', 'remove')
        self.assertEqual(status, 'deleted')
        self.assertEqual(lf.boot(st, 'SW'), ('G', 'meshcore', 'meshco'))

    def test_after_offloading_meshcore_the_renumbered_guest_boots_on_any_soft_reset(self):
        """normalizeOtaSubtypes (app_registry.cpp:138-144, 482) makes the remaining guest
        ota_0, and the cleared otadata (:486-489) then selects it: a software reset boots the
        guest, not Launcher.  Without renumbering it would be unreachable (index >= app_count)."""
        _t, st, status = act(lf.initial('C/S2', S), S, 'delete', 'meshco', 'remove')
        self.assertEqual(status, 'deleted')
        self.assertEqual([(e[0], e[2]) for e in lf.ota_apps(lf.read_table(st.fl))], [('bitpir', 0x10)])
        self.assertEqual(lf.boot(st, 'SW'), ('G', 'bitpirate', 'bitpir'))

    def test_a_torn_table_write_bricks(self):
        """#24: no copy of the table is kept; a torn write leaves no valid table."""
        s2 = cut(lf.initial('C/S2', S), S, ('delete', 'bitpir', 'remove'), 'writing-table', 'torn0:partial')
        self.assertEqual(lf.boot(s2, 'PO'), 'BRICK')


class Safeguards(unittest.TestCase):
    """The minimal capability set closes the stock counterexamples, as modelled."""

    def test_replace_captures_the_outgoing_guest_and_starts_fresh_deliberately(self):
        st, v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:3])
        self.assertIsNone(v)
        self.assertEqual(lf.findable(st, 'bitpirate', H), 'sd')

    def test_every_single_cut_in_the_milestone_is_safe_with_fixed_slots(self):
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1])
        for idx in (1, 3, 5):
            step = lf.MILESTONE[idx]
            out, first = lf.explore_op(st, H, step[0], step[1:], then=lf.MILESTONE[idx + 1:])
            self.assertEqual(bad(out), {}, (step, first))
            st, v = seq(st, H, lf.MILESTONE[idx:idx + 2])
            self.assertIsNone(v)

    def test_dynamic_slots_keep_only_the_table_write_brick(self):
        st, _v = seq(lf.initial('C/S2', HD), HD, lf.MILESTONE[:1])
        out, first = lf.explore_op(st, HD, 'replace', ('meshtastic', 'fresh'), then=lf.MILESTONE[2:4])
        self.assertEqual(set(bad(out)), {'STUCK:brick'})
        self.assertEqual(first['STUCK:brick'][1], 'writing-table')

    def test_fixed_slots_never_write_the_table(self):
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1])
        counts = lf.erase_counts(st, H, lf.MILESTONE[1:])
        self.assertNotIn(lf.TABLE // lf.SECTOR, counts)

    def test_a_rotted_generation_is_refused_before_anything_is_erased(self):
        st, v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:3])
        st, v = seq(st, H, [('rot', '/lc/bitpirate/')])
        before = lf.Ctx(st, H).part_bytes(lf.Ctx(st, H).entry('spiffs'))
        _t, s2, status = act(st, H, 'replace', 'bitpirate', 'restore')
        self.assertEqual(status, 'refused:no-verified-generation')
        self.assertEqual(lf.Ctx(s2, H).part_bytes(lf.Ctx(s2, H).entry('spiffs')), before)

    def test_a_short_capture_is_never_committed_and_the_guest_stays_safe(self):
        """Read-back verification: an unreported short write leaves no sidecar; the replace
        stops with the outgoing guest disabled, and "abort" re-enables it."""
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1])
        s2 = cut(st, H, ('replace', 'meshtastic', 'fresh'), 'cap-file:bitpirate', 'torn0:sd')
        self.assertEqual(lf.gens(lf.Ctx(s2, H), 'bitpirate', 'spiffs'), [])
        self.assertEqual(lf.boot(s2.copy(), 'SW'), ('G', 'meshcore', 'meshco'))
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'abort')
        self.assertEqual(status, 'aborted')
        st4, v = seq(s3, H, [('use', 'bitpirate')])
        self.assertIsNone(v)

    def test_no_sd_refuses_the_replace_before_any_write(self):
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1] + (('sd', False),))
        trace, _s, status = act(st, H, 'replace', 'meshtastic', 'fresh')
        self.assertEqual((status, trace), ('refused:no-sd', []))

    def test_a_restore_never_targets_another_apps_partition(self):
        """#77: a restore is keyed by the app's identity and the partition its firmware
        mounts, so MeshCore's restore can only ever target `mcdata` (none held here), and a
        guest's restore needs that guest installed on its own data."""
        st = lf.initial('C/S2', H)
        before = lf.Ctx(st, H).part_bytes(lf.Ctx(st, H).entry('spiffs'))
        trace, s1, status = act(st, H, 'restore', 'meshcore')
        self.assertEqual((status, trace), ('refused:no-verified-generation', []))
        self.assertEqual(lf.Ctx(s1, H).part_bytes(lf.Ctx(s1, H).entry('spiffs')), before)
        _t, _s, status = act(st, H, 'restore', 'bitpirate')
        self.assertEqual(status, 'refused:no-verified-generation')
        # Fixed slots: after the replace, the slot labelled `bitpir` holds Meshtastic and
        # `spiffs` is Meshtastic's, while Bit Pirate has a verified generation.
        st, v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:3])
        self.assertIsNone(v)
        trace, _s, status = act(st, H, 'restore', 'bitpirate')
        self.assertEqual((status, trace), ('refused:owner-mismatch', []))
        st = seeded_generation(lf.initial('C/S2', H, guest='meshtastic'), 'bitpirate')
        st.set_g('meshtastic', (st.g('meshtastic')[0], True, False))
        _t, _s, status = act(st, H, 'restore', 'bitpirate')
        self.assertEqual(status, 'refused:not-installed')

    def test_restoring_the_same_app_keeps_its_newer_live_data(self):
        """Found by this model: "replace with the same app, restore" over the app's own newer
        live data rolled it back; the safeguard keeps the live data instead."""
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1])
        st, v = seq(st, H, [('replace', 'bitpirate', 'restore'), ('use', 'bitpirate')])
        self.assertIsNone(v)
        self.assertEqual(lf.findable(st, 'bitpirate', H), 'flash')

    def test_the_outgoing_guest_is_disabled_before_its_capture(self):
        """Found by this model: capturing before disabling let a software-class reset boot the
        outgoing guest, whose new writes the capture missed.  After the capture, only the
        resident (or Launcher) can boot."""
        st, _v = seq(lf.initial('C/S2', H, otadata_slot=1), H, lf.MILESTONE[:1])
        s2 = cut(st, H, ('replace', 'meshtastic', 'fresh'), 'cap-sidecar:bitpirate', 'before')
        self.assertEqual(lf.boot(s2.copy(), 'SW'), ('G', 'meshcore', 'meshco'))
        self.assertEqual(lf.auto_launch(s2.copy(), H), 'L')

    def test_recovery_with_no_card_waits_and_the_resident_keeps_working(self):
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:3])
        s2 = cut(st, H, ('replace', 'bitpirate', 'restore'), 'restore-spiffs-3', 'torn0:partial')
        s2.sd.present = False
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'refused:no-sd')
        self.assertEqual(lf.boot(s3.copy(), 'PO'), 'L')
        self.assertEqual(lf.auto_launch(s3.copy(), H), 'L')
        self.assertEqual(lf.boot(s3.copy(), 'SW')[1], 'meshcore')
        s3.sd.present = True
        _t, s4, status = lf.run(s3, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'replaced')
        st5, v = seq(s4, H, [('use', 'bitpirate')])
        self.assertIsNone(v)

    def test_a_resumed_replace_never_swaps_in_an_older_generation(self):
        """Found by this model: the replace did not record which generation it restored, so
        a retry after the newest one rotted fell back to an older one silently."""
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:5])
        st, _v = seq(st, H, [('replace', 'meshtastic', 'restore'), ('use', 'meshtastic')])
        s2 = cut(st, H, ('replace', 'bitpirate', 'restore'), 'install-app-1', 'torn0:partial')
        rec = lf.Ctx(s2, H).record()
        newest = max(lf.gens(lf.Ctx(s2, H), 'bitpirate', 'spiffs'))[0]
        self.assertEqual((rec['op']['phase'], rec['op']['gen']), ('data', newest))
        s2.sd.rot(f'/lc/bitpirate/spiffs.{newest}.bin')
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'recovery:generation-unavailable')
        self.assertEqual(lf.fs_state(lf.Ctx(s3, H).units(lf.Ctx(s3, H).entry('spiffs')))[:2], ('ok', 'meshtastic'))

    def test_an_interrupted_keep_finishes_without_any_generation(self):
        """Found by the random runs: re-installing the app that owns the data ("keep")
        needs no generation, so its recovery must not demand one."""
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:1])
        s2 = cut(st, H, ('replace', 'bitpirate', 'restore'), 'rec-owner', 'torn2:prefix')
        self.assertEqual(lf.gens(lf.Ctx(s2, H), 'bitpirate', 'spiffs'), [])
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'replaced')
        _st, v = seq(s3, H, [('use', 'bitpirate')])
        self.assertIsNone(v)

    def test_a_corrupt_generation_offers_the_older_one_or_a_fresh_start(self):
        st, _v = seq(lf.initial('C/S2', H), H, lf.MILESTONE[:5])        # two Bit Pirate generations exist
        st, _v = seq(st, H, [('replace', 'meshtastic', 'restore'), ('use', 'meshtastic')])
        s2 = cut(st, H, ('replace', 'bitpirate', 'restore'), 'restore-spiffs-2', 'torn0:partial')
        newest = max(lf.gens(lf.Ctx(s2, H), 'bitpirate', 'spiffs'))[0]
        s2.sd.rot(f'/lc/bitpirate/spiffs.{newest}.bin')
        _t, _s, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'refused:no-verified-generation')
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'older')
        self.assertEqual(status, 'replaced')
        older = lf.fs_state(lf.Ctx(s3, H).units(lf.Ctx(s3, H).entry('spiffs')))
        self.assertEqual(older[:2], ('ok', 'bitpirate'))
        s3.set_g('bitpirate', (older[2], True, False))                  # the owner accepted the older state
        _st, v = seq(s3, H, [('use', 'bitpirate')])
        self.assertIsNone(v)
        _t, s4, status = lf.run(s2, H, lf.h_recover, 'fresh')
        self.assertEqual((status, lf.fs_state(lf.Ctx(s4, H).units(lf.Ctx(s4, H).entry('spiffs')))),
                         ('replaced', ('blank',)))


class BootGate(unittest.TestCase):
    """How a safeguard keeps a guest from booting while its data is in flux."""

    def gate_outcomes(self, layout, gate):
        d = lf.Design('hardened', gate=gate, slots='fixed')
        st, v = seq(lf.initial(layout, d), d, [('use', 'bitpirate')])
        _t, st, _s = lf.run(st, d, lf.h_capture, 'bitpirate', 'spiffs')
        st, v = seq(st, d, [('use', 'bitpirate')])
        out, first = lf.explore_op(st, d, 'restore', ('bitpirate', 1), then=(('use', 'bitpirate'),))
        return bad(out), first

    def test_disabling_the_image_is_safe_in_every_layout(self):
        for layout in ('C/S2', 'R-data', 'D'):
            self.assertEqual(self.gate_outcomes(layout, 'magic')[0], {}, layout)

    def test_clearing_otadata_is_safe_only_where_a_resident_is_ota_0(self):
        self.assertEqual(self.gate_outcomes('C/S2', 'otadata')[0], {})
        for layout in ('R-data', 'D'):
            out, first = self.gate_outcomes(layout, 'otadata')
            self.assertEqual(set(out), {'INV1:bitpirate-ran-on-torn-data'}, layout)
            self.assertEqual(first['INV1:bitpirate-ran-on-torn-data'][3], 'SW')

    def test_stock_ordering_is_unsafe_in_every_layout(self):
        for layout in ('C/S2', 'R-data', 'D'):
            self.assertIn('INV1:bitpirate-ran-on-torn-data', self.gate_outcomes(layout, 'none')[0], layout)


class EnableVerification(unittest.TestCase):
    """"Enabled" is never "byte 0 reads 0xE9": the whole image must equal the package
    (`enabled_ok`).  Each case ends in a recovery that, before the fix,
    reported the restore done over an image the bootloader rejects; the oracle (INV1, INV2)
    cannot see that, because the bootloader then falls back to the resident."""

    STEP = ('restore', 'bitpirate', 1)

    def setUp(self):
        st, _v = seq(lf.initial('C/S2', H), H, [('use', 'bitpirate')])
        _t, st, _s = lf.run(st, H, lf.h_capture, 'bitpirate', 'spiffs')
        st, _v = seq(st, H, [('use', 'bitpirate')])
        self.st = lf.owner_intent(st, self.STEP)

    def slot(self, st):
        return lf.Ctx(st, H).entry('bitpir')

    def assert_enabled_and_used(self, st, msg=None):
        self.assertEqual(lf.valid_image(st.fl, self.slot(st)), 'bitpirate', msg)
        self.assertEqual(lf.boot(st.copy(), 'SW'), ('G', 'bitpirate', 'bitpir'), msg)
        _s, v = seq(st, H, [('use', 'bitpirate')])
        self.assertIsNone(v, msg)

    def assert_left_disabled(self, st, status):
        self.assertTrue(status.startswith('recovery:'), status)
        self.assertIsNotNone(lf.Ctx(st, H).record()['op'])
        self.assertNotIn(self.slot(st), lf.listed_apps(st))           # stock lists only offer 0xE9
        self.assertEqual(lf.boot(st.copy(), 'SW')[1], 'meshcore')
        self.assertEqual(lf.auto_launch(st.copy(), H), 'L')

    def test_a_cut_header_rewrite_is_never_enabled_over_what_it_left(self):
        """Reachable under the model's own faults: the enable restores the disabled header
        (erase sector 0, program 0xFF and the rest); a cut there leaves 0xFF over a partly
        erased or partly written header, and recovery used to program 0xE9 over it."""
        for variant in ('before', 'torn0:partial', 'torn0:preprog', 'cut1', 'torn1:prefix', 'torn1:bits'):
            s2 = cut(self.st, H, self.STEP, 'rewrite-head-bitpir', variant)
            _t, s3, status = lf.run(s2, H, lf.h_recover, 'retry')
            self.assertEqual(status, 'replaced', variant)
            self.assert_enabled_and_used(s3, variant)

    def test_a_header_reading_0xe9_over_garbage_is_not_enabled(self):
        """Modelled directly: on real NOR a torn erase of sector 0 can leave 0xE9 over garbage
        (2026-12-11 boot-gate review), but the model's solid erase faults leave byte 0 at 0xFF
        (`partial`) or 0x00 (`preprog`).  Here it reads 0xE9 with every other byte erased.
        Without a card, recovery disables it and keeps the op; with one, it restores sector 0
        from the package and only then enables."""
        s2 = cut(self.st, H, self.STEP, 'enable-bitpir', 'before')
        base = lf.maddr(self.slot(s2)[3])
        head = lf.package_bytes('bitpirate')[:lf.UNIT]
        s2.fl.apply(('erase', base // lf.SECTOR))
        s2.fl.apply(('prog', base, b'\xe9' + bytes(head[i] if i % 2 else 0xFF for i in range(1, lf.UNIT))))
        self.assertEqual((lf.Ctx(s2, H).head(self.slot(s2)), lf.valid_image(s2.fl, self.slot(s2))), (0xE9, None))
        self.assertEqual(lf.Ctx(s2, H).record()['op']['phase'], 'enable')
        no_card = s2.copy()
        no_card.sd.present = False
        _t, s3, status = lf.run(no_card, H, lf.h_recover, 'retry')
        self.assert_left_disabled(s3, status)
        _t, s4, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assertEqual(status, 'replaced')
        self.assert_enabled_and_used(s4)

    def test_an_image_whose_body_differs_from_the_package_is_never_enabled(self):
        """Modelled directly ("enabled" covers the whole image, not sector 0 alone): a body
        that differs from the package, which the modelled faults cannot leave at this phase
        (the body is complete before the record reaches `enable`), is not repaired by
        restoring sector 0, so recovery stops with the slot not enabled and the op kept."""
        s2 = cut(self.st, H, self.STEP, 'enable-bitpir', 'before')
        s2.fl.apply(('prog', lf.maddr(self.slot(s2)[3]) + lf.SECTOR, b'\x00'))
        _t, s3, status = lf.run(s2, H, lf.h_recover, 'retry')
        self.assert_left_disabled(s3, status)


class RecordPlacement(unittest.TestCase):
    """Where ownership and the interruption are recorded decides whether they survive."""

    def scenario(self, d):
        st = seeded_generation(lf.initial('C/S2', d, guest='meshtastic'), 'bitpirate')
        st, v = seq(st, d, [('use', 'meshtastic', 'nvs_erase')])
        self.assertIsNone(v)
        return seq(st, d, [('replace', 'bitpirate', 'restore'), ('use', 'bitpirate')])

    def test_a_record_in_nvs_is_erased_by_a_guest_and_free_unknown_owners_lose_data(self):
        st, v = self.scenario(lf.Design('hardened', record='nvs', unknown='free', slots='fixed'))
        self.assertIsNone(v)
        self.assertEqual(lf.check_kept(st, lf.Design('hardened', record='nvs')), 'INV2:meshtastic-lost')

    def test_refusing_unknown_owners_is_safe_but_blocks_the_switch(self):
        d = lf.Design('hardened', record='nvs', unknown='refuse', slots='fixed')
        st = seeded_generation(lf.initial('C/S2', d, guest='meshtastic'), 'bitpirate')
        st, _v = seq(st, d, [('use', 'meshtastic', 'nvs_erase')])
        _t, _s, status = act(st, d, 'replace', 'bitpirate', 'restore')
        self.assertEqual(status, 'refused:unknown-owner')

    def test_a_dedicated_record_survives_the_wipe_and_the_switch_captures_first(self):
        st, v = self.scenario(H)
        self.assertIsNone(v)
        self.assertEqual(lf.findable(st, 'meshtastic', H), 'sd')

    def test_the_restore_destroys_any_marker_kept_in_its_target_first(self):
        """A record kept inside the partition being restored is gone after the restore's
        first step, while the restore is still incomplete: exactly when it is needed."""
        st, _v = seq(lf.initial('C/S2', S), S, [('backup', 'bitpir')])
        marker = lf.maddr(0x730000) + 32                 # spare bytes of the target's first sector
        st.fl.apply(('prog', marker, b'REC1'))
        s2 = cut(st, S, ('restore', 'bitpir'), 'restore-erase-spiffs-1', 'before')
        self.assertEqual(s2.fl.read(marker, 4), b'\xff' * 4)
        self.assertEqual(lf.fs_state(lf.Ctx(s2, S).units(lf.Ctx(s2, S).entry('spiffs'))), ('torn',))
        _t, s3, status = act(st, S, 'restore', 'bitpir')
        self.assertEqual((status, s3.fl.read(marker, 4)), ('restored', b'\xff' * 4))

    def test_stock_compaction_would_move_a_record_partition_at_the_end_of_flash(self):
        """The record must be a region no delete, compaction or partition-manager edit
        touches: a plain table entry after the guest's data moves down on the next delete
        (cardlab's replay of launcherPartitionCompact, partition_table_model.cpp:364-387)."""
        table = lf.LAYOUTS['C/S2'] + (('lcrec', 1, 0x40, 0x7FE000, 0x2000),)
        after = {e[0]: e[3] for e in lf.compaction(table, {'bitpir'})}
        self.assertEqual(after['lcrec'], 0x3C0000)

    def test_an_empty_index_file_reads_as_an_empty_index(self):
        st = lf.initial('C/S2', S)
        st.sd.files['/bkp/backupData.json'] = b''
        self.assertEqual(lf.Ctx(st, S).stock_index(), [])
        st.sd.files['/bkp/backupData.json'] = b'{"Installed":[{"appNum"'
        self.assertIsNone(lf.Ctx(st, S).stock_index())

    def test_every_boot_selection_erases_an_otadata_sector(self):
        trace, _s, _st = act(lf.initial('C/S2', S), S, 'launch', 'bitpir')
        self.assertEqual(trace[0][1].prims[0][0], 'erase')
        self.assertIn(trace[0][1].prims[0][1] * lf.SECTOR, lf.OTA)


class SdDurability(unittest.TestCase):
    """SD-REVERT (sdcard.py): a verified write can still revert at the next power cut."""

    def revert_outcomes(self, d):
        st, _v = seq(lf.initial('C/S2', d), d, lf.MILESTONE[:1])
        out, first = lf.explore_op(st, d, 'replace', ('meshtastic', 'fresh'), then=lf.MILESTONE[2:4], sd_revert=True)
        return bad(out), first

    def test_same_session_verification_cannot_stop_an_sd_revert(self):
        out, first = self.revert_outcomes(H)
        self.assertEqual(set(out), {'INV2:bitpirate-lost'})
        self.assertIn('+sd-revert', first['INV2:bitpirate-lost'][2])

    def test_a_durability_barrier_closes_it_under_the_reboot_durability_assumption(self):
        out, _first = self.revert_outcomes(lf.Design('hardened', slots='fixed', barrier=True))
        self.assertEqual(out, {})


class SeededSubset(unittest.TestCase):
    """The fast seeded subset kept for CI (deeper runs: lifecycle/searches.py)."""

    def test_random_schedules_find_nothing_against_fixed_slot_safeguards(self):
        """Up to three cuts per run; the owner recovers before each next step.  Runs that
        stop early only lost an action that never took effect (nothing was recorded)."""
        out, example = lf.random_runs(H, 60, seed=11, max_faults=3)
        self.assertEqual(bad(out), {}, example)
        self.assertGreaterEqual(out['ok:converged'], 50)

    def test_random_schedules_with_sd_reverts_need_the_barrier(self):
        out, _example = lf.random_runs(H, 60, seed=11, max_faults=3, sd_revert=True)
        self.assertTrue(set(bad(out)) <= {'INV2:bitpirate-lost', 'INV2:meshtastic-lost'} and bad(out))
        barrier = lf.Design('hardened', slots='fixed', barrier=True)
        out, example = lf.random_runs(barrier, 60, seed=11, max_faults=3, sd_revert=True)
        self.assertEqual(bad(out), {}, example)

    def test_random_schedules_find_the_stock_failures(self):
        out, _example = lf.random_runs(S, 10, seed=11)
        self.assertIn('INV1:meshtastic-ran-on-bitpirate-data', out)


if __name__ == '__main__':
    unittest.main()
