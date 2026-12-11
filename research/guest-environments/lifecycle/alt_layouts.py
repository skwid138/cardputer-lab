"""Host model of the alternative lifecycle layouts R-data and D (#9, #77).  RESEARCH ONLY.

Not product code, not a selection, and not evidence about a device.  Every result is
[model]: about the flows as modelled, under `launcher_flows.py`'s named fault assumptions
(solid NOR faults, atomic NVS, SD durable after a reboot, clean app exits).

`launcher_flows.py` is imported unchanged, so Stage 0's code, tests and results stay
byte-identical.  This module adds what Stage 0 left open:

  * Fixed single-slot layouts on Stage 0's equal assumptions (`LAYOUTS`): R-data keeps
    MeshCore's `mcdata` in flash and rotates every app, MeshCore's too, through one
    managed app slot; D keeps one app slot and one shared data slot, with every other
    app's state, MeshCore's identity included, on SD.
  * `slot_switch` / `slot_recover`: the Stage 0 contract (docs/research/lifecycle-stage0.md
    section 4) for one managed slot whose occupant's data label may differ from the
    incoming app's.  Stage 0's `h_replace` cannot express that: it finds the outgoing app
    as "the installed app that mounts the incoming app's data label" and skips the
    `meshco` label, so it hardcodes C/S2's resident.
  * `rdata_migrate`: a managed one-time migration from C/S2 to R-data that copies the
    identity to its new offset and verifies it before the single table write, against
    Stage 0's counterexample for the stock delete (the identity left in no table).
  * `marked`: an optional newest-generation mark per app in the flash record, which turns a
    silent rollback to an older generation (after an SD revert of the newest capture) into a
    refusal.

D needs a MeshCore build that mounts the shared data slot: the lab fork's data label is a
build define (`DATA_PARTITION`, research/meshcore-builds/README.md "LAB").  `build('D-fixed')`
expresses that build by setting MeshCore's mount label to `spiffs` for the duration, and
restores it afterwards.  A per-switch relabel instead (keeping the strict `mcdata` label) is
measured separately as table writes (`relabel_brick_points`).

The MeshCore oracle here is stricter than Stage 0's in one case: the lab build refuses an
unmountable volume [S: earlier N1 note], but what it does with a mountable volume holding
another app's files is unresolved [?], so starting on one is counted as an INV1 finding.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import launcher_flows as lf  # noqa: E402

SLOT = 'slot0'                  # the managed app slot's label: a slot, not an app
LAYOUTS = {
    # R-data: MeshCore's data stays in flash as the first and lowest SPIFFS partition (what
    # cardlab's resident check requires); one guest `spiffs`; one managed slot (ota_0)
    # up to 0x7F0000, leaving 0x10000 at the end for the record region [I placement].
    'R-data-fixed': lf.FIXED + (('mcdata', 1, 0x82, 0x170000, 0x70000), ('spiffs', 1, 0x82, 0x1E0000, 0x70000),
                                (SLOT, 0, 0x10, 0x250000, 0x5A0000)),
    # D: one shared data slot and one managed slot, the same record reservation.
    'D-fixed': lf.FIXED + (('spiffs', 1, 0x82, 0x170000, 0x70000), (SLOT, 0, 0x10, 0x1E0000, 0x610000)),
}

# Both directions through the single slot, MeshCore's identity included.
ROTATION = (
    ('use', 'meshcore'),
    ('switch', 'bitpirate', 'restore'),
    ('use', 'bitpirate'),
    ('switch', 'meshtastic', 'fresh'),
    ('use', 'meshtastic'),
    ('switch', 'meshcore', 'restore'),
    ('use', 'meshcore'),
    ('switch', 'bitpirate', 'restore'),
    ('use', 'bitpirate'),
)

# What the owner does right after the migration: bring MeshCore back, then the guest.
AFTER_MIGRATION = (
    ('switch', 'meshcore', 'restore'),
    ('use', 'meshcore'),
    ('switch', 'bitpirate', 'restore'),
    ('use', 'bitpirate'),
)


@contextlib.contextmanager
def build(layout):
    """The app builds a layout needs.  D: MeshCore mounts the shared slot (`spiffs`)."""
    if layout != 'D-fixed':
        yield
        return
    old = lf.PKG['meshcore']['mount']
    lf.PKG['meshcore']['mount'] = 'spiffs'
    try:
        yield
    finally:
        lf.PKG['meshcore']['mount'] = old


# ---------------------------------------------------------------- initial states

def initial(layout, design, sd_present=True):
    """A synthetic device in `layout` with MeshCore in the managed slot and in use.

    R-data-fixed: `mcdata` holds MeshCore's data, `spiffs` Bit Pirate's (it was the guest).
    D-fixed: the shared slot holds MeshCore's data; Bit Pirate's state is a verified SD
    generation.  Meshtastic has never run."""
    assert design.hardened and design.record == 'dedicated' and design.gate == 'magic' and design.slots == 'fixed'
    table = LAYOUTS[layout]
    fl = lf.Flash(size=lf.MODEL_SIZE, sector=lf.SECTOR, span=lf.SPAN, prog_chunk=64)
    fl.apply(('prog', lf.TABLE, lf.table_bytes(table)))
    sd = lf.SD({lf.PKG[a]['path']: lf.package_bytes(a) for a in lf.APPS}, present=sd_present)
    slot = next(e for e in table if e[0] == SLOT)
    for i, u in enumerate(lf.image_units('meshcore')):
        fl.apply(('prog', lf.maddr(slot[3]) + i * lf.SECTOR, u))
    fl.apply(('prog', lf.OTA[0], lf.ota_entry(1)))
    ghost, ctr, owners = {}, 1, {}

    def put(label, app):
        nonlocal ctr
        e = next(x for x in table if x[0] == label)
        for i in range(lf.nsec(e[4])):
            fl.apply(('prog', lf.maddr(e[3]) + i * lf.SECTOR, lf.data_unit(app, ctr, i)))
        ghost[app] = (ctr, True, False)
        owners[label] = app
        ctr += 1

    if layout == 'R-data-fixed':
        put('mcdata', 'meshcore')
        put('spiffs', 'bitpirate')
    else:
        put('spiffs', 'meshcore')
        blob = b''.join(lf.data_unit('bitpirate', ctr, i) for i in range(7))
        sd.files['/lc/bitpirate/spiffs.1.bin'] = blob
        sd.files['/lc/bitpirate/spiffs.1.json'] = lf.sidecar_bytes('bitpirate', 'spiffs', 1, blob)
        ghost['bitpirate'] = (ctr, True, False)
        ctr += 1
    rec = {'seq': 1, 'owners': owners, 'apps': {SLOT: 'meshcore'}, 'op': None}
    if marking(design) and layout == 'D-fixed':
        rec['marks'] = {'bitpirate': [1, hashlib.sha256(blob).hexdigest()[:16]]}
    fl.apply(('prog', lf.REC[0], lf.record_bytes(rec)))
    return lf.St(fl, sd, (), tuple(sorted(ghost.items())), ctr)


# ---------------------------------------------------------------- one managed slot

def marked(design):
    """`design` plus a newest-generation mark per app in the flash record: the number and
    hash of the app's latest committed capture, written with the record update that follows
    the capture (before its source is overwritten).  A restore whose newest verified
    generation is not the marked one is refused instead of silently using an older one."""
    d = copy.copy(design)
    d.mark = True
    return d


def marking(design):
    return getattr(design, 'mark', False)


def slot_switch(ctx, app, choice='restore', resume=False):
    """Replace the managed slot's occupant with `app` (the Stage 0 contract, one slot).

    The data partition at stake is the incoming app's (`PKG[app]['mount']`) and its owner is
    whatever the record says, which need not be the outgoing app: in R-data, leaving
    MeshCore for Bit Pirate touches no data at all, and leaving MeshCore for Meshtastic
    captures Bit Pirate's `spiffs`, not MeshCore's `mcdata`.  The outgoing app's own data,
    under another label, stays where it is."""
    pkg = lf.PKG[app]
    label = pkg['mount']
    try:
        image = ctx.sd_read(pkg['path'])
    except lf.SDAbsent:
        return 'refused:no-sd'
    if image != lf.package_bytes(app):
        return 'refused:package-corrupt'
    rec = ctx.record()
    if rec is None:
        return 'refused:no-record'
    table = ctx.table()
    slot_e = ctx.entry(SLOT, table)
    data_e = ctx.entry(label, table)
    if slot_e is None or data_e is None:
        return 'refused:layout'
    if slot_e[4] < pkg['slot']:
        return 'refused:slot-too-small'
    pending = rec.get('op')
    if pending and not resume:
        return 'refused:op-pending'
    apps = dict(rec.get('apps') or {})
    owners = dict(rec.get('owners') or {})
    out_app = apps.get(SLOT)
    owner = owners.get(label)
    if owner is None and not resume:
        return 'refused:unknown-owner'
    if owner is not None and owner.startswith('~') and owner[1:] != app:
        return 'refused:another-op-in-flux'
    if owner == app and choice == 'restore':
        choice = 'keep'                                      # never roll an app's own live data back
    if choice == 'keep' and owner not in (app, '~' + app):
        return 'refused:not-own-data'
    marks = dict(rec.get('marks') or {})
    if choice == 'restore':
        g = lf.gens(ctx, app, label)
        if not g:
            return 'refused:no-verified-generation'
        if marking(ctx.d) and not resume and app in marks and [g[0][0], g[0][1][:16]] != marks[app]:
            return 'refused:newest-generation-missing'

    def body(**kw):
        return dict(kw, marks=marks) if marking(ctx.d) else kw

    op = {'kind': 'switch', 'app': app, 'choice': choice, 'out': out_app, 'phase': 'leaving'}
    if resume and pending and pending.get('gen') is not None:
        op['gen'] = pending['gen']
    yield from ctx.write_record(body(owners=owners, apps=apps, op=op), 'rec-leaving')
    # The slot will be overwritten whatever the outgoing app mounts: disable it first.
    yield from lf.disable_image(ctx, slot_e)
    if (owner and not owner.startswith('~') and choice != 'keep'
            and not lf.covered(ctx, owner, label, data_e)):
        n = yield from lf.h_capture(ctx, owner, label)      # the data's owner, not the slot's occupant
        if n is None:
            return 'recovery:capture-failed'
        if marking(ctx.d):
            marks[owner] = [n, next(x[1] for x in lf.gens(ctx, owner, label) if x[0] == n)[:16]]
        if ctx.d.barrier:
            yield from ctx.write_record(body(owners=owners, apps=apps, op=dict(op, phase='captured')), 'rec-captured')
            return 'pause:durability-barrier'
    src = None
    if choice == 'restore':
        g = lf.gens(ctx, app, label) or []
        if op.get('gen') is not None:
            g = [x for x in g if x[0] == op['gen']]
        if not g:
            return 'recovery:generation-unavailable'
        op = dict(op, gen=g[0][0])
        src = g[0][2]
    elif choice == 'fresh':
        src = b'\xff' * (lf.nsec(data_e[4]) * lf.UNIT)
    if src is not None:
        owners[label] = '~' + app
    yield from ctx.write_record(body(owners=owners, apps=apps, op=dict(op, phase='data')), 'rec-data')
    yield from lf.write_image(ctx, app, slot_e, lf.image_units(app, 0xFF))
    if src is not None:
        yield from lf.h_write_data(ctx, data_e, src, 'fresh' if choice == 'fresh' else 'restore')
        if ctx.part_bytes(data_e) != src:
            return 'recovery:data-verify-failed'
    owners[label] = app
    apps[SLOT] = app
    yield from ctx.write_record(body(owners=owners, apps=apps, op=dict(op, phase='enable')), 'rec-owner')
    return (yield from lf.h_finish(ctx, app, slot_e))


def slot_recover(ctx, choice='retry'):
    """Owner-driven recovery (Stage 0's `h_recover` for the managed slot, and the migration).

    retry  finish the recorded op from its phase; older / fresh: the owner accepts a loss;
    abort  only before any slot or data write: re-enable the outgoing app from its package;
    leave  do nothing (the slot stays disabled; Launcher keeps working)."""
    rec = ctx.record()
    if not rec or not rec.get('op'):
        return 'nothing-to-recover'
    op = rec['op']
    if op['kind'] == 'migrate':
        return (yield from rdata_migrate(ctx))
    app = op['app']
    if choice == 'leave':
        return 'left-disabled'
    label = lf.PKG[app]['mount']
    slot_e = ctx.entry(SLOT)
    data_e = ctx.entry(label)
    if op['phase'] in ('leaving', 'captured'):
        if choice == 'abort':
            if op.get('out'):
                ok = yield from lf.enable_image(ctx, slot_e, op['out'])
                if not ok:
                    return 'recovery:enable-needs-sd'
            yield from ctx.write_record(dict(rec, op=None), 'rec-abort')
            return 'aborted'
        return (yield from slot_switch(ctx, app, op['choice'], resume=True))
    if op['phase'] == 'data':
        if lf.valid_image_bytes(ctx, slot_e) != app:
            return (yield from slot_switch(ctx, app, op['choice'], resume=True))
        marks = None
        if op.get('choice') == 'keep' and choice == 'retry':
            blob = None
        elif choice == 'fresh' or op.get('choice') == 'fresh':
            blob = b'\xff' * (lf.nsec(data_e[4]) * lf.UNIT)
        else:
            g = lf.gens(ctx, app, label)
            if g is None:
                return 'refused:no-sd'
            want = op.get('gen')
            pool = [x for x in g if want is None or x[0] < want] if choice == 'older' else [
                x for x in g if want is None or x[0] == want]
            if not pool:
                return 'refused:no-verified-generation'
            blob = pool[0][2]
            if choice == 'older' and marking(ctx.d):           # the owner accepted the older one
                marks = dict(rec.get('marks') or {}, **{app: [pool[0][0], pool[0][1][:16]]})
        if blob is not None:
            if ctx.head(slot_e) == 0xE9:
                yield from lf.disable_image(ctx, slot_e)
            yield from lf.h_write_data(ctx, data_e, blob, 'recover')
            if ctx.part_bytes(data_e) != blob:
                return 'recovery:data-verify-failed'
        rec = ctx.record()
        if marks is not None:
            rec = dict(rec, marks=marks)
        yield from ctx.write_record(dict(rec, apps=dict(rec['apps'], **{SLOT: app}),
                                         owners=dict(rec['owners'], **{label: app}),
                                         op=dict(op, phase='enable')), 'rec-owner')
    return (yield from lf.h_finish(ctx, app, slot_e))


# ---------------------------------------------------------------- R-data's one-time migration

def rdata_migrate(ctx, order='copy-first'):
    """Managed migration from C/S2 (hardened, fixed) to `R-data-fixed`, resumable from the record.

    copy-first (proposed): disable both images; copy `mcdata` and `spiffs` to their new
    offsets, which overlap neither source (they land in MeshCore's retired app region),
    and verify each; erase the new slot's first sector (so nothing in it can boot); write
    the table once; record the slot as empty.  The identity is in a listed partition at
    every point: the old table lists the old copy until the new table lists the new one.
    table-first (the counterexample): the same steps with the table written before the copies.

    MeshCore's package must be on SD: its app is retired here and comes back through
    `slot_switch`.  No SD write is involved; the identity never leaves flash."""
    try:
        pkg = ctx.sd_read(lf.PKG['meshcore']['path'])
    except lf.SDAbsent:
        return 'refused:no-sd'
    if pkg != lf.package_bytes('meshcore'):
        return 'refused:package-corrupt'
    rec = ctx.record()
    table = ctx.table()
    if rec is None:
        return 'refused:no-record'
    op = rec.get('op')
    if op and op.get('kind') != 'migrate':
        return 'refused:op-pending'
    target = {e[0]: e for e in LAYOUTS['R-data-fixed']}
    if op is None:
        if (rec.get('owners') or {}).get('mcdata') != 'meshcore' or ctx.entry(SLOT, table) is not None:
            return 'refused:not-cs2'
        op = {'kind': 'migrate', 'order': order, 'phase': 'copy',
              'src': {lbl: ctx.entry(lbl, table)[3] for lbl in ('mcdata', 'spiffs')}}
        yield from ctx.write_record(dict(rec, op=op), 'rec-migrate')

    def copy():
        for lbl in ('mcdata', 'spiffs'):
            src, dst = lf.maddr(op['src'][lbl]), lf.maddr(target[lbl][3])
            n = lf.nsec(target[lbl][4])
            for i in range(n):
                data = ctx.st.fl.read(src + i * lf.SECTOR, lf.UNIT)
                yield lf.write_op(f'copy-{lbl}-{i}', ctx.st.fl, dst + i * lf.SECTOR, data)
            if any(ctx.st.fl.read(dst + i * lf.SECTOR, lf.UNIT) != ctx.st.fl.read(src + i * lf.SECTOR, lf.UNIT)
                   for i in range(n)):
                return False
        return True

    if ctx.entry(SLOT, table) is None:                       # the old table is in force
        for lbl in ('meshco', 'bitpir'):
            e = ctx.entry(lbl, table)
            if e is not None:
                yield from lf.disable_image(ctx, e)
        if op['order'] == 'copy-first':
            ok = yield from copy()
            if not ok:
                return 'recovery:copy-verify-failed'
        yield lf.erase_op('erase-slot-head', target[SLOT][3])
        rec = ctx.record()
        yield from ctx.write_record(dict(rec, op=dict(op, phase='table')), 'rec-table')
        yield from lf.write_table(ctx, list(LAYOUTS['R-data-fixed']))
    if op['order'] == 'table-first':
        ok = yield from copy()
        if not ok:
            return 'recovery:copy-verify-failed'
    rec = ctx.record()
    yield from ctx.write_record(dict(rec, apps={}, op=None), 'rec-migrated')
    return 'migrated'


def rdata_migrate_table_first(ctx):
    return (yield from rdata_migrate(ctx, 'table-first'))


# ---------------------------------------------------------------- sessions, apps, oracle

OP = {'switch': slot_switch, 'migrate': rdata_migrate, 'migrate-table-first': rdata_migrate_table_first}


def sessions(st, design, kind, args):
    """One owner action as Launcher sessions; a durability barrier pauses after a capture and
    the owner reboots (SD settles) before the next session resumes from the record."""
    out = [lf.run(st, design, OP[kind], *args)]
    while isinstance(out[-1][2], str) and out[-1][2].startswith('pause:') and len(out) < 4:
        out.append(lf.run(out[-1][1], design, slot_recover, 'retry'))
    return out


def run_app(st, app, label, nvs_erase=False):
    """`lf.run_app`, except that MeshCore starting on a mountable volume holding another
    app's files is a finding ([?]: the lab build's behaviour there is unresolved)."""
    if app == 'meshcore':
        t = lf.read_table(st.fl) or ()
        e = next((x for x in t if x[0] == lf.PKG['meshcore']['mount']), None)
        if e is not None:
            state = lf.fs_state([st.fl.read(lf.maddr(e[3]) + i * lf.SECTOR, lf.UNIT) for i in range(lf.nsec(e[4]))])
            if state[0] == 'ok' and state[1] != 'meshcore':
                return st, f'INV1:meshcore-ran-on-{state[1]}-data'
    return lf.run_app(st, app, label, nvs_erase)


def use(st, design, app, nvs_erase=False):
    """The owner launches `app` from the managed slot and uses it (a clean exit)."""
    if ((lf.Ctx(st, design).record() or {}).get('apps') or {}).get(SLOT) != app:
        return st, 'not-installed', None
    _t, st2, status = lf.run(st, design, lf.h_launch, SLOT)
    if status != 'launched':
        return st2, status, None
    b = lf.boot(st2, 'SW')
    if b not in ('L', 'BRICK') and b[1] == app:
        st3, v = run_app(st2, app, b[2], nvs_erase)
        return st3, 'used', v
    return st2, f'booted-{b}', None


def owner_intent(st, step):
    """Oracle bookkeeping: a deliberate fresh start gives the app's previous data up."""
    if step[0] == 'switch' and len(step) > 2 and step[2] == 'fresh':
        st = st.copy()
        ver, _keep, _f = st.g(step[1])
        st.set_g(step[1], (ver, False, True))
    return st


def pending(st, design):
    return (lf.Ctx(st, design).record() or {}).get('op')


def do_step(st, design, step):
    """One scenario step without faults.  Before an action, the owner lets Launcher finish
    any recorded op (it offers resume first)."""
    kind = step[0]
    if kind == 'use':
        st, _status, v = use(st, design, step[1], len(step) > 2 and step[2] == 'nvs_erase')
        return st, v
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
    if pending(st, design):
        _t, st, _s = lf.run(st, design, slot_recover, 'retry')
    st = owner_intent(st, step)
    _t, st2, status = sessions(st, design, kind, step[1:])[-1]
    if status in ('replaced', 'migrated'):
        b = lf.boot(st2, 'SW')                               # both end in a software restart
        if b not in ('L', 'BRICK'):
            return run_app(st2, b[1], b[2])
    return st2, None


def continue_scenario(st, design, steps):
    for step in steps:
        st, v = do_step(st, design, step)
        if v:
            return st, v
    return st, None


def after_cut(st, design, reset, mode):
    """The next boot after an interruption, then nobody touches the device (`auto`) or the
    owner opens Launcher and resumes (`owner`).  Returns (state, violation, outcome)."""
    st = st.copy()
    b = lf.boot(st, reset)
    if b == 'BRICK':
        return st, None, 'STUCK:brick'
    if b != 'L':
        st2, v = run_app(st, b[1], b[2])
        return st2, v, f'boot:{b[1]}'
    if mode == 'auto':
        b2 = lf.auto_launch(st, design)
        if b2 in ('L', 'BRICK'):
            return st, None, f'launcher:{b2}'
        st2, v = run_app(st, b2[1], b2[2])
        return st2, v, f'auto:{b2[1]}'
    _t, st2, status = lf.run(st, design, slot_recover, 'retry')
    return st2, None, f'recover:{status}'


def explore(layout, st, design, step, then=(), sd_revert=False, prog=lf.NOR_PROG, erase=lf.NOR_ERASE,
            resets=('PO', 'SW'), modes=('auto', 'owner')):
    """Every single power cut during one owner action (every session of it), every next-boot
    class and owner mode, then the rest of the scenario (owner mode); INV1 and INV2.
    Returns (Counter of outcomes, {finding: first witness})."""
    with build(layout):
        st = owner_intent(st, step)
        trace = [x for t, _e, _s in sessions(st, design, step[0], step[1:]) for x in t]
        out, first = Counter(), {}
        for i, (sb, op) in enumerate(trace):
            for vname, s2 in lf.crash_variants(sb, op, prog, erase):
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
                                out[outcome] += 1
                                first.setdefault(outcome, (i, op.name, tag, reset, mode, outcome))
                                continue
                            if v is None:
                                s4, v = continue_scenario(s4, design, then if mode == 'owner' else ())
                            if v is None:
                                v = lf.check_kept(s4, design)
                            out[v or ('ok:' + outcome.split(':')[0])] += 1
                            if v and v not in first:
                                first[v] = (i, op.name, tag, reset, mode, outcome)
        return out, first


def prefix_state(layout, design, steps):
    """The state after running `steps` without faults (asserting no finding)."""
    with build(layout):
        st = initial(layout, design)
        for step in steps:
            st, v = do_step(st, design, step)
            assert v is None, (step, v)
        return st


def random_runs(layout, design, n, seed=7, steps=ROTATION, max_faults=4, sd_revert=False):
    """Seeded random schedules over `steps`, up to `max_faults` cuts per run at random
    primitives (deep fault models), random next-boot classes and owner modes; the owner
    lets Launcher finish a recorded op before each step."""
    rng = random.Random(seed)
    bad, example = Counter(), {}
    with build(layout):
        for run_i in range(n):
            st = initial(layout, design)
            faults, trail, v, outcome = 0, [], None, ''
            for step in steps:
                if pending(st, design):
                    _t, st, status = lf.run(st, design, slot_recover, 'retry')
                    trail.append(f'recover:{status}')
                trace = None
                if step[0] not in ('use', 'sd', 'rot') and faults < max_faults and rng.random() >= 0.5:
                    st = owner_intent(st, step)
                    trace = [x for t, _e, _s in sessions(st, design, step[0], step[1:]) for x in t]
                if not trace:
                    st, v = do_step(st, design, step)
                    trail.append(step[0])
                else:
                    sb, op = rng.choice(trace)
                    tag, s_cut = rng.choice(list(lf.crash_variants(sb, op, lf.DEEP_PROG, lf.DEEP_ERASE)))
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
                if v:
                    break
            if outcome.startswith('STUCK'):
                v = outcome
            v = v or lf.check_kept(st, design)
            if v:
                bad[v] += 1
                example.setdefault(v, (run_i, trail))
            elif lf.finished(st, design, steps[-1][1]) and not pending(st, design):
                bad['ok:converged'] += 1
            else:
                bad['ok:stopped-safely'] += 1
    return bad, example


# ---------------------------------------------------------------- costs per switch

def costs(st, step, runs):
    """Counts over one uninterrupted action's sessions: table and record erases, the most
    erases of any real 4 KiB sector of the partition holding MeshCore's data, how many
    partition captures (448 KiB each) went to SD and how many of them were the identity's."""
    table = lf.read_table(st.fl)
    ident = next(e for e in table if e[0] == lf.PKG['meshcore']['mount'])
    ident_sectors = {(lf.maddr(ident[3]) + i * lf.SECTOR) // lf.SECTOR for i in range(lf.nsec(ident[4]))}
    erases, caps, ident_caps = Counter(), 0, 0
    for t, _e, _s in runs:
        for _sb, op in t:
            for p in op.prims:
                if p[0] == 'erase':
                    erases[p[1]] += 1
                elif p[0] == 'sdw' and p[1].endswith('.bin'):
                    caps += 1
                    ident_caps += p[1].startswith('/lc/meshcore/')
    return {
        'step': step,
        'sessions': len(runs),
        'table': erases[lf.TABLE // lf.SECTOR],
        'record': sum(erases[a // lf.SECTOR] for a in lf.REC),
        'identity_sector_erases': max(erases[s] for s in ident_sectors),
        'sd_captures': caps,
        'identity_sd_captures': ident_caps,
    }


def switch_costs(layout, design, steps=ROTATION):
    """`costs` per uninterrupted switch of `steps`, plus where MeshCore's latest data is
    afterwards ('flash' or 'sd')."""
    rows = []
    with build(layout):
        st = initial(layout, design)
        for step in steps:
            if step[0] != 'switch':
                st, v = do_step(st, design, step)
                assert v is None, (step, v)
                continue
            st = owner_intent(st, step)
            runs = sessions(st, design, step[0], step[1:])
            row = costs(st, step, runs)
            _t, st, status = runs[-1]
            assert status == 'replaced', (step, status)
            row['meshcore_where'] = lf.findable(st, 'meshcore', design)
            rows.append(row)
            b = lf.boot(st, 'SW')
            st, v = run_app(st, b[1], b[2])
            assert v is None, (step, v)
    return rows


def cs2_costs(design):
    """The same counts for C/S2 with Stage 0's `h_replace`: replacing the guest, and going
    back to the resident MeshCore and to the guest, which are launches (an otadata write)."""
    st = lf.initial('C/S2', design)
    st, v = lf.do_step(st, design, ('use', 'bitpirate'))
    rows = []
    for step in (('replace', 'meshtastic', 'fresh'), ('launch', 'meshco'), ('launch', 'bitpir'),
                 ('replace', 'bitpirate', 'restore')):
        st = lf.owner_intent(st, step)
        runs = lf.sessions(st, design, step[0], step[1:])
        row = costs(st, step, runs)
        _t, st, status = runs[-1]
        assert status in ('replaced', 'launched'), (step, status)
        row['meshcore_where'] = lf.findable(st, 'meshcore', design)
        rows.append(row)
        b = lf.boot(st, 'SW')
        st, v = lf.run_app(st, b[1], b[2])
        assert v is None, (step, v)
    return rows


def relabel_brick_points(design):
    """D with MeshCore's strict `mcdata` label kept: every switch to or from MeshCore must
    relabel the shared slot, i.e. rewrite the partition table (no copy is kept, #24).
    Returns (cut points in that one write that leave no valid table, all cut points)."""
    with build('D-fixed'):
        st = initial('D-fixed', design)
    ctx = lf.Ctx(st.copy(), design)
    relabelled = [('mcdata' if e[0] == 'spiffs' else e[0], *e[1:]) for e in LAYOUTS['D-fixed']]
    op = next(lf.write_table(ctx, relabelled))
    points = list(lf.crash_variants(st, op, lf.DEEP_PROG, lf.DEEP_ERASE))
    bricks = sum(1 for _tag, s in points if lf.read_table(s.fl) is None)
    return bricks, len(points)
