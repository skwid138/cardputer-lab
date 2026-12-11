"""Targeted mutation checks for the alternative-layout model's guards (CLAUDE.md; manual, about a minute).

Each mutant breaks one guarded condition of `alt_layouts.py` in a temporary copy of the
research tree and runs `tests/test_alt_layouts.py`; a mutant is KILLED when at least one test
fails.  A* break the migration, B* the managed-slot switch and recovery, C* the newest-
generation mark, O* the oracle.

    python3 -I -B research/guest-environments/lifecycle/alt_mutation_checks.py . "$(command -v python3)" > research/guest-environments/lifecycle/results/alt-mutation-checks.txt

Arguments: the repository root and the Python to run the tests with; optional name prefixes
select mutants.  Equivalent mutants are explained in the lifecycle README.
"""
import datetime
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WT = Path(sys.argv[1])
PY = sys.argv[2]
ALT = 'research/guest-environments/lifecycle/alt_layouts.py'
M = [
    ('A1 migration writes the table before the copies', "def rdata_migrate(ctx, order='copy-first'):",
     "def rdata_migrate(ctx, order='table-first'):"),
    ('A2 migration copy not verified before the table write',
     "            if any(ctx.st.fl.read(dst + i * lf.SECTOR, lf.UNIT) != ctx.st.fl.read(src + i * lf.SECTOR, lf.UNIT)\n"
     "                   for i in range(n)):\n                return False\n", ''),
    ('A3 migration leaves the old images enabled',
     "        for lbl in ('meshco', 'bitpir'):\n            e = ctx.entry(lbl, table)\n            if e is not None:\n"
     "                yield from lf.disable_image(ctx, e)\n", ''),
    ('A4 migration does not erase the new slot\'s first sector',
     "        yield lf.erase_op('erase-slot-head', target[SLOT][3])\n", ''),
    ('B1 outgoing slot not disabled before the capture',
     "    yield from lf.disable_image(ctx, slot_e)\n    if (owner", "    if (owner"),
    ('B2 incoming image written enabled', "lf.image_units(app, 0xFF))", "lf.image_units(app, 0xE9))"),
    ('B3 capture the slot\'s occupant, not the data\'s owner', "n = yield from lf.h_capture(ctx, owner, label)",
     "n = yield from lf.h_capture(ctx, out_app or owner, label)"),
    ('B4 same-app restore not turned into keep', "    if owner == app and choice == 'restore':\n        choice = 'keep'",
     "    if False:\n        choice = 'keep'"),
    ('B5 barrier does not pause', "        if ctx.d.barrier:\n            yield from ctx.write_record(body(",
     "        if False:\n            yield from ctx.write_record(body("),
    ('B6 pending op not refused', "    if pending and not resume:\n        return 'refused:op-pending'",
     "    if False:\n        return 'refused:op-pending'"),
    ('B7 unknown owner not refused', "    if owner is None and not resume:\n        return 'refused:unknown-owner'",
     "    if False:\n        return 'refused:unknown-owner'"),
    ('B8 keep recovery demands a generation', "        if op.get('choice') == 'keep' and choice == 'retry':\n            blob = None",
     "        if False:\n            blob = None"),
    ('C1 mark not checked before a restore',
     "if marking(ctx.d) and not resume and app in marks and [g[0][0], g[0][1][:16]] != marks[app]:", "if False:"),
    ('C2 mark not updated by a capture',
     "            marks[owner] = [n, next(x[1] for x in lf.gens(ctx, owner, label) if x[0] == n)[:16]]",
     "            pass"),
    ('O1 oracle: MeshCore on another app\'s volume not flagged', "if state[0] == 'ok' and state[1] != 'meshcore':",
     "if False:"),
]
only = sys.argv[3:]
ver = subprocess.run([PY, '-c', 'import platform; print(platform.python_version())'], capture_output=True,
                     text=True).stdout.strip()
print(f'# Alternative-layout mutation checks, {datetime.date.today().isoformat()}; tests run with CPython {ver}')
print(f'# {ALT} SHA-256 {hashlib.sha256((WT / ALT).read_bytes()).hexdigest()}')
print('# A mutant is KILLED when at least one test in test_alt_layouts.py fails; equivalent survivors: see '
      'lifecycle/README.md')
for name, old, new in M:
    if only and not any(name.startswith(o) for o in only):
        continue
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for d in ('research/guest-environments', 'research/firmware-catalog', 'tools/cardlab/src'):
            shutil.copytree(WT / d, root / d, ignore=shutil.ignore_patterns('__pycache__', 'supplemental', 'models'))
        f = root / ALT
        s = f.read_text()
        n = s.count(old)
        if n != 1:
            print(f'{name}: PATTERN MATCHED {n} TIMES')
            continue
        f.write_text(s.replace(old, new))
        r = subprocess.run([PY, '-I', '-B', '-m', 'unittest', 'discover', '-s', str(root / 'research/guest-environments/tests'),
                            '-p', 'test_alt_layouts.py'], capture_output=True, text=True, cwd=root, timeout=900)
        fails = [ln.split(' (')[0].replace('FAIL: ', '').replace('ERROR: ', '') for ln in r.stderr.splitlines()
                 if ln.startswith(('FAIL:', 'ERROR:'))]
        verdict = 'KILLED' if r.returncode else 'SURVIVED'
        print(f'{name}: {verdict} ({len(fails)} failing: {", ".join(fails[:4])}{"..." if len(fails) > 4 else ""})',
              flush=True)
