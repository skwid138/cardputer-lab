"""Byte-level NOR flash model for host-side fault injection.  RESEARCH ONLY.

Not product code and not a device driver: nothing here touches real hardware.  The
flash is a synthetic, sparse 8 MiB address space held in memory (optionally saved
to or loaded from an ordinary file in a temporary directory).

Semantics (GD25Q64-class SPI NOR, as the research notes describe it [I]):
  * erase works on whole 4 KiB sectors and sets every bit to 1 (0xFF);
  * program can only clear bits (new = old AND data); programming a 1 changes nothing;
  * a program is issued as transactions of at most `prog_chunk` bytes that never
    cross a 256-byte page (ESP-IDF `spi_flash_chip_generic_write`, 64-byte
    transactions [V, research README]).

Cells carry a small charge level 0..LEVELS instead of a bit, so interrupted
operations can leave *weak* cells (0 < charge < LEVELS).  A read uses a threshold t
(1..LEVELS): a cell reads 0 when its charge >= t.  Solid cells (charge 0 or LEVELS)
read the same at every threshold; weak cells depend on it.

Read models (named assumptions, chosen by the explorer per boot, never by the code
under test):
  R-CORR    one threshold per sector per boot, either t=1 ("lo": every charged cell
            reads 0) or t=LEVELS ("hi": only fully charged cells read 0).  This is
            the abstract model's "marginal" record lifted to bytes: the record reads
            as its intended content on some boots and as something else on others.
  R-THRESH  any threshold 1..LEVELS per sector per boot.  Cells with more charge
            read 0 first, so reads are nested (a physical sense-threshold shift).
  R-BIT     arbitrary per-bit resolution of weak cells (`flip` mask): the most
            adversarial reading, physically the least plausible.

Interrupted-operation fault models (each an explicit assumption; see FAULTS):
  program:  prefix  - the first half of the transaction's bytes programmed, rest not
            bits    - prefix plus half of the next byte's bits (a torn word)
            weakN   - every bit the transaction would clear gains N charge levels
  erase:    weakN   - every cell loses N charge levels (partially erased; with
                      R-CORR "hi" the sector can look erased while it is not)
            partial - every other byte fully erased, the rest unchanged (garbage)
            zero    - the chip's internal pre-program ran: every cell fully charged
                      (reads 0x00).  Only if the part pre-programs before erasing [?]
            preprog - AN500 case a: pre-program interrupted, "some cells programmed,
                      some erased": half the span fully charged, the rest unchanged
            overerase - AN500 cases b/c: the sector may "appear fully erased" (cells
                      half-charged, as weak2) AND has over-erased cells that leak on
                      shared bitlines (see BITLINE below)
  BITLINE (optional, `phys_block` > 0): while a sector holds over-erased cells, a
            programmed 0 anywhere else in the same physical block may read as 1 (a
            per-boot read choice, `leak`).  Cleared only when that sector is erased to
            completion.  Renesas AN500 Rev.A1 (2024-02-13) section 6.2: "very low
            probability"; physical blocks are "typically 1 to 8 Mbit" and usually not
            in the datasheet.  Vendor statement for generic NOR; no data for this
            board's GD25Q64-class part [V vendor / HW].
"""
from __future__ import annotations

MIB = 1024 * 1024
LEVELS = 4
PAGE = 256

PROG_FAULTS = ('prefix', 'bits', 'weak1', 'weak2', 'weak3')
ERASE_FAULTS = ('weak1', 'weak2', 'weak3', 'partial', 'zero', 'preprog', 'overerase')
LEAK_STRIDE = 16   # a leaky read forces the first byte of every 16-byte line to 0xFF
FAULTS = {
    'prefix': 'interrupted program: the first half of the transaction programmed, the rest untouched',
    'bits': 'interrupted program: prefix plus a partially programmed byte (some of its bits cleared)',
    'weak1': 'interrupted program/erase: affected cells moved 1 of 4 charge levels',
    'weak2': 'interrupted program/erase: affected cells moved 2 of 4 charge levels (half-way)',
    'weak3': 'interrupted program/erase: affected cells moved 3 of 4 charge levels',
    'partial': 'interrupted erase: every other byte erased, the rest still programmed',
    'zero': 'interrupted erase during an internal pre-program: the sector reads 0x00',
    'preprog': 'interrupted erase in its pre-program phase: some cells programmed, some erased (AN500 6.2a)',
    'overerase': 'interrupted erase in its erase/recovery phase: looks erased, lacks margin, '
                 'and over-erased cells leak onto the physical block (AN500 6.2b/c)',
}


class Flash:
    """Sparse NOR flash.  Sectors not in `sec` are pristine (solid 0xFF).

    `span` limits the bytes of each sector the model stores; code under test must
    never read or program beyond it (a sound reduction when the implementation only
    uses the first `span` bytes of each sector: the rest stays 0xFF under every
    operation and fault, because erase faults only act on charged cells and a
    `zero` pre-program fault is applied to the whole span the code reads).
    """

    __slots__ = ('size', 'sector', 'span', 'prog_chunk', 'sec', '_full', 'phys_block', 'leaky')

    def __init__(self, size=8 * MIB, sector=4096, span=256, prog_chunk=64, sec=None,
                 phys_block=0, leaky=frozenset()):
        assert size % sector == 0 and 0 < span <= sector and 0 < prog_chunk <= PAGE
        self.size, self.sector, self.span, self.prog_chunk = size, sector, span, prog_chunk
        self.sec = dict(sec or {})          # idx -> tuple(plane_1 .. plane_LEVELS)
        self._full = (1 << (8 * span)) - 1  # plane_k: bit set <=> charge >= k
        self.phys_block = phys_block        # bytes; 0 = no BITLINE fault
        self.leaky = frozenset(leaky)       # sectors holding over-erased cells

    # ------------------------------------------------------------------ identity
    def key(self):
        return (tuple(sorted(self.sec.items())), self.leaky)

    def copy(self):
        return Flash(self.size, self.sector, self.span, self.prog_chunk, self.sec, self.phys_block, self.leaky)

    # ------------------------------------------------------------------ geometry
    def locate(self, addr, n):
        idx, off = divmod(addr, self.sector)
        if not (0 <= addr and addr + n <= self.size and off + n <= self.span):
            raise ValueError(f'access {addr:#x}+{n} outside the modelled span')
        return idx, off

    def _mask(self, off, n):
        return ((1 << (8 * n)) - 1) << (8 * off)

    def planes(self, idx):
        return self.sec.get(idx) or (0,) * LEVELS

    def _store(self, idx, planes):
        if planes[0]:
            self.sec[idx] = tuple(planes)
        else:
            self.sec.pop(idx, None)

    # ------------------------------------------------------------------ reads
    def read(self, addr, n, t=1, flip=0, leak=False):
        """Read n bytes at threshold t.  `flip` (R-BIT) inverts chosen weak bits;
        `leak` (BITLINE) reads some programmed 0s as 1."""
        idx, off = self.locate(addr, n)
        p = self.planes(idx)
        programmed = p[t - 1]
        if flip:
            programmed ^= flip & (p[0] & ~p[LEVELS - 1])
        if leak and self.is_victim(idx):
            programmed &= ~int.from_bytes((b'\xff' + bytes(LEAK_STRIDE - 1)) * (self.span // LEAK_STRIDE), 'little')
        value = ~programmed & self._full
        return ((value >> (8 * off)) & ((1 << (8 * n)) - 1)).to_bytes(n, 'little')

    def block_of(self, idx):
        return (idx * self.sector) // self.phys_block if self.phys_block else idx

    def is_victim(self, idx):
        return bool(self.phys_block and self.leaky) and idx not in self.leaky and \
            self.block_of(idx) in {self.block_of(i) for i in self.leaky}

    def leak_victims(self):
        """Programmed sectors that share a physical block with an over-erased one."""
        if not (self.phys_block and self.leaky):
            return []
        blocks = {self.block_of(i) for i in self.leaky}
        return sorted(i for i in self.sec if i not in self.leaky and self.block_of(i) in blocks)

    def weak_mask(self, idx):
        p = self.planes(idx)
        return p[0] & ~p[LEVELS - 1]

    def is_weak(self, idx):
        return bool(self.weak_mask(idx))

    def pristine(self, idx):
        """Ground truth: no charge anywhere in the sector (truly erased)."""
        return not self.planes(idx)[0]

    def weak_sectors(self):
        return sorted(i for i in self.sec if self.weak_mask(i))

    # ------------------------------------------------------------------ operations
    def transactions(self, addr, data):
        """Split a program into transactions (<= prog_chunk, never across a page)."""
        out, pos = [], 0
        while pos < len(data):
            a = addr + pos
            n = min(self.prog_chunk, PAGE - (a % PAGE), len(data) - pos)
            out.append(('prog', a, bytes(data[pos:pos + n])))
            pos += n
        return out

    def apply(self, prim):
        """Complete a primitive: ('erase', idx) or ('prog', addr, data)."""
        if prim[0] == 'erase':
            self.sec.pop(prim[1], None)
            self.leaky -= {prim[1]}             # a completed erase includes recovery
            return
        _k, addr, data = prim
        idx, off = self.locate(addr, len(data))
        m = self._targets(off, data)
        self._store(idx, [p | m for p in self.planes(idx)])

    def _targets(self, off, data):
        """Bits a program of `data` at `off` tries to clear (its 0 bits)."""
        v = int.from_bytes(data, 'little') << (8 * off)
        return ~v & self._mask(off, len(data))

    def tear(self, prim, fault):
        """Apply an interrupted primitive with the named fault model."""
        if prim[0] == 'erase':
            self._tear_erase(prim[1], fault)
        else:
            self._tear_prog(prim[1], prim[2], fault)

    def _tear_prog(self, addr, data, fault):
        idx, off = self.locate(addr, len(data))
        p = list(self.planes(idx))
        if fault in ('prefix', 'bits'):
            h = len(data) // 2
            m = self._targets(off, data[:h]) if h else 0
            if fault == 'bits' and h < len(data):
                m |= self._targets(off + h, data[h:h + 1]) & (0x0F << (8 * (off + h)))
            self._store(idx, [x | m for x in p])
            return
        d = int(fault[len('weak'):])
        m = self._targets(off, data)
        ones = self._full
        # charge' = min(LEVELS, charge + d) on targeted cells
        self._store(idx, [p[k] | (m & (p[k - d] if k - d >= 0 else ones)) for k in range(LEVELS)])

    def _tear_erase(self, idx, fault):
        p = self.planes(idx)
        if fault == 'partial':
            keep = int.from_bytes(bytes([0x00, 0xFF]) * (self.span // 2), 'little')
            self._store(idx, [x & keep for x in p])
        elif fault == 'zero':
            self._store(idx, [self._full] * LEVELS)
        elif fault == 'preprog':
            half = (1 << (8 * (self.span // 2))) - 1
            self._store(idx, [x | half for x in p])
        elif fault == 'overerase':
            self._store(idx, [p[k + 2] if k + 2 < LEVELS else 0 for k in range(LEVELS)])
            if self.phys_block:
                self.leaky |= {idx}
        else:
            d = int(fault[len('weak'):])
            # charge' = max(0, charge - d)
            self._store(idx, [p[k + d] if k + d < LEVELS else 0 for k in range(LEVELS)])

    # ------------------------------------------------------------------ backing file
    def save(self, path, t=LEVELS):
        """Write the whole address space, as read at threshold t, to an ordinary file."""
        blank = b'\xff' * self.sector
        with open(path, 'wb') as f:
            for idx in range(self.size // self.sector):
                if idx in self.sec:
                    f.write(self.read(idx * self.sector, self.span, t) + blank[self.span:])
                else:
                    f.write(blank)

    @classmethod
    def load(cls, path, **kw):
        """Load an image file as solid cells (no weak state survives a file)."""
        fl = cls(**kw)
        with open(path, 'rb') as f:
            img = f.read()
        if len(img) != fl.size:
            raise ValueError(f'image is {len(img)} bytes, expected {fl.size}')
        for idx in range(fl.size // fl.sector):
            chunk = img[idx * fl.sector: idx * fl.sector + fl.sector]
            if chunk[fl.span:].count(0xFF) != fl.sector - fl.span:
                raise ValueError(f'sector {idx} has data beyond the modelled span')
            if chunk[:fl.span] != b'\xff' * fl.span:
                fl.apply(('prog', idx * fl.sector, chunk[:fl.span]))
        return fl
