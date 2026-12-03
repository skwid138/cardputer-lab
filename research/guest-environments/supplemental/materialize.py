#!/usr/bin/env python3
"""Rebuild the working layout of one 2026-12-02 supplemental track.  RESEARCH ONLY.

    python3 -I materialize.py <track> <out_dir>
    python3 -I materialize.py --list

Each track's scripts ran in a scratch directory holding an unmodified copy of the byte
harness (PR #36 at 2d4d846) and a variant copy that differs only in `system.py`.  The
repository tracks the scripts, representative results and that difference as
`<track>/system.patch`.  This script:

  1. checks that the tracked harness is the revision the patch was made against
     (SHA-256 of every harness file), and refuses otherwise;
  2. applies the patch in memory and checks the patched `system.py` against the
     recorded SHA-256; for `observability`, checks that `models/txn_model.py` is one of
     the two revisions its outputs were recorded with (TXN_MODELS);
  3. only then builds the track in a temporary directory beside <out_dir>: the track
     directory, the patched harness copy where the track's scripts look for it, and an
     unpatched copy or a copy of `txn_model.py` where a track needs one;
  4. renames the finished tree to <out_dir>, which must be new or empty.

It fails closed: on any refusal or error the temporary tree is removed and <out_dir>
is left as it was, so a refused run leaves nothing usable behind.  It writes only
<out_dir> and that temporary sibling (creating missing parent directories) and never
modifies a tracked file.  Standard library only; the patch is applied by a strict
unified-diff reader, and the SHA-256 check of the result is the real guard.

Output: a JSON summary on stdout (`"version": 1`), including which `txn_model.py`
revision was copied; errors on stderr.  Exit codes: 0 success, 1 a precondition
failed (hash mismatch, unknown `txn_model.py`, patch does not apply, output directory
not empty), 2 usage.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                  # research/guest-environments
HARNESS_FILES = {                                   # PR #36 @ 2d4d846, as its README records
    'codec.py': '7dc7ad58a060f7585c7a8b1668289639a6338c2139b5257a4be7f6a1d7eeff8a',
    'differential.py': '4091500cb442137b99bdcb9516707b079bbd7f29c75044e4842bd6572a2ef8ea',
    'nor.py': '0c6558e7aae53f45c9ef075dedb07bb72887e19faf6f399a206cf335326dd69d',
    'sdcard.py': '6b3b7cf69dd998a1b3008837ad1f769ad72ea988417fd324498694df2f35678e',
    'searches.py': '6a496ba74844c7854764474dae305a9391916fa4ba30ab2a9352c40a5af1f382',
    'system.py': '3b3470f16a341dce52894da9669803fcf13c00e25e539e1d075f2cc63322aec0',
}
TRACKS = {
    # variant: where the patched harness goes; patched: SHA-256 of the patched system.py;
    # baseline: where an unpatched harness (+ models) goes; work: where txn_model.py goes.
    'premise-b': dict(variant='variant/harness',
                      patched='32930d08b8f2b3cc94723fe23ba8ab9161b0c30023643953011c13b97d3b52f3'),
    'finding-8': dict(variant='variant/harness',
                      patched='920c2588e938781c5880b00a36982b6646d9a558c3f98faf4446748e4894e878'),
    'f1-dedup': dict(variant='variants/harness',
                     patched='bbe951f3bb6208ba12d0c023d50772ed9a9289576c8f7068d1d6b2872c661aed',
                     baseline='upstream36/research/guest-environments'),
    'observability': dict(work='work'),
}
# The observability outputs and the CI leak counts are recorded for exactly these
# revisions of models/txn_model.py; any other revision is refused.
TXN_MODELS = {
    'bc07754dd7d7c00136f23c833d35d2d0f305fcd73c8ee869f66b103d0a897faf': 'main before PR #33 (after the G1c slot study)',
    '1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84': 'PR #33 (main from its merge, 0a18e87)',
}


class Refused(Exception):
    """A precondition failed; nothing was left at <out_dir>."""


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def apply_patch(text, patch):
    """Apply a single-file unified diff.  Every context and removed line must match exactly."""
    src = text.splitlines(keepends=True)
    lines = patch.splitlines(keepends=True)
    out, i, k = [], 0, 0
    while k < len(lines) and not lines[k].startswith('@@'):
        k += 1                                       # --- / +++ headers
    if k == len(lines):
        raise Refused('patch has no hunks')
    while k < len(lines):
        m = re.match(r'@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@', lines[k])
        if not m:
            raise Refused(f'bad hunk header: {lines[k]!r}')
        start = int(m.group(1)) - (0 if m.group(2) == '0' else 1)
        if start < i:
            raise Refused('overlapping hunks')
        out.extend(src[i:start])
        i = start
        k += 1
        while k < len(lines) and not lines[k].startswith('@@'):
            tag, body = lines[k][:1], lines[k][1:]
            if tag in (' ', '-'):
                if i >= len(src) or src[i] != body:
                    raise Refused(f'patch does not apply at source line {i + 1}')
                if tag == ' ':
                    out.append(src[i])
                i += 1
            elif tag == '+':
                out.append(body)
            elif tag != '\\':                        # "\ No newline at end of file"
                raise Refused(f'bad patch line: {lines[k]!r}')
            k += 1
    out.extend(src[i:])
    return ''.join(out)


def check_harness(harness=ROOT / 'harness'):
    for name, want in HARNESS_FILES.items():
        got = sha256(harness / name)
        if got != want:
            raise Refused(f'harness/{name} is {got}, not the revision the patches were made against ({want})')


def materialize(track, out, root=ROOT):
    spec = TRACKS[track]
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise Refused(f'{out} is not empty')
    harness = root / 'harness'
    check_harness(harness)
    # Every check that can refuse runs before anything is written.
    patched = None
    if 'variant' in spec:
        src = (harness / 'system.py').read_bytes().decode('utf-8')
        patch = (HERE / track / 'system.patch').read_bytes().decode('utf-8')
        patched = apply_patch(src, patch).encode('utf-8')
        got = hashlib.sha256(patched).hexdigest()
        if got != spec['patched']:
            raise Refused(f'patched system.py is {got}, expected {spec["patched"]}')
    txn = None
    if 'work' in spec:
        txn_bytes = (root / 'models' / 'txn_model.py').read_bytes()   # the bytes checked are the bytes copied
        txn = hashlib.sha256(txn_bytes).hexdigest()
        if txn not in TXN_MODELS:
            raise Refused(f'models/txn_model.py is {txn}, not a revision the observability outputs were '
                          f'recorded with ({", ".join(TXN_MODELS)})')
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f'.{out.name}.partial-', dir=out.parent))
    try:
        shutil.copytree(HERE / track, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
        made = {}
        if 'variant' in spec:
            dst = tmp / spec['variant']
            dst.mkdir(parents=True)
            for name in HARNESS_FILES:
                shutil.copy2(harness / name, dst / name)
            (dst / 'system.py').write_bytes(patched)
            made['variant_system_py'] = spec['patched']
        if 'baseline' in spec:
            base = tmp / spec['baseline']
            shutil.copytree(harness, base / 'harness', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(root / 'models', base / 'models', ignore=shutil.ignore_patterns('__pycache__'))
        if 'work' in spec:
            dst = tmp / spec['work']
            dst.mkdir(parents=True)
            (dst / 'txn_model.py').write_bytes(txn_bytes)
            made['txn_model_py'] = txn
        if out.exists():
            out.rmdir()                     # empty, checked above; fails if it is no longer
        tmp.rename(out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    summary = dict(version=1, track=track, out=str(out), sha256=made)
    if txn:
        summary['txn_model'] = TXN_MODELS[txn]
    return summary


def main(argv):
    if len(argv) == 2 and argv[1] in ('-h', '--help'):
        print(__doc__)
        return 0
    if len(argv) == 2 and argv[1] == '--list':
        print(json.dumps(dict(version=1, tracks=sorted(TRACKS))))
        return 0
    if len(argv) != 3 or argv[1] not in TRACKS:
        print(f'usage: materialize.py <{"|".join(sorted(TRACKS))}> <out_dir>  (or --list, --help)', file=sys.stderr)
        return 2
    try:
        print(json.dumps(materialize(argv[1], argv[2])))
    except Refused as e:
        print(f'materialize: refused: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
