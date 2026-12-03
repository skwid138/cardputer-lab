"""Replays of the 2026-12-02 supplemental counterexamples and checks (a few seconds).

Run from the repository root:

    python3 -m unittest discover -s research/guest-environments/tests -v

`research/guest-environments/supplemental/` keeps each variant harness as a patch against
`harness/system.py`.  These tests rebuild every track in a temporary directory with
`materialize.py`, which checks the recorded SHA-256 of the patched file (and pins
`txn_model.py` for the observability track), and replay the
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


def copy_root(dst):
    """A scratch copy of harness/, models/ and supplemental/, laid out as in the repository."""
    for name in ('harness', 'models', 'supplemental'):
        shutil.copytree(ROOT / name, dst / name, ignore=shutil.ignore_patterns('__pycache__'))
    return dst


def leaks_by_config(text):
    """{config: (leaking observation groups, solidified-twin leaks)} from noninterference.py output."""
    got, twins = {}, None
    for line in text.splitlines():
        m = re.match(r'\s+solidified-twin leaks: (\d+)$', line)
        if m:
            twins = int(m.group(1))
        m = re.match(r'== (\S+):.* leaking-groups=(\d+)', line)
        if m:
            got[m.group(1)] = (int(m.group(2)), twins)
            twins = None
    return got


# Depth 2, `noninterference.py work 2 300000 [--f1]`: (leaking groups, solidified-twin leaks)
# per configuration, for each txn_model.py revision materialize.py accepts.  The two
# revisions give the same counts.  PR #33's are recorded in
# supplemental/observability/results/noninterference_pr33_d2.txt (checked below); main's
# before #33 were checked on 2026-12-03 (supplemental/README.md, Provenance).
D2_COUNTS = {
    'baseline': {'G1c-8+1': (229, 712), 'G1c-4+1': (229, 712), 'G1-rp-2': (19, 236)},
    '--f1': {'G1c-8+1': (0, 0), 'G1c-4+1': (0, 0), 'G1-rp-2': (19, 236)},
}
LEAKS_D2 = {
    'bc07754dd7d7c00136f23c833d35d2d0f305fcd73c8ee869f66b103d0a897faf': D2_COUNTS,     # main before #33
    '1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84': D2_COUNTS,     # PR #33
}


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

    def test_refuses_an_output_path_that_is_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'out'
            out.write_text('x')
            with self.assertRaises(mz.Refused):
                mz.materialize('premise-b', out)
            self.assertEqual(out.read_text(), 'x')
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['out'])

    def test_an_empty_output_directory_is_filled(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'out'
            out.mkdir()
            mz.materialize('premise-b', out)
            self.assertTrue((out / 'variant' / 'harness' / 'system.py').is_file())
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['out'])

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
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['root'])

    def test_a_patched_file_with_another_hash_is_refused_and_leaves_nothing(self):
        saved = mz.TRACKS['f1-dedup']
        mz.TRACKS['f1-dedup'] = dict(saved, patched='0' * 64)
        try:
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaises(mz.Refused):
                    mz.materialize('f1-dedup', Path(d) / 'out')
                self.assertEqual(list(Path(d).iterdir()), [])
        finally:
            mz.TRACKS['f1-dedup'] = saved

    def test_a_tampered_patch_is_refused_and_leaves_nothing(self):
        # The patch still applies, but the result is not the recorded system.py: the CLI
        # must exit 1 and leave neither <out_dir> nor a partial tree beside it.
        with tempfile.TemporaryDirectory() as d:
            root = copy_root(Path(d) / 'root')
            patch = root / 'supplemental' / 'premise-b' / 'system.patch'
            text = patch.read_text()
            i = text.index('\n+', text.index('@@')) + 1
            patch.write_text(text[:i + 1] + '#' + text[i + 1:])
            out = Path(d) / 'out'
            r = run(root / 'supplemental', 'materialize.py', 'premise-b', str(out))
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn('patched system.py is', r.stderr)
            self.assertEqual(r.stdout, '')
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['root'])

    def test_a_tampered_harness_is_refused_by_the_cli_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = copy_root(Path(d) / 'root')
            nor = root / 'harness' / 'nor.py'
            nor.write_text(nor.read_text() + '\n')
            out = Path(d) / 'out'
            out.mkdir()
            r = run(root / 'supplemental', 'materialize.py', 'finding-8', str(out))
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn('harness/nor.py is', r.stderr)
            self.assertEqual(list(out.iterdir()), [])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['out', 'root'])

    def test_an_error_while_building_leaves_the_output_as_it_was(self):
        # f1-dedup copies models/ after the patched harness is written; without it the copy
        # fails part-way through the build.  The partial tree must be removed, and an empty
        # <out_dir> that existed before must still be there, still empty.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'root'
            shutil.copytree(ROOT / 'harness', root / 'harness', ignore=shutil.ignore_patterns('__pycache__'))
            for pre_existing in (False, True):
                out = Path(d) / f'out-{pre_existing}'
                if pre_existing:
                    out.mkdir()
                with self.subTest(pre_existing=pre_existing):
                    with self.assertRaises(OSError):
                        mz.materialize('f1-dedup', out, root=root)
                    self.assertEqual(out.exists(), pre_existing)
                    if pre_existing:
                        self.assertEqual(list(out.iterdir()), [])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['out-True', 'root'])

    def test_an_unknown_txn_model_is_refused_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'root'
            shutil.copytree(ROOT / 'harness', root / 'harness', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'models', root / 'models', ignore=shutil.ignore_patterns('__pycache__'))
            txn = root / 'models' / 'txn_model.py'
            txn.write_text(txn.read_text() + '\n')
            out = Path(d) / 'out'
            with self.assertRaises(mz.Refused):
                mz.materialize('observability', out, root=root)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['root'])

    def test_reports_the_txn_model_revision_it_copied(self):
        with tempfile.TemporaryDirectory() as d:
            s = mz.materialize('observability', Path(d) / 'out')
            sha = mz.sha256(ROOT / 'models' / 'txn_model.py')
            self.assertEqual(s['sha256']['txn_model_py'], sha)
            self.assertEqual(mz.sha256(Path(d) / 'out' / 'work' / 'txn_model.py'), sha)
            self.assertEqual(s['txn_model'], mz.TXN_MODELS[sha])

    def test_every_accepted_txn_model_has_recorded_leak_counts(self):
        self.assertEqual(set(mz.TXN_MODELS), set(LEAKS_D2))

    def test_every_sha256sums_entry_verifies_and_lists_every_file(self):
        listed = {}
        for line in (mz.HERE / 'SHA256SUMS').read_text().splitlines():
            digest, name = line.split('  ', 1)
            listed[name] = digest
        for name, digest in listed.items():
            with self.subTest(name):
                self.assertEqual(mz.sha256(mz.HERE / name), digest)
        present = {p.relative_to(mz.HERE).as_posix() for p in mz.HERE.rglob('*')
                   if p.is_file() and '__pycache__' not in p.parts}
        self.assertEqual(present - {'README.md', 'SHA256SUMS'}, set(listed))

    def test_a_patch_whose_context_does_not_match_is_refused(self):
        patch = (mz.HERE / 'f1-dedup' / 'system.patch').read_text()
        src = (ROOT / 'harness' / 'system.py').read_text()
        self.assertNotEqual(mz.apply_patch(src, patch), src)
        with self.assertRaises(mz.Refused):
            mz.apply_patch(src.replace('raise SafeStop(\'wait:no-blank-record-slot\')', 'pass'), patch)

    def test_a_malformed_patch_is_refused(self):
        src = 'a\nb\nc\n'
        for name, patch in (('no hunks', '--- a\n+++ b\n'),
                            ('bad hunk header', '@@ nonsense @@\n a\n'),
                            ('overlapping hunks', '@@ -2,1 +2,1 @@\n-b\n+B\n@@ -1,1 +1,1 @@\n-a\n+A\n'),
                            ('bad patch line', '@@ -1,1 +1,1 @@\n?a\n')):
            with self.subTest(name), self.assertRaises(mz.Refused):
                mz.apply_patch(src, patch)
        self.assertEqual(mz.apply_patch(src, '@@ -2,1 +2,1 @@\n-b\n+B\n'), 'a\nB\nc\n')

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
    """The noninterference check finds premise B in txn_model.py, and none of it with F1.

    G1c's record-store leaks drop to 0 with F1; the 2-slot G1 configuration keeps its
    19 leaking groups, because its repersist scrub is outside F1."""
    track = 'observability'

    def leaks(self, *flags):
        r = run(self.out, 'noninterference.py', 'work', '2', '300000', *flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        return leaks_by_config(r.stdout)

    def test_leak_counts_at_depth_2(self):
        want = LEAKS_D2[self.summary['sha256']['txn_model_py']]
        self.assertEqual({'baseline': self.leaks(), '--f1': self.leaks('--f1')}, want)

    def test_the_recorded_depth_2_output_has_the_same_counts(self):
        text = (ROOT / 'supplemental' / 'observability' / 'results' / 'noninterference_pr33_d2.txt').read_text()
        sections = re.split(r'^### variant: (\S+)\n', text, flags=re.M)[1:]
        got = {name: leaks_by_config(body) for name, body in zip(sections[::2], sections[1::2])}
        self.assertEqual(got, LEAKS_D2['1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84'])


if __name__ == '__main__':
    unittest.main()
