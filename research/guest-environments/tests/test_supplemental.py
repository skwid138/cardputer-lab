"""Replays of the 2026-12-02 supplemental counterexamples and checks (a few seconds).

Run from the repository root:

    python3 -m unittest discover -s research/guest-environments/tests -v

`research/guest-environments/supplemental/` keeps each variant harness as a patch against
`harness/system.py`.  These tests rebuild every track in a temporary directory with
`materialize.py`, which checks the recorded SHA-256 of the patched file, and replay the
decisive counterexamples and cost figures in a subprocess (the variants reuse the
harness's module names, so they cannot share this process).  Every result is [model].
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'supplemental'))

import materialize as mz  # noqa: E402


def run(cwd, *args):
    return subprocess.run([sys.executable, '-I', '-B', *args], cwd=cwd, capture_output=True, text=True, timeout=600)


class Track(unittest.TestCase):
    track = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name) / self.track
        self.summary = mz.materialize(self.track, self.out)

    def tearDown(self):
        self._tmp.cleanup()


class Materialize(unittest.TestCase):
    def test_every_track_rebuilds_with_its_recorded_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            for track, spec in mz.TRACKS.items():
                with self.subTest(track):
                    s = mz.materialize(track, Path(d) / track)
                    if 'patched' in spec:
                        self.assertEqual(s['sha256']['variant_system_py'], spec['patched'])
                        self.assertEqual(mz.sha256(Path(d) / track / spec['variant'] / 'system.py'), spec['patched'])

    def test_refuses_a_non_empty_output_directory(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'keep').write_text('x')
            with self.assertRaises(mz.Refused):
                mz.materialize('premise-b', d)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['keep'])

    def test_refuses_a_harness_at_another_revision_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'root'
            shutil.copytree(ROOT / 'harness', root / 'harness', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'models', root / 'models', ignore=shutil.ignore_patterns('__pycache__'))
            nor = root / 'harness' / 'nor.py'
            nor.write_text(nor.read_text() + '\n')
            out = Path(d) / 'out'
            with self.assertRaises(mz.Refused):
                mz.materialize('finding-8', out, root=root)
            self.assertFalse(out.exists())

    def test_a_patched_file_with_another_hash_is_refused(self):
        saved = mz.TRACKS['f1-dedup']
        mz.TRACKS['f1-dedup'] = dict(saved, patched='0' * 64)
        try:
            with tempfile.TemporaryDirectory() as d, self.assertRaises(mz.Refused):
                mz.materialize('f1-dedup', Path(d) / 'out')
        finally:
            mz.TRACKS['f1-dedup'] = saved

    def test_a_patch_whose_context_does_not_match_is_refused(self):
        patch = (mz.HERE / 'f1-dedup' / 'system.patch').read_text()
        src = (ROOT / 'harness' / 'system.py').read_text()
        self.assertNotEqual(mz.apply_patch(src, patch), src)
        with self.assertRaises(mz.Refused):
            mz.apply_patch(src.replace('raise SafeStop(\'wait:no-blank-record-slot\')', 'pass'), patch)

    def test_cli_usage_and_list(self):
        self.assertEqual(run(mz.HERE, 'materialize.py').returncode, 2)
        listed = run(mz.HERE, 'materialize.py', '--list')
        self.assertEqual(json.loads(listed.stdout), dict(version=1, tracks=sorted(mz.TRACKS)))


class PremiseBVariants(Track):
    """The 5-fault two-transaction witness, and F1, gc-all, tomb and epoch from its state."""
    track = 'premise-b'

    def test_witness_and_mitigations_replay(self):
        r = run(self.out, 'test_premise_b_variants.py')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 5 tests', r.stderr)


class Finding8(Track):
    """Minimized finding-8 witnesses W1/W2, the storm witnesses, and erase_first closing them."""
    track = 'finding-8'

    def test_witnesses_replay(self):
        r = run(self.out, '-m', 'unittest', 'discover', '-s', 'tests')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 11 tests', r.stderr)


class F1Dedup(Track):
    """Record-store costs of F1 and F1 + dedup, and the patterns the endurance study reads."""
    track = 'f1-dedup'

    def test_costs_and_patterns(self):
        r = run(self.out, 'record_patterns.py')
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {c['key']: (c['erases_per_switch'], c['hottest_slot_per_switch']) for c in json.loads(r.stdout)['candidates']}
        self.assertEqual(got, {'g1c-8+1-published': (6.0, 0.75), 'g1c-8+1-f1': (14.0, 1.625),
                               'g1c-8+1-f1-dedup': (11.0, 1.25), 'g1c-4+1-f1': (10.0, 2.25),
                               'g1c-4+1-f1-dedup': (7.0, 1.5)})
        tracked = ROOT / 'results' / 'record-patterns.json'      # added by PR #34
        if tracked.exists():
            self.assertEqual(r.stdout, tracked.read_text())


class Observability(Track):
    """The noninterference check finds premise B in txn_model.py, and none of it with F1."""
    track = 'observability'

    def leaks(self, *flags):
        r = run(self.out, 'noninterference.py', 'work', '2', '300000', *flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        return {m.group(1): int(m.group(2)) for m in re.finditer(r'^== (\S+):.* leaking-groups=(\d+)', r.stdout, re.M)}

    def test_f1_removes_the_record_store_leaks(self):
        base, f1 = self.leaks(), self.leaks('--f1')
        for cfg in ('G1c-8+1', 'G1c-4+1'):
            self.assertGreater(base[cfg], 0, cfg)
            self.assertEqual(f1[cfg], 0, cfg)
        self.assertGreater(f1['G1-rp-2'], 0)          # its repersist scrub is outside F1


if __name__ == '__main__':
    unittest.main()
