# Lifecycle Stage 0 research (#9, #77)

Host-only research for the stateful firmware lifecycle (issue #9, Session D, reactivated 2026-12-10; Stage 0
authorized the same day). The findings, the architecture comparison and the proposed implementation contract are in
[`docs/research/lifecycle-stage0.md`](../../../docs/research/lifecycle-stage0.md).

- **Status:** research code. Not product code, not a `cardlab` dependency, not an approved design.
- **Nothing here is hardware evidence.** Every result is [model]: a statement about the flows as modelled, under the
  fault assumptions listed below. Nothing ran on a device and no firmware was executed.
- **Implemented / automatically validated / hardware-validated:** the model and its regressions are implemented and
  pass in CI. No safeguard is implemented in Launcher, and nothing is hardware-validated.

| Path | What |
|---|---|
| `replay_post_stage8.py` | Launcher 3.0.0 placement replay on the post-Stage-8 layout (original committed unchanged, then refactored into `replay()`) |
| `launcher_flows.py` | Byte-level fault model of stock Launcher's data flows, the keyboot and ESP-IDF boot selection, and a minimal safeguard set |
| `searches.py` | Deeper deterministic and seeded searches (about 40 s) → `results/searches.txt` |
| `mutation_checks.py` | Targeted mutation checks of the model's guards (about a minute) → `results/mutation-checks.txt` |
| `results/replay-post-stage8-public.json` | The replay's output from the public firmware images |
| `../tests/test_lifecycle_replay.py`, `../tests/test_lifecycle_flows.py` | Deterministic regressions and the fast seeded subset (66 tests, about 3 s), run in CI by the existing research step |
| `alt_layouts.py`, `alt_searches.py`, `alt_mutation_checks.py`, `../tests/test_alt_layouts.py` | Follow-up on the alternative layouts R-data and D ([below](#follow-up-the-alternative-layouts-r-data-and-d)) → `results/alt-layouts.txt`, `results/alt-mutation-checks.txt` |

## Reproduce

From the repository root (CPython 3.12, standard library only; the replay and the model import
`research/firmware-catalog/inspect_images.py` and `tools/cardlab/src` read-only):

```sh
python3 -I -B -m unittest discover -s research/guest-environments/tests -p 'test_lifecycle_*.py' -v
python3 -I -B research/guest-environments/lifecycle/searches.py > research/guest-environments/lifecycle/results/searches.txt
python3 -I -B research/guest-environments/lifecycle/mutation_checks.py . "$(command -v python3)" > research/guest-environments/lifecycle/results/mutation-checks.txt
python3 -I -B research/guest-environments/lifecycle/replay_post_stage8.py . MESHTASTIC_FACTORY_BIN BIT_PIRATE_BIN
```

`searches.py` is deterministic (its random section uses `seed=7`); a re-run reproduced `results/searches.txt` byte
for byte. The tests use synthetic images and states built in the test; no firmware binary is in Git.

**2026-12-11, enable verification:** after the enable fix (`EnableVerification`, in the regression table below), both
results files were regenerated with the commands above (CPython 3.12.15). `results/searches.txt` changed only in its
model hash. Every count and finding is unchanged: the cut schedules come from uninterrupted traces, which the fix leaves
as they were, and neither the oracle nor `finished()` inspects the image, so the false "done" was invisible to them (the
bootloader fell back to the resident). A second run reproduced it byte for byte. `results/mutation-checks.txt` changed in its model hash and adds M18–M22 and the M21+M22
double mutant; M11 and S5 now also fail the new tests.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-10/11 |
| Python | CPython 3.12.15 (`uv`-managed), standard library only |
| Launcher | `3.0.0` `4b06de691df15b0fe6a9f09f56d1d107bbf32b12` (citations are file:line at this commit). Headroom: the public release assets `Launcher-m5stack-cardputer.bin` 3.0.0 `de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee` (app image 1,366,144 B, 10,112 B left in app0) and 3.1.0 (`20f41f0`) `5f3f74c8db15e83af428aaed6e51bfe7d7d2b11f555838293a4e13e18fecb25a` (1,321,392 B, 54,864 B left) |
| Keyboot | myLibBuilder `0e6e513` `patches/esp-idf/components/bootloader/subproject/main/bootloader_start.c`; `CONFIG_BOOTLOADER_SKIP_VALIDATE_IN_DEEP_SLEEP=n` (`patches/esp32-arduino-lib-builder/configs/defconfig.common.append:71`) |
| ESP-IDF | v5.5.4 `735507283d` `bootloader_utility.c` (`:195-196`, `:276-291`, `:310-320`, `:379-470`, `:491-515`, `:579-629`) |
| Reused, unmodified | `harness/nor.py`, `harness/sdcard.py`; `cardlab.partitions`, `cardlab.otadata`, `cardlab.image._compacted_offsets`; `research/firmware-catalog/inspect_images.py` |
| Original replay | SHA-256 `7fe0e195bdbc31bc626d98e93a2c53d28978aaebe5d59a1d84de1ab7bdc497a8` (first commit of this folder); its output `8e30d53b3fa84c82b402085a1ce6f69f10bf93f5a0a6c8ff66410a4d1fcce88b` |
| Replay inputs (public, never executed) | Meshtastic 2.7.26 ADV `factory.bin` `fcac1774fa88b5bf44662bcefa74e33879a68c3e8b057b9bd441bec98f590959`; Bit Pirate v1.8 `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` |
| Model hash | recorded at the top of `results/searches.txt` |

**Replay refactor:** `replay()` returns the dictionary the CLI prints; the CLI output on the public inputs stayed
byte-identical. `normalize_ota=True` adds Launcher's OTA renumbering after a delete (`normalizeOtaSubtypes`,
`app_registry.cpp:138-144, 482`), which the original omits; offsets are unchanged. The replay's evidence limit: Launcher
3.0.0 rules as the inspector and `cardlab` model them; its moves and layouts are modelled, not observed.

## What the flow model covers

- **Layouts:** C/S2 (the post-Stage-8 table: resident MeshCore `ota_0` + `mcdata`, Bit Pirate `ota_1` + `spiffs`),
  R-data (MeshCore's app offloaded, `mcdata` kept) and D (one app, MeshCore's data on SD).
- **Stock flows:** "Backup Data", "Restore Last Data", delete with its backup prompt, compaction moves and the table
  write, install with "Setting boot" before the restore, "Restore Data" / "Fresh Install", launch, and partition-manager
  backup filing; the `/bkp/backupData.json` index; the NVS registry keys the prompts depend on.
- **Boot:** the keyboot (power-on and deep-sleep → Launcher unless `LauncherOnKey` is set; other resets → otadata), the
  countdown's software restart, ESP-IDF's otadata selection, `ota_0` from an empty otadata (and its own write of
  otadata), slot indexing by subtype, and fallback to other slots, then Launcher.
- **Faults:** a power cut before or inside every flash and SD primitive (NOR `prefix`, `bits`, `partial`, `preprog`;
  SD torn); optional SD-REVERT of the session's writes; SD absent; SD-ROT; an unreported short write; a guest's
  `nvs_flash_erase`; next boot of the power-on or software class; nobody touching the device or the owner opening
  Launcher.
- **Invariants (oracle):** INV1, a firmware runs only on its own data at its latest kept version, or on a blank
  partition the owner chose; INV2, every kept version stays findable: in a listed partition, or in an SD copy the design
  can find (otherwise `lost`, `flash-unlisted`, `sd-orphan` or `sd-misfiled`); `STUCK:brick`, no valid table.
- **Safeguards ("hardened"):** see the doc's implementation contract. Variants: `gate` (disable the image, clear
  otadata, or stock order), `record` (dedicated region or NVS), `unknown` owner (refuse or free), `slots` (fixed or
  dynamic), `barrier` (re-verify a capture after a reboot).

## Assumptions and limitations

- **Launcher's settings are its defaults** (`main.cpp:161-162, 167`); the device's settings were not read:
  - `bootToApp = true`: the countdown launches otadata's app. With it off, power-on stays in Launcher, but every
    software-class reset still boots the selected app (`test_gap_a_does_not_depend_on_the_countdown`);
  - `autoBackup = true`: delete asks the backup question and install asks "Restore Data / Fresh Install". With it off,
    delete never asks and install restores unasked (`test_without_auto_backup_delete_never_asks_and_install_restores_unasked`);
  - `bootTimer = 4` (a countdown of about 5 s); `DDLB` off and `LauncherOnKey` unset (the keyboot's defaults).

  `Design(boot_to_app=..., auto_backup=...)` models the other values.
- **Solid NOR faults only.** Marginal cells (premises B and R) are the protocol-P harness's subject and are not re-run
  here; the record store's A/B scheme is only checked against solid tears.
- **NVS is atomic** and modelled as a key-value store; Launcher's own NVS writes and the bootloader's otadata write are
  not crash points.
- **SD writes become durable at the next session** (the harness's optimistic assumption, `sdcard.SD.settle`). The
  barrier's result depends on it; E7 [HW] is the open question.
- **Scale:** one model sector stands for 64 KiB (every modelled partition is 64 KiB-granular). An app image carries
  three content units (header, body, hash), but its write erases its whole footprint, taken as the package's slot size
  [I: the real images fill their slots to within 64 KiB], with the header written last as Launcher does. Data partitions
  are 7 units (448 KiB) whose bytes are tagged for the oracle only; the code under test only reads, hashes and copies
  bytes.
- **Apps exit cleanly:** the model checks what a firmware starts on and records what it leaves; unflushed runtime state
  and a firmware's own crash consistency are out of scope. A firmware that finds foreign or torn data is flagged at
  start, whether it would format (Meshtastic, `begin(true)`) or adopt it.
- **Not modelled:** FAT internals, the 3.1.0 "Update" path and its stale partition cache, the install's fallback
  restore through the partition map cached at boot (`restorePartitionFromBackup`, `sd_functions.cpp:749-751`; used only
  when the direct restore fails), the partition manager's Format/Rename/Edit Size, Wi-Fi/OTA installs,
  payload-carrying images, BLE bond stashing, encryption.
- **The record region:** the model's `REC` sectors sit outside the partition table, so no modelled operation can move or
  erase them. A real record partition would need the fork to exclude it from delete, compaction and the partition
  manager; stock compaction would move it
  (`test_stock_compaction_would_move_a_record_partition_at_the_end_of_flash`).

## Counterexamples and their regressions

Stock Launcher 3.0.0 [model; V source]:

| Regression (`tests/test_lifecycle_flows.py`) | What happens | Source |
|---|---|---|
| `test_fresh_install_reuses_the_previous_guests_data` | Meshtastic starts on Bit Pirate's `spiffs` (gap b, H10), with no fault at all | `partition_install_layout.cpp:20-26`; `sd_functions.cpp:701-721` |
| `test_cut_during_install_restore_boots_the_guest_on_torn_data` | A cut mid-restore; power-on's countdown or any soft reset boots the guest on torn data (gap a) | `sd_functions.cpp:729-733` before `:735-755`; `main.cpp:448-454`; keyboot `:145-146` |
| `test_cut_during_restore_last_data_boots_the_guest_on_torn_data` | "Restore Last Data" erases first; a cut leaves the selected guest on torn or blank data | `backup_manager.cpp:410-478` (erase `:434`) |
| `test_a_rotted_backup_is_restored_without_a_check` | A corrupt backup is written back and reported restored (#20) | `backup_manager.cpp:434-477` |
| `test_a_short_backup_is_indexed_and_later_restored` | An unreported short write becomes the "last backup" (#19/#20) [I: the fault] | `backup_manager.cpp:353-371` |
| `test_a_torn_index_write_orphans_every_backup` | A torn index removes every prompt; backups become orphans (#19) | `backup_manager.cpp:45-62`; `app_registry.cpp:437-440, 595-603`; `sd_functions.cpp:669-691` |
| `test_a_failed_backup_does_not_stop_the_delete`, `test_a_backup_that_fails_after_the_prompt_does_not_stop_the_delete` | No card: no prompt; a failed write: an error, then the delete (#18) | `app_registry.cpp:437-454` |
| `test_meshcores_tile_backs_up_and_restores_the_guests_partition` | With `s_meshco = spiffs` [V registry read] and an index entry listing `spiffs` for MeshCore [I: synthetic; the device's index wasn't read], MeshCore's tile files the guest's data and later overwrites the guest's newer data (#77) | `backup_manager.cpp:289-305, 423-429` |
| `test_partition_manager_backup_is_filed_under_the_first_listing_app` | The partition manager files `spiffs` under the first index entry that lists it [V]; in the synthetic index that is MeshCore's [I for the device] | `partitioner.cpp:795-830`; `backup_manager.cpp:207-222` |
| `test_an_nvs_wipe_removes_the_delete_backup_prompt` | After a guest's `nvs_flash_erase`, delete asks nothing; the next install overwrites the guest's state (H5) | `app_registry.cpp:110-113, 437-440, 588-603` |
| `test_rdata_delete_cut_leaves_the_identity_in_no_table` | R-data's first offload: a cut while Bit Pirate moves over `mcdata`'s old offset leaves the identity only in flash no table lists | `partition_table_model.cpp:389-489, 491-543` |
| `test_cs2_guest_delete_cut_never_touches_the_identity`, `test_a_torn_table_write_bricks` | Deleting the C/S2 guest moves only `spiffs` and never touches `mcdata`; only the table write can brick (#24) | `partition_table_model.cpp:491-543` |
| `test_cleared_otadata_boots_ota_0_and_the_bootloader_rewrites_otadata` | An empty otadata boots `ota_0`, not Launcher, and the bootloader erases and rewrites otadata sector 0 | IDF `bootloader_utility.c:408-425, 491-506, 310-320` |
| `test_after_offloading_meshcore_the_renumbered_guest_boots_on_any_soft_reset` | After a delete, renumbering makes the remaining guest `ota_0` and the cleared otadata selects it | `app_registry.cpp:138-144, 482-489`; IDF `:195-196, 276-291` |
| `test_a_stock_delete_reboots_into_the_resident` | The delete's restart boots the resident, not Launcher | `app_registry.cpp:486-489, 519` |
| `BootGate.test_clearing_otadata_is_safe_only_where_a_resident_is_ota_0` | "Clear the boot selection" during a restore: safe in C/S2 only because MeshCore is `ota_0`; in R-data and D a soft reset boots the guest on torn data | as above |
| `RecordPlacement.*` | Ownership kept in NVS is erased by a guest (free unknowns lose data; refusing blocks); a restore erases its own target first; every boot selection erases an otadata sector | `partition_table_model.cpp:939-999`; IDF `:491-506` |
| `SdDurability.test_same_session_verification_cannot_stop_an_sd_revert` | A verified capture that reverts at the next cut, while its source is being overwritten, is lost | `sdcard.py` SD-REVERT [S by analogy] |

Flaws the model found in the first safeguard draft, each now a regression:

| Regression | Flaw | Fix |
|---|---|---|
| `test_the_outgoing_guest_is_disabled_before_its_capture` | Capture-then-disable: a soft reset after the capture booted the outgoing guest, whose new writes the capture missed | Disable before capture (Protocol P's rule) |
| `test_restoring_the_same_app_keeps_its_newer_live_data` | "Replace with the same app, restore" rolled the app's newer live data back | Keep the app's own live data |
| `test_a_resumed_replace_never_swaps_in_an_older_generation` | A retry after the restored generation rotted silently used an older one | Pin the generation in the record |
| `test_an_interrupted_keep_finishes_without_any_generation` | Liveness: recovery of an interrupted keep demanded a generation, leaving the guest disabled | Finish a keep without data writes |
| `EnableVerification.*` (found in review, 2026-12-11) | The enable counted a header reading 0xE9 as enabled and programmed 0xE9 over any 0xFF header, so recovery after a cut header rewrite reported the op done over an image the bootloader rejects | "Enabled" = the whole image equals the package; otherwise restore sector 0 from the package first |

## Mutation checks

`results/mutation-checks.txt`: **33 of 37 mutants killed** (including the M1+M2 and M21+M22 double mutants).

- **M1 (skip the read-back before the sidecar) — equivalent:** a generation is committed only when its file verifies
  against its sidecar at use (`gens()`), so a bad file is never used either way; with that check also removed (M1+M2) the
  tests fail.
- **M3 (skip the verify after writing data) — equivalent under the modelled faults:** a write either completes or a cut
  ends the session; a non-crash program failure (a worn or failing cell) isn't modelled. The check stays in the contract.
- **M21, M22 (no image check after restoring sector 0; no read-back after the enable) — each equivalent, because the
  other catches it:** under the modelled faults a magic programmed over a matching image always verifies, and an image
  that differs beyond sector 0 is refused either before or after the magic; with both removed (M21+M22) the tests fail.
  Both checks stay in the contract.
- Killed: every safeguard guard (M2, M4–M20, M21+M22), the modelled stock and boot behaviour the counterexamples rely on (S1–S7),
  the `bootToApp` and `autoBackup` settings (S8, S9)
  and the replay's overlap, renumbering and `spiffs`-survival rules (R1–R3). The first run exposed three untested paths
  and an ESP-IDF slot-indexing gap in the boot model; all four are fixed and covered.

## Follow-up: the alternative layouts R-data and D

A bounded follow-up (2026-12-11) on the two layouts Stage 0 kept as alternatives, after the owner selected C/S2 with
fixed slots as the first increment. **No selection;** R-data and D stay host-only research. Every result is [model].

- **What it adds** (`alt_layouts.py`; `launcher_flows.py` is imported unchanged, so Stage 0's files and results stay
  byte-identical):
  - fixed single-slot layouts on Stage 0's equal assumptions, with 0x10000 kept at the end for the record region
    [I placement]: `R-data-fixed` (`mcdata` 0x70000 at 0x170000, the first and lowest SPIFFS partition; a guest `spiffs`
    0x70000; one managed app slot of 0x5A0000) and `D-fixed` (one shared `spiffs` 0x70000; one managed slot of
    0x610000);
  - `slot_switch` / `slot_recover`: Stage 0's contract (§4 of the doc) for one managed slot whose occupant's data label
    may differ from the incoming app's. Stage 0's `h_replace` can't express that: it finds the outgoing app as "the
    installed app that mounts the incoming app's data label" and skips the `meshco` label (`installed_for`), i.e. it
    hardcodes C/S2's resident;
  - `rdata_migrate`: a managed one-time migration from C/S2 to R-data that copies `mcdata` and `spiffs` into MeshCore's
    retired app region (overlapping neither source), verifies them and erases the new slot's first sector before one
    table write; and the same steps with the table written first, as the counterexample;
  - `marked(design)`: each app's newest committed generation (number and digest) in the flash record, written with the
    record update that already follows a capture; a restore whose newest verified generation isn't the marked one is
    refused;
  - a stricter MeshCore oracle: starting on a mountable volume that holds another app's files is a finding (the lab
    build's behaviour there is [?]; Stage 0's oracle let MeshCore refuse silently).
- **D's MeshCore build:** `build('D-fixed')` sets MeshCore's mount label to the shared `spiffs` for the duration (the
  lab fork's data label is the build define `DATA_PARTITION`; see `research/meshcore-builds/README.md`) and restores it.
  No such build exists.

**Results** (`results/alt-layouts.txt`; deep NOR faults, PO/SW, auto/owner, ±SD-REVERT):

| Question | Result [model] |
|---|---|
| R-data migration, copy-first, one cut | 588 schedules: only the table write's brick window (56, all in `writing-table`); the identity is in a listed partition at every cut; no SD write |
| R-data migration, table written first | 84 schedules leave the identity in no table (and 84 Bit Pirate's data); Stage 0's stock delete: 720 of 1,492 |
| R-data rotation (MeshCore through the slot) | `mcdata` erased 0 times and captured 0 times per switch; no identity finding in any single-cut or seeded run, with or without SD-REVERT; guests lose data under SD-REVERT without the barrier, as in C/S2 |
| D rotation | the identity is captured and its flash copy erased on every departure from MeshCore; under SD-REVERT without the barrier it is lost in 676 of 2,320 single-cut schedules (MeshCore → Bit Pirate); with the barrier, no finding |
| D keeping MeshCore's strict `mcdata` label | one relabel table write per switch to or from MeshCore; 14 of its 15 cut points leave no valid table |
| Silent rollback | without the barrier, an SD revert of an app's newest capture makes a later restore use an older verified generation with no signal: D 324 of 1,480 single-cut schedules; **also Stage 0's unchanged C/S2 contract** with the milestone extended by one more Bit Pirate restore, 210 of 1,732. The barrier closes it; the mark turns every such finding into a detected loss, in exhaustive and seeded runs |
| Seeded runs (1,000, seed 7, ≤ 4 cuts) | with the barrier: no finding in either layout, with or without SD-REVERT (982–991 of 1,000 converged, the rest stopped safely) |
| Without a card | C/S2's resident launches; R-data and D refuse MeshCore's return (its package); in D a rotted identity generation leaves no on-device route |

**Reproduce** (repository root, CPython 3.12):

```sh
python3 -I -B -m unittest discover -s research/guest-environments/tests -p 'test_alt_layouts.py' -v
python3 -I -B research/guest-environments/lifecycle/alt_searches.py > research/guest-environments/lifecycle/results/alt-layouts.txt
python3 -I -B research/guest-environments/lifecycle/alt_mutation_checks.py . "$(command -v python3)" > research/guest-environments/lifecycle/results/alt-mutation-checks.txt
```

The tests (25, a few seconds; picked up by CI's existing `discover` step) are named so that Stage 0's
`mutation_checks.py`, which runs `test_lifecycle_*.py`, and its results are unaffected. `alt_searches.py` (a few
minutes) is deterministic (seed 7 for the random section) and records both model hashes at the top of its output; a
re-run reproduced `results/alt-layouts.txt` byte for byte, and Stage 0's `results/searches.txt` still reproduces byte for
byte. Provenance otherwise as above (CPython 3.12.15, 2026-12-11).

**After #90 (2026-12-12).** The merge of `main` brought #90's corrected `enable_image` into `launcher_flows.py`: it
reports success only when the whole image verifies (`enabled_ok`), and returns `False` after disabling a slot it cannot
verify. This research's recovery already treats `False` as `recovery:enable-needs-sd` (the abort path), and
`slot_switch` is unchanged, so no code or text here assumed the old behaviour. Re-running the commands above
reproduced `results/alt-layouts.txt` with every count and finding identical; only its two provenance lines changed
(`launcher_flows.py` SHA-256 now `31e87026…3fb33f`, and the interpreter, CPython 3.15.2: 3.12 was not installed for this
re-run). `alt_mutation_checks.py` again gave 15 of 16 killed, the same survivor (re-run under CPython 3.15.2; its file
is left as generated on 3.12.15). The full research suite (231 tests) passes. [model]

**Mutation checks** (`results/alt-mutation-checks.txt`): **15 of 16 mutants killed.**

- **A2 (skip verifying the copies before the table write): equivalent under the modelled faults.** A copy either
  completes or a cut ends the session, and the resume copies again; a silent program failure isn't modelled. The check
  stays.
- Earlier runs left three guards untested, each now covered: A3 (old images left enabled during the copy, so safety
  rested on the resume always copying again), A4 (the new slot's first sector not erased; the model's synthetic image
  never reached that region) and B8 (an interrupted keep demanding a generation, a liveness gap).

**Limits, in addition to Stage 0's:** the slot switch, migration and mark are model designs, not Launcher code; D's
MeshCore build is hypothetical; not modelled: the migration to D, flush and write-behind, NVS swapping, encryption,
the host pack path, Launcher's stock registry after a migration, and the recovery tooling on R-data or D images. The
capacities are arithmetic on Stage 0's equal assumptions [I].
