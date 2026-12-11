# M5Launcher migration, Stage 8: the real migration (2026-12-10)

> **Date:** 2026-12-10; accepted by the owner the same day. **Tracking:** [#5](https://github.com/skwid138/cardputer-lab/issues/5) (migration), [#9](https://github.com/skwid138/cardputer-lab/issues/9) (multi-firmware storage and lifecycle).
> **Procedure:** the [migration guide](../guides/m5launcher-migration.md#real-migration)'s Stage 8 (8a–8j) as merged in [#72](https://github.com/skwid138/cardputer-lab/pull/72) (`main` `8d2dc7b`).
> **Evidence:** every checkpoint is a full read-only flash read, verified against the device (`verify-flash` digest matched), kept privately outside this repository with checksums and notes. The reads whose chain checks them (all but 8e's `R2` and 8f's post-write read `V`) also confirmed the same device MAC and secure boot and flash encryption disabled, and every gate checked both before its write. Identity prefixes, the MAC, digests of private images, private folder and script names, contact data, positions and message contents are deliberately omitted here.
> **Predecessors:** [rehearsal attempt 2](m5launcher-rehearsal-attempt-2.md) (2026-12-02) and the disposable hardware session [#51](https://github.com/skwid138/cardputer-lab/issues/51) (S1–S7, accepted 2026-12-08).

Labels: **[V]** verified against the cited source · **[HW✓]** observed on the device or in a device read · **[HW]** needs physical validation · **[I]** inference · **[?]** unresolved.

## Outcome

**The real MeshCore identity moved from standalone MeshCore into the Launcher layout, and the owner accepted the migration on 2026-12-10.** Once, on one Cardputer ADV, on success paths only:

- [HW✓] stock Launcher 3.0.0 was written over the standalone image, and only its own range changed;
- [HW✓] the layout was rebuilt on the device: stock MeshCore installed, its data partition renamed `mcdata`, and Bit Pirate v1.8 installed with its own `spiffs`;
- [HW✓] the reclaimed flash was erased once. It had held only stale SPIFFS block headers;
- [HW✓] the lab's MeshCore build `0.5.0-lab.1+8f9fc03b`, the exact binary that passed S3, was written into `meshco`;
- [HW✓] the real identity was transplanted from `P1` into `mcdata`, and its file stayed byte-identical to `P1`'s at every checkpoint from then on;
- [HW✓] the deployed build booted the real identity with its data intact. Bit Pirate saved a profile, kept it across three switches and reloaded it. MeshCore exchanged direct and private-channel messages with the peer node both ways over LoRa, and the MeshCore companion app re-paired over Bluetooth;
- [HW✓] the final read, `R4`, accounts for every change since the previous checkpoint.

**This establishes compatibility, not protection.** Separate data partitions let these versions coexist in this layout. Nothing isolates firmware, and Launcher's own data actions can still misattribute or overwrite a partition's data ([#77](https://github.com/skwid138/cardputer-lab/issues/77)).

## Scope

- **Stock Launcher 3.0.0,** the upstream release binary.
- **The combined lab build `0.5.0-lab.1+8f9fc03b`:** zbruceli MeshCore v0.5.0 (`a06ed3a`) with the owner's fork PRs #1 (`fix/no-silent-format`) and #2 (`feat/data-partition-by-label`) combined, built with `DATA_PARTITION="mcdata"` in strict mode ([build recipes](../../research/meshcore-builds/README.md)). It is never evidence for either fork branch alone ([#29](https://github.com/skwid138/cardputer-lab/issues/29)), nor for the stock release as the resident (8d ran the stock release only until 8e3 replaced it).
- **Bit Pirate v1.8,** the pinned release.
- **The co-install decision** this validates is [ADR-0003](../adr/0003-launcher-resident-meshcore-co-install.md), scoped the same way.
- **One device, one run, success paths only.** No step failed and nothing was retried. Every failure path in the guide's blocks is stub-tested only (`tools/recovery/tests/guide-stage8.bats`).

## Tested versions

| Component | Version | Role |
|---|---|---|
| Hardware | Cardputer ADV (ESP32-S3, 8 MiB flash); Cap LoRa-1262 with a 915 MHz antenna for 8i only | — |
| [M5Launcher](https://github.com/bmorcelli/Launcher) | 3.0.0 (`4b06de6`), release binary pinned in the guide | `app0` |
| [zbruceli MeshCore](https://github.com/zbruceli/meshcore_cardputer), stock | v0.5.0 (`a06ed3a`), release binary pinned in the guide | installed from SD in 8d to create the layout |
| zbruceli MeshCore, lab build | `0.5.0-lab.1+8f9fc03b` (recipe `combined-opt`, tree `e34760b`, MeshCore library `81dbae5`); `firmware.bin` `e9763c66bdcf958db8ffe1a91d7275cff729db43d4ab09cd2547bcfc6376879c` | the resident, from 8e3: `meshco` + `mcdata` |
| [ESP32 Bit Pirate](https://github.com/geo-tp/ESP32-Bit-Pirate) | v1.8 (`bit_pirate_18_cardputer-adv.bin`), pinned in the guide | the guest: `bitpir` + `spiffs` |
| `spiffsgen.py` | ESP-IDF `38eeba2` (v4.4.7), pinned SHA-256 | host-side packing (8b) |
| esptool | 5.7.0 | every read and write, `--after no-reset` |
| Peer node | Heltec T114 (nRF52840), MeshCore `v1.18.0-81dbae5` (owner-reported) | the other end of 8i |
| Phone | iOS MeshCore app `1.52.0` (owner-reported) | the companion app in 8i |

## The resulting layout

| Partition | Type | Offset | Size | Holds |
|---|---|---|---|---|
| `nvs` | data | 0x9000 | 0x5000 | Launcher's registry and settings, Bluetooth bonds, PHY calibration |
| `otadata` | data | 0xE000 | 0x2000 | the boot selection |
| `app0` | app | 0x10000 | 0x150000 | Launcher 3.0.0 |
| `coredump` | data | 0x160000 | 0x10000 | older bytes; no new dump during Stage 8 |
| `meshco` | app, `ota_0` | 0x170000 | 0x170000 | the resident MeshCore build |
| `mcdata` | data, SPIFFS | 0x2E0000 | 0x70000 | MeshCore's node data: identity, contacts, channels, messages, preferences |
| `bitpir` | app, `ota_1` | 0x350000 | 0x3E0000 | Bit Pirate v1.8 |
| `spiffs` | data, LittleFS | 0x730000 | 0x70000 | the guest's data |

0x7A0000–0x7FFFFF is unallocated, erased in 8e2 and still erased in `R4`.

## Method

- **Owner-performed:** every write, erase and binding, each as a private script identified by its digest, holding the guide's block verbatim with literal paths and values, plus literal pre-checks; every on-device step (installs, the rename, boots, saves, switches, the mesh test); and every physical step (power, the Cap, download mode).
- **Agent, read-only on the device:** the `P1` read, every checkpoint read and each gate's gate-only twin before its write, plus independent byte comparisons. On the host, the agent recorded 8a's acceptance and 8j's review in the private evidence folders. It wrote nothing to the device or the SD card.
- **Sequence for every write:** the agent's gate-only run, the owner's approval (exceptions below), the owner's run of the same chain (the gate again, then the write), then the agent's read-only verification before anything booted.
- **How it was checked:**
  - **After each write or erase** (8c, 8e2, 8e3, 8f): the guide's byte-range check against the previous read: only the planned range changed. After 8e2, 8e3 and 8f, `cardlab image verify` with the resident and guest roles, and `compare-unallocated`, also ran.
  - **Across the layout rebuild** (8d, 8e): `cardlab image verify` at checkpoint `A` and at `R2`, and a byte comparison of the `coredump` range against 8c's post-write read.
  - **From the first real boot on** (8g–8j): `cardlab image compare` with the roles and `--expect-boot-b`, each step's allow-list of the regions that may differ, and `compare-unallocated`.
  - **Agent's independent checks:** changed-sector counts and ranges between consecutive reads and, at the checkpoints that checked them, the device MAC (compared, never printed) and the security state.

## Approval record

- **Explicit prior approval, each separately:** the `P1` binding (8a), Launcher's write (8c), 8d step 1 (the stock MeshCore install), the erase (8e2) and the identity transplant (8f).
- **Grouped approvals, one per step:** 8h (the profile save, the switches and the reload) and 8i (the mesh test).
- **Without separate approval wording:**
  - 8d step 2 (the rename with Apply Changes) and step 3 (Bit Pirate's install) were carried out as presented;
  - 8e3 (the build's deployment) was run by the owner from the presented script, after re-checking its digest.

  The owner accepted these as recorded on 2026-12-10 (8e3 before 8f; 8d's steps with the formal acceptance). That is a retrospective acceptance of the results, not supplied approval wording. Nothing was repeated.
- **Deviations, accepted as recorded:**
  - **8g:** the owner also looked at the channel screen; the guide's step names only the inbox and Settings → Firmware. `R3` showed `mcdata` byte-identical, so nothing was saved.
  - **8h:** apps were mostly launched with Launcher's digit keys instead of the tile's Launch; the reload used the tile. The two start an app through the same function [V Launcher 3.0.0 `main.cpp:431-441`, `app_registry.cpp:376-400`, `591`], and the reads showed no persistent difference attributable to the launch method [I].
- **Limitation:** 8d step 1's screen question was never answered: whether any restore prompt or layout menu appeared before onboarding. The owner reported that everything went as expected, with no screen-by-screen detail. Checkpoint `A` and `R2` are the device evidence for that step.
- No unplanned install, table edit, retry, erase, repair or rollback happened.

## Steps and checkpoints

| Step | What happened | Checks |
|---|---|---|
| 8a | A fresh full read, `P1`, in download mode. It is byte-identical to S7's final read, so nothing was written in between; that the device didn't boot in between is [I]. Verified against that read, accounted for, accepted, then bound as the migration's rollback image (phase `migration`, standalone), replacing S0's binding | 15/15 `image verify` checks with the real prefix; `P1-VERIFIED` in one attempt (`P1` byte-identical to S7's final read over all 8 MiB); one accounting line, explained; `P1-ACCEPTED`; `RBIND-OK` |
| 8b | The real data volume extracted from `P1` and repacked into 0x70000 with `spiffsgen.py` (owner) | `matches_source: true`; `spiffs verify`: every file equal, identity present, key pair consistent and equal to `P1`'s; `PACK-OK`; the agent's independent `spiffs verify` passed too |
| 8c | Launcher 3.0.0 (1,431,680 bytes) written at 0x0 behind `rgate` | Safety read equal to `P1`; `GATE-OK`; esptool erased 0x0–0x15DFFF and verified the write; `ONLY-LAUNCHER-CHANGED`. Agent: the copy byte for byte at 0x0, the rest of its last sector `0xFF`, every byte from 0x15E000 equal to `P1` |
| 8d step 1 | Stock MeshCore v0.5.0 installed from SD, booted once to onboarding, not completed | Covered by `A` |
| 8d step 2 | `spiffs` renamed `mcdata`, Apply Changes, restart to onboarding | **Checkpoint `A`:** `CHECKPOINT-OK` (19 checks, including `launcher_registry_established` and `resident_not_linked_to_an_app`), then `TEMPORARY-IDENTITY-NOT-P1` |
| 8d step 3 | Bit Pirate v1.8 installed from SD, booted to its first screen | Covered by `R2` |
| 8e | Read `R2` | 25 checks, including the guest's placement and the temporary identity unchanged since `A`; guest `unformatted`; `NO-NEW-COREDUMP` (against 8c's post-write read); `CHECKPOINT-OK` |
| 8e2 | `egate`, then the erase of 0x730000–0x7FFFFF (0xD0000 bytes, 208 sectors) | The plan's 33 checks passed. Post-erase: `OUTSIDE-RANGE-EQUALS-R2`, `ECHECK-OK`, `compare-unallocated` 7/7, `POSTERASE-OK`. Agent: 192 sectors changed, all in the range |
| 8e3 | The lab build (1,417,376 bytes) written into `meshco` at 0x170000 behind `fgate` | `DEPLOYMENT-CANDIDATE-OK`; the slot plan's 16 checks; `FGATE-OK`; post-deploy `FCHECK-OK`, `DEPLOY-OK`. Agent: 347 sectors changed, exactly 0x170000–0x2CAFFF |
| 8f | The repacked volume (458,752 bytes) written into `mcdata` at 0x2E0000 behind `pgate` | `PGATE-OK` (source bound to the recovery session; the volume verified against `P1`); post-write `POSTWRITE-OK` with `identity_matches_source`. Agent: 112 sectors changed, exactly 0x2E0000–0x34FFFF |
| 8g | First boot with the real identity (Cap removed, phone Bluetooth off): the real My ID, the saved channels, no onboarding, Settings → Firmware `0.5.0-lab.1+8f9fc03b` [HW✓] | `R3` against `V`: `identity_identical`, `b_boots_expected_app` (`meshco`), `DIFF` only `nvs` and `otadata`, `mcdata` byte-identical; `COMPARE-OK`, `NO-NEW-COREDUMP`, `CHECKPOINT-OK` |
| 8h | A disposable Bit Pirate profile saved (`S`); three MeshCore ↔ Bit Pirate cycles (`T`); the profile reloaded (`U`) [HW✓] | `S` against `R3`: guest LittleFS; `DIFF` only `nvs`, `otadata` and the guest's `spiffs`. `T` and `U`: `guest_unchanged`; `DIFF` only `nvs` and `otadata`. `mcdata` and `coredump` byte-identical from `S` to `U` |
| 8i | The mesh test, with the Cap and antenna fitted (below) | Owner-observed; `R4` below |
| 8j | Final read `R4`, compared with `U`, its accounting reviewed and recorded | `identity_matches_source`, `guest_unchanged`, `COMPARE-OK`, `UNALLOCATED-OK`, `NO-NEW-COREDUMP`; the review recorded (below) |

## 8i: on the mesh

- **Setup:** the Cap with a 915 MHz antenna, attached while unpowered; the frequency confirmed inside 902–928 MHz (the US preset) and unchanged; the real My ID throughout.
- **Bluetooth [HW✓]:** the phone first hung on its old bond. The owner removed the bond in iOS's Bluetooth settings and paired again with the PIN; the Cardputer showed the connection, and the app loaded its data only after an app restart and a refresh of its device list. *(Later, after `R4`, the owner added that many disconnects and reconnects had since worked at once: a clarification, not part of 8i's evidence.)*
- **Round 1 [HW✓]:** a direct message each way, both shown as delivered. The advert reached the peer node, which added no new or duplicate contact.
- **Round 2 [HW✓]:** the private channel at its usual index and name, and one message each way on it.
- **Passed:** radio delivery and Bluetooth function.
- **Not established:** complete two-way history synchronisation between the device and the companion app ([#78](https://github.com/skwid138/cardputer-lab/issues/78)). The device's message log gained the incoming direct message and both channel messages, but not round 1's outgoing direct message: that one was sent from the app, and the companion engine's app-send path never writes the on-device log [V source, MeshCore library `81dbae5`].

## 8j: the final read and its accounting

The comparison of `R4` with `U` generated six accounting lines. Each is explained in the recorded review (sanitized here: key names and booleans only):

| Line | Explanation |
|---|---|
| `DIFF partition:nvs` | 8i's Bluetooth re-pairing rewrote the bond configuration (`bt_config.conf/bt_cfg_key0`), and the launches changed Launcher's bookkeeping (`launcher/last_app`, `l_bonds/owner`) and the PHY calibration (`phy/cal_data`, `phy/cal_version`). No NVS key was added or removed |
| `DIFF partition:otadata` | The boot selection moved from Bit Pirate (launched last in 8h) to MeshCore (launched in 8i); `compare` reports `b_boots_expected_app` for `meshco` |
| `DIFF partition:mcdata` | Only `/msgs` and `/prefs.json` changed. The identity, contacts, channels, `/prefs` and every unnamed `/bl/…` file are byte-identical (a supplemental per-file comparison by name and content) |
| `FILE /msgs` | Append-only: `U`'s log is an exact prefix of `R4`'s, followed by three 188-byte records from 8i (the incoming direct message, the incoming and the outgoing channel message) |
| `FILE /prefs.json` | Only the stored node position (`lat`, `lon`) changed. Every other key is unchanged, including `gps.adv_loc=0`: the position isn't shared in adverts. Two source paths can write it: a Cap GNSS fix in the firmware's location mode, or the companion app's set-position command. Which one ran isn't established [?] |
| `FILES` | The same files by name in both reads; none added or removed |

- **The rest of `R4`'s checks:** the identity file byte-identical to `P1`'s, the guest byte-identical since 8h's save (`guest_unchanged`), bootloader, table and apps unchanged, no new `coredump` change and unallocated flash unchanged.
- **A corrected reading:** a first draft of the review read `gps.en=0` in `/prefs.json` as "GPS off". That key is the MeshCore engine's GPS flag, which this build (compiled without `ENV_INCLUDE_GPS`) neither reads nor updates. The firmware's own GPS mode is in `/prefs`, which is unchanged and reads location. Only the corrected review was recorded. After `R4`, the owner's Settings view agreed: GPS on, mode location, location in adverts off.
- **RT.47:** `FILE` names only the files cardlab knows. The supplemental per-file comparison closes that gap for `R4` only; RT.47 stays the procedure's accepted limitation.

## Findings

- **Stock MeshCore v0.5.0 saves an identity before onboarding appears** [HW✓, checkpoint `A`]. Until then this was source reading only.
- **MeshCore writes to the `spiffsgen`-packed `mcdata`** [HW✓]: in 8i it appended to `/msgs` and rewrote `/prefs.json`, and every other file stayed identical. Garbage collection and a full volume weren't exercised.
- **The reclaimed range held only stale filesystem metadata** [HW✓]: 768 bytes of SPIFFS block headers in 192 sectors, no file contents, as in the disposable session's S5.
- **Launcher's registry after the rename** [HW✓, read in `R4`]: both apps' data links name `spiffs`. That keeps a delete from erasing `mcdata`, and creates the hazard of MeshCore's tile backup and restore actions (guide, [#77](https://github.com/skwid138/cardputer-lab/issues/77)).
- **Bluetooth bonds after Launcher's install** [HW✓]: the phone's old bond had to be removed before re-pairing, as in the disposable session's S1. MeshCore's bond lives in the Bluedroid stack's `bt_config` NVS entry, while Launcher's per-app bond stash moves only NimBLE records [V Launcher 3.0.0 `ble_bonds.cpp`; I for which stack this MeshCore build uses].
- **Launcher's digit shortcuts start an app exactly as the tile's Launch does** [V source; used in 8h].

## Limitations

- **One device, one run, success paths only.** Failure paths are stub-tested only. Power loss during any step is modelled only (#9).
- **No restore since the migration.** `P1` stays the bound full-image rollback image, and restoring it undoes the migration. The guide's emergency-rollback block as written has never run on hardware. A recovery point for the migrated layout is [#76](https://github.com/skwid138/cardputer-lab/issues/76).
- **No discriminating application rollback** has been shown on hardware (S6's application slots were identical).
- **The erase covers metadata only.** It removed stale block headers, not residual file contents (S5, 8e2), and it is not isolation.
- **Compatibility is not isolation.** Separate data partitions let these versions coexist; any app can still read, erase or format any partition (#9, #77).
- **What the migration doesn't establish:** arbitrary firmware compatibility, complete companion-history synchronisation, transactional guest replacement, security isolation, or the safety of stock Launcher's backup and restore.
- **The accounting limits:** RT.47 (above). RT.50: 8a's newest-attempt rule is backed by a procedural stop rule, not a check, for a run that makes no newer attempt; here 8a made one attempt and found no difference to account for. RT.51: 8j's chain ran once, on its success path. The review check proves that every line has an explanation, not that the explanation is right; the owner's review is the acceptance.
- **The approval exceptions and 8d step 1's unanswered screen question** (above).
- **Not exercised:** garbage collection or a full `mcdata`; Bit Pirate's radio and peripherals; Bluetooth without the Cap (by source the companion engine isn't serviced without the radio; [#80](https://github.com/skwid138/cardputer-lab/issues/80)).
- **The app-reported version can't tell lab builds apart.** Every build reports `cardputer-v0.5.0` to the app; only Settings → Firmware shows the lab version.
- **Owner observations** (screens, Bluetooth, messages) are reported, not instrumented.

## Observed after the migration

The owner's observations after `R4`. None blocked acceptance, and none is attributed to the migration; the lab's MeshCore patches don't touch the code paths involved [V source]:

- [#78](https://github.com/skwid138/cardputer-lab/issues/78): message history between the Cardputer and the companion app. Older messages are missing from the app's view of the Cardputer, and messages sent from the app don't appear in the Cardputer's own history.
- [#79](https://github.com/skwid138/cardputer-lab/issues/79): a typographic apostrophe is shown as `?` on the Cardputer's display. It is stored intact; the display path replaces non-ASCII characters.
- [#80](https://github.com/skwid138/cardputer-lab/issues/80): MeshCore starts about 10 s later without the Cap, and without the radio its companion link answers nothing.
- [#81](https://github.com/skwid138/cardputer-lab/issues/81): the digit shortcut at Launcher's start screen sometimes needs several presses.

## What is and isn't validated

| Claim | State |
|---|---|
| Launcher 3.0.0 written over the real standalone image; only its range changed | Hardware-validated once (8c) |
| The layout rebuilt on the device with the pinned stock MeshCore and Bit Pirate | Hardware-validated once (8d); step 1's screen question unanswered |
| The one-time erase of the reclaimed range | Hardware-validated once (8e2): metadata only, not isolation |
| The S3-validated build deployed into `meshco` with `fgate` and `fcheck` | Hardware-validated once (8e3) |
| The real identity transplanted into a packed `mcdata` with `pgate` | Hardware-validated once (8f); the identity file byte-identical to `P1`'s through `R4` |
| MeshCore writing to the packed `mcdata` | Appends and a preference rewrite only (8i); garbage collection and a full volume not exercised |
| Bit Pirate v1.8's storage beside the real identity | Hardware-validated once: save, three switches, reload (8h). Radio and peripherals not validated |
| LoRa direct and private-channel messages both ways; Bluetooth with the Cap | Hardware-validated once (8i), owner-observed |
| Complete message-history synchronisation with the companion app | Not established ([#78](https://github.com/skwid138/cardputer-lab/issues/78)) |
| MeshCore's tile "Backup Data" and "Restore Last Data" in this layout | Not exercised and not to be tested destructively; by source they act on the guest's `spiffs` ([#77](https://github.com/skwid138/cardputer-lab/issues/77)) |
| A restore of the migrated state | Not run ([#76](https://github.com/skwid138/cardputer-lab/issues/76)) |
| Power loss during any step | Modelled only (#9), not tested on hardware |
| Any failure path of the Stage 8 blocks | Stub-tested only |
