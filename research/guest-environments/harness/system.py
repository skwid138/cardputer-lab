"""Byte-level executable research model of protocol P with G1c record firming.

RESEARCH ONLY.  Not product code, not a mandated implementation, never a cardlab
dependency.  It is a second, independent rendering of the protocol the abstract
model (`models/txn_model.py`) describes, written so that **every decision reads
bytes** from a synthetic flash (`nor.Flash`) and SD store (`sdcard.SD`), the way an
implementation would.  Where the abstract model decides from state an
implementation cannot observe (for example "this slot holds something" for a slot
that reads 0xFF, or "the magic byte is not solid 0x00"), the choice is a named
`Policy` option:

  'oracle'  reproduce the abstract model by peeking at ground truth (charge levels);
            used only for differential testing against `txn_model.py`;
  others    implementable rules (see Policy).

The switch protocol follows `session_P` / `leave_P` / `stage_P` and G1c's
`write_record` / `scrub_others` / `blank_slot` / `collect` in `txn_model.py`
(2026-12-01 slot-study revision), with the same op names, so traces can be compared.
Not covered: residents, B1/B1' keyboots, weak-validation mode, design D, packing,
re-read scrub, and every abstract mutant except the few named in Policy.mutants.

Invariants (as in the abstract model, plus one):
  INV1   a guest only executes a valid image on data of its own lineage (as read)
  INV1w  (new) ... and none of those cells is marginal (could read otherwise later)
  INV2   a guest only executes while the authoritative record is ACTIVE/LEAVING for it
  INV2m  (BITLINE only) ... reported separately when the record that permits the guest
         is present but misreads on that boot (no protocol action is involved)
  INV3   every guest write is live (solidly) in flash or in a readable committed
         generation; writes whose only copy an injected media fault destroyed are an
         accepted single-store loss (as `txn_model.rot()`)
  INV4   a STAGING record never references an unreadable generation (decision time)
"""
from __future__ import annotations

import hashlib
import itertools
import struct
import zlib
from collections import Counter

import codec
from codec import REC_SIZE, Rec
from nor import ERASE_FAULTS, LEVELS, PROG_FAULTS, Flash
from sdcard import SD

ENVS = ('A', 'B')
ENV_CODE = {'A': 1, 'B': 2}
CODE_ENV = {1: 'A', 2: 'B'}

SECTOR = 0x1000
NVS = 0x009000            # shared nvs (one modelled unit)
S0 = 0x010000             # guest slot, sector 0 (image header; magic at byte 0)
BODY = 0x011000           # guest slot body block i at BODY + i * SECTOR
DATA = 0x200000           # guest data partition (one modelled unit)
REC0 = 0x7F0000           # record slot i at REC0 + i * SECTOR (automatic, then reserve)
UNIT = 16                 # bytes of a data/nvs unit payload

FAULT_PROFILES = {
    # Mirrors txn_model's torn variants (records programmed in ONE transaction, so a
    # torn record program is the abstract all-or-nothing marginal record).
    'abstract': dict(rec_prog=('weak2',), rec_erase=('weak2',), magic=('bits', 'weak2'),
                     unit_prog=('prefix',), unit_erase=('partial',), sd=('trunc',)),
    # A small byte-level set: solid tears and half-charged cells everywhere.
    'lite': dict(rec_prog=('prefix', 'weak2'), rec_erase=('weak2', 'partial'), magic=('bits', 'weak2'),
                 unit_prog=('prefix', 'weak2'), unit_erase=('weak2', 'partial'), sd=('trunc',)),
    # Renesas AN500 erase interruption: pre-program (1->0 garbage) and over-erase
    # (looks erased + BITLINE leak when Policy.phys_block is set), plus 'lite'.
    'an500': dict(rec_prog=('prefix', 'weak2'), rec_erase=('preprog', 'overerase'), magic=('bits', 'weak2'),
                  unit_prog=('prefix', 'weak2'), unit_erase=('preprog', 'overerase'), sd=('trunc',)),
    # Every fault model nor.py implements.
    'byte': dict(rec_prog=PROG_FAULTS, rec_erase=ERASE_FAULTS, magic=('bits', 'weak1', 'weak2', 'weak3'),
                 unit_prog=PROG_FAULTS, unit_erase=ERASE_FAULTS, sd=('trunc',)),
}


class Policy:
    """Implementation choices, fault profile and read model for one run.

    blank   how scrub / blank-slot / collect decide that a record slot holds something:
            'oracle'    ground truth (any charge), as txn_model does;
            'ff'        a slot that reads all 0xFF is blank (the models README's stated
                        rule: "a real implementation erases every non-blank slot that
                        fails its CRC");
            'gc-all'    as 'ff', but collect erases every other slot unconditionally;
            'scrub-all' track A's F1: before the first append, the scrub erases every
                        non-authoritative slot that does not read valid, including
                        slots that read blank; collect as 'ff';
            'erase-all' 'scrub-all' plus 'gc-all'.
    zero_scrub  program a torn slot to 0x00 before erasing it (scrub only).
    disable how leave decides to program the outgoing magic to 0x00:
            'oracle' unless it is solidly 0x00 (txn_model); 'always'; 'read-check'
            (only if it does not read 0x00; the research note's P3 read-back rule).
    skip    verified-skip of staging units (G4): 'oracle' (skip only a solid exact
            match, as txn_model), 'content' (skip what reads equal), 'never'.
    reads   read model: 'corr' (R-CORR), 'thresh' (R-THRESH), 'bit' (R-CORR plus the
            R-BIT "magic reads 0xE9" pattern on the guest's sector 0).
    """

    def __init__(self, slots=8, reserve=0, pick='first', nb=2, blank='oracle', zero_scrub=False,
                 disable='oracle', skip='oracle', check='crc32', rec_chunk=64, faults='abstract',
                 rec_erase_faults=None, reads='corr', sd_faults=True, gen_rot=0, sd_revert=0,
                 gid='unique', mutants=(), phys_block=0, rec_base=REC0, rec_stride=SECTOR,
                 recover_blank='off', sd_barrier=False, kill_hash=False, g3c_absent=False,
                 g5_recapture=False, g3c_late=False):
        assert blank in ('oracle', 'ff', 'gc-all', 'scrub-all', 'erase-all') and pick in ('first', 'next')
        assert disable in ('oracle', 'always', 'read-check') and skip in ('oracle', 'content', 'never')
        assert reads in ('corr', 'thresh', 'bit') and gid in ('unique', 'sd-counter')
        self.slots, self.reserve, self.pick, self.nb = slots, reserve, pick, nb
        self.blank, self.zero_scrub, self.disable, self.skip = blank, zero_scrub, disable, skip
        self.check, self.rec_chunk, self.reads = check, rec_chunk, reads
        self.prof = dict(FAULT_PROFILES[faults])
        if rec_erase_faults is not None:
            self.prof['rec_erase'] = tuple(rec_erase_faults)
        self.faults = faults
        self.sd_faults, self.gen_rot, self.sd_revert, self.gid = sd_faults, gen_rot, sd_revert, gid
        self.mutants = set(mutants)
        self.phys_block, self.rec_base, self.rec_stride = phys_block, rec_base, rec_stride
        assert recover_blank in ('off', 'abnormal', 'always')
        self.recover_blank = recover_blank
        self.sd_barrier, self.kill_hash, self.g3c_absent = sd_barrier, kill_hash, g3c_absent
        self.g5_recapture, self.g3c_late = g5_recapture, g3c_late

    @property
    def n(self):
        return self.slots + self.reserve

    def __repr__(self):
        parts = [f'S={self.slots}+{self.reserve}', f'pick={self.pick}', f'blank={self.blank}',
                 f'disable={self.disable}', f'skip={self.skip}', f'faults={self.faults}',
                 f'rec_erase={",".join(self.prof["rec_erase"]) or "-"}', f'reads={self.reads}',
                 f'rec_chunk={self.rec_chunk}']
        parts += ['zero_scrub'] if self.zero_scrub else []
        parts += [f'gen_rot={self.gen_rot}'] if self.gen_rot else []
        parts += [f'sd_revert={self.sd_revert}'] if self.sd_revert else []
        parts += [f'gid={self.gid}'] if self.gid != 'unique' else []
        parts += [f'check={self.check}'] if self.check != 'crc32' else []
        parts += [f'mut={",".join(sorted(self.mutants))}'] if self.mutants else []
        parts += [f'phys_block={self.phys_block // 1024}K'] if self.phys_block else []
        parts += [f'rec_stride={self.rec_stride // 1024}K'] if self.rec_stride != SECTOR else []
        parts += [f'recover_blank={self.recover_blank}'] if self.recover_blank != 'off' else []
        parts += ['sd_barrier'] if self.sd_barrier else []
        parts += ['kill_hash'] if self.kill_hash else []
        parts += ['g3c_absent'] if self.g3c_absent else []
        parts += ['g5_recapture'] if self.g5_recapture else []
        parts += ['g3c_late'] if self.g3c_late else []
        return '/'.join(parts)


class ModelViolation(Exception):
    pass


class SafeStop(Exception):
    pass


# ---------------------------------------------------------------- content encodings

def image(env, nb):
    """Sector-0 payload (magic 0xE9 first) and body payloads; the last body carries
    the SHA-256 of everything before it, like an ESP-IDF appended hash."""
    s0 = bytes([0xE9]) + b'IMG' + bytes([ENV_CODE[env]]) + bytes(59)
    bodies = [b'BODY' + bytes([ENV_CODE[env], i]) + bytes(58) for i in range(nb)]
    bodies[-1] += hashlib.sha256(s0 + b''.join(bodies)).digest()
    return s0, bodies


def unit_bytes(tag, content):
    env, ver = content
    body = tag + bytes([ENV_CODE[env], 0, 0, 0]) + struct.pack('<I', ver)
    return body + struct.pack('<I', zlib.crc32(body))


def unit_decode(tag, raw):
    if raw == b'\xff' * UNIT:
        return 'ERASED'
    if raw[:4] != tag or raw[4] not in CODE_ENV or zlib.crc32(raw[:12]) != struct.unpack('<I', raw[12:])[0]:
        return 'TORN'
    return (CODE_ENV[raw[4]], struct.unpack('<I', raw[8:12])[0])


def chash(data, nvs):
    """Content hash of a generation, as the manifest stores it."""
    return hashlib.sha256(unit_bytes(b'DATA', data) + unit_bytes(b'NVS_', nvs)).digest()[:8]


def gen_name(gid):
    return f'gen-{codec.gid_code(gid):08x}'


def gen_file(gid, env, data, nvs):
    body = b'GEN1' + struct.pack('<I', codec.gid_code(gid)) + bytes([ENV_CODE[env]])
    body += unit_bytes(b'DATA', data) + unit_bytes(b'NVS_', nvs)
    return body + hashlib.sha256(body).digest()[:16]


def gen_parse(raw):
    """(gid, env, data, nvs) if the file verifies, else None."""
    if raw is None or len(raw) != 57 or raw[:4] != b'GEN1' or hashlib.sha256(raw[:41]).digest()[:16] != raw[41:]:
        return None
    data, nvs = unit_decode(b'DATA', raw[9:25]), unit_decode(b'NVS_', raw[25:41])
    if not (isinstance(data, tuple) and isinstance(nvs, tuple)):
        return None
    return codec.gid_of(struct.unpack('<I', raw[4:8])[0]), CODE_ENV[raw[8]], data, nvs


def manifest_bytes(m):
    body = b'MAN1' + struct.pack('<IIII', m['seq'], m['sdseq'], m['counter'], len(m['gens']))
    body += b''.join(struct.pack('<I', codec.gid_code(m['heads'].get(e))) for e in ENVS)
    for gid, (env, h) in sorted(m['gens'].items(), key=lambda kv: codec.gid_code(kv[0])):
        body += struct.pack('<I', codec.gid_code(gid)) + bytes([ENV_CODE[env]]) + h
    return body + struct.pack('<I', zlib.crc32(body))


def manifest_parse(raw):
    if raw is None or len(raw) < 32 or raw[:4] != b'MAN1':
        return None
    if zlib.crc32(raw[:-4]) != struct.unpack('<I', raw[-4:])[0]:
        return None
    seq, sdseq, counter, n = struct.unpack('<IIII', raw[4:20])
    if len(raw) != 32 + 13 * n:
        return None
    heads = {e: codec.gid_of(struct.unpack('<I', raw[20 + 4 * k:24 + 4 * k])[0]) for k, e in enumerate(ENVS)}
    gens, off = {}, 28
    for _ in range(n):
        gid = codec.gid_of(struct.unpack('<I', raw[off:off + 4])[0])
        gens[gid] = (CODE_ENV[raw[off + 4]], raw[off + 5:off + 13])
        off += 13
    return dict(seq=seq, sdseq=sdseq, counter=counter, heads=heads, gens=gens)


def read_manifest(files):
    best = None
    for name in ('man-0', 'man-1'):
        m = manifest_parse(files.get(name))
        if m and (best is None or m['seq'] > best[0]['seq']):
            best = (m, name)
    return best


# ---------------------------------------------------------------- system state

class Sys:
    """Flash + SD + harness bookkeeping (ver counter, ghost writes, SD reverts used)."""
    __slots__ = ('flash', 'sd', 'ver', 'ghost', 'srv')

    def __init__(self, flash, sd, ver, ghost, srv=0):
        self.flash, self.sd, self.ver, self.ghost, self.srv = flash, sd, ver, ghost, srv

    def key(self):
        return (self.flash.key(), self.sd.key(), self.ver, self.ghost, self.srv)

    def copy(self):
        return Sys(self.flash.copy(), self.sd.copy(), self.ver, self.ghost, self.srv)


def rec_addr(pol, i):
    return pol.rec_base + i * pol.rec_stride


def rec_sector(pol, i):
    return rec_addr(pol, i) // SECTOR


def is_rec_sector(pol, idx):
    return any(rec_sector(pol, i) == idx for i in range(pol.n))


def initial_state(pol, rec=None):
    fl = Flash(prog_chunk=pol.rec_chunk, phys_block=pol.phys_block)
    s0, bodies = image('A', pol.nb)
    fl.apply(('prog', S0, s0))
    for i, b in enumerate(bodies):
        fl.apply(('prog', BODY + i * SECTOR, b))
    a0, b0 = ('A', 0), ('B', 0)
    fl.apply(('prog', DATA, unit_bytes(b'DATA', a0)))
    fl.apply(('prog', NVS, unit_bytes(b'NVS_', a0)))
    rec = rec or Rec(1, 'ACTIVE', 'A', ('g', 'A0'), None, None, 1)
    fl.apply(('prog', rec_addr(pol, 0), codec.encode(rec, pol.check)))
    ga, gb = ('g', 'A0'), ('g', 'B0')
    man = dict(seq=1, sdseq=1, counter=1, heads={'A': ga, 'B': gb},
               gens={ga: ('A', chash(a0, a0)), gb: ('B', chash(b0, b0))})
    sd = SD({gen_name(ga): gen_file(ga, 'A', a0, a0), gen_name(gb): gen_file(gb, 'B', b0, b0),
             'man-0': manifest_bytes(man)})
    return Sys(fl, sd, 1, (('A', (a0, a0)), ('B', (b0, b0))))


# ---------------------------------------------------------------- reads

def rd(fl, addr, n, res):
    """Read under a boot's resolution: res[sector] is a threshold, (t, flip) for an
    R-BIT pattern, or 'leak' for a BITLINE victim read."""
    r = res.get(addr // SECTOR, 1)
    if r == 'leak':
        return fl.read(addr, n, 1, leak=True)
    if isinstance(r, tuple):
        return fl.read(addr, n, r[0], r[1])
    return fl.read(addr, n, r)


def read_store(fl, pol, res):
    return [codec.classify(rd(fl, rec_addr(pol, i), REC_SIZE, res), pol.check) for i in range(pol.n)]


def authoritative(snap):
    """Highest seq among valid records; ties go to the lowest slot (as txn_model's max())."""
    best = (None, None)
    for i, (kind, rec) in enumerate(snap):
        if kind == 'valid' and (best[0] is None or rec.seq > best[0].seq):
            best = (rec, i)
    return best


def magic_class(v):
    if v == 0xE9:
        return 'E9'
    if v & ~0xE9 & 0xFF == 0:
        return 'disabled'           # 0x00 family: only bits of 0xE9 left
    if v & 0xE9 == 0xE9:
        return 'pending'            # 0xFF family: on the way to 0xE9
    return 'other'


def image_matches(fl, env, nb, res, with_magic=False, solid=False):
    """Sector 0 (minus the magic byte unless with_magic) and the body equal env's image."""
    s0, bodies = image(env, nb)
    want = [(S0, s0 if with_magic else s0[1:])] + [(BODY + i * SECTOR, b) for i, b in enumerate(bodies)]
    for addr, b in want:
        a = addr if (addr != S0 or with_magic) else S0 + 1
        if solid:
            if fl.read(a, len(b), 1) != b or fl.read(a, len(b), LEVELS) != b:
                return False
        elif rd(fl, a, len(b), res) != b:
            return False
    return True


def valid_guest(fl, nb, res):
    """What the stock bootloader would load from the guest slot (env), or None."""
    if rd(fl, S0, 1, res) != b'\xe9':
        return None
    s0 = rd(fl, S0, 64, res)
    bodies = [rd(fl, BODY + i * SECTOR, 64, res) for i in range(nb)]
    tail = rd(fl, BODY + (nb - 1) * SECTOR + 64, 32, res)
    if hashlib.sha256(s0 + b''.join(bodies)).digest() != tail or s0[4] not in CODE_ENV:
        return None
    return CODE_ENV[s0[4]]


def live(fl, res):
    return unit_decode(b'DATA', rd(fl, DATA, UNIT, res)), unit_decode(b'NVS_', rd(fl, NVS, UNIT, res))


def solid_live(fl):
    lo = (unit_decode(b'DATA', fl.read(DATA, UNIT, 1)), unit_decode(b'NVS_', fl.read(NVS, UNIT, 1)))
    hi = (unit_decode(b'DATA', fl.read(DATA, UNIT, LEVELS)), unit_decode(b'NVS_', fl.read(NVS, UNIT, LEVELS)))
    return lo if lo == hi else None


# ---------------------------------------------------------------- ops

class Op:
    __slots__ = ('name', 'prims')

    def __init__(self, name, prims):
        self.name, self.prims = name, tuple(prims)

    def __repr__(self):
        return f'Op({self.name})'


def apply_prim(st, p):
    k = p[0]
    if k in ('erase', 'prog'):
        st.flash.apply(p)
    elif k == 'ver':
        st.ver += 1
    elif k == 'sdw':
        st.sd.write(p[1], p[2])
    else:
        raise ValueError(p)


def tear_prim(st, p, fault):
    if p[0] == 'sdw':
        st.sd.tear(p[1], p[2])
    else:
        st.flash.tear(p, fault)


def prim_faults(pol, p):
    if p[0] == 'ver':
        return ()
    if p[0] == 'sdw':
        return pol.prof['sd']
    idx = (p[1] if p[0] == 'erase' else p[1] // SECTOR)
    is_rec = is_rec_sector(pol, idx)
    if p[0] == 'erase':
        return pol.prof['rec_erase' if is_rec else 'unit_erase']
    if not is_rec and p[1] == S0 and len(p[2]) == 1:
        return pol.prof['magic']
    return pol.prof['rec_prog' if is_rec else 'unit_prog']


def prog_op(name, fl, addr, data):
    return Op(name, fl.transactions(addr, data))


# ---------------------------------------------------------------- Launcher session

class Ctx:
    def __init__(self, st, pol, res, intent, owner=False):
        self.st, self.pol, self.res, self.intent, self.owner = st, pol, res, intent, owner
        self.snap = read_store(st.flash, pol, res)
        self.R, self.slot = authoritative(self.snap)
        self.seq = self.R.seq if self.R else 0
        self.known = {}             # slot -> 'erased' | 'programmed' in this session
        self.g5 = False             # source() used G5' (live units, unreadable target file)

    def rd(self, addr, n):
        return rd(self.st.flash, addr, n, self.res)

    def sd_present(self):
        return self.st.sd.present

    def manifest(self):
        best = read_manifest(self.st.sd.files)
        return best[0] if best else None

    def head(self, env):
        m = self.manifest()
        return m['heads'].get(env) if m else None

    def gen(self, gid):
        """(env, data, nvs) of a committed, readable generation, else None."""
        m = self.manifest()
        if m is None or gid not in m['gens']:
            return None
        g = gen_parse(self.st.sd.files.get(gen_name(gid)))
        if g is None or g[0] != gid or chash(g[2], g[3]) != m['gens'][gid][1]:
            return None
        return g[1], g[2], g[3]

    def committed(self, gid):
        m = self.manifest()
        return m['gens'].get(gid) if m else None

    # -- record-store decisions that the abstract model makes from ground truth
    def holds(self, i):
        """Slot i holds something (scrub candidate), per Policy.blank."""
        k = self.known.get(i)
        if k:
            return k == 'programmed'
        if self.pol.blank == 'oracle':
            return not self.st.flash.pristine(rec_sector(self.pol, i))
        if self.pol.blank in ('scrub-all', 'erase-all'):
            return True                   # a slot that reads blank may still hold a record
        return self.snap[i][0] != 'blank'

    def reads_valid(self, i):
        k = self.known.get(i)
        if k:
            return k == 'programmed'
        return self.snap[i][0] == 'valid'

    def is_blank(self, i):
        k = self.known.get(i)
        if k:
            return k == 'erased'
        if self.pol.blank == 'oracle':
            return self.st.flash.pristine(rec_sector(self.pol, i))
        return self.snap[i][0] == 'blank'

    def gc_candidate(self, i):
        k = self.known.get(i)
        if self.pol.blank in ('gc-all', 'erase-all'):
            return k != 'erased'                      # every other slot, blank-looking or not
        if self.pol.blank == 'oracle':
            return not self.st.flash.pristine(rec_sector(self.pol, i))
        if k:
            return k == 'programmed'
        return self.snap[i][0] != 'blank'             # 'ff' and 'scrub-all': what reads non-blank

    def magic_now(self):
        return self.rd(S0, 1)[0]


def scrub_others(ctx):
    for i in range(ctx.pol.n):
        if i != ctx.slot and ctx.holds(i) and not ctx.reads_valid(i):
            prims = []
            if ctx.pol.zero_scrub:
                prims += ctx.st.flash.transactions(rec_addr(ctx.pol, i), bytes(REC_SIZE))
            prims.append(('erase', rec_sector(ctx.pol, i)))
            yield Op(f'scrub-lra{i}', prims)
            ctx.known[i] = 'erased'


def blank_slot(ctx):
    """A blank slot other than the authoritative one, or None (stop for the owner).

    Automatic sessions never use the reserve; an owner-confirmed session uses it only
    when no ordinary slot is blank (the rule of PR #33's txn_model.blank_slot())."""
    n = ctx.pol.n
    blanks = [i for i in range(ctx.pol.slots) if i != ctx.slot and ctx.is_blank(i)]
    if not blanks and ctx.owner:
        blanks = [i for i in range(ctx.pol.slots, n) if i != ctx.slot and ctx.is_blank(i)]
    if not blanks:
        return None
    if ctx.pol.pick == 'next':
        return min(blanks, key=lambda i: (i - ctx.slot) % n)
    return blanks[0]


def collect(ctx):
    for i in range(ctx.pol.n):
        if i != ctx.slot and ctx.gc_candidate(i):
            yield Op(f'gc-lra{i}', [('erase', rec_sector(ctx.pol, i))])
            ctx.known[i] = 'erased'


def gen_unreadable(ctx, gid):
    return ctx.gen(gid) is None


def write_record(ctx, rec, firm=False):
    seq = ctx.seq + 1
    m = ctx.manifest()
    r = rec._replace(seq=seq, store_seq=m['sdseq'] if m else 0)
    if not firm and r.state == 'STAGING' and r.tgt != r.env and gen_unreadable(ctx, r.gen):
        raise ModelViolation(f'INV4:staging-references-unreadable-generation-of-{r.env}')
    if 'copy_no_scrub' not in ctx.pol.mutants:
        yield from scrub_others(ctx)
    slot = blank_slot(ctx)
    if slot is None:
        raise SafeStop('wait:no-blank-record-slot')
    yield Op(f'erase-lra{slot}', [('erase', rec_sector(ctx.pol, slot))])
    ctx.known[slot] = 'erased'
    yield prog_op(f'prog-lra{slot}:{r.state}{r.env or ""}->{r.tgt or ""}', ctx.st.flash, rec_addr(ctx.pol, slot),
                  codec.encode(r, ctx.pol.check))
    ctx.known[slot] = 'programmed'
    ctx.slot, ctx.seq, ctx.R = slot, seq, r
    if 'no_gc' not in ctx.pol.mutants:
        yield from collect(ctx)


def repersist(ctx):
    if 'no_RP' in ctx.pol.mutants:
        return
    yield from write_record(ctx, ctx.R, firm=True)


def find_committed(ctx, env, cur):
    m = ctx.manifest()
    if m is None:
        return None
    for gid in sorted(m['gens'], key=lambda g: repr(g)):
        g = ctx.gen(gid)
        if g and g[0] == env and (g[1], g[2]) == cur:
            return gid
    return None


def capture(ctx, env, cur):
    if not ctx.sd_present():
        return None
    m = ctx.manifest()
    if ctx.pol.gid == 'unique':
        gid = ('g', ctx.st.ver)             # an id that never repeats (a random id)
    else:
        gid = ('g', 0x100 + m['counter'])   # sd-counter: the manifest's counter
    data, nvs = cur
    yield Op('sd-file', [('ver',), ('sdw', gen_name(gid), gen_file(gid, env, data, nvs))])
    m = ctx.manifest()
    best = read_manifest(ctx.st.sd.files)
    nm = dict(seq=m['seq'] + 1, sdseq=m['sdseq'] + 1, counter=m['counter'] + 1,
              heads={**m['heads'], env: gid}, gens={**m['gens'], gid: (env, chash(data, nvs))})
    other = 'man-1' if best[1] == 'man-0' else 'man-0'
    yield Op('sd-commit', [('sdw', other, manifest_bytes(nm))])
    return gid


def precheck(ctx, tgt):
    if not ctx.sd_present():
        return 'refused:no-sd'
    h = ctx.head(tgt)
    if h is None or gen_unreadable(ctx, h):
        return 'refused:target-unavailable'
    return None


def source(ctx, gid):
    """G5': a readable generation, or one whose content every unit already matches."""
    ctx.g5 = False
    g = ctx.gen(gid)
    if g is not None:
        return g
    c = ctx.committed(gid)
    cur = live(ctx.st.flash, ctx.res)
    if c is not None and isinstance(cur[0], tuple) and isinstance(cur[1], tuple) and chash(*cur) == c[1]:
        ctx.g5 = True               # the live units are the target's only readable copy
        return c[0], cur[0], cur[1]
    return None


def need_disable(ctx):
    if 'no_invalidate' in ctx.pol.mutants:
        return False
    if ctx.pol.disable == 'always':
        return True
    if ctx.pol.disable == 'read-check':
        return ctx.magic_now() != 0x00
    fl = ctx.st.flash
    return not (fl.read(S0, 1, 1) == b'\x00' and fl.read(S0, 1, LEVELS) == b'\x00')


def disabled_family(ctx):
    if ctx.pol.disable == 'oracle':
        return magic_class(ctx.st.flash.read(S0, 1, 1)[0]) == 'disabled'
    return magic_class(ctx.magic_now()) == 'disabled'


def matches(ctx, addr, want):
    fl = ctx.st.flash
    if ctx.pol.skip == 'never':
        return False
    if ctx.pol.skip == 'oracle':
        return fl.read(addr, len(want), 1) == want and fl.read(addr, len(want), LEVELS) == want
    return ctx.rd(addr, len(want)) == want


def recover_blank(ctx):
    """AN500 section 6.3 remedy, without an erase-intent flag: re-erase to completion
    every record slot that reads blank, then re-read the store.  Never erases a slot
    that reads non-blank (a solid record misread through a bitline leak reads as torn,
    not blank).  'abnormal' runs it only when the store reads empty or has a torn slot;
    'always' runs it at every session start."""
    mode = ctx.pol.recover_blank
    if mode == 'off' or (mode == 'abnormal' and ctx.R is not None
                         and not any(k == 'torn' for k, _r in ctx.snap)):
        return
    redone = [i for i, (k, _r) in enumerate(ctx.snap) if k == 'blank']
    for i in redone:
        yield Op(f'reerase-lra{i}', [('erase', rec_sector(ctx.pol, i))])
    ctx.snap = read_store(ctx.st.flash, ctx.pol, ctx.res)
    ctx.R, ctx.slot = authoritative(ctx.snap)
    ctx.seq = ctx.R.seq if ctx.R else 0
    for i in redone:
        ctx.known[i] = 'erased'


def session(ctx):
    yield from recover_blank(ctx)
    pol, R = ctx.pol, ctx.R
    if R is None:
        return 'recovery:no-record'
    fl = ctx.st.flash
    m = ctx.magic_now()
    if R.state == 'ACTIVE':
        if m == 0xE9 and image_matches(fl, R.env, pol.nb, ctx.res):
            if ctx.intent == R.env:
                return 'stable'
            pre = precheck(ctx, ctx.intent)
            if pre:
                return pre
            yield from write_record(ctx, Rec(0, 'LEAVING', R.env, R.gen, ctx.intent, None, 0))
            return (yield from leave(ctx))
        yield from repersist(ctx)
        if image_matches(fl, R.env, pol.nb, ctx.res) and disabled_family(ctx):
            s0, _b = image(R.env, pol.nb)
            yield Op('erase-s0', [('erase', S0 // SECTOR)])
            yield prog_op(f's0:={R.env}(magic FF)', fl, S0, b'\xff' + s0[1:])
            yield Op('magic:=E9', [('prog', S0, b'\xe9')])
            return 'reenabled'
        if image_matches(fl, R.env, pol.nb, ctx.res):
            yield Op('magic:=E9', [('prog', S0, b'\xe9')])
            return 'enabled'
        return 'recovery:active-image-damaged'
    if R.state == 'LEAVING':
        yield from repersist(ctx)
        return (yield from leave(ctx))
    if R.state == 'STAGING':
        yield from repersist(ctx)
        return (yield from stage(ctx))
    return 'recovery:unknown-state'


def leave(ctx):
    R = ctx.R
    A, B = R.env, R.tgt
    if need_disable(ctx):
        yield Op('magic:=00', [('prog', S0, b'\x00')])
    if ctx.pol.kill_hash:
        # Second kill switch in another sector: clear the first byte of the appended
        # SHA-256, so no partial erase of sector 0 can make this image valid again.
        yield Op('hash:=00', [('prog', BODY + (ctx.pol.nb - 1) * SECTOR + 64, b'\x00')])
    if not ctx.sd_present():
        return 'wait-sd'
    cur = live(ctx.st.flash, ctx.res)
    gid = find_committed(ctx, A, cur)
    captured = False
    if gid is None:
        if not (isinstance(cur[0], tuple) and isinstance(cur[1], tuple)):
            return 'recovery:outgoing-data-unreadable'
        gid = yield from capture(ctx, A, cur)
        if gid is None:
            return 'wait-sd'
        captured = True
    yield from write_record(ctx, Rec(0, 'STAGING', A, gid, B, ctx.head(B), 0))
    if captured and ctx.pol.sd_barrier:
        # Durability barrier: never overwrite the outgoing data in the session that
        # captured it; the next session (after a reset) re-verifies g' first (G3c).
        return 'pause:sd-durability-barrier'
    return (yield from stage(ctx))


def reverify(ctx):
    """G3c: before staging can overwrite the outgoing data, re-verify g'.  If it is
    unreadable while the live data is still g' (or, with g3c_absent, still wholly the
    outgoing environment's), capture again and re-point STAGING.  Returns a status to
    stop with, or None."""
    pol, R, fl = ctx.pol, ctx.R, ctx.st.flash
    c = ctx.committed(R.gen)
    cur = live(fl, ctx.res)
    readable = isinstance(cur[0], tuple) and isinstance(cur[1], tuple)
    still_live = readable and (chash(*cur) == c[1] if c is not None else
                               # g3c_absent: the manifest lost g' (SD-REVERT); the live
                               # data is still wholly the outgoing environment's
                               pol.g3c_absent and cur[0][0] == R.env and cur[1][0] == R.env)
    if (R.tgt != R.env and gen_unreadable(ctx, R.gen) and still_live
            and 'no_reverify' not in pol.mutants):
        gid = yield from capture(ctx, R.env, cur)
        if gid is None:
            return 'wait-sd'
        yield from write_record(ctx, Rec(0, 'STAGING', R.env, gid, R.tgt, R.tgt_gen, 0))
        if pol.sd_barrier:
            return 'pause:sd-durability-barrier'
    return None


def stage(ctx):
    pol, fl = ctx.pol, ctx.st.flash
    if not ctx.sd_present():
        return 'wait-sd'
    if not pol.g3c_late:
        stop = yield from reverify(ctx)
        if stop:
            return stop
    R = ctx.R
    g = source(ctx, R.tgt_gen)
    if g is None:
        if (R.env, R.gen) == (R.tgt, R.tgt_gen):
            return 'recovery:rollback-source-unavailable'
        yield from write_record(ctx, Rec(0, 'STAGING', R.env, R.gen, R.env, R.gen, 0))
        R = ctx.R
        g = source(ctx, R.tgt_gen)
        if g is None:
            return 'recovery:rollback-source-unavailable'
    if ctx.g5 and pol.skip == 'never' and pol.g5_recapture:
        # G5' with rewrite-on-resume: the live units are the only readable copy of the
        # target, and rewriting them (erase, program) could destroy it.  Capture them as
        # a new target generation first and re-point STAGING (the G3c pattern).
        gid = yield from capture(ctx, R.tgt, (g[1], g[2]))
        if gid is None:
            return 'wait-sd'
        yield from write_record(ctx, Rec(0, 'STAGING', R.env, R.gen, R.tgt, gid, 0))
        R = ctx.R
        if pol.sd_barrier:
            return 'pause:sd-durability-barrier'
        g = source(ctx, R.tgt_gen)
        if g is None:
            return 'recovery:target-recapture-unreadable'
    tgt = R.tgt
    s0, bodies = image(tgt, pol.nb)
    if not matches(ctx, S0, b'\xff' + s0[1:]):
        yield Op('erase-s0', [('erase', S0 // SECTOR)])
        yield prog_op(f's0:={tgt}(magic FF)', fl, S0, b'\xff' + s0[1:])
    for i, b in enumerate(bodies):
        a = BODY + i * SECTOR
        if matches(ctx, a, b):
            continue
        yield Op(f'body{i}:={tgt}', [('erase', a // SECTOR)] + fl.transactions(a, b))
    if pol.g3c_late:
        # G3c immediately before the first outgoing-data unit: the image units' erases
        # have completed by now, which also clears any BITLINE leak an interrupted
        # image-unit erase left on the outgoing data (AN500 6.3).
        stop = yield from reverify(ctx)
        if stop:
            return stop
        R = ctx.R
    for part, addr, tag, want in (('data', DATA, b'DATA', g[1]), ('nvs', NVS, b'NVS_', g[2])):
        raw = unit_bytes(tag, want)
        if matches(ctx, addr, raw):
            continue
        yield Op(f'{part}:={want}', [('erase', addr // SECTOR)] + fl.transactions(addr, raw))
    gid = R.tgt_gen
    yield from write_record(ctx, Rec(0, 'ACTIVE', tgt, gid, None, None, 0))
    yield Op('magic:=E9', [('prog', S0, b'\xe9')])
    return 'switched'


def run_session(st, pol, res, intent, owner=False, max_ops=400):
    st = st.copy()
    st.sd.settle()
    ctx = Ctx(st, pol, res, intent, owner)
    gen = session(ctx)
    trace = []
    try:
        op = next(gen)
        while True:
            trace.append((ctx.st.copy(), op))
            for p in op.prims:
                apply_prim(ctx.st, p)
            if len(trace) > max_ops:
                return trace, ctx.st, 'error:runaway'
            op = gen.send(None)
    except StopIteration as e:
        return trace, ctx.st, e.value
    except ModelViolation as e:
        return trace, ctx.st, f'error:{e}'
    except SafeStop as e:
        return trace, ctx.st, str(e)


# ---------------------------------------------------------------- boot, guests, invariants

def resolutions(st, pol):
    """Every way this boot may read the marginal cells (and BITLINE victims)."""
    victims = st.flash.leak_victims()
    secs = sorted(set(st.flash.weak_sectors()) | set(victims))
    opts = []
    for idx in secs:
        p = st.flash.planes(idx)
        if idx in victims and not st.flash.is_weak(idx):
            opts.append([1, 'leak'])
            continue
        if pol.reads == 'thresh':
            o, seen = [], set()
            for t in range(1, LEVELS + 1):
                if p[t - 1] not in seen:
                    seen.add(p[t - 1])
                    o.append(t)
        else:
            o = [1, LEVELS]
        if pol.reads == 'bit' and idx == S0 // SECTOR:
            flip = st.flash.weak_mask(idx) & 0xE9          # weak bits of the magic that 0xE9 has set
            if flip and (st.flash.read(S0, 1, 1, flip)[0] == 0xE9):
                o.append((1, flip))
        if idx in victims:
            o.append('leak')
        opts.append(o)
    for combo in itertools.product(*opts):
        yield dict(zip(secs, combo))


def keyboot(st, pol, reset, res):
    """Stock keyboot, no resident: power-on class -> Launcher, else a valid guest."""
    if reset == 'L':
        return 'L'
    g = valid_guest(st.flash, pol.nb, res)
    return ('G', g) if g else 'L'


def marginal_cells(fl, nb):
    """Image or data sectors with weak cells.  The magic byte is excluded: a marginal
    magic is the abstract model's own marginal enable/disable, and only gates booting."""
    out = [S0 // SECTOR] if fl.weak_mask(S0 // SECTOR) & ~0xFF else []
    secs = [DATA // SECTOR, NVS // SECTOR] + [(BODY + i * SECTOR) // SECTOR for i in range(nb)]
    return out + [s for s in secs if fl.is_weak(s)]


def guest_run(st, pol, res, env):
    d, n = live(st.flash, res)
    if not (isinstance(d, tuple) and d[0] == env and isinstance(n, tuple) and n[0] == env):
        return None, f'INV1:{env}-ran-on-wrong-or-torn-data'
    r, _ = authoritative(read_store(st.flash, pol, res))
    if not (r and r.state in ('ACTIVE', 'LEAVING') and r.env == env):
        clear = {k: (1 if v == 'leak' else v) for k, v in res.items()}
        r2, _ = authoritative(read_store(st.flash, pol, clear))
        if r2 and r2.state in ('ACTIVE', 'LEAVING') and r2.env == env:
            # Only a BITLINE misread hides the record that permits this guest: an
            # anomaly in what this boot reads, not a protocol action.
            return None, f'INV2m:{env}-ran-while-its-record-misread'
        return None, f'INV2:{env}-ran-while-record-{r.state if r else "none"}'
    if marginal_cells(st.flash, pol.nb):
        return None, f'INV1w:{env}-ran-on-marginal-cells'
    st = st.copy()
    v = st.ver
    w = (env, v)
    for addr, tag in ((DATA, b'DATA'), (NVS, b'NVS_')):
        st.flash.apply(('erase', addr // SECTOR))
        st.flash.apply(('prog', addr, unit_bytes(tag, w)))
    st.ver = v + 1
    ghost = dict(st.ghost)
    ghost[env] = (w, w)
    st.ghost = tuple(sorted(ghost.items()))
    return st, None


def copies(st, env, w):
    """(readable committed copies, unreadable committed, readable but unlisted files)."""
    best = read_manifest(st.sd.files)
    m = best[0] if best else {'gens': {}}
    ok = bad = orphan = 0
    for name, raw in st.sd.files.items():
        if not name.startswith('gen-'):
            continue
        g = gen_parse(raw)
        listed = [gid for gid, (e, h) in m['gens'].items() if gen_name(gid) == name]
        if g is not None and g[1] == env and (g[2], g[3]) == w:
            if listed and m['gens'][listed[0]][1] == chash(g[2], g[3]):
                ok += 1
            else:
                orphan += 1
    for gid, (e, h) in m['gens'].items():
        if e == env and h == chash(*w) and gen_parse(st.sd.files.get(gen_name(gid))) is None:
            bad += 1
    return ok, bad, orphan


def check_inv3(st):
    sl = solid_live(st.flash)
    for env, w in st.ghost:
        if w is None or sl == w:
            continue
        ok, bad, orphan = copies(st, env, w)
        if ok:
            continue
        if orphan:
            return f'INV3:writes-of-{env}-only-in-an-unlisted-file'
        if bad:
            return f'INV3:writes-of-{env}-only-in-unreadable-generation'
        return f'INV3:lost-writes-of-{env}'
    return None


def rot_choices(st, pol):
    if not pol.gen_rot:
        return []
    best = read_manifest(st.sd.files)
    if not best:
        return []
    m = best[0]
    unreadable = [g for g in m['gens'] if gen_parse(st.sd.files.get(gen_name(g))) is None]
    if len(unreadable) >= pol.gen_rot:
        return []
    return [g for g in sorted(m['gens'], key=repr) if g not in unreadable and gen_name(g) in st.sd.files]


def rot(st, gid):
    """SD-ROT of a committed generation; forget writes whose only copy it destroyed."""
    st = st.copy()
    st.sd.rot(gen_name(gid))
    ghost, lost = dict(st.ghost), []
    sl = solid_live(st.flash)
    for env, w in st.ghost:
        if w is None or sl == w:
            continue
        if not copies(st, env, w)[0]:
            ghost[env] = None
            lost.append(env)
    st.ghost = tuple(sorted(ghost.items()))
    return st, lost


def revert(st, how):
    """SD-REVERT at a power cut; writes it destroys were never durable (not forgotten)."""
    st = st.copy()
    st.sd.revert(how)
    st.srv += 1
    return st


def stable_for(st, pol, env, res):
    r, _ = authoritative(read_store(st.flash, pol, res))
    return r is not None and r.state == 'ACTIVE' and r.env == env and valid_guest(st.flash, pol.nb, res) == env


def check_stopped(st, pol):
    for reset in ('L', 'O'):
        for res in resolutions(st, pol):
            tgt = keyboot(st, pol, reset, res)
            if tgt != 'L':
                v = guest_run(st, pol, res, tgt[1])[1]
                if v:
                    return v
    return None


def crash_variants(pol, sb, op):
    """Every way power can fail during `op`: before it, between its primitives, or
    inside one primitive under each enabled fault model."""
    yield 'crash-before', sb
    base = sb.copy()
    for j, p in enumerate(op.prims):
        if j:
            yield f'cut-before-prim{j}', base.copy()
        for f in prim_faults(pol, p):
            s2 = base.copy()
            tear_prim(s2, p, f)
            yield f'torn-prim{j}:{f}', s2
        apply_prim(base, p)


def explore(pol, intents=('B', 'A'), depth=2, max_nodes=2_000_000, stop_first=True, start=None,
            stop_on_stuck=True):
    """Exhaustive DFS over fault schedules with up to `depth` faults (txn_model.explore).

    stop_first stops at the first finding; with stop_on_stuck=False only a safety
    violation (not a STUCK stop) ends the search early."""
    s0 = start or initial_state(pol)
    stack = [(s0, 0, depth, 'L', ())]
    seen = set()
    outcomes, obs, first = Counter(), Counter(), {}
    nodes = 0

    def violation(v, tr):
        outcomes[v] += 1
        first.setdefault(v, tr)

    while stack:
        s, ii, d, mode, tr = stack.pop()
        # The visited set keeps 64-bit hashes, not states, to bound memory.  A collision
        # (probability about n^2 / 2^64, ~1e-7 at 2M nodes) would only prune one node.
        key = hash((s.key(), ii, d, mode))
        if key in seen:
            continue
        seen.add(key)
        nodes += 1
        if nodes > max_nodes:
            outcomes['error:node-limit'] += 1
            break
        if stop_first and first and (stop_on_stuck or any(not k.startswith('STUCK') for k in first)):
            break
        v = check_inv3(s)
        if v:
            violation(v, tr)
            continue
        for reset in (('L',) if mode in ('L', 'Own') else ('L', 'O')):
            for res in resolutions(s, pol):
                tgt = keyboot(s, pol, reset, res)
                rtag = f'reset={reset}' + (f' res={fmt_res(res)}' if res else '')
                if tgt != 'L':
                    s2, v = guest_run(s, pol, res, tgt[1])
                    if v:
                        violation(v, tr + (rtag + f' -> guest {tgt[1]}',))
                    else:
                        stack.append((s2, ii, d, 'L', tr + (rtag + f' -> guest {tgt[1]} wrote',)))
                    continue
                sd_variants = (False, True) if (pol.sd_faults and d > 0) else (False,)
                for sd_out in sd_variants:
                    s_in = s
                    if sd_out:
                        s_in = s.copy()
                        s_in.sd.present = False
                    owner = mode == 'Own'
                    trace, s_end, status = run_session(s_in, pol, res, intents[ii], owner=owner)
                    ltag = rtag + (' -> Launcher (owner-confirmed reserve)' if owner else ' -> Launcher') + (
                        ' [SD absent]' if sd_out else '')
                    if d > 0:
                        for i, (sb, op) in enumerate(trace):
                            for vname, s2 in crash_variants(pol, sb, op):
                                if sd_out:
                                    s2.sd.present = True
                                step = f'{ltag}: ops[{i}] {op.name} {vname}'
                                stack.append((s2, ii, d - 1, 'O', tr + (step,)))
                                for gid in rot_choices(s2, pol):
                                    s3, lost = rot(s2, gid)
                                    if lost:
                                        obs['media-loss-injected'] += 1
                                    stack.append((s3, ii, d - 1, 'O', tr + (step + f' +gen-{gid[1]}-unreadable',)))
                                if pol.sd_revert and s2.srv < pol.sd_revert and s2.sd.pending:
                                    for how in (('last', 'all') if len(s2.sd.pending) > 1 else ('last',)):
                                        stack.append((revert(s2, how), ii, d - 1, 'O',
                                                      tr + (step + f' +sd-revert-{how}',)))
                    if sd_out:
                        if d > 0:
                            s_e = s_end.copy()
                            s_e.sd.present = True
                            stack.append((s_e, ii, d - 1, 'O', tr + (ltag + f' => {status}',)))
                        continue
                    step = ltag + ' => ' + str(status)
                    if status.startswith('error'):
                        violation(status, tr + (step,))
                        continue
                    if stable_for(s_end, pol, intents[ii], res):
                        s2, v = guest_run(s_end, pol, res, intents[ii])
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
                    if status.startswith('wait:') and pol.reserve and not owner:
                        outcomes['owner-checkpoint'] += 1
                        v = check_stopped(s_end, pol)
                        if v:
                            violation(v, tr + (step, 'later boot'))
                        stack.append((s_end, ii, d, 'Own', tr + (step, 'owner confirms a reserve slot')))
                        if s_end.key() != s.key():
                            stack.append((s_end, ii, d, 'L', tr + (step,)))
                        continue
                    if status.startswith(('refused', 'recovery', 'wait')):
                        r, _ = authoritative(read_store(s_end.flash, pol, res))
                        safe = (r is not None and r.state == 'ACTIVE' and valid_guest(s_end.flash, pol.nb, res) == r.env)
                        outcomes[('safe-stop:' if safe else 'STUCK:') + status] += 1
                        if not safe and status.startswith(('recovery', 'wait')):
                            first.setdefault('STUCK:' + status, tr + (step,))
                        if status.startswith('wait:'):
                            v = check_stopped(s_end, pol)
                            if v:
                                violation(v, tr + (step, 'later boot'))
                            if s_end.key() != s.key():
                                stack.append((s_end, ii, d, 'L', tr + (step,)))
                        continue
                    if s_end.key() == s.key():
                        outcomes['STUCK:no-progress:' + status] += 1
                        continue
                    stack.append((s_end, ii, d, 'L', tr + (step,)))
    return outcomes, obs, first, nodes


def fmt_res(res):
    out = []
    for idx, r in sorted(res.items()):
        name = region(idx)
        tag = ('bitE9' if isinstance(r, tuple) else 'leak' if r == 'leak'
               else 'lo' if r == 1 else 'hi' if r == LEVELS else f't{r}')
        out.append(f'{name}:{tag}')
    return '{' + ','.join(out) + '}'


def region(idx, pol=None):
    a = idx * SECTOR
    if a >= 0x600000:
        return f'rec@{a:#x}'
    return {S0: 's0', DATA: 'data', NVS: 'nvs'}.get(a, f'body{(a - BODY) // SECTOR}' if a >= BODY else hex(a))


def fmt(outcomes):
    return ', '.join(f'{k}={v}' for k, v in sorted(outcomes.items(), key=lambda x: str(x[0])))


# ---------------------------------------------------------------- seeded random search

def random_resolution(st, pol, rng):
    """One random member of resolutions(st, pol), without enumerating them all."""
    res = {}
    victims = st.flash.leak_victims()
    for idx in sorted(set(st.flash.weak_sectors()) | set(victims)):
        o = list(range(1, LEVELS + 1)) if pol.reads == 'thresh' else [1, LEVELS]
        if pol.reads == 'bit' and idx == S0 // SECTOR:
            flip = st.flash.weak_mask(idx) & 0xE9
            if flip:
                o.append((1, flip))
        if idx in victims:
            o = (o if st.flash.is_weak(idx) else [1]) + ['leak']
        res[idx] = rng.choice(o)
    return res


def random_runs(pol, n_runs, max_faults, seed=1, n_intents=4):
    """txn_model.random_runs for the byte model: random reset classes, reads, crash
    points and fault models, with at most max_faults faults per run."""
    import random
    rng = random.Random(seed)
    bad, example = Counter(), {}
    for run in range(n_runs):
        s = initial_state(pol)
        intents = [rng.choice(ENVS) for _ in range(n_intents)]
        ii, faults, tr, mode, owner = 0, 0, [], 'L', False
        for _step in range(200):
            v = check_inv3(s)
            if v:
                bad[v] += 1
                example.setdefault(v, (run, tr[-14:]))
                break
            reset = 'L' if mode == 'L' else rng.choice('LO')
            res = random_resolution(s, pol, rng)
            tgt = keyboot(s, pol, reset, res)
            if tgt != 'L':
                s2, v = guest_run(s, pol, res, tgt[1])
                tr.append(f'{reset} {fmt_res(res)} -> guest {tgt[1]}' + ('' if v else ' wrote'))
                if v:
                    bad[v] += 1
                    example.setdefault(v, (run, tr[-14:]))
                    break
                s, mode = s2, 'L'
                continue
            sd_out = pol.sd_faults and faults < max_faults and rng.random() < 0.05
            s_in = s
            if sd_out:
                s_in = s.copy()
                s_in.sd.present = False
            trace, s_end, status = run_session(s_in, pol, res, intents[ii], owner=owner)
            if owner:
                bad['owner-confirmed'] += 1
                owner = False
            if faults < max_faults and trace and rng.random() < 0.7:
                i = rng.randrange(len(trace))
                sb, op = trace[i]
                vname, s2 = rng.choice(list(crash_variants(pol, sb, op)))
                tag = ''
                if pol.gen_rot and rng.random() < 0.1:
                    ch = rot_choices(s2, pol)
                    if ch:
                        s2, _lost = rot(s2, rng.choice(ch))
                        tag = ' +rot'
                if pol.sd_revert and s2.srv < pol.sd_revert and s2.sd.pending and rng.random() < 0.2:
                    s2 = revert(s2, rng.choice(('last', 'all')))
                    tag += ' +sd-revert'
                s2.sd.present = True
                s, faults, mode = s2, faults + 1, 'O'
                tr.append(f'{reset} {fmt_res(res)} Launcher ops[{i}] {op.name} {vname}{tag}')
                continue
            s = s_end.copy()
            s.sd.present = True
            tr.append(f'{reset} {fmt_res(res)} Launcher => {status}')
            if status.startswith('error'):
                bad[status] += 1
                example.setdefault(status, (run, tr[-14:]))
                break
            if stable_for(s, pol, intents[ii], res):
                s, v = guest_run(s, pol, res, intents[ii])
                if v:
                    bad[v] += 1
                    example.setdefault(v, (run, tr[-14:]))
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
    return bad, example
