"""Byte-level fault model of stock M5Launcher 3.0.0's data flows and of minimal safeguards.  RESEARCH ONLY.

Not product code, not a mandated implementation, never a cardlab dependency, and not
evidence about a device.  Every result is [model]: a statement about the flows *as
modelled* here, under the named fault assumptions.

What is reused rather than re-implemented:
  harness/nor.py        NOR erase/program semantics and torn-operation faults
  harness/sdcard.py     the SD store and its SD-TORN / SD-REVERT / SD-ROT / SD-ABSENT faults
  cardlab.partitions    partition-table parsing and validity (what the bootloader accepts)
  cardlab.otadata       the bootloader's otadata selection
  cardlab.image         `_compacted_offsets`, Launcher's delete compaction
  firmware-catalog      `inspect_images.try_install`, Launcher's install placement

Scale.  Every partition in the modelled layouts is 64 KiB-granular, so one model sector
stands for 64 KiB of real flash (`SCALE`): an erase-count per model sector equals the
erase count of each real 4 KiB sector in that range.  The partition table, otadata and the
lifecycle record keep their own model sectors.  Each content sector carries a 16-byte unit:
an app image is three units (header with the magic byte, body, appended hash); a data
partition is one unit per sector, tagged (app, version, index) for the *oracle* only.  The
Launcher code under test never decodes a unit: it reads, hashes and copies bytes.

Stock flows follow Launcher 3.0.0 (`4b06de691df15b0fe6a9f09f56d1d107bbf32b12`); citations
are file:line at that commit.  Boot follows the Launcher keyboot (myLibBuilder `0e6e513`,
`bootloader_start.c:103-165`) and ESP-IDF v5.5.4 (`bootloader_utility.c:379-470, 491-515,
579-629`).

Named assumptions (each a limitation):
  * NOR faults are solid (`prefix`, `bits`, `partial`, `preprog`): a torn sector reads the
    same on every boot.  Marginal cells (premise B / R) are the protocol-P harness's subject
    and are not re-explored here.
  * NVS is an atomic key-value store (ESP-IDF NVS is designed for power-loss safety per
    entry [S]); its page format is not modelled.  `nvs_flash_erase` wipes all of it.
  * SD writes made before a Launcher session starts are durable (`sdcard.SD.settle`), the
    harness's optimistic assumption; SD-REVERT applies only to the current session.
  * An app's own writes are atomic: the model checks the state it starts on and records the
    version it leaves after a clean exit.  Unflushed runtime state is out of scope.
  * The bootloader's own otadata write and Launcher's NVS writes are not crash points.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import struct
import sys
import zlib
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
for _p in (HERE.parent / 'harness', REPO / 'tools' / 'cardlab' / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from cardlab.image import _compacted_offsets  # noqa: E402
from cardlab.otadata import _valid_entry as ota_valid_entry  # noqa: E402
from cardlab.otadata import select_boot_slot  # noqa: E402
from cardlab.partitions import Partition, PartitionTableError, parse_partition_table  # noqa: E402
from nor import Flash  # noqa: E402
from sdcard import SD, SDAbsent  # noqa: E402

_spec = importlib.util.spec_from_file_location('inspect_images', REPO / 'research/firmware-catalog/inspect_images.py')
ii = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ii)

# ---------------------------------------------------------------- geometry

SECTOR = 0x1000
SCALE = 0x10000                 # real bytes per model sector
FLASH_SIZE = 0x800000           # the real chip
SPAN = 512                      # modelled bytes per sector (the table needs the most)
UNIT = 16                       # bytes of a content unit
TABLE = 0x180000                # model sector of the partition table (real 0x8000)
OTA = (0x181000, 0x182000)      # otadata, two sectors (real 0xE000, 0xF000)
REC = (0x183000, 0x184000)      # hardened: the lifecycle record, A/B (a dedicated partition)
MODEL_SIZE = 0x185000

FIXED = (
    ('nvs', 1, 0x02, 0x9000, 0x5000),
    ('otadata', 1, 0x00, 0xE000, 0x2000),
    ('app0', 0, 0x20, 0x10000, 0x150000),       # Launcher (the keyboot's test app)
    ('coredump', 1, 0x03, 0x160000, 0x10000),
)
LAYOUTS = {
    # Post-Stage-8 layout: resident MeshCore (ota_0) + its data, Bit Pirate guest (ota_1) + spiffs.
    'C/S2': FIXED + (('meshco', 0, 0x10, 0x170000, 0x170000), ('mcdata', 1, 0x82, 0x2E0000, 0x70000),
                     ('bitpir', 0, 0x11, 0x350000, 0x3E0000), ('spiffs', 1, 0x82, 0x730000, 0x70000)),
    # R-data with MeshCore's app offloaded: mcdata stays, the guest is the only (ota_0) app
    # (replay step c's placement).
    'R-data': FIXED + (('mcdata', 1, 0x82, 0x170000, 0x70000), ('spiffs', 1, 0x82, 0x1E0000, 0x70000),
                       ('bitpir', 0, 0x10, 0x250000, 0x3E0000)),
    # D: Launcher plus one managed app (ota_0) and its data; MeshCore's data lives on SD.
    'D': FIXED + (('bitpir', 0, 0x10, 0x170000, 0x3E0000), ('spiffs', 1, 0x82, 0x550000, 0x70000)),
}

APPS = ('meshcore', 'bitpirate', 'meshtastic')
CODE = {a: i + 1 for i, a in enumerate(APPS)}
APP_OF = {v: k for k, v in CODE.items()}
PKG = {
    # path on SD, Launcher label, app slot, the data label the firmware mounts
    'meshcore': dict(path='/fw/meshcore.bin', label='meshco', slot=0x170000, mount='mcdata'),
    'bitpirate': dict(path='/fw/bit_pirate.bin', label='bitpir', slot=0x3E0000, mount='spiffs'),
    'meshtastic': dict(path='/fw/meshtastic.bin', label='mshtst', slot=0x220000, mount='spiffs'),
}
GUEST_DATA_PLAN = [{'label': 'spiffs', 'subtype': 0x82, 'size': 0x70000, 'payload': False}]


def maddr(real):
    """Model address of a real 64 KiB-aligned offset."""
    assert real % SCALE == 0 and real >= 0x10000, hex(real)
    return (real // SCALE) * SECTOR


def nsec(size):
    assert size % SCALE == 0, hex(size)
    return size // SCALE


# ---------------------------------------------------------------- content

def image_units(app, magic=0xE9):
    """Header (magic first), body, and a hash over both with the magic as 0xE9 (an appended
    SHA-256 stand-in), so an image written with magic 0xFF becomes valid only when enabled."""
    head = bytes([magic]) + b'IMG' + bytes([CODE[app]]) + app.encode()[:11].ljust(11, b'\0')
    body = b'BODY' + bytes([CODE[app]]) + bytes(11)
    tail = hashlib.sha256(b'\xe9' + head[1:] + body).digest()[:UNIT]
    return [head, body, tail]


def package_bytes(app):
    return b''.join(image_units(app))


def data_unit(app, ver, idx):
    b = b'DAT' + bytes([CODE[app], idx]) + struct.pack('<I', ver) + bytes(3)
    return b + struct.pack('<I', zlib.crc32(b))


def fs_state(units):
    """Oracle: ('ok', app, ver) | ('blank',) | ('torn',) for a data partition's units."""
    if all(u == b'\xff' * UNIT for u in units):
        return ('blank',)
    seen = set()
    for i, u in enumerate(units):
        if len(u) != UNIT or u[:3] != b'DAT' or zlib.crc32(u[:12]) != struct.unpack('<I', u[12:])[0]:
            return ('torn',)
        if u[4] != i or u[3] not in APP_OF:
            return ('torn',)
        seen.add((APP_OF[u[3]], struct.unpack('<I', u[5:9])[0]))
    return ('ok', *seen.pop()) if len(seen) == 1 else ('torn',)


def blob_state(blob, n):
    """Oracle view of a raw partition image (a backup file)."""
    if blob is None or len(blob) != n * UNIT:
        return ('torn',)
    return fs_state([blob[i * UNIT:(i + 1) * UNIT] for i in range(n)])


# ---------------------------------------------------------------- partition table, otadata

def table_bytes(entries):
    raw = b''.join(b'\xaa\x50' + bytes([t, s]) + struct.pack('<II', o, z) + lbl.encode().ljust(16, b'\0') + bytes(4)
                   for lbl, t, s, o, z in sorted(entries, key=lambda e: e[3]))
    return raw + b'\xeb\xeb' + b'\xff' * 14 + hashlib.md5(raw).digest()


def read_table(fl):
    """The table in force, as (label, type, subtype, offset, size) tuples, or None when the
    bootloader would refuse it (bootloader_start.c:90-93 -> reset loop)."""
    blob = fl.read(TABLE, SPAN) + b'\xff' * (0xC00 - SPAN)
    try:
        t = parse_partition_table(blob, flash_size=FLASH_SIZE)
    except PartitionTableError:
        return None
    if not t.valid:
        return None
    return tuple((p.label, p.type, p.subtype, p.offset, p.size) for p in t.partitions)


def ota_entry(seq, state=0xFFFFFFFF):
    crc = zlib.crc32(struct.pack('<I', seq), 0xFFFFFFFF) & 0xFFFFFFFF
    return struct.pack('<I20sII', seq, b'\xff' * 20, state, crc)


def ota_view(fl):
    """otadata as the bootloader reads it (two 4 KiB sectors, one entry each)."""
    return fl.read(OTA[0], 32) + b'\xff' * (SECTOR - 32) + fl.read(OTA[1], 32)


def ota_apps(table):
    return sorted((e for e in table if e[1] == 0 and 0x10 <= e[2] < 0x20), key=lambda e: e[2])


# ---------------------------------------------------------------- state

class St:
    """Flash + SD + NVS + oracle bookkeeping.

    ghost[app] = (ver, keep, fresh_ok): the version the app last left after a clean exit;
    whether it must stay findable (False once the owner explicitly discarded it); whether
    the owner deliberately chose a fresh start for it."""
    __slots__ = ('fl', 'sd', 'nvs', 'ghost', 'ctr')

    def __init__(self, fl, sd, nvs, ghost, ctr):
        self.fl, self.sd, self.nvs, self.ghost, self.ctr = fl, sd, nvs, ghost, ctr

    def copy(self):
        return St(self.fl.copy(), self.sd.copy(), self.nvs, self.ghost, self.ctr)

    def key(self):
        return (self.fl.key(), self.sd.key(), self.nvs, self.ghost, self.ctr)

    def g(self, app):
        return dict(self.ghost).get(app, (0, False, False))

    def set_g(self, app, val):
        d = dict(self.ghost)
        d[app] = val
        self.ghost = tuple(sorted(d.items()))

    def nvs_get(self, key, default=None):
        return dict(self.nvs).get(key, default)


def app_num(path):
    """Launcher's appNum: CRC-32 of the SD path (backup_manager.cpp:33-43)."""
    return f'{zlib.crc32(path.encode()) & 0xFFFFFFFF:08x}'


def index_doc(entries):
    """/bkp/backupData.json (backup_manager.cpp:79-120)."""
    return json.dumps({'Installed': entries}, separators=(',', ':')).encode()


# ---------------------------------------------------------------- designs

class Design:
    """Which Launcher is modelled.

    kind     'stock' (3.0.0) or 'hardened' (the minimal capability set).
    gate     how a hardened op keeps the guest from booting while its data is in flux:
             'magic'   write the image with magic 0xFF (or program 0xE9 -> 0x00) and enable it last;
             'otadata' clear otadata instead (shown insufficient: the bootloader then boots ota_0);
             'none'    stock ordering (boot target set before the data is restored).
    record   where the hardened record (ownership + interruption) lives: 'dedicated' (its own
             flash region, outside every partition an op erases or moves) or 'nvs'.
    unknown  how a hardened op treats a data partition with no recorded owner:
             'refuse' (fail closed) or 'free'.
    slots    'dynamic' (Launcher's delete/compact/install with table writes) or 'fixed' (a
             guest slot and a data slot written in place; no routine table write).
    barrier  require a capture to be re-verified in a later session before its source is
             overwritten (closes SD-REVERT at the cost of a reboot per replace).

    Launcher's own settings (stored in its config; the device's values were not read).  The
    defaults are Launcher's (main.cpp:161-162, 167):
    boot_to_app  the boot screen's countdown launches an app (`bootToApp`; app_registry.cpp:297-302);
    auto_backup  delete asks the backup question and install asks "Restore Data / Fresh Install"
                 (`autoBackup`); without it delete never asks and install restores unasked
                 (app_registry.cpp:438; sd_functions.cpp:678-689).
    `bootTimer` (4 s; the countdown is 1 s + bootTimer) only sets the countdown's length.
    """

    def __init__(self, kind='stock', gate='magic', record='dedicated', unknown='refuse', slots='dynamic',
                 barrier=False, boot_to_app=True, auto_backup=True):
        assert kind in ('stock', 'hardened') and gate in ('magic', 'otadata', 'none')
        assert record in ('dedicated', 'nvs') and unknown in ('refuse', 'free') and slots in ('dynamic', 'fixed')
        self.kind, self.gate, self.record, self.unknown, self.slots, self.barrier = (
            kind, gate, record, unknown, slots, barrier)
        self.boot_to_app, self.auto_backup = boot_to_app, auto_backup

    @property
    def hardened(self):
        return self.kind == 'hardened'

    def __repr__(self):
        settings = ''.join(f',{k}=False' for k in ('boot_to_app', 'auto_backup') if not getattr(self, k))
        if not self.hardened:
            return f'stock({settings[1:]})' if settings else 'stock'
        return f'hardened(gate={self.gate},record={self.record},unknown={self.unknown},slots={self.slots}' + (
            ',barrier' if self.barrier else '') + settings + ')'


STOCK = Design()
HARDENED = Design('hardened')
HARDENED_FIXED = Design('hardened', slots='fixed')


# ---------------------------------------------------------------- initial states

def initial(layout='C/S2', design=STOCK, sd_present=True, otadata_slot=0, guest='bitpirate'):
    """A synthetic device in the named layout.  C/S2 mirrors the post-Stage-8 links
    (`s_meshco = spiffs`, `s_bitpir = spiffs`, from a read-only registry read; see #77); the
    /bkp index contents are synthetic (the device's index was not read)."""
    table = LAYOUTS[layout]
    if guest != 'bitpirate':
        table = tuple((PKG[guest]['label'] if e[0] == 'bitpir' else e[0], *e[1:]) for e in table)
    fl = Flash(size=MODEL_SIZE, sector=SECTOR, span=SPAN, prog_chunk=64)
    fl.apply(('prog', TABLE, table_bytes(table)))
    ghost, ctr, nvs = {}, 1, {}
    idx, owners, apps = [], {}, {}
    sd = SD({PKG[a]['path']: package_bytes(a) for a in APPS}, present=sd_present)
    for lbl, t, _s, o, _z in table:
        app = next((a for a in APPS if PKG[a]['label'] == lbl), None)
        if t == 0 and app:
            for i, u in enumerate(image_units(app)):
                fl.apply(('prog', maddr(o) + i * SECTOR, u))
            num = app_num(PKG[app]['path'])
            nvs[('l_apps', lbl)] = app
            nvs[('l_apps', 'n_' + lbl)] = num
            nvs[('l_apps', 's_' + lbl)] = 'spiffs'          # both links: see the docstring
            idx.append({'appNum': num, 'filepath': PKG[app]['path'], 'appName': app,
                        'data': [{'type': 'SPIFFS', 'label': 'spiffs', 'filepath': ''}]})
            apps[lbl] = app
    for lbl, t, _s, o, z in table:
        if t != 1 or lbl not in ('mcdata', 'spiffs'):
            continue
        owner = 'meshcore' if lbl == 'mcdata' else next((a for a in apps.values() if PKG[a]['mount'] == 'spiffs'), None)
        if owner is None:
            continue
        ver = ctr
        ctr += 1
        for i in range(nsec(z)):
            fl.apply(('prog', maddr(o) + i * SECTOR, data_unit(owner, ver, i)))
        ghost[owner] = (ver, True, False)
        owners[lbl] = owner
    if layout in ('R-data', 'D'):
        # The identity is not in a flash partition the guest can reach in D; in R-data it is
        # mcdata.  In D its only copy is an SD generation (modelled as a verified capture).
        if layout == 'D':
            ver = ctr
            ctr += 1
            ghost['meshcore'] = (ver, True, False)
            blob = b''.join(data_unit('meshcore', ver, i) for i in range(7))
            sd.files['/lc/meshcore/mcdata.1.bin'] = blob
            sd.files['/lc/meshcore/mcdata.1.json'] = sidecar_bytes('meshcore', 'mcdata', 1, blob)
    ota = ota_apps(table)
    if ota:
        fl.apply(('prog', OTA[0], ota_entry(otadata_slot + 1)))
    sd.files['/bkp/backupData.json'] = index_doc(idx)
    st = St(fl, sd, tuple(sorted(nvs.items())), tuple(sorted(ghost.items())), ctr)
    if design.hardened:
        rec = {'seq': 1, 'owners': owners, 'apps': apps, 'op': None}
        if design.record == 'dedicated':
            fl.apply(('prog', REC[0], record_bytes(rec)))
        else:
            d = dict(st.nvs)
            d[('lc', 'record')] = json.dumps(rec, sort_keys=True)
            st.nvs = tuple(sorted(d.items()))
    return st


# ---------------------------------------------------------------- ops and primitives

class Op:
    __slots__ = ('name', 'prims')

    def __init__(self, name, prims):
        self.name, self.prims = name, tuple(prims)

    def __repr__(self):
        return f'Op({self.name})'


def apply_prim(st, p):
    k = p[0]
    if k in ('erase', 'prog'):
        st.fl.apply(p)
    elif k == 'sdw':
        st.sd.write(p[1], p[2])
    elif k == 'nvs':
        d = dict(st.nvs)
        if p[2] is None:
            d.pop(p[1], None)
        else:
            d[p[1]] = p[2]
        st.nvs = tuple(sorted(d.items()))
    elif k == 'nvs_wipe':
        st.nvs = ()
    else:
        raise ValueError(p)


def erase_op(name, real_or_model, model=False):
    a = real_or_model if model else maddr(real_or_model)
    return Op(name, [('erase', a // SECTOR)])


def write_op(name, fl, addr, data):
    """Erase a sector and program `data` (a no-op program is skipped, as for 0xFF bytes)."""
    prims = [('erase', addr // SECTOR)]
    if data.strip(b'\xff'):
        prims += fl.transactions(addr, data)
    return Op(name, prims)


# ---------------------------------------------------------------- Launcher context

class Ctx:
    def __init__(self, st, design):
        self.st, self.d = st, design

    # flash
    def table(self):
        return read_table(self.st.fl)

    def entry(self, label, table=None):
        t = self.table() if table is None else table
        return next((e for e in t or () if e[0] == label), None)

    def units(self, e):
        return [self.st.fl.read(maddr(e[3]) + i * SECTOR, UNIT) for i in range(nsec(e[4]))]

    def part_bytes(self, e):
        return b''.join(self.units(e))

    def head(self, e):
        return self.st.fl.read(maddr(e[3]), 1)[0]

    # SD
    def sd_read(self, name):
        return self.st.sd.read(name)

    def stock_index(self):
        """readBackupDoc (backup_manager.cpp:45-52): a missing or empty file (a truncating open
        cut before any write leaves 0 bytes; ArduinoJson's EmptyInput is accepted) is an empty
        doc; a parse error or no card is a failure (None; writers then skip the index)."""
        try:
            raw = self.sd_read('/bkp/backupData.json')
        except SDAbsent:
            return None
        if not raw:
            return []
        try:
            doc = json.loads(raw.decode())
        except (ValueError, UnicodeDecodeError):
            return None
        return (doc.get('Installed') or []) if isinstance(doc, dict) else None

    # hardened record
    def record(self):
        if self.d.record == 'nvs':
            raw = self.st.nvs_get(('lc', 'record'))
            return json.loads(raw) if raw else None
        best = None
        for i, a in enumerate(REC):
            r = parse_record(self.st.fl.read(a, SPAN))
            if r and (best is None or r['seq'] > best[0]['seq']):
                best = (r, i)
        return best[0] if best else None

    def write_record(self, rec, name):
        old = self.record()
        rec = dict(rec, seq=(old['seq'] if old else 0) + 1)
        if self.d.record == 'nvs':
            yield Op(name, [('nvs', ('lc', 'record'), json.dumps(rec, sort_keys=True))])
            return rec
        active = None
        for i, a in enumerate(REC):
            r = parse_record(self.st.fl.read(a, SPAN))
            if r and (active is None or r['seq'] > active[0]):
                active = (r['seq'], i)
        nxt = 0 if active is None else 1 - active[1]
        yield write_op(name, self.st.fl, REC[nxt], record_bytes(rec))
        return rec


def record_bytes(rec):
    body = json.dumps(rec, sort_keys=True, separators=(',', ':')).encode()
    raw = struct.pack('<H', len(body)) + body
    assert len(raw) + 4 <= SPAN, len(raw)
    return raw + struct.pack('<I', zlib.crc32(raw))


def parse_record(raw):
    n = struct.unpack('<H', raw[:2])[0]
    if n == 0xFFFF or 2 + n + 4 > len(raw):
        return None
    body = raw[2:2 + n]
    if zlib.crc32(raw[:2 + n]) != struct.unpack('<I', raw[2 + n:6 + n])[0]:
        return None
    try:
        return json.loads(body.decode())
    except (ValueError, UnicodeDecodeError):
        return None


def sidecar_bytes(app, label, n, blob):
    return json.dumps({'app': app, 'label': label, 'gen': n, 'size': len(blob),
                       'sha256': hashlib.sha256(blob).hexdigest()}, sort_keys=True).encode()


# ---------------------------------------------------------------- shared Launcher steps

def set_ota_boot(ctx, subtype, name='setting-boot'):
    """launcherPartitionSetOtaBoot (partition_table_model.cpp:939-999): erase the inactive
    otadata sector, program the new entry; the old active entry survives a cut."""
    table = ctx.table()
    n = len(ota_apps(table))
    k = subtype - 0x10
    raws = [ctx.st.fl.read(OTA[0], 32), ctx.st.fl.read(OTA[1], 32)]
    valid = [ota_valid_entry(r) for r in raws]
    act = max((i for i in (0, 1) if valid[i]), key=lambda i: valid[i][0], default=None)
    seq, nxt = k + 1, 0
    if act is not None:
        cur = valid[act][0]
        gen = 0
        while cur > ((k + 1) % n) + gen * n:
            gen += 1
        seq, nxt = ((k + 1) % n) + gen * n, 1 - act
    yield write_op(name, ctx.st.fl, OTA[nxt], ota_entry(seq))


def clear_ota_boot(ctx, name='clearing-boot'):
    """launcherPartitionClearOtaBoot (partition_table_model.cpp:1001-1013): erase both sectors."""
    yield Op(name, [('erase', OTA[0] // SECTOR), ('erase', OTA[1] // SECTOR)])


def write_image(ctx, app, e, units):
    """Write an app image into slot `e` the way Launcher's raw update does
    (idf/idf_update.cpp:134-147, 258-283, 304-331 @ 4b06de6): each sector is erased when the
    write reaches it, and the 16-byte image header is held back and written last, so the
    magic byte lands last; the image is then verified.  The modelled header is that 16-byte
    unit.  The write's footprint is the package's slot size (whole 64 KiB model sectors) [I:
    the real images fill their slots to within 64 KiB], so sectors beyond the three content
    units are erased too, as a real image of that size would erase them."""
    base = maddr(e[3])
    yield Op('install-app-0', [('erase', base // SECTOR)])
    for i in (1, 2):
        yield write_op(f'install-app-{i}', ctx.st.fl, base + i * SECTOR, units[i])
    for k in range(3, min(nsec(PKG[app]['slot']), nsec(e[4]))):
        yield Op(f'install-app-{k}', [('erase', (base + k * SECTOR) // SECTOR)])
    yield Op('install-app-head', ctx.st.fl.transactions(base, units[0]))


def write_table(ctx, entries, name='writing-table'):
    """launcherPartitionWriteGeneratedTable (partition_table_model.cpp:491-543): erase the
    table sector, write it in 256-byte chunks; no copy is kept (#24)."""
    yield write_op(name, ctx.st.fl, TABLE, table_bytes(entries))


def compaction(table, removed):
    """Launcher's delete layout: drop entries, renumber OTA apps (normalizeOtaSubtypes,
    app_registry.cpp:138-144, 482) and compact (cardlab `_compacted_offsets`, the
    repository's replay of partition_table_model.cpp:364-387)."""
    rest = sorted((e for e in table if e[0] not in removed), key=lambda e: e[3])
    ota = iter(range(0x10, 0x20))
    rest = [(lbl, t, next(ota) if t == 0 and 0x10 <= s < 0x20 else s, o, z) for lbl, t, s, o, z in rest]
    moved = _compacted_offsets([Partition(t, s, o, z, lbl, 0) for lbl, t, s, o, z in rest], FLASH_SIZE)
    assert moved is not None
    return [(lbl, t, s, moved[o], z) for lbl, t, s, o, z in rest]


def move_data(ctx, old_table, new_table):
    """launcherPartitionMigrateMovedData (partition_table_model.cpp:389-489): for each entry
    in table order whose offset changed, copy sector by sector (forward when moving down),
    erase-then-write, no journal; the new table is written only afterwards."""
    for tgt in new_table:
        src = next((e for e in old_table if e[0] == tgt[0] and e[1] == tgt[1]), None)
        if src is None or src[3] == tgt[3]:
            continue
        n = nsec(min(src[4], tgt[4]))
        order = range(n) if tgt[3] < src[3] else range(n - 1, -1, -1)
        for i in order:
            data = ctx.st.fl.read(maddr(src[3]) + i * SECTOR, UNIT)
            yield write_op(f'move-{tgt[0]}-{i}', ctx.st.fl, maddr(tgt[3]) + i * SECTOR, data)


# ---------------------------------------------------------------- stock flows (Launcher 3.0.0)

def stock_backup(ctx, label, short=False):
    """App tile "Backup Data" (app_registry.cpp:542-562) -> backupPartition
    (backup_manager.cpp:318-375) for each partition the index lists for the app.

    `short`: the SD write ends short and nothing reports it (close() is unchecked, :369) [I]."""
    num = ctx.st.nvs_get(('l_apps', 'n_' + label))
    if not num:
        return 'no-option'                                  # :595-603: no appNum, no menu entry
    entries = ctx.stock_index()
    if not entries:
        return 'no-option'
    ent = next((e for e in entries if e['appNum'] == num), None)
    if not ent or not ent['data']:
        return 'no-option'
    status = 'saved'
    for part in ent['data']:
        r = yield from stock_backup_partition(ctx, num, ent['appName'], part['label'], part['type'], short)
        if r is None:
            status = 'backup-failed'
    return status


def stock_backup_partition(ctx, num, name, plabel, ptype, short=False):
    if not ctx.st.sd.present:
        return None                                          # setupSdCard() fails
    folder = f'/bkp/{num}-{name}'
    n = 0
    while ctx.sd_read(f'{folder}/{ptype}.{plabel}.{n}.bin') is not None:
        n += 1
    path = f'{folder}/{ptype}.{plabel}.{n}.bin'
    e = ctx.entry(plabel)                                    # resolveDataRegion: by label (:289-305)
    if e is None or e[1] != 1:
        return None
    blob = ctx.part_bytes(e)
    yield Op(f'bkp-file:{plabel}', [('sdw', path, blob[:len(blob) // 2] if short else blob)])
    if ctx.sd_read(path) is None:
        return None                                          # a failed write is reported (:361-365)
    # updateInstalledBackupPath (:133-150): read, edit and rewrite the whole index (:54-62).
    entries = ctx.stock_index()
    if entries is None:
        return path
    for ent in entries:
        if ent['appNum'] == num:
            for d in ent['data']:
                if d['label'] == plabel:
                    d['filepath'] = path
    yield Op('bkp-index', [('sdw', '/bkp/backupData.json', index_doc(entries))])
    return path


def stock_restore_last(ctx, label):
    """App tile "Restore Last Data" (app_registry.cpp:566-578) -> restoreLastBackupForApp
    (backup_manager.cpp:398-408) -> restorePartitionFromBackup (:410-478)."""
    num = ctx.st.nvs_get(('l_apps', 'n_' + label))
    if not num:
        return 'no-option'
    entries = ctx.stock_index()
    ent = next((e for e in entries or () if e['appNum'] == num), None)
    if not ent:
        return 'no-option'
    parts = [d for d in ent['data'] if d['filepath'] and ctx.sd_read(d['filepath']) is not None]
    if not parts:
        return 'no-option'                                   # hasRestorableBackup (:389-396)
    for d in parts:
        yield from stock_restore_partition(ctx, d['label'], d['filepath'])
    return 'restored'


def stock_restore_partition(ctx, plabel, path):
    blob = ctx.sd_read(path)
    if not blob:
        return 'restore-failed'
    e = ctx.entry(plabel)
    if e is None:
        return 'skipped-missing-partition'                   # :425-429 returns true (#17)
    n = nsec(e[4])
    blob = blob[:n * UNIT]                                   # oversize input truncated (:431-432)
    for i in range(n):                                       # erase the whole partition (:434)
        yield erase_op(f'restore-erase-{plabel}-{i}', e[3] + i * SCALE)
    for i in range(min(n, (len(blob) + UNIT - 1) // UNIT)):
        chunk = blob[i * UNIT:(i + 1) * UNIT]
        yield Op(f'restore-write-{plabel}-{i}', ctx.st.fl.transactions(maddr(e[3]) + i * SECTOR, chunk))
    return 'restored'


def stock_restore_direct(ctx, plabel, path, e):
    """restorePartitionFromBackupDirect (backup_manager.cpp:480-549): erase and write one
    4 KiB block at a time; a short file leaves the rest of the partition as it was."""
    blob = ctx.sd_read(path)
    if not blob:
        return False
    n = nsec(e[4])
    blob = blob[:n * UNIT]
    for i in range(min(n, (len(blob) + UNIT - 1) // UNIT)):
        yield write_op(f'restore-{plabel}-{i}', ctx.st.fl, maddr(e[3]) + i * SECTOR, blob[i * UNIT:(i + 1) * UNIT])
    return True


def stock_delete(ctx, label, choice='backup'):
    """launcherDeleteAppByLabel (app_registry.cpp:404-520)."""
    table = ctx.table()
    e = ctx.entry(label, table)
    if e is None or e[1] != 0:
        return 'app-not-found'
    link = ctx.st.nvs_get(('l_apps', 's_' + label), '')
    linked = link if link and link != 'spiffs' else None    # `spiffs` always survives (:427, 471)
    num = ctx.st.nvs_get(('l_apps', 'n_' + label))
    entries = ctx.stock_index() if num else None
    ent = next((x for x in entries or () if x['appNum'] == num), None)
    if ctx.d.auto_backup and num and ent and ent['data']:   # the prompt needs autoBackup, NVS, index (:437-454)
        if choice == 'cancel':
            return 'cancelled'
        if choice == 'backup':
            for part in ent['data']:
                r = yield from stock_backup_partition(ctx, num, ent['appName'], part['label'], part['type'])
                # "Backup failed" is only displayed; the delete goes ahead (#18).
                del r
    removed = {label} | ({linked} if linked else set())
    new_table = compaction(table, removed)
    yield from clear_ota_boot(ctx)                           # "Clearing boot" (:486-489)
    for r in (x for x in table if x[0] in removed):          # "Removing firmware" (:491-504)
        for i in range(nsec(r[4])):
            yield erase_op(f'remove-{r[0]}-{i}', r[3] + i * SCALE)
    yield from move_data(ctx, table, new_table)              # "Optimizing flash" (:506-509)
    yield from write_table(ctx, new_table)                   # "Writing table" (:511-514)
    yield Op('remove-metadata', [('nvs', ('l_apps', k + label), None) for k in ('', 'f_', 's_', 'n_')])
    return 'deleted'


def stock_install(ctx, app, choice='restore'):
    """installFromSdDynamic (sd_functions.cpp:640-795) and its reboot (:815-819)."""
    pkg = PKG[app]
    table = ctx.table()
    try:
        image = ctx.sd_read(pkg['path'])
    except SDAbsent:
        return 'no-sd'
    layout = list(table)
    res = ii.try_install(layout, pkg['slot'], GUEST_DATA_PLAN, True) or ii.try_install(
        layout, pkg['slot'], GUEST_DATA_PLAN, False)
    if res is None:
        return 'layout-menu'
    new_table = [(pkg['label'] if x[0] == 'guest' else x[0], *x[1:]) for x in res[0]]
    app_e = next(x for x in new_table if x[0] == pkg['label'])
    data_e = next(x for x in new_table if x[0] == 'spiffs')
    num = app_num(pkg['path'])
    entries = ctx.stock_index()
    prev = next((x for x in entries or () if x['appNum'] == num), None)
    restorable = [d for d in (prev or {}).get('data', []) if d['filepath'] and ctx.sd_read(d['filepath']) is not None]
    # "Previous backup found. Restore?" only with autoBackup; without it, restore unasked (:669-691).
    restore = bool(restorable) and (choice == 'restore' or not ctx.d.auto_backup)
    if image is None:
        return 'no-image'
    yield from write_image(ctx, app, app_e, [image[i * UNIT:(i + 1) * UNIT] for i in range(len(image) // UNIT)])
    # No data payload in these images, so nothing is copied into the reused `spiffs` (:701-721).
    yield from write_table(ctx, new_table)                   # "Writing table" (:723-727)
    yield from set_ota_boot(ctx, app_e[2])                   # "Setting boot" (:729-733), before restore
    if restore:
        for d in restorable:
            ok = yield from stock_restore_direct(ctx, d['label'], d['filepath'], data_e)
            if not ok:
                pass                                         # log_w only (:752)
    meta = [('nvs', ('l_apps', pkg['label']), app), ('nvs', ('l_apps', 'n_' + pkg['label']), num),
            ('nvs', ('l_apps', 's_' + pkg['label']), 'spiffs')]
    yield Op('install-metadata', meta)
    entries = ctx.stock_index()
    if entries is not None:
        ent = next((x for x in entries if x['appNum'] == num), None)
        if ent is None:
            entries.append({'appNum': num, 'filepath': pkg['path'], 'appName': app,
                            'data': [{'type': 'SPIFFS', 'label': 'spiffs', 'filepath': ''}]})
        yield Op('install-index', [('sdw', '/bkp/backupData.json', index_doc(entries))])
    return 'installed'


def stock_launch(ctx, label):
    """launcherBootAppByLabel (app_registry.cpp:376-402): set otadata and reboot."""
    e = ctx.entry(label)
    if e is None or e[1] != 0:
        return 'app-not-found'
    yield from set_ota_boot(ctx, e[2], 'launch-boot')
    return 'launched'


def stock_pm_backup(ctx, plabel):
    """Partition manager "Backup" (partitioner.cpp:795-834): filed under the first index
    entry that lists the label (findAppNumByPartitionLabel, backup_manager.cpp:207-222)."""
    entries = ctx.stock_index() or []
    ent = next((x for x in entries if any(d['label'] == plabel for d in x['data'])), None)
    if ent is None:
        return 'unfiled'
    r = yield from stock_backup_partition(ctx, ent['appNum'], ent['appName'], plabel, 'SPIFFS')
    return ('filed:' + ent['appName']) if r else 'backup-failed'


# ---------------------------------------------------------------- hardened flows (minimal capability set)

def gens(ctx, app, label):
    """Verified generations of (app, label) on SD, newest first: a generation is committed
    only by its sidecar, which is written after the file verified (capability 1)."""
    out = []
    try:
        names = ctx.st.sd.names()
    except SDAbsent:
        return None
    for name in names:
        if not (name.startswith(f'/lc/{app}/{label}.') and name.endswith('.json')):
            continue
        try:
            sc = json.loads(ctx.sd_read(name).decode())
        except (ValueError, UnicodeDecodeError, AttributeError):
            continue
        blob = ctx.sd_read(name[:-5] + '.bin')
        if (sc.get('app') == app and sc.get('label') == label and blob is not None
                and len(blob) == sc['size'] and hashlib.sha256(blob).hexdigest() == sc['sha256']):
            out.append((sc['gen'], sc['sha256'], blob))
    return sorted(out, reverse=True)


def covered(ctx, app, label, e):
    """Is the live content of `label` already held in a verified generation of `app`?"""
    g = gens(ctx, app, label) or []
    h = hashlib.sha256(ctx.part_bytes(e)).hexdigest()
    return any(sha == h for _n, sha, _b in g)


def h_capture(ctx, app, label):
    """Capability 1: verified capture.  Hash while reading, write, read back, then commit
    with a sidecar.  Returns the generation number, or None (nothing committed)."""
    e = ctx.entry(label)
    if e is None or not ctx.st.sd.present:
        return None
    blob = ctx.part_bytes(e)
    existing = gens(ctx, app, label) or []
    n = 1 + max([g[0] for g in existing] + [int(x.rsplit('.', 2)[1]) for x in ctx.st.sd.files
                                             if x.startswith(f'/lc/{app}/{label}.') and x.endswith('.bin')], default=0)
    path = f'/lc/{app}/{label}.{n}'
    yield Op(f'cap-file:{app}', [('sdw', path + '.bin', blob)])
    if ctx.sd_read(path + '.bin') != blob:                   # read-back verification
        return None
    yield Op(f'cap-sidecar:{app}', [('sdw', path + '.json', sidecar_bytes(app, label, n, blob))])
    if not any(g[0] == n for g in gens(ctx, app, label) or []):
        return None
    return n


def installed_for(table, rec, label):
    """The installed app entry (not MeshCore's) whose firmware mounts `label`."""
    apps = (rec or {}).get('apps') or {}
    for x in table:
        if x[1] != 0 or x[0] == 'meshco':
            continue
        app = apps.get(x[0]) or next((a for a in APPS if PKG[a]['label'] == x[0]), None)
        if app and PKG[app]['mount'] == label:
            return x
    return None


def label_of(st, design, app):
    """The partition label an app is installed under (fixed slots keep the slot's label)."""
    if design.hardened:
        rec = Ctx(st, design).record()
        for lbl, a in ((rec or {}).get('apps') or {}).items():
            if a == app:
                return lbl
    return PKG[app]['label']


def disable_image(ctx, e):
    """Program the magic byte 0xE9 -> 0x00 (one byte, no erase), P3's disable."""
    if ctx.head(e) != 0x00:
        yield Op(f'disable-{e[0]}', [('prog', maddr(e[3]), b'\x00')])


def image_matches(fl, e, app):
    """`image_ok`: the slot's image, its magic taken as 0xE9, equals the package (SHA-256
    against D, the digest the record pins; the model's packages are fixed, so D is
    `package_bytes(app)`'s and needs no card)."""
    img = b''.join(fl.read(maddr(e[3]) + i * SECTOR, UNIT) for i in range(3))
    return hashlib.sha256(b'\xe9' + img[1:]).digest() == hashlib.sha256(package_bytes(app)).digest()


def enabled_ok(fl, e, app):
    """ENABLED: magic 0xE9, the whole image equal to the package, and the bootloader's own
    check.  Never `byte 0 == 0xE9` alone: a torn erase of sector 0 can leave 0xE9 over garbage."""
    return fl.read(maddr(e[3]), 1) == b'\xe9' and image_matches(fl, e, app) and valid_image(fl, e) == app


def enable_image(ctx, e, app):
    """Make slot `e` ENABLED for `app`; True only when `enabled_ok` holds afterwards.

    Already ENABLED: nothing to write.  PENDING (magic 0xFF over the package's image): program
    the magic.  Anything else (disabled, a cut header rewrite, 0xE9 over garbage): disable it
    if it reads 0xE9, restore sector 0 from the verified SD package and check the image again,
    then program the magic; read back, and disable again on a mismatch.  False leaves the slot
    not enabled: no verified package on SD, or an image that differs beyond sector 0.
    Found in review (2026-12-11): this returned True whenever byte 0 read 0xE9 and
    programmed the magic over any 0xFF header, so a recovery after a cut header rewrite
    reported the op done over a header the bootloader rejects."""
    if enabled_ok(ctx.st.fl, e, app):
        return True
    if not (ctx.head(e) == 0xFF and image_matches(ctx.st.fl, e, app)):
        if ctx.head(e) == 0xE9:
            yield from disable_image(ctx, e)                 # unknown: never left reading 0xE9
        try:
            pkg = ctx.sd_read(PKG[app]['path'])
        except SDAbsent:
            return False
        if pkg != package_bytes(app):
            return False
        yield write_op(f'rewrite-head-{e[0]}', ctx.st.fl, maddr(e[3]), b'\xff' + pkg[1:UNIT])
        if not image_matches(ctx.st.fl, e, app):
            return False                                     # a full image rewrite is needed
    yield Op(f'enable-{e[0]}', [('prog', maddr(e[3]), b'\xe9')])
    if enabled_ok(ctx.st.fl, e, app):                        # read back
        return True
    yield from disable_image(ctx, e)
    return False


def h_write_data(ctx, e, blob, tag):
    for i in range(nsec(e[4])):
        yield write_op(f'{tag}-{e[0]}-{i}', ctx.st.fl, maddr(e[3]) + i * SECTOR, blob[i * UNIT:(i + 1) * UNIT])


def h_replace(ctx, app, choice='restore', resume=False):
    """Owner-driven replace of the guest with `app` (capabilities 1-6), in this order:

    P0 precheck: the package and (for a restore) a verified generation exist; SD present.
    1. record the op (`leaving`), so an interruption is visible to the next session;
    2. disable the outgoing guest's image (magic 0xE9 -> 0x00) *before* capturing, so
       nothing it writes afterwards escapes the capture (Protocol P's rule; this model
       found the gap when the order was capture-then-disable);
    3. capture its data unless a verified generation already holds it; failure stops here
       with the guest disabled (fail closed; recovery retries or re-enables it);
    4. record the data partition as in flux for `app`;
    5. write the new image with magic 0xFF (dynamic: delete, compact, place, write tables);
    6. restore a verified generation, erase it for a deliberate fresh start, or keep the
       app's own data; verify by reading back;
    7. record `app` as the owner; 8. enable (0xFF -> 0xE9), select it, clear the op."""
    pkg = PKG[app]
    label = pkg['mount']
    try:
        image = ctx.sd_read(pkg['path'])
    except SDAbsent:
        return 'refused:no-sd'
    if image != package_bytes(app):
        return 'refused:package-corrupt'
    rec = ctx.record()
    table = ctx.table()
    data_e = ctx.entry(label, table)
    out_e = installed_for(table, rec, label)
    owner = ((rec or {}).get('owners') or {}).get(label)
    if owner is None and not resume:
        if ctx.d.unknown == 'refuse':
            return 'refused:unknown-owner'
    elif owner is not None and owner.startswith('~') and owner[1:] != app:
        return 'refused:another-op-in-flux'
    if owner == app and choice == 'restore':
        # The app's own live data is its newest state: restoring a generation over it would
        # roll it back (found by this model; capability 4 applies to the same app too).
        choice = 'keep'
    if choice == 'keep' and owner not in (app, '~' + app):
        return 'refused:not-own-data'
    if choice == 'restore' and not gens(ctx, app, label):
        return 'refused:no-verified-generation'
    apps = dict((rec or {}).get('apps') or {})
    owners = dict((rec or {}).get('owners') or {})
    op = {'kind': 'replace', 'app': app, 'choice': choice, 'phase': 'leaving'}
    if resume and rec and rec.get('op') and rec['op'].get('gen') is not None:
        op['gen'] = rec['op']['gen']
    yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': op}, 'rec-leaving')
    if out_e is not None and ctx.d.gate == 'magic':
        yield from disable_image(ctx, out_e)
    elif out_e is not None and ctx.d.gate == 'otadata':
        yield from clear_ota_boot(ctx, 'gate-clear-boot')
    if (owner and not owner.startswith('~') and choice != 'keep' and data_e is not None
            and not covered(ctx, owner, label, data_e)):
        n = yield from h_capture(ctx, owner, label)
        if n is None:
            return 'recovery:capture-failed'
        if ctx.d.barrier:
            yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': dict(op, phase='captured')},
                                        'rec-captured')
            return 'pause:durability-barrier'
    src = None
    if choice == 'restore':
        g = gens(ctx, app, label) or []
        if op.get('gen') is not None:
            g = [x for x in g if x[0] == op['gen']]
        if not g:
            return 'recovery:generation-unavailable'
        # Record exactly which generation this op restores: a retry must never fall back
        # silently to an older one (found by this model).
        op = dict(op, gen=g[0][0])
        src = g[0][2]
    elif choice == 'fresh':
        src = b'\xff' * (nsec(data_e[4]) * UNIT)
    if src is not None:
        owners[label] = '~' + app
    yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': dict(op, phase='data')}, 'rec-data')
    magic = 0xFF if ctx.d.gate == 'magic' else 0xE9
    if ctx.d.slots == 'fixed':
        if out_e is None or out_e[4] < pkg['slot']:
            return 'refused:slot-too-small'
        app_e = out_e
        yield from write_image(ctx, app, app_e, image_units(app, magic))
    else:
        if out_e is not None and out_e[0] != pkg['label']:
            new_table = compaction(table, {out_e[0]})
            for i in range(nsec(out_e[4])):
                yield erase_op(f'remove-{out_e[0]}-{i}', out_e[3] + i * SCALE)
            yield from move_data(ctx, table, new_table)
            yield from write_table(ctx, new_table)
            table = new_table
        app_e = ctx.entry(pkg['label'], table)
        if app_e is None:
            res = ii.try_install(list(table), pkg['slot'], GUEST_DATA_PLAN, True) or ii.try_install(
                list(table), pkg['slot'], GUEST_DATA_PLAN, False)
            if res is None:
                return 'refused:layout'
            table = [(pkg['label'] if x[0] == 'guest' else x[0], *x[1:]) for x in res[0]]
            app_e = next(x for x in table if x[0] == pkg['label'])
            yield from write_image(ctx, app, app_e, image_units(app, magic))
            yield from write_table(ctx, table)
        else:
            yield from write_image(ctx, app, app_e, image_units(app, magic))
    if ctx.d.gate == 'none':
        yield from set_ota_boot(ctx, app_e[2])
    data_e = ctx.entry(label)
    if src is not None:
        yield from h_write_data(ctx, data_e, src, 'fresh' if choice == 'fresh' else 'restore')
        if ctx.part_bytes(data_e) != src:                    # verify after writing (capability 2)
            return 'recovery:data-verify-failed'
    owners[label] = app
    apps = {k: v for k, v in apps.items() if k != app_e[0] and (out_e is None or k != out_e[0])}
    apps[app_e[0]] = app
    yield from ctx.write_record({'owners': owners, 'apps': apps, 'op': dict(op, phase='enable')}, 'rec-owner')
    return (yield from h_finish(ctx, app, app_e))


def h_finish(ctx, app, app_e):
    ok = yield from enable_image(ctx, app_e, app)
    if not ok:
        return 'recovery:enable-needs-sd'
    yield from set_ota_boot(ctx, app_e[2])
    rec = ctx.record()
    yield from ctx.write_record(dict(rec, op=None), 'rec-done')
    return 'replaced'


def h_restore_own(ctx, app, n=None):
    """Restore an installed app's own data from a verified generation (the newest, or `n`):
    record, disable the image, capture the live data unless held, write, verify, record,
    enable.  Never restores over another app's data (#77)."""
    label = PKG[app]['mount']
    rec = ctx.record()
    data_e = ctx.entry(label)
    app_e = ctx.entry(label_of_rec(rec, app) or PKG[app]['label'])
    owner = ((rec or {}).get('owners') or {}).get(label)
    if app_e is None or data_e is None:
        return 'refused:not-installed'
    if owner not in (app, '~' + app):
        return 'refused:owner-mismatch'
    g = gens(ctx, app, label)
    if g is None:
        return 'refused:no-sd'
    src = next((x for x in g if n is None or x[0] == n), None)
    if src is None:
        return 'refused:no-verified-generation'
    op = {'kind': 'restore', 'app': app, 'gen': src[0], 'phase': 'leaving'}
    yield from ctx.write_record(dict(rec, op=op), 'rec-leaving')
    if ctx.d.gate == 'magic':
        yield from disable_image(ctx, app_e)
    elif ctx.d.gate == 'otadata':
        yield from clear_ota_boot(ctx, 'gate-clear-boot')
    if owner == app and not covered(ctx, app, label, data_e):
        m = yield from h_capture(ctx, app, label)
        if m is None:
            return 'recovery:capture-failed'
    rec = ctx.record()
    yield from ctx.write_record(dict(rec, owners=dict(rec['owners'], **{label: '~' + app}),
                                     op=dict(op, phase='data')), 'rec-data')
    yield from h_write_data(ctx, data_e, src[2], 'restore')
    if ctx.part_bytes(data_e) != src[2]:
        return 'recovery:data-verify-failed'
    rec = ctx.record()
    yield from ctx.write_record(dict(rec, owners=dict(rec['owners'], **{label: app}),
                                     op=dict(op, phase='enable')), 'rec-owner')
    return (yield from h_finish(ctx, app, app_e))


def label_of_rec(rec, app):
    for lbl, a in ((rec or {}).get('apps') or {}).items():
        if a == app:
            return lbl
    return None


def h_launch(ctx, label):
    """Boot an app only if its data is its own and nothing is in flux (capability 6)."""
    rec = ctx.record()
    e = ctx.entry(label)
    if e is None or e[1] != 0:
        return 'app-not-found'
    app = ((rec or {}).get('apps') or {}).get(label)
    if rec is None or rec.get('op') or app is None or rec['owners'].get(PKG[app]['mount']) != app:
        return 'refused:owner-check'
    yield from set_ota_boot(ctx, e[2], 'launch-boot')
    return 'launched'


def h_recover(ctx, choice='retry'):
    """Owner-driven recovery after an interruption (the first thing in a hardened session).

    retry   finish the recorded op from its phase, re-verifying every source;
    older   restore the newest *older* verified generation instead (the owner accepts the loss);
    fresh   start the app deliberately fresh (the owner accepts the loss);
    abort   only before any data was overwritten: re-enable the outgoing guest, clear the op;
    leave   do nothing: the app stays disabled, everything else keeps working."""
    rec = ctx.record()
    if not rec or not rec.get('op'):
        return 'nothing-to-recover'
    op = rec['op']
    app = op['app']
    if choice == 'leave':
        return 'left-disabled'
    label = PKG[app]['mount']
    if op['phase'] in ('leaving', 'captured'):
        if choice == 'abort':
            out_e = installed_for(ctx.table(), rec, label) if op['kind'] == 'replace' else ctx.entry(
                label_of_rec(rec, app) or PKG[app]['label'])
            if out_e is not None:
                out_app = rec['apps'].get(out_e[0]) or app
                ok = yield from enable_image(ctx, out_e, out_app)
                if not ok:
                    return 'recovery:enable-needs-sd'
            yield from ctx.write_record(dict(rec, op=None), 'rec-abort')
            return 'aborted'
        if op['kind'] == 'replace':
            return (yield from h_replace(ctx, app, op['choice'], resume=True))
        return (yield from h_restore_own(ctx, app, op.get('gen')))
    data_e = ctx.entry(label)
    app_e = ctx.entry(label_of_rec(rec, app) or PKG[app]['label'])
    if op['phase'] == 'data':
        if op['kind'] == 'replace' and (app_e is None or valid_image_bytes(ctx, app_e) != app):
            return (yield from h_replace(ctx, app, op['choice'], resume=True))
        g = gens(ctx, app, label)
        if op.get('choice') == 'keep' and choice == 'retry':
            # Nothing was to be written: the app's own data is live (a liveness gap found by
            # the random runs: recovery used to demand a generation a keep never needs).
            blob = None
        elif choice == 'fresh' or op.get('choice') == 'fresh':
            blob = b'\xff' * (nsec(data_e[4]) * UNIT)
        else:
            if g is None:
                return 'refused:no-sd'
            want = op.get('gen')
            pool = [x for x in g if want is None or x[0] < want] if choice == 'older' else [
                x for x in g if want is None or x[0] == want]
            if not pool:
                return 'refused:no-verified-generation'
            blob = pool[0][2]
        if blob is not None:
            if ctx.d.gate == 'magic' and ctx.head(app_e) == 0xE9:
                yield from disable_image(ctx, app_e)
            yield from h_write_data(ctx, data_e, blob, 'recover')
            if ctx.part_bytes(data_e) != blob:
                return 'recovery:data-verify-failed'
        rec = ctx.record()
        apps = dict(rec['apps'], **{app_e[0]: app})
        yield from ctx.write_record(dict(rec, apps=apps, owners=dict(rec['owners'], **{label: app}),
                                         op=dict(op, phase='enable')), 'rec-owner')
    if app_e is None:
        return 'recovery:no-image'
    return (yield from h_finish(ctx, app, app_e))


def valid_image_bytes(ctx, e):
    """The app a (possibly disabled) image belongs to, if its body and hash are intact."""
    head = ctx.st.fl.read(maddr(e[3]), UNIT)
    body = ctx.st.fl.read(maddr(e[3]) + SECTOR, UNIT)
    tail = ctx.st.fl.read(maddr(e[3]) + 2 * SECTOR, UNIT)
    if head[4] not in APP_OF or hashlib.sha256(b'\xe9' + head[1:] + body).digest()[:UNIT] != tail:
        return None
    return APP_OF[head[4]]


# ---------------------------------------------------------------- running a session

def run(st, design, gen_fn, *args, max_ops=4000):
    """Run one Launcher session: SD writes settle first (see the module docstring)."""
    st = st.copy()
    st.sd.settle()
    ctx = Ctx(st, design)
    if ctx.table() is None:
        return [], st, 'no-table'
    gen = gen_fn(ctx, *args)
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
    except SDAbsent:
        return trace, ctx.st, 'sd-absent'


NOR_PROG = ('prefix',)
NOR_ERASE = ('partial',)
DEEP_PROG = ('prefix', 'bits')
DEEP_ERASE = ('partial', 'preprog')


def crash_variants(sb, op, prog=NOR_PROG, erase=NOR_ERASE, sd=True):
    """Power fails before `op`, between its primitives, or inside one (each fault model)."""
    yield 'before', sb
    base = sb.copy()
    for j, p in enumerate(op.prims):
        if j:
            yield f'cut{j}', base.copy()
        if p[0] in ('erase', 'prog'):
            for f in (erase if p[0] == 'erase' else prog):
                s2 = base.copy()
                s2.fl.tear(p, f)
                yield f'torn{j}:{f}', s2
        elif p[0] == 'sdw' and sd:
            s2 = base.copy()
            s2.sd.tear(p[1], p[2])
            yield f'torn{j}:sd', s2
        apply_prim(base, p)


# ---------------------------------------------------------------- boot and apps

def boot(st, reset, key=False):
    """What the next boot runs: 'BRICK', 'L' (Launcher) or ('G', app, label).

    keyboot (bootloader_start.c:103-165): Launcher on a power-on reset or deep-sleep wake,
    or only with the key held if `LauncherOnKey` is configured; otherwise otadata's choice.
    ESP-IDF (bootloader_utility.c:379-470, 579-629): with both otadata entries invalid and no
    factory app it picks ota_0; an invalid image falls back to lower slots, then higher
    ones, then the test app (Launcher).  Booting from the initial state also *writes*
    otadata[0] (set_actual_ota_seq, :491-506: erase + program)."""
    table = read_table(st.fl)
    if table is None:
        return 'BRICK'
    onkey = st.nvs_get(('launcher', 'LauncherOnKey'), -1)
    ddlb = st.nvs_get(('launcher', 'DDLB'), 0)
    if onkey > 0:
        to_launcher = key
    elif reset == 'PO':
        to_launcher = True
    elif ddlb:
        to_launcher = False
    else:
        to_launcher = reset == 'DS'
    if to_launcher:
        return 'L'
    slots = ota_apps(table)
    if not slots:
        return 'L'
    # bs->ota[subtype & 0x0F], app_count = number of OTA entries; an index at or above
    # app_count has no partition (bootloader_utility.c:195-196, 276-291).  So a lone app
    # left at ota_1 is unreachable: Launcher's renumbering after a delete matters.
    by_index = {e[2] & 0x0F: e for e in slots}
    count = len(slots)
    sel = select_boot_slot(ota_view(st.fl), ota_slot_count=count)
    start = sel.slot
    initial_state = sel.valid_entries == 0
    for i in list(range(start, -1, -1)) + list(range(start + 1, count)):
        e = by_index.get(i) if i < count else None
        app = valid_image(st.fl, e) if e else None
        if app:
            if initial_state:
                st.fl.apply(('erase', OTA[0] // SECTOR))
                st.fl.apply(('prog', OTA[0], ota_entry(i + 1, 2)))
            return ('G', app, e[0])
    return 'L'


def valid_image(fl, e):
    head = fl.read(maddr(e[3]), UNIT)
    body = fl.read(maddr(e[3]) + SECTOR, UNIT)
    tail = fl.read(maddr(e[3]) + 2 * SECTOR, UNIT)
    if head[0] != 0xE9 or head[4] not in APP_OF:
        return None
    if hashlib.sha256(b'\xe9' + head[1:] + body).digest()[:UNIT] != tail:
        return None
    return APP_OF[head[4]]


def listed_apps(st):
    """isBootableOtaEntry (app_registry.cpp:131-136): an OTA entry whose first byte is 0xE9."""
    t = read_table(st.fl) or ()
    return [e for e in ota_apps(t) if st.fl.read(maddr(e[3]), 1) == b'\xe9']


def auto_launch(st, design):
    """The boot screen's countdown with no key pressed (main.cpp:370-454): with any app
    listed, reboot (a software reset) and let the keyboot boot otadata's choice
    (launcherBootCurrentApp, app_registry.cpp:297-302).  A hardened Launcher first refuses
    while an op is in flux or the selected app's data isn't its own."""
    if not design.boot_to_app or not listed_apps(st):
        return 'L'
    if design.hardened:
        ctx = Ctx(st, design)
        rec = ctx.record()
        if rec is None or rec.get('op'):
            return 'L'
        t = read_table(st.fl)
        slots = ota_apps(t)
        sel = select_boot_slot(ota_view(st.fl), ota_slot_count=len(slots))
        if sel.slot is not None and sel.valid_entries:
            lbl = slots[sel.slot][0]
            app = rec.get('apps', {}).get(lbl)
            if app is None or rec['owners'].get(PKG[app]['mount']) != app:
                return 'L'
    return boot(st, 'SW')


def run_app(st, app, label, nvs_erase=False):
    """The app runs and exits cleanly.  Returns (state, violation or None).

    INV1: a firmware only runs on its own data at its latest kept version, or on a blank
    partition when the owner deliberately chose a fresh start (or the app never ran).
    MeshCore mounts `mcdata` strictly by label and refuses anything else (the lab build's
    `DATA_PARTITION_STRICT`, research/meshcore-builds/README.md, "LAB" defines)."""
    st = st.copy()
    t = read_table(st.fl)
    mount = PKG[app]['mount']
    e = next((x for x in t if x[0] == mount), None)
    ver, keep, fresh_ok = st.g(app)
    if e is None:
        return st, (None if app == 'meshcore' else f'INV1:{app}-has-no-{mount}')
    state = fs_state([st.fl.read(maddr(e[3]) + i * SECTOR, UNIT) for i in range(nsec(e[4]))])
    v = None
    if state[0] == 'ok' and state[1] == app:
        if state[2] != ver and keep:
            v = f'INV1:{app}-ran-on-stale-version'
    elif state[0] == 'blank':
        if not (fresh_ok or ver == 0):
            v = f'INV1:{app}-ran-on-unexpected-blank'
    elif state[0] == 'ok':
        v = f'INV1:{app}-ran-on-{state[1]}-data'
    else:
        v = f'INV1:{app}-ran-on-torn-data'
    if app == 'meshcore' and v:
        return st, None                                      # refuses to mount: no write
    if v:
        return st, v
    new = st.ctr
    st.ctr += 1
    for i in range(nsec(e[4])):
        st.fl.apply(('erase', (maddr(e[3]) + i * SECTOR) // SECTOR))
        st.fl.apply(('prog', maddr(e[3]) + i * SECTOR, data_unit(app, new, i)))
    st.set_g(app, (new, True, False))
    if nvs_erase:
        st.nvs = ()                                           # e.g. Meshtastic's factoryReset(true)
    return st, None


def findable(st, app, design):
    """INV2: where the app's latest kept version still exists, intact.
    'flash' (a listed partition) | 'sd' (an intact file the design can find) |
    'sd-orphan' (intact on SD, not found by the design) | 'flash-unlisted' | 'lost'."""
    ver, keep, _ = st.g(app)
    if not keep or ver == 0:
        return 'n/a'
    t = read_table(st.fl) or ()
    for e in t:
        if e[1] == 1 and e[3] >= 0x10000 and e[4] % SCALE == 0:
            if fs_state([st.fl.read(maddr(e[3]) + i * SECTOR, UNIT) for i in range(nsec(e[4]))]) == ('ok', app, ver):
                return 'flash'
    n = 7
    target = ('ok', app, ver)
    refs = set()
    if design.hardened:
        ctx = Ctx(st, design)
        was = st.sd.present
        st.sd.present = True
        for g in gens(ctx, app, PKG[app]['mount']) or []:
            if blob_state(g[2], n) == target:
                st.sd.present = was
                return 'sd'
        st.sd.present = was
    others = set()
    if not design.hardened:
        # Stock finds a backup through the app's own index entry (keyed by its SD path):
        # reinstall's "Restore Data" and the tile's "Restore Last Data" both use it.
        try:
            raw = st.sd.files.get('/bkp/backupData.json')
            entries = json.loads(raw.decode())['Installed'] if raw else []
        except (ValueError, KeyError, UnicodeDecodeError):
            entries = []
        mine = app_num(PKG[app]['path'])
        refs = {d['filepath'] for x in entries if x['appNum'] == mine for d in x['data']}
        others = {d['filepath'] for x in entries if x['appNum'] != mine for d in x['data']}
    found = [name for name, blob in st.sd.files.items() if blob_state(blob, n) == target]
    if any(name in refs for name in found):
        return 'sd'
    if any(name in others for name in found):
        return 'sd-misfiled'
    if found:
        return 'sd-orphan'
    for idx in range(1, 0x80):
        units = [st.fl.read((idx + i) * SECTOR, UNIT) for i in range(n) if idx + i < 0x80]
        if len(units) == n and fs_state(units) == target:
            return 'flash-unlisted'
    return 'lost'


def check_kept(st, design, apps=APPS):
    for app in apps:
        where = findable(st, app, design)
        if where in ('lost', 'flash-unlisted', 'sd-orphan', 'sd-misfiled'):
            return f'INV2:{app}-{where}'
    return None


# ---------------------------------------------------------------- scenarios and exploration

def launcher_op(design, kind, *args):
    """The generator for one owner action in Launcher, per design."""
    if kind == 'replace':
        return (h_replace, args) if design.hardened else (stock_replace, args)
    if kind == 'backup':
        return (stock_backup, args)
    if kind == 'restore':
        return (h_restore_own, args) if design.hardened else (stock_restore_last, args)
    if kind == 'launch':
        return (h_launch, args) if design.hardened else (stock_launch, args)
    if kind == 'delete':
        return (stock_delete, args)
    if kind == 'install':
        return (stock_install, args)
    if kind == 'recover':
        return (h_recover, args)
    raise ValueError(kind)


def stock_replace(ctx, app, choice='restore'):
    """The stock way to replace the guest: "Delete <guest>" (with its backup prompt), then
    install `app` from SD ("Restore Data" or "Fresh Install")."""
    table = ctx.table()
    old = next((x for x in table if x[1] == 0 and x[0] in ('bitpir', 'mshtst')), None)
    if old is not None:
        r = yield from stock_delete(ctx, old[0], 'backup')
        if r != 'deleted':
            return r
    return (yield from stock_install(ctx, app, choice))


def use(st, design, app, nvs_erase=False):
    """The owner launches `app` and uses it (a clean exit afterwards); `nvs_erase`: the app
    erases NVS while running (hazard H5, e.g. Meshtastic's full factory reset)."""
    label = label_of(st, design, app)
    fn, args = launcher_op(design, 'launch', label)
    _t, st2, status = run(st, design, fn, *args)
    if status != 'launched':
        return st2, status, None
    b = boot(st2, 'SW')
    if b != 'L' and b != 'BRICK' and b[1] == app:
        st3, v = run_app(st2, app, b[2], nvs_erase)
        return st3, 'used', v
    return st2, f'booted-{b}', None


def after_cut(st, design, reset, mode, recover_choice='retry'):
    """What happens after an interruption: the next boot, then either nobody touches the
    device (`auto`: the countdown launches whatever is selected) or the owner opens
    Launcher (`owner`: stock retries nothing; hardened runs recovery).
    Returns (state, violation or None, outcome)."""
    st = st.copy()
    b = boot(st, reset)
    if b == 'BRICK':
        return st, None, 'STUCK:brick'
    if b != 'L':
        st2, v = run_app(st, b[1], b[2])
        return st2, v, f'boot:{b[1]}'
    if mode == 'auto':
        b2 = auto_launch(st, design)
        if b2 in ('L', 'BRICK'):
            return st, None, f'launcher:{b2}'
        st2, v = run_app(st, b2[1], b2[2])
        return st2, v, f'auto:{b2[1]}'
    if design.hardened:
        _t, st2, status = run(st, design, h_recover, recover_choice)
        return st2, None, f'recover:{status}'
    return st, None, 'owner'


def explore_op(st, design, kind, args, resets=('PO', 'SW'), modes=('auto', 'owner'), then=(),
               prog=NOR_PROG, erase=NOR_ERASE, sd=True, sd_revert=False, stop_first=False):
    """Every single power cut during one Launcher action, every next-boot class and owner
    mode, then the remaining scenario `then` (uninterrupted); INV1 and INV2 throughout.

    Returns (Counter of outcomes, {violation: first witness})."""
    st = owner_intent(st, (kind, *args))
    trace = []
    for t, _end, _status in sessions(st, design, kind, args):
        trace += t
    out, first = Counter(), {}
    for i, (sb, op) in enumerate(trace):
        for vname, s2 in crash_variants(sb, op, prog, erase, sd):
            variants = [(vname, s2)]
            if sd_revert and s2.sd.pending:
                s3 = s2.copy()
                s3.sd.revert('all')
                variants.append((vname + '+sd-revert', s3))
            for tag, s_cut in variants:
                for reset in resets:
                    for mode in modes:
                        s4, v, outcome = after_cut(s_cut, design, reset, mode)
                        if outcome.startswith('STUCK'):
                            out[outcome] += 1                # needs USB recovery (#24); data stays in flash
                            first.setdefault(outcome, (i, op.name, tag, reset, mode, outcome))
                            continue
                        if v is None:
                            s4, v = continue_scenario(s4, design, then if mode == 'owner' else ())
                        if v is None:
                            v = check_kept(s4, design)
                        key = v or ('ok:' + outcome.split(':')[0])
                        out[key] += 1
                        if v and v not in first:
                            first[v] = (i, op.name, tag, reset, mode, outcome)
                        if v and stop_first:
                            return out, first
    return out, first


def sessions(st, design, kind, args):
    """One owner action as Launcher sessions: a durability barrier pauses after the capture;
    the owner reboots (SD settles) and the next session resumes from the record."""
    fn, a = launcher_op(design, kind, *args)
    out = [run(st, design, fn, *a)]
    while isinstance(out[-1][2], str) and out[-1][2].startswith('pause:') and len(out) < 4:
        out.append(run(out[-1][1], design, h_recover, 'retry'))
    return out


def continue_scenario(st, design, steps):
    for step in steps:
        st, v = do_step(st, design, step)
        if v:
            return st, v
    return st, None


def do_step(st, design, step):
    """Run one scenario step without faults."""
    kind = step[0]
    if kind == 'use':
        st, status, v = use(st, design, step[1], len(step) > 2 and step[2] == 'nvs_erase')
        return st, v
    if kind == 'nvs_wipe':
        st = st.copy()
        st.nvs = ()
        return st, None
    if kind == 'sd':
        st = st.copy()
        st.sd.present = step[1]
        return st, None
    if kind == 'rot':
        st = st.copy()
        for name in sorted(st.sd.files):
            if step[1] in name and name.endswith('.bin'):
                st.sd.rot(name)
        return st, None
    st = owner_intent(st, step)
    _t, st2, status = sessions(st, design, kind, step[1:])[-1]
    if status in ('replaced', 'deleted', 'installed'):
        # These end in a software restart (sd_functions.cpp:819, app_registry.cpp:519): the
        # keyboot boots otadata's choice, or ota_0 after a delete cleared it.
        b = boot(st2, 'SW')
        if b not in ('L', 'BRICK'):
            return run_app(st2, b[1], b[2])
    return st2, None


def owner_intent(st, step):
    """Oracle bookkeeping for choices that knowingly give up data: "Fresh Install" / a
    deliberate fresh start, and restoring a saved state over the app's current data."""
    if step[0] in ('replace', 'install') and len(step) > 2 and step[2] == 'fresh':
        st = st.copy()
        ver, _keep, _f = st.g(step[1])
        st.set_g(step[1], (ver, False, True))
    if step[0] == 'restore':
        # "Restore Last Data" / an explicit generation: the owner chose to overwrite the
        # app's current data with a saved state.
        app = step[1] if step[1] in APPS else next((a for a in APPS if PKG[a]['label'] == step[1]), None)
        if app:
            st = st.copy()
            ver, _keep, _f = st.g(app)
            st.set_g(app, (ver, False, False))
    # "Remove Without Backup" is not a discard: the stock delete never erases `spiffs` or
    # `mcdata` (app_registry.cpp:427, 471), so their data must stay findable.
    return st


def random_runs(design, n, seed=1, steps=None, max_faults=2, sd_revert=False, layout='C/S2'):
    """Seeded random schedules: the milestone with up to `max_faults` cuts at random
    primitives (any session of a step), random fault models, next-boot classes and owner
    modes; with `sd_revert`, a cut may also revert the session's SD writes.  A bricked
    device ends its run as 'STUCK:brick' (USB recovery, #24)."""
    rng = random.Random(seed)
    steps = steps or MILESTONE
    bad, example = Counter(), {}
    for run_i in range(n):
        st = initial(layout, design)
        faults, trail, v, outcome = 0, [], None, ''
        for step in steps:
            if design.hardened and (Ctx(st, design).record() or {}).get('op'):
                # The owner opens Launcher before going on and lets it finish the op.
                _t, st, status = run(st, design, h_recover, 'retry')
                trail.append(f'recover:{status}')
            if step[0] in ('use', 'nvs_wipe', 'sd', 'rot') or faults >= max_faults or rng.random() < 0.5:
                st, v = do_step(st, design, step)
                trail.append(step[0])
            else:
                st = owner_intent(st, step)
                trace = [x for t, _e, _s in sessions(st, design, step[0], step[1:]) for x in t]
                if not trace:
                    st, v = do_step(st, design, step)
                    trail.append(step[0])
                else:
                    sb, op = rng.choice(trace)
                    tag, s_cut = rng.choice(list(crash_variants(sb, op, DEEP_PROG, DEEP_ERASE)))
                    if sd_revert and s_cut.sd.pending and rng.random() < 0.5:
                        s_cut = s_cut.copy()
                        s_cut.sd.revert('all')
                        tag += '+sd-revert'
                    faults += 1
                    reset, mode = rng.choice(('PO', 'SW')), rng.choice(('auto', 'owner'))
                    trail.append(f'{step[0]}:{op.name}:{tag}:{reset}:{mode}')
                    st, v, outcome = after_cut(s_cut, design, reset, mode)
                    if outcome.startswith('STUCK'):
                        break
                    if v is None and mode == 'owner' and not design.hardened:
                        st, v = do_step(st, design, step)             # the owner retries the action
            if v:
                break
        if outcome.startswith('STUCK'):
            v = outcome
        v = v or check_kept(st, design)
        if v:
            bad[v] += 1
            example.setdefault(v, (run_i, trail))
        elif finished(st, design, steps[-1][1]):
            bad['ok:converged'] += 1
        else:
            bad['ok:stopped-safely'] += 1
    return bad, example


def finished(st, design, app):
    """The run ended with `app` installed on its own data and nothing in flux."""
    t = read_table(st.fl)
    e = next((x for x in t or () if x[0] == PKG[app]['mount']), None)
    if e is None:
        return False
    if fs_state([st.fl.read(maddr(e[3]) + i * SECTOR, UNIT) for i in range(nsec(e[4]))])[:2] != ('ok', app):
        return False
    return not design.hardened or not (Ctx(st, design).record() or {}).get('op')


# The owner's milestone on C/S2 (issue #9): use Bit Pirate, replace it with Meshtastic, use
# Meshtastic, then bring Bit Pirate back with its data, then Meshtastic again.
MILESTONE = (
    ('use', 'bitpirate'),
    ('replace', 'meshtastic', 'fresh'),
    ('use', 'meshtastic'),
    ('replace', 'bitpirate', 'restore'),
    ('use', 'bitpirate'),
    ('replace', 'meshtastic', 'restore'),
    ('use', 'meshtastic'),
)


def erase_counts(st, design, steps):
    """Per-sector erase counts of an uninterrupted run of `steps` (wear, [model])."""
    counts = Counter()
    for step in steps:
        if step[0] in ('use',):
            # an app's own write: one erase per data sector it rewrites
            label = PKG[step[1]]['mount']
            t = read_table(st.fl)
            e = next(x for x in t if x[0] == label)
            st2, _status, _v = use(st, design, step[1])
            for i in range(nsec(e[4])):
                counts[(maddr(e[3]) + i * SECTOR) // SECTOR] += 1
            st = st2
            continue
        st = owner_intent(st, step)
        runs = sessions(st, design, step[0], step[1:])
        st = runs[-1][1]
        for _sb, op in (x for t, _end, _status in runs for x in t):
            for p in op.prims:
                if p[0] == 'erase':
                    counts[p[1]] += 1
        b = boot(st, 'SW')
        if b not in ('L', 'BRICK'):
            st, _v = run_app(st, b[1], b[2])
    return counts


def region_name(idx, table):
    a = idx * SECTOR
    if a == TABLE:
        return 'table'
    if a in OTA:
        return 'otadata'
    if a in REC:
        return 'record'
    for e in table:
        if e[3] >= 0x10000 and maddr(e[3]) <= a < maddr(e[3]) + nsec(e[4]) * SECTOR:
            return e[0]
    return hex(a * SCALE // SECTOR)


