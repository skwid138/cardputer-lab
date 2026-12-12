# ADR-0004: Managed fixed slots as the first lifecycle increment

- Status: Proposed (2026-12-11). Accepted only after the owner accepts the increment; a hardware proof of concept follows separately
- Evidence: implemented and host-tested in the lab's Launcher fork (draft PRs `skwid138/Launcher#12`–`#14`, with `#10` and `#11`); **not hardware-validated**
- Date: 2026-12-11
- Related: [ADR-0003](0003-launcher-resident-meshcore-co-install.md) (historical; not superseded: preserving the MeshCore identity was an objective of that migration, not an absolute requirement of the lab's firmware lifecycle), [#9](https://github.com/skwid138/cardputer-lab/issues/9), [#77](https://github.com/skwid138/cardputer-lab/issues/77), [Stage 0 research](../research/lifecycle-stage0.md)

## Context

The goal is on-device, stateful firmware switching from the SD card with each firmware's state preserved. Stock Launcher
cannot do a safe save → replace → restore ([Stage 0](../research/lifecycle-stage0.md) §1): installs inherit other guests'
data, restores are unverified and boot on torn data after a cut, a failed backup doesn't stop a delete, an NVS wipe
removes the prompts, and clearing otadata is not a gate. Ownership must live somewhere guests, the bootloader and the
restore itself don't erase.

## Decision

The first increment, in the lab's Launcher fork on the 3.1.0 baseline, is **C/S2 with fixed slots**:

1. **Fixed slots.** The device's current table is the layout policy: MeshCore resident (`meshco`, `mcdata`), one managed
   app slot (`bitpir`, 0x3E0000) and one managed data slot (`spiffs`, 0x70000). No routine table writes, moves or
   compaction. The policy is data; residency is a role, not code.
2. **A record partition** `lcrec` (custom type 0x40, subtype 0x00, 0x7F0000, 64 KiB): an eight-sector ring of
   sequence-numbered, fingerprinted, SHA-256-checked records naming each slot's owner and any operation in progress.
   Unknown, corrupt, ambiguous or foreign records refuse every managed operation; a cut in the very first record write
   still reads as blank, so setup stays possible. The record's encoding and layout fingerprint are pinned formats.
3. **Stable app ids** from an SD library manifest, checked against the image digest; state generations on the card,
   verified in full before use and pinned by number and digest in the record. Numbers start above every number already
   on the card and are never written over, so a record older than the card, or a second device sharing it, can't
   overwrite a copy. "Latest" means the record's mark for the app, never an older copy found on the card.
4. **The switch protocol:** disable the outgoing image before capturing its data, and again at the top of every later
   phase; re-verify the capture after a reboot before overwriting its source; refuse an image header for another chip
   or revision before anything is recorded; write the new image with its magic held; restore, start fresh or keep only by explicit
   choice; enable last and verify. Interruptions resume from the record; the owner chooses recovery; nothing auto-launches
   while an operation is pending.
5. **Refuse, don't adapt, the stock flows** that would bypass the record on a managed device (installs, delete, table
   edits, stock backup/restore of protected ranges). Devices without `lcrec` keep stock behaviour.
6. **Admission:** guests whose persistent state is in their data partition, that fit the slot, and that don't write raw
   flash, self-update or keep state in NVS. NVS is never captured or restored; Launcher's NimBLE bond stash, keyed by
   slot label, is dropped for the slot unless it belongs to the incoming app.
7. **Fork-only build env** `m5stack-cardputer-managed` (the stock Cardputer env plus `LAUNCHER_LIFECYCLE`); the stock
   env compiles none of it. On a table without `lcrec` the managed build behaves as stock.

## Consequences and limits

- **Not isolation:** any running firmware can still write any flash; the safeguards bind this Launcher build only.
- **Not power-loss-proof:** host fault injection covers solid cuts and SD reverts; marginal cells and real card behaviour
  are hardware questions. The barrier assumes a reboot makes earlier SD writes durable.
- **Guest capacity and shape** are fixed: an app up to 0x3E0000 and a 0x70000 `spiffs` data partition. Anything else needs
  an owner-approved layout change.
- **Lost per switch:** NVS-held state (phone pairings), volatile state, and anything a guest hadn't flushed.
- **Plaintext captures** on the card: disposable or non-sensitive state only.
- **Flash cost** in Launcher's `app0`: 28,672 B of its headroom (1,351,968 B against 1,323,296 B; 24,288 B left of
  0x150000), static RAM +368 B (the engine is allocated on first use).
- **Not chosen now** (documented alternatives): dynamic slots (a brick window per replace), R-data (MeshCore's app rotates,
  more guest capacity, a risky first migration), D (everything on SD, identity offload), protocol P (automatic resume).
  Permanent MeshCore residency is not a commitment of this decision.
