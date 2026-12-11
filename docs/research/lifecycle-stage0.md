# Stateful firmware lifecycle, Stage 0: stock flows, safeguards and architectures (#9, #77)

The findings of the lifecycle workstream's Stage 0 (issue #9, Session D, reactivated 2026-12-10): a placement replay, a
byte-level fault model of stock M5Launcher's data flows and of a minimal set of safeguards, a comparison of the
candidate architectures on equal assumptions, and the smallest implementation contract that the model supports.

- **Status:** research. **No architecture is selected; that is the owner's decision.** Nothing here is approved design,
  implemented in Launcher, or hardware-validated.
- **Three states, kept apart:** the model and its regressions are *implemented* and *automatically validated* (CI);
  no safeguard exists in any Launcher build; nothing is *hardware-validated*.
- **Code, reproduction, provenance and limitations:**
  [`research/guest-environments/lifecycle/`](../../research/guest-environments/lifecycle/README.md). Raw search output:
  [`results/searches.txt`](../../research/guest-environments/lifecycle/results/searches.txt).
- **Labels:** [V] verified in a primary source (file:line at a commit) or measured; [S] secondary, or an earlier
  research note not re-verified here; [I] inference; [model] a result of the host model, about the flows as modelled;
  [HW] needs the device; [?] unresolved. Launcher citations are at `3.0.0` (`4b06de6`) unless marked.

**Three distinctions hold throughout:**
- **Storage preservation is not security isolation.** Every option here preserves persisted bytes under the modelled
  operations; none stops one firmware from reaching another's flash. A plaintext SD copy of a firmware's state is an
  *added* exposure (card loss, guests that read the card), not isolation.
- **Persisted bytes are not live state.** A capture sees what a firmware last flushed. Leaving a firmware by power-off
  loses unflushed state in every design.
- **Firmware runs from flash.** Nothing here assumes an arbitrary binary can boot from SD; every option installs into an
  app slot first.

## 1. Summary

1. **Stock Launcher 3.0.0 cannot do a safe save → replace → restore today** [model; V source]. The model reproduces each
   known gap as a deterministic regression: the new guest inherits the old guest's `spiffs` with no fault at all
   (gap b); a cut during "Restore Data" or "Restore Last Data" lets the guest boot on torn data (gap a); a failed or
   missing backup never stops a delete (#18); restores are unverified (#20); a torn index orphans every backup (#19); an
   NVS wipe by a guest removes the backup prompts (H5); a tile whose app is linked to `spiffs` files and restores
   whatever `spiffs` holds, on the migrated device MeshCore's tile acting on the guest's data, if `/bkp` lists `spiffs`
   for MeshCore (#77; the device's index wasn't read).
2. **Clearing the boot selection is not a fail-closed gate** [V source; model]. With otadata erased and no factory app,
   ESP-IDF boots `ota_0` and rewrites otadata itself (`bootloader_utility.c:408-425, 491-506` @ v5.5.4). After a delete,
   Launcher renumbers OTA subtypes, so the remaining guest becomes `ota_0` (`app_registry.cpp:138-144, 482`). Clearing
   otadata during a restore is safe in C/S2 only because MeshCore happens to be `ota_0`; in R-data and D a software
   reset boots the guest on torn data. **Disabling the guest's image (magic byte) until its data is verified** is safe in
   all three layouts.
3. **With SD writes durable (no SD-REVERT), the minimal safeguard set closes every single-cut counterexample** in the
   model with fixed slots: none of 2,952 single-cut schedules over the milestone's three replaces, and none of 2,000
   seeded runs with up to four cuts each (1,964 completed the milestone; the rest stopped safely with an action that
   never took effect) [model]. **Under the model's SD-REVERT fault, fixed slots without the barrier lose data in 1,248 of
   5,676 single-cut schedules;** see item 6.
4. **Dynamic slots keep a brick window per replace** [model; V source]. Every dynamic replace writes the partition table
   twice with no copy (#24): 372 of 5,412 single-cut schedules brick (USB recovery). Fixed slots write the table zero
   times per replace.
5. **R-data's first offload through Launcher's delete endangers the identity** [model; V source]. Bit Pirate's
   compaction move overlaps `mcdata`'s old offset while the old table stays in force; a cut there leaves the identity
   only in flash no table lists (720 of 1,492 single-cut schedules). That migration must not use the stock delete.
6. **Same-session verification cannot defeat an SD that reverts a verified write** [model, under the SD-REVERT
   assumption]. Without a barrier, fixed slots lose the outgoing guest's data in 1,248 of 5,676 single-cut schedules
   that may revert the session's SD writes. A *durability barrier* (re-verify the capture after a reboot before
   overwriting its source) closes it in the model (none of 3,528), at one extra reboot per replace; the barrier itself
   assumes that a reboot makes earlier writes durable. Whether this card reverts writes is E7 [HW].
7. **The model found four flaws in the first safeguard draft**, all now regressions: capture-then-disable (the outgoing
   guest could run and write after its capture), a same-app restore that rolled newer data back, a retry that silently
   fell back to an older generation, and a recovery that could never finish an interrupted "keep".
8. **Ownership and the interruption record must live in a dedicated flash region** [model; V source]. NVS is erased by
   guests, otadata by the bootloader and every boot selection, the target partition by the restore itself, and SD may be
   the missing component. A plain table entry is not enough either: stock compaction would move it on the next delete
   (§3). The model's record is a region outside the table; the region's real placement is a requirement on the fork
   [I].

## 2. Stock Launcher 3.0.0, modelled

[`launcher_flows.py`](../../research/guest-environments/lifecycle/launcher_flows.py) reuses the existing NOR and SD fault
harness, `cardlab`'s partition-table, otadata and compaction logic, and the firmware catalog's placement replay. A power
cut is injected before and inside every flash and SD primitive; the next boot is a power-on-class or a software-class
reset; then either nobody touches the device (the boot screen's countdown auto-launches) or the owner opens Launcher.

**Boot behaviour the analysis stands on** [V]:
- **Keyboot** (myLibBuilder `0e6e513`, `bootloader_start.c:103-165`): Launcher on a power-on reset or deep-sleep wake;
  with `LauncherOnKey` set, only with the key held; with `DDLB` set, a deep-sleep wake goes back to the app; every other
  reset boots otadata's choice. The keyboot reads its config from NVS (`:170-205`), so a guest's `nvs_flash_erase`
  restores the defaults (`DDLB` off, `LauncherOnKey` unset).
- **Countdown** (`main.cpp:161-162, 370, 448-454`; `app_registry.cpp:297-302`): about 5 s, then, if any app is listed,
  a software restart, which the keyboot sends to otadata's choice. Nothing checks the app's data.
- **Launcher's settings are assumed to be its defaults** (`main.cpp:161-162, 167`); the device's settings were not
  read:
  - `bootToApp = true`: with it off, power-on stays in Launcher, but every software-class reset still boots the
    selected app on whatever data it has;
  - `autoBackup = true`: with it off, delete never asks the backup question and install restores without asking
    (`app_registry.cpp:438`, `sd_functions.cpp:678-689`);
  - `bootTimer = 4`.

  Both other values are modelled and tested.
- **ESP-IDF v5.5.4** (`bootloader_utility.c:195-196, 276-291, 379-470, 579-629`): slots are indexed by subtype and must
  be below the OTA app count; an invalid image falls back to lower slots, then higher ones, then Launcher (the test app).
  An image is invalid if its magic byte is not 0xE9 or its appended SHA-256 fails.

**Counterexamples** [model; source V]. Each is a regression in
[`tests/test_lifecycle_flows.py`](../../research/guest-environments/tests/test_lifecycle_flows.py); the
[lifecycle README](../../research/guest-environments/lifecycle/README.md#counterexamples-and-their-regressions) maps each
to its test.

| Flow | What the model shows | Source |
|---|---|---|
| Install, "Fresh Install" or no backup | The new guest starts on the previous guest's `spiffs`, with no fault (gap b, H10) | `partition_install_layout.cpp:20-26`; `sd_functions.cpp:701-721` |
| Install with "Restore Data" | "Setting boot" precedes the restore; a cut mid-restore boots the guest on torn data after the countdown or any soft reset (gap a) | `sd_functions.cpp:729-733, 735-755` |
| "Restore Last Data" | Erases the partition first; a cut leaves the selected guest on torn or blank data | `backup_manager.cpp:410-478` |
| Restore of a corrupt or short backup | Written back without a check and reported "Data restored" (#20, #19) | `backup_manager.cpp:353-371, 434-477` |
| Backup index write | Truncating rewrite; a cut leaves it unparseable, removing every prompt; backups become orphans (#19) | `backup_manager.cpp:45-62` |
| Delete with a failed backup | No card: no prompt at all; a failed write: an error, then the erase (#18) | `app_registry.cpp:437-454` |
| A tile whose app links `spiffs` (on the migrated device, MeshCore's) | It files whatever `spiffs` holds under its own app and later restores it over the current owner's newer data (#77). On the device `s_meshco = spiffs` [V registry read]; that MeshCore's tile offers these actions needs `/bkp` to list `spiffs` for MeshCore [I: the index wasn't read] | `backup_manager.cpp:289-305, 423-429`; `app_registry.cpp:595-603` |
| Partition-manager Backup | Filed under the first index entry that lists the label [V]; on the device that is MeshCore's only if MeshCore's entry lists `spiffs` and comes first [I] | `partitioner.cpp:795-830`; `backup_manager.cpp:207-222` |
| Guest erases NVS (e.g. Meshtastic's full reset) | Delete asks no backup question; the next install overwrites the guest's state (H5) | `app_registry.cpp:110-113, 437-440, 588-603` |
| Delete in C/S2 | Moves only `spiffs` into the deleted guest's slot (no self-overlap); `mcdata` never moves; only the table write can brick (#24) | `partition_table_model.cpp:389-543` |
| Delete MeshCore's app first (R-data) | `mcdata` moves, then Bit Pirate moves over `mcdata`'s old offset; the table is written last; a cut leaves the identity in no table | as above |
| Delete, then restart | Clears otadata; the restart boots `ota_0` (the resident in C/S2, the renumbered guest after an offload), not Launcher | `app_registry.cpp:482-489, 519` |

**What stock does well:** a backup writes a new numbered file and leaves older ones in place; a cut during a backup
never harms the live data (no findings in 44 schedules); the install writes its app and data before the table, so a cut
before the table write is harmless; and the image write holds the 16-byte header back, writes it last and verifies the
image (`src/idf/idf_update.cpp:258-283, 304-331`), so a half-written image never boots. Contract clause 6 extends that
mechanism: keep the magic byte unwritten until the data is verified too.

## 3. Architectures on equal assumptions

**Equal assumptions:**
- 8 MiB flash, and Launcher's fixed prefix up to `0x170000` (bootloader, table, `nvs` 20 KiB, otadata, Launcher
  `0x150000`, coredump), leaving `0x690000` (6.56 MiB) [V layout].
- MeshCore's lab build in a `0x170000` slot with `mcdata` `0x70000`; each guest's data `0x70000` (`spiffs`), as on the
  post-Stage-8 device.
- A hardened design adds an 8 KiB record region; with 64 KiB app alignment it costs up to `0x10000` of app capacity.
- Owner-driven switching at human rates; solid faults; SD durable after a reboot.

**Options:**
- **C/S2:** resident MeshCore plus one rotating guest (the post-Stage-8 device), with the minimal safeguard set, in fixed
  or dynamic slots.
- **D:** one managed app at a time; every app's state, MeshCore's identity included, on SD while another runs.
- **R-data:** MeshCore's data stays in flash permanently; its app rotates through a single app slot with the guests.
- **G3:** per-app partition-table views; every app resident, the table rewritten per switch.
- **Protocol P:** C/S2 plus the earlier automatic transaction (record store, generations, automatic resume).

| | **C/S2, fixed slots** | **C/S2, dynamic** | **D** | **R-data (fixed slot)** | **G3** | **Protocol P** |
|---|---|---|---|---|---|---|
| Largest guest app | `0x440000`; `0x430000` with the record [I arithmetic]; the current guest slot is `0x3E0000` [V] | as fixed, but placed per install | `0x620000`; `0x610000` with the record [model replay] | `0x5B0000`; `0x5A0000` with the record [model replay] | all apps at once in `0x690000`: MeshCore + Bit Pirate leave `0x60000`; Meshtastic does not also fit [I arithmetic] | as C/S2 minus a 36 KiB record store: `0x430000` [I] |
| Data per app | `0x70000` fixed (`spiffs`, SPIFFS subtype) | per image (any label Launcher places) | one shared data slot | `mcdata` + one guest `spiffs` | each app its own | as C/S2 |
| State representation | Guest: raw partition image + sidecar on SD; MeshCore: stays in flash | as fixed | every app (identity included): raw images on SD | MeshCore: stays in flash; guests as C/S2 | none copied; per-app table | generations + A/B manifest on SD; record store in flash |
| Migration from the post-Stage-8 device | Add a record partition in the free `0x60000` at the end (one table write, owner-gated), which the fork must exclude from delete, compaction and partition-manager edits; optional slot resize later | as fixed | Identity off flash onto SD (verified, host replica), delete MeshCore and `mcdata`: the largest, riskiest step | One-time offload of MeshCore's app: **not via Launcher's delete** (§1.5); host pack + gate path as in Stage 8, after a recovery point (#76) | Keyboot table logic (a bootloader write) + table per switch | Record store + resume logic; keyboot B1′ with a resident [S guest-environments.md] |
| Routine table writes per replace | **0** | 2 [model] | 0 if fixed, 2 if dynamic | 0 | 1 per switch [I] | 0 |
| Hottest-sector erases per replace | record 2 (3 with the barrier); data and image sectors 1 [model] | table 2; old guest region up to 3; record 2 [model] | as C/S2 + the identity's data restore on every MeshCore return [I] | as C/S2 + MeshCore's slot once per MeshCore session [I] | table 1 per switch [I] | records 0.75–1.62 per staged switch [S flash-endurance.md] |
| SD writes per replace | one 448 KiB capture + a small sidecar | same | + the identity's capture on every switch away from MeshCore | as C/S2 | none | captures + manifest |
| Device code | minimal set [I: 3–6 KB]; fits 3.1.0's 54,864 B app0 headroom comfortably, 3.0.0's 10,112 B tightly [V headroom] | same + dynamic paths | minimal set + identity handling | minimal set + MeshCore's re-install path | 3–5 KB + keyboot [S] | 18–32 KB [I]: 3.1.0 only |
| Bootloader change | none [model] | none | none | none | yes | B1′ with a resident [S] |
| Compatibility | Works on the migrated device; guests must fit the slot and use `spiffs` `0x70000` | any image Launcher can place | worst (identity moves off flash) | medium (one-time layout change) | poor (capacity, brick window) | as C/S2 |
| Failure recovery [model] | No finding in 2,952 single-cut and 2,000 multi-cut schedules; SD-REVERT needs the barrier | + 372 bricks in 5,412 single-cut schedules | gate matters: magic safe, otadata-only unsafe | gate matters: magic safe, otadata-only unsafe | table write per switch [I] | clean to 4–5 faults under its own model [S] |
| Identity exposure | in flash; never on SD | in flash | on SD (plaintext unless encrypted) during guests | in flash | in flash, hidden from guests' tables [I] | in flash |

### Fixed slots against dynamic delete / compaction / install

| | Fixed slots | Dynamic (Launcher's delete, compaction, install) |
|---|---|---|
| Table writes per replace | 0 | 2 (delete, install), each with no copy (#24) |
| Moves | none | unjournaled sector moves; with a resident data partition after the gap, a move can overrun it (R-data) |
| Brick window [model] | none | 124 of 1,768–1,864 single-cut schedules per replace |
| Erases per replace in the old guest's region [model] | 1 | up to 3 (remove, move destination, fresh start) |
| Guest admission | slot size, one data label and size, decided once | whatever fits the free space and the image's table |
| Record and recovery | slot offsets never change; the record names stable regions | offsets change per replace; the record must track them |

**Reading:** fixed slots avoid every routine table write and every compaction move, at the cost of deciding the guest
slot's size and data shape once. A guest that needs a different data label, a FAT partition or more data space needs an
owner-approved layout change (one table write with a full backup), not a routine replace.

**The record region and stock compaction are incompatible.** The model keeps its record outside the partition table.
The proposal puts it in a table entry at the end of flash, and stock `launcherPartitionCompact`
(`partition_table_model.cpp:364-387`) packs every entry, so the next delete would move it (from `0x7FE000` to
`0x3C0000` after deleting the C/S2 guest [model: `test_stock_compaction_would_move_a_record_partition_at_the_end_of_flash`]).
The fork must therefore exclude the record from delete, compaction and the partition manager's edits. This matters most
for dynamic slots: their numbers above assume a record that nothing moves [I].

### State, NVS and clean exit

- **What gets captured:** whole data partitions as raw images (format-agnostic: LittleFS or SPIFFS alike). Bit Pirate's
  and Meshtastic's important state is in their filesystem [S earlier notes].
- **NVS holds three different things; never restore a global NVS image:**
  - *app state* (NEMO keeps all its state there; Meshtastic a reboot counter and NimBLE bonds; MeshCore its Bluedroid
    bonds) [S];
  - *Launcher's registry and settings* (`l_apps`, `launcher` including the keyboot's keys) [V];
  - *bonds:* Launcher stashes NimBLE bonds per app label (`l_bonds`) [V].

  A global image would roll back Launcher's registry, the keyboot configuration and other apps' bonds. A
  filesystem-only proof of concept can defer NVS capture if admission excludes NVS-dependent guests (NEMO) and accepts
  re-pairing for the rest. A guest that erases NVS (Meshtastic's full reset) must not break the design: ownership and the
  interruption record live outside NVS (§4), and after a wipe the keyboot reverts to its defaults (power-on → Launcher),
  which is benign. A general design needs per-app NVS, most cleanly by giving Launcher a private NVS partition and
  swapping the 20 KiB `nvs` per app [S isolation study]; that changes the layout and is deferred.
- **Clean exit and flush:** Launcher cannot tell whether a firmware has flushed. MeshCore writes its message log about
  5 s after a change; Meshtastic autosaves every 2 h and on shutdown; Bit Pirate saves profiles explicitly [S]. A
  capture must follow a clean exit (or an idle period longer than the firmware's write-behind). C/S2 and R-data never
  capture MeshCore; D captures the identity's partition on every switch, so MeshCore's flush matters there.
- **Confidentiality:** SD captures are plaintext. A Meshtastic capture would contain its node key [S]; D puts the MeshCore
  identity on SD. Encryption is outside the minimal set (the earlier symbolic crypto model needs specialist review).

## 4. The smallest safe implementation contract (proposal)

The contract the model supports for a minimum proof of concept. Each clause cites the model evidence that needs it.

1. **Explicit state ownership.** A record names the owner (a stable app identity) of every data partition, or marks it
   *in flux* for one app; it also maps installed slots to apps. Stable identity: a package id from the SD firmware
   library's manifest, checked against the image digest; never the SD path's CRC [V `backup_manager.cpp:33-43`;
   model: `RecordPlacement`, #77 tests].
2. **The record survives the operation.** Two 4 KiB sectors written A/B with a sequence number and a check [model: M14],
   in a dedicated region outside `nvs`, otadata, every app and data partition and the SD card [model: `RecordPlacement`
   shows why each of those fails]. Requirements on the fork, not model results [I]: the region is never moved by
   compaction (stock compaction would move a plain table entry, §3), never deleted with an app, and protected from the
   partition manager's Format, Remove, Edit Size and Rename.
3. **Verified save before replace.** Before any write to a data partition its owner's live content must equal a verified
   generation (or the owner explicitly discards it, recorded). A capture streams flash through SHA-256, writes the file
   and commits it with a sidecar (app id, label, subtype, size, SHA-256, generation); a generation exists only when its
   file verifies against its sidecar. This applies to replace, delete, "Use <slot>", Fresh Install, the partition
   manager's Format and Restore, and a same-app restore (which keeps the newer live data instead) [model: M2, M7, M8].
   Reading the file back before writing the sidecar is defence in depth [I]: under the modelled faults the commit check
   subsumes it (mutant M1 is equivalent).
4. **Disable before capture.** Record the op, then disable the outgoing firmware's image (magic 0xE9 → 0x00), then
   capture [model: M4; `test_the_outgoing_guest_is_disabled_before_its_capture`].
5. **Compatible restore or a deliberate fresh state.** Verify the generation (hash, size, app id, label) before erasing;
   pin its number in the record; write; a deliberate fresh start erases the partition and is recorded [model: M2, M9,
   M12, M16]. Reading the written partition back and comparing is defence in depth [I]: the model has no non-crash
   program failure, so mutant M3 is equivalent there.
6. **Fail-closed boot after an incomplete install or restore.** Extending stock's deferred image header: write the
   incoming image with magic 0xFF (or keep the installed one disabled) until its data is verified and recorded as its own; then enable it (0xFF → 0xE9), then select
   it in otadata, then clear the op. Never rely on clearing otadata (it boots `ota_0`) or on Launcher's countdown alone
   (soft resets bypass Launcher) [model: `BootGate`, M5, M11]. "Enabled" means the whole image equals the package
   (magic 0xE9, SHA-256 equal to the recorded digest, the bootloader's own check), never "byte 0 reads 0xE9": otherwise
   restore the header from the verified package and check again before programming the magic [model:
   `EnableVerification`, M18–M20; added 2026-12-11].
7. **Launcher at power-on.** With an op recorded: no auto-launch; offer resume, abort (only before any data was
   overwritten), an older verified generation, a deliberate fresh start, or leave the app disabled. Auto-launch only an
   app that owns its data [model: M10, M11, M13].
8. **A recovery route when SD or a generation is missing or corrupt.** No card: wait; the app stays disabled; the resident
   (C/S2) or Launcher keeps working. The pinned generation corrupt: refuse it; offer an older verified generation or a
   fresh start (the owner accepts the loss). All copies lost: the host replica (snapshots, an overlay) is the only route
   [model: `test_recovery_with_no_card_waits_and_the_resident_keeps_working`,
   `test_a_corrupt_generation_offers_the_older_one_or_a_fresh_start`].
9. **No routine partition-table writes.** Fixed guest and data slots; layout changes only as owner-approved exceptions
   with a full host backup, until a crash-safe table update exists [model: dynamic bricks; R-data move].
10. **Admission for the first proof of concept:** guests whose persistent state is in their `spiffs` filesystem and that
    fit the fixed slot; NVS-dependent guests excluded; re-pairing accepted.

**Outside the minimal contract:** NVS capture, automatic resume, encryption, crash-safe compaction and table updates, and
robustness of the record against marginal cells (the protocol-P harness's premises B and R).

## 5. Recommendation (no selection) and unresolved trade-offs

**Recommendation for the first proof of concept, as a sequencing proposal:** C/S2 with fixed slots on the migrated
device, a dedicated record partition in the free space at the end of flash (excluded from delete, compaction and the
partition manager by the fork), and the contract above as a Launcher-fork
increment (the 3.1.0 baseline has the headroom). It is the only option that needs no identity migration, no bootloader
change and no routine table write; D, R-data, G3 and Protocol P stay documented alternatives:
- R-data if guest capacity becomes the constraint;
- D if NVS containment or full generality is needed;
- Protocol P if automatic resume is worth its code and record wear.

**Unresolved trade-offs for the owner:**
1. **Fixed or dynamic slots:** no brick window and no moves, against deciding the guest slot's size and data shape once.
2. **Durability barrier:** one extra reboot per replace, against relying on the card never reverting a verified write
   (E7 [HW]).
3. **Unknown owner after a lost record:** refuse (safe, blocks switching until the owner decides) or adopt (the owner
   asserts the owner).
4. **The record's home:** a new small partition (one owner-gated table write on the migrated device, plus the fork's
   exclusion from compaction and the partition manager) or a region a Launcher fork reserves outside the table.
5. **Launcher baseline:** a fork on 3.0.0 (10,112 B headroom) or 3.1.0 (54,864 B; an IDF 6 app under the 3.0.0 keyboot is
   untested [?]).
6. **The stable app identity's source:** a library-manifest id or the image's own description (whose project name is
   often generic in Arduino builds [I]).
7. **The disable mechanism:** magic 0x00 needs the SD package to re-enable an aborted guest; a keyboot check would not,
   but is a bootloader write.
8. **Plaintext SD captures:** accepted exposure, or encryption with specialist review.
9. **NVS:** a filesystem-only proof of concept, or the per-app NVS layout change first.
10. **Record wear:** 2 erases per record sector per replace with two sectors (3 with the barrier) [model]; more sectors
    or fewer record writes per replace lower it.
11. **MeshCore residency:** resident (fast switch, identity never on SD) against R-data's or D's guest capacity.

## 6. Evidence limits

- **Model only.** Solid NOR faults; atomic NVS; SD durable after a reboot; one model sector per 64 KiB; apps exit cleanly.
  Not modelled: FAT internals, 3.1.0's Update path and stale partition cache, the install's fallback restore through
  the partition map cached at boot (`sd_functions.cpp:749-751`, used only when the direct restore fails), the partition
  manager's Format, Rename and Edit Size, payload-carrying images, bond stashing, encryption. Details in the
  [lifecycle README](../../research/guest-environments/lifecycle/README.md#assumptions-and-limitations).
- **Mutation checks:** see the README; the survivors are equivalent under the modelled faults (M1, M3).
- **Code-size figures** for the contract are estimates [I]; nothing was built. The headroom figures are measured on the
  public release assets `Launcher-m5stack-cardputer.bin` [V, 2026-12-10]: 3.0.0
  (`de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee`) has a 1,366,144 B app image, leaving 10,112 B of
  the `0x150000` app0 slot; 3.1.0 (`5f3f74c8db15e83af428aaed6e51bfe7d7d2b11f555838293a4e13e18fecb25a`) has 1,321,392 B,
  leaving 54,864 B.
- **The device:** its `/bkp` index and Launcher settings were not read; the model's index contents are synthetic. The
  registry links (`s_meshco = spiffs`, `s_bitpir = spiffs`) are from a read-only Stage 8 registry read [V].
- **Nothing ran on hardware.** Every hardware question (E5 soft-reset tearing, E6 brown-out threshold, E7 SD durability,
  the guests' behaviour under Launcher) stays [HW].
