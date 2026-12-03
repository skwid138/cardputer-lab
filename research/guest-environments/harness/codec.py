"""128-byte LRA record codec for the byte-level harness.  RESEARCH ONLY.

Layout: a subset of the design study's record (2026-11-30 design §2.3: 128 B,
little-endian, CRC32 over bytes 0-123), enough for the switch protocol:

    0   magic  b"LRA1"
    4   ver    u8   (1)
    5   state  u8   (1 ACTIVE, 2 LEAVING, 3 STAGING)
    6   env    u8   (1 A, 2 B)
    7   tgt    u8   (0 none, 1 A, 2 B)
    8   seq    u32
    12  gen    u32  (generation id; see gid_code)
    16  tgt_gen u32 (0 none)
    20  store_seq u32
    24  reserved, 0x00 up to byte 123 (stands in for the design's other fields)
    124 check  u32  (CRC32 of bytes 0-123 unless another `check` is chosen)

The reserved bytes are 0x00, so both 64-byte program transactions of a record
contain programmed (0) bits [I: the real struct is mostly non-0xFF too].
"""
from __future__ import annotations

import struct
import zlib
from collections import namedtuple

REC_SIZE = 128
MAGIC = b'LRA1'
STATES = {'ACTIVE': 1, 'LEAVING': 2, 'STAGING': 3}
STATE_NAMES = {v: k for k, v in STATES.items()}
ENVS = {None: 0, 'A': 1, 'B': 2}
ENV_NAMES = {v: k for k, v in ENVS.items()}

# Same fields as txn_model.Rec, so records compare directly with the abstract model.
Rec = namedtuple('Rec', 'seq state env gen tgt tgt_gen store_seq')

_HDR = struct.Struct('<4sBBBBIIII')


def gid_code(gid):
    """Abstract generation ids ('g', 'A0') / ('g', n) <-> u32."""
    if gid is None:
        return 0
    tag = gid[1]
    if tag == 'A0':
        return 0xA0000000
    if tag == 'B0':
        return 0xB0000000
    return int(tag)


def gid_of(code):
    if code == 0:
        return None
    if code == 0xA0000000:
        return ('g', 'A0')
    if code == 0xB0000000:
        return ('g', 'B0')
    return ('g', code)


def _sum16(b):
    return sum(b) & 0xFFFF


CHECKS = {
    # name: (function over bytes 0-123 -> u32, description)
    'crc32': (lambda b: zlib.crc32(b) & 0xFFFFFFFF,
              'CRC-32/ISO-HDLC (zlib): init and xorout 0xFFFFFFFF; the design\'s choice'),
    'crc32-raw': (lambda b: zlib.crc32(b, 0xFFFFFFFF) ^ 0xFFFFFFFF,
                  'the same polynomial with init 0 and no xorout (a common hand-rolled variant)'),
    'sum16': (_sum16, 'a 16-bit additive checksum (a weak check)'),
    'none': (lambda b: 0, 'magic only, no check'),
}


def encode(rec, check='crc32'):
    body = _HDR.pack(MAGIC, 1, STATES[rec.state], ENVS[rec.env], ENVS[rec.tgt], rec.seq,
                     gid_code(rec.gen), gid_code(rec.tgt_gen), rec.store_seq)
    body += b'\x00' * (124 - len(body))
    return body + struct.pack('<I', CHECKS[check][0](body))


def classify(raw, check='crc32'):
    """('blank', None) | ('valid', Rec) | ('torn', None) for a 128-byte slot read."""
    if raw == b'\xff' * REC_SIZE:
        return 'blank', None
    rec = decode(raw, check)
    return ('valid', rec) if rec else ('torn', None)


def decode(raw, check='crc32'):
    if len(raw) != REC_SIZE or raw[:4] != MAGIC:
        return None
    body, (stored,) = raw[:124], struct.unpack('<I', raw[124:])
    if check != 'none' and CHECKS[check][0](body) != stored:
        return None
    magic, ver, st, env, tgt, seq, gen, tgen, sseq = _HDR.unpack(raw[:_HDR.size])
    if ver != 1 or st not in STATE_NAMES or env not in (1, 2) or tgt not in ENV_NAMES:
        return None
    return Rec(seq, STATE_NAMES[st], ENV_NAMES[env], gid_of(gen), ENV_NAMES[tgt], gid_of(tgen), sseq)


# ---------------------------------------------------------------- torn-record study

def torn_study(check, prog_chunk=64, samples=20000, seed=1):
    """How do torn programs and erases of one record read, under a given check?

    Outcomes (counted per read):
      exact   reads valid as the intended record (for erases: the old record)
      OTHER   reads valid as a DIFFERENT record: breaks G1c premise 3
      blank   reads all 0xFF
      torn    non-blank and rejected
    per read, and per torn state as the set of outcomes over all read thresholds
    ('blank+exact' is a state that breaks premise B), over every program transaction
    x nor fault model and every erase fault, plus `samples` seeded random tears (the
    header programmed, a random subset of the other intended 0 bits), plus an
    all-0x00 slot.
    """
    import random
    from collections import Counter

    from nor import ERASE_FAULTS, LEVELS, PROG_FAULTS, Flash
    rng = random.Random(seed)
    want = Rec(7, 'STAGING', 'A', ('g', 5), 'B', ('g', 'B0'), 3)
    old = Rec(6, 'LEAVING', 'A', ('g', 'A0'), 'B', None, 2)
    raw = encode(want, check)
    out = Counter()

    def judge(r, intended):
        kind, rec = classify(r, check)
        if kind == 'valid':
            return 'exact' if rec == intended else 'OTHER'
        return kind

    def state(kind, g, intended):
        seen = {judge(g.read(0, REC_SIZE, t), intended) for t in range(1, LEVELS + 1)}
        for o in seen:
            out[f'{kind}-read:{o}'] += 1
        # premise B: a state that can read blank on one boot and valid on another
        out[f'{kind}-state:' + '+'.join(sorted(seen))] += 1

    tx = Flash(prog_chunk=prog_chunk).transactions(0, raw)
    for j, p in enumerate(tx):
        for f in PROG_FAULTS:
            g = Flash(prog_chunk=prog_chunk)
            for q in tx[:j]:
                g.apply(q)
            g.tear(p, f)
            state('prog', g, want)
    for f in ERASE_FAULTS:
        g = Flash(prog_chunk=prog_chunk)
        g.apply(('prog', 0, encode(old, check)))
        g.tear(('erase', 0), f)
        state('erase', g, old)
    # random tears after the 8-byte header, so the check word (not the magic) decides
    zeros = [i for i in range(64, REC_SIZE * 8) if not (raw[i // 8] >> (i % 8)) & 1]
    for _ in range(samples):
        v = bytearray(raw[:8] + b'\xff' * (REC_SIZE - 8))
        for i in zeros:
            if rng.random() < 0.5:
                v[i // 8] &= ~(1 << (i % 8))
        out['random:' + judge(bytes(v), want)] += 1
    out['all-00:' + judge(bytes(REC_SIZE), want)] += 1
    return out
