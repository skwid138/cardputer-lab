"""Checks for the premise-B record-store candidate study (endurance_candidates.py; about 1 s).

Run from the repository root:

    python3 -m unittest discover -s research/guest-environments/tests -v

The patterns in results/record-patterns.json were measured on the byte harness (PR #36).
These tests pin what the endurance model does with them; they say nothing about silicon.
"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'models'))

import endurance_candidates as ec  # noqa: E402
import endurance_model as em  # noqa: E402

CANDS = ec.load_patterns()
WL = {w[0]: w for w in ec.WORKLOADS}
STAGING = ('two guests', 'two guests, no skip', 'mixed', 'resident<->guest, nvs swapped', 'no resident: MC<->L')


class Patterns(unittest.TestCase):
    def test_each_pattern_matches_its_recorded_summary(self):
        doc = json.loads(ec.PATTERNS.read_text())
        for c in doc['candidates']:
            with self.subTest(c['key']):
                ps = ec.per_slot(CANDS[c['key']]['pattern'])
                self.assertAlmostEqual(sum(ps.values()), c['erases_per_switch'])
                self.assertAlmostEqual(max(ps.get(i, 0) for i in range(c['slots'])), c['hottest_slot_per_switch'])

    def test_f1_costs_and_the_reserve(self):
        """PR #36's 14 vs 6 is the 8 + 1 figure; F1 scrubs the idle reserve on every switch."""
        for key, total, hottest, reserve in (('g1c-8+1-published', 6, 0.75, 0.0), ('g1c-8+1-f1', 14, 1.625, 1.0),
                                             ('g1c-8+1-f1-dedup', 11, 1.25, 1.0), ('g1c-4+1-f1', 10, 2.25, 1.0),
                                             ('g1c-4+1-f1-dedup', 7, 1.5, 1.0)):
            with self.subTest(key):
                c = CANDS[key]
                ps = ec.per_slot(c['pattern'])
                self.assertAlmostEqual(sum(ps.values()), total)
                self.assertAlmostEqual(max(ps.get(i, 0) for i in range(c['slots'])), hottest)
                self.assertAlmostEqual(ps.get(c['slots'], 0), reserve)

    def test_fewer_slots_are_hotter_under_f1(self):
        """Corrects "fewer slots may win on endurance": 4 + 1 is hotter than 8 + 1, but cheaper in total."""
        p8, p4 = ec.per_slot(CANDS['g1c-8+1-f1']['pattern']), ec.per_slot(CANDS['g1c-4+1-f1']['pattern'])
        self.assertGreater(max(p4.values()), max(p8.values()))
        self.assertLess(sum(p4.values()), sum(p8.values()))

    def test_rows_of_the_wrong_width_are_rejected(self):
        doc = json.loads(ec.PATTERNS.read_text())
        doc['candidates'][0]['period'][0].append(0)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / 'bad.json'
            bad.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                ec.load_patterns(bad)
            doc['version'] = 2
            bad.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                ec.load_patterns(bad)


class Layout(unittest.TestCase):
    def test_the_ninth_record_sector_comes_from_lnvs(self):
        for base, lay in ((em.RESIDENT_LAYOUT, ec.RES), (em.NO_RESIDENT_LAYOUT, ec.NORES)):
            regions = {r.name: r for r in lay}
            self.assertEqual(len(em.sectors(regions['records'])), 9)
            self.assertEqual(regions['records'].offset + regions['records'].size, regions['lnvs'].offset)
            self.assertEqual(sum(r.size for r in lay), sum(r.size for r in base))
            spans = sorted((r.offset, r.offset + r.size) for r in lay)
            self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), 'regions overlap')


class SystemWear(unittest.TestCase):
    def test_the_published_pattern_reproduces_the_original_study(self):
        """txn_model.py's pattern on the 9-sector layout gives the original endurance.txt figures,
        and the byte harness's published (oracle) pattern gives the same per-region rates."""
        sysm, rate, n = em.run(em.RESIDENT_LAYOUT, 'unit', ('L', 'M'))
        orig = em.summarise(em.RESIDENT_LAYOUT, sysm, rate, n)
        a = ec.run(WL['two guests'], CANDS[ec.TXN_MODEL])['sm']
        b = ec.run(WL['two guests'], CANDS['g1c-8+1-published'])['sm']
        for sm in (a, b):
            self.assertAlmostEqual(sm['total'], orig['total'])
            self.assertEqual(sm['peak'][0], 'gdata')
            for region in ('guest', 'gdata', 'nvs', 'records', 'otadata'):
                self.assertAlmostEqual(sm['hottest'][region][0], orig['hottest'][region][0], msg=region)

    def test_under_f1_the_record_store_is_the_hottest_region(self):
        """Corrects "the record store is not the hottest region": that holds only under premise B."""
        for wl in STAGING:
            with self.subTest(wl):
                pub = ec.run(WL[wl], CANDS[ec.TXN_MODEL])
                self.assertNotEqual(pub['sm']['peak'][0], 'records')
                for key in ('g1c-8+1-f1', 'g1c-8+1-f1-dedup', 'g1c-4+1-f1', 'g1c-4+1-f1-dedup'):
                    r = ec.run(WL[wl], CANDS[key])
                    self.assertEqual(r['sm']['peak'][0], 'records', key)
                    self.assertGreater(r['rec_ordinary'], r['sm']['hottest']['gdata'][0], key)

    def test_f1_leaves_every_other_region_unchanged(self):
        pub = ec.run(WL['two guests'], CANDS[ec.TXN_MODEL])['sm']
        f1 = ec.run(WL['two guests'], CANDS['g1c-8+1-f1'])['sm']
        for region in ('guest', 'gdata', 'nvs', 'otadata'):
            self.assertAlmostEqual(f1['hottest'][region][0], pub['hottest'][region][0], msg=region)
        self.assertAlmostEqual(f1['total'] - pub['total'], 14 - 6)


class Reproducibility(unittest.TestCase):
    def test_tracked_results_match_the_study(self):
        buf = io.StringIO()
        ec.report(buf)
        self.assertEqual(buf.getvalue(), (ROOT / 'results' / 'endurance-candidates.txt').read_text())


if __name__ == '__main__':
    unittest.main()
