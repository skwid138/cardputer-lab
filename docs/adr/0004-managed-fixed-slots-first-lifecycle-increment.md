# ADR-0004: Managed fixed slots as the first lifecycle increment

- Status: Accepted (2026-12-13, owner). Proposed 2026-12-11. Accepting it selects the architecture; it does not validate the implementation (see "Selected, not validated")
- Implementation state: implemented and host-tested in the lab's Launcher fork (draft PRs `skwid138/Launcher#12`–`#14`, with `#10` and `#11`); **not hardware-validated**
- Date: 2026-12-13
- Related: [ADR-0003](0003-launcher-resident-meshcore-co-install.md) (historical; not superseded: preserving the MeshCore identity was an objective of that migration, not an absolute requirement of the lab's firmware lifecycle), [#9](https://github.com/skwid138/cardputer-lab/issues/9), [#77](https://github.com/skwid138/cardputer-lab/issues/77), [Stage 0 research](../research/lifecycle-stage0.md)

## Context

The goal is on-device, stateful firmware switching from the SD card with each firmware's state preserved. Stock Launcher
cannot do a safe save → replace → restore ([Stage 0](../research/lifecycle-stage0.md) §1): installs inherit other guests'
data, restores are unverified and boot on torn data after a cut, a failed backup doesn't stop a delete, an NVS wipe
removes the prompts, and clearing otadata is not a gate. Ownership must live somewhere guests, the bootloader and the
restore itself don't erase.

## Decision

The first bounded increment, in the lab's Launcher fork on the 3.1.0 baseline, is **C/S2 with fixed slots: one resident
plus one managed guest**:

1. **Fixed slots.** The device's current table is the layout policy: MeshCore resident (`meshco`, `mcdata`), one managed
   app slot (`bitpir`, 0x3E0000) and one managed data slot (`spiffs`, 0x70000). No moves or compaction. The policy is
   data; residency is a role, not code, and permanent MeshCore residency is not a requirement.
2. **A dedicated 64 KiB ownership-record partition** `lcrec` (custom type 0x40, subtype 0x00, at 0x7F0000), whose first
   eight 4 KiB sectors are the initial record ring: sequence-numbered, fingerprinted, SHA-256-checked records naming each
   slot's owner and any operation in progress. Unknown, corrupt, ambiguous or foreign records refuse every managed
   operation; a cut in the very first record write still reads as blank, so setup stays possible. Adding the entry is a
   one-time, owner-approved table write, the only one in this increment; until then the device is unmanaged. The
   production record format is not final: measured journal write frequency and flash endurance are reviewed first, and a
   later change of ring length is not assumed to be migration-free.
3. **Stable app ids** from an SD library manifest, checked against the image digest; state generations on the card,
   verified in full before use and pinned by number and digest in the record. Numbers start above every number already
   on the card, and a generation is created exclusively: an existing copy, or a storage query that fails or is
   uncertain, refuses the save rather than writing over a copy. "Latest" means the record's mark for the app, never an
   older copy found on the card.
4. **The switch protocol:** disable the outgoing image before capturing its data, and again at the top of every later
   phase; re-verify the capture after the durability barrier (5) before overwriting its source; refuse an image header for
   another chip or revision before anything is recorded; write the new image with its magic held; restore, start fresh
   or keep only by explicit choice; enable last and verify. Interruptions resume from the record; the owner chooses
   recovery; nothing auto-launches while an operation is pending.
5. **The SD durability barrier is, initially, a full power cycle with USB disconnected.** The menu asks the owner to
   power off, unplug USB and power on, and the engine passes the barrier only in a boot whose reset reason is power-on.
   Neither a reboot nor deep sleep is taken to make SD writes durable. An automatic equivalent is later research and
   needs evidence first.
6. **Refuse, don't adapt, the stock flows** that would bypass the record on a managed device (installs, delete, table
   edits, stock backup/restore of protected ranges). Devices without `lcrec` keep stock behaviour.
7. **Admission:** guests that fit the slot and whose **application persistence** (state the guest's own code, and the
   libraries it links, keep) is only in their data partition, with no state in NVS, no raw flash writes outside that
   partition and no self-update. Those claims come from an explicit admission declaration for each image; an image's
   size and header can't establish them. Admitting a guest is **review policy**: the owner's review of each declaration
   decides whether its claims hold. The **mechanical checks** are narrower and are not admission: the manifest parser,
   the digest match and the slot fit show that a declaration exists, is well formed and belongs to that image; cardlab's
   declaration check requires a non-empty basis but doesn't judge what it says; and the device reads only the claims.
   None of them shows that a claim is true. The platform runtime's own writes are outside the claims; see "Runtime
   admission is unresolved" below. NVS is never captured or restored; Launcher's NimBLE bond stash, keyed by slot label,
   is dropped for the slot unless it belongs to the incoming app.
8. **Fork-only build env** `m5stack-cardputer-managed` (the stock Cardputer env plus `LAUNCHER_LIFECYCLE`); the stock
   env compiles none of it. On a table without `lcrec` the managed build behaves as stock.

## Consequences and limits

- **Selected, not validated.** This decision selects the architecture. The implementation still needs its open reviews,
  build provenance the owner accepts, and a hardware proof of concept, separately approved and on the development unit
  only. Nothing in this ADR is a hardware result.
- **Not isolation:** any running firmware can still write any flash; the safeguards bind this Launcher build only.
- **Not power-loss-proof:** host fault injection covers solid cuts and SD reverts; marginal cells and real card behaviour
  are hardware questions.
- **The barrier's check is partial.** On the ESP32-S3 a chip brown-out and the super watchdog report the same reset
  reason as a power-on (0x01, `ESP_RST_POWERON`; ESP-IDF v6.1.1 `components/soc/esp32s3/include/soc/reset_reasons.h`),
  and no reset reason shows that USB was unplugged or that the card lost power. That part rests on the owner following
  the prompt.
- **Runtime admission is unresolved.** The Arduino runtime itself initialises NVS at every boot (erasing the whole
  partition on some errors, which every app on the device shares) and marks a pending app valid in otadata. Whether a
  guest can be admitted with those runtime writes, how a declaration names its runtime, and whether an unlisted runtime
  is refused by review alone or by a mechanical check are owner decisions tracked in cardputer-lab #96. This ADR
  doesn't decide them, and the whole-NVS erase is not treated as a harmless exception in the meantime.
- **Guest capacity and shape** are fixed: an app up to 0x3E0000 and a 0x70000 `spiffs` data partition. Anything else needs
  an owner-approved layout change.
- **Lost per switch:** NVS-held state (phone pairings), volatile state, and anything a guest hadn't flushed.
- **Plaintext captures** on the card: disposable or non-sensitive state only.
- **Flash cost** in Launcher's `app0` (0x150000), measured 2026-12-13: the managed env at fork `957f73a` (#14) is
  1,357,552 B against 1,323,296 B for the stock env at the integration base `44431d7`, so +34,256 B with 18,704 B left;
  static RAM +352 B (83,376 B against 83,024 B; the engine is allocated on first use). The stock build reproduced the
  normalized digest recorded for that tree on 2026-12-10. These figures come from the lab's corrected build-provenance
  tooling, after its review fixes, which the owner hasn't accepted yet (a 2026-12-12 PlatformIO core event and the
  tooling's defects were investigated; no firmware result was found to change). They are restated if an accepted rebuild
  differs. They replace +34,176 B measured at `a9b08a9`, before #14's last fixes, and the 2026-12-11 figure (+28,672 B),
  measured before the generation and barrier changes. Little headroom is left: further managed features need size work
  or a layout change. These figures are **historical**: they describe the #14 tree only. They are not evidence about
  the managed candidate that replaces it (#14 plus the fork's lifecycle-safety, runner-deadline and strict-manifest
  drafts, `skwid138/Launcher#16`, `#15` and `#17`), which has no accepted provenance build yet; its size and digests
  come from that build.
- **Alternatives kept as future research:** dynamic slots (a brick window per replace), R-data (MeshCore's app rotates,
  more guest capacity, a risky first migration), D (everything on SD, identity offload), protocol P (automatic resume),
  and an automatic durability barrier.
