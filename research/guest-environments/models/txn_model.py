#!/usr/bin/env python3
"""Throwaway host model of the M5Launcher guest-environment switch transaction.

NOT product code. Research aid for
.project-plans/research/2026-12-01_guest-environment-transaction-correctness.md

What is modelled (abstractly):
  * guest slot: magic byte (image byte 0), rest of sector 0 ("hdr"), NB body blocks
  * one data partition and the shared `nvs`
  * LRA: two record slots, CRC-checked; a program can be torn -> invalid, or torn
    *marginally* -> "unstable" (reads valid on some boots, invalid on others)
  * SD store: committed generations + per-env head pointer (A/B manifest, atomic)
  * keyboot: stock (power-on -> Launcher; everything else -> otadata app with IDF
    fallback lower OTA -> higher OTA -> test) and modified (B1 / B1')
  * optional resident OTA app (always valid) that shares `nvs`
  * guests that run whenever the bootloader picks them, and write data
  * two protocols: D = design study 2026-11-30 section 2.5; P = proposed fix

Faults: crash before any op, torn op (every torn variant), marginal programs,
reset class choice (L = Launcher-selected, O = otadata-selected), SD absent for a
session, target generation becoming unreadable, weak image validation (JTAG
debugger attached or hash_appended=0).  Optional (2026-12-01 hardening):
gen_rot=N = any committed generation becoming unreadable at a crash point, up to N
unreadable generations at once.

Record firming (2026-12-01, designing out premise R): firm='rp' (default, as
researched) re-programs the authoritative record in place (G1); firm='copy' (G1c)
never re-programs a written record: it scrubs, then appends a copy with seq+1 to a
slot that is neither the authoritative one nor the newest other valid record
(needs slots >= 3).  Defaults keep every earlier result byte-identical.

Slot study (2026-12-01, owner-adopted G1c with an 8-slot research baseline), all
G1c-only and off by default:
  per_sector=E  log-structured packing: E record entries share one erase sector
                (slots = sectors x E).  Erases work on whole sectors, and a torn
                erase leaves every record in that sector marginal (correlated).
  disturb       a torn entry program may also leave every other record in the
                same sector marginal (program disturb; correlated).
  reserve=V     V extra slots that only an owner-confirmed session may append into,
                and only when no ordinary slot is blank.
  pick='next'   rotate appends through the blank slots (wear levelling).
  reread        a session may re-read the store; a record that reads differently
                is torn, so a non-authoritative one is scrubbed.  Nondeterministic
                per session: the re-read may also detect nothing.

Invariants:
  INV1  a guest only executes a complete image on its own data lineage
  INV2  (P) a guest only executes while the authoritative record is ACTIVE/LEAVING
        for that guest  (D: recorded as an observation, the owner's question)
  INV3  every guest write is either live in flash or in a committed generation
        that is still readable (existence is not integrity).  Writes whose only
        copy is destroyed by an injected media fault are an accepted loss of the
        single-store design; the harness stops tracking them (see rot()).
  INV4  a STAGING record never references an unreadable generation
  INVR  a resident never runs while a transaction is unresolved (shared nvs)
  LIVE  after the last fault, uninterrupted Launcher sessions reach ACTIVE(target)
        with a bootable image, or an explicit safe refusal

"corrupt" means detectably unreadable (a failed hash/AEAD check), not silent
corruption, which is out of scope.
"""
from __future__ import annotations

import argparse
import itertools
import random
import sys
from collections import Counter, namedtuple

ENVS = ('A', 'B')

Rec = namedtuple('Rec', 'seq state env gen tgt tgt_gen store_seq')
Gen = namedtuple('Gen', 'gid env data nvs parent')
S = namedtuple('S', 'magic hdr body data nvs lra sdp gens heads ghost ver sdseq corrupt')


class Cfg:
    def __init__(self, proto='P', keyboot='stock', resident=False, otadata='G',
                 weak=False, nb=2, unstable=True, mutants=(), sd_faults=True,
                 corrupt_mid=False, gen_corrupt=False, store_seq_rule=False,
                 gen_rot=0, erase_torn=False, reprogram_torn='none', slots=2, firm='rp',
                 per_sector=1, disturb=False, reserve=0, pick='first', reread=False):
        self.proto = proto
        self.keyboot = keyboot          # 'stock' | 'B1' | 'B1p'
        self.resident = resident
        self.otadata = otadata          # 'G' guest selected, 'R' resident selected
        self.weak = weak                # debugger attached / no appended SHA-256
        self.nb = nb
        self.unstable = unstable
        self.mutants = set(mutants)
        self.sd_faults = sd_faults
        self.corrupt_mid = corrupt_mid
        self.gen_corrupt = gen_corrupt
        self.store_seq_rule = store_seq_rule  # D 2.8: record.store_seq < sd seq -> RECOVERY
        self.gen_rot = gen_rot          # up to this many generations may become unreadable (0 = off)
        # Record-slot operations the baseline treated as atomic (2026-12-01 review item a):
        #   erase_torn: an interrupted erase/scrub of a record slot leaves the old
        #     record marginal (partially erased cells read either way).
        #   reprogram_torn: an interrupted in-place re-program (RP) of identical bytes
        #     leaves the record 'marginal', or also 'invalid'.  'none' = premise R:
        #     re-programming identical bytes never makes a record read worse.
        assert reprogram_torn in ('none', 'marginal', 'invalid')
        self.erase_torn = erase_torn
        self.reprogram_torn = reprogram_torn
        # How recovery firms a possibly marginal authoritative record (see the header).
        assert firm in ('rp', 'copy') and slots >= 2
        self.slots = slots
        self.firm = firm
        # Slot-study variants (see the header); every one is G1c-only.
        assert per_sector >= 1 and slots % per_sector == 0 and pick in ('first', 'next')
        assert firm == 'copy' or (per_sector, disturb, reserve, pick, reread) == (1, False, 0, 'first', False)
        assert reserve == 0 or per_sector == 1
        self.per_sector = per_sector
        self.disturb = disturb
        self.reserve = reserve
        self.pick = pick
        self.reread = reread

    def mut(self, name):
        return name in self.mutants

    def __repr__(self):
        m = ','.join(sorted(self.mutants)) or '-'
        extra = [n for n in ('corrupt_mid', 'gen_corrupt', 'store_seq_rule') if getattr(self, n)]
        extra += [f'gen_rot{self.gen_rot}'] if self.gen_rot else []
        extra += ['erase_torn'] if self.erase_torn else []
        extra += [f'reprogram_{self.reprogram_torn}'] if self.reprogram_torn != 'none' else []
        return (f'{self.proto}/kb={self.keyboot}/res={int(self.resident)}{self.otadata}'
                f'/weak={int(self.weak)}/nb={self.nb}/unst={int(self.unstable)}/mut={m}'
                + (f'/faults={",".join(extra)}' if extra else '')
                + (f'/records={self.firm}x{self.slots}' if (self.firm, self.slots) != ('rp', 2) else '')
                + (f'/pack={self.slots // self.per_sector}x{self.per_sector}' if self.per_sector > 1 else '')
                + ('/disturb' if self.disturb else '')
                + (f'/reserve={self.reserve}' if self.reserve else '')
                + ('/pick=next' if self.pick == 'next' else '')
                + ('/reread' if self.reread else ''))


class ModelViolation(Exception):
    """An invariant checked inside a protocol step (reported as an error status)."""


class SafeStop(Exception):
    """A protocol step stops without writing and leaves recovery to the owner."""


# ---------------------------------------------------------------- state helpers

def upd(s, **kw):
    return s._replace(**kw)


def set_lra(s, i, v):
    lra = list(s.lra)
    lra[i] = v
    return upd(s, lra=tuple(lra))


def marginal(v):
    """A slot whose cells may read either way on each boot."""
    return v if v is None or v[0] == 'U' else ('U', v)


def slot_erase_torn(cfg, slot):
    """Torn variants of erasing a record slot (none in the baseline)."""
    if not (cfg.erase_torn and cfg.unstable):
        return ()   # without marginal cells a torn erase just reads as erased
    return (lambda s: set_lra(s, slot, marginal(s.lra[slot])),)


def sector_of(cfg, i):
    return i // cfg.per_sector


def sector_slots(cfg, k):
    return range(k * cfg.per_sector, (k + 1) * cfg.per_sector)


def n_sectors(s, cfg):
    return len(s.lra) // cfg.per_sector


def erase_sector(s, cfg, k):
    lra = list(s.lra)
    for i in sector_slots(cfg, k):
        lra[i] = None
    return upd(s, lra=tuple(lra))


def sector_erase_torn(cfg, k):
    """Packing: an interrupted sector erase leaves every record in it marginal."""
    if not (cfg.erase_torn and cfg.unstable):
        return ()

    def torn(s):
        lra = list(s.lra)
        for i in sector_slots(cfg, k):
            lra[i] = marginal(lra[i])
        return upd(s, lra=tuple(lra))
    return (torn,)


def disturb_sector(s, cfg, slot):
    """Program disturb: every other record in `slot`'s sector becomes marginal."""
    lra = list(s.lra)
    for i in sector_slots(cfg, sector_of(cfg, slot)):
        if i != slot:
            lra[i] = marginal(lra[i])
    return upd(s, lra=tuple(lra))


def head(s, env):
    return dict(s.heads).get(env)


def gen_by_id(s, gid):
    for g in s.gens:
        if g.gid == gid:
            return g
    return None


def lineage(content, env):
    return isinstance(content, tuple) and content[0] == env


def initial_state(cfg):
    a0, b0 = ('A', 0), ('B', 0)
    ga = Gen(('g', 'A0'), 'A', a0, a0, None)
    gb = Gen(('g', 'B0'), 'B', b0, b0, None)
    rec = Rec(1, 'ACTIVE', 'A', ga.gid, None, None, 1)
    # gen_corrupt: B's only generation is unreadable from the start, so B's data is
    # already lost to the media fault; INV3 tracks only B's later writes.
    return S(magic='E9', hdr='A', body=('A',) * cfg.nb, data=a0, nvs=a0,
             lra=(rec,) + (None,) * (cfg.slots + cfg.reserve - 1), sdp=True, gens=frozenset({ga, gb}),
             heads=(('A', ga.gid), ('B', gb.gid)),
             ghost=(('A', (a0, a0)), ('B', None if cfg.gen_corrupt else (b0, b0))), ver=1, sdseq=1,
             corrupt=frozenset({gb.gid}) if cfg.gen_corrupt else frozenset())


def intact(s, g):
    return g.gid not in s.corrupt


def rot(s, gid):
    """Fault: generation `gid` becomes (detectably) unreadable.

    Returns (state, envs whose latest writes this fault destroyed).  If the rotten
    generation held the only copy of an environment's latest writes, the loss is the
    fault's, not the protocol's (a single store with no replica), so INV3 stops
    tracking those writes until the guest writes again.
    """
    s = upd(s, corrupt=s.corrupt | {gid})
    ghost, lost = dict(s.ghost), []
    for env, w in s.ghost:
        if w is None or (s.data, s.nvs) == w:
            continue
        copies = [g for g in s.gens if g.env == env and (g.data, g.nvs) == w]
        if any(g.gid == gid for g in copies) and not any(intact(s, g) for g in copies):
            ghost[env] = None
            lost.append(env)
    return upd(s, ghost=tuple(sorted(ghost.items()))), lost


# ---------------------------------------------------------------- reads

def rd_slot(s, i, res):
    v = s.lra[i]
    if v is None:
        return None
    if v[0] == 'U':
        return v[1] if res.get(('lra', i), True) else None
    return v


def authoritative(s, res, cfg):
    cands = [(r, i) for i, r in ((i, rd_slot(s, i, res)) for i in range(len(s.lra))) if r]
    if not cands:
        return None, None
    if cfg.mut('lowest_seq'):
        return min(cands, key=lambda x: x[0].seq)
    if cfg.mut('slot0_first'):
        return cands[0]
    return max(cands, key=lambda x: x[0].seq)


def rd_magic(s, res):
    m = s.magic
    if isinstance(m, tuple):
        return m[1] if res.get('magic', True) else m[2]
    return m


def image_is(s, env):
    return s.hdr == env and all(b == env for b in s.body)


def valid_guest(s, cfg, res):
    """What the bootloader would load from the guest slot, or None."""
    if rd_magic(s, res) != 'E9':
        return None
    if cfg.weak:
        # checksum and SHA skipped (esp_image_format.c:205,225 with a debugger
        # attached) or no appended hash: only magic + header structure checked.
        if s.hdr == 'ERASED':
            return None
        return s.hdr if image_is(s, s.hdr) and s.hdr in ENVS else 'TORNIMG'
    if s.hdr in ENVS and image_is(s, s.hdr):
        return s.hdr
    return None


def resolutions(s, cfg=None):
    items = [('lra', i) for i in range(len(s.lra)) if s.lra[i] is not None and s.lra[i][0] == 'U']
    if isinstance(s.magic, tuple):
        items.append('magic')
    if cfg is not None and cfg.reread and any(k != 'magic' for k in items):
        items.append('reread')      # does this session's re-read expose the torn records?
    for combo in itertools.product((True, False), repeat=len(items)):
        yield dict(zip(items, combo))


# ---------------------------------------------------------------- keyboot

def keyboot(s, cfg, reset, res):
    """reset: 'L' = power-on/EN/chip brown-out/deep-sleep wake (no DDLB) or OnKey held;
              'O' = sw reset, panic, WDTs, core brown-out, USB reset, OnKey not held."""
    if cfg.keyboot in ('B1', 'B1p'):
        r, _ = authoritative(s, res, cfg)
        if r is not None:
            if r.state != 'ACTIVE':
                return 'L'
            if cfg.keyboot == 'B1p' and rd_magic(s, res) != 'E9':
                return 'L'
    if reset == 'L':
        return 'L'
    if cfg.resident and cfg.otadata == 'R':
        return 'R'
    g = valid_guest(s, cfg, res)
    if g:
        return ('G', g)
    if cfg.resident:
        return 'R'          # IDF fallback tries other OTA slots before the test app
    return 'L'              # "Falling back to test app" (log suppressed at ERROR level)


# ---------------------------------------------------------------- ops

class Op:
    __slots__ = ('name', 'ok', 'torn')

    def __init__(self, name, ok, torn=()):
        self.name, self.ok, self.torn = name, ok, tuple(torn)


def disabled_family(m):
    """Values reachable by programming 0x00 over 0xE9 (bits 1,2,4 already 0)."""
    return m in ('00', 'XD') or (isinstance(m, tuple) and m[2] == 'XD')


def op_magic_enable(cfg):
    # NOR programming only clears bits: 0xE9 cannot be re-created over 0x00.
    def ok(s):
        return s if disabled_family(s.magic) else upd(s, magic='E9')

    def torn_x(s):
        return s if disabled_family(s.magic) else upd(s, magic='XE')

    def torn_u(s):
        return s if disabled_family(s.magic) else upd(s, magic=('U', 'E9', 'XE'))
    torn = [torn_x] + ([torn_u] if cfg.unstable else [])
    return Op('magic:=E9', ok, torn)


def op_magic_disable(cfg):
    torn = [lambda s: upd(s, magic='XD')]
    if cfg.unstable:
        torn.append(lambda s: upd(s, magic=('U', 'E9', 'XD')))
    return Op('magic:=00', lambda s: upd(s, magic='00'), torn)


def op_s0_erase():
    # A partially erased sector: rest of sector torn; the magic byte can read
    # anything, including 0xE9 (adversarial).
    return Op('erase-s0', lambda s: upd(s, hdr='ERASED', magic='FF'),
              (lambda s: upd(s, hdr='TORN', magic='XE'),
               lambda s: upd(s, hdr='TORN', magic='E9')))


def op_s0_prog(env, with_magic):
    if with_magic:   # D: whole sector incl. magic; page 0 (with magic) may land first
        return Op(f's0:={env}+E9', lambda s: upd(s, hdr=env, magic='E9'),
                  (lambda s: upd(s, hdr='TORN', magic='E9'),
                   lambda s: upd(s, hdr='TORN', magic='FF')))
    return Op(f's0:={env}(magic FF)', lambda s: upd(s, hdr=env, magic='FF'),
              (lambda s: upd(s, hdr='TORN', magic='FF'),))


def op_body(i, env):
    def ok(s):
        b = list(s.body)
        b[i] = env
        return upd(s, body=tuple(b))

    def torn(s):
        b = list(s.body)
        b[i] = 'TORN'
        return upd(s, body=tuple(b))
    return Op(f'body{i}:={env}', ok, (torn,))


def op_part(part, content):
    return Op(f'{part}:={content}', lambda s: upd(s, **{part: content}),
              (lambda s: upd(s, **{part: 'TORN'}),))


# ---------------------------------------------------------------- Launcher context

class Ctx:
    def __init__(self, s, cfg, res, intent, owner=False):
        self.s, self.cfg, self.res, self.intent = s, cfg, res, intent
        self.owner = owner          # the owner confirmed using a reserve slot (G1c reserve)
        self.R, self.slot = authoritative(s, res, cfg)
        self.seq = self.R.seq if self.R else 0


def pick_slot(ctx):
    """firm='rp': the slot the next record goes to, never the authoritative one.

    Prefer a slot that does not read valid, then the oldest valid record.  With two
    slots (the researched layout) this is always the other slot, as before.
    """
    def key(i):
        r = rd_slot(ctx.s, i, ctx.res)
        return (r is not None, r.seq if r else 0, i)
    return sorted((i for i in range(len(ctx.s.lra)) if i != ctx.slot), key=key)[0]


def torn_seen(ctx, i):
    """reread: this session's re-read exposed slot i as torn (it read both ways).

    Safe by premise 1: a record whose program completed always reads valid, so a
    record that ever reads invalid was never solid.  Mutant reread_any also treats a
    solid record as torn."""
    if not (ctx.cfg.reread and ctx.res.get('reread')):
        return False
    v = ctx.s.lra[i]
    return v is not None and (v[0] == 'U' or ctx.cfg.mut('reread_any'))


def scrub_others(ctx):
    """G1c scrub: erase every non-authoritative slot that holds something but does not
    read valid (it may hold a marginal record with a higher seq), before any record
    is appended.  Always safe: a record whose program completed always reads valid,
    so only torn records are scrubbed.  A real implementation erases every non-blank
    slot that fails its CRC; erasing a truly blank slot changes nothing.

    Packing: only whole sectors can be erased, so a sector other than the
    authoritative one is scrubbed only if every record in it is torn."""
    cfg = ctx.cfg
    if cfg.per_sector > 1:
        own = sector_of(cfg, ctx.slot)
        for k in range(n_sectors(ctx.s, cfg)):
            held = [i for i in sector_slots(cfg, k) if ctx.s.lra[i] is not None]
            if k == own or not held:
                continue
            if cfg.mut('scrub_any_sector') or all(
                    rd_slot(ctx.s, i, ctx.res) is None or torn_seen(ctx, i) for i in held):
                yield Op(f'scrub-sec{k}', lambda s, k=k: erase_sector(s, cfg, k), sector_erase_torn(cfg, k))
        return
    for i in range(len(ctx.s.lra)):
        if i != ctx.slot and ctx.s.lra[i] is not None and (rd_slot(ctx.s, i, ctx.res) is None or torn_seen(ctx, i)):
            yield Op(f'scrub-lra{i}', lambda s, i=i: set_lra(s, i, None), slot_erase_torn(ctx.cfg, i))


def blank_slot(ctx):
    """G1c target: a blank slot other than the authoritative one, or None (the caller
    then stops safely).

    A valid record is never erased to make room: without premise R the protocol cannot
    tell which valid record is the solid one an earlier session acted on (each torn
    copy reads valid on some boots).  Older decisions need no rule of their own:
    collect() removes them after every completed write (a "reclaim superseded
    decisions" rule was tried and never fired; see the README).  Mutant reclaim_valid
    overwrites the oldest valid record instead of stopping.
    """
    cfg, n = ctx.cfg, len(ctx.s.lra)
    others = [i for i in range(n) if i != ctx.slot]
    if cfg.per_sector > 1:
        return blank_entry(ctx)
    # reserve: automatic sessions never append into the last `reserve` slots, and an
    # owner-confirmed session uses one only when no ordinary slot is blank (its own
    # scrub may have freed one).  With pick='first' that was already the order; with
    # rotation, "next after the authoritative slot" could otherwise pick the reserve.
    blanks = [i for i in others if ctx.s.lra[i] is None and i < n - cfg.reserve]
    if not blanks and ((ctx.owner and not cfg.mut('reserve_unused')) or cfg.mut('reserve_auto')):
        blanks = [i for i in others if ctx.s.lra[i] is None]
    if blanks:
        if cfg.pick == 'next':      # the next blank slot after the authoritative one
            return min(blanks, key=lambda i: (i - ctx.slot) % n)
        return blanks[0]
    if ctx.cfg.mut('reclaim_valid'):
        return min(others, key=lambda i: getattr(rd_slot(ctx.s, i, ctx.res), 'seq', -1))
    return None


def blank_entry(ctx):
    """Packing target: a blank entry.

    Without program disturb, prefer the authoritative record's own sector (log
    order), then any other sector.  With disturb, a torn program could degrade every
    record sharing the sector, so only a sector that holds no record at all is
    eligible: in practice one record per sector.  Mutant same_sector_append ignores
    that.  Returns None when nothing is eligible (the caller stops safely)."""
    cfg, lra = ctx.cfg, ctx.s.lra
    own = sector_of(cfg, ctx.slot)
    order = [own] + [k for k in range(n_sectors(ctx.s, cfg)) if k != own]
    for k in order:
        if cfg.disturb and not cfg.mut('same_sector_append') and any(lra[i] is not None for i in sector_slots(cfg, k)):
            continue
        for i in sector_slots(cfg, k):
            if lra[i] is None:
                return i
    return None


def collect(ctx):
    """G1c garbage collection, only after a record has just been programmed completely
    in this session: that record is solid and has the highest seq, so every other
    slot is superseded.  A torn erase leaves an older record marginal (lower seq),
    which a later session scrubs once it reads invalid.  Mutant no_gc skips it.

    Packing: erase every other sector that holds anything.  The new record's own
    sector keeps its older (superseded) entries: they cannot be erased without it."""
    cfg = ctx.cfg
    if cfg.per_sector > 1:
        own = sector_of(cfg, ctx.slot)
        for k in range(n_sectors(ctx.s, cfg)):
            # Mutant gc_own_sector also erases the new record's own sector.
            if (k != own or cfg.mut('gc_own_sector')) and any(ctx.s.lra[i] is not None for i in sector_slots(cfg, k)):
                yield Op(f'gc-sec{k}', lambda s, k=k: erase_sector(s, cfg, k), sector_erase_torn(cfg, k))
        return
    for i in range(len(ctx.s.lra)):
        if i != ctx.slot and ctx.s.lra[i] is not None:
            yield Op(f'gc-lra{i}', lambda s, i=i: set_lra(s, i, None), slot_erase_torn(ctx.cfg, i))


def write_record(ctx, rec, firm=False):
    """Erase a slot not holding the authoritative record, program, read back.

    firm='copy' (G1c): scrub torn slots, append only to a blank slot (stop safely if
    there is none), and garbage-collect the older slots once the program completed.
    firm=True: a G1c copy of the authoritative record (same decision, seq+1), not a
    new decision, so INV4 (a decision-time check) does not apply; G3c handles rot.
    """
    cfg = ctx.cfg
    seq = ctx.seq + 1
    if cfg.per_sector > 1 and not cfg.mut('pack_seq_readable'):
        # Packing orders records by log position.  A torn entry that shares a sector
        # with valid records cannot be scrubbed, so it may still read valid later: a
        # new entry must order after every occupied entry, readable or not.  Mutant
        # pack_seq_readable keeps G1c's "authoritative seq + 1", which can tie.
        seq = max([ctx.seq] + [(v[1] if v[0] == 'U' else v).seq for v in ctx.s.lra if v is not None]) + 1
    r = rec._replace(seq=seq, store_seq=ctx.s.sdseq)
    if not firm and r.state == 'STAGING' and r.tgt != r.env and r.gen in ctx.s.corrupt:
        # INV4: once STAGING(E@g'->T) is durable, E's data may be overwritten, so the
        # recorded copy must be readable *now* (checked here, at decision time).  A
        # rollback record (T == E) overwrites nothing of E's.
        raise ModelViolation(f'INV4:staging-references-unreadable-generation-of-{r.env}')
    if cfg.firm == 'copy':
        if not cfg.mut('copy_no_scrub'):
            yield from scrub_others(ctx)
        slot = blank_slot(ctx)
        if slot is None:
            raise SafeStop('wait:no-blank-record-slot')
    else:
        slot = pick_slot(ctx)
    if cfg.per_sector == 1:
        yield Op(f'erase-lra{slot}', lambda s: set_lra(s, slot, None), slot_erase_torn(cfg, slot))
    elif all(ctx.s.lra[i] is None for i in sector_slots(cfg, sector_of(cfg, slot))):
        # Packing: erase a sector before its first entry (entries cannot be erased alone).
        k = sector_of(cfg, slot)
        yield Op(f'erase-sec{k}', lambda s: erase_sector(s, cfg, k), sector_erase_torn(cfg, k))
    torn = [lambda s: set_lra(s, slot, None)]
    if cfg.unstable:
        torn.append(lambda s: set_lra(s, slot, ('U', r)))
        if cfg.disturb and cfg.per_sector > 1:
            torn.append(lambda s: disturb_sector(set_lra(s, slot, None), cfg, slot))
            torn.append(lambda s: disturb_sector(set_lra(s, slot, ('U', r)), cfg, slot))
    yield Op(f'prog-lra{slot}:{r.state}{r.env or ""}->{r.tgt or ""}', lambda s: set_lra(s, slot, r), torn)
    ctx.slot, ctx.seq, ctx.R = slot, r.seq, r
    if cfg.firm == 'copy' and not cfg.mut('no_gc'):
        yield from collect(ctx)


def repersist(ctx):
    """Guard G1 (RP).  Default: re-program the authoritative record in place
    (NOR program only clears bits, so re-programming identical bytes strengthens
    marginal cells and never destroys the other slot).  Mutant rp_other_slot:
    copy it to the other slot with seq+1 (erases the only stable copy).

    firm='copy' (G1c, designing out premise R): never re-program a written record.
    Scrub, then append a copy (seq+1) to a slot that is neither the authoritative nor
    the fallback record's.  A torn copy leaves the authoritative record exactly as it
    was, and nothing has acted on it yet in this session.  Mutant no_RP drops it."""
    if ctx.cfg.mut('no_RP'):
        return
    if ctx.cfg.firm == 'copy':
        yield from write_record(ctx, ctx.R, firm=True)
        return
    if ctx.cfg.mut('rp_other_slot'):
        yield from write_record(ctx, ctx.R)
        return
    slot, r = ctx.slot, ctx.R
    torn = []
    if ctx.cfg.reprogram_torn in ('marginal', 'invalid'):
        # GD25Q64C datasheet: "data corruption may happen" if a program is cut short;
        # it says nothing about re-programming identical bytes, so do not assume an
        # interrupted re-program leaves the slot solid.
        torn.append(lambda s: set_lra(s, slot, ('U', r)))
    if ctx.cfg.reprogram_torn == 'invalid':
        torn.append(lambda s: set_lra(s, slot, None))
    yield Op(f'reprog-lra{slot}', lambda s: set_lra(s, slot, r), torn)
    # G1b scrub: the other slot did not read valid, but may hold a marginal *newer*
    # record that could read valid on a later boot.  Erase it before acting.
    for other in range(len(ctx.s.lra)):
        if other == slot or ctx.cfg.mut('no_scrub'):
            continue
        if ctx.s.lra[other] is not None and rd_slot(ctx.s, other, ctx.res) is None:
            yield Op(f'scrub-lra{other}', lambda s, o=other: set_lra(s, o, None), slot_erase_torn(ctx.cfg, other))


def find_committed(s, env, live, cfg=None):
    """A committed, still-readable generation of `env` equal to its live data.

    Existence is not integrity: an unreadable capture is never reused (in P this
    means P4 verifies a reused generation end to end, not just its manifest hash).
    Mutant reuse_unreadable restores the original behaviour.
    """
    for g in sorted(s.gens, key=repr):
        if g.env == env and (g.data, g.nvs) == live:
            if intact(s, g) or (cfg is not None and cfg.mut('reuse_unreadable')):
                return g
    return None


def capture(ctx, env, parent):
    """Flash -> SD generation file (verified), then atomic head-pointer commit."""
    s = ctx.s
    if not s.sdp:
        return None
    gid = ('g', s.ver)
    newgen = Gen(gid, env, s.data, s.nvs, parent)
    yield Op('sd-file', lambda s: upd(s, ver=s.ver + 1), (lambda s: upd(s, ver=s.ver + 1),))

    def commit(s):
        heads = dict(s.heads)
        heads[env] = gid
        return upd(s, gens=s.gens | {newgen}, heads=tuple(sorted(heads.items())), sdseq=s.sdseq + 1)
    yield Op('sd-commit', commit)
    return gid


def precheck(ctx, tgt):
    s = ctx.s
    if not s.sdp:
        return 'refused:no-sd'
    h = head(s, tgt)
    if (h is None or h in s.corrupt) and not ctx.cfg.mut('no_precheck'):
        return 'refused:target-unavailable'
    return None


def target_gen(ctx, tgen):
    g = gen_by_id(ctx.s, tgen)
    if g is None or tgen in ctx.s.corrupt:
        return None
    return g


def source(ctx, gid):
    """G5' (2026-12-01 hardening): a generation is needed only for units that differ.

    If its file is unreadable but every data unit in flash already matches its
    manifest hashes, nothing has to be read, so staging can still complete.  Mutant
    strict_source restores the researched rule (an unreadable file always blocks).
    """
    g = target_gen(ctx, gid)
    if g is not None:
        return g
    g = gen_by_id(ctx.s, gid)
    if (g is not None and (ctx.s.data, ctx.s.nvs) == (g.data, g.nvs)
            and not ctx.cfg.mut('strict_source') and not ctx.cfg.mut('noskip')):
        return g
    return None


# ---------------------------------------------------------------- protocol P

def session_P(ctx):
    cfg, R = ctx.cfg, ctx.R
    if R is None:
        return 'recovery:no-record'
    s = ctx.s
    m = rd_magic(s, ctx.res)
    if R.state == 'ACTIVE':
        if m == 'E9' and image_is(s, R.env):
            if ctx.intent == R.env:
                return 'stable'
            if cfg.weak and not cfg.mut('no_weak_refuse'):
                return 'refused:weak-validation'
            pre = precheck(ctx, ctx.intent)
            if pre:
                return pre
            yield from write_record(ctx, Rec(0, 'LEAVING', R.env, R.gen, ctx.intent, None, 0))
            return (yield from leave_P(ctx))
        yield from repersist(ctx)
        if image_is(ctx.s, R.env) and disabled_family(ctx.s.magic):
            # ACTIVE but invalidated (only reachable if a LEAVING record was lost):
            # data untouched, so re-enable by rewriting sector 0 from the LRA stash.
            yield op_s0_erase()
            yield op_s0_prog(R.env, with_magic=False)
            yield op_magic_enable(cfg)
            return 'reenabled'
        if image_is(ctx.s, R.env):          # committed, enable pending (magic not E9)
            if cfg.mut('restage_in_active'):
                g = gen_by_id(ctx.s, R.gen)
                if g and (ctx.s.data, ctx.s.nvs) != (g.data, g.nvs):
                    if not ctx.s.sdp:
                        return 'wait-sd'
                    yield op_part('data', g.data)
                    yield op_part('nvs', g.nvs)
            yield op_magic_enable(cfg)
            return 'enabled'
        return 'recovery:active-image-damaged'
    if R.state == 'LEAVING':
        yield from repersist(ctx)
        return (yield from leave_P(ctx))
    if R.state == 'STAGING':
        yield from repersist(ctx)
        return (yield from stage_P(ctx))
    return 'recovery:unknown-state'


def leave_P(ctx):
    cfg, R = ctx.cfg, ctx.R
    A, B = R.env, R.tgt
    # G3a: make the outgoing image unbootable *before* capturing its final data.
    # Re-programming 0x00 is idempotent and stabilises a marginal earlier attempt.
    if not cfg.mut('no_invalidate') and ctx.s.magic != '00':
        yield op_magic_disable(cfg)
    if not ctx.s.sdp:
        return 'wait-sd'
    live = (ctx.s.data, ctx.s.nvs)
    if cfg.mut('stale_capture'):
        g = gen_by_id(ctx.s, head(ctx.s, A))      # trust newest capture, no live check
    else:
        g = find_committed(ctx.s, A, live, cfg)     # G3b: g' must equal live content and be readable
    if g is None:
        gid = yield from capture(ctx, A, R.gen)
        if gid is None:
            return 'wait-sd'
    else:
        gid = g.gid
    yield from write_record(ctx, Rec(0, 'STAGING', A, gid, B, head(ctx.s, B), 0))
    return (yield from stage_P(ctx))


def stage_P(ctx):
    cfg, R = ctx.cfg, ctx.R
    if not ctx.s.sdp:
        return 'wait-sd'
    out_g = gen_by_id(ctx.s, R.gen)
    if (R.tgt != R.env and out_g is not None and R.gen in ctx.s.corrupt
            and (ctx.s.data, ctx.s.nvs) == (out_g.data, out_g.nvs) and not cfg.mut('no_reverify')):
        # G3c (2026-12-01 hardening): before staging can overwrite the outgoing data,
        # re-verify g'.  If it became unreadable while the data is still live,
        # capture again and re-point STAGING; otherwise the live data is the only copy.
        gid = yield from capture(ctx, R.env, R.gen)
        if gid is None:
            return 'wait-sd'
        yield from write_record(ctx, Rec(0, 'STAGING', R.env, gid, R.tgt, R.tgt_gen, 0))
        R = ctx.R
    g = source(ctx, R.tgt_gen)
    if g is None:
        if cfg.mut('fresh_on_missing'):
            g = Gen(None, R.tgt, ('fresh', R.tgt), ('fresh', R.tgt), None)
        elif (R.env, R.gen) == (R.tgt, R.tgt_gen):
            return 'recovery:rollback-source-unavailable'
        else:   # rollback by roll-forward to the captured outgoing generation
            yield from write_record(ctx, Rec(0, 'STAGING', R.env, R.gen, R.env, R.gen, 0))
            R = ctx.R
            g = source(ctx, R.tgt_gen)
            if g is None:
                return 'recovery:rollback-source-unavailable'
    tgt = R.tgt
    late_header = cfg.mut('enable_before_commit')
    noskip = cfg.mut('noskip')
    if late_header:
        if not (ctx.s.hdr == 'ERASED' and ctx.s.magic == 'FF') or noskip:
            yield op_s0_erase()
    elif not (ctx.s.hdr == tgt and ctx.s.magic == 'FF') or noskip:
        yield op_s0_erase()
        yield op_s0_prog(tgt, with_magic=False)
    trust_torn = cfg.mut('skip_unverified')     # mutant: a progress marker says "written"
    for i in range(cfg.nb):
        cur = ctx.s.body[i]
        if (cur == tgt or (trust_torn and cur == 'TORN')) and not noskip:   # G4
            continue
        yield op_body(i, tgt)
    for part in ('data', 'nvs'):
        want, cur = getattr(g, part), getattr(ctx.s, part)
        if (cur == want or (trust_torn and cur == 'TORN')) and not noskip:
            continue
        yield op_part(part, want)
    if late_header:
        yield op_s0_prog(tgt, with_magic=True)    # mutant: image bootable before commit
        yield from write_record(ctx, Rec(0, 'ACTIVE', tgt, g.gid, None, None, 0))
        return 'switched'
    yield from write_record(ctx, Rec(0, 'ACTIVE', tgt, g.gid, None, None, 0))   # COMMIT
    yield op_magic_enable(cfg)                                                  # enable last
    return 'switched'


# ---------------------------------------------------------------- protocol D (design 2026-11-30)

def session_D(ctx):
    cfg, R = ctx.cfg, ctx.R
    if R is None:
        return 'recovery:no-record'
    s = ctx.s
    if cfg.store_seq_rule and R.store_seq < s.sdseq:
        return 'recovery:store-seq<sd (2.8 full-image-restore rule)'
    vg = valid_guest(s, cfg, ctx.res)
    if cfg.mut('d_rp') and not (R.state == 'ACTIVE' and vg == R.env):
        yield from repersist(ctx)
    if R.state == 'ACTIVE':
        if vg == R.env:
            if ctx.intent == R.env:
                return 'stable'
            pre = precheck(ctx, ctx.intent)
            if pre:
                return pre
            live = (s.data, s.nvs)
            g = find_committed(s, R.env, live, cfg)                # step 1 skip-if-unchanged
            gid = g.gid if g else (yield from capture(ctx, R.env, R.gen))
            if gid is None:
                return 'wait-sd'
            yield from write_record(ctx, Rec(0, 'STAGING', R.env, gid, ctx.intent,
                                             head(ctx.s, ctx.intent), 0))   # step 2
            return (yield from stage_D(ctx))
        return 'recovery:active-image-invalid'
    if R.state == 'STAGING':
        if vg == R.env and cfg.keyboot == 'stock':
            g = gen_by_id(s, R.gen)                                # "A may have run"
            if g is None or (s.data, s.nvs) != (g.data, g.nvs):
                yield from write_record(ctx, Rec(0, 'ACTIVE', R.env, R.gen, None, None, 0))
                return 'back-to-active'
        return (yield from stage_D(ctx))
    if R.state == 'STAGED':                                        # roll forward 10-12
        if vg != R.tgt:
            if not ctx.s.sdp:
                return 'wait-sd'
            yield op_s0_erase()
            yield op_s0_prog(R.tgt, with_magic=True)
        yield from write_record(ctx, Rec(0, 'ACTIVE', R.tgt, R.tgt_gen, None, None, 0))
        return 'switched'
    return 'recovery:unknown-state'


def stage_D(ctx):
    cfg, R = ctx.cfg, ctx.R
    if not ctx.s.sdp:
        return 'wait-sd'
    g = target_gen(ctx, R.tgt_gen)
    if g is None:
        if (R.env, R.gen) == (R.tgt, R.tgt_gen):
            return 'recovery:rollback-source-unavailable'
        yield from write_record(ctx, Rec(0, 'STAGING', R.env, R.gen, R.env, R.gen, 0))
        R = ctx.R
        g = target_gen(ctx, R.tgt_gen)
        if g is None:
            return 'recovery:rollback-source-unavailable'
    tgt = R.tgt
    yield op_s0_erase()                                            # step 3 (restart here)
    for i in range(cfg.nb):
        yield op_body(i, tgt)                                      # step 5
    yield op_part('data', g.data)                                  # step 6
    yield op_part('nvs', g.nvs)                                    # step 7
    yield from write_record(ctx, Rec(0, 'STAGED', R.env, R.gen, tgt, g.gid, 0))   # step 9
    yield op_s0_prog(tgt, with_magic=True)                         # step 10
    yield from write_record(ctx, Rec(0, 'ACTIVE', tgt, g.gid, None, None, 0))     # step 12
    return 'switched'


# ---------------------------------------------------------------- harness

def run_session(s, cfg, res, intent, max_ops=400, owner=False):
    ctx = Ctx(s, cfg, res, intent, owner)
    gen = (session_P if cfg.proto == 'P' else session_D)(ctx)
    trace = []
    try:
        op = next(gen)
        while True:
            trace.append((ctx.s, op))
            ctx.s = op.ok(ctx.s)
            if len(trace) > max_ops:
                return trace, ctx.s, 'error:runaway'
            op = gen.send(None)
    except StopIteration as e:
        return trace, ctx.s, e.value
    except ModelViolation as e:
        return trace, ctx.s, f'error:{e}'
    except SafeStop as e:
        return trace, ctx.s, str(e)


def check_inv3(s):
    for env, w in s.ghost:
        if w is None or (s.data, s.nvs) == w:
            continue
        copies = [g for g in s.gens if g.env == env and (g.data, g.nvs) == w]
        if any(intact(s, g) for g in copies):
            continue
        if copies:
            return f'INV3:writes-of-{env}-only-in-unreadable-generation'
        return f'INV3:lost-writes-of-{env}'
    return None


def rot_choices(s, cfg, intent):
    """Generations a fault may make unreadable at this crash point."""
    out = []
    if cfg.corrupt_mid and intent and head(s, intent) and head(s, intent) not in s.corrupt:
        out.append((head(s, intent), ' +target-gen-corrupted'))
    if cfg.gen_rot and len(s.corrupt) < cfg.gen_rot:
        for g in sorted(s.gens, key=repr):
            if intact(s, g) and all(g.gid != gid for gid, _t in out):
                out.append((g.gid, f' +gen-{g.gid[1]}-unreadable'))
    return out


def guest_run(s, cfg, res, env, obs):
    if env == 'TORNIMG':
        return None, 'INV1:torn-image-executed'
    if not (lineage(s.data, env) and lineage(s.nvs, env)):
        return None, f'INV1:{env}-ran-on-wrong-or-torn-data'
    r, _ = authoritative(s, res, cfg)
    ok_states = ('ACTIVE', 'LEAVING') if cfg.proto == 'P' else ('ACTIVE',)
    if not (r and r.state in ok_states and (r.env == env)):
        tag = f'{r.state if r else "none"}'
        if cfg.proto == 'P':
            return None, f'INV2:{env}-ran-while-record-{tag}'
        obs[f'D:{env}-ran-while-record-{tag}'] += 1
    v = s.ver
    d = (env, v)
    ghost = dict(s.ghost)
    ghost[env] = (d, d)
    return upd(s, data=d, nvs=d, ver=v + 1, ghost=tuple(sorted(ghost.items()))), None


def resident_run(s, cfg, res):
    r, _ = authoritative(s, res, cfg)
    stable = r and r.state == 'ACTIVE' and valid_guest(s, cfg, res) == r.env
    if not stable:
        return f'INVR:resident-ran-mid-transaction(record={r.state if r else None})'
    return None


def check_stopped(s, cfg, obs):
    """Invariants for every boot out of a state Launcher stopped in (G1c wait)."""
    for reset in ('L', 'O'):
        for res in resolutions(s, cfg):
            tgt = keyboot(s, cfg, reset, res)
            if tgt == 'R':
                v = resident_run(s, cfg, res)
            elif tgt != 'L':
                v = guest_run(s, cfg, res, tgt[1], obs)[1]
            else:
                v = None
            if v:
                return v
    return None


def stable_for(s, cfg, env, res=None):
    res = res or {}
    r, _ = authoritative(s, res, cfg)
    return r is not None and r.state == 'ACTIVE' and r.env == env and valid_guest(s, cfg, res) == env


def explore(cfg, intents=('B', 'A'), depth=2, max_nodes=3_000_000, stop_first=True, s0=None, mode='L'):
    """Exhaustive DFS over fault schedules with up to `depth` faults.

    s0, mode: start from a given state instead of initial_state(cfg), booted by
    Launcher ('L') or by any reset ('O', as after a fault).  Used to search out of a
    stopped record store (owner-assisted recovery) without first spending the faults
    that fill it."""
    s0 = initial_state(cfg) if s0 is None else s0
    stack = [(s0, 0, depth, mode, ())]
    seen = set()
    outcomes, obs = Counter(), Counter()
    first = {}
    nodes = 0

    def violation(v, tr):
        outcomes[v] += 1
        if v not in first:
            first[v] = tr

    while stack:
        s, ii, d, mode, tr = stack.pop()
        key = (s, ii, d, mode)
        if key in seen:
            continue
        seen.add(key)
        nodes += 1
        if nodes > max_nodes:
            outcomes['error:node-limit'] += 1
            break
        if stop_first and first:
            break
        v = check_inv3(s)
        if v:
            violation(v, tr)
            continue
        for reset in (('L',) if mode in ('L', 'Own') else ('L', 'O')):
            for res in resolutions(s, cfg):
                tgt = keyboot(s, cfg, reset, res)
                rtag = f'reset={reset}' + (f' res={res}' if res else '')
                if tgt == 'R':
                    v = resident_run(s, cfg, res)
                    if v:
                        violation(v, tr + (rtag + ' -> resident',))
                    else:
                        stack.append((s, ii, d, 'L', tr + (rtag + ' -> resident',)))
                    continue
                if tgt != 'L':
                    s2, v = guest_run(s, cfg, res, tgt[1], obs)
                    if v:
                        violation(v, tr + (rtag + f' -> guest {tgt[1]}',))
                    else:
                        stack.append((s2, ii, d, 'L', tr + (rtag + f' -> guest {tgt[1]} wrote',)))
                    continue
                sd_variants = (False, True) if (cfg.sd_faults and d > 0) else (False,)
                for sd_out in sd_variants:
                    s_in = upd(s, sdp=False) if sd_out else s
                    owner = mode == 'Own'
                    if owner:
                        trace, s_end, status = run_session(s_in, cfg, res, intents[ii], owner=True)
                    else:
                        trace, s_end, status = run_session(s_in, cfg, res, intents[ii])
                    ltag = rtag + (' -> Launcher (owner-confirmed reserve)' if owner else ' -> Launcher') + (' [SD absent]' if sd_out else '')
                    if d > 0:
                        for i, (sb, op) in enumerate(trace):
                            variants = [('crash-before', None)] + [(f'torn#{k}', f) for k, f in enumerate(op.torn)]
                            for vname, f in variants:
                                s2 = sb if f is None else f(sb)
                                if sd_out:
                                    s2 = upd(s2, sdp=True)
                                step = f'{ltag}: ops[{i}] {op.name} {vname}'
                                stack.append((s2, ii, d - 1, 'O', tr + (step,)))
                                for gid, tag in rot_choices(s2, cfg, intents[ii]):
                                    s3, lost = rot(s2, gid)
                                    if lost:
                                        obs['media-loss-injected'] += 1
                                    stack.append((s3, ii, d - 1, 'O', tr + (step + tag,)))
                    if sd_out:
                        if d > 0:
                            stack.append((upd(s_end, sdp=True), ii, d - 1, 'O', tr + (ltag + f' => {status}',)))
                        continue
                    step = ltag + ' => ' + str(status)
                    if status.startswith('error'):
                        violation(status, tr + (step,))
                        continue
                    if stable_for(s_end, cfg, intents[ii], res):
                        # Launcher restarts into the guest (sw reset -> otadata), which is used normally.
                        s2, v = guest_run(s_end, cfg, res, intents[ii], obs)
                        if v:
                            violation(v, tr + (step, 'normal use'))
                            continue
                        v = check_inv3(s2)
                        if v:
                            violation(v, tr + (step, 'normal use'))
                            continue
                        if ii + 1 < len(intents):
                            stack.append((s2, ii + 1, d, 'L', tr + (step, f'{intents[ii]} used; user asks for {intents[ii + 1]}')))
                        else:
                            outcomes['converged'] += 1
                        continue
                    if status.startswith('wait:') and cfg.reserve and not owner:
                        # Owner checkpoint (G1c reserve): the automatic protocol stopped.
                        # Check every later boot, then let the owner confirm a session
                        # that may use the reserve slots (and retry if flash changed).
                        outcomes['owner-checkpoint'] += 1
                        v = check_stopped(s_end, cfg, obs)
                        if v:
                            violation(v, tr + (step, 'later boot'))
                        stack.append((s_end, ii, d, 'Own', tr + (step, 'owner confirms a reserve slot')))
                        if s_end != s:
                            stack.append((s_end, ii, d, 'L', tr + (step,)))
                        continue
                    if status.startswith('refused') or status.startswith('recovery') or status.startswith('wait'):
                        r, _ = authoritative(s_end, res, cfg)
                        safe = (r is not None and r.state == 'ACTIVE' and valid_guest(s_end, cfg, res) == r.env)
                        outcomes[('safe-stop:' if safe else 'STUCK:') + status] += 1
                        if not safe and status.startswith(('recovery', 'wait')):
                            first.setdefault('STUCK:' + status, tr + (step,))
                        if status.startswith('wait:'):
                            # G1c stop: the device stays in this state.  Check what any
                            # later reset would boot, and retry Launcher if the stopped
                            # session made progress (it scrubbed a slot).
                            v = check_stopped(s_end, cfg, obs)
                            if v:
                                violation(v, tr + (step, 'later boot'))
                            if s_end != s:
                                stack.append((s_end, ii, d, 'L', tr + (step,)))
                        continue
                    if s_end == s:
                        outcomes['STUCK:no-progress:' + status] += 1
                        continue
                    stack.append((s_end, ii, d, 'L', tr + (step,)))
    return outcomes, obs, first, nodes


# ---------------------------------------------------------------- livelock

def livelock(cfg, k, max_sessions=400):
    """Power is cut after every k ops of each Launcher session (always a power-on reset)."""
    s = initial_state(cfg)
    res = {}
    intent = 'B'
    for n in range(1, max_sessions + 1):
        trace, s_end, status = run_session(s, cfg, res, intent)
        if len(trace) <= k:
            return n if stable_for(s_end, cfg, intent) else None
        s = trace[k][0]
    return None


# ---------------------------------------------------------------- random deep runs

def random_runs(cfg, n_runs, max_faults, seed=1):
    rng = random.Random(seed)
    bad = Counter()
    example = {}
    for run in range(n_runs):
        s = initial_state(cfg)
        obs = Counter()
        intents = [rng.choice(ENVS) for _ in range(4)]
        ii, faults, tr = 0, 0, []
        mode = 'L'
        owner = False
        for _step in range(200):
            v = check_inv3(s)
            if v:
                bad[v] += 1
                example.setdefault(v, (run, tr[-12:]))
                break
            reset = 'L' if mode == 'L' else rng.choice('LO')
            res = rng.choice(list(resolutions(s, cfg)))
            tgt = keyboot(s, cfg, reset, res)
            if tgt == 'R':
                v = resident_run(s, cfg, res)
                if v:
                    bad[v] += 1
                    example.setdefault(v, (run, tr[-12:]))
                    break
                mode = 'L'
                continue
            if tgt != 'L':
                s2, v = guest_run(s, cfg, res, tgt[1], obs)
                if v:
                    bad[v] += 1
                    example.setdefault(v, (run, tr[-12:]))
                    break
                tr.append(f'{reset} -> guest {tgt[1]} wrote')
                s, mode = s2, 'L'
                continue
            sd_out = cfg.sd_faults and faults < max_faults and rng.random() < 0.05
            s_in = upd(s, sdp=False) if sd_out else s
            if owner:
                trace, s_end, status = run_session(s_in, cfg, res, intents[ii], owner=True)
                bad['owner-confirmed'] += 1
                owner = False
            else:
                trace, s_end, status = run_session(s_in, cfg, res, intents[ii])
            if faults < max_faults and trace and rng.random() < 0.7:
                i = rng.randrange(len(trace))
                sb, op = trace[i]
                choices = [None] + list(op.torn)
                f = rng.choice(choices)
                s = sb if f is None else f(sb)
                if (cfg.corrupt_mid or cfg.gen_rot) and rng.random() < 0.1:
                    choices = rot_choices(s, cfg, intents[ii])
                    if choices:
                        pick = choices[0] if len(choices) == 1 else rng.choice(choices)
                        s, _lost = rot(s, pick[0])
                s = upd(s, sdp=True)
                faults += 1
                mode = 'O'
                tr.append(f'{reset} Launcher ops[{i}] {op.name} {"before" if f is None else "torn"}')
                continue
            s = upd(s_end, sdp=True)
            tr.append(f'{reset} Launcher => {status}')
            if status.startswith('error'):
                bad[status] += 1
                example.setdefault(status, (run, tr[-12:]))
                break
            if stable_for(s, cfg, intents[ii]):
                s, v = guest_run(s, cfg, {}, intents[ii], obs)
                if v:
                    bad[v] += 1
                    break
                ii += 1
                mode = 'L'
                if ii == len(intents):
                    bad['ok'] += 1
                    break
            elif status.startswith('refused') or status.startswith('recovery'):
                bad['stop:' + status] += 1
                break
            else:
                mode = 'L'
                if status.startswith('wait:') and cfg.reserve:
                    owner = True      # the owner confirms a reserve-slot session
        else:
            bad['did-not-converge'] += 1
    return bad, example


# ---------------------------------------------------------------- CLI

def fmt(outcomes):
    return ', '.join(f'{k}={v}' for k, v in sorted(outcomes.items(), key=lambda x: str(x[0])))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--suite', default='all',
                    choices=['all', 'baseline', 'mutants', 'livelock', 'random', 'keyboot', 'hardening'])
    ap.add_argument('--depth', type=int, default=2)
    ap.add_argument('--random-runs', type=int, default=20000)
    args = ap.parse_args()
    if args.suite in ('all', 'baseline'):
        print('== baseline exhaustive (depth faults =', args.depth, ')')
        for cfg in (Cfg('D'), Cfg('D', store_seq_rule=True), Cfg('D', weak=True),
                    Cfg('P'), Cfg('P', corrupt_mid=True), Cfg('P', gen_corrupt=True),
                    Cfg('P', weak=True), Cfg('P', weak=True, mutants=['no_weak_refuse'])):
            out, obs, first, nodes = explore(cfg, depth=args.depth, stop_first=False)
            print(f'{cfg}: nodes={nodes} {fmt(out)}')
            if obs:
                print('   observations:', fmt(obs))
            for v, tr in sorted(first.items()):
                print(f'   first {v}:')
                for t in tr:
                    print('      ', t)
    if args.suite in ('all', 'keyboot'):
        print('== resident / keyboot matrix (depth', args.depth, ')')
        for proto in ('D', 'P'):
            for kb in ('stock', 'B1', 'B1p'):
                for ota in ('G', 'R'):
                    cfg = Cfg(proto, keyboot=kb, resident=True, otadata=ota)
                    out, obs, first, nodes = explore(cfg, depth=args.depth, stop_first=True)
                    v = sorted(k for k in first)
                    print(f'{cfg}: nodes={nodes} violations={v or "none"}')
                    for k in v[:1]:
                        for t in first[k]:
                            print('      ', t)
    if args.suite in ('all', 'mutants'):
        print('== targeted mutants of P (each guard removed; expect a violation)')
        cases = [
            ('no_RP', Cfg('P', mutants=['no_RP'])),
            ('rp_other_slot', Cfg('P', mutants=['rp_other_slot'])),
            ('enable_before_commit', Cfg('P', mutants=['enable_before_commit'])),
            ('no_invalidate', Cfg('P', mutants=['no_invalidate'])),
            ('stale_capture', Cfg('P', mutants=['stale_capture'])),
            ('skip_unverified', Cfg('P', mutants=['skip_unverified'])),
            ('restage_in_active', Cfg('P', mutants=['restage_in_active'])),
            ('lowest_seq', Cfg('P', mutants=['lowest_seq'])),
            ('slot0_first', Cfg('P', mutants=['slot0_first'])),
            ('no_precheck+fresh_on_missing', Cfg('P', gen_corrupt=True, mutants=['no_precheck', 'fresh_on_missing'])),
            ('fresh_on_missing (mid-switch loss)', Cfg('P', corrupt_mid=True, mutants=['fresh_on_missing'])),
            ('no_weak_refuse', Cfg('P', weak=True, mutants=['no_weak_refuse'])),
            ('B1 instead of B1p (resident)', Cfg('P', keyboot='B1', resident=True)),
            ('noskip (alone: equivalent while scrub present)', Cfg('P', mutants=['noskip'])),
            ('no_scrub (alone: equivalent while verified-skip present)', Cfg('P', mutants=['no_scrub'])),
            ('no_scrub+noskip', Cfg('P', mutants=['no_scrub', 'noskip'])),
            ('rp_other_slot+no_scrub', Cfg('P', mutants=['rp_other_slot', 'no_scrub'])),
            # 2026-12-01 hardening guards (killed only once generations can become unreadable)
            ('reuse_unreadable (gen_rot=1)', Cfg('P', gen_rot=1, mutants=['reuse_unreadable'])),
            ('strict_source (gen_rot=1)', Cfg('P', gen_rot=1, mutants=['strict_source'])),
            ('no_reverify (gen_rot=1)', Cfg('P', gen_rot=1, mutants=['no_reverify'])),
        ]
        for name, cfg in cases:
            found = None
            for d in range(1, args.depth + 2):
                out, obs, first, nodes = explore(cfg, depth=d, stop_first=True)
                bad = sorted(k for k in first if not k.startswith('STUCK'))
                stuck = sorted(k for k in first if k.startswith('STUCK'))
                if bad or stuck:
                    found = (d, bad or stuck, first[(bad or stuck)[0]], nodes)
                    break
            if found:
                d, v, tr, nodes = found
                print(f'[KILLED] {name}: depth={d} {v[0]} (nodes={nodes})')
                for t in tr:
                    print('      ', t)
            else:
                print(f'[survived] {name}: no violation up to depth {args.depth + 1}')
    if args.suite in ('all', 'hardening'):
        print('== 2026-12-01 hardening: stricter fault assumptions (depth', args.depth, ')')
        researched = ['reuse_unreadable', 'strict_source', 'no_reverify']
        for label, cfg in (
                ('P as researched, target corrupted mid-switch', Cfg('P', corrupt_mid=True, mutants=researched)),
                ('P as researched, 1 unreadable generation', Cfg('P', gen_rot=1, mutants=researched)),
                ('P hardened, target corrupted mid-switch', Cfg('P', corrupt_mid=True)),
                ('P hardened, 1 unreadable generation', Cfg('P', gen_rot=1)),
                ('P hardened, 2 unreadable generations', Cfg('P', gen_rot=2)),
                ('P, torn record-slot erases', Cfg('P', erase_torn=True)),
                ('P hardened profile (torn erases + 1 unreadable generation)', Cfg('P', erase_torn=True, gen_rot=1)),
                ('P without premise R (torn re-program -> marginal)', Cfg('P', reprogram_torn='marginal')),
                ('P without premise R (torn re-program -> invalid)', Cfg('P', reprogram_torn='invalid'))):
            out, obs, first, nodes = explore(cfg, depth=args.depth, stop_first=False)
            print(f'{label} | {cfg}: nodes={nodes} {fmt(out)}')
            for v, tr in sorted(first.items()):
                print(f'   first {v}:')
                for t in tr:
                    print('      ', t)
    if args.suite in ('all', 'livelock'):
        print('== livelock: power cut after every k ops; sessions to converge (None = never)')
        for nb in (2, 8, 32):
            for proto in ('D', 'P'):
                row = []
                for k in (2, 3, 4, 6, 8, 12, 16, 24, 48):
                    row.append(f'k={k}:{livelock(Cfg(proto, nb=nb, unstable=False), k)}')
                print(f'nb={nb:2d} {proto}: ' + ' '.join(row))
    if args.suite in ('all', 'random'):
        print('== random deep runs (up to 8 faults, 4 intents each)')
        for cfg in (Cfg('D'), Cfg('P'), Cfg('P', corrupt_mid=True), Cfg('P', keyboot='B1p', resident=True)):
            bad, ex = random_runs(cfg, args.random_runs, 8)
            print(f'{cfg}: {fmt(bad)}')
            for v, (run, tr) in sorted(ex.items()):
                print(f'   example {v} (run {run}):')
                for t in tr:
                    print('      ', t)


if __name__ == '__main__':
    sys.exit(main())
