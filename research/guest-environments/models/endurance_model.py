#!/usr/bin/env python3
"""Full-system flash endurance model for guest environments (#9).  RESEARCH ONLY.

The G1c slot study bounded wear in the transaction-record store only.  This model
asks the system question: which 4 KiB erase sectors of the 8 MiB flash are erased
most often under representative switching workloads, and which optimisations change
that.  It is a counting model, not a physical one: it says how often the protocol
*as modelled* erases each sector, never how long a real sector survives.

What is modelled
  * a sector-level 8 MiB flash: per-sector content tokens and erase counters, with
    NOR rules (program only into an erased sector; a bit-clearing "mark", such as the
    magic byte 0xE9 -> 0x00 or an NVS append, needs no erase);
  * the switch transaction's flash writes (protocol P with G1c records, P0-P9):
    record-store erases taken from txn_model.py itself (8 rotating slots by default),
    the outgoing image's magic byte disabled in place, then staging of the shared
    guest app slot, guest data partition and shared `nvs`, then otadata (resident
    layouts), then the enable;
  * staging policies: 'erase-all' (erase the whole region, as Launcher 3.0.0's
    backup restore does), 'erase-extent' (erase every sector the image covers, as
    Launcher 3.0.0's installer does), 'unit' (P as modelled: verified skip per 64 KiB
    unit, sector 0 its own unit) and 'sector' (content-aware per 4 KiB sector,
    blank-aware, stale app tail allowed);
  * guest sessions that rewrite a few data sectors round-robin (a wear-levelling
    filesystem; the cursor lives in the captured image, so it survives a switch) and
    append to one `nvs` page;
  * otadata-only switches between a resident and the guest already staged;
  * an NVS page manager that follows ESP-IDF v5.5.4 (same-value skip; free pages
    used FIFO; garbage collection picks the page with the most unused entries);
  * analytic estimates for MeshCore's SPIFFS (`mcdata`) and for a core-dump crash loop.

What is not modelled: physical wear, retention after cycling, erase-time drift, read
disturb, SD-card wear, filesystem internals beyond the stated approximations,
interrupted operations (txn_model.py covers those), and real guest write rates (the
workloads are labelled assumptions).

Labels used in the output: [V] read in a cited primary source; [S] secondary, or a
primary source for a different part; [I] inference; [A] assumption (a workload or
parameter chosen for the study); [model] a result of this model.

    python3 -I endurance_model.py > ../results/endurance.txt
"""
from __future__ import annotations

import sys
from collections import Counter, deque, namedtuple
from functools import lru_cache
from math import ceil
from pathlib import Path

KIB = 1024
MIB = 1024 * KIB
SECTOR = 4 * KIB
UNIT = 16                    # sectors per 64 KiB block-erase unit
FLASH_BYTES = 8 * MIB
DAY_S = 86_400
YEAR_DAYS = 365.25

# ---------------------------------------------------------------- spec classes

Spec = namedtuple('Spec', 'key endurance erase4k_ms erase64k_ms page_ms label source')

FAMILY = Spec(
    'family', 100_000, (70, 500), (300, 3000), (0.8, 5.0), '[V family]',
    'ESP32-S3 Series Datasheet v2.2 (2026-03-05) sec. 5.7 Table 5-11 Flash Specifications: '
    'program/erase cycles min 100,000; retention min 20 years; 4 KB sector erase 70/500 ms '
    'typ/max; 64 KB block erase 0.3/3 s; page program 0.8/5 ms. "Sourced from the memory '
    'vendor datasheet ... not fully tested in production." The die inside this board\'s '
    'ESP32-S3FN8 is not named')
GD25Q64C = Spec(
    'gd25q64c', 100_000, (50, 300), (200, 1200), (0.6, 2.4), '[V datasheet; S this die]',
    'GigaDevice GD25Q64C datasheet Rev 3.0: 100k cycles, 20-year retention. This board reads '
    'JEDEC C8 4017 (GD25Q64 class); the exact die and revision are unpublished [?]')
DERATED = Spec(
    'derated', 10_000, FAMILY.erase4k_ms, FAMILY.erase64k_ms, FAMILY.page_ms, '[A]',
    'Sensitivity only: a tenfold margin for temperature, retention after cycling, and an '
    'unknown die. Not a datasheet figure')
SPECS = (FAMILY, GD25Q64C, DERATED)

FLASH_READ_MBPS = 20         # [A] DIO 80 MHz reads for compare-before-erase; only for timing

# ---------------------------------------------------------------- layouts

Region = namedtuple('Region', 'name offset size')


def sectors(region):
    return range(region.offset // SECTOR, (region.offset + region.size) // SECTOR)


# Illustrative, after the design study's S0 / S0+R classes (sec. 3.2) with coredump
# folded into Launcher's `test` (sec. 4.6, S1) and an 8-slot G1c record store at the
# end of flash.  The resident layout is today's plan (MeshCore + mcdata + one guest
# slot sized for Bit Pirate + its data).  Not a production layout [I].
RESIDENT_LAYOUT = (
    Region('table', 0x8000, 0x1000),
    Region('nvs', 0x9000, 0x5000),
    Region('otadata', 0xE000, 0x2000),
    Region('launcher', 0x10000, 0x160000),
    Region('resident', 0x170000, 0x170000),     # zbruceli MeshCore, ota_1
    Region('mcdata', 0x2E0000, 0x70000),
    Region('guest', 0x350000, 0x420000),        # shared slot, ota_0 (fits a 3.9 MiB guest)
    Region('gdata', 0x770000, 0x70000),         # shared guest data (`spiffs` label)
    Region('records', 0x7E0000, 0x8000),        # G1c, 8 x 4 KiB slots
    Region('lnvs', 0x7E8000, 0x8000),           # Launcher-private NVS
    Region('lsys', 0x7F0000, 0x10000),          # table copies, key slots, header stash
)
NO_RESIDENT_LAYOUT = (
    Region('table', 0x8000, 0x1000),
    Region('nvs', 0x9000, 0x5000),
    Region('otadata', 0xE000, 0x2000),
    Region('launcher', 0x10000, 0x160000),
    Region('guest', 0x170000, 0x450000),
    Region('gdata', 0x5C0000, 0x70000),
    Region('free', 0x630000, 0x1B0000),
    Region('records', 0x7E0000, 0x8000),
    Region('lnvs', 0x7E8000, 0x8000),
    Region('lsys', 0x7F0000, 0x10000),
)
DYNAMIC = (0x170000, 0x7E0000)   # what layouts may allocate, after Launcher and before the record store
STASH_SECTOR = 0x7F6000 // SECTOR

# ---------------------------------------------------------------- guests [A sizes unless stated]

Guest = namedtuple('Guest', 'key label app_bytes data_used nvs_used data_churn')
GUESTS = {
    'S': Guest('S', 'small tool, 1.0 MiB app, 8 data sectors in use', 1 * MIB, 8, 2, 2),
    'M': Guest('M', 'medium, 2.0 MiB app, 28 data sectors (25%)', 2 * MIB, 28, 3, 4),
    'L': Guest('L', 'Bit Pirate-sized, 3.9 MiB app, full 0x70000 data', int(3.9 * MIB), 112, 4, 8),
    # zbruceli MeshCore v0.5.0: merged image ends at 0x17DD20, app at 0x10000 [V image
    # parse, local note]; ~31% of 448 KiB at its own caps [V migration guide].
    'MC': Guest('MC', 'MeshCore as a guest, 1.43 MiB app, 35 data sectors', 0x16DD20, 35, 3, 6),
    # The same guests with their data on the SD card instead of a flash partition.
    'Lsd': Guest('Lsd', 'L with data on SD', int(3.9 * MIB), 0, 4, 0),
    'Msd': Guest('Msd', 'M with data on SD', 2 * MIB, 0, 3, 0),
}

# ---------------------------------------------------------------- flash simulator

DC = 'dont-care'   # an app-slot sector beyond the image: stale bytes are harmless


class Flash:
    def __init__(self):
        self.tok = [None] * (FLASH_BYTES // SECTOR)   # None = erased (all 0xFF)
        self.erases = Counter()
        self.programs = 0
        self.erased_now = []                          # this transaction's erases, for timing
        self.read_bytes = 0

    def erase(self, s):
        self.erases[s] += 1
        self.tok[s] = None
        self.erased_now.append(s)

    def program(self, s, t):
        assert self.tok[s] is None, f'NOR: sector {s:#x} programmed without an erase'
        self.tok[s] = t
        self.programs += 1

    def mark(self, s, t):
        """A bit-clearing program into a written sector: no erase (magic 0x00, NVS append)."""
        assert self.tok[s] is not None
        self.tok[s] = t


def units_of(secs, first_alone):
    """64 KiB-aligned erase units over a run of sectors; P stages sector 0 on its own."""
    secs = list(secs)
    out, cur = [], []
    if first_alone:
        out.append([secs[0]])
        secs = secs[1:]
    for s in secs:
        if cur and s // UNIT != cur[0] // UNIT:
            out.append(cur)
            cur = []
        cur.append(s)
    if cur:
        out.append(cur)
    return out


def stage(flash, secs, target, mode, first_alone=False):
    """Make flash[secs] hold target (None = erased, DC = anything), erasing only as `mode` must."""
    secs = list(secs)
    assert len(secs) == len(target)
    want = dict(zip(secs, target))
    flash.read_bytes += len(secs) * SECTOR if mode in ('unit', 'sector') else 0
    if mode == 'erase-all':                  # Launcher 3.0.0 restore: erase the whole partition
        for s in secs:
            flash.erase(s)
    elif mode == 'erase-extent':             # Launcher 3.0.0 install: erase what the image covers
        for s in secs:
            if want[s] is not DC:
                flash.erase(s)
    elif mode in ('unit', 'sector'):
        groups = units_of(secs, first_alone) if mode == 'unit' else [[s] for s in secs]
        for g in groups:
            if all(want[s] is DC or flash.tok[s] == want[s] for s in g):
                continue                     # verified skip
            if any(flash.tok[s] is not None for s in g):
                for s in g:                  # one block (or sector) erase covers the group
                    if want[s] is not DC or mode == 'unit':
                        flash.erase(s)
    else:
        raise ValueError(mode)
    for s in secs:
        if want[s] not in (None, DC) and flash.tok[s] != want[s]:
            flash.program(s, want[s])        # asserts the sector was erased above (NOR rule)


def erase_time_ms(erased, spec, which):
    """Erase time for one transaction: aligned full 64 KiB groups as block erases."""
    by_block = Counter(s // UNIT for s in erased)
    t = 0.0
    for _blk, n in by_block.items():
        t += spec.erase64k_ms[which] if n == UNIT else n * spec.erase4k_ms[which]
    return t


# ---------------------------------------------------------------- the system

Policy = namedtuple('Policy', 'key label app data nvs')
POLICIES = {
    'naive': Policy('naive', 'Launcher 3.0.0 primitives: erase image extent; erase whole data/nvs',
                    'erase-extent', 'erase-all', 'erase-all'),
    'unit': Policy('unit', 'P as modelled: verified skip per 64 KiB unit, sector 0 alone',
                   'unit', 'unit', 'unit'),
    'sector': Policy('sector', 'content-aware: per 4 KiB sector, blank-aware, stale app tail',
                     'sector', 'sector', 'sector'),
}


@lru_cache(maxsize=None)
def record_pattern(slots=8, pick='next', firm='copy', switches=48):
    """Per-switch record-slot erases, taken from txn_model.py (uninterrupted A<->B switches)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import txn_model as tm
    from slot_study import count_ops
    kw = dict(firm=firm, slots=slots, pick=pick)
    if firm == 'copy':
        kw['reprogram_torn'] = 'invalid'
    cfg = tm.Cfg('P', **kw)
    s = tm.initial_state(cfg)
    out = []
    for n in range(switches):
        intent = 'B' if n % 2 == 0 else 'A'
        trace, s, status = tm.run_session(s, cfg, {}, intent)
        assert status == 'switched', status
        erases, _progs, _other = count_ops(cfg, trace)
        out.append(erases)
        s, v = tm.guest_run(s, cfg, {}, intent, Counter())
        assert v is None, v
    return tuple(out)


class Env:
    """One environment's content as last captured (the SD generation), plus its data cursor."""

    def __init__(self, name, guest, slot_secs, data_secs):
        self.name, self.guest = name, guest
        base = name.split('/')[0]                        # 'L/a' and 'L/b' share an image
        n_app = ceil(guest.app_bytes / SECTOR)
        assert n_app <= len(slot_secs), f'{name} does not fit the slot'
        self.app = [(base, 'app', i) for i in range(n_app)]
        self.data = [(name, 'd', i, 0) if i < guest.data_used else None for i in range(len(data_secs))]
        self.nvs = [(name, 'n', i, 0) if i < guest.nvs_used else None for i in range(5)]
        self.cursor = guest.data_used % len(data_secs)
        self.version = 0


class System:
    def __init__(self, layout, policy, residents=('R',), records=None, nvs_swap=False,
                 stash=False):
        self.layout = {r.name: r for r in layout}
        self.policy = POLICIES[policy] if isinstance(policy, str) else policy
        self.residents = set(residents) if 'resident' in self.layout else set()
        self.records = records if records is not None else record_pattern()
        self.nvs_swap = nvs_swap          # residents keep their own `nvs` (staged on every switch)
        self.stash = stash                # write sector 0 into a fixed LRA stash sector each switch
        self.flash = Flash()
        self.slot = list(sectors(self.layout['guest']))
        self.gdata = list(sectors(self.layout['gdata']))
        self.nvs = list(sectors(self.layout['nvs']))
        self.rec = list(sectors(self.layout['records']))
        self.ota = list(sectors(self.layout['otadata']))
        self.envs = {}
        self.staged = None                # env whose image/data are in the shared slot
        self.running = None
        self.nvs_owner = None
        self.n_txn = 0
        self.ota_next = 0
        self.sd_write = 0
        self.sd_delta = 0
        self.txn_times = []

    def env(self, name):
        if name not in self.envs:
            g = GUESTS['MC'] if name == 'R' else GUESTS[name.split('/')[0]]
            self.envs[name] = Env(name, g, self.slot, self.gdata)
        return self.envs[name]

    # -- primitive steps
    def _records(self):
        """One transaction's records (LEAVING, STAGING, ACTIVE and their cleanup erases)."""
        for slot, n in self.records[self.n_txn % len(self.records)].items():
            for _ in range(n):
                self.flash.erase(self.rec[slot])
                # the record's program is a few hundred bytes; the next erase clears it
                self.flash.program(self.rec[slot], ('rec', self.n_txn))
        self.n_txn += 1

    def _otadata(self):
        s = self.ota[self.ota_next]
        self.flash.erase(s)
        self.flash.program(s, ('ota', self.ota_next))
        self.ota_next ^= 1

    def _capture(self, e, data=True):
        """P4: capture the outgoing environment's live data (flash) into a new SD generation."""
        live_d = [self.flash.tok[s] for s in self.gdata] if data else e.data
        live_n = [self.flash.tok[s] for s in self.nvs]
        changed = [a != b for a, b in zip(live_d + live_n, e.data + e.nvs)]
        if any(changed):
            self.sd_write += sum(t is not None for t in live_d + live_n) * SECTOR
            self.sd_delta += sum(changed) * SECTOR
        if data:
            e.data = live_d
        e.nvs = live_n

    def _stage_nvs(self, e):
        stage(self.flash, self.nvs, e.nvs, self.policy.nvs)
        self.nvs_owner = e.name

    # -- operations
    def switch(self, target):
        """One switch requested by the owner, as Launcher would carry it out."""
        f = self.flash
        f.erased_now = []
        t = self.env(target)
        if target in self.residents or (target == self.staged and self.running in self.residents):
            # resident <-> the guest already staged: an otadata switch (plus nvs if swapped)
            if self.nvs_swap and self.nvs_owner != target:
                self._capture(self.env(self.nvs_owner), data=False)
                self._stage_nvs(t)
                self._records()
            self._otadata()
        elif target != self.staged:
            self._transaction(t)
        self.txn_times.append(list(f.erased_now))
        self.running = target
        self._session(t)

    def _transaction(self, t):
        f = self.flash
        out = self.envs.get(self.staged)
        s0 = self.slot[0]
        if out is not None and f.tok[s0] is not None:
            if self.stash:
                stage(f, [STASH_SECTOR], [f.tok[s0]], 'erase-all')
            f.mark(s0, ('disabled', f.tok[s0]))           # P3: magic 0xE9 -> 0x00
            self._capture(out)
        if self.nvs_owner is not None and self.nvs_owner != (out.name if out else None):
            self._capture(self.env(self.nvs_owner), data=False)
        tail = None if self.policy.app == 'erase-all' else DC
        app_target = t.app + [tail] * (len(self.slot) - len(t.app))
        stage(f, self.slot, app_target, self.policy.app, first_alone=True)
        stage(f, self.gdata, t.data, self.policy.data)
        self._stage_nvs(t)
        if self.residents:
            self._otadata()                               # P7
        self._records()                                   # all three records of P1, P5, P8
        self.staged = t.name

    def _session(self, t):
        f = self.flash
        if t.name in self.residents:
            return                                        # mcdata wear: see spiffs_estimate()
        g = t.guest
        t.version += 1
        for _ in range(g.data_churn):                     # filesystem block writes
            s = self.gdata[t.cursor]                      # LittleFS erases a block on allocation
            f.erase(s)
            f.program(s, (t.name, 'd', t.cursor, t.version))
            t.cursor = (t.cursor + 1) % len(self.gdata)
        if self.nvs_owner == t.name:                      # one NVS append, no erase
            p = self.nvs[max(0, g.nvs_used - 1)]          # into the active page
            if f.tok[p] is None:
                f.program(p, (t.name, 'n', p, t.version))
            else:
                f.mark(p, (t.name, 'n', p, t.version))


def run(layout, policy, sequence, warm_cycles=2, window=120, **kw):
    """Steady-state per-sector erase rates (erases per switch) over a repeating sequence."""
    sysm = System(layout, policy, **kw)
    for _ in range(warm_cycles):
        for target in sequence:
            sysm.switch(target)
    base = Counter(sysm.flash.erases)
    sysm.txn_times = []
    sysm.sd_write = sysm.sd_delta = 0
    n = 0
    while n < window:
        for target in sequence:
            sysm.switch(target)
            n += 1
    rate = {s: (c - base[s]) / n for s, c in sysm.flash.erases.items() if c - base[s]}
    return sysm, rate, n


def region_of(layout, s):
    for r in layout:
        if s in sectors(r):
            return r.name
    return 'bootloader' if s < 8 else '?'


def summarise(layout, sysm, rate, n, spec=FAMILY):
    regions = Counter()
    hottest = {}
    for s, r in rate.items():
        name = 'stash' if s == STASH_SECTOR else region_of(layout, s)
        regions[name] += r
        if r > hottest.get(name, (0, None))[0]:
            hottest[name] = (r, s)
    times = [(erase_time_ms(e, spec, 0), erase_time_ms(e, spec, 1)) for e in sysm.txn_times]
    return {
        'regions': regions, 'hottest': hottest,
        'peak': max(hottest.items(), key=lambda kv: (kv[1][0], kv[0])) if hottest else ('-', (0, None)),
        'total': sum(rate.values()),
        'erase_s': (sum(t[0] for t in times) / len(times) / 1000, max(t[1] for t in times) / 1000),
        'sd_mib': (sysm.sd_write / n / MIB, sysm.sd_delta / n / MIB),
    }


def years(rate_per_switch, per_day, spec=FAMILY):
    per = rate_per_switch * per_day
    return float('inf') if per == 0 else spec.endurance / per / YEAR_DAYS


# ---------------------------------------------------------------- feasibility of hybrid layouts

def footprint(app_bytes, data=0x70000):
    """A slot rounded up to 64 KiB (app partitions must be 64 KiB aligned) plus its data."""
    return ceil(app_bytes / 0x10000) * 0x10000 + data


def fits(*parts):
    need = sum(parts)
    return need, need <= DYNAMIC[1] - DYNAMIC[0]


# ---------------------------------------------------------------- NVS page manager (ESP-IDF v5.5.4)

class NvsFull(Exception):
    pass


class Nvs:
    """Page-level model of ESP-IDF's NVS: 126 x 32 B entries per 4 KiB page.

    Follows nvs_storage.cpp writeItem() (same-value skip: no write at all) and
    nvs_pagemanager.cpp requestNewPage(): with two or more free pages, activate the
    first free page; otherwise move the live items of the page with the most unused
    entries into a new page and erase it (free pages are reused FIFO).
    """
    ENTRIES = 126

    def __init__(self, pages):
        self.n = pages
        self.next_free = [0] * pages
        self.used = [0] * pages
        self.live = [set() for _ in range(pages)]
        self.loc, self.span, self.key_iid, self.val = {}, {}, {}, {}
        self.free = deque(range(pages))
        self.order = []                 # non-free pages, oldest first (mPageList)
        self.erases = Counter()
        self.writes = 0
        self.iid = 0
        self.active = None
        self._activate()

    def _activate(self):
        if not self.free:
            raise NvsFull('no free page')
        self.active = self.free.popleft()
        self.order.append(self.active)

    def _place(self, iid, span):
        p = self.active
        if self.next_free[p] + span > self.ENTRIES:
            return False
        self.next_free[p] += span
        self.used[p] += span
        self.live[p].add(iid)
        self.loc[iid] = p
        return True

    def _request_new_page(self):
        if len(self.free) >= 2:
            return self._activate()
        victim, best = None, 0
        for p in self.order:            # first page with the most unused entries
            unused = self.ENTRIES - self.used[p]
            if unused > best:
                victim, best = p, unused
        if victim is None:
            raise NvsFull('no reclaimable entries')
        self._activate()
        for iid in sorted(self.live[victim]):
            assert self._place(iid, self.span[iid])
        self.live[victim] = set()
        self.next_free[victim] = self.used[victim] = 0
        self.erases[victim] += 1
        self.order.remove(victim)
        self.free.append(victim)

    def _drop(self, iid):
        p = self.loc.pop(iid)
        self.used[p] -= self.span.pop(iid)
        self.live[p].discard(iid)

    def set(self, key, value, span=1):
        old = self.key_iid.get(key)
        if old is not None and self.val[key] == value and self.span[old] == span:
            return False                # nvs_storage.cpp: unchanged value, nothing written
        self.iid += 1
        iid = self.iid
        self.span[iid] = span
        if not self._place(iid, span):
            self._request_new_page()
            if not self._place(iid, span):
                raise NvsFull(key)
        self.writes += span
        self.key_iid[key], self.val[key] = iid, value
        if old is not None:
            self._drop(old)
        return True

    def erase_key(self, key):
        iid = self.key_iid.pop(key, None)
        if iid is not None:
            self.val.pop(key)
            self._drop(iid)


def str_span(n_bytes):
    """A string or blob item: one header entry plus 32-byte data entries."""
    return 1 + ceil(n_bytes / 32)


def nvs_launcher_switching(pages=5, fill=0.6, bonds=0, bond_bytes=96, switches=2000):
    """Today's Launcher (no environment manager): page erases per app switch in shared `nvs`.

    Per switch [V Launcher 3.0.0]: saveIntoNVS() rewrites ~25 settings (only last_app
    changes); the BLE-bond swap rewrites the owner tag and, with bonds, stashes the
    live nimble_bond blobs and restores the target's.  `fill` is the fraction of the
    usable entries ((pages - 1) x 126) already held by static items [A].
    """
    nvs = Nvs(pages)
    static = int(fill * (pages - 1) * Nvs.ENTRIES)
    for i in range(static // 4):
        nvs.set(('static', i), 0, span=4)
    for i in range(static % 4):
        nvs.set(('static1', i), 0)
    apps = ('MeshCore', 'BitPirate')
    for k in range(bonds):                       # both apps have paired once
        for a in apps:
            nvs.set(('stash', a, k), (a, k), span=str_span(bond_bytes))
    base_erases, base_writes = sum(nvs.erases.values()), nvs.writes
    for n in range(switches):
        frm, to = apps[n % 2], apps[(n + 1) % 2]
        nvs.set(('launcher', 'last_app'), to, span=str_span(len(to) + 1))
        for k in range(bonds):                   # stash live bonds of `frm`, restore `to`
            nvs.set(('stash', frm, k), (frm, k, n), span=str_span(bond_bytes))
            nvs.erase_key(('live', k))
            nvs.set(('live', k), (to, k, n), span=str_span(bond_bytes))
            nvs.erase_key(('stash', to, k))
        nvs.set(('l_bonds', 'owner'), to, span=str_span(len(to) + 1))
    erases = sum(nvs.erases.values()) - base_erases
    hottest = max(nvs.erases.values()) if nvs.erases else 0
    return {'page_erases/switch': erases / switches,
            'hottest_page/switch': hottest / switches,
            'entries/switch': (nvs.writes - base_writes) / switches,
            'entries/erase': (nvs.writes - base_writes) / erases if erases else float('inf')}


# ---------------------------------------------------------------- MeshCore mcdata (SPIFFS), analytic

SPIFFS_PAGE = 256             # [V] CONFIG_SPIFFS_PAGE_SIZE=256, arduino-esp32 2.0.17 sdkconfig
SPIFFS_DATA_PER_PAGE = SPIFFS_PAGE - 5          # page header: obj_id, span_ix, flags [I]
SPIFFS_PAGES_PER_BLOCK = 16                      # 4 KiB logical block / 256 B page
SPIFFS_USABLE_PAGES = SPIFFS_PAGES_PER_BLOCK - 1  # one object-lookup page per block [I]
SPIFFS_IX_IN_HEADER = 103                        # data-page refs in an index header page [I]
SPIFFS_IX_PER_PAGE = 124                         # in a further index page [I]
MSGS_BYTES = 96 * 188         # zbruceli store.h: MSG_LOG_SIZE 96, sizeof(Msg) 188 [V fields; I size]
CONTACTS_BYTES = 100 * 152    # upstream DataStore: 152-byte records, up to 100 contacts [V]


def spiffs_pages(file_bytes, rename=False):
    data = ceil(file_bytes / SPIFFS_DATA_PER_PAGE)
    ix = 1 + max(0, ceil((data - SPIFFS_IX_IN_HEADER) / SPIFFS_IX_PER_PAGE))
    return data + ix + (1 if rename else 0)


def spiffs_estimate(msg_saves, contact_saves, part_bytes=0x70000, utilisation=0.31):
    """Block erases per day per block of a SPIFFS partition (static wear levelling assumed even).

    Garbage-collection write amplification is approximated as 1/(1 - utilisation) [I];
    SPIFFS's erase-age weighting also moves static blocks, so the true factor is higher.
    """
    pages = msg_saves * spiffs_pages(MSGS_BYTES, rename=True) + contact_saves * spiffs_pages(CONTACTS_BYTES)
    blocks = part_bytes // SECTOR
    wa = 1 / (1 - utilisation)
    per_block = pages * wa / SPIFFS_USABLE_PAGES / blocks
    return per_block


# ---------------------------------------------------------------- core-dump crash loop

def crash_loop_days(period_s, spec=FAMILY):
    """ESP-IDF core_dump_flash.c erases the first sectors of the coredump partition on every panic."""
    return spec.endurance * period_s / DAY_S


# ---------------------------------------------------------------- report

WORKLOADS = (
    # key, layout, sequence, description
    ('resident<->guest', RESIDENT_LAYOUT, ('L', 'R'), 'MeshCore resident <-> one guest (L) already staged'),
    ('resident<->guest, nvs swapped', RESIDENT_LAYOUT, ('L', 'R'), 'as above, but each side keeps its own nvs'),
    ('two guests', RESIDENT_LAYOUT, ('L', 'M'), 'L <-> M through the shared slot'),
    ('three guests', RESIDENT_LAYOUT, ('L', 'M', 'S'), 'L -> M -> S -> L ...'),
    ('mixed', RESIDENT_LAYOUT, ('L', 'R', 'M', 'R'), 'L, resident, M, resident, ...'),
    ('profiles', RESIDENT_LAYOUT, ('L/a', 'L/b'), 'same image (L), two data profiles'),
    ('no resident: MC<->L', NO_RESIDENT_LAYOUT, ('MC', 'L'), 'MeshCore and L both staged'),
)
RATES = (1, 5, 20, 100)


def fmt_s(x):
    return f'{x:.1f}' if x < 10 else f'{x:.0f}'


def fmt_years(y):
    return '   inf' if y == float('inf') else (f'{y:6.0f}' if y >= 10 else f'{y:6.1f}')


def report(out=sys.stdout):
    p = lambda *a: print(*a, file=out)  # noqa: E731
    p('# Full-system flash endurance model (research only; counts erases, not physics)')
    p()
    p('## Spec classes')
    for s in SPECS:
        p(f'- {s.key} {s.label}: endurance {s.endurance:,} cycles/sector; 4 KiB erase '
          f'{s.erase4k_ms[0]}/{s.erase4k_ms[1]} ms; 64 KiB erase {s.erase64k_ms[0]}/{s.erase64k_ms[1]} ms. '
          f'{s.source}.')
    p()
    p('## 1. Record store (from txn_model.py, uninterrupted switches) [model]')
    for slots, pick, firm in ((8, 'next', 'copy'), (8, 'first', 'copy'), (2, 'first', 'rp')):
        pat = record_pattern(slots, pick, firm)
        tot = Counter()
        for c in pat:
            tot.update(c)
        name = {'copy': 'G1c', 'rp': 'G1 (premise R)'}[firm]
        p(f'- {name}, {slots} slots, pick={pick}: {sum(tot.values()) / len(pat):.2f} erases/switch, '
          f'hottest slot {max(tot.values()) / len(pat):.2f}/switch')
    p()
    p('## 2. Per-region erase rates by workload and staging policy [model; workloads A]')
    p('rates are erases per *switch* for the hottest sector of each region; "years" = years until that')
    p('sector reaches the family spec (100k) at the stated switches/day; "10k" = derated sensitivity [A].')
    p('staging erase time is per switch, family timings, typ mean / worst max; SD = MiB written per switch')
    p('(full sparse generation / changed sectors only).')
    for key, layout, seq, desc in WORKLOADS:
        p()
        p(f'### {key}: {desc}; sequence {"->".join(seq)}')
        p('| policy | hottest region: sector (erases/switch) | guest | gdata | nvs | records | otadata | '
          'total/switch (x content-aware) | erase s typ/max | SD MiB | years @1/5/20/100 per day | 10k @20/day |')
        p('|---|---|---|---|---|---|---|---|---|---|---|---|')
        runs = {pol: run(layout, pol, seq, nvs_swap='nvs swapped' in key) for pol in ('naive', 'unit', 'sector')}
        least = summarise(layout, *runs['sector'])['total']
        for pol, (sysm, rate, n) in runs.items():
            sm = summarise(layout, sysm, rate, n)
            peak_name, (peak, peak_s) = sm['peak']
            h = lambda r: f'{sm["hottest"].get(r, (0, 0))[0]:.2f}'  # noqa: E731
            ys = '/'.join(fmt_years(years(peak, d)).strip() for d in RATES)
            y10 = fmt_years(years(peak, 20, DERATED)).strip()
            p(f'| {pol} | {peak_name}: {peak_s * SECTOR:#x} ({peak:.2f}) | {h("guest")} | {h("gdata")} | '
              f'{h("nvs")} | {h("records")} | {h("otadata")} | {sm["total"]:.1f} ({sm["total"] / least:.2f}) | '
              f'{sm["erase_s"][0]:.1f}/{fmt_s(sm["erase_s"][1])} | {sm["sd_mib"][0]:.2f}/{sm["sd_mib"][1]:.2f} | '
              f'{ys} | {y10} |')
    p()
    p('## 3. Optimisations isolated [model]')
    p('### 3a. Content-aware staging, MeshCore <-> L with no resident (images 1.43 and 3.9 MiB)')
    for pol in ('naive', 'unit', 'sector'):
        sysm, rate, n = run(NO_RESIDENT_LAYOUT, pol, ('MC', 'L'))
        slot = [rate.get(s, 0) for s in sysm.slot]
        ever = sum(1 for r in slot if r)
        sm = summarise(NO_RESIDENT_LAYOUT, sysm, rate, n)
        p(f'- {pol}: guest-slot erases/switch {sum(slot):.0f} (sectors with any steady-state erase: {ever}); '
          f'hottest guest sector {max(slot):.2f}; erase time typ {sm["erase_s"][0]:.1f} s; '
          f'compare reads {sysm.flash.read_bytes / max(1, sysm.n_txn) / MIB:.1f} MiB/transaction '
          f'(~{sysm.flash.read_bytes / max(1, sysm.n_txn) / (FLASH_READ_MBPS * 1e6):.2f} s at {FLASH_READ_MBPS} MB/s [A])')
    p('### 3b. Same image, two data profiles (sector 0 is rewritten on every transaction)')
    for pol in ('unit', 'sector'):
        sysm, rate, n = run(RESIDENT_LAYOUT, pol, ('L/a', 'L/b'))
        slot = [rate.get(s, 0) for s in sysm.slot]
        p(f'- {pol}: guest-slot erases/switch {sum(slot):.0f}; sector 0 {slot[0]:.2f}; '
          f'other app sectors max {max(slot[1:]):.2f}')
    p('### 3c. A fixed LRA header-stash sector written on every transaction')
    for stash in (False, True):
        sysm, rate, n = run(RESIDENT_LAYOUT, 'sector', ('L', 'M'), stash=stash)
        p(f'- stash={stash}: stash sector {rate.get(STASH_SECTOR, 0):.2f}/switch; guest sector 0 '
          f'{rate.get(sysm.slot[0], 0):.2f}/switch')
    p('### 3d. Hybrid resident layouts and slot caches (8 MiB; dynamic area '
      f'{(DYNAMIC[1] - DYNAMIC[0]) / MIB:.2f} MiB after Launcher, records, lnvs, lsys) [model, sizes A/V]')
    mc = footprint(GUESTS['MC'].app_bytes)
    for label, parts in (
        ('MeshCore resident + shared slot for L (today\'s plan)', (mc, footprint(GUESTS['L'].app_bytes))),
        ('MeshCore + L both resident + shared slot for M', (mc, footprint(GUESTS['L'].app_bytes),
                                                           footprint(GUESTS['M'].app_bytes))),
        ('MeshCore + S resident + shared slot for L', (mc, footprint(GUESTS['S'].app_bytes),
                                                      footprint(GUESTS['L'].app_bytes))),
        ('MeshCore + S resident + shared slot for M', (mc, footprint(GUESTS['S'].app_bytes),
                                                      footprint(GUESTS['M'].app_bytes))),
        ('MeshCore resident + two cache slots for M', (mc, 2 * footprint(GUESTS['M'].app_bytes))),
        ('MeshCore resident + two cache slots for S', (mc, 2 * footprint(GUESTS['S'].app_bytes))),
        ('no resident: two cache slots, L + MeshCore-sized', (footprint(GUESTS['L'].app_bytes), mc)),
    ):
        need, ok = fits(*parts)
        p(f'- {label}: {need / MIB:.2f} MiB -> {"fits" if ok else "does NOT fit"}')
    p('- a resident (or cached) environment needs no staging: switching to it is one otadata erase')
    p('  (0.50/switch on each otadata sector), against >= 1 erase per switch on every staged sector.')
    p('- k rotating staging slots with LRU and g guests in round robin [I, arithmetic]: g <= k -> no staging')
    p('  after warm-up; g > k -> every switch stages, so each slot is restaged every k switches (1/k per')
    p('  switch per sector). Only S-sized guests fit two slots beside the MeshCore resident (above).')
    p('### 3e. Guest data on the SD card instead of a flash partition (L <-> M)')
    for seq in (('L', 'M'), ('Lsd', 'Msd')):
        sysm, rate, n = run(RESIDENT_LAYOUT, 'sector', seq)
        sm = summarise(RESIDENT_LAYOUT, sysm, rate, n)
        h = lambda r: sm['hottest'].get(r, (0, 0))[0]  # noqa: E731
        p(f'- {"->".join(seq)}: gdata hottest {h("gdata"):.2f}, guest {h("guest"):.2f}, nvs {h("nvs"):.2f}; '
          f'total {sm["total"]:.0f} erases/switch; erase time typ {sm["erase_s"][0]:.1f} s; '
          f'SD capture {sm["sd_mib"][0]:.2f} MiB/switch')
    p()
    p('## 4. Shared `nvs` under today\'s Launcher (no environment manager) [model of IDF v5.5.4 policy]')
    p('| fill (static entries / usable) | bonds | entries written/switch | page erases/switch | '
      'hottest page/switch | years @20/day (100k) |')
    p('|---|---|---|---|---|---|')
    for fill in (0.3, 0.6, 0.8, 0.9, 0.95):
        for bonds in (0, 3):
            try:
                r = nvs_launcher_switching(fill=fill, bonds=bonds)
            except NvsFull:
                p(f'| {fill:.2f} | {bonds} x 96 B | NVS full (ESP_ERR_NVS_NOT_ENOUGH_SPACE) | - | - | - |')
                continue
            p(f'| {fill:.2f} | {bonds} x 96 B | {r["entries/switch"]:.1f} | {r["page_erases/switch"]:.3f} | '
              f'{r["hottest_page/switch"]:.3f} | {fmt_years(years(r["hottest_page/switch"], 20)).strip()} |')
    p()
    p('## 5. Resident MeshCore `mcdata` (SPIFFS), analytic [I; workload A]')
    p(f'- /msgs full log {MSGS_BYTES:,} B -> {spiffs_pages(MSGS_BYTES, True)} pages per save (temp file, '
      f'remove, rename); /contacts3 at 100 contacts {CONTACTS_BYTES:,} B -> {spiffs_pages(CONTACTS_BYTES)} pages')
    p('| workload (message saves, contact saves per day) | 0x70000 (448 KiB): erases/block/day, years | '
      '0x180000 (1.5 MiB, original): erases/block/day, years |')
    p('|---|---|---|')
    for label, m, c in (('quiet', 20, 20), ('active', 200, 200), ('busy', 1000, 1000), ('saturated', 5000, 5000)):
        a = spiffs_estimate(m, c, 0x70000)
        b = spiffs_estimate(m, c, 0x180000)
        p(f'| {label} ({m}, {c}) | {a:.1f}, {fmt_years(FAMILY.endurance / a / YEAR_DAYS).strip()} | '
          f'{b:.1f}, {fmt_years(FAMILY.endurance / b / YEAR_DAYS).strip()} |')
    p()
    p('## 6. Core-dump crash loop (any build with coredump-to-flash and a coredump partition) [V mechanism; A period]')
    for period in (1, 3, 10, 30, 60):
        p(f'- one panic every {period:>2} s: first coredump sector reaches 100k after '
          f'{crash_loop_days(period):.1f} days (10k: {crash_loop_days(period, DERATED):.2f} days)')


if __name__ == '__main__':
    report()
