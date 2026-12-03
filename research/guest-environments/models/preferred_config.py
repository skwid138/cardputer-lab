#!/usr/bin/env python3
"""The owner's preferred G1c research configuration (manual; about fifteen minutes).  RESEARCH ONLY.

Owner decision, 2026-12-01: protocol G1c (firm by copy, never re-program a record);
eight independently erasable automatic record slots; one owner-confirmed reserve
slot; rotating allocation across the ordinary slots; sector packing kept as a
non-default alternative.  36 KiB at one 4 KiB erase sector per slot.  A research
baseline, not a production flash layout.

The slot study (slot_study.py) measured rotation and reserves separately, never
together, and reached owner checkpoints only with 2-3 automatic slots.  This
script checks the combination itself (Cfg(slots=8, reserve=1, pick='next')) and
answers four questions about the reserve from the model:

  * how owner-assisted recovery is initiated;
  * what an interrupted reserve write leaves behind;
  * how the reserve becomes available again after a successful recovery;
  * what happens when no usable reserve remains.

Premise R is dropped everywhere (reprogram_torn='invalid').  "Conservative" adds
torn record erases and one unreadable SD generation.  Deterministic: exhaustive
DFS, plus random runs with a fixed seed.  Timings go to stderr so stdout can be
diffed.

    python3 -I preferred_config.py > ../results/preferred-config.txt
"""

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import txn_model as tm  # noqa: E402
from slot_study import ENDURANCE, SECTOR_KIB, count_ops, livelock_row, recovery_cost  # noqa: E402
from txn_model import Cfg, explore, fmt, random_runs  # noqa: E402

G1C = dict(firm='copy', reprogram_torn='invalid')
CONSERVATIVE = dict(erase_torn=True, gen_rot=1)
PREFERRED = dict(slots=8, reserve=1, pick='next', **G1C)
ACTIVE_B = tm.Rec(4, 'ACTIVE', 'B', ('g', 'B0'), None, None, 3)
WORST = 'every torn record reads valid, the enable reads pending'


def enable_pending(cfg, lra):
    """B fully staged and committed (ACTIVE(B), solid), a torn enable left its magic marginal."""
    s = tm.initial_state(cfg)
    b0 = ('B', 0)
    return s._replace(magic=('U', 'E9', 'XE'), hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0,
                      lra=tuple(lra), ghost=(('A', (('A', 0),) * 2), ('B', (b0, b0))), sdseq=3)


def torn_fill(cfg, s, n, intent='B', res=None):
    """n sessions, each cut during its first record program, leaving a torn record that reads valid."""
    for _ in range(n):
        trace, _s, _status = tm.run_session(s, cfg, res or {'magic': False}, intent)
        before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra'))
        s = prog.torn[1](before)
    return s


def full_store(cfg):
    """S-1 torn copies that read valid: no ordinary slot is blank, so automatic G1c stops."""
    s = enable_pending(cfg, (ACTIVE_B,) + (None,) * (cfg.slots + cfg.reserve - 1))
    return torn_fill(cfg, s, cfg.slots - 1)


def worst_reads(s):
    return {k: k != 'magic' for k in next(tm.resolutions(s))}


def slots_held(s):
    return ''.join('.' if v is None else ('u' if v[0] == 'U' else 'R') for v in s.lra)


def next_boot(cfg, s, intent='B'):
    """Worst-case reads: an automatic session, then (if it stops) one owner-confirmed session."""
    res = worst_reads(s)
    tr, s1, st = tm.run_session(s, cfg, res, intent)
    if not st.startswith('wait:'):
        return f'automatic session continues ({st})'
    tr2, _s2, st2 = tm.run_session(s1, cfg, res, intent, owner=True)
    if st2.startswith('wait:'):
        return f'automatic stop; owner session also stops, writing nothing ({len(tr2)} ops): unresolved'
    return f'automatic stop; the owner may confirm again ({st2})'


def every_read(cfg, s, intent='B'):
    out = Counter()
    for res in tm.resolutions(s, cfg):
        _tr, s1, st = tm.run_session(s, cfg, res, intent)
        if st.startswith('wait:'):
            st = 'wait -> owner ' + tm.run_session(s1, cfg, res, intent, owner=True)[2]
        out[st] += 1
    return out


def timed(label, fn):
    t = time.time()
    r = fn()
    print(f'{label}: {time.time() - t:.0f}s', file=sys.stderr)
    return r


def safety(label, cfg, depth, **kw):
    out, _obs, first, nodes = timed(label, lambda: explore(cfg, depth=depth, stop_first=False,
                                                           max_nodes=8_000_000, **kw))
    unsafe = {k: v for k, v in out.items() if str(k).startswith(('INV', 'error'))}
    stops = {k: v for k, v in out.items() if str(k).startswith(('STUCK', 'owner'))}
    print(f'{label} | {cfg} depth={depth}: nodes={nodes}', flush=True)
    print(f'   safety violations: {fmt(unsafe) or "none"}')
    print(f'   unresolved stops (STUCK) and owner checkpoints: {fmt(stops) or "none"}')


def first_unresolved(cfg, max_depth, **kw):
    for d in range(0, max_depth + 1):
        _out, _obs, first, nodes = explore(cfg, depth=d, stop_first=True, max_nodes=8_000_000, **kw)
        if first:
            return f'{d} faults ({", ".join(sorted(first))}; nodes={nodes})'
    return f'none up to {max_depth} faults (nodes={nodes})'


def wear(cfg, switches=48):
    """Uninterrupted switches A->B->A..., the guest writing after each; erases per sector and other flash ops."""
    s = tm.initial_state(cfg)
    erases, other = Counter(), Counter()
    for n in range(switches):
        intent = 'B' if n % 2 == 0 else 'A'
        trace, s, status = tm.run_session(s, cfg, {}, intent)
        assert status == 'switched' and tm.stable_for(s, cfg, intent), status
        e, _p, _o = count_ops(cfg, trace)
        erases.update(e)
        for _s, op in trace:
            if not op.name.startswith(('erase-lra', 'gc-lra', 'scrub-lra', 'prog-lra')):
                other[op.name.split(':=')[0]] += 1
        s, v = tm.guest_run(s, cfg, {}, intent, Counter())
        assert v is None, v
    return erases, other


def main():
    cfg = Cfg('P', **PREFERRED)
    total = (cfg.slots + cfg.reserve) * SECTOR_KIB
    print(f'== 0. preferred research configuration: {cfg}')
    print(f'   {cfg.slots} automatic slots + {cfg.reserve} reserve, one {SECTOR_KIB} KiB sector each = {total} KiB')

    print('== 1. modelled erase frequency (48 uninterrupted switches; not measured endurance)')
    for label, c in (('8, first blank (slot study as researched)', Cfg('P', slots=8, **G1C)),
                     ('8, rotation', Cfg('P', slots=8, pick='next', **G1C)),
                     ('8 + 1 reserve, first blank', Cfg('P', slots=8, reserve=1, **G1C)),
                     ('8 + 1 reserve, rotation (preferred)', cfg)):
        erases, _other = wear(c)
        per = {k: erases.get(k, 0) / 48 for k in range(c.slots + c.reserve)}
        hottest = max(per.values())
        print(f'{label}: erases/switch per sector {" ".join(f"{k}:{v:.2f}" for k, v in per.items())}; '
              f'hottest {hottest:.2f} (~{int(ENDURANCE / hottest):,} switches to {ENDURANCE:,} cycles)')
    _erases, other = wear(cfg)
    print('   other flash writes per switch in the model (outside the record store): '
          + ', '.join(f'{k}={v / 48:.2f}' for k, v in sorted(other.items())))
    rc, rstops = recovery_cost(Cfg('P', **CONSERVATIVE, **PREFERRED))
    print(f'   recovery after one interruption (conservative), worst case: sessions={rc["sessions"]}, '
          f'record erases={rc["record-erases"]}, record programs={rc["record-programs"]}, '
          f'flash ops={rc["flash-ops"]}; stops: {fmt(rstops) or "none"}')
    s = torn_fill(cfg, enable_pending(cfg, (ACTIVE_B,) + (None,) * 8), cfg.slots - 2)
    trace, s_end, st = tm.run_session(s, cfg, worst_reads(s), 'B')
    e, p, _o = count_ops(cfg, trace)
    print(f'   worst cleanup before a stop (after S-2 torn copies, one uninterrupted session): {st}, '
          f'record erases={sum(e.values())} (reserve {e.get(8, 0)}), record programs={p}')

    print('== 2. exhaustive safety from the initial state (no owner checkpoint is reachable below 7 faults)')
    safety('preferred', cfg, 6)
    safety('preferred, conservative', Cfg('P', **CONSERVATIVE, **PREFERRED), 5)

    print('== 3. random fault storms: 100k runs, <=12 faults, 4 intents, seed=7, conservative')
    c = Cfg('P', **CONSERVATIVE, **PREFERRED)
    bad, _ex = timed('random', lambda: random_runs(c, 100_000, 12, seed=7))
    print(f'preferred, conservative | {c}: {fmt(bad)}', flush=True)

    print('== 4. the same rules where owner checkpoints are reachable: S + 1 reserve, rotation, conservative')
    for slots in (2, 3):
        c = Cfg('P', slots=slots, reserve=1, pick='next', **CONSERVATIVE, **G1C)
        safety(f'{slots} + 1 reserve, rotation, conservative', c, 4)
        print(f'   first unresolved stop: {first_unresolved(c, slots + 1)}', flush=True)

    print('== 5. initiation: S-1 torn copies fill the ordinary slots (enable pending)')
    full = full_store(cfg)
    res = worst_reads(full)
    tr, s1, st = tm.run_session(full, cfg, res, 'B')
    print(f'   store {slots_held(full)} (R solid, u torn but reads valid, . blank; last = reserve)')
    print(f'   automatic session ({WORST}): {st}, {len(tr)} flash ops, state unchanged={s1 == full}')
    print(f'   every later boot from the stopped state (all resets, all reads) checked: '
          f'{tm.check_stopped(full, cfg, Counter()) or "no violation"}')
    otr, recovered, ost = tm.run_session(full, cfg, res, 'B', owner=True)
    print(f'   owner-confirmed session: {ost}; ops: {" ".join(op.name for _s, op in otr)}')
    print(f'   after it: store {slots_held(recovered)}, stable={tm.stable_for(recovered, cfg, "B")}')
    print(f'   over every read of the stopped store, automatic then owner: {fmt(every_read(cfg, full))}')

    print('== 6. an interrupted reserve write: every crash point and torn outcome of that owner session')
    print('   (torn record erases modelled; torn#0 of a program reads invalid, torn#1 reads either way)')
    torn_cfg = Cfg('P', erase_torn=True, **PREFERRED)
    stopped = full_store(torn_cfg)
    for i, (sb, op) in enumerate(tm.run_session(stopped, torn_cfg, worst_reads(stopped), 'B', owner=True)[0]):
        for vname, f in [('crash-before', None)] + [(f'torn#{k}', g) for k, g in enumerate(op.torn)]:
            s = sb if f is None else f(sb)
            safe = tm.check_stopped(s, torn_cfg, Counter()) or 'every boot safe'
            print(f'   ops[{i}] {op.name} {vname}: store {slots_held(s)}; {safe}; '
                  f'worst reads: {next_boot(torn_cfg, s)}')
    for label, c, depth in (('8 + 1', cfg, 2), ('8 + 1 conservative', Cfg('P', **CONSERVATIVE, **PREFERRED), 1)):
        safety(f'out of the stopped store, any reset, {label}', c, depth, s0=full_store(c), mode='O')
    for slots in (2, 3):
        c = Cfg('P', slots=slots, reserve=1, pick='next', **CONSERVATIVE, **G1C)
        safety(f'out of the stopped store, any reset, {slots} + 1 conservative', c, 3, s0=full_store(c), mode='O')

    print('== 7. re-arming: the reserve holds the record until the next completed record program')
    used, _v = tm.guest_run(recovered, cfg, {}, 'B', Counter())
    tr, after, st = tm.run_session(used, cfg, {}, 'A')
    print(f'   next switch to A: {st}; first ops: {" ".join(op.name for _s, op in tr[:3])}; '
          f'store after {slots_held(after)}')
    window = torn_fill(cfg, used, cfg.slots, intent='A', res={})
    print(f'   a storm in that window: {cfg.slots} torn records that read valid -> store {slots_held(window)}; '
          f'worst reads: {next_boot(cfg, window, "A")}; '
          f'every later boot: {tm.check_stopped(window, cfg, Counter()) or "no violation"}')
    for slots in (2, 3):
        c = Cfg('P', slots=slots, reserve=1, pick='next', **G1C)
        f = full_store(c)
        _t, rec, _st = tm.run_session(f, c, worst_reads(f), 'B', owner=True)
        rec, _v = tm.guest_run(rec, c, {}, 'B', Counter())
        print(f'   {slots} + 1: from the recovered state (record in the reserve), first unresolved stop: '
              f'{first_unresolved(c, slots + 1, s0=rec, mode="L", intents=("A", "B"))}', flush=True)

    print('== 8. no usable reserve left: S + V - 1 faults')
    consumed = next(f(sb) for sb, op in otr if op.name.startswith('prog-lra8') for f in op.torn[1:])
    res = worst_reads(consumed)
    a = tm.run_session(consumed, cfg, res, 'B')
    o = tm.run_session(consumed, cfg, res, 'B', owner=True)
    print(f'   {cfg.slots - 1} torn copies + a torn reserve copy that reads valid: store {slots_held(consumed)}')
    print(f'   automatic: {a[2]} ({len(a[0])} ops); owner: {o[2]} ({len(o[0])} ops); '
          f'every later boot: {tm.check_stopped(consumed, cfg, Counter()) or "no violation"}')
    print(f'   over every read: {fmt(every_read(cfg, consumed))}')

    print('== 9. livelock (power cut after every k ops; sessions to converge, None = never), nb=2')
    print(f'preferred: {livelock_row(Cfg("P", unstable=False, **PREFERRED))}')


if __name__ == '__main__':
    main()
