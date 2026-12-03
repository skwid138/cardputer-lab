# M5Launcher rehearsal, attempt 1: the disposable identity was lost

> **Date:** 2026-12-01. **Tracking:** [#5](https://github.com/skwid138/cardputer-lab/issues/5) (migration), [#9](https://github.com/skwid138/cardputer-lab/issues/9) (data isolation).
> **Outcome:** the fixes below held. [Attempt 2](m5launcher-rehearsal-attempt-2.md) (2026-12-02) completed the rehearsal.
> **Evidence:** a full read-only flash read taken after the failure (`verify-flash` digest matched; same device; secure boot and flash encryption disabled), kept privately outside this repository. Identities, the MAC and private paths are deliberately omitted here.

Labels: **[V]** verified against the cited source · **[HW]** observed in the device read · **[I]** inference · **[?]** unresolved.

## What happened

The rehearsal followed [the migration guide](../guides/m5launcher-migration.md) as written on 2026-12-01, with the Cap removed throughout:

| Step | Result |
|---|---|
| Stage 1: install Launcher 3.0.0 (host write, gated) | **Passed.** Safety read identical to the backup; write and `verify-flash` matched |
| Stage 2: install MeshCore v0.5.0 from SD, onboard a disposable identity ("ID 1") | **Passed** |
| Stage 3: rename MeshCore's `spiffs` to `mcdata` in Partition Manager; boot MeshCore | Boot showed ID 1, as expected, **but the rename was never written to flash** (below) |
| Stage 4: install Bit Pirate v1.8 from SD; save a profile | Profile saved. Partition Manager then listed a `spiffs` entry |
| Stage 4: boot MeshCore | **Failed.** Onboarding appeared; a new disposable identity ("ID 2") was created |

The rehearsal stopped there. The real identity was never on the device during the rehearsal; it is preserved in the verified backups.

## What the device read shows [HW]

- **The table** (MD5 valid):

  | Label | Type/subtype | Offset | Size |
  |---|---|---|---|
  | nvs | data/nvs | 0x9000 | 0x5000 |
  | otadata | data/ota | 0xE000 | 0x2000 |
  | app0 (Launcher) | app/test | 0x10000 | 0x150000 |
  | coredump | data/coredump | 0x160000 | 0x10000 |
  | meshco | app/ota_0 | 0x170000 | 0x170000 |
  | **spiffs** | data/spiffs | 0x2E0000 | 0x70000 |
  | bitpir | app/ota_1 | 0x350000 | 0x3E0000 |

  - **There is no `mcdata` entry.**
  - There is exactly one SPIFFS-subtype partition, and Launcher's app registry links **both** `meshco` and `bitpir` to it.
  - 0x730000–0x800000 is free.
- **`spiffs` holds a consistent SPIFFS volume** (formatted for 0x70000) with MeshCore's four files and identity **ID 2**.
  - ID 1 appears nowhere in flash.
  - No Bit Pirate profile and no LittleFS superblock remain.
- 0x730000–0x800000 is byte-identical to the safety read taken before Launcher was installed. **No separate partition for Bit Pirate was ever formatted there.**
- `meshco` and `bitpir` each hold exactly their release image, with the rest of each partition erased.

## Root cause

1. **The Stage 3 rename stayed in memory.**
   - In Launcher 3.0.0, Partition Manager's Rename edits an in-memory copy of the table and shows "Partition renamed" [V `partitioner.cpp:419-449`, `:815`]. Nothing is written until **Apply Changes** → "Write table?" → confirm, which shows "Writing table" and "Restart needed" and reboots [V `:725-760`, `:909`].
   - Leaving with Back asks "Discard changes?" [V `:940`].
   - **The guide said only "rename", never "Apply Changes".**
   - The read confirms the table was never rewritten with `mcdata` [HW].
   - **Owner's recollection** (supporting but uncertain, 2026-12-01): they renamed `spiffs` to `mcdata` and saw the new name in Partition Manager. They don't believe they chose Apply Changes. They aren't sure whether `mcdata` was still listed after Bit Pirate's install, and can't reconstruct every UI step.
2. **Bit Pirate's install adopted MeshCore's partition.**
   - Bit Pirate's image declares a `spiffs` data partition with no payload [HW: its merged image].
   - Launcher reuses any existing partition with the declared label, without erasing it, warning, or checking which app it belongs to [V `partition_install_layout.cpp:20-26`; `sd_functions.cpp:857`, `:702`, `:763`].
   - So Bit Pirate was installed at the next free offset (0x350000), sharing `spiffs` at 0x2E0000 [HW: matches the table].
   - Had `mcdata` existed, the same code would have created a new `spiffs` at 0x730000 [V same functions; I for the exact offset], and that region would no longer match the pre-Launcher read [HW: it does].
3. **Each firmware reformatted the other's data.**
   - Bit Pirate mounts LittleFS on the partition labelled `spiffs` and formats it if the mount fails [V Bit Pirate v1.8 `8a91778`, `LittleFsService.h:23`, `ProfileShell.cpp:95`; arduino-esp32 `LittleFS.h` default label]. Saving the profile formatted MeshCore's SPIFFS volume.
   - MeshCore mounts the first SPIFFS-subtype partition (no label), and on failure calls `SPIFFS.begin(true)`, which formats [V zbruceli MeshCore v0.5.0 `a06ed3a`, `src/main.cpp:256-262`]. Its next boot found LittleFS, formatted the partition (destroying the profile) and created ID 2.

**Ruled out:**
- Launcher re-sorting the table, or relabelling partitions when it boots an app. A boot only sets otadata and swaps BLE bond records [V `app_registry.cpp:376-405`].
- Launcher erasing or restoring data during the install. Data partitions with no payload are skipped [V `sd_functions.cpp:702`], and no Launcher backup existed to restore.
- Shared NVS. MeshCore keeps its identity and preferences only in SPIFFS, and its sources never use NVS [V `a06ed3a`]. Launcher's NVS registry only records the shared link [HW].

This is the collision the [B8 research](guest-environments.md) predicted for a shared `spiffs`. The rehearsal reached it because one on-device step silently didn't take effect, and nothing checked the device between on-device steps.

## Why the safeguards didn't catch it

- `rgate` and `pgate` guard **host writes** only. `pgate` would have refused the Stage 6 write; a regression test with this exact table now proves it.
- Stages 2–4 are **on-device** actions with no host check in between. The only planned check was the Stage 5 read, *after* both firmwares had run.
- A plain `cardlab image verify` of this read **passes**: a node whose identity sits in a partition labelled `spiffs` looks healthy.

## Changes made

- **Guide:**
  - Stage 3 now requires Apply Changes and a confirmation in Partition Manager.
  - Read-only **checkpoint reads** are required after every on-device layout change, and before any guest or MeshCore boots on a new layout.
  - New rules record the two Launcher behaviours above.
- **`cardlab image verify --resident mcdata --resident-size 0x70000`** makes a checkpoint pass or fail mechanically. It requires that:
  - the resident partition exists exactly once;
  - it is the first and lowest-offset SPIFFS entry;
  - it has the expected size;
  - it holds the identity.

  `spiffs` is rejected as a resident label.
- **Regression cases** built from this read's table, with synthetic contents:
  - `tests/test_cli.py::test_resident_checks_fail_on_the_rehearsal_1_layout`;
  - `::test_rehearsal_1_layout_passes_a_plain_verify` (documents the gap);
  - `tools/recovery/tests/pgate.bats` "rehearsal attempt 1's layout".

## SD card evidence (2026-12-01)

A one-time, read-only forensic image of the lab SD card was taken after attempt 1 and verified against a digest of the card itself. It is kept privately; it is not a routine step.

What it shows:
- **Firmware:** the SD copies of MeshCore v0.5.0 and Bit Pirate v1.8 match the pinned digests [HW].
- **Launcher's backup index:** `/bkp/backupData.json` lists both apps, each with one SPIFFS data partition labelled `spiffs` and an empty backup path. **No backup files exist** [HW].
  - This confirms "no Launcher backup existed to restore" above.
  - It means attempt 2's delete will show the "Backup data for …?" prompt, because automatic backup is on and the index lists a data partition [V `app_registry.cpp:436-452`].
  - A reinstall can't show "Previous backup found. Restore?", which needs an existing backup file [V `sd_functions.cpp:669-689`].
- **Nothing else on the card bears on the failure.** It holds only the two firmware files, the backup index and Launcher's settings file. The settings file was inspected by key name and type only; it holds Wi-Fi fields and device-keyed entries, so treat it as private.

## Open questions

- [?] Exactly how Partition Manager was left after the rename. The owner believes Apply Changes was not chosen; the exit path isn't known. This doesn't change the fix.
  - A Launcher UX suggestion ("Partition renamed" could say the change is unsaved) isn't tracked. It would rest on an uncertain recollection, and the staged design is deliberate.
- [?] Whether a partition Launcher creates over stale bytes that happen to be a valid SPIFFS volume would be mounted by MeshCore as-is. Launcher does not erase new data partitions [V], so an old identity could reappear. Not exercised.
- The robustness fix at the firmware layer remains "Option 2": MeshCore mounting by label and failing closed instead of silently formatting. This read is the first hardware evidence for why it matters.
