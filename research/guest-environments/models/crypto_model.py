#!/usr/bin/env python3
"""Throwaway model: (key, nonce) reuse in chunked AEAD under restores and retries.

SCOPE (added 2026-12-01 after independent review): this is a *symbolic* model.
Keys are tuples of labels standing for KDF inputs, nonces are (index, last-flag)
labels, and plaintexts are strings.  It finds scenarios in which one (key input,
nonce) pair would encrypt two different plaintexts.  It is NOT a cryptographic
implementation, performs no encryption, and proves nothing about a real
construction, its encodings, its RNG or its implementation.  A real design needs
specialist review, published test vectors (e.g. cross-checked with tink-py),
interoperability tests and a rehearsed offline recovery.  Do not build a bespoke
protocol because this model reports "ok".

Each SD file is encrypted in STREAM style: chunk i uses nonce = i || last-flag under
a per-file key.  The ledger maps (key_input, nonce) -> plaintext chunk ever written
to *any* medium (card, host replica, card remanence after delete).  A reuse with a
different plaintext is catastrophic for AES-GCM (keystream XOR + GHASH key recovery).

Schemes
  D_sd      FK = HMAC(SK, env || gen || label), gen = max(gen on SD) + 1
  D_lra     same FK, gen = LRA counter + 1 (counter lives in the flash record)
  D_parent  same FK, gen = parent gen + 1
  P         FK = HKDF(SK, salt=random32, info=ctx || content_tag)   (proposed)
  P_rngfail P with a stuck RNG (salt constant)
  P_notag_rngfail  mutant: no content_tag in info, stuck RNG
  P_nosalt  mutant: no salt (deterministic; equality leak only)
"""
import itertools

SCHEMES = ['D_sd', 'D_lra', 'D_parent', 'P', 'P_rngfail', 'P_notag_rngfail', 'P_nosalt']


class World:
    def __init__(self, scheme):
        self.scheme = scheme
        self.ledger = {}
        self.reuse = []
        self.equal = 0
        self.sd = {}            # gid -> (env, num, content)
        self.lra_counter = {}   # env -> last committed num
        self.flash = {'A': ('a0x', 'a0y'), 'B': ('b0x', 'b0y')}
        self.rng = itertools.count(1)

    def snapshot_device(self):
        return dict(self.lra_counter), dict(self.flash)

    def restore_device(self, snap):
        self.lra_counter, self.flash = dict(snap[0]), dict(snap[1])

    def snapshot_sd(self):
        return dict(self.sd)

    def restore_sd(self, snap):
        self.sd = dict(snap)       # ledger is NOT rolled back: ciphertext survives elsewhere

    def alloc(self, env, parent_num):
        if self.scheme == 'D_sd':
            return 1 + max([n for (e, n, _c) in self.sd.values() if e == env] or [0])
        if self.scheme == 'D_lra':
            return self.lra_counter.get(env, 0) + 1
        if self.scheme == 'D_parent':
            return (parent_num or 0) + 1
        return None

    def key_input(self, env, num, content):
        s = self.scheme
        ctx = (env, 'data')
        if s.startswith('D_'):
            return ('FK', env, num, 'data')
        salt = ('salt', next(self.rng)) if s == 'P' else ('salt', 'STUCK')
        if s == 'P_notag_rngfail':
            return ('FK', salt, ctx)
        if s == 'P_nosalt':
            return ('FK', ctx, content)
        return ('FK', salt, ctx, content)       # P, P_rngfail

    def write_file(self, key, content, chunks):
        for i in range(chunks):
            nonce = (i, i == len(content) - 1)
            prev = self.ledger.get((key, nonce))
            if prev is not None and prev != content[i]:
                self.reuse.append((key, nonce, prev, content[i]))
            elif prev is not None:
                self.equal += 1
            self.ledger[(key, nonce)] = content[i]

    def capture(self, env, parent_num=None, torn=False, num=None):
        content = self.flash[env]
        if num is None:
            num = self.alloc(env, parent_num)
        key = self.key_input(env, num, content)
        self.write_file(key, content, 1 if torn else 2)
        if torn:
            return num
        gid = (env, num, next(self.rng))
        self.sd[gid] = (env, num, content)
        self.lra_counter[env] = max(self.lra_counter.get(env, 0), num or 0)
        return num

    def guest_writes(self, env, tag):
        self.flash[env] = (f'{env}{tag}x', f'{env}{tag}y')


def sc_retry(w):
    """Capture interrupted after chunk 0; guest runs again (stock keyboot, design step 1->3 window); retry."""
    w.guest_writes('A', 1)
    n = w.capture('A', torn=True)
    w.guest_writes('A', 2)
    w.capture('A', num=n if w.scheme.startswith('D_') else None)


def sc_image_restore(w):
    w.guest_writes('A', 1)
    w.capture('A')
    snap = w.snapshot_device()       # owner's full flash image taken here
    w.guest_writes('A', 2)
    w.capture('A')
    w.restore_device(snap)           # full-image rollback (lab procedure)
    w.guest_writes('A', 3)
    w.capture('A')


def sc_store_restore(w):
    w.guest_writes('A', 1)
    w.capture('A')
    snap = w.snapshot_sd()           # older store backup
    w.guest_writes('A', 2)
    w.capture('A')
    w.restore_sd(snap)
    w.guest_writes('A', 3)
    w.capture('A')


def sc_branch(w):
    w.guest_writes('B', 1)
    n1 = w.capture('B')
    w.guest_writes('B', 2)
    w.capture('B')
    w.flash['B'] = ('B1x', 'B1y')    # owner stages the older generation B@n1
    w.guest_writes('B', 3)
    w.capture('B', parent_num=n1)


def sc_reenrol(w):
    w.guest_writes('A', 1)
    w.capture('A')
    w.lra_counter = {}               # LRA erased (erase_flash, re-enrol) with the same store key
    w.sd = {}                        # or: store re-initialised but SK kept
    w.guest_writes('A', 2)
    w.capture('A')


def sc_identical_retry(w):
    """Same plaintext captured twice (no guest run in between)."""
    w.guest_writes('A', 1)
    n = w.capture('A', torn=True)
    w.capture('A', num=n if w.scheme.startswith('D_') else None)


SCENARIOS = [('retry interrupted capture', sc_retry), ('restore older full flash image', sc_image_restore),
             ('restore older store backup', sc_store_restore), ('branch from older generation', sc_branch),
             ('re-enrol / reused generation ids', sc_reenrol), ('identical retry', sc_identical_retry)]


def main():
    width = max(len(s) for s, _ in SCENARIOS)
    print(' ' * width + ' | ' + ' | '.join(f'{s:15s}' for s in SCHEMES))
    for name, fn in SCENARIOS:
        row = []
        for scheme in SCHEMES:
            w = World(scheme)
            fn(w)
            row.append('REUSE!' if w.reuse else ('eq-leak' if w.equal else 'ok'))
        print(f'{name:{width}s} | ' + ' | '.join(f'{r:15s}' for r in row))


if __name__ == '__main__':
    main()
