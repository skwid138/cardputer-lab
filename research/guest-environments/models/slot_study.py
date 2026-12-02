#!/usr/bin/env python3
"""G1c slot study (manual; about fourteen minutes): slot counts, owner-assisted recovery,
log-structured packing and liveness, without premise R.  RESEARCH ONLY.

The owner adopted G1c as the preferred research direction, with an eight-slot
initial baseline (2026-12-01).  That is not a production flash layout.  This script
compares record-store shapes on what the model can measure:

  * flash consumed (one 4 KiB erase sector per slot, or per packed sector);
  * record erases per switch, the hottest sector, and switches until that sector
    reaches the datasheet's 100k program/erase cycles;
  * recovery cost after one interruption, in sessions and flash operations;
  * convergence under repeated interruptions (livelock) and random fault storms;
  * the probability-independent fault bound: the fewest faults before G1c stops.

Every configuration drops premise R (reprogram_torn='invalid').  "Conservative"
adds torn record erases and one unreadable SD generation.  Deterministic:
exhaustive DFS, plus random runs with fixed seeds.  Timings go to stderr so stdout
can be diffed.

    python3 -I slot_study.py > ../results/slot-study.txt
"""

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import txn_model as tm  # noqa: E402
from txn_model import Cfg, explore, fmt, livelock, random_runs  # noqa: E402

G1C = dict(firm='copy', reprogram_torn='invalid')
CONSERVATIVE = dict(erase_torn=True, gen_rot=1)
SECTOR_KIB = 4
ENDURANCE = 100_000          # GD25Q64C datasheet, cycles per sector [S for this board's part]
ERASE_MS = (50, 300)         # 4 KiB sector erase, typical / maximum (GD25Q64C datasheet)
PROG_MS = (0.6, 2.4)         # page program, typical / maximum (a record fits in one page)
RECORD_ERASES = ('erase-lra', 'scrub-lra', 'gc-lra', 'erase-sec', 'scrub-sec', 'gc-sec')


def sector_of_op(cfg, name):
    for prefix in RECORD_ERASES:
        if name.startswith(prefix):
            return int(''.join(c for c in name[len(prefix):] if c.isdigit()))
    return None


def count_ops(cfg, trace):
    erases, progs, other = Counter(), 0, 0
    for _s, op in trace:
        sec = sector_of_op(cfg, op.name)
        if sec is not None:
            erases[sec] += 1
        elif op.name.startswith('prog-lra'):
            progs += 1
        else:
            other += 1
    return erases, progs, other


def record_ms(n_erase, n_prog, which):
    return n_erase * ERASE_MS[which] + n_prog * PROG_MS[which]


def cycle_costs(cfg, switches=48):
    """Uninterrupted switches A->B->A..., with the guest writing after each one."""
    s = tm.initial_state(cfg)
    erases, progs, other = Counter(), 0, 0
    for n in range(switches):
        intent = 'B' if n % 2 == 0 else 'A'
        trace, s, status = tm.run_session(s, cfg, {}, intent)
        assert status == 'switched' and tm.stable_for(s, cfg, intent), status
        e, p, o = count_ops(cfg, trace)
        erases.update(e)
        progs, other = progs + p, other + o
        s, v = tm.guest_run(s, cfg, {}, intent, Counter())
        assert v is None, v
    total = sum(erases.values())
    hottest = max(erases.values())
    return {
        'erases/switch': total / switches,
        'hottest/switch': hottest / switches,
        'programs/switch': progs / switches,
        'switches-to-limit': int(ENDURANCE / (hottest / switches)),
        'record-ms/switch': (record_ms(total / switches, progs / switches, 0),
                             record_ms(total / switches, progs / switches, 1)),
    }


def recovery_cost(cfg):
    """One interruption anywhere in an A->B switch, then uninterrupted Launcher sessions.

    Marginal cells read all-valid or all-invalid (both are tried).  Reports the
    worst case over every crash point and torn outcome.
    """
    s0 = tm.initial_state(cfg)
    trace, _s, status = tm.run_session(s0, cfg, {}, 'B')
    assert status == 'switched'
    worst = Counter()
    stops = Counter()
    for sb, op in trace:
        for f in (None,) + op.torn:
            start = sb if f is None else f(sb)
            for reads in (True, False):
                s, sessions, er, pr, ops = start, 0, 0, 0, 0
                for _ in range(12):
                    res = {k: reads for k in next(tm.resolutions(s))}
                    tr, s2, st = tm.run_session(s, cfg, res, 'B')
                    sessions += 1
                    e, p, o = count_ops(cfg, tr)
                    er, pr, ops = er + sum(e.values()), pr + p, ops + len(tr)
                    if tm.stable_for(s2, cfg, 'B', res):
                        break
                    if st.startswith(('wait', 'recovery', 'refused', 'error')) or s2 == s:
                        stops[st] += 1
                        break
                    s = s2
                for k, v in (('sessions', sessions), ('record-erases', er), ('record-programs', pr), ('flash-ops', ops)):
                    worst[k] = max(worst[k], v)
                worst['record-ms-max'] = max(worst['record-ms-max'], record_ms(er, pr, 1))
    return worst, stops


def first_stop(cfg, max_depth, min_depth=0, intents=('B', 'A')):
    for d in range(min_depth, max_depth + 1):
        _out, _obs, first, nodes = explore(cfg, intents=intents, depth=d, stop_first=True, max_nodes=8_000_000)
        if first:
            return f'{d} faults ({", ".join(sorted(first))}; nodes={nodes})'
    return f'none up to {max_depth} faults (nodes={nodes})'


def torn_copies(slots, n):
    """B committed with its enable pending; then n firm copies torn so they read valid."""
    cfg = Cfg('P', firm='copy', slots=slots, reprogram_torn='invalid')
    s = tm.initial_state(cfg)
    b0 = ('B', 0)
    active = tm.Rec(2, 'ACTIVE', 'B', ('g', 'B0'), None, None, 2)
    s = s._replace(magic='FF', hdr='B', body=('B',) * cfg.nb, data=b0, nvs=b0,
                   lra=(active,) + (None,) * (slots - 1))
    res = {'magic': False}
    for _ in range(n):
        trace, _s, _status = tm.run_session(s, cfg, res, 'B')
        before, prog = next((sb, op) for sb, op in trace if op.name.startswith('prog-lra'))
        s = prog.torn[1](before)                     # torn copy, marginal, reads valid
    return cfg, s, res


def torn_firm_witness(slots):
    """Constructive witness for the S-1 bound: S-1 torn copies that read valid fill the store."""
    cfg, s, res = torn_copies(slots, slots - 1)
    return tm.run_session(s, cfg, res, 'B')[2]


def storm_cleanup(slots):
    """The worst cleanup before a stop: after S-2 torn copies, one uninterrupted session."""
    cfg, s, res = torn_copies(slots, slots - 2)
    trace, s_end, status = tm.run_session(s, cfg, res, 'B')
    assert status == 'enabled' and tm.stable_for(s_end, cfg, 'B')
    erases, progs, _other = count_ops(cfg, trace)
    n = sum(erases.values())
    return n, progs, record_ms(n, progs, 0), record_ms(n, progs, 1)


def safety(label, cfg, depth, intents=('B', 'A')):
    t = time.time()
    out, _obs, first, nodes = explore(cfg, intents=intents, depth=depth, stop_first=False, max_nodes=8_000_000)
    unsafe = {k: v for k, v in out.items() if str(k).startswith(('INV', 'error'))}
    print(f'{label} | {cfg} depth={depth}: nodes={nodes}', flush=True)
    print(f'   safety violations: {fmt(unsafe) or "none"}')
    stops = {k: v for k, v in out.items() if str(k).startswith(('STUCK', 'owner'))}
    print(f'   stops and owner checkpoints: {fmt(stops) or "none"}')
    print(f'{label}: {time.time() - t:.0f}s', file=sys.stderr)
    return first


def randomized(label, cfg, runs=100_000):
    t = time.time()
    bad, _ex = random_runs(cfg, runs, 12, seed=7)
    print(f'{label} | {cfg}: {fmt(bad)}', flush=True)
    print(f'random {label}: {time.time() - t:.0f}s', file=sys.stderr)


def livelock_row(cfg):
    return ' '.join(f'k={k}:{livelock(cfg, k)}' for k in (4, 6, 8, 12, 16, 24))


def main():
    print('== 1. G1c slot counts (premise R dropped; one 4 KiB sector per slot)')
    print('   wear: 48 uninterrupted switches; "first" = first blank slot (as researched), "next" = rotate')
    for slots in (3, 4, 8, 16):
        cfg = Cfg('P', slots=slots, **G1C)
        first = cycle_costs(cfg)
        nxt = cycle_costs(Cfg('P', slots=slots, pick='next', **G1C))
        rc, rstops = recovery_cost(Cfg('P', slots=slots, **CONSERVATIVE, **G1C))
        print(f'S={slots:2d}{" (baseline)" if slots == 8 else ""}: flash={slots * SECTOR_KIB} KiB; '
              f'record erases/switch={first["erases/switch"]:.2f}, programs/switch={first["programs/switch"]:.2f}, '
              f'record time/switch={first["record-ms/switch"][0]:.0f} ms typ, {first["record-ms/switch"][1]:.0f} ms max')
        print(f'   hottest sector: first={first["hottest/switch"]:.2f} erases/switch '
              f'(~{first["switches-to-limit"]:,} switches to {ENDURANCE:,}); '
              f'next={nxt["hottest/switch"]:.2f} (~{nxt["switches-to-limit"]:,} switches)')
        print(f'   recovery after one interruption (conservative), worst case: sessions={rc["sessions"]}, '
              f'record erases={rc["record-erases"]}, record programs={rc["record-programs"]}, '
              f'flash ops={rc["flash-ops"]}, record time<={rc["record-ms-max"]:.0f} ms; stops: {fmt(rstops) or "none"}')
        print(f'   livelock nb=2: {livelock_row(Cfg("P", slots=slots, unstable=False, **G1C))}', flush=True)
    print('   worst cleanup before a stop (after S-2 torn copies, one uninterrupted session):')
    for slots in (3, 4, 8, 16):
        n, progs, typ, worst = storm_cleanup(slots)
        print(f'   S={slots:2d}: record erases={n}, record programs={progs}, record time {typ:.0f} ms typ, {worst:.0f} ms max')
    print('   fault bound S-1 (exhaustive first stops for S=2..5: premise-r-runs.txt):')
    for slots in (8, 16):
        print(f'   S={slots}: {slots - 1} torn copies that read valid -> {torn_firm_witness(slots)}')
    t = time.time()
    print(f'   S=8, exhaustive: {first_stop(Cfg("P", slots=8, **G1C), 5, min_depth=5)}', flush=True)
    print(f'S=8 exhaustive depth 5: {time.time() - t:.0f}s', file=sys.stderr)

    print('== 2. random fault storms: 100k runs, <=12 faults, 4 intents, seed=7, conservative')
    for slots in (3, 4, 8, 16):
        randomized(f'G1c, {slots} slots', Cfg('P', slots=slots, **CONSERVATIVE, **G1C))

    print('== 3. wear-levelling rotation (pick=next): safety')
    safety('G1c, 3 slots, rotation, conservative', Cfg('P', slots=3, pick='next', **CONSERVATIVE, **G1C), 4)
    safety('G1c, 4 slots, rotation', Cfg('P', slots=4, pick='next', **G1C), 5)

    print('== 4. owner-assisted recovery: reserve slots only an owner-confirmed session may use')
    safety('G1c, 3 slots + 1 reserve, conservative', Cfg('P', slots=3, reserve=1, **CONSERVATIVE, **G1C), 4)
    safety('G1c, 2 slots + 2 reserve', Cfg('P', slots=2, reserve=2, **G1C), 4)
    for slots, reserve in ((2, 1), (3, 1), (2, 2), (3, 2)):
        cfg = Cfg('P', slots=slots, reserve=reserve, **G1C)
        print(f'   {slots}+{reserve}: first automatic stop = owner checkpoint; '
              f'first unresolved stop: {first_stop(cfg, slots + reserve, min_depth=1)}', flush=True)
    for label, mutants in (('reserve_auto: automatic sessions use the reserve', ['reserve_auto']),
                           ('reserve_unused: the owner session cannot use it', ['reserve_unused'])):
        cfg = Cfg('P', slots=3, reserve=1, mutants=mutants, **G1C)
        out, _obs, first, nodes = explore(cfg, depth=3, stop_first=False)
        unsafe = sorted(k for k in first if k.startswith(('INV', 'error')))
        print(f'[{"KILLED (safety)" if unsafe else "policy only"}] {label}: depth=3 nodes={nodes} '
              f'owner checkpoints={out.get("owner-checkpoint", 0)} safety={unsafe or "none"} '
              f'first unresolved stop: {first_stop(cfg, 4, min_depth=1)}')
    randomized('G1c, 3 slots + 1 reserve', Cfg('P', slots=3, reserve=1, **CONSERVATIVE, **G1C))
    randomized('G1c, 8 slots + 1 reserve', Cfg('P', slots=8, reserve=1, **CONSERVATIVE, **G1C))

    print('== 5. liveness: re-read scrub (a record that reads both ways is torn; scrub it unless authoritative)')
    safety('G1c, 3 slots, re-read, conservative', Cfg('P', slots=3, reread=True, **CONSERVATIVE, **G1C), 4)
    out, _obs, first, nodes = explore(Cfg('P', slots=3, reread=True, mutants=['reread_any'], **G1C), depth=3,
                                      stop_first=False)
    print(f'[{"KILLED (safety)" if any(k.startswith("INV") for k in first) else "survived"}] '
          f'reread_any (also scrubs a solid record): depth=3 nodes={nodes} '
          f'{sorted(k for k in first if k.startswith("INV"))}')
    for slots in (3, 4):
        print(f'   re-read, {slots} slots: first stop {first_stop(Cfg("P", slots=slots, reread=True, **G1C), slots, min_depth=1)}')
        randomized(f'G1c, {slots} slots, re-read', Cfg('P', slots=slots, reread=True, **CONSERVATIVE, **G1C))

    print('== 6. log-structured packing: K sectors x E entries, ordered by log position')
    print('   correlated faults: a torn sector erase leaves every record in it marginal;')
    print('   "disturb": a torn entry program can also leave every other record in its sector marginal')
    for k, e in ((2, 2), (2, 3), (2, 4), (3, 2), (4, 2), (3, 3)):
        for disturb in (False, True):
            cfg = Cfg('P', slots=k * e, per_sector=e, disturb=disturb, **G1C)
            t = time.time()
            limit = (k - 1) * (1 if disturb else e)
            wear = cycle_costs(cfg)
            print(f'K={k} E={e}{" disturb" if disturb else ""}: flash={k * SECTOR_KIB} KiB, entries={k * e}; '
                  f'first stop: {first_stop(cfg, limit, min_depth=max(0, limit - 1))}; '
                  f'hottest sector {wear["hottest/switch"]:.2f} erases/switch '
                  f'(~{wear["switches-to-limit"]:,} switches), record erases/switch={wear["erases/switch"]:.2f}',
                  flush=True)
            print(f'packing {k}x{e} {disturb}: {time.time() - t:.0f}s', file=sys.stderr)
    safety('packing 2x4, conservative', Cfg('P', slots=8, per_sector=4, **CONSERVATIVE, **G1C), 4)
    safety('packing 3x2, conservative', Cfg('P', slots=6, per_sector=2, **CONSERVATIVE, **G1C), 4)
    safety('packing 2x2 disturb, conservative', Cfg('P', slots=4, per_sector=2, disturb=True, **CONSERVATIVE, **G1C), 4)
    print('   targeted mutants of packing:')
    for label, kw, mutants in (
            ('pack_seq_readable: seq = authoritative + 1 (G1c rule)', dict(slots=8, per_sector=4), ['pack_seq_readable']),
            ('same_sector_append under disturb', dict(slots=4, per_sector=2, disturb=True), ['same_sector_append']),
            ('gc_own_sector: cleanup also erases the new record\'s sector', dict(slots=4, per_sector=2), ['gc_own_sector']),
            ('scrub_any_sector: scrub sectors holding valid records', dict(slots=4, per_sector=2), ['scrub_any_sector'])):
        cfg = Cfg('P', mutants=mutants, **kw, **G1C)
        found = None
        for d in range(1, 5):
            _out, _obs, first, nodes = explore(cfg, depth=d, stop_first=False)
            unsafe = sorted(k for k in first if k.startswith(('INV', 'error')))
            if unsafe:
                found = (d, unsafe, nodes)
                break
        if found:
            print(f'[KILLED] {label}: depth={found[0]} {found[1]} (nodes={found[2]})')
        else:
            print(f'[survived] {label}: no safety violation up to depth 4')
    randomized('packing 2x4', Cfg('P', slots=8, per_sector=4, **CONSERVATIVE, **G1C))
    randomized('packing 4x2', Cfg('P', slots=8, per_sector=2, **CONSERVATIVE, **G1C))
    randomized('packing 4x2 disturb', Cfg('P', slots=8, per_sector=2, disturb=True, **CONSERVATIVE, **G1C))

    print('== 7. livelock (power cut after every k ops; sessions to converge, None = never), nb=2')
    for label, cfg in (('G1c x8', Cfg('P', slots=8, unstable=False, **G1C)),
                       ('G1c x8 rotation', Cfg('P', slots=8, pick='next', unstable=False, **G1C)),
                       ('packing 2x4', Cfg('P', slots=8, per_sector=4, unstable=False, **G1C)),
                       ('packing 8x1 (= G1c x8)', Cfg('P', slots=8, per_sector=1, unstable=False, **G1C))):
        print(f'{label}: {livelock_row(cfg)}', flush=True)


if __name__ == '__main__':
    main()
