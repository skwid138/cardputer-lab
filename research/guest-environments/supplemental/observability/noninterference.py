#!/usr/bin/env python3
"""Runtime observational-determinism (noninterference) check for txn_model.py.  RESEARCH ONLY.

Idea: a Launcher session may depend only on what it can observe.  Run the model's own
exhaustive explorer, record every (state, read resolution, intent, owner) that a
Launcher session starts from, and group them by an *observation function* (what every
read in that boot returns).  If two members of one group produce different op traces
or statuses, the protocol used hidden state (an A.2 observability leak).

Each witness group also yields an A.1 indistinguishable pair: two physically different
histories presenting the same reads.  The script reports the hidden difference.

Usage (from this directory; the model is imported from a COPY, never the tracked file):
  python3 -I noninterference.py <dir containing txn_model.py> [depth] [max_nodes]
"""
from __future__ import annotations

import sys
import time
from collections import defaultdict


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help'):
        print(__doc__)
        return 0 if len(argv) > 1 else 2
    sys.path.insert(0, argv[1])
    import txn_model as T

    log = []
    orig = T.run_session

    def spy(s, cfg, res, intent, max_ops=400, owner=False):
        out = orig(s, cfg, res, intent, max_ops=max_ops, owner=owner)
        log.append((s, dict(res), intent, owner, tuple(op.name for _s, op in out[0]), out[2]))
        return out
    T.run_session = spy

    def obs(s, res, cfg):
        # Everything a session can read in this boot: each slot as read, the magic as
        # read, image/data/nvs (deterministic in this model), SD presence and the SD view
        # (generation readability = verification result).  NOT included: raw lra
        # (marginal markers), raw magic tuples, ghost, ver.
        slots = tuple(T.rd_slot(s, i, res) for i in range(len(s.lra)))
        sd = (s.sdp, tuple(sorted(((g.gid, g.env, g.data, g.nvs, T.intact(s, g)) for g in s.gens), key=repr)),
              s.heads, s.sdseq)
        return (slots, T.rd_magic(s, res), s.hdr, s.body, s.data, s.nvs, sd)

    if '--f1' in argv:
        def scrub_f1(ctx):
            for i in range(len(ctx.s.lra)):
                if i != ctx.slot and T.rd_slot(ctx.s, i, ctx.res) is None:
                    yield T.Op(f'scrub-lra{i}', lambda s, i=i: T.set_lra(s, i, None), T.slot_erase_torn(ctx.cfg, i))
        T.scrub_others = scrub_f1
        print('# variant: F1 scrub (every non-authoritative slot that does not read valid)')
    if '--obs-gc' in argv:
        def collect_obs(ctx):
            for i in range(len(ctx.s.lra)):
                if i != ctx.slot and T.rd_slot(ctx.s, i, ctx.res) is not None:
                    yield T.Op(f'gc-lra{i}', lambda s, i=i: T.set_lra(s, i, None), T.slot_erase_torn(ctx.cfg, i))
        T.collect = collect_obs
        print('# variant: collect erases only slots that read valid (observable)')
    if '--obs-blank' in argv:
        def blank_obs(ctx):
            cfg, n = ctx.cfg, len(ctx.s.lra)
            others = [i for i in range(n) if i != ctx.slot]
            blanks = [i for i in others if T.rd_slot(ctx.s, i, ctx.res) is None and i < n - cfg.reserve]
            if not blanks and ctx.owner:
                blanks = [i for i in others if T.rd_slot(ctx.s, i, ctx.res) is None]
            if not blanks:
                return None
            return min(blanks, key=lambda i: (i - ctx.slot) % n) if cfg.pick == 'next' else blanks[0]
        T.blank_slot = blank_obs
        print('# variant: blank_slot chooses among slots that read blank (observable)')
    argv = [a for a in argv if not a.startswith('--')]
    depth = int(argv[2]) if len(argv) > 2 else 3
    max_nodes = int(argv[3]) if len(argv) > 3 else 400_000
    configs = {
        # The preferred configuration studied in PR #33 (8 automatic slots + 1 reserve,
        # G1c), with torn erases and the 'invalid' re-program variant, as track A used.
        'G1c-8+1': dict(firm='copy', slots=8, reserve=1, erase_torn=True, reprogram_torn='invalid'),
        'G1c-4+1': dict(firm='copy', slots=4, reserve=1, erase_torn=True, reprogram_torn='invalid'),
        'G1-rp-2': dict(firm='rp', slots=2, erase_torn=True, reprogram_torn='marginal'),
    }
    for name, kw in configs.items():
        log.clear()
        cfg = T.Cfg(**kw)
        t0 = time.time()
        outcomes, _obs, _first, nodes = T.explore(cfg, depth=depth, max_nodes=max_nodes, stop_first=False)
        dt = time.time() - t0
        groups = defaultdict(list)
        for s, res, intent, owner, ops, status in log:
            groups[(obs(s, res, cfg), intent, owner)].append((s, res, ops, status))
        # Twin synthesis: the "solidified twin" of each start state replaces every
        # marginal slot / magic by the value this boot reads, so it is observationally
        # identical by construction; the session must behave identically on it.
        twin_bad, twin_ex = 0, None
        for s, res, intent, owner, ops, status in log:
            lra = tuple(T.rd_slot(s, i, res) for i in range(len(s.lra)))
            tw = s._replace(lra=lra, magic=T.rd_magic(s, res))
            if (tw, {}) == (s, res):
                continue
            tr, _e, st2 = orig(tw, cfg, {}, intent, owner=owner)
            if (tuple(op.name for _s, op in tr), st2) != (ops, status):
                twin_bad += 1
                twin_ex = twin_ex or (s, res, ops, status, tuple(op.name for _s, op in tr), st2)
        print(f'   solidified-twin leaks: {twin_bad}')
        if twin_ex:
            s, res, o1, st1, o2, st2 = twin_ex
            print(f'     e.g. lra={s.lra!r} magic={s.magic!r} res={res!r}')
            print(f'     real: {list(o1)} -> {st1}\n     twin: {list(o2)} -> {st2}')
        bad = []
        for key, members in groups.items():
            outs = {(m[2], m[3]) for m in members}
            if len(outs) > 1:
                bad.append((key, members))
        print(f'== {name}: {cfg!r}  depth={depth} nodes={nodes} sessions={len(log)} '
              f'obs-groups={len(groups)} leaking-groups={len(bad)} ({dt:.1f}s)')
        print('   outcomes:', {k: v for k, v in outcomes.items() if not str(k).startswith(('converged',))})
        shown = 0
        for key, members in sorted(bad, key=lambda kv: len(repr(kv[0]))):
            by_out = {}
            for m in members:
                by_out.setdefault((m[2], m[3]), m)
            (o1, m1), (o2, m2) = list(by_out.items())[:2]
            diff = [i for i in range(len(m1[0].lra)) if m1[0].lra[i] != m2[0].lra[i]]
            print(f'   witness: same reads, hidden lra differs at slots {diff}:')
            for i in diff:
                print(f'     slot {i}: H1 {m1[0].lra[i]!r}\n             H2 {m2[0].lra[i]!r}  (both read {T.rd_slot(m1[0], i, m1[1])!r})')
            if m1[0].magic != m2[0].magic:
                print(f'     magic: H1 {m1[0].magic!r} H2 {m2[0].magic!r}')
            print(f'     H1 ops {list(o1[0])} -> {o1[1]}')
            print(f'     H2 ops {list(o2[0])} -> {o2[1]}')
            shown += 1
            if shown >= 2:
                break
        # which hidden component explains the leaks?
        kinds = defaultdict(int)
        for key, members in bad:
            a, b = members[0][0], next(m[0] for m in members if (m[2], m[3]) != (members[0][2], members[0][3]))
            k = []
            if a.lra != b.lra:
                k.append('lra')
            if a.magic != b.magic:
                k.append('magic')
            if a.ghost != b.ghost or a.ver != b.ver:
                k.append('ghost/ver')
            if a.corrupt != b.corrupt:
                k.append('corrupt')
            kinds['+'.join(k) or 'none'] += 1
        print('   leaking groups by hidden component:', dict(kinds))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
