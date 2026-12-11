# M5Launcher rehearsal, attempt 2: completed (Stages 3–7; Stages 1–2 in attempt 1)

> **Date:** 2026-12-02. **Tracking:** [#5](https://github.com/skwid138/cardputer-lab/issues/5) (migration), [#9](https://github.com/skwid138/cardputer-lab/issues/9) (multi-firmware storage).
> **Evidence:** every checkpoint is a full read-only flash read, verified against the device (`verify-flash` digest matched; same device MAC; secure boot and flash encryption disabled), kept privately outside this repository with checksums and notes. Identity prefixes, the MAC, contact data and private paths are deliberately omitted here.
> **Predecessor:** [attempt 1](m5launcher-rehearsal-attempt-1.md), which failed at Stage 3/4.

Labels: **[V]** verified against the cited source · **[HW✓]** observed on the device or in a device read · **[HW]** needs physical validation · **[I]** inference · **[?]** unresolved.

## Outcome

**The disposable migration and recovery rehearsal is complete:** Stages 1–2 ran in [attempt 1](m5launcher-rehearsal-attempt-1.md) (2026-12-01), and attempt 2 continued from that device state through Stages 3–7. So the fresh Stage 2 → 4 sequence that the real migration repeats (Stage 8d) was not run as one sequence. Once, on one Cardputer ADV, with the Cap removed until the final radio checks:

- [HW✓] the resident layout was built under stock Launcher 3.0.0;
- [HW✓] a guest with its own data partition was installed, used, deleted, reinstalled and switched, while MeshCore's identity stayed byte-identical;
- [HW✓] the disposable identity was transplanted into a volume packed by Espressif's `spiffsgen.py`, and MeshCore accepted it;
- [HW✓] the full-image rollback restored the pre-migration read **byte for byte**;
- [HW✓] the real identity then worked over Bluetooth and on the mesh with the peer node.

The real migration (guide Stage 8) has **not** been run. The real identity has only ever been *restored*, never transplanted.

*Update 2026-12-10: Stage 8 has since run with the real identity, and the owner accepted it; see the [Stage 8 record](m5launcher-stage-8-record.md). This record is kept as written.*

**This establishes compatibility, not protection.** Separate data partitions let the tested firmware versions coexist in the tested layout. Nothing here isolates or sandboxes firmware: any app can still read, erase or format any partition, and an untested or incompatible guest can still destroy MeshCore's data.

## Tested versions

| Component | Version | Role |
|---|---|---|
| Hardware | Cardputer ADV (ESP32-S3, 8 MiB flash) | — |
| [M5Launcher](https://github.com/bmorcelli/Launcher) | 3.0.0 (`4b06de6`), release binary pinned in the guide | `app0` |
| [zbruceli MeshCore](https://github.com/zbruceli/meshcore_cardputer) | v0.5.0 (`a06ed3a`), release binary pinned in the guide | resident: `meshco` (`ota_0`) + `mcdata` (data/spiffs, 0x70000 at 0x2E0000) |
| [ESP32 Bit Pirate](https://github.com/geo-tp/ESP32-Bit-Pirate) | v1.8 (`bit_pirate_18_cardputer-adv.bin`), pinned in the guide | guest: `bitpir` (`ota_1`) + `spiffs` (data/spiffs, 0x70000 at 0x730000), LittleFS |
| `spiffsgen.py` | ESP-IDF `38eeba2` (v4.4.7), pinned SHA-256 | host-side packing |
| esptool | 5.7.0 | all reads and writes, `--after no-reset` |

## Method

- **Owner-operated device steps:** the owner performed every on-device action and ran every flash write.
- **Agent checkpoints, read-only:** after each step, the agent took a checkpoint:
  1. `macrec` (MAC record compared with the backup's);
  2. `security_ok`;
  3. a full `read-flash`, then `verify-flash` of that read;
  4. `cardlab table show`;
  5. `cardlab image verify` with the resident and guest roles, `&&`-chained so any failure stops before `CHECKPOINT-OK`.
- **Every difference was accounted for:** each read was compared with the previous one sector by sector, and every changed region was attributed. Where data had to be inspected, the output fields were allow-listed before running: region names and counts; known file names, sizes and booleans; NVS namespace and key names only for allow-listed namespaces, never values.
- **Writes:** the agent ran every gate read-only first. The owner then ran one zsh-safe chained command that repeats the gate immediately before writing (see the guide's [owner-operated writes](../guides/m5launcher-migration.md#owner-operated-gated-writes)). The agent's own write attempt was refused by its tool permissions; the gated hand-off is now the documented pattern.

## Stages and checkpoints

Attempt 2 continued from attempt 1's device state (guide "Path A"). The second disposable identity created by attempt 1 became the rehearsal identity.

| Step | What happened | Checkpoint |
|---|---|---|
| Stage 1 (2026-12-01) | Launcher 3.0.0 installed over standalone MeshCore behind `rgate` | Safety read = backup; verified write |
| A | Rename `spiffs` → `mcdata`, **Apply Changes**, Enter at "Restart needed" | **B:** `CHECKPOINT-OK` 24/24. Only the table and one NVS page changed; `mcdata` byte-identical to attempt 1's read |
| C | Bit Pirate deleted ("Remove Without Backup") | **D:** 21/21. `--deleted bitpir` passed; `mcdata` kept its offset, size and identity. All 997 changed sectors explained: the table entry, the three `bitpir` registry keys in NVS, `otadata` ("Clearing boot", then a fresh entry for `ota_0`), and the erased app region. `mcdata`, `meshco` and Launcher unchanged |
| E | Bit Pirate reinstalled from SD; first screen only | **F:** 24/24, including five guest checks. The guest `spiffs` was created at 0x730000 and reads `unformatted` (stale SPIFFS block headers from the pre-migration layout; Launcher doesn't erase a new data partition). The app slot equals the pinned artifact's app image byte for byte |
| G | A disposable Bit Pirate profile saved (formats LittleFS) | **Saved-guest:** failed only `guest_filesystem`, a `cardlab` false negative (below), fixed by [#37](https://github.com/skwid138/cardputer-lab/issues/37)/[#38](https://github.com/skwid138/cardputer-lab/pull/38). Offline re-check of the same read: 25/25. The guest digest recorded |
| G | Three MeshCore → Bit Pirate → MeshCore switches via Launcher | **Stage 5:** 26/26, including `guest_unchanged`. Only `otadata` (seven launches) and NVS bookkeeping changed |
| G | Bit Pirate loaded the saved profile [HW✓] | **Stage 6 rollback read:** 25/25; the guest digest still equal. NVS, `otadata` and the core-dump partition changed (below) |
| Stage 6 | `mcdata` extracted, repacked with `spiffsgen.py` (owner), verified, then written back behind `pgate` (owner) | **Post-write:** `mcdata` equals the packed volume byte for byte; **0 sectors changed outside `mcdata`**; 26/26 |
| Stage 6 | MeshCore booted from the packed volume: same ID, no onboarding [HW✓] | **Final Stage 6 read:** 26/26. `mcdata` unchanged by the boot (MeshCore wrote nothing to it); only NVS (`last_app`, Launcher's BLE owner tag, PHY calibration) and `otadata` changed |
| Stage 7 | P0 re-verified; safety read equal to the final Stage 6 read; `rgate`; full-image write (owner) | **Post-restore:** `verify-flash 0x0` against P0 matched, and a fresh read is **byte-identical to P0**; `compare` reports `identical` |
| Stage 7 | Standalone MeshCore booted: real ID, original contacts, channels and settings, no onboarding. Bluetooth sync and the peer-node checklist passed with the Cap fitted [HW✓] | **Final restored-state read:** 13/13; `compare` against P0 passes |

### The final restored state

Compared with P0, after the owner's boot, Bluetooth and radio tests:
- **Byte-identical:** bootloader, partition table, NVS, `otadata`, both app partitions, the core-dump partition (erased), and the identity file.
- **Changed, all in the SPIFFS data partition, all application data:**
  - one contact auto-added from a received advert [V `BaseChatMesh::onAdvertRecv` @ MeshCore `81dbae5`], with its advert blob (`/bl/<key prefix>`, [V `examples/companion_radio/DataStore.cpp` @ `81dbae5`]); existing contacts unchanged;
  - stored message history grew (the test messages);
  - ordinary SPIFFS copy-on-write page changes: no garbage collection, no filesystem problems.
- Channels and preferences unchanged. The Bluetooth reconnection wrote nothing to NVS.

## Findings

### Separate data partitions work for these versions [HW✓]

- The guest's install created a new `spiffs` instead of adopting MeshCore's, because MeshCore's partition was renamed **and the rename was applied** (attempt 1's root cause, fixed).
- Across install, first boot, save, three switches, profile load, delete and reinstall, MeshCore's `mcdata` changed only when the rehearsal deliberately wrote it (Stage 6).
- With no Bluetooth bonds stored, each Launcher launch rewrote only `otadata`, `launcher/last_app` and the `l_bonds/owner` tag in NVS [HW✓, matching V Launcher 3.0.0 `4b06de6` `app_registry.cpp:376-405`]. **With bonds present it does more** [V `ble_bonds.cpp:100-180`]: it stashes the live `nimble_bond` records under the previous owner in `l_bonds`, erases `nimble_bond`, and restores the new app's stash. No phone was paired under Launcher in the rehearsal, so that path is untested [HW].

### Guest classifier regression and correction ([#37](https://github.com/skwid138/cardputer-lab/issues/37), [#38](https://github.com/skwid138/cardputer-lab/pull/38))

- **Symptom:** the saved-guest checkpoint reported the freshly saved LittleFS guest as `unformatted`.
- **Cause:** `cardlab` tried SPIFFS first. The guest region still carried SPIFFS block headers from the pre-migration layout, so the SPIFFS parse "succeeded" (invalid magic) and LittleFS was never tried.
- **Fix:** check both signatures; report `ambiguous` when both are present. Recognition only: not integrity, not mountability. Regression fixtures, a 13-case matrix and a mutation check (11/11 killed) are in #38. The same read then passed offline, unchanged.

### The transplant path works [HW✓]

- Extract → `spiffsgen.py` pack → `cardlab spiffs verify` → `pgate` → single-partition write.
- `pgate` proved the device, security state, rollback read, table, target (first and lowest SPIFFS, exact size) and the volume's file set before the write.
- After the write, every byte outside `mcdata` was unchanged, and MeshCore booted with the same identity and no onboarding.
- **Limit:** MeshCore didn't write to the packed volume during that boot, so SPIFFS writes, garbage collection and fill behaviour on a packed 0x70000 volume are not hardware-validated.

### The full-image rollback is exact [HW✓]

- R1 (runbook) restored P0 behind `rgate`, with an extra gate: the safety read had to equal the last verified checkpoint byte for byte.
- After the write, esptool's own verification, a fresh read plus `cmp`, and `cardlab image compare` all showed the device identical to P0.
- The real identity, contacts, channels and settings returned; the phone's Bluetooth bond worked without re-pairing; DMs and channel messages with the peer node passed both ways.

### `cardlab image compare` on Launcher layouts ([#39](https://github.com/skwid138/cardputer-lab/issues/39))

- `compare` ends `FAILED` on two reads of a Launcher layout with a LittleFS guest, even when they differ only where expected: it verifies each image without resident/guest roles, so the guest fails the SPIFFS checks. The pre-write image failed identically.
- Its region-by-region report was right every time. The rehearsal relied on `image verify` with roles plus a byte comparison instead.
- `compare` also fails on any boot-slot change, which every Launcher launch causes. Whether Launcher context should report rather than fail that is an open policy question in #39.
- **The same cause affects `rgate`:** it checks its backup image with a plain `cardlab image verify`, which fails on these Launcher-layout reads. So a Launcher-layout read can't yet serve as an `rgate` rollback image; the full-image rollback stays the standalone pre-migration read (`P0`, or `P1` in the real migration).
  - *Update 2026-12-10:* `compare` and the recovery session have since gained the Launcher roles (#39, #47). Stage 8 still kept the standalone `P1` bound as its rollback image; a recovery point for the migrated layout is [#76](https://github.com/skwid138/cardputer-lab/issues/76).

## Unresolved, recorded

- **Bit Pirate crash [HW, cause ?].** During the run in which the owner loaded the saved profile, an ESP-IDF core dump was written whose info note names Bit Pirate v1.8's app ELF. The profile still loaded. The dump was preserved privately and **not decoded** (that needs ESP-IDF's core-dump tool and the v1.8 ELF). It touched only the core-dump partition, NVS bookkeeping and `otadata`. The Stage 7 restore erased it from the device.
- **Bluetooth without the Cap [HW✓, cause not established].** On standalone MeshCore after the restore, with the Cap removed, the phone's Bluetooth appeared to connect but synchronisation failed. After powering off and fitting the Cap with its antenna, it connected and synchronised normally, with no re-pairing.
  - **Likely explanation [I], unconfirmed on hardware:** zbruceli v0.5.0 starts the Bluetooth interface whether or not the radio initialised (`src/main.cpp:281` @ `a06ed3a`), but runs the mesh, interface and companion-client loops only when `radio_ok && prefs.onboarded` (`:294-298`). So a phone can connect, while no companion frames are processed without the radio.
  - Do Bluetooth checks with the Cap fitted.

## What is and isn't validated

| Claim | State |
|---|---|
| Launcher 3.0.0 install over standalone MeshCore (attempt 1); resident `mcdata` layout via Apply Changes (attempt 2) | Hardware-validated (once, this device; not as one fresh Stage 2 → 4 sequence) |
| Bit Pirate v1.8 as a guest: install, storage persistence across switches, profile load | Hardware-validated (once); crash unexplained; radio and peripherals not validated |
| Delete and reinstall of a guest without touching `mcdata` | Hardware-validated (once) |
| `spiffsgen.py`-packed `mcdata` accepted by MeshCore | Hardware-validated for boot and identity load; **writes to it not exercised** |
| Full-image rollback (runbook R1) | Hardware-validated (once, this device): byte-identical, real identity working on the mesh |
| MeshCore radio and Bluetooth **as a Launcher resident** | **Not validated** (Cap removed for every Launcher-era stage) |
| Real-identity transplant (Stage 8) | **Not run** |
| Power loss during Launcher table writes or partition writes | Modelled only (#9), not tested on hardware |
| Any other guest, or other versions of these | Not validated; see the [compatibility catalog](../ecosystem/firmware-compatibility.md) |
