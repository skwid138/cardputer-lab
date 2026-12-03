#!/usr/bin/env python3
"""Premise-B mitigation comparison (2026-12-02, owner brief section 3 A.3).  RESEARCH ONLY.

Drives the *variant* copy of PR #36's byte-level harness (variant/harness, which adds
Policy options blank='tomb', firm=..., premise_b=...).  The baseline copy under
baseline/ is never imported or modified.

    python3 -I pbm.py costs                     # uninterrupted switch costs (seconds)
    python3 -I pbm.py slot                      # single-slot representation study (seconds)
    python3 -I pbm.py exh --cfg 3+0 --depth 4 [--only NAME,...] [--faults abstract]
    python3 -I pbm.py storm --runs 2000 --seed 7 [--only NAME,...]

Every result is about the model [model]; nothing here is evidence about silicon.
"""
from __future__ import annotations

import argparse
import itertools
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'variant' / 'harness'))

import codec  # noqa: E402
import nor  # noqa: E402
import system as sy  # noqa: E402

K = 1024
ERASE_MS = (70, 500)        # 4 KiB sector erase typ/max as given in the brief (ESP32-S3 datasheet family) [S]
PROG_MS = (0.7, 3.0)        # per program transaction, typ/max: ASSUMED, not cited [I]

# name -> Policy overrides.  1txn = rec_chunk 128 (one transaction), 2txn = rec_chunk 64.
VARIANTS = {
    'G1c':        dict(blank='ff', rec_chunk=128),
    'G1c+premB':  dict(blank='ff', rec_chunk=128, premise_b=True),
    'F1':         dict(blank='scrub-all', rec_chunk=128),
    '2txn':       dict(blank='ff', rec_chunk=64),
    'F1+2txn':    dict(blank='scrub-all', rec_chunk=64),
    'gc-all':     dict(blank='gc-all', rec_chunk=128),
    'erase-all':  dict(blank='erase-all', rec_chunk=128),
    'firm-same':  dict(blank='ff', rec_chunk=128, firm='same-seq'),
    'firm-inpl':  dict(blank='ff', rec_chunk=128, firm='inplace'),
    'tomb':       dict(blank='tomb', rec_chunk=128),
    'tomb+2txn':  dict(blank='tomb', rec_chunk=64),
}
VARIANTS.update({
    # premise B stated, on records that can still be marginal (valid-or-torn): 2txn
    'G1c+premB2': dict(blank='ff', rec_chunk=64, premise_b=True),
    'firm-same+2txn': dict(blank='ff', rec_chunk=64, firm='same-seq'),
    # SD-claimed epoch (see epoch_patch); ranking by (epoch, seq)
    'epoch':      dict(blank='ff', rec_chunk=128),
    'epoch+2txn': dict(blank='ff', rec_chunk=64),
    # flash-local unary epoch counter (see epoch_patch, mode 'flash')
    'uepoch':     dict(blank='ff', rec_chunk=128),
    'uepoch+2txn': dict(blank='ff', rec_chunk=64),
})
EPOCH = ('epoch', 'epoch+2txn', 'uepoch', 'uepoch+2txn')
CNT = 0x7E0000      # unary epoch counter sector (outside the record slots)


def epoch_mode(name):
    return 'flash' if name.startswith('uepoch') else 'sd' if name in EPOCH else None
CONFIGS = {
    '3+0': dict(slots=3, reserve=0, pick='first'),
    '3+1': dict(slots=3, reserve=1, pick='next'),
    '4+0': dict(slots=4, reserve=0, pick='next'),
    '4+1': dict(slots=4, reserve=1, pick='next'),
    '6+1': dict(slots=6, reserve=1, pick='next'),
    '8+1': dict(slots=8, reserve=1, pick='next'),
}


def pol_for(name, cfg, **extra):
    return sy.Policy(**{**CONFIGS[cfg], **VARIANTS[name], **extra})


class epoch_patch:
    """VARIANT 'epoch': an SD-claimed session epoch.

    Before a session's first record write, if the SD card is present, Launcher claims a
    new epoch E = max(manifest epoch, authoritative record's epoch) + 1 by committing the
    other manifest copy (one extra SD write + sync), and every record it writes carries E
    in `store_seq`.  A session without SD carries the authoritative record's epoch
    forward.  Records rank by (epoch, seq).  Everything used is observable: the manifest
    and the records as read.  Couples record-store safety to SD durability (SD-REVERT).
    """

    def __init__(self, on):
        # on: False/None, True or 'sd' (SD-claimed epoch), 'flash' (unary flash counter:
        # each writing session first programs byte E of sector CNT to 0x00, where E =
        # 1 + the highest index that reads non-0xFF; its records carry E + 1; a torn claim
        # is re-programmed by the next session; no erase for 256 claims in this model)
        self.on = 'sd' if on is True else on

    def __enter__(self):
        if not self.on:
            return self
        self.saved = (sy.authoritative, sy.write_record, sy.prim_faults)
        mode = self.on
        orig_pf = sy.prim_faults

        def prim_faults(pol, p):
            if mode == 'flash' and p[0] == 'prog' and p[1] // sy.SECTOR == CNT // sy.SECTOR:
                return pol.prof['rec_prog']          # a torn claim can leave a weak byte
            return orig_pf(pol, p)

        def flash_epoch(ctx):
            raw = sy.rd(ctx.st.flash, CNT, ctx.st.flash.span, ctx.res)
            used = [i for i, b in enumerate(raw) if b != 0xFF]
            return (used[-1] + 1) if used else 0

        def authoritative(snap):
            best = (None, None)
            for i, (kind, rec) in enumerate(snap):
                if kind == 'valid' and (best[0] is None or (rec.store_seq, rec.seq) > (best[0].store_seq, best[0].seq)):
                    best = (rec, i)
            return best

        def write_record(ctx, rec, firm=False):
            if mode == 'flash':
                if not getattr(ctx, 'epoch_claimed', False):
                    e = flash_epoch(ctx)
                    yield sy.Op('epoch-claim', ctx.st.flash.transactions(CNT + e, b'\x00'))
                    ctx.epoch_claimed, ctx.epoch = True, e + 1
                ep = ctx.epoch
            elif ctx.sd_present() and not getattr(ctx, 'epoch_claimed', False):
                best = sy.read_manifest(ctx.st.sd.files)
                m = best[0]
                e = max(m['sdseq'], ctx.R.store_seq if ctx.R else 0) + 1
                nm = dict(m, seq=m['seq'] + 1, sdseq=e)
                other = 'man-1' if best[1] == 'man-0' else 'man-0'
                yield sy.Op('sd-epoch', [('sdw', other, sy.manifest_bytes(nm))])
                ctx.epoch_claimed = True
            if mode == 'flash':
                pass
            elif ctx.sd_present():
                ep = max(ctx.manifest()['sdseq'], ctx.R.store_seq if ctx.R else 0)
            else:
                ep = ctx.R.store_seq if ctx.R else 0
            seq = ctx.seq + 1
            r = rec._replace(seq=seq, store_seq=ep)
            if not firm and r.state == 'STAGING' and r.tgt != r.env and sy.gen_unreadable(ctx, r.gen):
                raise sy.ModelViolation(f'INV4:staging-references-unreadable-generation-of-{r.env}')
            yield from sy.scrub_others(ctx)
            slot = sy.blank_slot(ctx)
            if slot is None:
                raise sy.SafeStop('wait:no-blank-record-slot')
            yield sy.Op(f'erase-lra{slot}', [('erase', sy.rec_sector(ctx.pol, slot))])
            ctx.known[slot] = 'erased'
            yield sy.prog_op(f'prog-lra{slot}:{r.state}{r.env or ""}->{r.tgt or ""}@e{ep}', ctx.st.flash,
                             sy.rec_addr(ctx.pol, slot), codec.encode(r, ctx.pol.check))
            ctx.known[slot] = 'programmed'
            ctx.slot, ctx.seq, ctx.R = slot, seq, r
            yield from sy.collect(ctx)

        sy.authoritative, sy.write_record, sy.prim_faults = authoritative, write_record, prim_faults
        return self

    def __exit__(self, *a):
        if self.on:
            sy.authoritative, sy.write_record, sy.prim_faults = self.saved


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ operation counting

def is_rec(pol, p):
    idx = p[1] if p[0] == 'erase' else p[1] // sy.SECTOR
    return sy.is_rec_sector(pol, idx)


def count_ops(pol, ops):
    c = Counter()
    for op in ops:
        for p in op.prims:
            if p[0] == 'sdw':
                c['sd-write'] += 1
            if p[0] in ('erase', 'prog'):
                c[('rec-' if is_rec(pol, p) else 'oth-') + p[0]] += 1
                if p[0] == 'erase' and is_rec(pol, p):
                    c[('sec', p[1])] += 1
    return c


def costs(pol, n=26, warm=2):
    """Uninterrupted switches A->B->A..., guest use between them (not counted)."""
    s = sy.initial_state(pol)
    tot, per_sec = Counter(), Counter()
    for k in range(n):
        intent = 'B' if k % 2 == 0 else 'A'
        trace, s_end, status = sy.run_session(s, pol, {}, intent)
        assert status == 'switched', (pol, k, status)
        if k >= warm:
            c = count_ops(pol, [op for _st, op in trace])
            for key, v in c.items():
                (per_sec if isinstance(key, tuple) else tot)[key] += v
        s, v = sy.guest_run(s_end, pol, {}, intent)
        assert v is None, v
        # a stable boot afterwards must do no flash work
        tr2, _s3, st2 = sy.run_session(s, pol, {}, intent)
        assert st2 == 'stable' and not tr2, (st2, tr2)
    m = n - warm
    hottest = max(per_sec.values()) / m if per_sec else 0
    return {k: v / m for k, v in tot.items()}, hottest


def suite_costs():
    print('== uninterrupted switch costs per switch (steady state, 24 switches after 2 warm-up) [model]')
    print('   rec-erase / rec-prog = record-store erases / program transactions; oth = image, data, magic')
    print('   hottest = erases per switch of the most-erased record sector; latency = record store only')
    print(f'   latency assumes erase {ERASE_MS[0]}/{ERASE_MS[1]} ms [S, brief], program txn {PROG_MS[0]}/{PROG_MS[1]} ms [I]')
    hdr = f'{"variant":11} {"cfg":4} {"pick":5} {"rec-erase":>9} {"rec-prog":>8} {"oth-erase":>9} {"oth-prog":>8} {"hottest":>7} {"rec ms typ/max":>16}'
    print(hdr)
    for name in VARIANTS:
        if name.startswith('G1c+premB'):
            continue            # identical operations to G1c / 2txn (premise only changes faults)
        for cfg in ('3+0', '3+1', '4+1', '6+1', '8+1'):
            for pick in (('first', 'next') if cfg != '3+0' else ('first',)):
                pol = pol_for(name, cfg, pick=pick)
                with epoch_patch(epoch_mode(name)):
                    c, hot = costs(pol)
                e, p = c.get('rec-erase', 0), c.get('rec-prog', 0)
                lt = (e * ERASE_MS[0] + p * PROG_MS[0], e * ERASE_MS[1] + p * PROG_MS[1])
                print(f'{name:14} {cfg:4} {pick:5} {e:9.2f} {p:8.2f} {c.get("oth-erase", 0):9.2f} '
                      f'{c.get("oth-prog", 0):8.2f} {hot:7.3f} {lt[0]:7.0f}/{lt[1]:6.0f} sd-writes={c.get("sd-write", 0):.2f}')


# ------------------------------------------------------------------ exhaustive search + latency

class Work:
    """Wraps sy.run_session to record the most flash work any single explored boot did."""

    def __init__(self, pol):
        self.pol, self.best, self.best_stop, self.orig = pol, None, None, sy.run_session

    def __enter__(self):
        def wrapped(st, pol, res, intent, owner=False, max_ops=400):
            trace, s_end, status = self.orig(st, pol, res, intent, owner, max_ops)
            c = count_ops(pol, [op for _st, op in trace])
            e = c.get('rec-erase', 0) + c.get('oth-erase', 0)
            p = c.get('rec-prog', 0) + c.get('oth-prog', 0)
            ms = e * ERASE_MS[1] + p * PROG_MS[1]
            item = (ms, e, p, c.get('rec-erase', 0), str(status))
            if self.best is None or item > self.best:
                self.best = item
            if not str(status).startswith(('switched', 'stable', 'enabled', 'reenabled')):
                if self.best_stop is None or item > self.best_stop:
                    self.best_stop = item
            return trace, s_end, status
        sy.run_session = wrapped
        return self

    def __exit__(self, *a):
        sy.run_session = self.orig


def safety(first):
    return sorted(k for k in first if not k.startswith(('STUCK', 'safe-stop')))


def suite_exh(cfg, depth, only, faults, extra):
    print(f'== exhaustive DFS, cfg={cfg}, depth={depth}, faults={faults} {extra or ""} [model]')
    for name in only or VARIANTS:
        pol = pol_for(name, cfg, faults=faults, **extra)
        t = time.time()
        with Work(pol) as w, epoch_patch(epoch_mode(name)):
            out, _obs, first, n = sy.explore(pol, depth=depth, stop_first=True, stop_on_stuck=False)
        dt = time.time() - t
        bad = safety(first)
        stuck = sum(v for k, v in out.items() if str(k).startswith('STUCK'))
        print(f'{name} | {pol} | depth={depth} nodes={n} time={dt:.0f}s')
        print(f'   safety: {", ".join(bad) if bad else "clean"}'
              + ('' if bad else f'; STUCK={stuck}; owner-checkpoint={out.get("owner-checkpoint", 0)}; '
                 f'converged={out.get("converged", 0)}; safe-stops={sum(v for k, v in out.items() if str(k).startswith("safe-stop"))}'))
        if not bad:
            print(f'   outcomes: {sy.fmt(out)}')
        if w.best:
            print(f'   max work in one boot: {w.best[1]} erases + {w.best[2]} prog txns ({w.best[3]} record erases) '
                  f'-> <= {w.best[0] / 1000:.1f} s at max timings, status {w.best[4]}')
        if w.best_stop:
            print(f'   max work in one boot ending in a stop: {w.best_stop[1]} erases + {w.best_stop[2]} prog txns '
                  f'-> <= {w.best_stop[0] / 1000:.1f} s, status {w.best_stop[4]}')
        if bad:
            print(f'   first {bad[0]}:')
            for line in first[bad[0]]:
                print('      ', line)
        sys.stdout.flush()


# ------------------------------------------------------------------ random storms

CANDIDATE = dict(slots=8, reserve=1, pick='next', rec_chunk=64, blank='scrub-all', disable='always', skip='never',
                 kill_hash=True, sd_barrier=True, g3c_absent=True, g5_recapture=True, faults='byte', gen_rot=1,
                 sd_revert=1)


def suite_storm(runs, seed, only, reads):
    print(f'== seeded storms: PR #36 candidate rule set with the record-store variant swapped in, '
          f'{runs} runs, <= 8 faults, seed {seed}, reads={reads} [model]')
    for name in only or VARIANTS:
        if name == 'G1c+premB':
            continue
        v = {k: x for k, x in VARIANTS[name].items()}
        for cfg in ('4+1', '8+1'):
            pol = sy.Policy(**{**CANDIDATE, **CONFIGS[cfg], **v, 'reads': reads})
            t = time.time()
            with epoch_patch(epoch_mode(name)):
                bad, ex = sy.random_runs(pol, runs, 8, seed=seed)
            print(f'{name} {cfg} ({time.time() - t:.0f}s): {sy.fmt(bad)}')
            for viol, (run_no, tr) in sorted(ex.items()):
                if viol.startswith('INV') or viol.startswith('error'):
                    print(f'   example {viol} (run {run_no}):')
                    for line in tr:
                        print('      ', line)
            sys.stdout.flush()


# ------------------------------------------------------------------ single-slot representation study

def record_txns(raw, off, chunk, order):
    """Program transactions for one record at page offset `off`.
    order: 'one-write' (driver chunking only), 'body-then-check' (two writes: 0..123, 124..127),
           'check-first' (two writes: 64..127 first, then 0..63)."""
    fl = nor.Flash(prog_chunk=chunk)
    if order == 'one-write':
        return fl.transactions(off, raw)
    if order == 'body-then-check':
        return fl.transactions(off, raw[:124]) + fl.transactions(off + 124, raw[124:])
    if order == 'check-first':
        return fl.transactions(off + 64, raw[64:]) + fl.transactions(off, raw[:64])
    raise ValueError(order)


def reads(fl, off, check='crc32'):
    return {codec.classify(fl.read(off, codec.REC_SIZE, t), check)[0] for t in range(1, nor.LEVELS + 1)}


def slot_states(raw, off, chunk, order):
    """Yield (n_faults, history, flash) for a NEW record's slot: torn programs, torn
    programs followed by a torn scrub erase, and 'brownout' (every completed transaction
    left weakN, the A.1 level-5 premise)."""
    tx = record_txns(raw, off, chunk, order)
    pf, ef = nor.PROG_FAULTS, ('weak1', 'weak2', 'weak3', 'overerase')
    for j, p in enumerate(tx):
        for f in pf:
            fl = nor.Flash(prog_chunk=chunk, span=4096)
            for q in tx[:j]:
                fl.apply(q)
            fl.tear(p, f)
            yield 1, f'prog txn{j}/{len(tx)} {f}', fl
            for g in ef:
                f2 = fl.copy()
                f2.tear(('erase', 0), g)
                yield 2, f'prog txn{j}/{len(tx)} {f} + scrub-erase {g}', f2
    for w in ('weak1', 'weak2', 'weak3'):
        for j in range(len(tx)):
            fl = nor.Flash(prog_chunk=chunk, span=4096)
            for q in tx[:j]:
                fl.tear(q, w)            # 'completed' under brownout, but weak
            fl.tear(tx[j], 'weak2')
            yield 1, f'brownout: txns 0..{j - 1} completed {w}, txn{j} torn weak2', fl


def suite_slot():
    print('== single-slot study: can a NEW (higher-seq) record reach a state that reads blank at one')
    print('   threshold and valid at another (R-THRESH, thresholds 1..4)?  [model]')
    rec = codec.Rec(9, 'STAGING', 'A', ('g', 5), 'B', ('g', 'B0'), 3)
    raw = codec.encode(rec)
    for order, off, chunk in itertools.product(('one-write', 'body-then-check', 'check-first'),
                                               (0, 160, 200), (16, 64, 128, 256)):
        ntx = len(record_txns(raw, off, chunk, order))
        mins = {}
        ex = {}
        for nf, hist, fl in slot_states(raw, off, chunk, order):
            r = reads(fl, off)
            kind = 'brownout' if hist.startswith('brownout') else nf
            if {'blank', 'valid'} <= r and kind not in mins:
                mins[kind] = True
                ex[kind] = hist
        one = ex.get(1, '-')
        two = ex.get(2, '-') if 1 not in ex else '(1 suffices)'
        bo = ex.get('brownout', '-')
        print(f'{order:15} off={off:3} chunk={chunk:3} txns={ntx}: 1 fault: {one}; 2 faults: {two}; brownout: {bo}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('suite', choices=('costs', 'exh', 'storm', 'slot'))
    ap.add_argument('--cfg', default='3+0')
    ap.add_argument('--depth', type=int, default=4)
    ap.add_argument('--only', default='')
    ap.add_argument('--faults', default='abstract')
    ap.add_argument('--rec-erase', default='')
    ap.add_argument('--reads', default='corr')
    ap.add_argument('--runs', type=int, default=2000)
    ap.add_argument('--seed', type=int, default=7)
    a = ap.parse_args()
    only = [x for x in a.only.split(',') if x]
    t0 = time.time()
    print(f'# python {sys.version.split()[0]}; argv: {" ".join(sys.argv[1:])}')
    if a.suite == 'costs':
        suite_costs()
    elif a.suite == 'slot':
        suite_slot()
    elif a.suite == 'exh':
        extra = {}
        if a.rec_erase:
            extra['rec_erase_faults'] = tuple(a.rec_erase.split('+'))
        if a.reads != 'corr':
            extra['reads'] = a.reads
        suite_exh(a.cfg, a.depth, only, a.faults, extra)
    else:
        suite_storm(a.runs, a.seed, only, a.reads)
    log(f'total {time.time() - t0:.0f}s')


if __name__ == '__main__':
    sys.exit(main())
