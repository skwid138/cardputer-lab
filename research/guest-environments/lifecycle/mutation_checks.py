"""Targeted mutation checks for the lifecycle model's guards (CLAUDE.md; manual, about a minute).

Each mutant breaks one guarded condition in a temporary copy of the research tree and
runs the lifecycle tests; a mutant is KILLED when at least one test fails.  M* break the
safeguards, S* the stock and boot behaviour the counterexamples depend on, R* the replay.

    python3 -I -B research/guest-environments/lifecycle/mutation_checks.py . "$(command -v python3)" > research/guest-environments/lifecycle/results/mutation-checks.txt

Arguments: the repository root and the Python to run the tests with; optional name
prefixes select mutants.  Equivalent mutants are explained in the lifecycle README.
"""
import datetime, hashlib, shutil, subprocess, sys, tempfile
from pathlib import Path

WT = Path(sys.argv[1])
PY = sys.argv[2]
LF = 'research/guest-environments/lifecycle/launcher_flows.py'
RP = 'research/guest-environments/lifecycle/replay_post_stage8.py'
M = [
 ('M1 capture read-back skipped', LF, "    if ctx.sd_read(path + '.bin') != blob:                   # read-back verification\n        return None\n", ''),
 ('M1+M2 read-back skipped and generation not re-verified', LF, "    if ctx.sd_read(path + '.bin') != blob:                   # read-back verification\n        return None\n", "", "and len(blob) == sc['size'] and hashlib.sha256(blob).hexdigest() == sc['sha256']):", "and True):"),
 ('M2 generation hash not checked', LF, "and len(blob) == sc['size'] and hashlib.sha256(blob).hexdigest() == sc['sha256']):", "and True):"),
 ('M3 no verify after writing data', LF, "        if ctx.part_bytes(data_e) != src:                    # verify after writing (capability 2)\n            return 'recovery:data-verify-failed'\n", ''),
 ('M4 outgoing guest not disabled before capture', LF, "    if out_e is not None and ctx.d.gate == 'magic':\n        yield from disable_image(ctx, out_e)\n", "    if False:\n        pass\n"),
 ('M5 image written enabled (no enable-last)', LF, "    magic = 0xFF if ctx.d.gate == 'magic' else 0xE9\n    if ctx.d.slots == 'fixed':", "    magic = 0xE9\n    if ctx.d.slots == 'fixed':"),
 ('M6 unknown owner treated as free', LF, "        if ctx.d.unknown == 'refuse':\n            return 'refused:unknown-owner'", "        if False:\n            return 'refused:unknown-owner'"),
 ('M7 no capture before overwrite', LF, "            and not covered(ctx, owner, label, data_e)):", "            and False):"),
 ('M8 same-app restore not turned into keep', LF, "    if owner == app and choice == 'restore':\n        # The", "    if False:\n        # The"),
 ('M9 restored generation not pinned', LF, "        if op.get('gen') is not None:\n            g = [x for x in g if x[0] == op['gen']]\n", ''),
 ('M10 launch without owner check', LF, "    if rec is None or rec.get('op') or app is None or rec['owners'].get(PKG[app]['mount']) != app:\n        return 'refused:owner-check'\n", ''),
 ('M11 countdown ignores a pending op', LF, "        if rec is None or rec.get('op'):\n            return 'L'\n", ''),
 ('M12 restore without owner-mismatch check', LF, "    if owner not in (app, '~' + app):\n        return 'refused:owner-mismatch'\n", ''),
 ('M13 keep recovery demands a generation', LF, "        if op.get('choice') == 'keep' and choice == 'retry':", "        if False:"),
 ('M14 record not A/B (always sector 0)', LF, "        nxt = 0 if active is None else 1 - active[1]", "        nxt = 0"),
 ('M15 barrier does not pause', LF, "        if ctx.d.barrier:\n            yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': dict(op, phase='captured')},", "        if False:\n            yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': dict(op, phase='captured')},"),
 ('M16 restore verified generation not required (h_restore_own)', LF, "    src = next((x for x in g if n is None or x[0] == n), None)\n    if src is None:\n        return 'refused:no-verified-generation'\n    op = {'kind': 'restore'", "    src = next((x for x in g if n is None or x[0] == n), (1, '', b'\\xff' * 112))\n    op = {'kind': 'restore'"),
 ('M17 replace precheck: missing card not refused', LF, "    except SDAbsent:\n        return 'refused:no-sd'\n    if image != package_bytes(app):", "    except SDAbsent:\n        image = package_bytes(app)\n    if image != package_bytes(app):"),
 ('M18 enable trusts byte 0 reading 0xE9', LF, "    if enabled_ok(ctx.st.fl, e, app):\n        return True\n    if not (ctx.head(e)", "    if ctx.head(e) == 0xE9:\n        return True\n    if not (ctx.head(e)"),
 ('M19 enable programs the magic over any 0xFF header', LF, "    if not (ctx.head(e) == 0xFF and image_matches(ctx.st.fl, e, app)):", "    if ctx.head(e) != 0xFF:"),
 ('M20 a header reading 0xE9 is not disabled before its rewrite', LF, "        if ctx.head(e) == 0xE9:\n            yield from disable_image(ctx, e)                 # unknown: never left reading 0xE9\n", ''),
 ('M21 no image check after restoring sector 0', LF, "        if not image_matches(ctx.st.fl, e, app):\n            return False                                     # a full image rewrite is needed\n", ''),
 ('M21+M22 no image check after restoring sector 0 and no read-back', LF, "        if not image_matches(ctx.st.fl, e, app):\n            return False                                     # a full image rewrite is needed\n", '', "    if enabled_ok(ctx.st.fl, e, app):                        # read back\n        return True\n    yield from disable_image(ctx, e)\n    return False", "    return True"),
 ('M22 no read-back after the enable', LF, "    if enabled_ok(ctx.st.fl, e, app):                        # read back\n        return True\n    yield from disable_image(ctx, e)\n    return False", "    return True"),
 ('S1 stock install sets boot after the restore (model fidelity)', LF, "    yield from set_ota_boot(ctx, app_e[2])                   # \"Setting boot\" (:729-733), before restore\n    if restore:\n        for d in restorable:\n            ok = yield from stock_restore_direct(ctx, d['label'], d['filepath'], data_e)\n            if not ok:\n                pass                                         # log_w only (:752)\n",
  "    if restore:\n        for d in restorable:\n            ok = yield from stock_restore_direct(ctx, d['label'], d['filepath'], data_e)\n    yield from set_ota_boot(ctx, app_e[2])\n"),
 ('S2 stock delete aborts on a failed backup (model fidelity)', LF, "                r = yield from stock_backup_partition(ctx, num, ent['appName'], part['label'], part['type'])\n                # \"Backup failed\" is only displayed; the delete goes ahead (#18).\n                del r\n", "                r = yield from stock_backup_partition(ctx, num, ent['appName'], part['label'], part['type'])\n                if r is None:\n                    return 'backup-failed'\n"),
 ('S3 boot: power-on does not prefer Launcher', LF, "    elif reset == 'PO':\n        to_launcher = True", "    elif reset == 'PO':\n        to_launcher = False"),
 ('S4 boot: no otadata write from the initial state', LF, "            if initial_state:\n                st.fl.apply(('erase', OTA[0] // SECTOR))", "            if False:\n                st.fl.apply(('erase', OTA[0] // SECTOR))"),
 ('S5 boot: no fallback to other slots', LF, "    for i in list(range(start, -1, -1)) + list(range(start + 1, count)):", "    for i in [start]:"),
 ('S6 compaction: no OTA renumbering', LF, "    rest = [(lbl, t, next(ota) if t == 0 and 0x10 <= s < 0x20 else s, o, z) for lbl, t, s, o, z in rest]", "    rest = list(rest)"),
 ('S7 moves erase their source too', LF, "            yield write_op(f'move-{tgt[0]}-{i}', ctx.st.fl, maddr(tgt[3]) + i * SECTOR, data)", "            yield write_op(f'move-{tgt[0]}-{i}', ctx.st.fl, maddr(tgt[3]) + i * SECTOR, data)\n            yield erase_op(f'unmove-{i}', maddr(src[3]) + i * SECTOR, model=True)"),
 ('S8 countdown ignores bootToApp (model fidelity)', LF, "    if not design.boot_to_app or not listed_apps(st):", "    if not listed_apps(st):"),
 ('S9 autoBackup ignored by delete (model fidelity)', LF, "    if ctx.d.auto_backup and num and ent and ent['data']:", "    if num and ent and ent['data']:"),
 ('R1 replay: overlap never reported', RP, "'overlaps_source': n + z > o})", "'overlaps_source': False})"),
 ('R2 replay: normalize_ota ignored', RP, "        if normalize_ota:\n", "        if False:\n"),
 ('R3 replay: spiffs-linked data erased on delete', RP, "        if linked_data and linked_data != 'spiffs':", "        if linked_data:"),
]
only = sys.argv[3:]
ver = subprocess.run([PY, '-c', 'import platform; print(platform.python_version())'], capture_output=True, text=True).stdout.strip()
print(f'# Lifecycle mutation checks, {datetime.date.today().isoformat()}; tests run with CPython {ver}')
for rel in (LF, RP):
    print(f'# {rel} SHA-256 {hashlib.sha256((WT / rel).read_bytes()).hexdigest()}')
print('# A mutant is KILLED when at least one of the lifecycle tests fails; equivalent survivors: see lifecycle/README.md')
for name, rel, old, new, *more in M:
    if only and not any(name.startswith(o) for o in only):
        continue
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for d in ('research/guest-environments', 'research/firmware-catalog', 'tools/cardlab/src'):
            shutil.copytree(WT / d, root / d, ignore=shutil.ignore_patterns('__pycache__', 'supplemental', 'models'))
        f = root / rel
        s = f.read_text()
        n = s.count(old)
        if n != 1:
            print(f'{name}: PATTERN MATCHED {n} TIMES'); continue
        s = s.replace(old, new)
        if more:
            if s.count(more[0]) != 1:
                print(f'{name}: SECOND PATTERN MATCHED {s.count(more[0])} TIMES'); continue
            s = s.replace(more[0], more[1])
        f.write_text(s)
        r = subprocess.run([PY, '-I', '-B', '-m', 'unittest', 'discover', '-s', str(root / 'research/guest-environments/tests'),
                            '-p', 'test_lifecycle_*.py'], capture_output=True, text=True, cwd=root, timeout=900)
        fails = [l.split(' (')[0].replace('FAIL: ', '').replace('ERROR: ', '') for l in r.stderr.splitlines() if l.startswith(('FAIL:', 'ERROR:'))]
        verdict = 'KILLED' if r.returncode else 'SURVIVED'
        print(f'{name}: {verdict} ({len(fails)} failing: {", ".join(fails[:4])}{"..." if len(fails) > 4 else ""})', flush=True)
