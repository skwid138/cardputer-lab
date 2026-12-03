#!/usr/bin/env python3
"""A.4 correlated-failure experiments (2026-12-02).  RESEARCH ONLY, synthetic data only.

Drives the VARIANT copy of PR #36's byte harness (variant/harness, copied from
origin/research/9-byte-level-flash-harness @ 2d4d846 and extended with the Policy
options erase_first, refuse_torn, witness, intent='sd').  The baseline copy under
baseline/ is untouched.

    python3 -I a4.py witnesses            # minimized finding-8 witnesses x mitigations
    python3 -I a4.py exhaustive [depth]   # bitline-units config, every mitigation
    python3 -I a4.py storm SEED RUNS [variant ...]
    python3 -I a4.py classify SEED RUNS   # record + classify + minimize storm failures
    python3 -I a4.py f1                   # erase opportunities per switch, F1 vs not
    python3 -I a4.py f1search [depth]     # BITLINE searches with/without F1
    python3 -I a4.py sweep [depth]        # physical block size x layout x mitigation

Every result is about the protocol as modelled [model]; none is hardware evidence.
"""
from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'variant' / 'harness'))

import system as sy  # noqa: E402
from nor import LEVELS  # noqa: E402

K = 1024
LO, HI = 1, LEVELS
P = sy.Policy

# PR #36 searches.py, suite bitline-units (3-slot candidate rules, slots spread).
UNITS = dict(slots=3, rec_chunk=64, blank='scrub-all', disable='always', skip='never', kill_hash=True,
             sd_barrier=True, g3c_absent=True, g5_recapture=True, gen_rot=1, faults='an500',
             phys_block=256 * K, rec_base=0x700000, rec_stride=256 * K)
# PR #36 searches.py CANDIDATE + the seed-9 AN500 storm overrides.
CANDIDATE = dict(slots=8, reserve=1, pick='next', rec_chunk=64, blank='scrub-all', disable='always', skip='never',
                 kill_hash=True, sd_barrier=True, g3c_absent=True, g5_recapture=True, faults='byte', gen_rot=1,
                 sd_revert=1)
STORM9 = dict(faults='an500', phys_block=256 * K, rec_base=0x580000, rec_stride=256 * K)

MITIGATIONS = {
    'none': {},
    'g3c_late': dict(g3c_late=True),
    'erase_first': dict(erase_first=True),
    'intent_sd': dict(intent='sd'),
    'intent_sd+g3c_late': dict(intent='sd', g3c_late=True),
    'refuse_torn': dict(refuse_torn=True),
    'witness': dict(witness=True),
    'g3c_late+refuse_torn': dict(g3c_late=True, refuse_torn=True),
    'erase_first+refuse_torn': dict(erase_first=True, refuse_torn=True),
}


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def res(**regions):
    out = {}
    for name, how in regions.items():
        if name.startswith('body'):
            idx = (sy.BODY + int(name[4:]) * sy.SECTOR) // sy.SECTOR
        elif name.startswith('rec@'):
            idx = int(name[4:], 16) // sy.SECTOR
        else:
            idx = {'s0': sy.S0, 'nvs': sy.NVS, 'data': sy.DATA}[name] // sy.SECTOR
        out[idx] = {'lo': LO, 'hi': HI}.get(how, how)
    return out


def crash(st, pol, r, intent, op_name, variant):
    trace, _s, status = sy.run_session(st.copy(), pol, r, intent)
    for sb, op in trace:
        if op.name == op_name:
            for vname, s2 in sy.crash_variants(pol, sb, op):
                if vname == variant:
                    s2.sd.present = True
                    return s2
    return None   # the op does not exist under this policy (the mitigation changed the trace)


def finish(s, pol, r, intent):
    """Run the final session and, if it switched, one normal guest use; return a verdict."""
    _tr, s2, status = sy.run_session(s, pol, r, intent)
    v = sy.check_inv3(s2)
    if v:
        return f'{status} -> {v}'
    if sy.stable_for(s2, pol, intent, r):
        s3, v = sy.guest_run(s2, pol, r, intent)
        v = v or sy.check_inv3(s3)
        return f'{status} -> {v or "ok (guest ran, INV3 holds)"}'
    return f'{status} -> no violation (owner stop or wait)' if status.startswith(('recovery', 'wait', 'refused')) \
        else f'{status} -> no violation'


# ------------------------------------------------------------------ minimized witnesses

def w1(pol):
    """Finding 8, depth 1 (+ one unreadable generation): G3c fooled.  Replays
    results/byte-harness.txt suite bitline-units, first line."""
    s = sy.initial_state(pol)
    _t, s, st = sy.run_session(s, pol, {}, 'B')
    assert st == 'switched', st
    s, _v = sy.guest_run(s, pol, {}, 'B')
    _t, s, st = sy.run_session(s, pol, {}, 'A')
    assert st == 'pause:sd-durability-barrier', st
    # Fault 1: the first erase of an image body during staging is cut in AN500's
    # erase/recovery phase (over-erase); the name differs when the mitigation re-orders.
    for op, var in (('body1:=A', 'torn-prim0:overerase'), ('erase-body1', 'torn-prim0:overerase'),
                    ('erase-image-first', 'torn-prim2:overerase')):
        s2 = crash(s, pol, {}, 'A', op, var)
        if s2 is not None:
            break
    s2, lost = sy.rot(s2, ('g', 2))          # B's captured generation becomes unreadable
    assert lost == [], lost                 # B's writes are still live in data/nvs
    return s2, res(nvs='leak', s0='lo', body0='lo', body1='lo')


def w2(pol):
    """Finding 8, depth 2 (+ one unreadable generation): G5' fooled, rollback overwrites
    the target's only copy.  Replays bitline-units second line (with g3c_late)."""
    s = sy.initial_state(pol)
    _t, s, st = sy.run_session(s, pol, {}, 'B')
    assert st == 'switched', st
    s, _v = sy.guest_run(s, pol, {}, 'B')
    _t, s, st = sy.run_session(s, pol, {}, 'A')
    assert st == 'pause:sd-durability-barrier', st
    # Fault 1: the ACTIVE(A) record program is torn (second 64-byte transaction, weak2).
    trace, _e, _st = sy.run_session(s.copy(), pol, {}, 'A')
    names = [op.name for _sb, op in trace]
    rec_op = next(n for n in names if n.startswith('prog-lra') and ':ACTIVEA' in n)
    s = crash(s, pol, {}, 'A', rec_op, 'torn-prim1:weak2')
    rec_idx = sy.rec_sector(pol, int(rec_op[len('prog-lra'):].split(':')[0]))
    r1 = {rec_idx: HI}                     # the torn ACTIVE record reads blank-ish on this boot
    # Fault 2: during the resumed STAGING session, an image-body erase over-erases;
    # A's committed generation (A0) is also unreadable.
    for op, var in (('body1:=A', 'torn-prim0:overerase'), ('erase-body1', 'torn-prim0:overerase'),
                    ('erase-image-first', 'torn-prim2:overerase')):
        s2 = crash(s, pol, r1, 'A', op, var)
        if s2 is not None:
            break
    if s2 is None:
        return None, None
    s2, lost = sy.rot(s2, ('g', 'A0'))
    assert lost == [], lost
    r2 = {sy.NVS // sy.SECTOR: 'leak', sy.S0 // sy.SECTOR: 'leak', (sy.BODY // sy.SECTOR): 'leak',
          (sy.BODY + sy.SECTOR) // sy.SECTOR: HI, rec_idx: HI}
    return s2, r2


def suite_witnesses():
    print('== minimized finding-8 witnesses under each mitigation (bitline-units base config)')
    for name, extra in MITIGATIONS.items():
        pol = P(**{**UNITS, **extra})
        out = []
        for wname, w in (('W1(G3c,1 fault)', w1), ('W2(G5\',2 faults)', w2)):
            try:
                s, r = w(pol)
                if s is None:
                    out.append(f'{wname}: schedule not reachable')
                    continue
                # Use only resolutions that are legal in this state (a mitigation may have
                # cleared the leak, making a 'leak' read impossible).
                legal = {}
                for idx, how in r.items():
                    opts = {x for rr in sy.resolutions(s, pol) for k, x in rr.items() if k == idx}
                    legal[idx] = how if how in opts else 1
                cleared = [sy.region(i) for i, h in r.items() if h == 'leak' and legal[i] != 'leak']
                verdict = finish(s, pol, legal, 'A')
                out.append(f'{wname}: {verdict}' + (f' [leak impossible on {",".join(cleared)}]' if cleared else ''))
            except AssertionError as e:
                out.append(f'{wname}: precondition differs ({e})')
        print(f'{name:26s} ' + ' | '.join(out))


# ------------------------------------------------------------------ exhaustive

def explore_all(pol, depth):
    t = time.time()
    out, _obs, first, n = sy.explore(pol, depth=depth, stop_first=False)
    dt = time.time() - t
    bad = {k: v for k, v in out.items() if not str(k).startswith(('STUCK', 'safe-stop', 'converged', 'owner'))}
    stops = sum(v for k, v in out.items() if str(k).startswith('STUCK'))
    return out, bad, stops, first, n, dt


def suite_exhaustive(depth=2, base=UNITS, names=None, show=True):
    print(f'== exhaustive (all outcomes), bitline-units config, depth={depth}')
    for name, extra in MITIGATIONS.items():
        if names and name not in names:
            continue
        pol = P(**{**base, **extra})
        out, bad, stops, first, n, dt = explore_all(pol, depth)
        log(f'  {name} depth={depth}: {dt:.1f}s nodes={n}')
        conv = out.get('converged', 0)
        print(f'{name:26s} nodes={n:7d} {dt:6.1f}s safety={sy.fmt(bad) or "clean"} | owner-stops(STUCK)={stops} '
              f'converged={conv}')
        if show and bad:
            k = sorted(bad)[0]
            print(f'   first {k}:')
            for line in first[k]:
                print('      ', line)
        stuck = {k: v for k, v in out.items() if str(k).startswith('STUCK')}
        if stuck:
            print(f'   stops: {sy.fmt(stuck)}')


# ------------------------------------------------------------------ storms

def storm(seed, runs, extra, label):
    pol = P(**{**CANDIDATE, **STORM9, **extra})
    t = time.time()
    bad, ex = sy.random_runs(pol, runs, 8, seed=seed)
    dt = time.time() - t
    inv = sum(v for k, v in bad.items() if str(k).startswith(('INV', 'error')))
    stops = sum(v for k, v in bad.items() if str(k).startswith('stop:'))
    print(f'{label:26s} seed={seed} runs={runs} {dt:6.0f}s violations={inv} stops={stops} ok={bad.get("ok", 0)} '
          f'owner-confirmed={bad.get("owner-confirmed", 0)} | {sy.fmt(bad)}', flush=True)
    for v, (run_no, tr) in sorted(ex.items()):
        if str(v).startswith(('INV', 'error')):
            print(f'   example {v} (run {run_no}):')
            for line in tr:
                print('      ', line)


def suite_storm(seed, runs, names):
    print(f'== seeded storm: candidate (8+1 rotating, byte->an500 faults, BITLINE 256K, slots 256K apart '
          f'from 0x580000), seed {seed}')
    for name in names:
        storm(seed, runs, MITIGATIONS[name], name)


# ------------------------------------------------------------------ recorded storm + classification

def random_runs_rec(pol, n_runs, max_faults, seed=1, n_intents=4, only=None):
    """sy.random_runs with identical RNG consumption, recording a replayable schedule
    for every run that ends in a violation."""
    import random
    rng = random.Random(seed)
    bad, recs = Counter(), {}
    for run in range(n_runs):
        s = sy.initial_state(pol)
        intents = [rng.choice(sy.ENVS) for _ in range(n_intents)]
        ii, faults, tr, mode, owner, sched = 0, 0, [], 'L', False, []
        verdict = None
        for _step in range(200):
            v = sy.check_inv3(s)
            if v:
                verdict = v
                break
            reset = 'L' if mode == 'L' else rng.choice('LO')
            r = sy.random_resolution(s, pol, rng)
            tgt = sy.keyboot(s, pol, reset, r)
            if tgt != 'L':
                s2, v = sy.guest_run(s, pol, r, tgt[1])
                tr.append(f'{reset} {sy.fmt_res(r)} -> guest {tgt[1]}' + ('' if v else ' wrote'))
                sched.append(('guest', reset, dict(r)))
                if v:
                    verdict = v
                    break
                s, mode = s2, 'L'
                continue
            sd_out = pol.sd_faults and faults < max_faults and rng.random() < 0.05
            s_in = s
            if sd_out:
                s_in = s.copy()
                s_in.sd.present = False
            trace, s_end, status = sy.run_session(s_in, pol, r, intents[ii], owner=owner)
            was_owner = owner
            if owner:
                bad['owner-confirmed'] += 1
                owner = False
            if faults < max_faults and trace and rng.random() < 0.7:
                i = rng.randrange(len(trace))
                sb, op = trace[i]
                vname, s2 = rng.choice(list(sy.crash_variants(pol, sb, op)))
                rot_g = rev = None
                tag = ''
                if pol.gen_rot and rng.random() < 0.1:
                    ch = sy.rot_choices(s2, pol)
                    if ch:
                        rot_g = rng.choice(ch)
                        s2, _lost = sy.rot(s2, rot_g)
                        tag = ' +rot'
                if pol.sd_revert and s2.srv < pol.sd_revert and s2.sd.pending and rng.random() < 0.2:
                    rev = rng.choice(('last', 'all'))
                    s2 = sy.revert(s2, rev)
                    tag += ' +sd-revert'
                s2.sd.present = True
                sched.append(('crash', reset, dict(r), intents[ii], was_owner, sd_out, op.name, i, vname, rot_g, rev))
                s, faults, mode = s2, faults + 1, 'O'
                tr.append(f'{reset} {sy.fmt_res(r)} Launcher ops[{i}] {op.name} {vname}{tag}'
                          + (' [SD absent]' if sd_out else ''))
                continue
            sched.append(('session', reset, dict(r), intents[ii], was_owner, sd_out))
            s = s_end.copy()
            s.sd.present = True
            tr.append(f'{reset} {sy.fmt_res(r)} Launcher => {status}' + (' [SD absent]' if sd_out else ''))
            if status.startswith('error'):
                verdict = status
                break
            if sy.stable_for(s, pol, intents[ii], r):
                s, v = sy.guest_run(s, pol, r, intents[ii])
                sched.append(('use', intents[ii], dict(r)))
                tr.append(f'   {intents[ii]} used')
                if v:
                    verdict = v
                    break
                ii += 1
                mode = 'L'
                if ii == len(intents):
                    bad['ok'] += 1
                    break
            elif status.startswith(('refused', 'recovery')):
                bad['stop:' + status] += 1
                break
            else:
                mode = 'L'
                if status.startswith('wait:') and pol.reserve:
                    owner = True
        else:
            bad['did-not-converge'] += 1
        if verdict:
            bad[verdict] += 1
            recs[run] = (verdict, tr, sched, faults)
    return bad, recs


class ReplayMismatch(AssertionError):
    """A recorded crash step does not name the op at its recorded trace index."""


def replay(pol, sched, retarget=False):
    """Deterministically re-execute a recorded schedule; return the first violation or None.

    A crash step cuts op `trace[i]`, the index recorded by random_runs_rec(), and raises
    ReplayMismatch if that op does not have the recorded name (the replay diverged from
    the recording).  minimize() deletes steps, which changes later sessions' traces, so
    a minimized schedule keeps the original run's indices but they no longer identify
    its ops.  With retarget=True a crash step instead cuts the first op with the
    recorded name, as every replay did before 2026-12-03; minimize() and the tracked
    minimized witnesses (results/witnesses-storm-*.json) use it.
    """
    s = sy.initial_state(pol)
    for step in sched:
        v = sy.check_inv3(s)
        if v:
            return v
        kind = step[0]
        if kind == 'guest':
            _k, reset, r = step
            tgt = sy.keyboot(s, pol, reset, r)
            if tgt == 'L':
                return None
            s2, v = sy.guest_run(s, pol, r, tgt[1])
            if v:
                return v
            s = s2
        elif kind == 'use':
            _k, env, r = step
            if not sy.stable_for(s, pol, env, r):
                continue
            s, v = sy.guest_run(s, pol, r, env)
            if v:
                return v
        else:
            reset, r, intent, owner, sd_out = step[1:6]
            if sy.keyboot(s, pol, reset, r) != 'L':
                return None
            s_in = s.copy()
            if sd_out:
                s_in.sd.present = False
            trace, s_end, status = sy.run_session(s_in, pol, r, intent, owner=owner)
            if kind == 'crash':
                opname, i, vname, rot_g, rev = step[6:]
                if retarget:
                    cands = [(sb, op) for sb, op in trace if op.name == opname]
                else:
                    if i >= len(trace) or trace[i][1].name != opname:
                        got = trace[i][1].name if i < len(trace) else f'nothing ({len(trace)} ops)'
                        raise ReplayMismatch(f'crash step expects {opname!r} at ops[{i}], replay has {got}')
                    cands = [trace[i]]
                hit = None
                for sb, op in cands:
                    for vn, s2 in sy.crash_variants(pol, sb, op):
                        if vn == vname:
                            hit = s2
                            break
                    if hit is not None:
                        break
                if hit is None:
                    return None
                s2 = hit
                if rot_g is not None:
                    if rot_g not in sy.rot_choices(s2, pol):
                        return None
                    s2, _l = sy.rot(s2, rot_g)
                if rev is not None:
                    if not s2.sd.pending:
                        return None
                    s2 = sy.revert(s2, rev)
                s2.sd.present = True
                s = s2
            else:
                if status.startswith('error'):
                    return status
                s = s_end.copy()
                s.sd.present = True
    return sy.check_inv3(s)


def minimize(pol, sched, verdict):
    """Greedy one-step deletion, then dropping a crash step's generation rot or SD
    revert, then dropping marginal reads, keeping the same violation.  A smaller
    schedule, not necessarily a minimum one.  It never turns a crash step into a plain
    (uninterrupted) session, so the fault counts it reports are upper bounds.  Replays
    use retarget=True (see replay())."""
    cur = list(sched)
    changed = True
    while changed:
        changed = False
        for j in range(len(cur) - 1, -1, -1):
            cand = cur[:j] + cur[j + 1:]
            if replay(pol, cand, retarget=True) == verdict:
                cur, changed = cand, True
        for j, st in enumerate(cur):
            if st[0] == 'crash' and (st[9] is not None or st[10] is not None):
                for keep_rot, keep_rev in ((False, True), (True, False)):
                    cand = cur[:j] + [st[:9] + (st[9] if keep_rot else None, st[10] if keep_rev else None)] + cur[j + 1:]
                    if cand[j] != st and replay(pol, cand, retarget=True) == verdict:
                        cur, changed = cand, True
                        st = cur[j]
        # Replace BITLINE 'leak' reads (and other marginal reads) by the default read.
        for j, st in enumerate(cur):
            r = st[2] if st[0] in ('guest', 'use', 'session', 'crash') else None
            if not r:
                continue
            for idx in list(r):
                r2 = {k: v for k, v in r.items() if k != idx}
                cand = cur[:j] + [st[:2] + (r2,) + st[3:]] + cur[j + 1:]
                if replay(pol, cand, retarget=True) == verdict:
                    cur, changed = cand, True
                    st, r = cur[j], r2
    return cur


def fmt_step(st):
    k = st[0]
    if k == 'guest':
        return f'reset={st[1]} res={sy.fmt_res(st[2])} -> guest'
    if k == 'use':
        return f'{st[1]} used, res={sy.fmt_res(st[2])}'
    reset, r, intent, owner, sd_out = st[1:6]
    head = f'reset={reset} res={sy.fmt_res(r)} intent={intent}' + (' owner' if owner else '') + (' [SD absent]' if sd_out else '')
    if k == 'session':
        return head + ' -> session completes'
    return head + f' -> cut {st[6]} {st[8]}' + (f' +rot {st[9]}' if st[9] is not None else '') + \
        (f' +sd-revert-{st[10]}' if st[10] is not None else '')


def mechanism(pol, sched):
    """Which fault classes the (minimized) schedule needs."""
    leak = any('leak' in [v for v in st[2].values()] for st in sched if st[0] in ('guest', 'use', 'session', 'crash'))
    over = sum(1 for st in sched if st[0] == 'crash' and st[8].endswith('overerase'))
    rots = sum(1 for st in sched if st[0] == 'crash' and st[9] is not None)
    revs = sum(1 for st in sched if st[0] == 'crash' and st[10] is not None)
    sd_abs = sum(1 for st in sched if st[0] in ('crash', 'session') and st[5])
    faults = sum(1 for st in sched if st[0] == 'crash')
    return dict(faults=faults, leak_read=leak, overerase=over, rot=rots, sd_revert=revs, sd_absent=sd_abs)


def suite_classify(seed, runs, extra_name='none', out_dir=None):
    pol = P(**{**CANDIDATE, **STORM9, **MITIGATIONS[extra_name]})
    t = time.time()
    bad, recs = random_runs_rec(pol, runs, 8, seed=seed)
    print(f'== recorded storm seed={seed} runs={runs} mitigation={extra_name}: {time.time() - t:.0f}s')
    print(f'   {sy.fmt(bad)}')
    ref, _ex = None, None
    classes = Counter()
    import json
    dump = []
    for run, (verdict, tr, sched, faults) in sorted(recs.items()):
        try:
            ok = replay(pol, sched) == verdict
        except ReplayMismatch:
            ok = False
        m = minimize(pol, sched, verdict) if ok else sched
        mech = mechanism(pol, m)
        key = (verdict, mech['leak_read'], mech['overerase'] > 0, mech['rot'], mech['sd_revert'], mech['sd_absent'])
        classes[key] += 1
        print(f'run {run}: {verdict} replay={"ok" if ok else "MISMATCH"} faults {faults}->{mech["faults"]} '
              f'steps {len(sched)}->{len(m)} {mech}')
        for st in m:
            print('      ', fmt_step(st))
        dump.append(dict(seed=seed, run=run, verdict=verdict, replay_ok=ok, mechanism=mech,
                         minimized=[repr(x) for x in m], full=[repr(x) for x in sched]))
    print('   classes (verdict, leak-read, overerase, rot, sd-revert, sd-absent): count')
    for k, v in sorted(classes.items(), key=str):
        print(f'   {k}: {v}')
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        with open(Path(out_dir) / f'storm-seed{seed}-{extra_name}.json', 'w') as f:
            json.dump(dump, f, indent=1)
        # Curated deterministic witnesses: the shortest minimized schedule per class.
        best = {}
        for d in dump:
            if not d['replay_ok']:
                continue
            m = d['mechanism']
            key = (d['verdict'], m['leak_read'], m['overerase'] > 0, m['rot'], m['sd_revert'], m['sd_absent'])
            if key not in best or len(d['minimized']) < len(best[key]['minimized']):
                best[key] = dict(seed=seed, run=d['run'], verdict=d['verdict'], extra=MITIGATIONS[extra_name],
                                 mitigation=extra_name, mechanism=m, minimized=d['minimized'])
        with open(Path(out_dir) / f'witnesses-storm-seed{seed}-{extra_name}.json', 'w') as f:
            json.dump(sorted(best.values(), key=lambda x: x['run']), f, indent=1)


# ------------------------------------------------------------------ F1 exposure

def erase_census(pol, switches=('B', 'A', 'B', 'A', 'B', 'A')):
    """Erase primitives per uninterrupted switch, by region kind."""
    s = sy.initial_state(pol)
    rows = []
    for tgt in switches:
        trace, s_end, status = sy.run_session(s, pol, {}, tgt)
        c = Counter()
        for _sb, op in trace:
            for p in op.prims:
                if p[0] == 'erase':
                    kind = 'rec' if sy.is_rec_sector(pol, p[1]) else sy.region(p[1])
                    c[kind if kind == 'rec' else ('image' if kind == 's0' or kind.startswith('body') else kind)] += 1
        if status.startswith('pause'):
            trace2, s_end, status = sy.run_session(s_end, pol, {}, tgt)
            for _sb, op in trace2:
                for p in op.prims:
                    if p[0] == 'erase':
                        kind = 'rec' if sy.is_rec_sector(pol, p[1]) else sy.region(p[1])
                        c[kind if kind == 'rec' else ('image' if kind == 's0' or kind.startswith('body') else kind)] += 1
        assert status == 'switched', status
        s, _v = sy.guest_run(s_end, pol, {}, tgt)
        rows.append(c)
    return rows


def suite_f1():
    print('== erase opportunities per uninterrupted switch (each erase is one AN500 interruption point)')
    for slots, reserve, pick in ((3, 0, 'first'), (4, 0, 'next'), (8, 1, 'next')):
        for blank in ('ff', 'scrub-all'):
            base = dict(slots=slots, reserve=reserve, pick=pick, blank=blank, faults='an500')
            for extra_name, extra in (('plain', {}), ('candidate-units', dict(skip='never', disable='always',
                                                                               sd_barrier=True, kill_hash=True))):
                rows = erase_census(P(**base, **extra))
                tot = Counter()
                for r in rows:
                    tot.update(r)
                n = len(rows)
                per = {k: round(v / n, 2) for k, v in sorted(tot.items())}
                print(f'S={slots}+{reserve} pick={pick} blank={blank:9s} {extra_name:15s} '
                      f'per switch: {per} total={round(sum(tot.values()) / n, 2)}')


def suite_f1search(depth=2):
    print(f'== BITLINE searches with and without F1 (all outcomes, depth={depth}, an500 faults, 3 slots)')
    for blank in ('ff', 'scrub-all'):
        for lay, kw in (('contiguous (one block)', dict()),
                        ('256K apart', dict(rec_base=0x700000, rec_stride=256 * K))):
            pol = P(slots=3, faults='an500', phys_block=256 * K, blank=blank, rec_chunk=64, **kw)
            out, bad, stops, first, n, dt = explore_all(pol, depth)
            log(f'  f1search {blank} {lay}: {dt:.1f}s')
            print(f'blank={blank:9s} {lay:22s} nodes={n:6d} {dt:5.1f}s safety={sy.fmt(bad) or "clean"} | '
                  f'STUCK={stops} converged={out.get("converged", 0)}')
    print(f'-- finding-8 rules (bitline-units config, one unreadable generation), depth={depth}: F1 on/off with '
          f'record slots spread (0x700000+256K) or contiguous INSIDE the live units\' 256K block (0x030000)')
    for blank in ('ff', 'scrub-all'):
        for lay, kw in (('spread 256K', dict()), ('in nvs block', dict(rec_base=0x030000, rec_stride=4 * K))):
            for mname in ('none', 'erase_first'):
                pol = P(**{**UNITS, **MITIGATIONS[mname], 'blank': blank, **kw})
                out, bad, stops, first, n, dt = explore_all(pol, depth)
                log(f'  f1search units {blank} {lay} {mname}: {dt:.1f}s')
                print(f'blank={blank:9s} {lay:13s} {mname:12s} nodes={n:6d} {dt:5.1f}s '
                      f'violations={sum(bad.values())} ({sy.fmt(bad) or "clean"}) | STUCK={stops}')


# ------------------------------------------------------------------ block-size sweep

LAYOUTS = {
    # name: (NVS, S0, DATA, rec_base, rec_stride) -- S0/BODY/NVS/DATA are module globals
    'model (nvs 0x9000, slot 0x10000, recs 0x700000+256K)': (0x009000, 0x010000, 0x200000, 0x700000, 256 * K),
    'model, recs contiguous at 0x7F0000': (0x009000, 0x010000, 0x200000, 0x7F0000, 4 * K),
    'slot 1 MiB from nvs (slot 0x110000)': (0x009000, 0x110000, 0x200000, 0x700000, 256 * K),
    # The partition table read from the device (docs/research/m5launcher-rehearsal-attempt-1.md
    # @ main 1021cac): nvs 0x9000, spiffs 0x2E0000-0x34FFFF, ota_1 (bitpir) 0x350000, free
    # 0x730000-0x7FFFFF.  Mapping the guest slot to ota_1 and its data to spiffs is [I].
    'real table: slot 0x350000, data spiffs tail 0x340000, recs 0x730000+256K':
        (0x009000, 0x350000, 0x340000, 0x730000, 256 * K),
    'real table: slot 0x350000, data spiffs head 0x2E0000, recs 0x730000 contiguous':
        (0x009000, 0x350000, 0x2E0000, 0x730000, 4 * K),
}


def set_layout(nvs, s0, data):
    sy.NVS, sy.S0, sy.BODY, sy.DATA = nvs, s0, s0 + sy.SECTOR, data


def shares(pol, a, b):
    return pol.phys_block and (a // pol.phys_block) == (b // pol.phys_block)


def suite_sweep(depth=2, mits=('none', 'erase_first')):
    print(f'== physical block size x layout x mitigation (bitline-units rules, depth={depth}, all outcomes)')
    orig = (sy.NVS, sy.S0, sy.DATA)
    try:
        for lname, (nvs, s0, data, rb, rs) in LAYOUTS.items():
            set_layout(nvs, s0, data)
            for pb in (64 * K, 128 * K, 256 * K, 1024 * K):
                pol0 = P(**{**UNITS, 'phys_block': pb, 'rec_base': rb, 'rec_stride': rs})
                recs = [sy.rec_addr(pol0, i) for i in range(pol0.n)]
                share = []
                if shares(pol0, nvs, s0):
                    share.append('nvs~slot')
                if shares(pol0, data, s0) or shares(pol0, data, nvs):
                    share.append('data~slot/nvs')
                if any(shares(pol0, a, b) for a in recs for b in recs if a < b):
                    share.append('rec~rec')
                if any(shares(pol0, a, x) for a in recs for x in (nvs, s0, data)):
                    share.append('rec~units')
                cells = []
                for mname in mits:
                    pol = P(**{**UNITS, **MITIGATIONS[mname], 'phys_block': pb, 'rec_base': rb, 'rec_stride': rs})
                    t = time.time()
                    # Stop at the first safety violation (STUCK stops do not end the search).
                    out, _obs, first, n = sy.explore(pol, depth=depth, stop_first=True, stop_on_stuck=False)
                    dt = time.time() - t
                    bad = sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))
                    log(f'  sweep {lname} {pb // K}K {mname}: {dt:.1f}s')
                    leak = bad and any('leak' in line for line in first[bad[0]])
                    cells.append(f'{mname:12s}: ' + (f'{bad[0]} (first witness uses a leak read: {bool(leak)}; '
                                                       f'{len([l for l in first[bad[0]] if "torn-prim" in l or "cut-" in l or "crash-before" in l])} '
                                                       f'cut(s))' if bad else f'clean ({n} nodes)'))
                print(f'{lname} | block={pb // K}K | shares: {",".join(share) or "none"}')
                for c in cells:
                    print(f'      {c}')
    finally:
        set_layout(*orig)


def suite_sweep_full(depth=2, mits=('none', 'erase_first'), blocks=(1024,), layouts=None):
    """All outcomes (no early stop), counted by invariant family, for configurations where
    the stop-at-first sweep ended on an INV2m read anomaly before reaching any INV3."""
    print(f'== sweep, all outcomes by invariant family (depth={depth})')
    orig = (sy.NVS, sy.S0, sy.DATA)
    try:
        for lname, (nvs, s0, data, rb, rs) in LAYOUTS.items():
            if layouts and not any(x in lname for x in layouts):
                continue
            set_layout(nvs, s0, data)
            for pbk in blocks:
                for mname in mits:
                    pol = P(**{**UNITS, **MITIGATIONS[mname], 'phys_block': pbk * K, 'rec_base': rb, 'rec_stride': rs})
                    out, bad, stops, first, n, dt = explore_all(pol, depth)
                    log(f'  sweepfull {lname} {pbk}K {mname}: {dt:.1f}s')
                    fam = Counter()
                    for k, v in bad.items():
                        fam[k.split(':')[0]] += v
                    print(f'{lname} | block={pbk}K | {mname:12s} nodes={n} {dt:.0f}s | {sy.fmt(fam) or "clean"} | STUCK={stops}')
    finally:
        set_layout(*orig)


def main(argv):
    cmd = argv[0] if argv else 'witnesses'
    t0 = time.time()
    if cmd == 'witnesses':
        suite_witnesses()
    elif cmd == 'exhaustive':
        suite_exhaustive(int(argv[1]) if len(argv) > 1 else 2, names=argv[2:] or None)
    elif cmd == 'storm':
        suite_storm(int(argv[1]), int(argv[2]), argv[3:] or list(MITIGATIONS))
    elif cmd == 'classify':
        suite_classify(int(argv[1]), int(argv[2]), argv[3] if len(argv) > 3 else 'none',
                       out_dir=HERE / 'results')
    elif cmd == 'f1':
        suite_f1()
    elif cmd == 'f1search':
        suite_f1search(int(argv[1]) if len(argv) > 1 else 2)
    elif cmd == 'sweepfull':
        suite_sweep_full(int(argv[1]), blocks=tuple(int(x) for x in argv[2].split(',')),
                         layouts=argv[3:] or None)
    elif cmd == 'sweep':
        suite_sweep(int(argv[1]) if len(argv) > 1 else 2)
    else:
        print(__doc__)
        return 2
    log(f'total {time.time() - t0:.0f}s')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
