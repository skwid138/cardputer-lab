"""Fast, deterministic checks for the full-system flash endurance model (a few seconds).

Run from the repository root:

    python3 -m unittest discover -s research/guest-environments/tests -v

The model counts erases; these tests pin what it counts and why, not physical wear.
"""

import io
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'models'))

import endurance_model as em  # noqa: E402
import txn_model as tm  # noqa: E402


def hottest(rate, secs):
    return max((rate.get(s, 0) for s in secs), default=0)


class RecordStore(unittest.TestCase):
    def test_rates_come_from_the_transaction_model(self):
        """Same numbers as the slot study: rotation 0.75, first blank 3.00, G1 1.50 per switch."""
        for args, total, peak in (((8, 'next', 'copy'), 6, 0.75), ((8, 'first', 'copy'), 6, 3.0),
                                  ((2, 'first', 'rp'), 3, 1.5)):
            pat = em.record_pattern(*args)
            tot = Counter()
            for c in pat:
                tot.update(c)
            self.assertEqual(sum(tot.values()) / len(pat), total, args)
            self.assertEqual(max(tot.values()) / len(pat), peak, args)

    def test_protocol_rewrites_guest_sector0_once_per_switch(self):
        """Anchor for the forced sector-0 erase: P disables the outgoing magic in place, so every
        switch erases sector 0 exactly once, even when the body is skipped."""
        cfg = tm.Cfg('P', firm='copy', reprogram_torn='invalid', slots=8, pick='next')
        s = tm.initial_state(cfg)
        for n in range(6):
            intent = 'B' if n % 2 == 0 else 'A'
            trace, s, status = tm.run_session(s, cfg, {}, intent)
            names = [op.name for _s, op in trace]
            self.assertEqual(status, 'switched')
            self.assertEqual(names.count('erase-s0'), 1)
            self.assertEqual(names.count('magic:=00'), 1)
            s, v = tm.guest_run(s, cfg, {}, intent, Counter())
            self.assertIsNone(v)


class Staging(unittest.TestCase):
    def setUp(self):
        self.f = em.Flash()
        self.secs = list(range(100, 104))

    def test_nor_program_needs_an_erase(self):
        self.f.program(100, 'x')
        with self.assertRaises(AssertionError):
            self.f.program(100, 'y')

    def test_sector_policy_skips_equal_erases_only_what_it_must(self):
        f = self.f
        f.program(100, 'a')      # equal to target: skip
        f.program(101, 'b')      # differs: erase + program
        f.program(102, 'c')      # target blank: erase only
        # 103 blank, target 'd': program only, no erase
        em.stage(f, self.secs, ['a', 'B', None, 'd'], 'sector')
        self.assertEqual(f.erases, Counter({101: 1, 102: 1}))
        self.assertEqual(f.tok[100:104], ['a', 'B', None, 'd'])

    def test_unit_policy_rewrites_the_whole_64k_unit(self):
        f = self.f
        secs = list(range(16, 32))
        for s in secs:
            f.program(s, s)
        target = list(secs)
        target[5] = 'new'
        em.stage(f, secs, target, 'unit')
        self.assertEqual(sum(f.erases.values()), 16)
        em.stage(f, secs, target, 'unit')                      # now equal: verified skip
        self.assertEqual(sum(f.erases.values()), 16)

    def test_erase_all_erases_blank_sectors_too(self):
        em.stage(self.f, self.secs, [None] * 4, 'erase-all')
        self.assertEqual(sum(self.f.erases.values()), 4)


class SystemRates(unittest.TestCase):
    def test_staged_regions_are_hotter_than_the_rotating_record_store(self):
        """The record store is not the system's hottest region once anything is staged."""
        for pol in ('naive', 'unit', 'sector'):
            sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, pol, ('L', 'M'))
            self.assertEqual(hottest(rate, sysm.slot), 1.0, pol)
            self.assertGreaterEqual(hottest(rate, sysm.gdata), 1.0, pol)
            self.assertEqual(hottest(rate, sysm.nvs), 1.0, pol)
            self.assertEqual(hottest(rate, sysm.rec), 0.75, pol)
            self.assertEqual(hottest(rate, sysm.ota), 0.5, pol)

    def test_resident_switch_is_otadata_only(self):
        sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, 'sector', ('L', 'R'))
        self.assertEqual(hottest(rate, sysm.slot), 0)
        self.assertEqual(hottest(rate, sysm.nvs), 0)
        self.assertEqual(hottest(rate, sysm.rec), 0)
        self.assertEqual(hottest(rate, sysm.ota), 0.5)

    def test_swapping_nvs_on_resident_switches_makes_nvs_the_hottest(self):
        sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, 'sector', ('L', 'R'), nvs_swap=True)
        self.assertEqual(hottest(rate, sysm.nvs), 1.0)
        self.assertEqual(hottest(rate, sysm.rec), 0.75)
        self.assertEqual(hottest(rate, sysm.slot), 0)

    def test_content_aware_staging_leaves_the_stale_tail_alone(self):
        """MeshCore (366 sectors) <-> L (999 sectors): only MeshCore's extent wears."""
        sysm, rate, _n = em.run(em.NO_RESIDENT_LAYOUT, 'sector', ('MC', 'L'))
        worn = [i for i, s in enumerate(sysm.slot) if rate.get(s)]
        self.assertEqual(worn, list(range(366)))
        sysm, rate, _n = em.run(em.NO_RESIDENT_LAYOUT, 'naive', ('MC', 'L'))
        self.assertEqual(sum(1 for s in sysm.slot if rate.get(s)), 999)

    def test_same_image_profiles_rewrite_only_sector0(self):
        sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, 'sector', ('L/a', 'L/b'))
        slot = [rate.get(s, 0) for s in sysm.slot]
        self.assertEqual(slot[0], 1.0)
        self.assertEqual(max(slot[1:]), 0)

    def test_a_per_switch_stash_sector_is_a_second_fixed_hot_spot(self):
        _sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, 'sector', ('L', 'M'), stash=True)
        self.assertEqual(rate.get(em.STASH_SECTOR), 1.0)

    def test_sd_backed_data_removes_gdata_staging(self):
        sysm, rate, _n = em.run(em.RESIDENT_LAYOUT, 'sector', ('Lsd', 'Msd'))
        self.assertEqual(hottest(rate, sysm.gdata), 0)
        self.assertEqual(hottest(rate, sysm.slot), 1.0)

    def test_hybrid_feasibility(self):
        mc = em.footprint(em.GUESTS['MC'].app_bytes)
        big = em.footprint(em.GUESTS['L'].app_bytes)
        self.assertTrue(em.fits(mc, big)[1])                                   # today's plan
        self.assertFalse(em.fits(mc, big, em.footprint(em.GUESTS['S'].app_bytes))[1])


class NvsPolicy(unittest.TestCase):
    def test_same_value_is_not_written(self):
        nvs = em.Nvs(5)
        self.assertTrue(nvs.set('k', 1))
        self.assertFalse(nvs.set('k', 1))
        self.assertEqual(nvs.writes, 1)

    def test_gc_reclaims_the_page_with_most_unused_entries(self):
        nvs = em.Nvs(3)                        # free list [0, 1, 2]
        for i in range(126):                   # fill page 0 with static items
            nvs.set(('s', i), 0)
        for n in range(126):                   # page 1: one key rewritten
            nvs.set('hot', n)
        self.assertEqual(nvs.erases, Counter())
        nvs.set('hot', 'x')                    # page 1 full, one free page left -> GC page 1
        self.assertEqual(nvs.erases, Counter({1: 1}))

    def test_wear_concentrates_as_nvs_fills(self):
        low = em.nvs_launcher_switching(fill=0.3, bonds=3)
        high = em.nvs_launcher_switching(fill=0.9, bonds=3)
        self.assertGreater(high['hottest_page/switch'], 5 * low['hottest_page/switch'])
        with self.assertRaises(em.NvsFull):
            em.nvs_launcher_switching(fill=0.95, bonds=3)


class Analytic(unittest.TestCase):
    def test_spiffs_pages_per_save(self):
        self.assertEqual(em.spiffs_pages(em.MSGS_BYTES, rename=True), 74)
        self.assertEqual(em.spiffs_pages(em.CONTACTS_BYTES), 62)

    def test_partition_size_scales_spiffs_wear(self):
        small = em.spiffs_estimate(200, 200, 0x70000)
        big = em.spiffs_estimate(200, 200, 0x180000)
        self.assertAlmostEqual(small / big, 0x180000 / 0x70000)

    def test_crash_loop_days(self):
        self.assertAlmostEqual(em.crash_loop_days(3), 100_000 * 3 / 86_400)


class Reproducibility(unittest.TestCase):
    def test_tracked_results_match_the_model(self):
        buf = io.StringIO()
        em.report(buf)
        tracked = (ROOT / 'results' / 'endurance.txt').read_text()
        self.assertEqual(buf.getvalue(), tracked)


if __name__ == '__main__':
    unittest.main()
