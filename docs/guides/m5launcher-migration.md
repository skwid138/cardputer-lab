# M5Launcher migration: resident MeshCore plus one guest (Cardputer ADV)

> **Status: rehearsal complete; disposable hardware session complete (2026-12-08); real migration (Stage 8) complete on 2026-12-10 and accepted by the owner the same day.** The device now runs Launcher 3.0.0 with the resident MeshCore build and the real identity in `mcdata`, and Bit Pirate v1.8 as the guest ([record](../research/m5launcher-stage-8-record.md)). `P1` is still the bound rollback image, and restoring it undoes the migration.
> - The tooling and gates are tested offline: `tools/cardlab`, plus bats tests for `tools/recovery`.
> - **Rehearsal attempt 1 (2026-12-01)** failed at Stage 3/4: this guide omitted **Apply Changes**, so the rename was never written, Bit Pirate's install shared MeshCore's partition, and the disposable identity was lost ([findings](../research/m5launcher-rehearsal-attempt-1.md)).
> - **The rehearsal passed Stages 1–7 on hardware** with a disposable identity (Stages 1–2 in attempt 1; Stages 3–7 in attempt 2, 2026-12-02, continuing from attempt 1's device state), then restored the pre-migration read byte for byte and verified the real identity on the mesh ([record](../research/m5launcher-rehearsal-attempt-2.md)). The stages below include its corrections.
> - Validated once, on one device, with the pinned versions only. It shows these versions coexist in this layout; it is not isolation or protection against other firmware.
> - **Updated 2026-12-03 for the recovery gates merged that day** (#43, #52, #53, #55, #56): every `rgate` block needs a [recovery session](#recovery-session) and sets `RPHASE` literally; the emergency rollback selects its source and phase explicitly; Stage 8 checkpoints compare the identity file with `P1`; Launcher-layout `compare` calls pass roles and `--expect-boot-b`. These blocks are parse-checked and run against stubbed device commands only; **none of the changed blocks had run on hardware yet** (as of 2026-12-03; see 2026-12-08 below).
> - **Updated 2026-12-04 (owner findings R59.2, R59.4–R59.6, R46.4):**
>   - Stage 8 deploys the exact resident MeshCore build that passed the disposable session's S3, with `fgate`/`fcheck` (new **8e3**), after the stock layout creation and the one-time erase, and before the identity transplant;
>   - the guest's digest must stay unchanged after its last intentional save;
>   - `cardlab image compare-unallocated` checks unallocated flash, including the erased free tail, for every Stage 8 checkpoint pair from 8e2 on;
>   - Stage 0 uses `cardlab fw fetch` and `sd status`/`sd plan` instead of a card-wide `dot_clean`.
>   
>   Parse-checked and run against stubbed device commands only; **not run on hardware.**
> - **Updated 2026-12-08 after the disposable hardware session** ([#51](https://github.com/skwid138/cardputer-lab/issues/51), S1–S7, accepted by the owner 2026-12-08). On disposable identities, through private owner-run scripts derived from these blocks, it ran:
>   - the stock release (S1) and both resident builds (S2, S3), deployed with `fgate`/`fcheck`, as Launcher residents with the radio and Bluetooth;
>   - Launcher written over a standalone image, then verified (S5);
>   - the one-time erase with `egate`/`echeck` (S5). This is partial validation: it erased and verified non-blank filesystem metadata, not residual private file contents, and it is not runtime isolation;
>   - a mixed-layout rollback (S6). Its application slots were identical before and after, so an application rollback wasn't discriminated;
>   - an exact standalone restore, then normal operation and two-way LoRa messaging (S7).
>
>   Stage 8 now adds (findings RT.37–RT.42):
>   - Launcher's post-write verification (8c);
>   - a temporary identity baseline (8d);
>   - an interrupted-erase procedure that keeps the original baseline (8e2);
>   - a first-boot comparison against the transplant (8g);
>   - verification and acceptance of a fresh `P1` against S7's final read (8a);
>   - checks of the `coredump` region for unexpected persistent changes.
>
>   The owner's final review (2026-12-08, findings RT.43–RT.47 and RT.49) then:
>   - separated `P1`'s automated verification (`P1-VERIFIED`) from its accounting review and acceptance (`P1-ACCEPTED`) and from the owner-approved binding; the binding and 8c check the acceptance record, and each consumer of a success record checks its content;
>   - kept the crash wording within what the byte comparison shows;
>   - gave 8d's three on-device steps their own approvals, grouped 8h's and 8i's tests under one approval each, and defined safe stopping on the device;
>   - recorded the known-file limit of the `FILE` accounting as an accepted limitation.
>
>   The owner's final corrections (2026-12-09, findings RT.50 and RT.51):
>   - 8a's verification confirms that its new attempt is `P1`'s newest before it checks anything; a run that can't make a newer attempt (a name collision, a folder that can't be created, a clock behind an existing attempt) stops, and a stop rule, not a check, keeps an earlier attempt from being accepted or used after it;
>   - 8j generates, checks and records its `DIFF`, `FILE` and `FILES` reports in the chain, as 8a does, once per `R4`, and records the agent's review only when every line is explained.
>
>   The changed blocks are parse-checked and run against stubbed device commands (`tools/recovery/tests/guide-stage8.bats`). **Stage 8 then ran them once on the real device (2026-12-10),** through private scripts holding them verbatim with literal paths and values (owner-run writes, agent-run reads and host checks). That covers their success paths only; their failure paths are still stub-tested only.
> - **Updated 2026-12-10 after Stage 8** (text only; no command block changed; [record](../research/m5launcher-stage-8-record.md)):
>   - a warning against MeshCore's tile "Backup Data" and "Restore Last Data", and other Launcher data actions, in the migrated layout, plus two Launcher 3.1.0 cautions ([rules](#rules-while-launcher-is-installed), [#77](https://github.com/skwid138/cardputer-lab/issues/77));
>   - the lab build's strict label mount; Launcher's countdown, digit shortcuts and the owner's timings; the NimBLE-only bond stash;
>   - the Stage 8 stale-bytes observation; 8i's re-pair steps; 8j's expectations for `/msgs`, the stored position and an unchanged file count;
>   - the Acceptance results.
> - **Updated for [#76](https://github.com/skwid138/cardputer-lab/issues/76), the operational recovery point:**
>   - the [emergency rollback](#emergency-rollback-write) names its phase (`rehearsal`, `migration` or `operational`) and its image (`flash.bin` or `flash-current.bin`) literally, checked against exactly one well-formed `SHA256SUMS` entry; its gate-only twin checks the typed selection against the session offline first;
>   - 7c is generalised to the restored source and the restore that ran, with Launcher-layout variants of 7c–7e for a source like `O1`; 7e's review is recorded once, and only for the newest final read of the newest restore and its passed 7c; the emergency block, its twin, 7c and 7e's read each refuse, before the device, a new folder that isn't the newest of its kind (a clock behind);
>   - the [operational recovery point](#operational-recovery-point-o1), O1a–O1e: a fresh read, its comparison with `R4`, its accounting and acceptance, the binding's scratch rehearsal and live run, and a gate-only hardware check.
>
>   **Implemented and stub-tested only** (`tools/recovery/tests/guide-recovery.bats`): none of these blocks has run on hardware. `O1` doesn't exist yet, and `P1` stays bound until O1d-2. Stage 7 (2026-12-02) ran the earlier 7c.
> - Steps marked **WRITE** change the device or the SD card and need explicit owner approval at the time. The owner runs them ([owner-operated gated writes](#owner-operated-gated-writes)). Stage 8's on-device steps and grouped tests (8d, 8h, 8i) need their own approvals too.
> - Plan, rationale and tracking: issue [#5](https://github.com/skwid138/cardputer-lab/issues/5).

**Owner decisions (2026-11-30):**
- **Layout (Option A):** MeshCore keeps its data in a dedicated 448 KiB (0x70000) SPIFFS partition named `mcdata`.
- **First guest:** ESP32 Bit Pirate v1.8.
- **Packing:** the identity is repacked with Espressif's `spiffsgen.py`.
- **Rehearsal first:** a disposable identity, including a real full-image rollback, before the real identity moves.

Labels: **[V]** verified against a cited source · **[I]** inference · **[HW]** needs physical validation · **[HW✓]** observed on the device in the rehearsal or the disposable session · **[V source]** read in the firmware source at the cited commit.

## Why this layout works

- **How firmwares find their data [V]:**
  - **The stock release** (zbruceli MeshCore v0.5.0) mounts the **first SPIFFS-subtype entry in partition-table order**, whatever its label (`SPIFFS.begin()` with no label).
    - ESP-IDF v4.4.7 `esp_spiffs.c:163-166` calls `esp_partition_find_first`.
    - `partition.c` builds its list in table-entry order.
  - Launcher 3.0.0 keeps its table sorted by offset (`partition_table_model.cpp`), so in practice that is also the lowest offset.
    - `pgate` requires **both** first-in-table-order and lowest-offset, so a later re-sort cannot change which partition the stock release mounts.
  - **The lab's resident build** (`0.5.0-lab.1+8f9fc03b`, deployed in 8e3) mounts **only the partition labelled `mcdata`**, wherever it sits in the table. It is built with `-D DATA_PARTITION='"mcdata"' -D DATA_PARTITION_STRICT=1` (fork PR #2; [build recipes](../../research/meshcore-builds/README.md)). With no such partition, two of them or one of another subtype, it shows a storage alert and powers off without mounting or changing anything; it never falls back to another SPIFFS partition [V source, tree `e34760b` `src/data_partition.cpp:4-27`, `src/main.cpp:268-315`, `445-453`].
  - **The table-order rule still applies** to the stock release, which 8d installs to create the layout and 8e3 then replaces, and to any stock MeshCore installed later. So `pgate` and the checkpoint's `--resident` checks keep requiring it.
  - Bit Pirate, Bruce and Meshtastic mount the partition **labelled `spiffs`** (LittleFS). The lab build's mount changes nothing for guests.
  - So a renamed MeshCore partition at the head of the table stays MeshCore's, and guests get their own `spiffs`.
  - Sources: the research notes behind #9; [identity runbook](meshcore-identity-backup.md) sources [3][4].
- **Capacity [V]:** even at its own caps (96 messages, 100 contacts, 8 channels, blobs), MeshCore's worst case uses about 31% of 448 KiB.
- **Flash [V]:** Launcher leaves 0x690000.

  | Component | Size |
  |---|---|
  | MeshCore app | 0x170000 |
  | `mcdata` | 0x70000 |
  | Bit Pirate app | about 0x3F0000 |
  | Bit Pirate `spiffs` | 0x70000 |
  | **Total** | **6.19 of 6.56 MiB** |

  - Bit Pirate's image declares a 0x3E0000 `spiffs` with no payload. Launcher 3.0.0 sizes such a partition at 0x70000.

## Rules while Launcher is installed

- **Partition Manager edits are staged** [V Launcher 3.0.0 `partitioner.cpp`].
  - Rename, Edit Size, Remove and Add change only an in-memory copy.
  - Nothing is written until **Apply Changes → "Write table?" → confirm**. Launcher then shows "Writing table" and "Restart needed", and **reboots when you press Enter** [V `partitioner.cpp:744-756`, `waitForSelectRelease`].
  - The "Write table?" text is drawn just before its Confirm/Cancel menu, so it may be obscured or easily missed (rehearsal attempt 2). It is still the confirmation: choose Confirm only from the menu that follows Apply Changes.
  - Leaving any other way discards the edit.
- **An install adopts any existing partition with the label it declares** (normally `spiffs`): it doesn't erase it, warn, or check which app owns it [V `partition_install_layout.cpp`, `sd_functions.cpp`].
  - **Never install a guest while MeshCore's data is labelled `spiffs`.**
- **Which app runs when** [V Launcher 3.0.0, key-boot `0e6e513`, ESP-IDF v5.5.4 `bootloader_utility.c:408-424`]. [HW] This device runs that bootloader, and LauncherOnKey is unset.
  - A **power-on** starts Launcher. Its start screen counts down, then starts the selected app (the one `otadata` selects) [V Launcher 3.0.0 `main.cpp:161-162`, `370`].
    - **The countdown is 1 s + `bootTimer` × 1 s.** `bootTimer` defaults to 4, so 5 s; it is the Boot Timer setting, stored in NVS (`launcher/bootTimer`). The value on this device hasn't been read [?].
    - **Digit shortcuts:** during the countdown, 1–9 and 0 start the first to tenth installed app in partition-table order (here `1` MeshCore, `2` Bit Pirate). They use the same function as an app tile's Launch [V `main.cpp:431-441`, `app_registry.cpp:347-363`, `376-400`, `591`].
    - **Any other key,** with two or more apps installed (as here), opens a short list of the installed apps and Launcher's menu; with exactly one, Launcher boots it directly [V `app_registry.cpp:303-324`].
    - **Timings, owner's stopwatch** (2026-12-10, after Stage 8; power switch to MeshCore ready; manual, with operator reaction time): with the Cap, about 8.0 s with the countdown and 3.0 s with `1` pressed early; without the Cap, about 17.9 s and 13.4–13.6 s. The difference matches the countdown; the extra 10 s or so without the Cap matches MeshCore's radio probe, which is established from source, not hardware-confirmed ([#80](https://github.com/skwid138/cardputer-lab/issues/80)). The digit shortcut sometimes needed several presses, and one slower run (17.6 s) looked slow at the start screen ([#81](https://github.com/skwid138/cardputer-lab/issues/81)). These are observations, not tests.
  - Every **Launcher restart** is a software restart and starts an app **directly**, not Launcher:
    - after Apply Changes: the app selected before;
    - after an install: the new app;
    - after a delete: the boot selection is cleared, so the first OTA app (`ota_0`).
  - So an app can run on a new layout before a checkpoint is possible. Each step below says which app that is and why that is safe.
  - **Download mode** (hold G0 while connecting USB) runs no app.
- **Checkpoint after every on-device layout change**, before the next layout change and before a guest's first storage use. Take a [checkpoint read](#checkpoint-read-read-only).
  - Partition Manager's screen alone is not proof.
- **Keep MeshCore installed.** Never delete it, and never delete *all* apps.
- **Never choose "Remove … data"** in Launcher. With no apps, or through that option, Launcher drops every data partition not named `spiffs`, including `mcdata`.
- **Install only guests the [firmware catalog](../ecosystem/firmware-compatibility.md#at-a-glance) classes compatible, or compatible with conditions, at the exact asset and SHA-256 it lists, and keep their conditions,** unless the catalog holds a guest out of the daily-use library (as it does for an entry not yet run in a disposable test configuration). Never install an incompatible or unassessed guest beside the real identity; an unlisted firmware, version or asset is unassessed. Those may be explored only in a [disposable test configuration](../ecosystem/firmware-compatibility.md#classes-and-validation-levels), as its own approved hardware operation.
  - **Never a guest that can reach `mcdata`** [V source, catalog]: one that mounts SPIFFS without a label (Marauder), writes filesystem images (arduino-esp32 3.3.2+ sends them to the first SPIFFS partition whatever the label), or rewrites the partition table (M5Apps).
  - **Never BreezyBox (v1.4.1):** if its own `spiffs` is missing or won't mount and format, its fallback formats `mcdata`.
  - **Images that don't fit beside MeshCore** (Bruce 1.17, UIFlow2) always bring up the layout menu; Cancel it.
- **Don't rely on Launcher's `/bkp` backups for `mcdata`.** Renamed partitions keep stale backup links, and `/bkp` has no integrity checks.
- **⚠ In the migrated layout, don't use "Backup Data" or "Restore Last Data" on MeshCore's tile** ([#77](https://github.com/skwid138/cardputer-lab/issues/77)). [V source: Launcher 3.0.0 `app_registry.cpp:542-610`, `backup_manager.cpp:169-192`, `398-408`, `partitioner.cpp:419-450`, with a read-only read of Launcher's registry on Stage 8's final checkpoint; consequence I: not exercised on hardware, and not to be tested destructively.]
  - After the rename (8d), Launcher still links MeshCore to `spiffs`. Its registry does (`s_meshco`, read on the device), and so, by source, does the backup index on the SD card (`/bkp/backupData.json`), which these two actions read: the rename updates neither [I for the card, which wasn't read].
  - That is deliberate: no app may link `mcdata`, so deleting an app can't erase it (the [checkpoint read](#checkpoint-read-read-only)'s `--resident` checks).
  - In this layout, though, `spiffs` is the guest's partition. "Backup Data" would copy the guest's data and file it as MeshCore's. "Restore Last Data", offered only when a backup is filed for MeshCore, would erase the guest's `spiffs` and write that backup there, whatever it holds. Neither reads nor writes `mcdata`.
  - **Without a reviewed plan, also don't** delete or reinstall an app, install with "Use … partition", or format, remove, resize or rename a partition in Partition Manager. Launcher records no owner for a data partition (#77).
  - Launching and switching apps as Stage 8 did (an app tile's Launch, or a digit key at the start screen) is unaffected.
  - MeshCore's data is backed up only inside a full flash image ([identity runbook](meshcore-identity-backup.md)). A recovery point for the migrated layout is [#76](https://github.com/skwid138/cardputer-lab/issues/76).
- **Launcher 3.1.0 is not the deployed version.** The device runs 3.0.0. 3.1.0 (released upstream on 2026-12-08, `20f41f0`) isn't validated here. Before any upgrade:
  - **Never write a merged Launcher release image at 0x0 on a migrated device,** 3.0.0's or 3.1.0's. Both carry Launcher's stock four-entry partition table and blank (`0xFF`) NVS and otadata [V release bytes]. Written there, one would drop `meshco`, `mcdata`, `bitpir` and the guest's `spiffs` from the table, and wipe the registry, the Bluetooth bonds and the boot selection [I]. 8c wrote one only over the standalone layout, before the rebuild. An upgrade would write only the app part, at `app0` (0x10000), as its own gated stage.
  - **3.1.0's "Update …" menu entry can compact flash and move spiffs-subtype data partitions such as `mcdata`** [V 3.1.0 `partition_install_layout.cpp:95-110`, `139-140`; consequences I]. Don't use it for MeshCore.
- **Installing Launcher erases NVS.** BLE bonds are lost; re-pair the phone app afterwards.

## Radio, Cap and antenna

- **The rehearsal (Stages 1–6) runs with the Cap removed: no LoRa radio at all** (Bluetooth still runs).
  - Without the radio, zbruceli MeshCore still boots, loads or creates its identity and runs its UI.
  - It neither receives nor transmits (`src/main.cpp:265-308` @ `a06ed3a`) [V].
- **All download-mode steps** (reads and writes) are done **with the Cap removed**, as M5's Mesh Kit guidance recommends [S].
- **Attach or remove the Cap only while unpowered:** switch the Cardputer off and unplug USB first.
- **Before any step that transmits** (the Stage 7 checklist, and Stage 8 step 8i):
  - attach the Cap **with an antenna connected**; never let the radio run without one;
  - power on, and in MeshCore's settings **confirm the frequency is inside 902–928 MHz** (the US preset the real node uses) before sending anything;
  - keep test traffic to the checklist's few messages.
  - The 915 MHz RP-SMA antenna is preferred. The kit antenna (labelled 868 MHz) works with some loss [I].
- **Remove the Cap again, while unpowered,** before the next download-mode step.
- **Check Bluetooth (the MeshCore companion app) with the Cap fitted** and its antenna connected. In rehearsal attempt 2, on standalone MeshCore with the Cap removed, the phone appeared to connect but synchronisation failed; after powering off and fitting the Cap it connected and synchronised normally, without re-pairing [HW✓]. The cause is not established; a likely explanation [I] is that this firmware processes companion frames only when the radio initialised (`src/main.cpp:294-298` @ `a06ed3a`).

## Pinned artifacts

| Artifact | File | SHA-256 | Where |
|---|---|---|---|
| Launcher 3.0.0 | `Launcher-m5stack-cardputer.bin` | `de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee` | flashed from the Mac |
| zbruceli MeshCore v0.5.0 | `meshcore-cardputer-v0.5.0.bin` | `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676` | SD |
| ESP32 Bit Pirate v1.8 | `bit_pirate_18_cardputer-adv.bin` | `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` | SD |
| `spiffsgen.py` (ESP-IDF `38eeba2`) | `spiffsgen.py` | `5779792a4d98a12383233267511735769a201b5c2c79b582186a40c22b7c6466` | the Mac (owner runs it) |
| **Resident MeshCore build, target:** `0.5.0-lab.1+8f9fc03b` ([`recipes/combined-opt.json`](../../research/meshcore-builds/README.md)) | `firmware.bin` | `e9763c66bdcf958db8ffe1a91d7275cff729db43d4ab09cd2547bcfc6376879c` | the owner's private build folder; written by [8e3](#real-migration) |
| Resident MeshCore build, fallback: `0.5.0-lab.1+12750f77` ([`recipes/combined.json`](../../research/meshcore-builds/README.md)) | `firmware.bin` | `2208722eea7b206829c1ff6004d2431991f4a97b88e50e7617fb9290c9666608` | the owner's private build folder; written by 8e3 only if the owner selects it and it passed the S3-equivalent checklist |

- **The resident build deployed in 8e3 is the exact binary that passed the disposable session's S3** (hardware validation on disposable data). It is written from its private build folder, whose provenance (`build-info.json`) says `"deployment_candidate": true`. Only a recipe build made with `--repo` gets that ([build recipes](../../research/meshcore-builds/README.md)).
- The fallback's digest depends on the build path (no prefix map), so it is that retained folder's file only; a rebuild elsewhere differs.
- **The target is the optimized build.** The versioned combined build is the fallback.
  - **If the owner selects the fallback instead** (owner finding R66.2), it must first pass **the equivalent S3 acceptance checklist** on hardware: the disposable session's S3 steps run on the fallback binary. S2's shorter pass isn't enough.
  - **Selecting the stock release** stays conditional on hardware evidence, and would need its own procedure revision (it has no build provenance).
- **Exact artifact identity** (owner decision 2026-12-04): the deployed `firmware.bin` must be byte-identical (`FWSHA`) to the binary that passed the hardware checklist. A rebuild that passes a masked reproducibility check (#65) doesn't replace that.

## Session setup (every session)

Use the identity runbook's [session setup](meshcore-identity-backup.md#session-setup-every-session-including-restores), then:

```sh
FWCACHE="$REPO/.cache/firmware"
LAUNCHER="$FWCACHE/launcher/3.0.0/Launcher-m5stack-cardputer.bin"
P0="$BK/PREMIGRATION_DIR_NAME"
SPIFFSGEN="$BK/tools/spiffsgen-38eeba2/spiffsgen.py"
```

- **`FWCACHE`** is `cardlab fw fetch`'s cache, `<id>/<version>/<asset>` (Stage 0 step 2). It is named so it can't be confused with `fgate`'s `FW`, which is always the artifact being written.
- **`P0`** is the verified pre-migration read. It holds `flash.bin`, `SHA256SUMS` and `mac.txt`, and is the rollback image for the rehearsal.
- **`SPIFFSGEN`** is the private, pinned copy of Espressif's `spiffsgen.py` (Stage 0 step 3).
- **`P1`** (Stage 8a) replaces it for the real migration.
- **`BK`:** set it in the runbook's setup to wherever your backups live.

### Recovery session

`rgate` needs `BK`, `RPHASE` and a **recovery session**: the private file `$BK/recovery-session.json` (0600) that the offline `rbind` writes ([runbook](meshcore-identity-backup.md#session-setup-every-session-including-restores)). `rgate` accepts only the rollback image the session binds, for this device and for the phase it names, and checks that before it touches the device. Show the current binding (it prints no MAC):

```sh
jq '{phase, backup_dir, image, layout}' "$BK/recovery-session.json"
```

- **Bindings in this guide:**
  - rehearsal: `P0`, phase `rehearsal`, standalone ([Stage 1](#stage-1-install-launcher-write));
  - real migration: `P1`, phase `migration`, standalone ([8a](#real-migration)). From then on `rgate` refuses `P0`;
  - after the migration: `O1`, phase `operational`, with its Launcher context ([operational recovery point](#operational-recovery-point-o1)). It replaces `P1`'s binding, so from then on `rgate` refuses `P1`: restoring `P1` would undo the migration, and needs its own approved `rbind --replaces operational` first.
- **`RPHASE` is set literally on the first line of every `rgate` block, of 8e2's `egate` block, of 8e3's `fgate` block and of 8f's `pgate` block** (`RPHASE=rehearsal`, `RPHASE=migration` or `RPHASE=operational`; `egate`, `fgate` and the migration's `pgate` check the session too, the rehearsal's `pgate` in 6c doesn't use it), never inherited from an earlier block and never read from the session (`jq -r .phase`): either would make the phase check check nothing. The emergency rollback's source folder `RB` and image name `RBIMG` are literal on that line too, for the same reason.
- **Rebinding** to any other image (an older backup while a newer one is authoritative, or a Launcher-layout read) is `rbind … --replaces CURRENT_PHASE`, **its own approval**. `rbind` archives the replaced binding in `$BK/recovery-session-history/`. No gate option skips the session.
- The session prevents operator mistakes (the wrong folder, a binding left from an earlier phase, the wrong layout). It is not an authorization mechanism: anyone who can run the helpers can rebind.

## Checkpoint read (read-only)

Used after every on-device layout change. Download mode, Cap removed. Replace `XXXXXXXX` with the current My ID prefix, or drop `--expect-pubkey-prefix XXXXXXXX` where a step says so.

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && C="$BK/$(date +%Y%m%d-%H%M%S)-checkpoint" &&
mkdir -m 700 "$C" && echo "$C" && macrec "$C/mac.txt" && cmp -s "$P0/mac.txt" "$C/mac.txt" && security_ok "$C/security.txt" && esp read-flash 0 ALL "$C/flash-current.bin" && esp verify-flash 0x0 "$C/flash-current.bin" && cardlab table show "$C/flash-current.bin" > "$C/table.json" && jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$C/table.json" && cardlab image verify "$C/flash-current.bin" --resident mcdata --resident-size 0x70000 --expect-pubkey-prefix XXXXXXXX > "$C/verify.json" && echo CHECKPOINT-OK
jq -r '.checks[] | select(.passed == false) | .name' "$C/verify.json"
```

- The last line is deliberately not chained: it lists the failing checks after a failure.
- The steps are chained with `&&`, so a different device, enabled security, a failed read, a `verify-flash` mismatch or a table error stops the chain before `CHECKPOINT-OK` can print.
- *Expect:*
  - `Verification successful (digest matched)`;
  - the table listing;
  - `CHECKPOINT-OK`;
  - no names from the last command.
- **On any failure, stop.** That includes no `CHECKPOINT-OK`, or `jq` reporting that `verify.json` is missing. Don't boot MeshCore or the guest, and report the checkpoint. A read writes nothing to the device.
- `--resident` passes only when:
  - `mcdata` exists exactly once;
  - it is the first and lowest-offset `data/spiffs` entry;
  - its size is `0x70000`;
  - it holds the MeshCore identity;
  - **Launcher's registry is fully established** (`launcher_registry_established`):
    - the NVS pages and entries are intact;
    - every written copy of a registry key decodes, and all copies agree;
    - its namespace is unambiguous.
    - Uncertainty fails: it never counts as "no links".
  - **no app in the registry links `mcdata`** (deleting that app would erase it).
  - From NVS it decodes only Launcher's registry keys.
- **Stage-specific additions** to the `cardlab image verify` line:
  - **Guest checkpoint**, after a guest's install and before its first storage use: `--guest spiffs --guest-size 0x70000`.
    - Requires exactly one `data/spiffs` partition named `spiffs`, of that size, above `mcdata`, and overlapping nothing.
    - Its contents are reported in `guest.filesystem`, not judged: `erased`, `littlefs`, `spiffs`, `unformatted` (stale bytes, such as block headers left by an earlier SPIFFS layout) or `ambiguous` (both a LittleFS and a valid SPIFFS signature; it matches no `--guest-filesystem`).
  - **After the guest saves data:** add `--guest-filesystem littlefs`. Its `guest.sha256` is the reference for the final read.
    - Three different things:
      - **`littlefs` is recognition only:** a LittleFS superblock signature sits where LittleFS keeps it. It is not a check that the filesystem is intact or would mount.
      - **The digest:** `guest.sha256` with `--guest-sha256` proves the bytes didn't change.
      - **Application-level loading:** only the app loading its saved data shows that it can still read it (Stage 4 step 8, [HW]).
    - Leftover SPIFFS headers no longer hide the LittleFS superblock (#37).
  - **Final read:** add `--guest-filesystem littlefs --guest-sha256 DIGEST`. It fails if the guest's bytes changed in any way since the recorded read.
  - **Before deleting a guest app:** `--deleting APP --deleting-spiffs-link LABEL` (or `none`).
    - Requires an established registry in which APP is registered, links exactly `LABEL` as its data partition, and has no FAT links. A missing, unreadable or different association fails.
    - Then replays Launcher 3.0.0's delete on this read: what it erases (the app, its FAT links, and its data link unless that is `spiffs`), then compaction.
    - Fails unless `mcdata` is neither erased nor moved.
  - **After deleting an app:** `--deleted APP`. Fails unless no partition carries its label and the established registry holds none of its keys (Launcher removes all four).
  - **Real migration, from 8f on:** add `--identity-source "$P1/flash.bin" --identity-source-partition spiffs`. It compares the whole 96-byte identity file in `mcdata` with `P1`'s, byte for byte, and adds the check `identity_matches_source` ([#49](https://github.com/skwid138/cardputer-lab/issues/49)). It reports only equal or not equal, never the bytes or a digest, and fails closed on anything it can't establish (a missing, duplicated or damaged file, an ambiguous partition).
    - **Before that, from 8e to 8e3,** the same check compares with the temporary identity baseline: `--identity-source "$A/flash-current.bin" --identity-source-partition mcdata` (8d step 3).
- **Comparing two reads of a Launcher layout.** Account for every difference between consecutive reads; each step below says what may change.
  - `cardlab image compare OLD NEW` reports each region (`DIFF partition:…`), and those lines are reliable.
  - **Pass the roles the reads' checkpoints used:** `--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000`, plus `--guest-filesystem littlefs` once **both** reads' guest holds saved data. Without them, `compare` fails on every Launcher layout with a guest partition: the identity's partition is ambiguous ([#44](https://github.com/skwid138/cardputer-lab/issues/44)), so its `FAILED` means nothing.
  - **Around an app launch, add `--expect-boot-b APP`**, naming the app launched last by its label in the table listing (`meshco` or `bitpir` in the rehearsal) ([#39](https://github.com/skwid138/cardputer-lab/issues/39)). It replaces strict boot-slot equality with `b_boots_expected_app`: the second read's otadata must select exactly that app. Unreadable, invalid or pending otadata fails closed. Every other check stays: both reads verify with the roles, bootloader, table and apps are identical, the guest's filesystem survived (`guest_filesystem_kept`; `erased` or `unformatted` becoming LittleFS, the guest's first save, passes), and the identity in `mcdata` is identical.
  - **Between two reads with the same partition table, with the roles** (and `--expect-boot-b` where an app ran), `compare`'s result is a verdict, so it can sit in an `&&` chain (8h, 8j). It still allows data changes in `mcdata` and the guest, so each step adds an allow-list of the regions that may differ, checked with `jq` on `compare.json`, and the `DIFF` lines still need accounting.
  - **Across a layout change** (a rename, an install, a delete), `compare` fails by design: the code regions differ, and the first read may lack `mcdata` or the guest. Use only its `DIFF` lines there, and take the verdict from the checkpoint's `verify`.
  - **`compare`'s regions are the bootloader, the table and the partitions.** Unallocated flash (0x7A0000–0x7FFFFF in this layout) isn't among them.
  - **Unallocated flash: `cardlab image compare-unallocated OLDER NEWER`** (R59.5). It passes only when both reads have byte-identical, valid tables (the same layout) and every byte outside the bootloader/table area and outside every partition is unchanged, except inside an `--expect-erased OFFSET:LENGTH` range, where `NEWER` must hold `0xFF`. Reports hold offsets, lengths and sector counts, never contents.
    - The one expected change in Stage 8 is 8e2's erase. So every Stage 8 pair from 8e2 on passes `--expect-erased 0x730000:0xd0000`: the erase itself (`R2` → `E`), then each later checkpoint against the one before, so the free tail must stay `0xFF`.
    - Any other change there is unexplained: stop and report.
  - **The guest's digest after its last intentional save** (R59.4). The guest's saved bytes may change only at a step that intentionally stores guest data (8h step 1, the profile save).
    - The checkpoint right after that step records `guest.sha256` as the reference. Every later checkpoint passes `--guest-sha256` with it, so the guest must stay byte-identical across switches, reloads and MeshCore's radio and Bluetooth activity.
    - No later step's allow-list contains `partition:spiffs`: an earlier legitimate save is not a reason to accept a later difference.
    - A changed guest is a finding: stop, keep both reads, report.
  - Two standalone reads (Stages 7c, 7e and 8a) need no roles.
  - Expected after one app launch with no Bluetooth bonds stored: `otadata`, and in NVS only `launcher/last_app`, the `l_bonds/owner` tag and PHY calibration (`phy`). Once a phone is paired, a launch that changes the owning app also moves NimBLE bond records between `nimble_bond` and `l_bonds` [V `ble_bonds.cpp:100-180`]. **Launcher stashes only NimBLE records.** MeshCore's bond is kept by the Bluedroid stack in `bt_config.conf`, which Launcher leaves alone, so it stays in place across switches [I: this MeshCore uses arduino-esp32's `BLEDevice` library (MeshCore `81dbae5` `src/helpers/esp32/SerialBLEInterface.h:4-7`), and in Stage 8 the phone's re-pairing rewrote `bt_config.conf/bt_cfg_key0`]. `mcdata` and the guest must be unchanged unless the step says the app may write.

## Owner-operated gated writes

Every host **WRITE** is run by the owner as one chained command, after the agent has run the same gates read-only. Rehearsal attempt 2 used this for Stages 6 and 7.

1. **The agent checks first, read-only:** the gate on its own (`pgate`, `egate`, `fgate`, or `rgate` with its safety read), the target offset, the image or volume checksums and permissions, and for every session-bound gate the [recovery session](#recovery-session)'s binding.
2. **The owner runs one block** (since the disposable session, as a private script; below), with every step joined by `&&`: `umask 077` and, for `rgate`, `egate`, `fgate` and the migration's `pgate`, a literal `RPHASE` on the first line, then the session variables, a new evidence folder, **the gate again**, any extra target check, the write or erase with its log saved to that folder, then a short summary (`grep` of "Wrote", "Hash of data verified", "Staying in bootloader"). A failed gate or check writes nothing.
   - **Every write and every erase is its own WRITE with its own approval:** 1b, 6c, 7b, 8c, 8e2, 8e3, 8f and the emergency rollback. Approving one never covers another, a retry or a rollback.
   - **On-device flash changes have their own approvals too** (finding RT.46): 8d's three steps (the stock MeshCore install, the rename with Apply Changes, the Bit Pirate install), and the grouped functional tests 8h and 8i. A passed verification is a prerequisite for the next step, never its approval.
   - **Firmware other than the bound rollback image** (Launcher, the resident build) **is written from a read-only copy** whose pinned digest is checked after the gate, immediately before the write:
     - 1b and 8c check `$LAUNCHER`'s copy themselves;
     - 8e3's `fgate` copies `FW`, proves the copy's digest again after its device checks, and writes the copy.
   - `pgate`'s volume `VOL` (6c, 8f) is pinned by its digest from before the device checks to the end of the gate, and written by path.
   - 8e2's `egate` plans and checks on its own read-only copy of `GUESTFW`, which is never written.
3. **The device stays in download mode:** `esp` passes `--after no-reset`.
4. **The agent verifies read-only** before anything boots (each stage lists what), then gives the boot instructions.

- Why: the gate runs again in the same command, immediately before the write, with no manual step in between, and the owner keeps every destructive step in their own hands.
- That keeps the gap between check and write to seconds, but it isn't atomic. Each `esp` call opens its own connection, so a reset, a port change or a power loss in that gap would go unnoticed until the post-write verification. That is one reason every write is verified read-only before anything boots.
- If any line is missing from the summary, stop and report. **Never retry a write or start a restore automatically.**
- **On a failure, keep the device as it is:**
  - **Host-side failures** (a gate, check or verification that doesn't print its OK line): leave the device connected, powered and in download mode. Don't unplug, reset or boot it. The flash then stays as the failure left it, so the agent can read and check it read-only before anyone decides what happens next.
  - **On-device failures** (onboarding, an unexpected prompt or layout menu, a crash, a boot loop, the wrong My ID): stop interacting. Don't start another operation, don't accept or dismiss prompts blindly, and don't retry or complete anything.
    - **Power off at a safe boundary,** such as a menu, an app's first screen or the onboarding screen.
    - **Never cut power during an active firmware install, erase or partition-table write.** Wait until it finishes and the device reaches a safe boundary, then power off.
    - If it isn't clear whether an operation is still running or can finish safely, leave the device as it is and ask for guidance.
    - Then take a read-only checkpoint read into a new folder as evidence, and report.
- **Private scripts** (since the disposable session, [#51](https://github.com/skwid138/cardputer-lab/issues/51)). Each block is handed over as a private script file, not pasted text:
  - a unique, operation-specific name and mode 0400, outside the repository;
  - literal paths and digests, never secrets; never committed or published;
  - a gate-only twin for every write, which the agent runs first;
  - for a binding script, a dry run against a scratch folder first.

  Creating a script never authorizes running it. Earlier scripts and their evidence are kept unchanged.
- **Each gate run's records stay separate** ([#42](https://github.com/skwid138/cardputer-lab/issues/42)). A gate writes its records under fixed names in its folder (`$P`; for `pgate`, the rollback read's folder). Running it again there, as the owner's block does after the agent's gate-only run, first moves the earlier run's records into `$P/gate-history/UTC_TIME-before-GATE/` (with `-N` for runs in the same second), so both runs stay on record. If they can't be moved, the gate prints `…; nothing was written` and stops before it touches the device.
- Pasted blocks contain no comments and quote every variable (zsh-safe: the owner's zsh runs with `interactivecomments` and `shwordsplit` off).
- **Session variables:**
  - `BK`, `FWCACHE`, `LAUNCHER`, `P0`, `P1`, `PORT` and `SPIFFSGEN`;
  - the stage folders `F`, `R1`, `R6` (rehearsal) and `S7R`, `L`, `A`, `R2`, `R2R`, `E`, `D`, `X`, `V`, `R3`, `S`, `T`, `U`, `R4` (Stage 8);
  - after the migration, `O1`, the [operational recovery point](#operational-recovery-point-o1)'s snapshot folder: O1a creates it, and every later block sets it literally from the folder O1a printed;
  - the write blocks inherit `PORT`, and an unset `PORT` stops `esp`.
  
  The block the agent hands over sets each one to its literal path at the top, so it doesn't depend on earlier shell state. `RPHASE`, the emergency rollback's `RB` and `RBIMG`, and 8e3's `BUILD` and `FWSHA` are literal on the block's own first line, never inherited and never read from the session. A gate's own variables (`B`, `IMG`, `P`; `SRC`, `VOL` for `pgate`; `FW`, `SLOT…` for `fgate`; `GUEST…`, `ERASE…` for `egate`) are set on the block's first lines, never inherited.
- **Single app-slot writes** (`fgate`, `fcheck`; [#48](https://github.com/skwid138/cardputer-lab/issues/48)) deploy the selected resident build in [8e3](#real-migration). Every other firmware here is installed by Launcher from SD. The [runbook's helper list](meshcore-identity-backup.md#session-setup-every-session-including-restores) describes them.

## Stage 0: prerequisites

1. **Done 2026-11-30:**
   - MAC recorded.
   - Security state checked (secure boot and flash encryption disabled).
   - Fresh pre-migration read taken, and `verify-flash` matched it.
   - `cardlab verify` and `compare` against the original backup both pass.
2. **Fetch and check the artifacts** (read-only for the device; downloads the pinned public releases into the git-ignored cache):

   ```sh
   umask 077 && cardlab fw fetch --manifest "$REPO/manifests/firmware.toml" launcher zbruceli-meshcore bit-pirate > "$BK/fw-fetch-$(date +%Y%m%d-%H%M%S).json" &&
   (cd "$FWCACHE" && shasum -a 256 launcher/3.0.0/Launcher-m5stack-cardputer.bin zbruceli-meshcore/v0.5.0/meshcore-cardputer-v0.5.0.bin bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin)
   ```

   - *Expect:* the three digests in the table above.
   - `fw fetch` keeps a download only when its size and SHA-256 match the [manifest](../../manifests/firmware.toml)'s pin and it is a sound image. It never overwrites a verified cached file.
   - Done 2026-11-30 with `gh release download` into an older cache layout (`launcher-3.0.0/…`). **Run it again before Stage 1 or 8:** the paths here, and every later block's (`LAUNCHER`, `GUESTFW`), are `fw fetch`'s, `<id>/<version>/<asset>`, which `sd plan` copies from too.
3. **Get `spiffsgen.py`** for Stages 6 and 8 (the owner runs it), into its own private folder:

   ```sh
   mkdir -p "$BK/tools" && mkdir -m 700 "$(dirname "$SPIFFSGEN")"
   curl -fsSL -o "$SPIFFSGEN" https://raw.githubusercontent.com/espressif/esp-idf/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/spiffs/spiffsgen.py
   echo "5779792a4d98a12383233267511735769a201b5c2c79b582186a40c22b7c6466  $SPIFFSGEN" | shasum -a 256 -c && chmod 400 "$SPIFFSGEN"
   ```

   - *Expect:* `…: OK`.
   - Not `/tmp`: macOS clears it, and in rehearsal attempt 2 the earlier copy was gone by Stage 6. Not inside the repository either.
   - `cardlab spiffs pack` refuses any other digest and runs the script isolated (`python -I`).

4. **Prepare the SD card.** With the card mounted on the Mac at `/Volumes/CARDPUTER`.

   **4a. Plan (read-only):** `cardlab sd plan` is a dry run that reads only the card. It never writes, deletes or plans a delete:

   ```sh
   umask 077 && SD=/Volumes/CARDPUTER && cardlab sd plan --manifest "$REPO/manifests/firmware.toml" "$SD" zbruceli-meshcore bit-pirate > "$BK/sd-plan-$(date +%Y%m%d-%H%M%S).json"
   ```

   - *Expect:* `skip` (already verified) or `copy` (from the verified cache) lines, `passed`, and no `conflict` or `blocked`; the full report goes to a file in `BK`. On `conflict` or `blocked`, stop and report.

   **4b. WRITE to the SD card (needs its own approval)**, only if 4a listed a `copy`. It copies **only the artifacts whose action is `copy`** (owner finding R66.1). It plans again first and takes the list from that plan's per-artifact actions; a `skip` (already verified) is never copied or overwritten:

   ```sh
   umask 077 && SD=/Volumes/CARDPUTER && W="$BK/$(date +%Y%m%d-%H%M%S)-sd-prepare" && mkdir -m 700 "$W" && echo "$W" &&
   cardlab sd plan --manifest "$REPO/manifests/firmware.toml" "$SD" zbruceli-meshcore bit-pirate > "$W/sd-plan.json" &&
   jq -e '[.actions[] | select(.action != "copy" and .action != "skip")] | length == 0' "$W/sd-plan.json" > /dev/null &&
   jq -r '.actions[] | select(.action == "copy" and (.path | startswith("/firmware/"))) | .path' "$W/sd-plan.json" > "$W/copy-list.txt" &&
   touch "$SD/.metadata_never_index" && rc=0 &&
   while IFS= read -r f; do mkdir -p "$SD${f%/*}" && /bin/cp -X -n "$FWCACHE${f#/firmware}" "$SD$f" && echo "COPIED $f" || { rc=1; break; }; done < "$W/copy-list.txt" &&
   [ "$rc" = 0 ] &&
   cardlab sd status --manifest "$REPO/manifests/firmware.toml" "$SD" > "$W/sd-status.json" && echo SD-STATUS-OK
   ```

   - *Expect:* the folder path, one `COPIED` line per `copy` action and none for a `skip`, then `sd status` passing and `SD-STATUS-OK`: both library files `verified`, and no AppleDouble (`._*`) file. Launcher would list `._*.bin` files as installers.
   - **Fails closed before writing anything:** any action other than `copy` or `skip` (`conflict`, `blocked`). The plan, the copy list and the status report stay in `W`.
   - The card path `/firmware/<id>/<version>/<asset>` maps onto the cache's `<id>/<version>/<asset>`, which `sd plan` checked. `cp -n` never replaces an existing file.
   - **AppleDouble cleanup is targeted and manual** (owner decision B7). If `sd status` names files in `appledouble_in_library`, remove exactly those by hand, with the owner's approval, and run `sd status` again.
     - Review any it only counts elsewhere with the owner before changing anything.
     - **Never run a card-wide cleanup** such as `dot_clean` on the card's root: it would also touch Launcher's backups and application data.
   - **`/bin/cp`** is macOS's own `cp`, used deliberately: GNU coreutils' `cp`, if it comes first on `PATH`, has no `-X`.
   - Then `diskutil eject "$SD"`.
   - **Done 2026-12-01** on the lab card (`disk4`, 15.5 GB, MBR/FAT32): both digests matched and no AppleDouble files remained. That run used a card-wide `dot_clean`, which owner decision B7 has since replaced with the targeted cleanup above.
   - Turning Spotlight indexing fully off for the card needs `sudo mdutil -i off`; that's your call.

## Rehearsal (disposable identity)

### Stage 1: install Launcher (WRITE)

The safety read and the gate run in one owner-operated block, after `P0` is bound.

**1a. Bind `P0` as the rehearsal's rollback image** (host only: it writes `$BK/recovery-session.json` and touches no device):

```sh
umask 077 &&
B="$P0" && IMG="$B/flash.bin" &&
rbind --phase rehearsal --standalone &&
jq '{phase, backup_dir, image, layout}' "$BK/recovery-session.json"
```

- *Expect:* `RBIND-OK phase rehearsal: standalone rollback image …/flash.bin`, then the binding naming `P0`.
- `rbind` binds nothing unless `P0` is a complete 8 MiB image that passes `cardlab image verify` against its `SHA256SUMS` as a standalone layout, with exactly one address in `mac.txt`.
- **If a session is already bound,** `rbind` refuses and names it. Replacing it is `--replaces` naming its phase ([recovery session](#recovery-session)).
- Binding changes which image `rgate` accepts, so the owner approves it as its own step.

**1b. WRITE (needs approval; [owner-operated](#owner-operated-gated-writes)).** Download mode (runbook L1 step 1), Cap removed. Take a fresh safety read, then write Launcher only if the gate passes:

```sh
umask 077 && RPHASE=rehearsal &&
B="$P0" && IMG="$B/flash.bin" &&
P="$BK/$(date +%Y%m%d-%H%M%S)-stage1" && mkdir -m 700 "$P" && echo "$P" &&
cp "$LAUNCHER" "$P/launcher.bin" && chmod 400 "$P/launcher.bin" &&
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $P/launcher.bin" | shasum -a 256 -c &&
esp read-flash 0 ALL "$P/flash-current.bin" > "$P/read-flash.log" 2>&1 &&
rgate &&
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $P/launcher.bin" | shasum -a 256 -c &&
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$P/launcher.bin" > "$P/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Wrote|Hash of data verified|Staying" "$P/write-flash.log"
```

- *Expect:* the folder path, `…/launcher.bin: OK`, `rgate: rollback image …, bound for phase rehearsal (standalone layout)`, `GATE-OK`, `…/launcher.bin: OK` again, `WRITE-COMPLETED`, and esptool's verified-write lines.
- **The write is a read-only copy, checked after `rgate`.** `$LAUNCHER` is copied into `$P` (0400, in the 0700 folder) before anything else. The copy's digest is checked at once, so a wrong file stops before the device is touched, and again after `rgate`'s minutes of device checks. The copy is what esptool writes. So a change to `$LAUNCHER` after the copy can't reach the write, and the bytes checked are the bytes written (as `fgate` writes its checked copy).
- **What `rgate` proves first:**
  - the recovery session binds `P0`, unchanged since binding, for phase `rehearsal` and this backup's device (checked before the device is touched);
  - it's this device;
  - security is off;
  - the safety read is complete and matches the flash;
  - the rollback image `P0` still verifies as a standalone layout.
- **Then:** power off, insert the SD card, power on. *Expect:* the Launcher menu [HW].

### Stages 2–4: on the device (no host writes)

**2. Install MeshCore from SD:** Launcher → SD → `firmware/zbruceli-meshcore/v0.5.0/…`.
- Boot it and **complete onboarding with a disposable name**, choosing the US region preset.
- Note the disposable **My ID**.
- With the Cap removed, nothing is transmitted, even after onboarding.

**3. Partition Manager: rename MeshCore's `spiffs` to `mcdata`, and write it.**
1. Launcher → PMan → the `spiffs` entry (0x70000) → **Rename** → `mcdata`.
   - *Expect:* "Partition renamed". This only stages the change.
2. Choose **Apply Changes**, then confirm "Write table?".
   - The text may be obscured by the Confirm/Cancel menu, or easily missed. Choose Confirm only from the menu that follows Apply Changes.
   - *Expect:* "Writing table", then "Restart needed". **Press Enter**: Launcher waits for it, then reboots **into MeshCore** [V `partitioner.cpp:753-756`]. The table is already written when "Restart needed" appears, so a reset at that screen also works (rehearsal attempt 2).
   - **This MeshCore boot is safe:** the table still has exactly one SPIFFS partition, at the same offset, holding MeshCore's own volume, and MeshCore mounts it whatever its label [V].
   - *Expect:* the **same** disposable ID, and no onboarding. **If onboarding appears, don't complete it.** Power off and take a checkpoint read as evidence.
3. Power off, then take a **[checkpoint read](#checkpoint-read-read-only)** with the disposable prefix.
   - *Expect:* `CHECKPOINT-OK`. This is the proof that the rename was written. Don't install a guest without it.

**4. Install Bit Pirate from SD.**
1. Power on, press Enter for the menu, then SD → `firmware/bit-pirate/v1.8/…`.
   - *Expect:* "Installing …", "Writing table", "Setting boot", "Complete", then a restart **straight into Bit Pirate**.
   - **If Launcher instead offers a layout menu** (choices like "Use … partition" or "Remove … data"), choose **Cancel** and stop.
2. At Bit Pirate's first screen, **don't start the Wi-Fi web terminal or any storage feature.** Power off.
   - Bit Pirate v1.8 mounts (and if necessary formats) its LittleFS only on demand: storage features, or the Wi-Fi web terminal [V `8a91778`].
   - So this first boot doesn't touch any data partition.
3. **Guest checkpoint:** a [checkpoint read](#checkpoint-read-read-only) with the disposable prefix plus `--guest spiffs --guest-size 0x70000`.
   - *Expect:* `CHECKPOINT-OK`. Bit Pirate's `spiffs` shows as `erased`, or `unformatted` if it holds stale bytes; it is formatted on first use.
4. Boot Bit Pirate (power on; Launcher starts it) and **save a disposable profile** (no real Wi-Fi or other credentials). This formats its own LittleFS `spiffs`. Note the profile's name. Power off.
5. **Saved-guest checkpoint:** a checkpoint read with the disposable prefix plus `--guest spiffs --guest-size 0x70000 --guest-filesystem littlefs`.
   - *Expect:* `CHECKPOINT-OK`.
   - Record its guest digest: `jq -r .guest.sha256 "$C/verify.json"`.
6. Switch **MeshCore → Bit Pirate → MeshCore three times**: power on, press Enter, then the app's tile → Launch.
   - In Bit Pirate, stop at its first screen. Don't use storage features or the Wi-Fi web terminal yet, so its saved bytes stay exactly as recorded.
   - *Expect:* MeshCore shows the same ID every time, with no onboarding [HW].
   - **If MeshCore ever shows onboarding, don't complete it.** Power off and take a checkpoint read into a new directory.
7. Power off and take the [Stage 5 read](#stage-5-read-the-rearranged-device-read-only) with the recorded guest digest.
   - It establishes both kinds of persistence mechanically:
     - MeshCore's identity: same prefix, consistent keypair;
     - Bit Pirate's filesystem: byte-for-byte unchanged since the profile was saved.
8. Last, boot Bit Pirate and load the saved profile.
   - *Expect:* it is listed and loads [HW]. This confirms that the app can still read what the bytes preserve.
   - Attempt 2: the profile loaded, but an ESP-IDF core dump naming Bit Pirate v1.8 was written during that run (cause not decoded; deferred). Stage 6a's fresh read captures such changes.
- *Optional research timing* (issue #9): time a Partition Manager backup and restore of Bit Pirate's `spiffs` to SD.

### Attempt 2: continue from attempt 1's device state (Path A, owner-approved 2026-12-01)

Attempt 1 left the device in this state ([findings](../research/m5launcher-rehearsal-attempt-1.md)):
- Launcher, MeshCore (`meshco`) and Bit Pirate (`bitpir`) are installed.
- One shared `spiffs` (0x2E0000, 0x70000) holds MeshCore's **second** disposable identity, which becomes the rehearsal identity.
- Launcher's registry links both apps to `spiffs`.

Bit Pirate already exists, so it is deleted and reinstalled to get its own partition. The owner performs the on-device steps; the agent takes the read-only checkpoints. Cap removed throughout.

**A. Rename, written.** SD card in, power on, Enter for the menu, then Stage 3 steps 1–2.
- After Apply Changes, press Enter at "Restart needed". The device then restarts into MeshCore: same ID, no onboarding. Power off.

**B. Checkpoint before the delete:** a [checkpoint read](#checkpoint-read-read-only) with the disposable prefix plus `--deleting bitpir --deleting-spiffs-link spiffs`.
- *Expect:* `CHECKPOINT-OK`, and in `verify.json`:
  - `"deleting": {"app": "bitpir", "erases": ["bitpir"], "resident_moves": false}`;
  - `launcher_registry` with `"established": true`, no problems, and `bitpir` registered with its data link `spiffs` and no FAT links.
- This proves, on the device's actual registry and layout, that the delete erases only Bit Pirate's app and leaves `mcdata` in place.
- If the registry can't be fully established, the checkpoint fails. **Don't delete.**
- [V] A derived copy of attempt 1's read, with only the rename applied, passes this exact checkpoint (2026-12-01).
- **Why it holds** [V Launcher 3.0.0 `app_registry.cpp:410-500`, `partition_table_model.cpp:364-387`]:
  - A delete erases the app, its FAT links, and its data link unless that link is `spiffs`.
  - Bit Pirate's link is `spiffs`, which no longer exists after the rename.
  - Compaction moves only partitions above a gap, and `mcdata` sits below Bit Pirate's app with nothing free beneath it.
  - The "Optimizing flash" step rewrites only a LittleFS superblock, never SPIFFS [V `littlefs_patch.cpp:167`].

**C. Delete Bit Pirate.** Power on, Enter, Bit Pirate's app tile → **"Delete bit_pirate_18_cardpu"**.
1. The confirmation must read exactly **"Delete bit_pirate_18_cardpu?"** → Delete.
   - If it says "+ SPIFFS" or "+ FAT", choose **Cancel** and stop.
   - The text is drawn just before its Delete/Cancel menu, so it may be obscured or easily missed. Look for it before choosing. Checkpoint B also establishes mechanically that it carries neither suffix.
2. *Expect* "Backup data for bit_pirate_18_cardpu?", with Backup Data partition, Remove Without Backup and Cancel. Choose **Remove Without Backup**.
   - Its linked `spiffs` no longer exists, so a backup could only fail.
   - The prompt appears because automatic backup is on and the SD card's backup index lists Bit Pirate with a data partition [V SD image, 2026-12-01; `app_registry.cpp:436-452`].
   - If it offers anything else, choose **Cancel** and stop.
3. *Expect:* "Clearing boot", "Removing firmware", "Optimizing flash", "Writing table", "Restart needed".
4. Then a restart **straight into MeshCore**: the boot selection was cleared, and MeshCore is `ota_0`. Same ID, no onboarding. Power off.
   - This MeshCore boot is safe for the reason in Stage 3: `mcdata` is still the only SPIFFS partition.

**D. Checkpoint after the delete:** a checkpoint read with the disposable prefix plus `--deleted bitpir`.
- *Expect:* `CHECKPOINT-OK`, with `"deleted": {"app": "bitpir", "in_table": false, "in_registry": false}`.
- `mcdata` must keep its offset (0x2E0000) and size, and hold the same identity.

**E. Reinstall Bit Pirate:** Stage 4 steps 1–2 (power off at its first screen without using storage).
- *Expect:* no layout menu, no "Previous backup found. Restore?" and no SPIFFS question.
  - "Previous backup found" can't appear: the SD card holds no Launcher backup files [V SD image, 2026-12-01; `sd_functions.cpp:669-689`].
- **If "Previous backup found. Restore?" appears anyway, choose neither option and press nothing.** Power off and stop.
  - It offers no Cancel, and both Restore Data and Fresh Install start writing immediately.
  - Nothing has been written when it appears [V `sd_functions.cpp:640-689`]: the layout is only planned in memory.
- For a layout menu or any other prompt, choose **Cancel** if it's offered. If Cancel isn't offered, power off without choosing. Then stop.

**F. Guest checkpoint:** Stage 4 step 3.
- *Expect:* `CHECKPOINT-OK`, with the guest `spiffs` at 0x730000, size 0x70000, and `unformatted`.
  - Launcher doesn't erase a new data partition it has nothing to copy into [V `sd_functions.cpp:701-702`]. On this device the region still holds block headers from the pre-migration SPIFFS layout (rehearsal attempt 2). `erased` would be equally fine.

**G. Use and switch:** Stage 4 steps 4–8: save a profile, take the saved-guest checkpoint, do three switches, take the Stage 5 read with the recorded guest digest, then load the profile.

**Stop conditions** (power off, don't complete onboarding, keep the device as it is, report):
- a checkpoint without `CHECKPOINT-OK`, or a failed read or `verify-flash`;
- a registry that isn't fully established, or that differs from what a step expects;
- an unexpected layout menu, delete confirmation, or install, backup or restore prompt;
- MeshCore onboarding at any point;
- `mcdata` missing or changed, or the guest partition missing, overlapping or below `mcdata`.

### Stage 5: read the rearranged device (read-only)

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && R1="$BK/$(date +%Y%m%d-%H%M%S)-rehearsal-layout" &&
mkdir -m 700 "$R1" && esp read-flash 0 ALL "$R1/flash-current.bin" && esp verify-flash 0x0 "$R1/flash-current.bin" && cardlab table show "$R1/flash-current.bin" > "$R1/table.json" && jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$R1/table.json" && cardlab image verify "$R1/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST --expect-pubkey-prefix XXXXXXXX > "$R1/verify.json" && echo CHECKPOINT-OK
jq -r '.checks[] | select(.passed == false) | .name' "$R1/verify.json"
```

- **Replace `XXXXXXXX`** with the disposable My ID prefix, and **`GUESTDIGEST`** with the `guest.sha256` from the saved-guest checkpoint (Stage 4 step 5).
- *Expect:*
  - `CHECKPOINT-OK`: `mcdata` is the first and lowest-offset `data/spiffs` partition, size `0x70000`, and holds the disposable identity;
  - Bit Pirate's `spiffs` holds LittleFS, byte-for-byte as it was right after the profile was saved [HW].
  - No names from the last command.
- **If only `guest_unchanged` fails**, Bit Pirate wrote to its storage during the switches. That contradicts the source reading [V `8a91778`: it mounts LittleFS only on demand], though not necessarily its data. Stop and report; keep both reads.

### Stage 6: prove the packing path with the disposable identity

Extract, repack with Espressif's tool, check, then write the repacked volume back over `mcdata`. Every secret file stays in a 0700 directory outside the repository.

**6a. Take a fresh rollback read (read-only).** The Stage 5 read is stale as soon as any app boots after it, and Stage 4 step 8 boots Bit Pirate: every launch rewrites `otadata` and NVS, and a crash writes `coredump` (attempt 2 found a Bit Pirate core dump here). `pgate` would refuse a stale read anyway. Download mode, Cap removed:

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && R6="$BK/$(date +%Y%m%d-%H%M%S)-stage6-rollback" &&
mkdir -m 700 "$R6" && macrec "$R6/mac.txt" && cmp -s "$P0/mac.txt" "$R6/mac.txt" && security_ok "$R6/security.txt" && esp read-flash 0 ALL "$R6/flash-current.bin" && esp verify-flash 0x0 "$R6/flash-current.bin" && cardlab image verify "$R6/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-pubkey-prefix XXXXXXXX > "$R6/verify.json" && echo CHECKPOINT-OK
```

- *Expect:* `CHECKPOINT-OK`.
- The guest digest isn't a gate here: loading the profile may legitimately write. Compare `jq -r .guest.sha256 "$R6/verify.json"` with the recorded digest and note the result (attempt 2: unchanged). Use this read's digest from now on. (Stage 8 is stricter: there a changed guest after its last save is a finding; 8h step 6.)
- Against the Stage 5 read (`R1`), account for every difference ([comparing reads](#checkpoint-read-read-only)). `mcdata` must be byte-identical.
- **`R6` is the Stage 6 rollback point.** Don't boot anything until the write is verified.

**6b. Extract, pack and verify** (host only; **the owner runs `spiffs pack`**):

```sh
umask 077 && X="$BK/$(date +%Y%m%d-%H%M%S)-rehearsal-pack" && mkdir -m 700 "$X" && echo "$X" &&
cardlab image extract-spiffs "$R6/flash-current.bin" --partition mcdata --output "$X/files" &&
cardlab spiffs pack --spiffsgen "$SPIFFSGEN" --from "$X/files" --size 0x70000 --output "$X/mcdata.spiffs.bin" &&
cardlab spiffs verify "$X/mcdata.spiffs.bin" --against "$R6/flash-current.bin" --partition mcdata --expect-size 0x70000 &&
echo PACK-OK
```

- *Expect:* `extract-spiffs` reports the file count; `pack` reports `matches_source: true`; `verify` ends with `passed`; then `PACK-OK`. A failing step stops the chain.

**6c. WRITE (needs approval; [owner-operated](#owner-operated-gated-writes)).** The device is still in download mode and untouched since 6a. After the agent's read-only `pgate` passes, the owner runs:

```sh
umask 077 &&
B="$P0" && P="$R6" && SRC="$P/flash-current.bin" && SRCPART=mcdata && PART=mcdata && PARTSIZE=0x70000 && VOL="$X/mcdata.spiffs.bin" &&
W="$BK/$(date +%Y%m%d-%H%M%S)-stage6-write" && mkdir -m 700 "$W" &&
pgate &&
[ "$(cat "$P/part-offset.txt")" = "0x2e0000" ] &&
esp write-flash "$(cat "$P/part-offset.txt")" "$VOL" > "$W/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Wrote|Hash of data verified|Staying" "$W/write-flash.log"
```

- *Expect:* `PGATE-OK mcdata at 0x2e0000`, `WRITE-COMPLETED`, "Wrote 458752 bytes … at 0x002e0000", "Hash of data verified.", "Staying in bootloader." The write prints nothing while it runs; don't interrupt it.
- **What `pgate` proves first:**
  - it's this device, and security is off;
  - `R6` still matches the flash (it is the rollback point), and `R6` and the volume are unchanged from before the device checks to the end of the gate (the write reopens `VOL` by path, and `part-offset.txt` is written only after every check);
  - the table is valid for 8 MiB flash, using Launcher's rules: aligned, in bounds, clear of the bootloader and table area, no overlaps;
  - `mcdata` is the first **and** lowest-offset SPIFFS partition, exactly `PARTSIZE`;
  - the volume is exactly `PARTSIZE` and holds exactly `mcdata`'s files.
- **Source binding:** in the rehearsal, `SRC` must be `$P/flash-current.bin`, the device's own current contents, and `SRCPART` must equal `PART`. So the identity written back is the one already in that partition. This mode needs no recovery session (`BK`, `RPHASE`): the source is the device itself.
- **Evidence:** `pgate`'s records stay in `R6` (its `P`), the write log in `W`. The agent's gate-only run and this run are both kept: the second moves the first's records into `R6/gate-history/` ([owner-operated gated writes](#owner-operated-gated-writes)).

**6d. Post-write verification (read-only, before any boot).** Replace `GUESTDIGEST` with 6a's guest digest:

```sh
umask 077 && V="$BK/$(date +%Y%m%d-%H%M%S)-stage6-postwrite" &&
mkdir -m 700 "$V" && esp verify-flash 0x2e0000 "$VOL" && esp read-flash 0 ALL "$V/flash-current.bin" && esp verify-flash 0x0 "$V/flash-current.bin" && cardlab image verify "$V/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST --expect-pubkey-prefix XXXXXXXX > "$V/verify.json" && cardlab spiffs verify "$VOL" --against "$V/flash-current.bin" --partition mcdata --expect-size 0x70000 > "$V/spiffs-verify.json" && python3 -I -c 'import sys; a, b, v = (open(p, "rb").read() for p in sys.argv[1:4]); s, e = 0x2E0000, 0x350000; sys.exit(0 if a[:s] == b[:s] and a[e:] == b[e:] and b[s:e] == v else 1)' "$R6/flash-current.bin" "$V/flash-current.bin" "$VOL" && echo POSTWRITE-OK
```

- *Expect:* two `Verification successful (digest matched)` lines and `POSTWRITE-OK`.
- That proves: `mcdata` holds exactly the volume, **every byte outside `mcdata` is unchanged** since `R6`, the identity and the four files are intact, and the guest is unchanged.
- `cardlab image compare "$R6/flash-current.bin" "$V/flash-current.bin"` with the roles (`--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs`; nothing booted in between, so no `--expect-boot-b`) should pass, with `partition:mcdata` as its only `DIFF` [I]. (Attempt 2 ran before roles existed, and its plain `compare` ended `FAILED`.)

**6e. Boot MeshCore from the packed volume [HW].** Power off, then power on without holding G0.
- Press **Enter** at Launcher's start screen (otherwise it starts the selected app, Bit Pirate), then MeshCore's tile → **Launch**.
- *Expect:* the startup splash, then the **same** disposable ID, the inbox, and no onboarding. This proves MeshCore accepts a spiffsgen-packed volume.
- **If onboarding appears, don't complete it.** Power off and report.

**6f. Post-boot read: the pre-Stage-7 rollback point (read-only).** Download mode; a [checkpoint read](#checkpoint-read-read-only) with the disposable prefix plus `--guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST`.
- *Expect:* `CHECKPOINT-OK`. Against 6d's read: `otadata` (one launch) and NVS bookkeeping only.
- Then `cardlab spiffs verify "$VOL" --against "$C/flash-current.bin" --partition mcdata --expect-size 0x70000` must pass: the boot only checks the identity, so MeshCore should have saved nothing (attempt 2: `mcdata` byte-identical). **If it fails, stop and report**; don't continue to Stage 7 until the difference is explained, and never if the identity file changed.
- **This read (`F="$C"`) is the pre-Stage-7 rollback point** that Stage 7's safety read must equal. Don't boot again before Stage 7.

### Stage 7: exercise the full-image rollback (WRITE)

Restore `P0` exactly as a real recovery would (runbook R1), with one extra gate: **the safety read must equal the rollback point `F` byte for byte**, which shows the flash hasn't changed since `F` was verified (up to the gate; [owner-operated gated writes](#owner-operated-gated-writes) says what a gate can't cover).

**7a. Preparation (read-only, agent).**
- `(cd "$P0" && shasum -a 256 -c SHA256SUMS)` and `cardlab image verify "$P0/flash.bin" --sha256sums "$P0/SHA256SUMS"` (the check `rgate` repeats).
- `cardlab image compare "$P0/flash.bin" "$F/flash-current.bin"` lists what the restore changes. *Expect:* `FAILED`, because the layouts and identities differ. That is the reason for the restore. Run it on its own, never in an `&&` chain.

**7b. WRITE (needs approval; [owner-operated](#owner-operated-gated-writes)).** Download mode, Cap removed, untouched since 6f. `P0` is still bound for phase `rehearsal` (Stage 1a):

```sh
umask 077 && RPHASE=rehearsal &&
B="$P0" && IMG="$B/flash.bin" &&
P="$BK/$(date +%Y%m%d-%H%M%S)-stage7-restore" && mkdir -m 700 "$P" && echo "$P" &&
(cd "$B" && shasum -a 256 -c SHA256SUMS) > "$P/p0-sha256sums-check.txt" 2>&1 &&
esp read-flash 0 ALL "$P/flash-current.bin" > "$P/read-flash.log" 2>&1 &&
cmp -s "$F/flash-current.bin" "$P/flash-current.bin" &&
echo SAFETY-READ-EQUALS-ROLLBACK-POINT &&
rgate &&
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG" > "$P/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Wrote|Hash of data verified|Staying" "$P/write-flash.log"
```

- *Expect:* the folder path, `SAFETY-READ-EQUALS-ROLLBACK-POINT`, `rgate: rollback image …, bound for phase rehearsal (standalone layout)`, `GATE-OK`, `WRITE-COMPLETED`, "Wrote 8388608 bytes … at 0x00000000", "Hash of data verified.", "Staying in bootloader."
- **No `SAFETY-READ-…` line** means the safety read failed or differs from `F`. Nothing was written; take a new checkpoint before deciding anything.
- **No `GATE-OK`:** nothing was written. If `rgate` names the recovery session (another source or phase, or none), check the binding ([recovery session](#recovery-session)); don't rebind without approval.
- The write prints nothing while it runs (attempt 2: about 23 s for 8 MiB). **Don't interrupt it or unplug the device**; wait for the summary.

**7c. Post-restore verification (read-only, before booting).** Its first line names the restored source as the restore did, and the restore's folder: for Stage 7, `RB` is `P0`'s folder, `RBIMG=flash.bin`, and `RESTORE_DIR_NAME` the folder's name (the last part of the path) that 7b printed; after an [emergency rollback](#emergency-rollback-write), the folder, image name and folder that block selected and printed. Unedited placeholders stop the block before it touches the device. This block is for a **standalone** source (`P0`, `P1`); a Launcher-layout source (`O1`) uses its Launcher variant below.

```sh
umask 077 && RB=SELECT_SOURCE_FOLDER && RBIMG=SELECT_IMAGE_NAME && EP="$BK/RESTORE_DIR_NAME" && IMG="$RB/$RBIMG" &&
[ -f "$IMG" ] && [ -s "$RB/mac.txt" ] && (cd "$RB" && shasum -a 256 -c SHA256SUMS) &&
grep -q '^Hash of data verified' "$EP/write-flash.log" && [ "$IMG" -ef "$(jq -r .image "$EP/session-now.json")" ] && [ "$(jq -r .image_sha256 "$EP/session-now.json")" = "$(shasum -a 256 < "$IMG" | cut -d ' ' -f 1)" ] &&
RV="$BK/$(date +%Y%m%d-%H%M%S)-postrestore" && mkdir -m 700 "$RV" && echo "$RV" && [ "$(find "$BK" -maxdepth 1 -name '*-postrestore' | sort | tail -n 1)" = "$RV" ] && echo NEWEST-RESTORE-VERIFICATION && echo "$EP" > "$RV/restore-folder.txt" && macrec "$RV/mac.txt" && cmp -s "$RB/mac.txt" "$RV/mac.txt" && security_ok "$RV/security.txt" && esp verify-flash 0x0 "$IMG" && esp read-flash 0 ALL "$RV/flash-current.bin" && esp verify-flash 0x0 "$RV/flash-current.bin" && cmp "$IMG" "$RV/flash-current.bin" && cardlab image verify "$RV/flash-current.bin" --identity-source "$IMG" --identity-source-partition spiffs > "$RV/verify.json" && cardlab image compare "$IMG" "$RV/flash-current.bin" > "$RV/compare.json" && echo RESTORE-OK | tee "$RV/restore-ok.txt"
```

- *Expect:* the source's `…: OK` lines, the folder path, `NEWEST-RESTORE-VERIFICATION`, two `Verification successful (digest matched)` lines, `PASS identity_matches_source`, `compare` passing, and `RESTORE-OK` (also in `$RV/restore-ok.txt`, written only when every step before it passed).
- **Before it touches the device** it ties the check to the restore that ran: the source's `SHA256SUMS` still verifies; the restore's write log shows esptool's verified write; and the image is the file the restore's recorded session bound (`session-now.json`, which `rgate` wrote in that folder), with the bound SHA-256. So the image checked is the image written, as it was then. The restore's folder is recorded in `$RV/restore-folder.txt`.
- **Its new folder must be the newest `…-postrestore` folder** (`NEWEST-RESTORE-VERIFICATION`, as 8a's attempts, RT.50), also before the device. A run whose clock is behind an existing 7c folder's name stops there ([folder names and the clock](#emergency-rollback-write)).
- That establishes the **exact restoration, before anything boots:** the same device with security off, the whole flash verifying against the image, and a fresh read **byte-identical** to it (`cmp`; byte equality is the criterion, `verify-flash` compares digests). The identity file is compared with the restored image's own (`--identity-source "$IMG"`): the bound snapshot's identity in its own layout, not a fixed expectation of `P1`'s.
- **No `RESTORE-OK`: don't boot.** Keep the device in download mode and report ([if something goes wrong](#if-something-goes-wrong)).

**7c, Launcher variant (a Launcher-layout source such as `O1`; read-only, before booting).** The same first line and checks, with the layout's roles: `mcdata` is the resident holding the identity, `spiffs` the guest's LittleFS.

```sh
umask 077 && RB=SELECT_SOURCE_FOLDER && RBIMG=SELECT_IMAGE_NAME && EP="$BK/RESTORE_DIR_NAME" && IMG="$RB/$RBIMG" &&
[ -f "$IMG" ] && [ -s "$RB/mac.txt" ] && (cd "$RB" && shasum -a 256 -c SHA256SUMS) &&
grep -q '^Hash of data verified' "$EP/write-flash.log" && [ "$IMG" -ef "$(jq -r .image "$EP/session-now.json")" ] && [ "$(jq -r .image_sha256 "$EP/session-now.json")" = "$(shasum -a 256 < "$IMG" | cut -d ' ' -f 1)" ] &&
RV="$BK/$(date +%Y%m%d-%H%M%S)-postrestore" && mkdir -m 700 "$RV" && echo "$RV" && [ "$(find "$BK" -maxdepth 1 -name '*-postrestore' | sort | tail -n 1)" = "$RV" ] && echo NEWEST-RESTORE-VERIFICATION && echo "$EP" > "$RV/restore-folder.txt" && macrec "$RV/mac.txt" && cmp -s "$RB/mac.txt" "$RV/mac.txt" && security_ok "$RV/security.txt" && esp verify-flash 0x0 "$IMG" && esp read-flash 0 ALL "$RV/flash-current.bin" && esp verify-flash 0x0 "$RV/flash-current.bin" && cmp "$IMG" "$RV/flash-current.bin" && cardlab image verify "$RV/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --identity-source "$IMG" --identity-source-partition mcdata > "$RV/verify.json" && cardlab image compare "$IMG" "$RV/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs > "$RV/compare.json" && echo RESTORE-OK | tee "$RV/restore-ok.txt"
```

- *Expect* as for 7c. A role-less `verify` or `compare` fails on this layout ([#44](https://github.com/skwid138/cardputer-lab/issues/44)), so the standalone block can never print `RESTORE-OK` here; and the Launcher variant fails on a standalone image (no `mcdata`). Running the wrong one writes nothing: run the other.
- Nothing has booted, so `compare` keeps strict boot-slot equality (no `--expect-boot-b`).

**7d. Boot and verify [HW].** For a standalone source (Stage 7, or an emergency rollback to `P0` during the rehearsal or to `P1`):
- **Power-cycle** (Cap still removed). *Expect:* standalone MeshCore **without Launcher**, with the **real** My ID, the original contacts, channels and settings, and no onboarding. If onboarding appears, don't complete it; power off and report.
- **Prepare the radio:** switch off and unplug, attach the Cap with an antenna, then power on. Confirm the frequency is inside 902–928 MHz (see [Radio, Cap and antenna](#radio-cap-and-antenna)).
- **Check Bluetooth now, with the Cap fitted:** the companion app connects and synchronises without re-pairing (the restore brings back the original bond).
- **Run the runbook's [verification checklist](meshcore-identity-backup.md#verification-checklist-after-any-restore-or-migration) with the T114:**
  - same My ID;
  - DMs delivered both ways;
  - the private channel works [HW].
- **Then** switch off, unplug, and remove the Cap.

**7d, Launcher variant [HW]** (after 7c's Launcher variant printed `RESTORE-OK`). The restore brings back the snapshot exactly, including its boot selection (MeshCore, launched last before `O1`'s read) and its Bluetooth bonds. Stop conditions are 8d's: onboarding, an unexpected restart, freeze, boot loop, prompt or layout menu means stop interacting, power off at a safe boundary and report.
1. **Power-cycle** (Cap removed). *Expect:* Launcher's start screen, then MeshCore (started automatically after the countdown), with the **real** My ID, no onboarding, and the contacts and channels as of the snapshot. If onboarding appears, don't complete it; power off and report. Power off.
2. **The guest launches:** power on, press Enter at Launcher's start screen, then Bit Pirate's tile → **Launch**. *Expect:* its first screen. Don't use its storage features or the Wi-Fi web terminal, so its partition stays exactly as restored (7e checks that). Power off.
3. **Prepare the radio:** unpowered, attach the Cap with an antenna; power on, press Enter, then MeshCore's tile → **Launch** (Bit Pirate was launched last, so the countdown would start it). Confirm the frequency is inside 902–928 MHz.
4. **Bluetooth, with the Cap fitted.** The bonds are the snapshot's. If the phone paired with the Cardputer again after the snapshot was read, the phone's bond is newer than the restored one: remove the Cardputer from the phone's Bluetooth settings first, then re-pair (as in 8i). *Expect:* the companion app connects and synchronises.
5. **Run the runbook's [verification checklist](meshcore-identity-backup.md#verification-checklist-after-any-restore-or-migration) with the T114**, in full, as in 8i: the real My ID, settings, contact count, the private channel each way, a direct message each way shown as delivered, and no new or duplicate contact after an advert [HW].
6. Switch off, unplug, and remove the Cap. MeshCore was launched last.

**7e. Final restored-state read (read-only).** For a standalone source: download mode; runbook L1 into a new directory, then `cardlab image verify` of the new read with the **real** prefix and `--identity-source "$RB/$RBIMG"`, and `cardlab image compare "$RB/$RBIMG" <new read>`.
- *Expect:* `verify` passes and `compare` **passes**, with `DIFF` only in data partitions: new messages, contacts auto-added from received adverts, and their advert blobs (`/bl/…`). Bootloader, table, apps and the identity file are identical.
- Any other difference: stop and report.
- Attempt 2: only the SPIFFS data partition changed; NVS stayed identical.

**7e, Launcher variant (read-only).** After 7d's Launcher variant; download mode, Cap removed. It separates the two kinds of change: 7c showed the **exact restoration** before boot; this read accounts for the **runtime changes** that booting and 7d's checks may make. Replace `RESTORE_VERIFICATION_DIR_NAME` with the folder 7c's Launcher variant printed:

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && RB=SELECT_SOURCE_FOLDER && RBIMG=SELECT_IMAGE_NAME && IMG="$RB/$RBIMG" && RV="$BK/RESTORE_VERIFICATION_DIR_NAME" &&
[ "$(find "$BK" -maxdepth 1 -name '*-postrestore' | sort | tail -n 1)" = "$RV" ] && [ "$(cat "$RV/restore-ok.txt")" = RESTORE-OK ] && cmp -s "$IMG" "$RV/flash-current.bin" &&
EP="$(find "$BK" -maxdepth 1 -name '*-emergency-restore' | sort | tail -n 1)" && [ "$(cat "$RV/restore-folder.txt")" = "$EP" ] && [ "$RV/flash-current.bin" -nt "$EP/write-flash.log" ] &&
(cd "$RB" && shasum -a 256 -c SHA256SUMS) && [ "$IMG" -ef "$(jq -r .image "$EP/session-now.json")" ] && [ "$(jq -r .image_sha256 "$EP/session-now.json")" = "$(shasum -a 256 < "$IMG" | cut -d ' ' -f 1)" ] &&
RF="$BK/$(date +%Y%m%d-%H%M%S)-restored-final" && mkdir -m 700 "$RF" && echo "$RF" && [ "$(find "$BK" -maxdepth 1 -name '*-restored-final' | sort | tail -n 1)" = "$RF" ] && echo NEWEST-FINAL-READ && echo "$RV" > "$RF/restore-verification.txt" &&
macrec "$RF/mac.txt" && cmp -s "$RB/mac.txt" "$RF/mac.txt" && security_ok "$RF/security.txt" && esp read-flash 0 ALL "$RF/flash-current.bin" && esp verify-flash 0x0 "$RF/flash-current.bin" &&
cardlab image verify "$RF/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --identity-source "$IMG" --identity-source-partition mcdata > "$RF/verify.json" &&
cardlab image compare "$IMG" "$RF/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-boot-b meshco > "$RF/compare.json" &&
jq -r '.regions[] | select(.equal == false) | "DIFF \(.name)"' "$RF/compare.json" > "$RF/accounting.txt" &&
jq -r '.meshcore_files[] | select(.equal == false) | "FILE \(.name) in_image=\(.in_a) in_final=\(.in_b)"' "$RF/compare.json" >> "$RF/accounting.txt" &&
jq -rn --slurpfile a "$RV/verify.json" --slurpfile b "$RF/verify.json" '"FILES image=\([$a[0].data_partitions[] | select(.label == "mcdata") | .files][0]) final=\([$b[0].data_partitions[] | select(.label == "mcdata") | .files][0])"' >> "$RF/accounting.txt" &&
grep -Eq '^FILES image=[0-9]+ final=[0-9]+$' "$RF/accounting.txt" && cat "$RF/accounting.txt" &&
jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:coredump"] == []' "$RF/compare.json" > /dev/null && echo COMPARE-OK &&
cardlab image compare-unallocated "$IMG" "$RF/flash-current.bin" > "$RF/unallocated.json" && echo UNALLOCATED-OK &&
(cd "$RF" && shasum -a 256 flash-current.bin verify.json compare.json unallocated.json accounting.txt restore-verification.txt > SHA256SUMS) && chmod 400 "$RF/flash-current.bin" "$RF/verify.json" "$RF/compare.json" "$RF/unallocated.json" "$RF/accounting.txt" "$RF/restore-verification.txt" &&
jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$RF/compare.json" > /dev/null && echo NO-NEW-COREDUMP
```

- **Replace** `PORT`, `RB` and `RBIMG` as for the restore, and `RESTORE_VERIFICATION_DIR_NAME` with the folder's name (the last part of the path) that 7c's Launcher variant printed.
- *Expect:* the source's `…: OK` lines, the folder path, `NEWEST-FINAL-READ`, `PASS identity_matches_source`, `PASS b_boots_expected_app`, the `DIFF`, `FILE` and `FILES` lines, `COMPARE-OK`, `UNALLOCATED-OK` and `NO-NEW-COREDUMP`.
- **It starts only from the current restore's passed 7c,** and otherwise stops before the device is touched:
  - the folder named is the newest `…-postrestore` folder, its `restore-ok.txt` holds `RESTORE-OK`, and its read is still byte-identical to the image;
  - the restore it recorded is the newest `…-emergency-restore` folder, and 7c's read is newer than that restore's write log, so a later restore without its own 7c can't borrow an earlier one's record;
  - the source's `SHA256SUMS` still verifies, and the image is the file that restore's session bound, with the bound SHA-256;
  - its new folder is the newest `…-restored-final` folder (`NEWEST-FINAL-READ`, as 8a's attempts, RT.50). A run whose clock is behind an existing final read's name stops there, before the device ([folder names and the clock](#emergency-rollback-write)).
- **What may change after boot:** `mcdata` (messages, contacts from adverts and their `/bl/…` blobs, settings changed during the checklist), `otadata` (the launches) and NVS (Launcher's bookkeeping, bond records, PHY calibration). The bootloader, the table, every app slot and the identity file must be identical to the image, the boot selection MeshCore's, and every unallocated byte unchanged. **The guest's `spiffs` is not in the allow-list:** it only launched to its first screen. A `coredump` change is recorded, then stops the chain before `NO-NEW-COREDUMP` (*Abnormal behaviour and the `coredump` region*, before 8a).
- The reports are generated, printed and recorded in the chain, as in 8j (RT.51): a report that can't be generated stops it before `COMPARE-OK`, and the evidence is recorded in `$RF/SHA256SUMS` once `COMPARE-OK` and `UNALLOCATED-OK` passed, then made read-only: the read, `verify.json`, `compare.json`, `unallocated.json`, `accounting.txt` and `restore-verification.txt` (the 7c folder it started from), exactly these six. A run interrupted between the two leaves them writable; the review relies on the checksums, not on the file modes, and reads the reports again.
- **Then account for every line** (the agent), as in 8j, into `$RF/accounting-review.txt` (the same line, `: `, its explanation). Then record it (the agent, host only):

  ```sh
  umask 077 && RF="$BK/RESTORED_FINAL_DIR_NAME" &&
  [ "$(find "$BK" -maxdepth 1 -name '*-restored-final' | sort | tail -n 1)" = "$RF" ] && [ ! -e "$RF/restored-state-ok.txt" ] &&
  RV="$(find "$BK" -maxdepth 1 -name '*-postrestore' | sort | tail -n 1)" && [ "$(cat "$RF/restore-verification.txt")" = "$RV" ] && [ "$(cat "$RV/restore-ok.txt")" = RESTORE-OK ] &&
  EP="$(find "$BK" -maxdepth 1 -name '*-emergency-restore' | sort | tail -n 1)" && [ "$(cat "$RV/restore-folder.txt")" = "$EP" ] && [ "$RV/flash-current.bin" -nt "$EP/write-flash.log" ] &&
  python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$RF/SHA256SUMS" flash-current.bin verify.json compare.json unallocated.json accounting.txt restore-verification.txt && [ "$(grep -c '' "$RF/SHA256SUMS")" = 6 ] && (cd "$RF" && shasum -a 256 -c SHA256SUMS) &&
  jq -e '.passed == true and ([.checks[] | select(.name == "identity_matches_source") | .passed] == [true])' "$RF/verify.json" > /dev/null &&
  jq -e --arg a "$(jq -r .image_sha256 "$EP/session-now.json")" --arg b "$(shasum -a 256 < "$RF/flash-current.bin" | cut -d ' ' -f 1)" '.passed == true and .a.sha256 == $a and .b.sha256 == $b and ([.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs"] == [])' "$RF/compare.json" > /dev/null && jq -e '.passed == true' "$RF/unallocated.json" > /dev/null &&
  python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$RF/accounting.txt" "$RF/accounting-review.txt" &&
  (cd "$RF" && shasum -a 256 accounting-review.txt >> SHA256SUMS) && chmod 400 "$RF/accounting-review.txt" "$RF/SHA256SUMS" &&
  echo RESTORED-STATE-OK | tee "$RF/restored-state-ok.txt"
  ```

  - **Replace `RESTORED_FINAL_DIR_NAME`** with the folder's name (the last part of the path) that the final read printed. *Expect:* `…: OK` lines, then `RESTORED-STATE-OK` (also in `$RF/restored-state-ok.txt`, written only when every step before it passed). The review is recorded only when the block ends without an error and `$RF/restored-state-ok.txt` holds `RESTORED-STATE-OK`; the marker on screen alone isn't enough.
  - **It reviews only the current rollback's final read.** It refuses, and records nothing, unless:
    - that folder is the newest `…-restored-final` folder: a newer final read, even a failed one, retires it;
    - the 7c folder it recorded is the newest `…-postrestore` folder and holds `RESTORE-OK`, the restore 7c recorded is the newest `…-emergency-restore` folder, and 7c's read is newer than that restore's write log. So a later restore, 7c or final read that printed its newest-folder line (`NEWEST-ROLLBACK-FOLDER`, `NEWEST-RESTORE-VERIFICATION` or `NEWEST-FINAL-READ`) retires every earlier final read, even if it failed afterwards or wrote nothing, and an earlier success never stands in for it;
    - its `SHA256SUMS` is well formed and lists exactly the read's six files, each once and nothing else, and still verifies: a missing, duplicate or extra entry, or a path or `*` spelling, refuses it;
    - the reports, read again (like O1c): `verify.json` passed with the identity matching the image; the comparison passed between the image the restore bound (the SHA-256 in that restore's `session-now.json`) and this read, with changes only in `mcdata`, `otadata` and NVS (so no `coredump` change); the unallocated comparison passed;
    - every line of `accounting.txt` has an explanation (`UNEXPLAINED …` names one that hasn't).
  - **One review per final read.** It refuses a folder that already holds `restored-state-ok.txt` or whose `SHA256SUMS` already lists a review, whether a run completed or stopped after recording part of it, so a review is never recorded twice.
    - **A refusal that recorded nothing** (the folder's `SHA256SUMS` unchanged and no `restored-state-ok.txt`; for example an `UNEXPLAINED …` line, or a mistyped folder name) may be corrected and the review run again: complete the explanation, or name the folder.
    - **A review that recorded part of itself** (its `SHA256SUMS` already lists `accounting-review.txt`, or the block failed after that, at its `chmod` or `tee`) is a finding: stop and report. Keep the folder as it is; never edit its records or run the review over it again. A new review needs a new 7e read, in a new folder.
  - **The stop rule (as 8a's, RT.50).** These checks see only folders that exist. A restore, 7c or final read that stopped before it printed its newest-folder line made no newer folder, so an earlier one still looks current: it stopped at a precondition, at `mkdir` (a folder of that name exists, from the same second, or couldn't be created), or behind an existing folder's name ([folder names and the clock](#emergency-rollback-write)). After any failed restore, 7c or final read, don't record a review of an earlier read and don't use an earlier `RESTORED-STATE-OK`. Find the cause first. Then:
    - a read-only step (7c, 7e's read) may run again within its own approval (7c's and 7e's reads are each approved separately);
    - **another restore is a new WRITE with its own approval**, never covered by the earlier one.

    Never remove or rename a folder.
  - **What a later attempt costs.** A later restore that printed `NEWEST-ROLLBACK-FOLDER` and then wrote nothing (refused by `rgate`, or a failed safety read), or a 7c run by mistake after the boot, still retires the earlier final read. A 7c after the boot can't print `RESTORE-OK`, and a restore that wrote nothing has no verified write for 7c, so completing the rollback then needs another restore, with its own approval.
- **The rollback to a Launcher-layout source is complete only when all three passed:** 7c's `RESTORE-OK` (the exact restoration), 7d's checks on the device (the owner's observations) and `RESTORED-STATE-OK` (the runtime changes, each explained). Anything else: stop and report.

### Emergency rollback (WRITE)

When the device no longer matches any verified read (onboarding after a write, a boot loop, a guest that overwrote `mcdata`), Stage 7b's equality gate can't pass, by design. Restore with the block below, [owner-operated](#owner-operated-gated-writes): runbook R1's full restore, with this guide's explicit source, image and phase (the runbook's own `RPHASE=restore` is refused while this guide's session is bound). **It is a separate WRITE with its own approval:** never covered by the approval of the step that failed, and never started automatically. The safety read is kept as evidence; nothing in it is restored.

**Select the rollback source, its image and its phase first.** The block's first line names all three, and the block stops until they hold the phase, the source's literal, absolute folder path and the image's file name:
- **rehearsal (Stages 1–7):** `RPHASE=rehearsal`, `RB` = `P0`'s folder and `RBIMG=flash.bin`;
- **real migration, from 8a until the operational binding:** `RPHASE=migration`, `RB` = `P1`'s folder and `RBIMG=flash.bin`. Not `P0`: once 8a binds `P1`, `rgate` refuses `P0` (restoring it would discard everything saved since `P0`). Restoring `P0` then (a historical restore) needs a separately approved `rbind --replaces migration` that binds it first; no gate option skips the binding;
- **after the migration, once `O1` is bound** ([operational recovery point](#operational-recovery-point-o1)): `RPHASE=operational`, `RB` = `O1`'s folder and `RBIMG=flash-current.bin`. Restoring `O1` discards everything since `O1`'s read; that survives only in the restore's safety read. Not `P1`: restoring it would undo the migration, and needs a separately approved `rbind --replaces operational` first.

Show the binding first, read-only ([recovery session](#recovery-session)). The phase, folder and image typed below must be the ones it names (`phase`, `backup_dir`, and the file name of `image`); the block doesn't read them from it.

```sh
umask 077 && RPHASE=SELECT_PHASE && RB=SELECT_SOURCE_FOLDER && RBIMG=SELECT_IMAGE_NAME &&
{ [ "$RPHASE" = rehearsal ] || [ "$RPHASE" = migration ] || [ "$RPHASE" = operational ]; } &&
{ [ "$RBIMG" = flash.bin ] || [ "$RBIMG" = flash-current.bin ]; } &&
[ "${RB#/}" != "$RB" ] && [ -f "$RB/$RBIMG" ] && [ -s "$RB/mac.txt" ] && [ -f "$RB/SHA256SUMS" ] &&
python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$RB/SHA256SUMS" "$RBIMG" &&
B="$RB" && IMG="$B/$RBIMG" &&
P="$BK/$(date +%Y%m%d-%H%M%S)-emergency-restore" && mkdir -m 700 "$P" && echo "$P" && [ "$(find "$BK" -maxdepth 1 -name '*-emergency-restore' | sort | tail -n 1)" = "$P" ] && echo NEWEST-ROLLBACK-FOLDER &&
echo "$B" > "$P/rollback-source.txt" && echo "$RPHASE" > "$P/rollback-phase.txt" && echo "$RBIMG" > "$P/rollback-image.txt" &&
echo "ROLLBACK-SOURCE $B IMAGE $RBIMG PHASE $RPHASE" &&
(cd "$B" && shasum -a 256 -c SHA256SUMS) > "$P/rollback-sha256sums-check.txt" 2>&1 &&
esp read-flash 0 ALL "$P/flash-current.bin" > "$P/read-flash.log" 2>&1 &&
rgate &&
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG" > "$P/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Wrote|Hash of data verified|Staying" "$P/write-flash.log"
```

- *Expect:* the folder path, `NEWEST-ROLLBACK-FOLDER`, `ROLLBACK-SOURCE` with the selected folder, image and phase (also recorded in `rollback-source.txt`, `rollback-image.txt` and `rollback-phase.txt`), `rgate: rollback image …, bound for phase … (standalone layout)` or `(launcher layout)`, `GATE-OK`, `WRITE-COMPLETED`, and esptool's verified-write lines.
- **Fails closed before any device access,** before it creates a folder:
  - a phase other than `rehearsal`, `migration` or `operational`, including the unedited placeholder;
  - an image name other than exactly `flash.bin` or `flash-current.bin`, including the unedited placeholder, any path (`./flash.bin`, `sub/flash.bin`, `/…/flash.bin`) and any other file;
  - a relative or unedited `RB`, or a folder without that image, `mac.txt` and `SHA256SUMS`;
  - **a `SHA256SUMS` that doesn't list the image exactly once, in a well-formed file.** Every line must be 64 lower-case hex digits, two spaces and a plain file name (no path, no binary-mode `*`, no other spacing or line ending), and exactly one line's name must equal `RBIMG`, compared as a string, never as a pattern. A missing entry, a duplicate (even with the same digest), a path or `*` spelling of the same file, or any malformed line stops the block. A line differing only in letter case names another file for cardlab and the check; on the Mac's case-insensitive volume `shasum -c` then checks the same file again, which is harmless. cardlab takes the first line that names the image, with or without a path or a `*`, and `shasum -c` checks every line; requiring exactly one well-formed entry keeps both on the same digest.
  
  `RPHASE`, `RB` and `RBIMG` are set on the block's own first line, so they never inherit values left in the shell by an earlier step.
- **Fails closed after it creates its folder, still before any device access:** a folder that isn't the newest `…-emergency-restore` folder (no `NEWEST-ROLLBACK-FOLDER`; as 8a's attempts, RT.50).
- **Folder names and the clock.** The rollback's folders (this block's, the twin's, 7c's and 7e's) are named by the host's local clock (`date`), and 7c and 7e use the newest of each kind to find the current rollback. So each of these blocks refuses, before the device, a new folder that doesn't sort after every existing folder of its kind: a clock set behind (by hand, a time-zone change, or the end of daylight saving time) stops the block instead of leaving an earlier folder looking current. That folder stays, empty; nothing was written. Correct the clock if it is wrong. If an existing folder's name is ahead of the correct local time, stop and ask the owner. Never remove or rename a folder.
- **Fails closed before any write:** a source, image or phase other than the bound one (for example `P1` with `RPHASE=migration` while `O1` is bound for `operational`, `R4`'s folder, or `flash.bin` named where the session binds `flash-current.bin`), an image whose SHA-256 differs from the bound one, or a missing or invalid session, stops `rgate` before its device checks. The safety read already taken is kept as evidence. Then its usual checks against the selected source ([Stage 1](#stage-1-install-launcher-write)): this device, security off, a complete safety read that matches the flash, and an image that verifies with the session's layout context.
- **Checkpoint folders** (`C`, `F`, `R1`–`R4`, `R6`) hold `flash-current.bin`, and the block now accepts that name, but `rgate` accepts a folder only when the session binds it, with its layout context. This guide binds one Launcher-layout read, `O1`, after it has been validated and accepted ([operational recovery point](#operational-recovery-point-o1)); `R4` and the other checkpoints stay unbound.
- **Gate-only twin (read-only).** The agent runs it first, with the same first line, and it is also the hardware check of a new binding (`O1`'s, below). It is the block above up to `rgate`, with no write, plus one **offline pre-check** before any folder or device access: the typed phase, folder and image, and the source's MAC record, must be the ones the session binds, compared read-only with `jq`, with the image's SHA-256 equal to the bound one. A stale selection then stops with nothing created and the device untouched, so that refusal can be shown even before the device is connected; a selection that passes goes on to the safety read and `rgate`, which need the device. Its folder is named `…-rollback-gate-only`, not `…-emergency-restore`. `rgate`'s own checks stay authoritative; the pre-check only makes the refusal earlier. The emergency block itself keeps its order: its session check is `rgate`'s, after the safety read.

  ```sh
  umask 077 && RPHASE=SELECT_PHASE && RB=SELECT_SOURCE_FOLDER && RBIMG=SELECT_IMAGE_NAME &&
  { [ "$RPHASE" = rehearsal ] || [ "$RPHASE" = migration ] || [ "$RPHASE" = operational ]; } &&
  { [ "$RBIMG" = flash.bin ] || [ "$RBIMG" = flash-current.bin ]; } &&
  [ "${RB#/}" != "$RB" ] && [ -f "$RB/$RBIMG" ] && [ -s "$RB/mac.txt" ] && [ -f "$RB/SHA256SUMS" ] &&
  python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$RB/SHA256SUMS" "$RBIMG" &&
  SESSION="$BK/recovery-session.json" && [ "$(jq -r .phase "$SESSION")" = "$RPHASE" ] && [ "$RB" -ef "$(jq -r .backup_dir "$SESSION")" ] && [ "$RB/$RBIMG" -ef "$(jq -r .image "$SESSION")" ] && [ "$(jq -r .image_sha256 "$SESSION")" = "$(shasum -a 256 < "$RB/$RBIMG" | cut -d ' ' -f 1)" ] && [ "$(jq -r .device_mac "$SESSION")" = "$(cat "$RB/mac.txt")" ] && echo SESSION-MATCHES-SELECTION &&
  B="$RB" && IMG="$B/$RBIMG" &&
  P="$BK/$(date +%Y%m%d-%H%M%S)-rollback-gate-only" && mkdir -m 700 "$P" && echo "$P" && [ "$(find "$BK" -maxdepth 1 -name '*-rollback-gate-only' | sort | tail -n 1)" = "$P" ] && echo NEWEST-ROLLBACK-FOLDER &&
  echo "$B" > "$P/rollback-source.txt" && echo "$RPHASE" > "$P/rollback-phase.txt" && echo "$RBIMG" > "$P/rollback-image.txt" &&
  echo "ROLLBACK-SOURCE $B IMAGE $RBIMG PHASE $RPHASE" &&
  (cd "$B" && shasum -a 256 -c SHA256SUMS) > "$P/rollback-sha256sums-check.txt" 2>&1 &&
  esp read-flash 0 ALL "$P/flash-current.bin" > "$P/read-flash.log" 2>&1 &&
  rgate
  ```

  - *Expect:* `SESSION-MATCHES-SELECTION`, the folder path (`…-rollback-gate-only`), `NEWEST-ROLLBACK-FOLDER` (the newest `…-rollback-gate-only` folder, as the emergency block's own check), `ROLLBACK-SOURCE …`, `rgate: rollback image …, bound for phase …` and `GATE-OK`. It writes nothing; its folder keeps the safety read and `rgate`'s records, with no `write-flash.log`.
  - **No `SESSION-MATCHES-SELECTION`:** the typed selection isn't the bound one (or there is no session). No folder was created and nothing touched the device. Compare with the binding (read-only, [recovery session](#recovery-session)) and fix the typed values; never rebind to make it pass.
  - The pre-check compares folders and images by file identity (`-ef`), as `rgate` does, and reads the session only to compare it with the typed values, never to supply them.
- **Then, before anything boots,** 7c with the same `RB` and `RBIMG` and this block's folder (its Launcher variant for a Launcher-layout source such as `O1`), then 7d's boot checks and 7e's final read (their Launcher variants likewise). The rollback has succeeded only when 7c prints `RESTORE-OK` ([below](#if-something-goes-wrong)); for a Launcher-layout source it is complete only when all three have passed: 7c's `RESTORE-OK`, 7d's checks and 7e's `RESTORED-STATE-OK`.
- **Approvals after the write:** the rollback's approval covers the write only. 7c's and 7e's reads are each approved separately, and 7d's checks on the device need one owner approval for the whole step, as 8i's do.

## Real migration

**Preconditions:**
- The rehearsal succeeded, including the Stage 7 rollback.
- The disposable hardware session ([#51](https://github.com/skwid138/cardputer-lab/issues/51)) passed. The owner accepted S1–S7 on 2026-12-08, with these limits:
  - **S3 with exactly the resident build 8e3 will deploy** (its `firmware.bin` digest recorded with S3's evidence). If the owner selects the versioned fallback instead, the fallback has passed the equivalent S3 checklist, and that run is the one 8e3's `FWSHA` refers to (R66.2);
  - S5, the sanitation prototype on disposable data. It showed a gated erase and its verification on non-blank filesystem metadata, not the removal of residual private file contents, and not runtime isolation;
  - S6, the mixed-layout rollback. It restored a materially different image, but its application slots were identical before and after, so an application rollback wasn't discriminated;
  - S7, an exact full-image restore before boot, then the real identity, normal standalone operation and two-way LoRa messaging. The phone wasn't connected, so S7 is no fresh Bluetooth check.
- Each binding, write, erase and retry below needs its own approval, and so does each on-device install or partition-table change (8d) and each grouped functional test (8h, 8i). Approvals from the disposable session cover nothing here.
- The cache holds the pinned artifacts in `fw fetch`'s layout (Stage 0 step 2). Check it before 8a:

  ```sh
  umask 077 && echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $LAUNCHER" | shasum -a 256 -c && echo "822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab  $FWCACHE/bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin" | shasum -a 256 -c && echo ARTIFACTS-OK
  ```

  *Expect:* two `…: OK` lines and `ARTIFACTS-OK`. Without them, run Stage 0 step 2 first: 8c and 8e2 read these files mid-migration.

Unless a step says otherwise:
- the Cap is removed and the device powered off;
- the phone's Bluetooth stays off (or the MeshCore app closed) until 8i, so nothing syncs into `mcdata` between checkpoints.

Failures follow [owner-operated gated writes](#owner-operated-gated-writes):
- after a host-side failure, the device stays connected, powered and in download mode;
- after an on-device failure, stop interacting, power off at the next safe boundary (never during an active install, erase or table write), and keep the evidence.

**Approvals on the device** (finding RT.46). Before each approval the agent presents the operation, the flash changes it expects and its stop conditions. A normal boot and read-only observation of the screen within the procedure (such as 8g's first boot) need no approval of their own. No approval covers an unplanned install, table edit, retry, erase, repair or rollback.

**Success records** (finding RT.49): `p1-verified.txt` and `p1-accepted.txt` (8a), `launcher-ok.txt` (8c), `posterase-ok.txt` (8e2) and `deploy-ok.txt` (8e3).
- Each is written only as its block's last step, so a failed or interrupted run never leaves one. Each is written in a folder that the run created new, except `p1-accepted.txt`: it goes into the verification's attempt folder, and only when that folder holds no earlier acceptance and is `P1`'s newest attempt.
- Each consumer checks the record's content, not just that the file exists.
- **Use the folder the latest run printed.** After a failed rerun, an earlier success doesn't count: stop and report.
  - For `P1`'s acceptance this is enforced for every run that makes a newer attempt: the verification makes its attempt folder and confirms it is `P1`'s newest before checking anything, the binding and 8c accept only `P1`'s newest attempt, and its `SHA256SUMS` ties it to `P1`'s image and MAC record and to the review. A run that can't make a newer attempt (a name collision, a folder that can't be created, a clock behind an existing attempt) leaves an earlier attempt as the newest; there the stop rule applies (8a, RT.50).
  - For `E` and `D`, the next gate's safety-read check catches a folder that no longer matches the flash.
  - For `L`, only the content is checked. The agent presents 8c's post-write output with 8d's first approval.
- The records sequence the procedure. They don't replace the device checks, the recovery-session binding or an approval.

**Abnormal behaviour and the `coredump` region** (findings RT.42, RT.44):
- **What the byte comparison shows, and what it doesn't.**
  - A `coredump` difference between two consecutive reads is an unexpected persistent change, possibly a new crash dump. The bytes alone don't establish its cause.
  - An unchanged region is no proof that nothing went wrong. A watchdog reset, a brownout, a hang or another abnormal stop need not write a dump.
  - So the screen counts too: an unexpected restart, freeze, boot loop or crash screen is a finding even when `NO-NEW-COREDUMP` prints.
- **An allow-list entry for `coredump` isn't acceptance.** It lets a checkpoint finish recording the evidence. It doesn't accept the change.
- **A new persistent `coredump` change stops the migration.** Every boot from 8d on is covered by the comparison:
  - 8e compares `coredump` with 8c's post-write read `L`, across all of 8d's boots;
  - from 8e to 8f, the post-erase, post-deploy and post-write checks require every byte outside their range to be unchanged;
  - from 8g on, each comparison stops before `NO-NEW-COREDUMP`.

  Stop, keep both reads, and review the evidence before the next step.
- **Old bytes in the region aren't new.** In this layout, `coredump` (0x160000) starts out holding older bytes; in the disposable session these were old standalone MeshCore code. Only a change between consecutive reads is new.
- **No decoding without a need.** Don't decode the historical Bit Pirate crash (rehearsal attempt 2), and don't install diagnostic tooling unless there is a demonstrated need.

**8a. Take a fresh read, `P1`; verify it, account for it, then bind it.** Four states, each recorded before the next one starts (finding RT.43):
1. **Read** (read-only): a new read of the device, the folder `P1`.
2. **Verified** (read-only, automated): every check passed and every report was generated. `P1-VERIFIED`, recorded in a new attempt folder inside `P1`.
3. **Accepted** (the agent): every reported change is explained in a written review. `P1-ACCEPTED`, recorded in the same attempt folder.
4. **Bound** (the owner, its own approval): `P1` becomes the migration's rollback image. Acceptance is evidence for that decision, not an approval of the binding or of any write.

- **`P1` is a new read of the device as it is now,** taken for this migration. Never designate an older snapshot as `P1` (`P0`, the disposable session's `S0` or its final read, or any other). `P0` and `S0` stay unchanged as history.
- Follow runbook L1 into a new directory, **but skip its step 4 (the boot)**: stay in download mode, so `P1` remains the device's exact state until 8c. That writes `flash.bin`, `SHA256SUMS`, `mac.txt` and `verify.json`, with `macrec`, `security_ok` and `verify-flash` (this device, security off, a complete read that matches the flash).
- **Verify it against the most recent verified read: the disposable session's final restored-state read** (S7, after the real node was restored and booted; call its folder `S7R`). Each run first makes a new attempt folder `Q` inside `P1`, named by UTC time, and confirms that it is `P1`'s newest attempt by the rule the acceptance, the binding and 8c use (`NEWEST-ATTEMPT`). Only then does it check anything, so a run that fails any later check leaves a newer attempt behind (finding RT.50):

  ```sh
  umask 077 && P1="$BK/P1_DIR_NAME" && S7R="$BK/S7_FINAL_READ_DIR_NAME" && Q="$P1/acceptance-$(date -u +%Y%m%d-%H%M%S)" && mkdir -m 700 "$Q" && echo "$Q" &&
  [ "$(find "$P1" -maxdepth 1 -name 'acceptance-*' | sort | tail -n 1)" = "$Q" ] && echo NEWEST-ATTEMPT &&
  (cd "$P1" && shasum -a 256 -c SHA256SUMS) && (cd "$S7R" && shasum -a 256 -c SHA256SUMS) && cmp -s "$S7R/mac.txt" "$P1/mac.txt" &&
  grep -q '^Secure Boot: Disabled$' "$P1/security-info.txt" && grep -q '^Flash Encryption: Disabled$' "$P1/security-info.txt" && [ "$P1/flash.bin" -nt "$S7R/flash-current.bin" ] &&
  cardlab image verify "$P1/flash.bin" --expect-pubkey-prefix XXXXXXXX --identity-source "$S7R/flash-current.bin" --identity-source-partition spiffs > "$Q/verify-vs-s7r.json" &&
  cardlab image compare "$S7R/flash-current.bin" "$P1/flash.bin" > "$Q/compare-s7r.json" &&
  jq -r '.regions[] | select(.equal == false) | "DIFF \(.name)"' "$Q/compare-s7r.json" > "$Q/accounting.txt" &&
  jq -r '.meshcore_files[] | select(.equal == false) | "FILE \(.name) in_s7r=\(.in_a) in_p1=\(.in_b)"' "$Q/compare-s7r.json" >> "$Q/accounting.txt" &&
  jq -rn --slurpfile a "$S7R/verify.json" --slurpfile b "$Q/verify-vs-s7r.json" '"FILES s7r=\([$a[0].data_partitions[] | select(.label == "spiffs") | .files][0]) p1=\([$b[0].data_partitions[] | select(.label == "spiffs") | .files][0])"' >> "$Q/accounting.txt" &&
  grep -Eq '^FILES s7r=[0-9]+ p1=[0-9]+$' "$Q/accounting.txt" && cat "$Q/accounting.txt" &&
  jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:spiffs", "partition:nvs"] == []' "$Q/compare-s7r.json" > /dev/null &&
  cardlab image compare "$P0/flash.bin" "$P1/flash.bin" > "$Q/compare-p0.json" &&
  (cd "$Q" && shasum -a 256 ../flash.bin ../mac.txt verify-vs-s7r.json compare-s7r.json compare-p0.json accounting.txt > SHA256SUMS) &&
  chmod 400 "$Q/verify-vs-s7r.json" "$Q/compare-s7r.json" "$Q/compare-p0.json" "$Q/accounting.txt" &&
  echo P1-VERIFIED | tee "$Q/p1-verified.txt"
  ```

  - **Replace `P1_DIR_NAME`** with 8a's new folder, **`S7_FINAL_READ_DIR_NAME`** with S7's final read, and **`XXXXXXXX`** with the real My ID prefix. Unedited, the block fails closed.
  - *Expect:* the attempt folder's path, `NEWEST-ATTEMPT`, two `…: OK` lines, `PASS identity_matches_source`, `compare` passing twice, the `DIFF`, `FILE` and `FILES` lines, and `P1-VERIFIED` (also in `$Q/p1-verified.txt`). That establishes:
    - the same device, with security off (L1's own record, checked again), and a read newer than `S7R`;
    - the real identity file, byte-identical to `S7R`'s;
    - the standalone layout, with the bootloader, the table and both application slots unchanged; only `spiffs` and `nvs` differ;
    - the comparison with `P0`, kept as history: it must pass (the same bootloader, table, application slots and identity).
  - **The reports are part of the chain.** `accounting.txt` lists every changed region (`DIFF`), every changed file that cardlab knows by name (`FILE`: the identity, contacts, channels, preferences, messages, quick messages and their temporary files) and the file count in each read (`FILES`). If a report can't be generated (a missing field, a count that isn't a number), the chain stops: no `P1-VERIFIED`. The lines are printed before the allow-list check, so a region the allow-list refuses still shows on screen, without counting as verified. If `cardlab image compare` itself fails (for example a code or boot-slot change), the reports don't run: its own `DIFF` lines on screen and `$Q/compare-s7r.json` show what changed.
  - `$Q/SHA256SUMS` lists `P1`'s image and MAC record (`../flash.bin`, `../mac.txt`) with the attempt's evidence, so a later check of it also proves that `P1` hasn't changed since this verification.
  - **No `P1-VERIFIED`: stop and report.** Nothing was written. Keep the attempt folder; a new run makes a new one and never reuses an earlier attempt's records. Don't designate another snapshot as `P1`.
    - **What the check enforces:** a run that prints `NEWEST-ATTEMPT` and then fails leaves the newest attempt without a success record, so the acceptance, the binding and 8c can't fall back on an earlier acceptance.
    - **What it can't:** a run that stops before `NEWEST-ATTEMPT` made no newer attempt. Either no path printed (`mkdir` failed: a folder of that name exists, such as an attempt from the same second, or the folder couldn't be created), or the path printed but the clock is behind an existing attempt's name (that folder stays, empty). Every earlier record is unchanged, and an earlier attempt is still `P1`'s newest, so the acceptance would still accept it, and the binding and 8c would still accept an earlier acceptance. **The stop rule covers this:** after any failed verification run, don't accept an earlier attempt, don't use an earlier acceptance, don't bind and don't go on to 8c. Find the cause (wait for the next second, correct the clock, or fix the folder's permissions), then verify and accept again in a new attempt, within the existing approvals. Never remove or rename an earlier attempt; if an existing attempt's name is ahead of the correct UTC time, stop and ask the owner.
- **Account for every reported line (the agent; nothing is accepted automatically).** Within the limits of cardlab's reporting:
  - Regions: `spiffs` (messages, contacts, channels, preferences and their `/bl/…` blobs) and `nvs` (Bluetooth bonds, if the phone paired since S7) are the legitimate ones.
  - Files: messages, contacts, channels and preferences; a higher count from new contacts' blobs.
  - **`FILE` covers only the files cardlab knows by name.** Other files, such as the `/bl/…` advert blobs, show only through the region's `DIFF` and the file count, and a count can't show that an unnamed existing file is unchanged. The owner accepted this limitation on 2026-12-08 and deferred exhaustive per-file accounting (finding RT.47; revisit if use or a migration finding shows a need): it matters only where resident changes are accepted (here and 8j), not where `mcdata` must stay byte-identical (8e–8h).
  - **Anything else is a finding: stop and present it to the owner.** That includes `otadata`, `coredump` (an unexpected persistent change, possibly a crash dump; see *Abnormal behaviour and the `coredump` region* above), or another named file. Never widen the allow-list, and don't write an explanation for a change that isn't understood.

  The review goes into `$Q/accounting-review.txt`: for each line of `accounting.txt`, the same line, then `: ` and its explanation, for example `DIFF partition:nvs: Bluetooth bond from re-pairing the phone since S7`. Then the agent records the acceptance:

  ```sh
  umask 077 && P1="$BK/P1_DIR_NAME" && Q="$P1/ACCEPTANCE_DIR_NAME" &&
  [ "$(cat "$Q/p1-verified.txt")" = P1-VERIFIED ] && [ ! -e "$Q/p1-accepted.txt" ] &&
  [ "$(find "$P1" -maxdepth 1 -name 'acceptance-*' | sort | tail -n 1)" = "$Q" ] &&
  (cd "$Q" && shasum -a 256 -c SHA256SUMS) &&
  python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$Q/accounting.txt" "$Q/accounting-review.txt" &&
  (cd "$Q" && shasum -a 256 accounting-review.txt >> SHA256SUMS) && chmod 400 "$Q/accounting-review.txt" "$Q/SHA256SUMS" &&
  echo P1-ACCEPTED | tee "$Q/p1-accepted.txt"
  ```

  - **Replace `P1_DIR_NAME`** as in the verification, and **`ACCEPTANCE_DIR_NAME`** with the attempt folder's name (`acceptance-…`) that the verification printed. Unedited, the block fails closed.
  - *Expect:* `…: OK` lines for every listed file, then `P1-ACCEPTED` (also in `$Q/p1-accepted.txt`).
  - It refuses when that attempt holds no `P1-VERIFIED` or is already accepted, when a newer attempt exists in `P1` (even a failed one: a failed rerun that made a newer attempt never falls back on an earlier success; one that made none falls under the stop rule above), when `P1` or the evidence changed since the verification, or when a line has no explanation (`UNEXPLAINED …`). It then writes nothing.
  - **The owner reviews `accounting.txt`, `accounting-review.txt` and the verification's output** before deciding on the binding.
- **Bind `P1` as the migration's rollback image** (the owner, its own approval; host only: it writes `$BK/recovery-session.json` and touches no device). First show the current binding ([recovery session](#recovery-session)), then replace it. The block refuses unless `P1`'s newest attempt holds `P1-ACCEPTED`, its `SHA256SUMS` still verifies, and that list includes the review (`accounting-review.txt`, added only by the acceptance block). It can't see a verification run that made no newer attempt: bind only if no verification run has failed since that acceptance (the stop rule, 8a):

  ```sh
  umask 077 &&
  B="$P1" && IMG="$B/flash.bin" && Q="$P1/ACCEPTANCE_DIR_NAME" &&
  [ "$(cat "$Q/p1-accepted.txt")" = P1-ACCEPTED ] && [ "$(find "$P1" -maxdepth 1 -name 'acceptance-*' | sort | tail -n 1)" = "$Q" ] && (cd "$Q" && shasum -a 256 -c SHA256SUMS) && grep -q '  accounting-review\.txt$' "$Q/SHA256SUMS" &&
  rbind --phase migration --replaces CURRENT_PHASE --standalone &&
  jq '{phase, backup_dir, image, layout}' "$BK/recovery-session.json"
  ```

  - **Replace `ACCEPTANCE_DIR_NAME`** as above, and **`CURRENT_PHASE`** with the phase the current binding names: `rehearsal` if Stage 1a's binding of `P0` is still in place. A different phase means a later binding; find out what it binds before replacing it. The disposable session ended with its `S0` bound for phase `end-state`. If no session is bound at all, delete ` --replaces CURRENT_PHASE`. Left unedited, or naming any other phase, the block refuses and binds nothing.
  - *Expect:* `…: OK` lines, `rbind: replaced the binding for phase …` (when one was bound), `RBIND-OK phase migration: standalone rollback image …/flash.bin`, then the binding naming `P1`.
  - **No `RBIND-OK`: don't assume the previous binding is still in place.** `rbind` moves the previous session into `$BK/recovery-session-history/` before it puts the new one in place. A failure after that move ("no session is bound now") leaves no active binding. Show the session (read-only: the `jq` line above, which fails if there is none) and list the history folder, then report. Don't retry automatically; another attempt is its own approval.
  - It changes which image `rgate` accepts, so the owner approves it as its own step, like every rebinding.
- **From here on `P1` is both the identity source and the rollback image.** `rgate` refuses `P0` and any other phase than `migration`.
- **Stale bytes [?].** Launcher doesn't erase new data partitions or free space. Under the new layout the guest's `spiffs` (0x730000–0x79FFFF) and the free space up to 0x7EFFFF still hold whatever `P1`'s standalone `spiffs` (0x670000–0x7EFFFF) left there. In the rehearsal that region held only SPIFFS block headers, no file contents [HW✓]. If `P1` has identity-bearing pages there, a guest could read them, or a Launcher partition backup could copy them to SD. [8e2](#real-migration) erases that range once, after the layout rebuild and before the real identity is written (owner decision B6, [#50](https://github.com/skwid138/cardputer-lab/issues/50)); its plan lists the block roles found there by address, never contents.
  - *Stage 8 (2026-12-10):* the real device's range held only SPIFFS block headers too: 768 bytes in 192 of its 208 sectors, no file contents [HW✓]. 8e2 erased them. That removed stale metadata; it isn't isolation.

**8b. Extract, pack and verify the real identity** (host only; the owner runs `pack`):

```sh
umask 077 && X="$BK/$(date +%Y%m%d-%H%M%S)-migration-pack" && mkdir -m 700 "$X" && echo "$X" &&
cardlab image extract-spiffs "$P1/flash.bin" --partition spiffs --output "$X/files" &&
cardlab spiffs pack --spiffsgen "$SPIFFSGEN" --from "$X/files" --size 0x70000 --output "$X/mcdata.spiffs.bin" &&
cardlab spiffs verify "$X/mcdata.spiffs.bin" --against "$P1/flash.bin" --partition spiffs --expect-size 0x70000 &&
chmod 400 "$X/mcdata.spiffs.bin" && (cd "$X" && shasum -a 256 mcdata.spiffs.bin > SHA256SUMS) && chmod 400 "$X/SHA256SUMS" &&
echo PACK-OK
```

- *Expect:* `matches_source: true`, `verify` ending with `passed`, then `PACK-OK`.
- The real volume holds more files than the rehearsal's (messages, channels, advert blobs), so check that `pack` succeeds within 0x70000 before going further.
- **The packed volume is private:** it holds the real identity, like `P1`. It stays in `X` (0700) and is never copied elsewhere.
- **Its verified bytes are pinned:** read-only, with its digest in `$X/SHA256SUMS`. 8f checks that digest before `pgate` (which pins it again through the write), and 8f's post-write verification checks it again before comparing the readback.

**8c. Install Launcher (WRITE, needs approval; [owner-operated](#owner-operated-gated-writes)).** Download mode, Cap removed, untouched since 8a. `P1`'s newest acceptance attempt must hold `P1-ACCEPTED`, with its `SHA256SUMS` still verifying and listing the review, as for the binding (replace `ACCEPTANCE_DIR_NAME` the same way), and no verification run may have failed since that acceptance (the stop rule, 8a). The safety read must equal `P1`: if anything was saved after `P1`, the chain stops instead of overwriting it. `P1` must be bound for phase `migration` (8a):

```sh
umask 077 && RPHASE=migration &&
B="$P1" && IMG="$B/flash.bin" && Q="$P1/ACCEPTANCE_DIR_NAME" &&
[ "$(cat "$Q/p1-accepted.txt")" = P1-ACCEPTED ] && [ "$(find "$P1" -maxdepth 1 -name 'acceptance-*' | sort | tail -n 1)" = "$Q" ] && (cd "$Q" && shasum -a 256 -c SHA256SUMS) && grep -q '  accounting-review\.txt$' "$Q/SHA256SUMS" &&
P="$BK/$(date +%Y%m%d-%H%M%S)-stage8c" && mkdir -m 700 "$P" && echo "$P" &&
cp "$LAUNCHER" "$P/launcher.bin" && chmod 400 "$P/launcher.bin" &&
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $P/launcher.bin" | shasum -a 256 -c &&
esp read-flash 0 ALL "$P/flash-current.bin" > "$P/read-flash.log" 2>&1 &&
cmp -s "$P1/flash.bin" "$P/flash-current.bin" &&
echo SAFETY-READ-EQUALS-P1 &&
rgate &&
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $P/launcher.bin" | shasum -a 256 -c &&
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$P/launcher.bin" > "$P/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Flash will be erased|Wrote|Hash of data verified|Staying" "$P/write-flash.log"
```

- *Expect:* the acceptance record's `…: OK` lines, the folder path, `…/launcher.bin: OK`, `SAFETY-READ-EQUALS-P1`, `rgate: rollback image …, bound for phase migration (standalone layout)`, `GATE-OK`, `…/launcher.bin: OK` again (the digest of `$LAUNCHER`'s read-only copy in `$P`, checked at once and after `rgate`; the copy is what is written, as in 1b), `WRITE-COMPLETED`, and esptool's lines: the erased range, then the verified write.
- No `SAFETY-READ-EQUALS-P1` means the safety read failed or the device changed since `P1`: nothing was written. Take a new `P1` (8a), bind it, and repack (8b).
- No `GATE-OK` after a session message (another source or phase, or none): nothing was written. `P1` isn't bound for `migration`; check the binding, and rebind only with approval.

**Launcher's post-write verification (read-only, before any boot, without a reset).** It extends the check that passed in the disposable session's S5 with the device, security, image-length and esptool-log checks. The device is still in download mode, untouched since 8c's write. **Replace `STAGE8C_DIR_NAME`** with the folder 8c printed:

```sh
umask 077 && P="$BK/STAGE8C_DIR_NAME" && L="$BK/$(date +%Y%m%d-%H%M%S)-stage8c-postwrite" &&
[ -s "$P/launcher.bin" ] && [ -s "$P/write-flash.log" ] && cmp -s "$P1/flash.bin" "$P/flash-current.bin" &&
mkdir -m 700 "$L" && echo "$L" && macrec "$L/mac.txt" && cmp -s "$P1/mac.txt" "$L/mac.txt" && security_ok "$L/security.txt" &&
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $P/launcher.bin" | shasum -a 256 -c &&
esp read-flash 0 ALL "$L/flash-current.bin" > "$L/read-flash.log" 2>&1 &&
esp verify-flash 0x0 "$L/flash-current.bin" > "$L/verify-flash.log" 2>&1 &&
python3 -I -c 'import sys; s, v, l, g = (open(p, "rb").read() for p in sys.argv[1:5]); n = len(l); e = (n + 0xFFF) & ~0xFFF; g = g.decode("utf-8", "replace"); print(f"written 0x0-0x{n - 1:x}, erased to 0x{e - 1:x}"); sys.exit(0 if len(s) == len(v) == 0x800000 and f"Flash will be erased from 0x00000000 to 0x{e - 1:08x}" in g and f"Wrote {n} bytes" in g and v[:n] == l and v[n:e] == b"\xff" * (e - n) and v[e:] == s[e:] else 1)' "$P1/flash.bin" "$L/flash-current.bin" "$P/launcher.bin" "$P/write-flash.log" &&
cardlab table show "$L/flash-current.bin" > "$L/table.json" &&
(cd "$L" && shasum -a 256 flash-current.bin > SHA256SUMS) && chmod 400 "$L/flash-current.bin" &&
echo ONLY-LAUNCHER-CHANGED | tee "$L/launcher-ok.txt"
```

- *Expect:*
  - the folder path;
  - `…/launcher.bin: OK`;
  - `written 0x0-0x15d87f, erased to 0x15dfff` (for the pinned 1,431,680-byte file);
  - `ONLY-LAUNCHER-CHANGED`.
- `P` is set literally, and its safety read must equal `P1`, so the esptool log checked is this write's.
- `verify-flash` matches the read to the flash. The check then accounts for esptool's actual boundaries: the erased range and byte count it logged must be exactly the copy's length, rounded up to whole 4 KiB sectors.
- In the read, the copy must be there byte for byte, the rest of its last sector `0xFF`, and every later byte `P1`'s. `P1`'s `spiffs` (0x670000) lies far outside the write.
- `ONLY-LAUNCHER-CHANGED` also goes into `$L/launcher-ok.txt`, written only when every step before it passed. The read is checksummed and read-only; `table.json` holds Launcher's default table.
- **No `ONLY-LAUNCHER-CHANGED`: don't boot.** Keep the device connected, powered and in download mode, keep `P` and `L`, and report. With approval, use the [emergency rollback](#emergency-rollback-write) to `P1`.

**8d. Rebuild the layout on the device** (no host writes, but three on-device flash changes, **each with its own owner approval, in order**; Cap removed, phone Bluetooth off). 8c's `ONLY-LAUNCHER-CHANGED` is a prerequisite, not an approval.
- Before each approval the agent presents the operation, the flash changes it expects and its stop conditions ([approvals on the device](#real-migration)).
- An approval covers only its own step: not a retry, another install, another table edit or a reinstall.
- **Stop conditions in every step:** onboarding completed by mistake, an unexpected restart, freeze or boot loop, a missing expected screen, or any prompt or layout menu not described here. On any of them, stop interacting and follow the on-device failure rule ([owner-operated gated writes](#owner-operated-gated-writes)).
  - **Power off only at a safe boundary.** Never power off during Launcher's install or table write, or during MeshCore's first-boot format of its new data partition, which is an active write. A pause or blank screen right after the first launch may be that format [I]. If it isn't clear whether something is still being written, leave the device as it is and ask.
  - **"Previous backup found. Restore?"** (as in rehearsal attempt 2 E): choose neither option and press nothing, then power off and stop. It offers no Cancel, and both options start writing at once. Nothing has been written while it waits [V `sd_functions.cpp:640-689`].
  - **A layout menu or any other prompt:** choose **Cancel** if it's offered; if not, power off without choosing. Then stop.

Power off, insert the SD card, power on. *Expect:* the Launcher menu [HW].
1. **Approval 1: install the pinned stock MeshCore from SD.** Expected flash changes: Launcher's install (the app and the partition entries it needs) and boot bookkeeping, then the first boot's format of the new data partition and its temporary identity (below). **Boot it once and stop at the onboarding screen. Do not complete onboarding.** Power off at that screen.
   - **That first boot creates and saves a temporary identity before onboarding appears** [V source]:
     - `setup()` formats the new partition (`SPIFFS.begin(true)`);
     - `the_mesh.begin()` finds no identity, so it creates one and saves it (`saveMainIdentity`);
     - only then does the UI start, and it shows onboarding because the new preferences aren't onboarded.

     Sources: zbruceli MeshCore `src/main.cpp:256-273` and `src/ui.cpp:337` @ `a06ed3a`; the MeshCore library it pins, `examples/companion_radio/MyMesh.cpp:948-956` @ `81dbae5`. Step 3's checkpoint establishes on the device that the file exists [HW].
   - **Before onboarding, this firmware neither runs its mesh loop nor enables or advertises Bluetooth** [V source]. It does initialise the BLE stack (`src/main.cpp:281`), but enables the interface only once onboarded (`src/main.cpp:46-48`, called at `:284`), and runs the mesh loop only then (`src/main.cpp:293-298`), all @ `a06ed3a`. With the Cap removed there is no LoRa radio. That is source reading, not a measurement that nothing at all is emitted, so the Cap stays removed and the phone's Bluetooth off.
   - Leaving onboarding unfinished keeps the temporary identity off the mesh.
2. **Approval 2: rename the resident partition and write the table.** Power off. In Launcher's Partition Manager, rename `spiffs` to **`mcdata`**, then **Apply Changes** and confirm "Write table?", exactly as in Stage 3. Launcher writes the partition table (only the label changes) and restarts.
   - Press Enter at "Restart needed". The device then restarts into MeshCore, still at onboarding. **Don't complete it.** Power off.
3. Still under approval 2, verify it read-only: a [checkpoint read](#checkpoint-read-read-only) **without** `--expect-pubkey-prefix XXXXXXXX` (the temporary identity).
   - *Expect:* `CHECKPOINT-OK`. Its `meshcore_identity_present`, `identity_keypair_consistent` and `meshcore_identity_in_resident` checks show that `mcdata` holds one identity file whose keys are consistent.
   - **Keep its folder as `A`, the temporary identity baseline** (`A="$C"`). The disposable session's S5 kept such a baseline too, but it had completed onboarding first. An identity saved while stopped at onboarding hasn't been observed on hardware yet, so this checkpoint is the first evidence [HW].
   - **If the identity checks fail, stop and report.** That would mean the firmware didn't save an identity before onboarding, and the procedure needs a revision. Don't complete onboarding to work around it.

   Then prove that the temporary identity isn't `P1`'s, comparing the two identity files without printing either:

   ```sh
   umask 077 && { cardlab image verify "$A/flash-current.bin" --resident mcdata --resident-size 0x70000 --identity-source "$P1/flash.bin" --identity-source-partition spiffs > "$A/identity-vs-p1.json"; true; } &&
   jq -e '.identity_source.equal == false' "$A/identity-vs-p1.json" > /dev/null && echo TEMPORARY-IDENTITY-NOT-P1
   ```

   - *Expect:* `FAIL identity_matches_source` from `verify` (expected here), then `TEMPORARY-IDENTITY-NOT-P1`.
   - The `jq` test passes only when both identity files were established and differ. A missing or damaged file gives `null`, and the test fails.
   - No `TEMPORARY-IDENTITY-NOT-P1`: stop and report.
   - **Approval 3 is asked for only after `CHECKPOINT-OK` and `TEMPORARY-IDENTITY-NOT-P1`.**
4. **Approval 3: install the pinned Bit Pirate from SD,** as in Stage 4 steps 1–2. Expected: "Installing …", "Writing table", "Setting boot", "Complete", then a restart into it. Boot only to its first screen, then power off at that safe boundary without using storage or the Wi-Fi web terminal. A layout menu (choices like "Use … partition" or "Remove … data") means **Cancel** and stop.

- This is the established layout creation, with the pinned stock MeshCore release from SD. [8e3](#real-migration) later replaces only MeshCore's app slot, `meshco`, with the selected resident build, before the identity transplant.
- **From here until 8f's write, the temporary identity must stay exactly `A`'s.**
  - Each read checks it with `--identity-source "$A/flash-current.bin" --identity-source-partition mcdata`: 8e's read, 8e2's post-erase read and 8e3's post-deploy read.
  - It survives the guest install, the erase and the deployment.
  - Only 8f's write replaces it, deliberately, with `P1`'s.

**8e. Read the rearranged device (read-only):**

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && R2="$BK/$(date +%Y%m%d-%H%M%S)-migration-layout" &&
[ "$(cat "$L/launcher-ok.txt")" = ONLY-LAUNCHER-CHANGED ] && mkdir -m 700 "$R2" && esp read-flash 0 ALL "$R2/flash-current.bin" && esp verify-flash 0x0 "$R2/flash-current.bin" && cardlab table show "$R2/flash-current.bin" > "$R2/table.json" && jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$R2/table.json" && cardlab image verify "$R2/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --identity-source "$A/flash-current.bin" --identity-source-partition mcdata > "$R2/verify.json" && python3 -I -c 'import json, sys; t = [[(p["offset_bytes"], p["size_bytes"]) for p in json.load(open(f))["partitions"] if p["label"] == "coredump"] for f in sys.argv[1:3]]; ok = len(t[0]) == 1 and t[0] == t[1]; o, n = t[0][0] if ok else (0, 0); a, b = (open(f, "rb").read()[o:o + n] for f in sys.argv[3:5]); sys.exit(0 if ok and n > 0 and a == b else 1)' "$L/table.json" "$R2/table.json" "$L/flash-current.bin" "$R2/flash-current.bin" && echo NO-NEW-COREDUMP && echo CHECKPOINT-OK
```

- *Expect:* `PASS identity_matches_source`, `NO-NEW-COREDUMP` and `CHECKPOINT-OK`. `NO-NEW-COREDUMP` here means `coredump` (the same partition in Launcher's default table and in the rebuilt one) is byte-identical to 8c's post-write read `L`: no persistent `coredump` change across 8d's boots. Its bytes are older ones, not a dump. Without it, follow *Abnormal behaviour and the `coredump` region*. `mcdata` is the first and lowest-offset `data/spiffs` entry, size `0x70000`, and holds the temporary identity, unchanged since `A`.
- No prefix check here: this is the temporary identity.
- **`R2` is the original pre-erase read.** It stays the comparison baseline for 8e2, even after an interrupted erase.

**8e2. Erase the reclaimed regions once (WRITE, needs its own approval; [owner-operated](#owner-operated-gated-writes)).** Device untouched since 8e: download mode, Cap removed. The guest's new `spiffs` and the free space above it still hold what `P1`'s `spiffs` and `coredump` left there; Launcher erases neither. This step erases exactly that range, once (owner decision B6, [#50](https://github.com/skwid138/cardputer-lab/issues/50)). It removes stale data; it is not isolation between firmware.
- **Its own approval:** the approvals of 8c, 8e3 and 8f don't cover it, and neither does the disposable prototype's.
- **Why here:** after the layout rebuild and before the guest's first storage use (the guest is still `unformatted`), and **before the real identity is written**, so a mistake can cost only the temporary identity; `P1` still holds the real one.

The agent first runs `egate` on its own (read-only: it writes nothing to the device), with the variables of the block below, and shows the plan:

```sh
jq '{passed, failed: [.checks[] | select(.passed == false) | .name], erase, reclaimed, retained, kept_in_place, guest: .guest.filesystem?, guest_app: .guest_app.label?, guest_artifact: (.guest_artifact? // {} | {sha256, format, app_size}), roles: [.residual[]?.blocks[] | {offset, role, blocks}]}' "$R2/erase-plan.json"
```

- *Expect:*
  - `passed: true`, no `failed` names, and one range: `0x730000`, length `0xd0000`, last `0x7fffff`;
  - three stretches: `spiffs` → `guest spiffs` (0x730000, 0x70000), `spiffs` → `unallocated` (0x7a0000, 0x50000) and `coredump` → `unallocated` (0x7f0000, 0x10000);
  - `retained`: one stretch, 0x670000, length 0xc0000, `spiffs` → `bitpir` (the old node data's first 768 KiB, now under Bit Pirate's app slot);
  - `kept_in_place`: `nvs` and `otadata` (the same partitions in both layouts; neither erased nor verified here);
  - the guest `unformatted`, the guest app `bitpir`, and the guest artifact with `sha256` `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab`, `format` `merged` and `app_size` `0x3df920` (the pinned Bit Pirate v1.8 release file);
  - block roles by address (the rehearsal found SPIFFS block headers there: `source-spiffs`).
- If the plan fails on `reclaimed_bytes_consistent_with_source` (some sector in the range clears bits that `P1` had set: something wrote there; bytes erased since then still pass), `retained_source_data_only_in_guest_app`, `guest_app_holds_artifact` or `retained_source_data_erased_past_artifact` (old node data kept somewhere this step can't account for), or any `guest_artifact_…` check, **stop and report**. Don't change the range by hand.

Then the owner runs:

```sh
umask 077 && RPHASE=migration &&
B="$P1" && IMG="$B/flash.bin" && P="$R2" && RESIDENT=mcdata && RESIDENTSIZE=0x70000 && GUEST=spiffs && GUESTSIZE=0x70000 && ERASEOFF=0x730000 && ERASELEN=0xd0000 &&
GUESTAPP=bitpir && GUESTFW="$FWCACHE/bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin" && GUESTFWSHA=822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab &&
W="$BK/$(date +%Y%m%d-%H%M%S)-stage8e2-erase" && mkdir -m 700 "$W" &&
egate &&
esp erase-region "$(cat "$P/erase-offset.txt")" "$(cat "$P/erase-length.txt")" > "$W/erase-region.log" 2>&1 &&
echo ERASE-COMPLETED &&
grep -hE "Erasing flash memory region|erased successfully|Staying" "$W/erase-region.log"
```

- *Expect:*
  - `egate: erasing 0x730000-0x7fffff (0xd0000 bytes): spiffs to guest spiffs, spiffs to unallocated, coredump to unallocated`;
  - `EGATE-OK erase 0x730000 length 0xd0000`;
  - `ERASE-COMPLETED`;
  - "Erasing flash memory region…", "Flash memory region erased successfully in … seconds." and "Staying in bootloader." [V esptool 5.7.0 `erase_region` messages; the last line as for every `--after no-reset` command].
- **What `egate` checks first.** Every check reads the flash as it is now; none can show what happened to it in between. **That the guest hasn't used its storage is established by the procedure:** Bit Pirate was powered off at its first screen (8d), and the device is untouched since the pre-erase read (8e). The checks only support that.
  - every `rgate` check: this device (its MAC equal to the backup's and the session's), security off, `R2` still matches the flash, and `P1` is the session's standalone rollback image for phase `migration`, verifies, and is unchanged after the device checks;
  - `GUESTFW` copied read-only into `R2` as `erase-artifact.bin`; the plan and every later check use that copy, whose digest must be `GUESTFWSHA`;
  - the plan, on files only (`P1`, `R2`'s read and the copy):
    - valid partition tables;
    - `P1` standalone;
    - the Launcher layout holds exactly `mcdata` and the guest `spiffs` (stated sizes) and otherwise only apps and `nvs`/`otadata`/`phy`/`coredump`;
    - the guest's data partition shows no filesystem signature;
    - every sector in the range is consistent with `P1`'s bytes: every bit `P1` set is still set (bytes erased since then pass, bytes written usually don't);
    - the old node data the new layout keeps lies only in `bitpir`, which starts with exactly the app Launcher installs from the pinned file, and every byte past that app in the kept stretch is `0xFF`;
    - the range is 4 KiB aligned and clear of the bootloader, the table and every partition but the guest's data partition;
  - the plan is exactly `ERASEOFF`/`ERASELEN`, for `bitpir` and `GUESTFWSHA`;
  - after the device checks, the plan must be the same file, and is proven again against `P1`, `R2` and the copy as they are then. Only then are its digest, `ERASEOFF` and `ERASELEN` recorded for the erase.
- **The erase prints nothing while it runs. Don't interrupt it or unplug the device;** wait for the summary. An interrupted erase leaves the range partly erased (see below).
- **Never `erase-flash`, never `--force`.** No `EGATE-OK` means nothing was erased.
- **Run `egate` and this block on its gate folder (`R2`, or `R2R` for an approved retry) only until the erase has run, never afterwards**, not even the agent's gate-only run. A new run first sets aside the erase's recorded range (into the folder's `gate-history/`) and then refuses at `verify-flash`. It erases nothing more, but `echeck` can then no longer check the erase (`holds no passed egate run`); see [If something goes wrong](#if-something-goes-wrong).
- **Evidence:** `egate`'s records (`erase-plan.json` and its digest, `erase-artifact.bin`, `erase-offset.txt`, `erase-length.txt`) stay in `R2` (its `P`), the erase log in `W`.

**Post-erase verification (read-only, before any boot):**

```sh
umask 077 && E="$BK/$(date +%Y%m%d-%H%M%S)-stage8e2-posterase" &&
P="$R2" && IMG="$P1/flash.bin" && RESIDENT=mcdata && RESIDENTSIZE=0x70000 && GUEST=spiffs && GUESTSIZE=0x70000 &&
GUESTAPP=bitpir && GUESTFW="$FWCACHE/bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin" && GUESTFWSHA=822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab &&
mkdir -m 700 "$E" && echo "$E" && macrec "$E/mac.txt" && cmp -s "$P1/mac.txt" "$E/mac.txt" && security_ok "$E/security.txt" && esp read-flash 0 ALL "$E/flash-current.bin" && esp verify-flash 0x0 "$E/flash-current.bin" && python3 -I -c 'import sys; a, b = (open(p, "rb").read() for p in sys.argv[1:3]); s = 0x730000; sys.exit(0 if len(a) == len(b) == 0x800000 and a[:s] == b[:s] else 1)' "$R2/flash-current.bin" "$E/flash-current.bin" && echo OUTSIDE-RANGE-EQUALS-R2 && echeck "$E/flash-current.bin" && cardlab image verify "$E/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem erased --identity-source "$A/flash-current.bin" --identity-source-partition mcdata > "$E/verify.json" && cardlab image compare-unallocated "$R2/flash-current.bin" "$E/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$E/unallocated.json" && echo POSTERASE-OK | tee "$E/posterase-ok.txt"
```

- *Expect:* `Verification successful (digest matched)`, `OUTSIDE-RANGE-EQUALS-R2`, `ECHECK-OK 0x730000 length 0xd0000 is erased; every other byte is unchanged`, `PASS identity_matches_source` (still `A`'s temporary identity), `compare-unallocated` ending with `passed` (the free tail now `0xFF`, nothing else outside the partitions changed), the folder path, `POSTERASE-OK`.
- `P` is the folder of the `egate` run that erased: `R2`, or `R2R` after an approved retry (below). `OUTSIDE-RANGE-EQUALS-R2` and `compare-unallocated` always use the original `R2`. `OUTSIDE-RANGE-EQUALS-R2` is a byte comparison of everything below 0x730000 (the range runs to the end of flash), independent of `echeck`. It runs before `echeck`, so it is on record even when an interrupted erase stops `echeck`.
- `POSTERASE-OK` also goes into `$E/posterase-ok.txt`, written only when every step before it passed. 8e3 and 8f require that record in `E`, so they can't run on a read whose erase wasn't verified.
- That proves the range is all `0xFF` and every other byte equals `R2`, for the very plan, guest app, firmware copy and kept stretches `egate` recorded; the resident still holds `A`'s temporary identity (`identity_matches_source`), and the guest reads `erased`.
- **`E` is now the device's exact state and replaces `R2` from here on.** Don't boot anything before 8e3's deploy and 8f's write are verified.
- **If `ECHECK-OK` is missing, don't boot.** Keep the device connected, powered and in download mode. Keep `R2`, this `E` and all their evidence unchanged. List the failing checks: `jq -r '.checks[] | select(.passed == false) | .name' "$P/erase-check.json"`.
  - **If the only failing check is `range_0_erased`** (an interrupted or short erase) and `OUTSIDE-RANGE-EQUALS-R2` printed, two independent checks show that nothing outside the range changed: `echeck` and the byte comparison with the original `R2`. Any proposed retry (finding RT.40) must:
    1. **keep the original baseline.** `R2`, the first `E` and their evidence stay as they are. The retry's pre-erase read goes into a new folder and never replaces `R2`;
    2. **take a fresh verified checkpoint,** `R2R`, and compare it with `R2` outside the range. If the device left download mode, re-enter it (hold G0 while connecting USB). **If it booted normally (any app ran), stop and report:** a boot invalidates the controlled no-boot procedure even when the flash looks unchanged, so the checkpoint and preflight evidence must be re-established before a new approval is asked for.

       ```sh
       umask 077 && R2R="$BK/$(date +%Y%m%d-%H%M%S)-migration-layout-retry" && mkdir -m 700 "$R2R" && echo "$R2R" && macrec "$R2R/mac.txt" && cmp -s "$P1/mac.txt" "$R2R/mac.txt" && security_ok "$R2R/security.txt" && esp read-flash 0 ALL "$R2R/flash-current.bin" && esp verify-flash 0x0 "$R2R/flash-current.bin" && python3 -I -c 'import sys; a, b = (open(p, "rb").read() for p in sys.argv[1:3]); s = 0x730000; sys.exit(0 if len(a) == len(b) == 0x800000 and a[:s] == b[:s] else 1)' "$R2/flash-current.bin" "$R2R/flash-current.bin" && echo OUTSIDE-RANGE-EQUALS-R2 && cardlab image verify "$R2R/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --identity-source "$A/flash-current.bin" --identity-source-partition mcdata > "$R2R/verify.json" && echo CHECKPOINT-OK
       ```

       *Expect:* the folder path, `OUTSIDE-RANGE-EQUALS-R2`, `PASS identity_matches_source` and `CHECKPOINT-OK`.
    3. **repeat the applicable preflight:** the agent's gate-only `egate` run with `P="$R2R"`. The plan is the same range; a partly erased guest still plans;
    4. **get a new explicit owner approval.** Then the owner runs 8e2's block with `P="$R2R"` in place of `P="$R2"`.

    After the retry, the post-erase block runs with `P="$R2R"`, so `echeck` checks against what the interrupted erase left. Its `OUTSIDE-RANGE-EQUALS-R2` and `compare-unallocated` still compare with the original `R2`: a replacement read never hides the original baseline.
  - **If anything outside the range changed** (`unchanged_before_range_0`, `unchanged_after_ranges`, or no `OUTSIDE-RANGE-EQUALS-R2`), stop. With approval, use the [emergency rollback](#emergency-rollback-write) to `P1`.
  - Nothing is retried, reset, restored or rolled back automatically.

**8e3. Deploy the selected resident MeshCore build into `meshco` (WRITE, needs its own approval; [owner-operated](#owner-operated-gated-writes)).** Device untouched since 8e2's post-erase read `E`: download mode, Cap removed. 8d installed the stock release from SD, as the established layout creation does. This step replaces only its app slot, `meshco` (`ota_0`, 0x170000, size 0x170000), with **the exact build that passed the disposable session's S3** (owner finding R59.2). It runs before the real identity is transplanted, so the identity's first boot is on the deployed build.
- **Which build.** The target is `0.5.0-lab.1+8f9fc03b`, whose `firmware.bin` is `e9763c66bdcf958db8ffe1a91d7275cff729db43d4ab09cd2547bcfc6376879c`. The fallback is `0.5.0-lab.1+12750f77` (`2208722eea7b206829c1ff6004d2431991f4a97b88e50e7617fb9290c9666608`), deployed only if the owner selects it and it passed the equivalent S3 checklist; see [pinned artifacts](#pinned-artifacts).
  - `BUILD` is that build's private folder, as an absolute path. `FWSHA` is the `firmware.bin` digest S3 validated.
  - Both are literal in the block, and the unedited placeholders fail closed.
  - The block refuses unless the folder's `SHA256SUMS` verifies and its provenance (`build-info.json`) is a recipe build with `"deployment_candidate": true` whose `firmware.bin` has exactly `FWSHA`.
- **Ordering and binding.**
  - After 8e2, so the erase was planned and verified on the layout exactly as Launcher created it.
  - Before 8f, so the transplant's safety read already holds the deployed build.
  - `fgate` makes every `rgate` check against `P1`, bound for `migration` (8a). Nothing is rebound.
  - The block stops before `fgate` unless `E`'s `posterase-ok.txt` holds `POSTERASE-OK`.
- **Its own approval:** 8c's, 8e2's and 8f's don't cover it.
- **No new installation mechanism:** nothing is installed from SD for this; Launcher's own install (8d) stays the stock procedure.

The agent first runs the block up to and including `fgate`, dropping `fgate`'s trailing `&&` and the three lines after it: the checks and `fgate` on their own, which write nothing to the device (their evidence folder `W` stays as a record). Then the owner runs:

```sh
umask 077 && RPHASE=migration &&
B="$P1" && IMG="$B/flash.bin" && P="$E" &&
BUILD=SELECTED_BUILD_FOLDER && FW="$BUILD/firmware.bin" && FWSHA=SELECTED_FIRMWARE_SHA256 &&
SLOT=meshco && SLOTSUB=ota_0 && SLOTOFF=0x170000 && SLOTSIZE=0x170000 &&
[ "$(cat "$P/posterase-ok.txt")" = POSTERASE-OK ] && [ "${BUILD#/}" != "$BUILD" ] &&
W="$BK/$(date +%Y%m%d-%H%M%S)-stage8e3-deploy" && mkdir -m 700 "$W" && echo "$BUILD" > "$W/build-folder.txt" &&
cp "$BUILD/build-info.json" "$BUILD/SHA256SUMS" "$W/" &&
(cd "$BUILD" && shasum -a 256 -c SHA256SUMS) > "$W/build-sha256sums-check.txt" 2>&1 &&
jq -e --arg sha "$FWSHA" '.mode == "recipe" and .deployment_candidate == true and .artifacts["firmware.bin"].sha256 == $sha' "$BUILD/build-info.json" > /dev/null &&
echo DEPLOYMENT-CANDIDATE-OK &&
fgate &&
esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "$(cat "$P/slot-offset.txt")" "$P/slot-artifact.bin" > "$W/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Flash will be erased|Wrote|Hash of data verified|Staying" "$W/write-flash.log"
```

- *Expect:*
  - `DEPLOYMENT-CANDIDATE-OK`;
  - `fgate: … bytes at 0x170000, erasing 0x170000-… in meshco`;
  - `FGATE-OK meshco at 0x170000`;
  - `WRITE-COMPLETED`, and esptool's lines, its erase range matching `fgate`'s.
- **What `fgate` checks first:**
  - every `rgate` check (this device, security off, `E` still matches the flash, `P1` bound and unchanged);
  - `FW` copied read-only into `E` as `slot-artifact.bin`;
  - on files, `cardlab slot plan` checks that `meshco` is exactly the stated `ota_0` partition, that the copy is one valid ESP32-S3 app image with digest `FWSHA`, and that the sectors the write erases lie inside `meshco`, clear of the bootloader, the table and every other partition;
  - after the device checks, the plan, the copy and `E`'s read must be unchanged, and the plan is proven again.
  
  The write is the checked copy, never `$FW`.
- **Never add `--diff-with` or `--trust-flash-content`. Don't reset or boot before the post-deploy check.**
- **Evidence:** `fgate`'s records (`slot-plan.json` and its digest, `slot-artifact.bin`, `slot-offset.txt`) stay in `E` (its `P`). The build folder's path, a copy of its `build-info.json` and `SHA256SUMS`, the checksum result and the write log stay in `W`.
- **Run `fgate` and this block on `E` only until the write has run, never afterwards**, not even the agent's gate-only run. A new run first sets aside the write's records (into `$E/gate-history/`) and then refuses at `verify-flash`. It writes nothing more, but `fcheck` can then no longer check the write (`holds no passed fgate run`); see [If something goes wrong](#if-something-goes-wrong).

**Post-deploy verification (read-only, before any boot, without a reset):**

```sh
umask 077 && D="$BK/$(date +%Y%m%d-%H%M%S)-stage8e3-postdeploy" &&
P="$E" && FW="$P/slot-artifact.bin" && FWSHA="$(jq -r .artifact.sha256 "$P/slot-plan.json")" && [ -n "$FWSHA" ] && [ "$FWSHA" != null ] &&
SLOT=meshco && SLOTSUB=ota_0 && SLOTOFF=0x170000 && SLOTSIZE=0x170000 &&
mkdir -m 700 "$D" && macrec "$D/mac.txt" && cmp -s "$P1/mac.txt" "$D/mac.txt" && security_ok "$D/security.txt" && esp read-flash 0 ALL "$D/flash-current.bin" && esp verify-flash 0x0 "$D/flash-current.bin" && fcheck "$D/flash-current.bin" && cardlab image verify "$D/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem erased --identity-source "$A/flash-current.bin" --identity-source-partition mcdata > "$D/verify.json" && cardlab image compare-unallocated "$E/flash-current.bin" "$D/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$D/unallocated.json" && echo "$D" && echo DEPLOY-OK | tee "$D/deploy-ok.txt"
```

- *Expect:*
  - `Verification successful (digest matched)`;
  - `FCHECK-OK meshco holds the artifact; every other byte is unchanged`;
  - `PASS identity_matches_source` (still `A`'s temporary identity);
  - `verify` and `compare-unallocated` ending with `passed`;
  - the folder path;
  - `DEPLOY-OK`.
- That proves the slot holds exactly the checked copy, the rest of the erased sectors are `0xFF`, and every other byte equals `E`, including the erased free tail. `DEPLOY-OK` also goes into `$D/deploy-ok.txt`, written only when every step before it passed.
- `FW` and `FWSHA` here are `fgate`'s own records in `E`: the checked copy, and the digest its plan proved equal to the block's literal `FWSHA`. Nothing is typed again, so a typo can't look like a bad flash.
- **`D` is the checkpoint before the identity transplant, and replaces `E` from here on.** Don't boot anything before 8f's write is verified.
  - There is no default smoke boot of the deployed build before the transplant (owner decision 2026-12-04). S3 has already booted that exact binary on disposable data, and 8g is its first boot on this device.
- **If `FCHECK-OK` is missing, don't boot.** Keep `E` and `D`, and report.
  - First read `$E/slot-check.log`. A `usage:` line there means the check itself couldn't run, not that the flash is wrong; report it before anything else.
  - Otherwise list the failing checks: `jq -r '.checks[] | select(.passed == false) | .name' "$E/slot-check.json"`.
  - With approval, use the [emergency rollback](#emergency-rollback-write) to `P1`; the migration then restarts from 8c. A retry of 8e3 on a partly written slot isn't documented here.

**8f. Write the real identity (WRITE, needs approval; [owner-operated](#owner-operated-gated-writes)).** Device untouched since 8e3; the agent's read-only `pgate` passes first. Its safety read is 8e3's post-deploy read `D`, which matches the flash (`E` no longer does). The block stops before `pgate` unless `E`'s `posterase-ok.txt` holds `POSTERASE-OK` and `D`'s `deploy-ok.txt` holds `DEPLOY-OK`, the records that 8e2's erase and 8e3's deploy were verified:

```sh
umask 077 && RPHASE=migration &&
B="$P1" && P="$D" && SRC="$P1/flash.bin" && SRCPART=spiffs && PART=mcdata && PARTSIZE=0x70000 && VOL="$X/mcdata.spiffs.bin" &&
[ "$(cat "$E/posterase-ok.txt")" = POSTERASE-OK ] && [ "$(cat "$P/deploy-ok.txt")" = DEPLOY-OK ] &&
W="$BK/$(date +%Y%m%d-%H%M%S)-stage8f-write" && mkdir -m 700 "$W" &&
(cd "$X" && shasum -a 256 -c SHA256SUMS) > "$W/volume-sha256sums-check.txt" 2>&1 &&
pgate &&
[ "$(cat "$P/part-offset.txt")" = "0x2e0000" ] &&
esp write-flash "$(cat "$P/part-offset.txt")" "$VOL" > "$W/write-flash.log" 2>&1 &&
echo WRITE-COMPLETED &&
grep -hE "Wrote|Hash of data verified|Staying" "$W/write-flash.log"
```

**Source binding:** in the migration, `SRC` must be `$B/flash.bin`: the checksum-verified `P1` read whose `mac.txt` matches the connected device, **and the rollback image that the recovery session binds for phase `migration`** ([8a](#real-migration)'s binding). `BK` comes from the session setup; `RPHASE` is set literally on the block's first line.
- **Before the device is touched,** `pgate` makes `rgate`'s session check: the session is valid, for phase `migration`, and binds exactly `P1` (folder and image, by file identity) **as a standalone image**, this device, and `P1`'s SHA-256; and `SRCPART` is `spiffs`, the standalone layout's node-data partition. A missing session, another phase, `P0` (or any other backup of this device), a Launcher-layout binding, another source partition, or a `P1` changed since binding stops the block; nothing is written.
- **During and after the device checks,** the connected device's MAC must equal the session's (not only the backup's `mac.txt`), and at the end the recorded session (`session-now.json`) must be unchanged, `P1` still the bound file with the bound SHA-256, and `D` and the volume unchanged since before them.
- No other device's backup, no other file, and no unbound backup can be written. There is no option to skip the session; another source needs its own approved `rbind`.

**The volume is the one 8b verified:** the block stops before `pgate` unless `$X/SHA256SUMS` (8b) still matches it, and `pgate` then pins its digest through the write.

**Evidence:** `pgate`'s records stay in `D` (its `P`), the write log and the volume's checksum result in `W`. The agent's gate-only run and this run are both kept: the second moves the first's records into `D/gate-history/` ([owner-operated gated writes](#owner-operated-gated-writes)).

Then the post-write verification (read-only, before any boot). The guest hasn't stored anything yet, so there is no `--guest-filesystem` or `--guest-sha256`. Replace `XXXXXXXX` with the **real** prefix:

```sh
umask 077 && VOL="$X/mcdata.spiffs.bin" && V="$BK/$(date +%Y%m%d-%H%M%S)-stage8f-postwrite" &&
mkdir -m 700 "$V" && (cd "$X" && shasum -a 256 -c SHA256SUMS) && esp verify-flash 0x2e0000 "$VOL" && esp read-flash 0 ALL "$V/flash-current.bin" && esp verify-flash 0x0 "$V/flash-current.bin" && cardlab image verify "$V/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --expect-pubkey-prefix XXXXXXXX --identity-source "$P1/flash.bin" --identity-source-partition spiffs > "$V/verify.json" && cardlab spiffs verify "$VOL" --against "$P1/flash.bin" --partition spiffs --expect-size 0x70000 > "$V/spiffs-verify.json" && python3 -I -c 'import sys; a, b, v = (open(p, "rb").read() for p in sys.argv[1:4]); s, e = 0x2E0000, 0x350000; sys.exit(0 if a[:s] == b[:s] and a[e:] == b[e:] and b[s:e] == v else 1)' "$D/flash-current.bin" "$V/flash-current.bin" "$VOL" && cardlab image compare-unallocated "$D/flash-current.bin" "$V/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$V/unallocated.json" && echo POSTWRITE-OK
```

- *Expect:* `mcdata.spiffs.bin: OK` (the volume still has 8b's digest), two `Verification successful (digest matched)` lines, `PASS identity_matches_source`, `compare-unallocated` ending with `passed`, and `POSTWRITE-OK`: `mcdata` holds exactly the volume made from `P1`, its identity file is byte-identical to `P1`'s, and nothing outside it changed since `D` (the deployed build in `meshco` and the erased free tail included).
- On any failure, don't boot; report the failing check names (`jq -r '.checks[] | select(.passed == false) | .name' "$V/verify.json"`). A `FAIL identity_matches_source: …` detail names only labels, counts and sizes.

**8g. Check the identity without radio, then take a read.**
- Power-cycle (Cap removed), press **Enter** at Launcher's start screen (otherwise it starts the selected app, Bit Pirate), then MeshCore's tile → **Launch**. *Expect:* the **real** My ID, the inbox, and no onboarding, on the deployed build: its Settings → Firmware screen shows that build's lab version (only the on-device version carries it; the phone app keeps showing the release's) [HW].
  - **Look only at the inbox list and Settings → Firmware.** Don't open a conversation or change a setting. Opening one marks its messages read and saves `/msgs` (`src/ui_screens.cpp:451-457` @ `a06ed3a`) [V source]. That would change `mcdata` and stop the checkpoint below as a finding.
  - Power off.
- Then, in download mode, a checkpoint read with roles, compared with `V`, 8f's verified pre-boot state after the transplant:

  ```sh
  umask 077 && PORT=/dev/cu.usbmodemXXXX && R3="$BK/$(date +%Y%m%d-%H%M%S)-migrated" &&
  mkdir -m 700 "$R3" && echo "$R3" && macrec "$R3/mac.txt" && cmp -s "$P1/mac.txt" "$R3/mac.txt" && security_ok "$R3/security.txt" && esp read-flash 0 ALL "$R3/flash-current.bin" && esp verify-flash 0x0 "$R3/flash-current.bin" && cardlab image verify "$R3/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem erased --expect-pubkey-prefix XXXXXXXX --identity-source "$P1/flash.bin" --identity-source-partition spiffs > "$R3/verify.json" && cardlab image compare "$V/flash-current.bin" "$R3/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --expect-boot-b meshco > "$R3/compare.json" && cardlab image compare-unallocated "$V/flash-current.bin" "$R3/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$R3/unallocated.json" && jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:otadata", "partition:nvs", "partition:coredump"] == []' "$R3/compare.json" > /dev/null && echo COMPARE-OK && jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$R3/compare.json" > /dev/null && echo NO-NEW-COREDUMP && echo CHECKPOINT-OK
  jq -r '.checks[] | select(.passed == false) | .name' "$R3/verify.json"
  jq -r '.regions[] | select(.equal == false) | "DIFF \(.name)"' "$R3/compare.json"
  jq -r '.meshcore_files[] | select(.equal == false) | "FILE \(.name) in_v=\(.in_a) in_r3=\(.in_b)"' "$R3/compare.json"
  ```

- **Replace `XXXXXXXX`** with the real My ID prefix. *Expect:*
  - `PASS identity_matches_source`: the identity file is byte-identical to `P1`'s;
  - `PASS b_boots_expected_app` and `compare` passing: the boot selection is MeshCore's; the bootloader, the table and every application slot are unchanged since `V`; and the identity is identical;
  - `--guest-filesystem erased` passing: the guest's partition is still entirely `0xFF`;
  - `compare-unallocated` ending with `passed`: the unallocated tail is still erased;
  - `COMPARE-OK`, `NO-NEW-COREDUMP` and `CHECKPOINT-OK`;
  - no names from the first unchained line; `DIFF` lines for `otadata` and `nvs` only (Launcher's `last_app`, its Bluetooth owner tag, PHY calibration); no `FILE` lines.
- **Every resident change is accounted for individually.** `mcdata` isn't in the allow-list, so `COMPARE-OK` requires it byte-identical to `V`, which also makes every file in it identical. If it differs, the `DIFF` line shows the region and the `FILE` lines name the changed files cardlab knows (identity, contacts, channels, preferences, messages, quick messages); other files, such as `/bl/…` blobs, show only through the region.
  - No change in `mcdata` is expected at this boot [I]. In rehearsal attempt 2, MeshCore's boot from a packed volume wrote nothing to it.
  - But the deployed build hasn't run on this repacked real filesystem before, so a successful boot alone doesn't establish that the data was preserved.
- **`R3` is the verified post-migration state and the baseline for 8h,** but only when all of this passes. Without `COMPARE-OK` (for example any change in `mcdata`, or in the guest), stop and report it as a finding. Don't start 8h, and don't widen an allow-list to make it pass. Without `NO-NEW-COREDUMP`, follow *Abnormal behaviour and the `coredump` region* (before 8a).
- **The full-image rollback image stays `P1`**, bound for `migration` (8a), for the rest of the migration. `R3` and the later checkpoints are never bound. A Launcher-layout read becomes an `rgate` image only through the [operational recovery point](#operational-recovery-point-o1) after 8j: a fresh read, validated against `R4` and accepted, then bound with its Launcher context as its own approved step.

**8h. Save, switch and reload guest data (Cap removed; one owner approval for the whole step).** The guest's first storage use beside the real identity, as in Stage 4 steps 4–8. The agent presents the step before the approval: the intentional profile save, the switches and the reload, with their checkpoints and stop conditions. The approval covers that test activity only, not an unplanned install, table edit, retry, erase, repair or rollback. Each read is a [checkpoint read](#checkpoint-read-read-only) with the real prefix and `--identity-source "$P1/flash.bin" --identity-source-partition spiffs`. Each `compare` passes the roles and the app launched last ([comparing reads](#checkpoint-read-read-only)); the labels are the ones the table listing shows (`meshco` and `bitpir` in the rehearsal). A wrong label fails closed.
1. **Save:** power on, press Enter, Bit Pirate's tile → Launch, and **save a disposable profile** (no real Wi-Fi or other credentials). This formats its own LittleFS `spiffs`. Note the profile's name. Power off.
2. **Saved-guest read:** add `--guest spiffs --guest-size 0x70000 --guest-filesystem littlefs`.
   - *Expect:* `PASS identity_matches_source` and `CHECKPOINT-OK`. Record its guest digest (`jq -r .guest.sha256 "$C/verify.json"`): it is the **guest digest reference**, taken right after the last intentional guest storage operation (step 1's save; R59.4). Every later Stage 8 checkpoint passes it as `--guest-sha256`. Keep the folder as `S` (`S="$C"`).
   - Compare it with `R3`. Bit Pirate was launched last, and `R3`'s guest held no filesystem yet, so no `--guest-filesystem`:

     ```sh
     umask 077 && cardlab image compare "$R3/flash-current.bin" "$S/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --expect-boot-b bitpir > "$S/compare.json" && jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:spiffs", "partition:otadata", "partition:nvs", "partition:coredump"] == []' "$S/compare.json" > /dev/null && echo COMPARE-OK && cardlab image compare-unallocated "$R3/flash-current.bin" "$S/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$S/unallocated.json" && echo UNALLOCATED-OK && jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$S/compare.json" > /dev/null && echo NO-NEW-COREDUMP
     ```

   - *Expect:* `PASS b_boots_expected_app`, `passed`, `COMPARE-OK`, `UNALLOCATED-OK` and `NO-NEW-COREDUMP`. Step 1's save is the one place Stage 8 accepts a guest change, at its own checkpoint boundary. Its `DIFF` lines may name only the guest's `spiffs`, `otadata` and NVS bookkeeping; the `jq` allow-list enforces that. The allow-list also admits `coredump` so the evidence is recorded, but a `coredump` change stops the chain before `NO-NEW-COREDUMP`: an unexpected persistent change, possibly a crash dump (*Abnormal behaviour and the `coredump` region*, before 8a). **If `partition:mcdata` appears or `COMPARE-OK` is missing, something besides the guest's data changed while only the guest ran: don't boot MeshCore; stop and report** (`jq -r '.checks[] | select(.passed == false) | .name' "$S/compare.json"`).
3. **Switch** MeshCore → Bit Pirate → MeshCore three times, as in Stage 4 step 6: in Bit Pirate, stop at its first screen. *Expect:* the real My ID every time, with no onboarding. Power off.
4. **Post-switch read:** add `--guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST` (step 2's digest).
   - *Expect:* `PASS identity_matches_source` and `CHECKPOINT-OK`: the identity and the guest's saved bytes both survived the switches. If only `guest_unchanged` fails, follow Stage 5's rule. Keep its folder as `T` (`T="$C"`).
   - Compare it with `S`. MeshCore was launched last:

     ```sh
     umask 077 && cardlab image compare "$S/flash-current.bin" "$T/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-boot-b meshco > "$T/compare.json" && jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:otadata", "partition:nvs", "partition:coredump"] == []' "$T/compare.json" > /dev/null && echo COMPARE-OK && cardlab image compare-unallocated "$S/flash-current.bin" "$T/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$T/unallocated.json" && echo UNALLOCATED-OK && jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$T/compare.json" > /dev/null && echo NO-NEW-COREDUMP
     ```

   - *Expect:* `PASS b_boots_expected_app`, `COMPARE-OK`, `UNALLOCATED-OK` and `NO-NEW-COREDUMP`: `otadata` and NVS bookkeeping only. No `NO-NEW-COREDUMP` means a persistent `coredump` change during the switches: stop and review (*Abnormal behaviour and the `coredump` region*). Without the radio MeshCore has nothing new to store; **if `mcdata` or the guest's `spiffs` differs, the allow-list fails: stop and report** (as in 6f).
5. **Reload:** boot Bit Pirate and load the saved profile. *Expect:* it is listed and loads [HW]: the app can still read what the bytes preserve. If it is missing or won't load, power off and report; don't save a new one. If Bit Pirate crashes, restarts or freezes (attempt 2 recorded a core dump here), don't retry: power off at a safe boundary, take step 6's read as evidence, and the migration stops there for review (*Abnormal behaviour and the `coredump` region*). Otherwise power off.
6. **Post-reload read:** add `--guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST` (step 2's digest). Keep its folder as `U` (`U="$C"`).
   - *Expect:* `PASS identity_matches_source` and `CHECKPOINT-OK`. Loading a profile is not an intentional storage operation, so the guest must be byte-identical. **If `guest_unchanged` fails, stop and report it as a finding**, and keep both reads (R59.4).
   - Compare it with `T`. Bit Pirate was launched last:

     ```sh
     umask 077 && cardlab image compare "$T/flash-current.bin" "$U/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-boot-b bitpir > "$U/compare.json" && jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:otadata", "partition:nvs", "partition:coredump"] == []' "$U/compare.json" > /dev/null && echo COMPARE-OK && cardlab image compare-unallocated "$T/flash-current.bin" "$U/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$U/unallocated.json" && echo UNALLOCATED-OK && jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$U/compare.json" > /dev/null && echo NO-NEW-COREDUMP
     ```

   - *Expect:* `PASS b_boots_expected_app`, `COMPARE-OK`, `UNALLOCATED-OK` and `NO-NEW-COREDUMP`: `otadata` and NVS bookkeeping only. `mcdata` and the guest are unchanged. No `NO-NEW-COREDUMP` means a persistent `coredump` change, possibly a dump from Bit Pirate: stop and review (*Abnormal behaviour and the `coredump` region*).

**8i. Prove it on the mesh (one owner approval for the whole step).** The agent presents it before the approval: the radio setup, Bluetooth pairing, the messages and the advert below. The approval covers that test activity only.
- **Prepare the radio:** unpowered, attach the Cap with an antenna; power on, press Enter, launch MeshCore; confirm 902–928 MHz.
- Turn the phone's Bluetooth on. Check Bluetooth with the Cap fitted: the companion app connects and **synchronises**. Re-pair first, because installing Launcher erased the device's bonds (in S1 and in Stage 8 the phone hung on its old bond until it was removed):
  1. on the phone, remove the stale bond for the Cardputer (iOS: Settings → Bluetooth → the device → Forget This Device);
  2. pair again from the companion app, entering the node's Bluetooth PIN;
  3. if the Cardputer shows the connection but the app loads no data, restart the app and refresh its device list (Stage 8i).
- Then run the runbook's [verification checklist](meshcore-identity-backup.md#verification-checklist-after-any-restore-or-migration) with the T114, in full:
  - the real My ID;
  - name, region and radio settings;
  - the contact count;
  - **the private channel** at its index with its name, and one short message each way on it;
  - **a direct message each way**, shown as delivered;
  - no new or duplicate contact after an advert.
- **Earlier evidence:** the disposable session ([#51](https://github.com/skwid138/cardputer-lab/issues/51), S1–S3) already ran MeshCore's radio and Bluetooth as a Launcher resident with disposable identities, including the deployed build in S3. This is the first such check with the real identity, its repacked data and its private channel [HW]. It also confirms the identity on the mesh after the guest's save, switches and reload.
- Then switch off, unplug, and remove the Cap.

**8j. Final verified snapshot (read-only).** After the persistence and mesh tests; download mode, Cap removed:

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && R4="$BK/$(date +%Y%m%d-%H%M%S)-migrated-final" &&
mkdir -m 700 "$R4" && echo "$R4" && macrec "$R4/mac.txt" && cmp -s "$P1/mac.txt" "$R4/mac.txt" && security_ok "$R4/security.txt" && esp read-flash 0 ALL "$R4/flash-current.bin" && esp verify-flash 0x0 "$R4/flash-current.bin" && cardlab image verify "$R4/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --guest-sha256 GUESTDIGEST --expect-pubkey-prefix XXXXXXXX --identity-source "$P1/flash.bin" --identity-source-partition spiffs > "$R4/verify.json" && (cd "$R4" && shasum -a 256 flash-current.bin verify.json > SHA256SUMS) && chmod 400 "$R4/flash-current.bin" && echo CHECKPOINT-OK
jq -r '.checks[] | select(.passed == false) | .name' "$R4/verify.json"
```

- **Replace `XXXXXXXX`** with the real My ID prefix, and **`GUESTDIGEST`** with 8h step 2's digest. *Expect:* `PASS identity_matches_source`, `PASS guest_unchanged`, `CHECKPOINT-OK`, and no names from the last command.
- The guest must be byte-identical across 8i's radio and Bluetooth activity (R59.4). If `guest_unchanged` fails, stop and report it as a finding.
- **Compare it with 8h step 6's read (`U`), and generate the accounting** (finding RT.51, the reporting of 8a). MeshCore was launched last (8i):

  ```sh
  umask 077 && [ ! -e "$R4/compare.json" ] && grep -q '  verify\.json$' "$R4/SHA256SUMS" && (cd "$R4" && shasum -a 256 -c SHA256SUMS) &&
  cardlab image compare "$U/flash-current.bin" "$R4/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-boot-b meshco > "$R4/compare.json" &&
  jq -r '.regions[] | select(.equal == false) | "DIFF \(.name)"' "$R4/compare.json" > "$R4/accounting.txt" &&
  jq -r '.meshcore_files[] | select(.equal == false) | "FILE \(.name) in_u=\(.in_a) in_r4=\(.in_b)"' "$R4/compare.json" >> "$R4/accounting.txt" &&
  jq -rn --slurpfile a "$U/verify.json" --slurpfile b "$R4/verify.json" '"FILES u=\([$a[0].data_partitions[] | select(.label == "mcdata") | .files][0]) r4=\([$b[0].data_partitions[] | select(.label == "mcdata") | .files][0])"' >> "$R4/accounting.txt" &&
  grep -Eq '^FILES u=[0-9]+ r4=[0-9]+$' "$R4/accounting.txt" && cat "$R4/accounting.txt" &&
  jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:coredump"] == []' "$R4/compare.json" > /dev/null && echo COMPARE-OK &&
  cardlab image compare-unallocated "$U/flash-current.bin" "$R4/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$R4/unallocated.json" && echo UNALLOCATED-OK &&
  (cd "$R4" && shasum -a 256 compare.json unallocated.json accounting.txt >> SHA256SUMS) && chmod 400 "$R4/compare.json" "$R4/unallocated.json" "$R4/accounting.txt" &&
  jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$R4/compare.json" > /dev/null && echo NO-NEW-COREDUMP
  ```

  - *Expect:* `…: OK` for `R4`'s image and `verify.json`, `PASS b_boots_expected_app`, the `DIFF`, `FILE` and `FILES` lines, `COMPARE-OK`, `UNALLOCATED-OK` and `NO-NEW-COREDUMP`: bootloader, table and apps unchanged, the identity identical, the guest unchanged, the free tail still erased, no new persistent `coredump` change.
  - **It needs the read's record.** 8j's read writes `R4`'s `SHA256SUMS` (its image and `verify.json`) only after its checks pass, just before `CHECKPOINT-OK`. The comparison requires that list and checks it first, so a failed read's leftover `verify.json` is never compared or reviewed.
  - **The reports are part of the chain, as in 8a.** `$R4/accounting.txt` lists every changed region (`DIFF`), every changed file that cardlab knows by name (`FILE`) and the file count in each read (`FILES`). A report that can't be generated (a missing `regions` or `meshcore_files` list, a missing `verify.json` or count, invalid JSON, a count that isn't a whole number) stops the chain before `COMPARE-OK`. The entries inside the lists are taken as cardlab writes them, as in 8a. An empty `DIFF` or `FILE` list is a valid report; the `FILES` line is always there. The lines are printed before the allow-list check, so a refused region still shows on screen; if `cardlab image compare` itself fails, its own `DIFF` lines on screen and `$R4/compare.json` show what changed. Once `COMPARE-OK` and `UNALLOCATED-OK` passed, the reports are recorded read-only in `$R4/SHA256SUMS`, also when the `coredump` check then stops the chain, so the evidence is kept.
  - **One comparison per `R4`.** Every run writes `compare.json` first, and the block refuses an `R4` that already holds one, so a failed run's output is never overwritten or presented as a later run's. After a failure, stop and report; a new comparison needs a new 8j read.
  - **Then account for every `DIFF`, `FILE` and `FILES` line** (the agent; nothing is accepted automatically). `FILE` names only the files cardlab knows, so the `/bl/…` blobs show only through `mcdata`'s `DIFF` and the file count, and a count can't show that an unnamed existing file is unchanged: the accepted, deferred limitation RT.47, as in 8a.
    - `DIFF` regions: `mcdata`, `otadata` and NVS (including the new bond);
    - `FILE` lines in `mcdata`: the checklist's messages, contacts auto-added from adverts, and any setting changed during the checklist.
      - `/msgs` holds only messages received and those typed on the Cardputer: messages sent from the companion app are never written to the device's log [V source: tree `e34760b` `src/chat_client.cpp:261`, `270`, `315`, `331` are its only writers; MeshCore library `81dbae5` `examples/companion_radio/MyMesh.cpp:1132-1196`, the app's send commands; seen in Stage 8].
      - `FILE /prefs.json` may show only the stored node position (`lat`, `lon`). In the firmware's GPS location mode, a Cap GNSS fix more than about 50 m from the stored position saves a new one; the companion app's set-position command saves one too [V source: tree `e34760b` `src/main.cpp:143-157`; MeshCore library `81dbae5` `examples/companion_radio/MyMesh.cpp:1266-1281`]. Which one ran in Stage 8 isn't established. Check that every other key is unchanged.
    - `FILES`: a higher count in `R4` from the new contacts' `/bl/…` blobs. With no new contact it stays equal (Stage 8).

    The guest's `spiffs` is not in the allow-list. Anything else, a line that can't be explained, or no `COMPARE-OK`, `UNALLOCATED-OK` or `NO-NEW-COREDUMP`, means stop and report. Never widen the allow-list, and don't write an explanation for a change that isn't understood.
  - The review goes into `$R4/accounting-review.txt`, in 8a's format: for each line of `accounting.txt`, the same line, then `: ` and its explanation. Then record it:

    ```sh
    umask 077 && grep -q '  verify\.json$' "$R4/SHA256SUMS" && grep -q '  accounting\.txt$' "$R4/SHA256SUMS" && (cd "$R4" && shasum -a 256 -c SHA256SUMS) &&
    jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$R4/compare.json" > /dev/null &&
    python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$R4/accounting.txt" "$R4/accounting-review.txt" &&
    (cd "$R4" && shasum -a 256 accounting-review.txt >> SHA256SUMS) && chmod 400 "$R4/accounting-review.txt" "$R4/SHA256SUMS" &&
    (cd "$R4" && shasum -a 256 -c SHA256SUMS)
    ```

    - *Expect:* `…: OK` lines, then the same list again ending with `accounting-review.txt: OK`. It refuses when the read or the comparison didn't record its evidence, when `R4`'s evidence changed, when the `coredump` region changed, or when a line has no explanation (`UNEXPLAINED …`), and then records nothing.
    - This records the review; it doesn't accept anything. **The owner reviews `accounting.txt`, `accounting-review.txt` and both blocks' output** before accepting the migration (#5).
- **`R4` is the verified record of the accepted migrated state.** It stays unchanged and unbound; `P1` stays bound as the full-image rollback image until the operational binding below replaces it. The device is used after `R4`, so restoring `R4` would discard that use: the operational recovery point is a fresh read, `O1`, proven against `R4`.

### Operational recovery point (`O1`)

After the migration, `P1` is still the bound rollback image, and restoring it would undo the migration and everything since. The operational recovery point replaces it with **`O1`**: a fresh verified read of the migrated configuration, compared with `R4`, with every difference explained and accepted, then bound for phase `operational` with its Launcher context ([#76](https://github.com/skwid138/cardputer-lab/issues/76)). It keeps the safeguards that protect `P1`: a verified read with its checksum list and MAC record, an explicit binding for a named phase, `rgate`'s device and image checks before any write, and a role-aware verification after a restore (7c–7e's Launcher variants).
- **Approvals, each its own, each only after the revision that added this section (#86) was merged:** the `O1` read (O1a); its comparison, accounting and acceptance (O1b–O1c); the binding's scratch rehearsal (O1d-1); the live binding (O1d-2); the gate-only hardware run (O1e). **No restore is performed to demonstrate the procedure.** The restore itself stays an emergency-only WRITE ([emergency rollback](#emergency-rollback-write)). Its blocks are stub-tested only (`tools/recovery/tests/guide-recovery.bats`) and haven't run on hardware. The underlying `rbind`/`rgate` path restored a disposable Launcher-layout image once, in S6 (private scripts; app slots identical before and after).
- **`BK`, `P1` and `R4` are session variables:** the private script's header sets each to its literal absolute path ([owner-operated gated writes](#owner-operated-gated-writes)); no block below derives them, and `O1` is set literally on each block's first line.
- **`P1` and `R4` stay unchanged:** no block below writes to them. Not every block checks both of their `SHA256SUMS`:
  - O1a checks `P1`'s (`P1`'s image is the identity source, and the device's MAC must equal `P1`'s record), not `R4`'s;
  - O1b checks `R4`'s, which must list `R4`'s recorded review, not `P1`'s;
  - O1c checks neither list: it ties the comparison to `R4`'s image by its SHA-256, computed again, and to `O1`'s;
  - O1d-1's preparation checks neither: only the list of its copy of `O1`. O1d-1's rehearsal and O1d-2 check both lists, with `P1`'s MAC record and the session's `P1` SHA-256;
  - O1e (the gate-only twin) checks neither: it checks `O1`'s list and the session, and `rgate` checks `O1`'s image.
- **Refreshing it** is recommended before significant firmware or layout experiments and after meaningful state changes, each time as its own approved step, not on a schedule. **A refresh isn't implemented here:** the blocks below validate and bind only the first snapshot, against `R4` and replacing `P1`'s `migration` binding, and a later snapshot (validated against the last accepted one, bound with `--replaces operational`) needs its own revision of them (a follow-up, tracked in [#76](https://github.com/skwid138/cardputer-lab/issues/76)).

**Preconditions (the owner):** MeshCore launched last, so `otadata` selects `meshco`; then the device powered off, the Cap removed, and the device connected in download mode on one serial port.

**O1a. Read and verify (read-only, the agent).** Into a new folder named by UTC time:

```sh
umask 077 && PORT=/dev/cu.usbmodemXXXX && PREFIX=XXXXXXXX && printf '%s\n' "$PREFIX" | grep -Eqx '[0-9A-Fa-f]{8}' && O1="$BK/$(date -u +%Y%m%d-%H%M%S)-operational-snapshot" &&
mkdir -m 700 "$O1" && echo "$O1" && [ "$(find "$BK" -maxdepth 1 -name '*-operational-snapshot' | sort | tail -n 1)" = "$O1" ] && echo NEWEST-SNAPSHOT &&
(cd "$P1" && shasum -a 256 -c SHA256SUMS) && macrec "$O1/mac.txt" && cmp -s "$P1/mac.txt" "$O1/mac.txt" && security_ok "$O1/security.txt" && esp read-flash 0 ALL "$O1/flash-current.bin" && esp verify-flash 0x0 "$O1/flash-current.bin" &&
cardlab image verify "$O1/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-pubkey-prefix "$PREFIX" --identity-source "$P1/flash.bin" --identity-source-partition spiffs > "$O1/verify.json" &&
(cd "$O1" && shasum -a 256 flash-current.bin verify.json mac.txt > SHA256SUMS) && chmod 400 "$O1/flash-current.bin" "$O1/verify.json" "$O1/mac.txt" && echo CHECKPOINT-OK
jq -r '.checks[] | select(.passed == false) | .name' "$O1/verify.json"
```

- **Replace `XXXXXXXX`** with the real My ID prefix (8 hex digits) and `PORT` with the device's port. Unedited, the prefix stops the block before it creates a folder or touches the device. *Expect:* the folder path, `NEWEST-SNAPSHOT`, `P1`'s `…: OK`, `Verification successful (digest matched)`, `PASS identity_matches_source`, `CHECKPOINT-OK`, and no names from the last line.
- That establishes: the same device (its MAC equal to `P1`'s record) with security off; a complete read that matches the flash; the migrated layout, with `mcdata` the first and lowest-offset SPIFFS partition of 0x70000, Launcher's registry established and no app linking `mcdata`; the guest's `spiffs` holding LittleFS; and the real identity file byte-identical to `P1`'s.
- **No `--guest-sha256`:** the guest may have changed legitimately since `R4` (Bit Pirate used). Its change is accounted for in O1b and explained in O1c, never assumed.
- **Its record:** `SHA256SUMS` (the image, `verify.json`, `mac.txt`) is written only after every check passed, just before `CHECKPOINT-OK`, and the three files become read-only.
- **The boot selection isn't checked here:** O1b's `--expect-boot-b meshco` checks it, and O1b allows one comparison per `O1`. So after `CHECKPOINT-OK`, and before O1b, `jq -r '"\(.boot_selection.status) \(.boot_selection.partition)"' "$O1/verify.json"` must print `otadata meshco`: a valid `otadata` entry selecting `meshco`, as `b_boots_expected_app` requires (`boot_app` alone isn't enough: it also names the bootloader's default fallback). Anything else means the precondition (MeshCore launched last) was missed: stop and report; a new read is a new O1a.
- **Only the newest snapshot counts** (as 8a's attempts, RT.50). Every later block refuses an `O1` that isn't the newest `…-operational-snapshot` in `BK`, so a run that printed `NEWEST-SNAPSHOT` and then failed supersedes every earlier snapshot. A run that stops before `NEWEST-SNAPSHOT` (no path: a folder of that name exists or couldn't be created; or a clock behind an existing snapshot's name) made no newer one: then **don't use an earlier snapshot**.
- **On any failure** (no `CHECKPOINT-OK`, or names from the last line): stop and report. A read writes nothing to the device: keep it connected and in download mode, and don't boot it. The folder stays as evidence. Find the cause and review the failure; **reading again is a new O1a run with its own approval** (an approval never covers a retry), and a private script that refuses existing snapshots needs a revision that expects the failed one. Never move, rename or delete a snapshot folder; if one is named ahead of the correct UTC time, stop and ask the owner.

**O1b. Compare with `R4` and generate the accounting (the agent, host only, read-only).** `O1` was read with MeshCore launched last, hence `--expect-boot-b meshco`:

```sh
umask 077 && O1="$BK/O1_DIR_NAME" &&
[ "$(find "$BK" -maxdepth 1 -name '*-operational-snapshot' | sort | tail -n 1)" = "$O1" ] && [ ! -e "$O1/compare.json" ] &&
grep -q '  verify\.json$' "$O1/SHA256SUMS" && (cd "$O1" && shasum -a 256 -c SHA256SUMS) && grep -q '  accounting-review\.txt$' "$R4/SHA256SUMS" && (cd "$R4" && shasum -a 256 -c SHA256SUMS) &&
cardlab image compare "$R4/flash-current.bin" "$O1/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs --expect-boot-b meshco > "$O1/compare.json" &&
jq -r '.regions[] | select(.equal == false) | "DIFF \(.name)"' "$O1/compare.json" > "$O1/accounting.txt" &&
jq -r '.meshcore_files[] | select(.equal == false) | "FILE \(.name) in_r4=\(.in_a) in_o1=\(.in_b)"' "$O1/compare.json" >> "$O1/accounting.txt" &&
jq -rn --slurpfile a "$R4/verify.json" --slurpfile b "$O1/verify.json" '"FILES r4=\([$a[0].data_partitions[] | select(.label == "mcdata") | .files][0]) o1=\([$b[0].data_partitions[] | select(.label == "mcdata") | .files][0])"' >> "$O1/accounting.txt" &&
grep -Eq '^FILES r4=[0-9]+ o1=[0-9]+$' "$O1/accounting.txt" && cat "$O1/accounting.txt" &&
jq -e '[.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:spiffs", "partition:coredump"] == []' "$O1/compare.json" > /dev/null && echo COMPARE-OK &&
cardlab image compare-unallocated "$R4/flash-current.bin" "$O1/flash-current.bin" --expect-erased 0x730000:0xd0000 > "$O1/unallocated.json" && echo UNALLOCATED-OK &&
(cd "$O1" && shasum -a 256 compare.json unallocated.json accounting.txt >> SHA256SUMS) && chmod 400 "$O1/compare.json" "$O1/unallocated.json" "$O1/accounting.txt" &&
jq -e '[.regions[] | select(.equal == false) | .name] | index("partition:coredump") == null' "$O1/compare.json" > /dev/null && echo NO-NEW-COREDUMP && echo O1-COMPARED | tee "$O1/o1-compared.txt"
```

- **Replace `O1_DIR_NAME`** with the folder's name (the last part of the path O1a printed). *Expect:* `…: OK` lines for `O1` and `R4`, `PASS b_boots_expected_app`, the `DIFF`, `FILE` and `FILES` lines, `COMPARE-OK`, `UNALLOCATED-OK`, `NO-NEW-COREDUMP` and `O1-COMPARED` (also in `$O1/o1-compared.txt`, written only when every step before it passed).
- That establishes, against the accepted state: the bootloader, the table and every app slot unchanged; the identity identical; the boot selection MeshCore's; the guest's filesystem kept; the free tail still erased and nothing else outside the partitions changed; no `coredump` change.
- **It needs both records:** `O1`'s read record (its `SHA256SUMS` with `verify.json`) and `R4`'s recorded review (8j), both still verifying.
- **The allow-list is `mcdata`, `otadata`, `nvs` and the guest's `spiffs`.** It only lets the chain finish recording; it accepts nothing. Every line still needs its explanation (O1c). `coredump` is admitted only so the evidence is recorded; a change stops the chain before `NO-NEW-COREDUMP` and `O1-COMPARED`.
- **The reports are part of the chain, and there is one comparison per `O1`,** as in 8j (RT.51): a report that can't be generated stops it before `COMPARE-OK`, and the block refuses an `O1` that already holds a `compare.json`. After a failed O1b, a new comparison needs a new O1a read, and the failure is a finding for the owner first.
- **Account for every line (the agent; nothing is accepted automatically),** within cardlab's reporting:
  - `DIFF partition:nvs`: Bluetooth bonds, Launcher's bookkeeping (`last_app`, the bond owner tag), PHY calibration, Wi-Fi settings if used;
  - `DIFF partition:otadata`: the launches since `R4`;
  - `DIFF partition:mcdata` and its `FILE` lines: messages (`/msgs`, added or evicted), settings changed (`/prefs.json`, `/prefs`), contacts added from adverts (`/contacts3`, with their `/bl/…` blobs), channels only if they were edited (`/channels2`);
  - `FILES`: the file counts, as in 8j; `FILE` covers only the files cardlab knows (RT.47). The agent may add a private supplemental per-file comparison by name and content that prints no contents, as for `R4`;
  - **`DIFF partition:spiffs` (the guest):** only with the owner's recorded use of Bit Pirate since `R4` (what it saved). Without that record it is a finding.
  - Anything else, or a line that can't be explained: stop and present it to the owner. Never widen the allow-list, and don't write an explanation for a change that isn't understood.

**O1c. Record the review and accept `O1` (the agent, host only).** The review goes into `$O1/accounting-review.txt`, in 8a's format (each line of `accounting.txt`, then `: ` and its explanation). Then:

```sh
umask 077 && O1="$BK/O1_DIR_NAME" &&
[ "$(cat "$O1/o1-compared.txt")" = O1-COMPARED ] && [ ! -e "$O1/o1-accepted.txt" ] && [ "$(grep -cE '  (accounting-review|guest-baseline)\.txt$' "$O1/SHA256SUMS")" = 0 ] &&
[ "$(find "$BK" -maxdepth 1 -name '*-operational-snapshot' | sort | tail -n 1)" = "$O1" ] &&
python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$O1/SHA256SUMS" flash-current.bin verify.json mac.txt compare.json unallocated.json accounting.txt && (cd "$O1" && shasum -a 256 -c SHA256SUMS) &&
jq -e '.passed == true and ([.checks[] | select(.name == "identity_matches_source") | .passed] == [true])' "$O1/verify.json" > /dev/null &&
jq -e --arg a "$(shasum -a 256 < "$R4/flash-current.bin" | cut -d ' ' -f 1)" --arg b "$(shasum -a 256 < "$O1/flash-current.bin" | cut -d ' ' -f 1)" '.passed == true and .a.sha256 == $a and .b.sha256 == $b and ([.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:spiffs"] == [])' "$O1/compare.json" > /dev/null && jq -e '.passed == true' "$O1/unallocated.json" > /dev/null &&
python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$O1/accounting.txt" "$O1/accounting-review.txt" &&
jq -r '.guest.sha256' "$O1/verify.json" > "$O1/guest-baseline.txt" && grep -Eqx '[0-9a-f]{64}' "$O1/guest-baseline.txt" &&
(cd "$O1" && shasum -a 256 accounting-review.txt guest-baseline.txt >> SHA256SUMS) && chmod 400 "$O1/accounting-review.txt" "$O1/guest-baseline.txt" "$O1/SHA256SUMS" &&
echo O1-ACCEPTED | tee "$O1/o1-accepted.txt"
```

- **Replace `O1_DIR_NAME`** as in O1b. *Expect:* `…: OK` lines for every listed file, then `O1-ACCEPTED` (also in `$O1/o1-accepted.txt`).
- **It refuses, and records nothing,** unless: O1b's record holds `O1-COMPARED`; `O1` isn't accepted yet and is still the newest snapshot; its `SHA256SUMS` is well formed, lists each of its evidence files exactly once and still verifies; the comparison passed with changes only in the allowed regions (`coredump` not among them) and the unallocated comparison passed, read again from the reports themselves; and every line of `accounting.txt` has an explanation (`UNEXPLAINED …` names one that hasn't).
- **The new guest baseline:** `guest-baseline.txt` records `O1`'s guest digest (`guest.sha256` from its `verify.json`), checksummed with the review; once `O1` is accepted, it is the guest reference in place of 8h step 2's digest. **No block reads it yet:** passing it as `--guest-sha256` in later checkpoints is a follow-up (tracked in [#76](https://github.com/skwid138/cardputer-lab/issues/76)).
- **The owner reviews `accounting.txt`, `accounting-review.txt` and the output of O1a–O1c** before deciding on the binding. Acceptance is evidence for that decision, not an approval of it.

**O1d. Bind `O1` for phase `operational`: a scratch rehearsal (O1d-1), then the live binding (O1d-2).** Host only: no step touches the device. Each step has its own approval, in that order: O1d-2 is asked for only after O1d-1 has passed and the real binding still names `P1`.

**O1d-1. Scratch rehearsal (the agent, host only, its own approval).** It runs O1d-2's exact chain on private copies, so the live run's checks, `rbind` and post-checks have all run once before the owner's approval. First copy the session and `O1` into a new scratch folder:

```sh
umask 077 && O1="$BK/O1_DIR_NAME" && DRY="$BK/$(date -u +%Y%m%d-%H%M%S)-o1-bind-dryrun" && mkdir -m 700 "$DRY" && echo "$DRY" && cp -p "$BK/recovery-session.json" "$DRY/" && cp -Rp "$O1" "$DRY/" && (cd "$DRY/$(basename "$O1")" && shasum -a 256 -c SHA256SUMS) && echo DRYRUN-READY
```

- *Expect:* the scratch folder's path, `…: OK` lines and `DRYRUN-READY`. The copy's `SHA256SUMS` must verify.

Then the rehearsal, in a subshell. `BK` is the scratch folder only inside it, set literally: **replace `DRY_FOLDER`** with the absolute path the preparation printed. The subshell refuses any `BK` that isn't an absolute `…-o1-bind-dryrun` folder, and the caller's `BK` and `W` stay as they were:

```sh
( W="" && BK=DRY_FOLDER && case "$BK" in /*-o1-bind-dryrun) ;; *) false ;; esac &&
umask 077 && W="" && O1="$BK/O1_DIR_NAME" && B="$O1" && IMG="$B/flash-current.bin" &&
[ "$(cat "$O1/o1-accepted.txt")" = O1-ACCEPTED ] && [ "$(find "$BK" -maxdepth 1 -name '*-operational-snapshot' | sort | tail -n 1)" = "$O1" ] &&
python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$O1/SHA256SUMS" flash-current.bin verify.json mac.txt compare.json unallocated.json accounting.txt accounting-review.txt guest-baseline.txt && (cd "$O1" && shasum -a 256 -c SHA256SUMS) &&
jq -e '.passed == true and ([.checks[] | select(.name == "identity_matches_source") | .passed] == [true])' "$O1/verify.json" > /dev/null &&
jq -e --arg a "$(shasum -a 256 < "$R4/flash-current.bin" | cut -d ' ' -f 1)" --arg b "$(shasum -a 256 < "$O1/flash-current.bin" | cut -d ' ' -f 1)" '.passed == true and .a.sha256 == $a and .b.sha256 == $b and ([.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:spiffs"] == [])' "$O1/compare.json" > /dev/null && jq -e '.passed == true' "$O1/unallocated.json" > /dev/null &&
python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$O1/accounting.txt" "$O1/accounting-review.txt" &&
cmp -s "$P1/mac.txt" "$O1/mac.txt" && (cd "$P1" && shasum -a 256 -c SHA256SUMS) && (cd "$R4" && shasum -a 256 -c SHA256SUMS) &&
jq -e --arg d "$(realpath "$P1")" --arg s "$(shasum -a 256 < "$P1/flash.bin" | cut -d ' ' -f 1)" '.phase == "migration" and .layout == "standalone" and .backup_dir == $d and .image_sha256 == $s' "$BK/recovery-session.json" > /dev/null &&
W="$BK/$(date -u +%Y%m%d-%H%M%S)-o1-bind-operational" && mkdir -m 700 "$W" && echo "$W" && cp "$BK/recovery-session.json" "$W/session-before.json" &&
rbind --phase operational --replaces migration --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs &&
jq -e --arg d "$(realpath "$O1")" --arg i "$(realpath "$IMG")" --arg s "$(shasum -a 256 < "$IMG" | cut -d ' ' -f 1)" --arg m "$(cat "$O1/mac.txt")" '.phase == "operational" and .layout == "launcher" and .backup_dir == $d and .image == $i and .image_sha256 == $s and .device_mac == $m and .resident == "mcdata" and .resident_size == "0x70000" and .guest == "spiffs" and .guest_size == "0x70000" and .guest_filesystem == "littlefs"' "$BK/recovery-session.json" > /dev/null &&
python3 -I -c 'import pathlib, sys; s = pathlib.Path(sys.argv[1]).read_bytes(); h = [str(p) for p in sorted(pathlib.Path(sys.argv[2]).glob("*-migration-*.json")) if p.read_bytes() == s]; [print(x) for x in h]; sys.exit(0 if len(h) == 1 else 1)' "$W/session-before.json" "$BK/recovery-session-history" > "$W/history-file.txt" && cat "$W/history-file.txt" &&
cp "$BK/recovery-session.json" "$W/session-after.json" && chmod 400 "$W/session-before.json" "$W/session-after.json" "$W/history-file.txt" &&
echo O1-BOUND-OPERATIONAL | tee "$W/o1-bound.txt"
[ -f "$W/session-before.json" ] && python3 -I -c 'import pathlib, sys; s = pathlib.Path(sys.argv[1]).read_bytes(); [print("HELD IN " + str(p)) for p in sorted(pathlib.Path(sys.argv[2]).glob("*.json")) if p.read_bytes() == s]' "$W/session-before.json" "$BK/recovery-session-history"
)
```

- **Replace `O1_DIR_NAME`** as in O1b, and `DRY_FOLDER` as above. Everything else is O1d-2's chain, unchanged.
- *Expect:* O1d-2's full output (below), `O1-BOUND-OPERATIONAL` included, with every path inside the scratch folder. Then show the real binding, read-only ([recovery session](#recovery-session)): it must still name `P1` for `migration`, and `$BK/recovery-session-history/` must be unchanged. The scratch folder stays as the rehearsal's record.
- **Why a subshell:** a prefix assignment (`BK=… umask 077 && …`) applies to its first command only, so the rest of the chain would run against the real `BK` and bind live; and `BK=… &&` in the owner's shell would leave `BK` pointing at the scratch folder for every later block.
- **Anything else** (no `DRYRUN-READY`, no `O1-BOUND-OPERATIONAL`, or a changed real binding): stop and report; don't ask for O1d-2's approval.

**O1d-2. The live binding (the owner, its own approval, after O1d-1 passed;** it writes `$BK/recovery-session.json` and moves `P1`'s binding into the history). First show the current binding ([recovery session](#recovery-session)); it must name `P1` for `migration`. Then:

```sh
umask 077 && W="" && O1="$BK/O1_DIR_NAME" && B="$O1" && IMG="$B/flash-current.bin" &&
[ "$(cat "$O1/o1-accepted.txt")" = O1-ACCEPTED ] && [ "$(find "$BK" -maxdepth 1 -name '*-operational-snapshot' | sort | tail -n 1)" = "$O1" ] &&
python3 -I -c 'import re, sys; t = open(sys.argv[1], "rb").read().decode("ascii", "replace"); l = t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"); n = [x[66:] for x in l]; sys.exit(0 if all(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9._-]+", x) for x in l) and all(n.count(f) == 1 for f in sys.argv[2:]) else "SHA256SUMS is malformed, or does not list each required file exactly once")' "$O1/SHA256SUMS" flash-current.bin verify.json mac.txt compare.json unallocated.json accounting.txt accounting-review.txt guest-baseline.txt && (cd "$O1" && shasum -a 256 -c SHA256SUMS) &&
jq -e '.passed == true and ([.checks[] | select(.name == "identity_matches_source") | .passed] == [true])' "$O1/verify.json" > /dev/null &&
jq -e --arg a "$(shasum -a 256 < "$R4/flash-current.bin" | cut -d ' ' -f 1)" --arg b "$(shasum -a 256 < "$O1/flash-current.bin" | cut -d ' ' -f 1)" '.passed == true and .a.sha256 == $a and .b.sha256 == $b and ([.regions[] | select(.equal == false) | .name] - ["partition:mcdata", "partition:otadata", "partition:nvs", "partition:spiffs"] == [])' "$O1/compare.json" > /dev/null && jq -e '.passed == true' "$O1/unallocated.json" > /dev/null &&
python3 -I -c 'import sys; a = open(sys.argv[1]).read().splitlines(); r = open(sys.argv[2]).read().splitlines(); m = [l for l in a if not any(x.startswith(l + ": ") and x[len(l) + 2:].strip() for x in r)]; [print("UNEXPLAINED " + l) for l in m]; sys.exit(0 if a and not m else 1)' "$O1/accounting.txt" "$O1/accounting-review.txt" &&
cmp -s "$P1/mac.txt" "$O1/mac.txt" && (cd "$P1" && shasum -a 256 -c SHA256SUMS) && (cd "$R4" && shasum -a 256 -c SHA256SUMS) &&
jq -e --arg d "$(realpath "$P1")" --arg s "$(shasum -a 256 < "$P1/flash.bin" | cut -d ' ' -f 1)" '.phase == "migration" and .layout == "standalone" and .backup_dir == $d and .image_sha256 == $s' "$BK/recovery-session.json" > /dev/null &&
W="$BK/$(date -u +%Y%m%d-%H%M%S)-o1-bind-operational" && mkdir -m 700 "$W" && echo "$W" && cp "$BK/recovery-session.json" "$W/session-before.json" &&
rbind --phase operational --replaces migration --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs &&
jq -e --arg d "$(realpath "$O1")" --arg i "$(realpath "$IMG")" --arg s "$(shasum -a 256 < "$IMG" | cut -d ' ' -f 1)" --arg m "$(cat "$O1/mac.txt")" '.phase == "operational" and .layout == "launcher" and .backup_dir == $d and .image == $i and .image_sha256 == $s and .device_mac == $m and .resident == "mcdata" and .resident_size == "0x70000" and .guest == "spiffs" and .guest_size == "0x70000" and .guest_filesystem == "littlefs"' "$BK/recovery-session.json" > /dev/null &&
python3 -I -c 'import pathlib, sys; s = pathlib.Path(sys.argv[1]).read_bytes(); h = [str(p) for p in sorted(pathlib.Path(sys.argv[2]).glob("*-migration-*.json")) if p.read_bytes() == s]; [print(x) for x in h]; sys.exit(0 if len(h) == 1 else 1)' "$W/session-before.json" "$BK/recovery-session-history" > "$W/history-file.txt" && cat "$W/history-file.txt" &&
cp "$BK/recovery-session.json" "$W/session-after.json" && chmod 400 "$W/session-before.json" "$W/session-after.json" "$W/history-file.txt" &&
echo O1-BOUND-OPERATIONAL | tee "$W/o1-bound.txt"
[ -f "$W/session-before.json" ] && python3 -I -c 'import pathlib, sys; s = pathlib.Path(sys.argv[1]).read_bytes(); [print("HELD IN " + str(p)) for p in sorted(pathlib.Path(sys.argv[2]).glob("*.json")) if p.read_bytes() == s]' "$W/session-before.json" "$BK/recovery-session-history"
```

- **Replace `O1_DIR_NAME`** as in O1b. *Expect:* `…: OK` lines, the record folder's path, `rbind: replaced the binding for phase migration (…/flash.bin)`, `RBIND-OK phase operational: launcher rollback image …/flash-current.bin`, the history file's path, `O1-BOUND-OPERATIONAL` (also in `$W/o1-bound.txt`), then the last line's `HELD IN …` with that history file again.
- **Nothing is bound unless all of this holds first,** with the reports and the review read again, because checksums alone don't establish acceptance:
  - `O1`'s acceptance record holds `O1-ACCEPTED`, and `O1` is still the newest snapshot (a newer one, even a failed one, means validating that one instead);
  - its `SHA256SUMS` is well formed, lists each of its eight files exactly once (as the emergency rollback will require of its image) and still verifies;
  - the comparison passed with changes only in the allowed regions, no `coredump` change and the unallocated comparison passed; every line of the accounting has an explanation;
  - `O1`'s MAC record equals `P1`'s, `P1` and `R4` are unchanged, and the current session binds `P1` for `migration`, standalone, with `P1`'s SHA-256. The block checks the session against these literal values and never takes a value from it.
- **Then `rbind`** binds `O1` only if its image verifies with this Launcher context and `O1`'s `SHA256SUMS`, and moves `P1`'s binding into `$BK/recovery-session-history/`.
- **After it:** the new session must name `O1`'s folder and image, phase `operational`, the Launcher context, `O1`'s SHA-256 and the same device, and exactly one history file must hold `P1`'s binding byte for byte (`history-file.txt`). The record folder `W` keeps the session before and after, read-only.
- **The binding is done only when the current run prints `O1-BOUND-OPERATIONAL`** (a record never stands in for the current run's output). A rerun after success refuses at the session check: the session no longer binds `P1`.
- **Safe stops: no `O1-BOUND-OPERATIONAL` means stop and report.** Nothing is retried, rebound by hand, moved back or rolled back automatically; each of those is its own approved step.
  - **It stopped before the record folder's path** (a precondition failed): nothing was bound, and `P1` is still bound.
  - **`rbind` refused before it replaced the binding** (no `rbind: replaced …` line): nothing was bound, and `P1` is still bound. `rbind` writes nothing on any of its checks.
  - **`rbind` failed after moving `P1`'s binding** ("cannot put the new session in place; no session is bound now"): there is **no active session**, so every gate refuses and nothing can be written (it fails closed). The last line names the exact history file that holds `P1`'s binding, byte-identical to `$W/session-before.json`. Show the session (read-only; the `jq` line in [recovery session](#recovery-session) fails if there is none) and report that file. Don't copy it back by hand: rebinding is its own approved step.
  - **A post-check failed after `RBIND-OK`:** a new session **is** active, but it isn't verified. Show it read-only and report it with the history file the last line names. Don't use it: run no gate, restore or rebinding against it until the owner decides.

**O1e. Gate-only hardware validation (the agent, read-only, its own approval, after the binding).** Download mode, Cap removed. Run the [emergency rollback](#emergency-rollback-write)'s gate-only twin with `RPHASE=operational`, `RB` = `O1`'s folder and `RBIMG=flash-current.bin`.
- *Expect:* `SESSION-MATCHES-SELECTION`, the folder path, `ROLLBACK-SOURCE … IMAGE flash-current.bin PHASE operational`, `rgate: rollback image …/flash-current.bin, bound for phase operational (launcher layout)` and `GATE-OK`. Nothing is written.
- That shows on the real device: the session binds `O1` for this device and phase; the MAC; security off; a safety read that matches the flash; `O1` verifying with its Launcher context; and the session and image unchanged at the end.
- **The negative cases are covered offline** by the tests, all refused before any write: `RPHASE=migration` with `P1`'s folder, `R4`'s folder, `RBIMG=flash.bin` in `O1`'s folder, an unlisted phase, and a malformed or ambiguous `SHA256SUMS`. The twin's pre-check refuses the stale ones before any folder or device access.
- **Optionally, one refusal on the real session, with no device:** before connecting the device, run the twin once with `RPHASE=migration`, `RB` = `P1`'s folder and `RBIMG=flash.bin`. *Expect:* no `SESSION-MATCHES-SELECTION`, no folder path, and no device access.
- A failure: before the device checks (a session message), fix the typed values; never rebind silently. A device check failing (MAC, security, safety read) or `O1` no longer verifying: stop and report; the binding stays. Rebinding `P1` (`rbind --replaces operational`) is its own approval.

**`O1` is internal flash, not an SD backup.**
- A restore of `O1` writes the 8 MiB flash only: the bootloader, the table, Launcher, MeshCore and its `mcdata`, Bit Pirate and its `spiffs`, NVS (Bluetooth bonds, Launcher's registry) and `otadata`.
- **It neither captures nor restores the SD card,** which Launcher uses for installs and its own files [I]:
  - the firmware files Launcher installs from (`/firmware/<id>/<version>/<asset>`, checked by `cardlab sd status`), needed to reinstall or add an app;
  - Launcher's own files: `/config.conf`, `/downloads` and the partition backups in `/bkp`. `/bkp` holds no verified copy of `mcdata` ([rules while Launcher is installed](#rules-while-launcher-is-installed)) and is not part of this recovery point;
  - anything an app writes to the card.
- **Separate, verified SD backups are a future need,** for a separate future issue, with their own approval and integrity checks. Generalized SD synchronization is out of scope here.

## Acceptance

- **`P1` was a fresh read,** verified against the disposable session's final restored-state read (`P1-VERIFIED`: same device, security off, identity identical, standalone layout, bootloader and application slots unchanged), then accepted after every reported change was explained within cardlab's reporting (`P1-ACCEPTED`), and only then bound with the owner's approval (8a). It was packed exactly into the 0x70000 volume (8b). *Met in Stage 8 (2026-12-10): one attempt; `P1` byte-identical to S7's final read; bound by the owner; `PACK-OK` ([record](../research/m5launcher-stage-8-record.md)).*
- **Launcher's write was verified before its first boot:** the copy byte for byte, the rest of its last sector erased, every later byte `P1`'s (8c, `ONLY-LAUNCHER-CHANGED`). *Met in Stage 8 (2026-12-10).*
- **A temporary identity, proven different from `P1`'s,** held `mcdata` from the layout rebuild until 8f's transplant, unchanged across the guest install, the erase and the deployment (8d–8e3). Each of 8d's three on-device steps had its own approval. *Met in Stage 8 (2026-12-10), with a recorded exception: `TEMPORARY-IDENTITY-NOT-P1` at `A`, and the temporary identity unchanged through `D`. Step 1 had its own approval; steps 2 and 3 were carried out as presented without separate approval wording, which the owner accepted as recorded. Step 1's screen question stays unanswered ([approval record](../research/m5launcher-stage-8-record.md#approval-record)).*
- **The first real boot changed nothing it shouldn't have** (8g): `R3` against `V` with the real identity byte-identical to `P1`'s, MeshCore selected, the bootloader, the table and the application slots unchanged, the guest still erased, the free tail still erased, `mcdata` byte-identical, no abnormal behaviour observed and no persistent `coredump` change detected. *Met in Stage 8 (2026-12-10). The owner also looked at the channel screen, a deviation accepted as recorded; `mcdata` stayed byte-identical.*
- The real identity is intact after the migration (8g: My ID on screen, `R3` with the real prefix) and after the guest's save, three switches and reload (8h step 4's read; 8i on the mesh). Every checkpoint from 8f on passes `identity_matches_source`: the identity file is byte-identical to `P1`'s. *Met in Stage 8 (2026-12-10), from `V` to `R4`.*
- **The deployed resident is the exact build that passed S3:** 8e3 wrote that build's checked copy, from a folder whose provenance says `"deployment_candidate": true`, and `fcheck` proved the slot holds exactly it (`FCHECK-OK`, `DEPLOY-OK`) before the identity transplant. *Met in Stage 8 (2026-12-10).*
- **The guest's data persists:** it saves a profile (8h step 1), and its saved bytes are unchanged after three switches (8h step 4), after the reload (8h step 6) and after 8i's radio and Bluetooth use (8j), all with `--guest-sha256`. The app loads the profile again (8h step 5) [HW]. *Met in Stage 8 (2026-12-10): `guest_unchanged` at `T`, `U` and `R4`, and the profile reloaded. 8h's launches mostly used Launcher's digit keys instead of the tile, a deviation accepted as recorded.*
- The reclaimed flash was erased before the guest's first storage use (once, or repeated after an interrupted erase or a restart from 8c), and verified: the range all `0xFF`, every other byte unchanged (8e2, `ECHECK-OK`), and everything outside the range equal to the original pre-erase read `R2` (`OUTSIDE-RANGE-EQUALS-R2`), even after a retry. Every later checkpoint's `compare-unallocated` passed with `--expect-erased 0x730000:0xd0000`: the free tail stayed erased, and nothing else outside the partitions changed. *Met in Stage 8 (2026-12-10), with one erase and no retry. It removed stale SPIFFS block headers only.*
- The guest's first storage use left `mcdata` unchanged (8h step 2). *Met in Stage 8 (2026-12-10).*
- With MeshCore as a Launcher resident and the real identity (8i):
  - the runbook's verification checklist passes on the mesh: the settings intact, the private channel both ways, and direct messages both ways shown as delivered;
  - Bluetooth connects and synchronises with the Cap fitted.

  *Met in Stage 8 (2026-12-10) for radio delivery and Bluetooth: direct and private-channel messages both ways, no new or duplicate contact after the advert, and the companion app re-paired after its stale bond was removed, connected, and loaded its data after an app restart and a device-list refresh. Only radio delivery and Bluetooth function were accepted; complete two-way history synchronisation with the app isn't established ([#78](https://github.com/skwid138/cardputer-lab/issues/78)).*
- **No abnormal behaviour was observed and no persistent `coredump` change was detected** during Stage 8: no unexpected restart, freeze, boot loop or crash screen, and 8e (across 8d's boots) and every comparison from 8g on printed `NO-NEW-COREDUMP`. No app runs between 8e and 8g, and the byte-exact checks there would show any change. This doesn't prove that no reset or hang happened unseen. A `coredump` change is never accepted through an allow-list: it stops the migration for review, and the owner decides how to continue. *Met in Stage 8 (2026-12-10).*
- **A final verified snapshot** (`R4`, 8j) was taken after the persistence and mesh tests. Every report was generated in the chain and recorded (`accounting.txt` in `R4`'s `SHA256SUMS`), every reported difference was explained in the recorded review within cardlab's reporting (the known-file limit, RT.47), and the owner reviewed both before accepting. *Met in Stage 8 (2026-12-10): six lines, each explained; a supplemental per-file comparison covered RT.47 for `R4` only.*
- Every checkpoint read printed `CHECKPOINT-OK`. *Met in Stage 8 (2026-12-10).*
- **The rollback was exercised for real** (Stage 7) and restored the real identity. *Met in rehearsal attempt 2 (2026-12-02): byte-identical to `P0`, verified on the mesh.* Stage 8 ran no restore; `P1` stays bound ([#76](https://github.com/skwid138/cardputer-lab/issues/76)).
- No secret material was printed, committed or written inside the repository. *Met in Stage 8 (2026-12-10): reports printed check names, sizes and counts; the MAC and the identity prefix were compared, not printed; the reads and scripts stay outside the repository.*
- Any co-install policy is recorded (as an ADR only if it passes the three gates). *Met in Stage 8's close-out (2026-12-10): [ADR-0003](../adr/0003-launcher-resident-meshcore-co-install.md).*

## If something goes wrong

| Symptom | Action |
|---|---|
| A gate prints no `GATE-OK`/`PGATE-OK` | Fix the reason it names; nothing was written |
| 8a's verification prints no attempt path, or no `NEWEST-ATTEMPT` | The run made no newer attempt: a folder of that name exists (for example from the same second) or couldn't be created, or the clock is behind an existing attempt's name. Nothing was verified and every earlier record is unchanged, but an earlier attempt still looks valid to the acceptance, and an earlier acceptance to the binding and 8c. Don't accept an earlier attempt, don't use an earlier acceptance, don't bind and don't go on to 8c. Find the cause, then verify and accept again in a new attempt (RT.50). Never remove or rename an earlier attempt; if one is named ahead of the correct UTC time, stop and ask the owner |
| 8a prints no `P1-VERIFIED` | Nothing was written. Read the failing check or report (`verify`, `compare`, the allow-list, a report that couldn't be generated); a region the allow-list refuses is in the printed `DIFF` lines, and a failed `compare` shows its own `DIFF` lines and `$Q/compare-s7r.json`. Keep the attempt folder, report, and don't designate another snapshot as `P1` |
| A `DIFF`, `FILE` or `FILES` line can't be explained | A finding: don't write an explanation for it and don't accept `P1`. Present it to the owner. Never widen the allow-list |
| 8a's acceptance prints no `P1-ACCEPTED` | Nothing was accepted. `UNEXPLAINED …` names a line without an explanation; otherwise the attempt holds no `P1-VERIFIED`, is already accepted, isn't `P1`'s newest attempt, or `P1` or its evidence changed since the verification (a `FAILED` line). Verify again in a new attempt if needed; never reuse an earlier one |
| The binding or 8c stops before `rbind` or the safety read, with nothing more than a `cat: …: No such file or directory` line or `FAILED` lines | `P1`'s newest attempt holds no `P1-ACCEPTED`, or isn't the attempt named, or its `SHA256SUMS` no longer verifies or doesn't list the review, or `ACCEPTANCE_DIR_NAME` is unedited. Nothing was bound or written. A newer attempt (even a failed one) means verifying and accepting again in a new attempt, and so does any failed verification run, even one that made no newer attempt (row above) |
| No recovery session after a failed O1d-2 (`rbind` moved `P1`'s binding to the history and couldn't put `O1`'s in place) | Nothing can be restored until a separately approved `rbind` binds a source again: every gate refuses. Don't copy the history file back by hand. Report the history file O1d-2's last line named ([O1d-2](#operational-recovery-point-o1)) |
| `rbind` prints no `RBIND-OK` | Don't assume the previous binding is still in place: a failure after `rbind` moved it into `$BK/recovery-session-history/` leaves no active session. Show the session and list the history folder (read-only), and report. No automatic retry; another attempt is its own approval |
| 8c's post-write verification prints no `ONLY-LAUNCHER-CHANGED` | Don't boot. Keep the device connected, powered and in download mode; keep `P` and `L`; report. With approval, the [emergency rollback](#emergency-rollback-write) to `P1` |
| 8d's checkpoint finds no identity in `mcdata`, or no `TEMPORARY-IDENTITY-NOT-P1` | Stop and report; don't complete onboarding to work around it, and don't ask for approval 3. The procedure needs a revision |
| 8g prints no `CHECKPOINT-OK` | Read which line is missing: `verify` (identity, guest erased), `compare` (code, boot selection, identity), `compare-unallocated`, `COMPARE-OK` (a region outside the allow-list changed, such as `mcdata` or the guest) or `NO-NEW-COREDUMP` (a `coredump` change; row below). Any of these is a finding: keep `V` and `R3`, don't start 8h, and don't widen the allow-list. Report the `DIFF` and `FILE` lines |
| 8j's comparison prints no `COMPARE-OK`, or refuses to start | `R4`'s read didn't record its checkpoint (no `SHA256SUMS` listing `verify.json`, or a `FAILED` line), a report couldn't be generated (a missing report list, `verify.json` or count, invalid JSON, a count that isn't a whole number), the allow-list refused a region (shown in the printed `DIFF` lines), `cardlab image compare` failed, or `R4` already holds a comparison. Nothing is recorded as accounted. Keep `R4`, report, and don't reuse its output; a new comparison needs a new 8j read |
| 8j's review records nothing | `UNEXPLAINED …` names a line without an explanation; otherwise the read or the comparison didn't record its evidence, `R4`'s evidence changed (a `FAILED` line), or the `coredump` region changed. Don't accept the migration; report |
| The emergency rollback, its twin, 7c or 7e's final read prints no folder path, or no `NEWEST-ROLLBACK-FOLDER`, `NEWEST-RESTORE-VERIFICATION` or `NEWEST-FINAL-READ` | The run made no newer folder and touched nothing on the device. Without a folder path: a precondition failed (an unedited or wrong value, a record that doesn't hold its success line, a changed source), or a folder of that name exists (from the same second) or couldn't be created. With the path but no newest-folder line: the clock is behind an existing folder of that kind ([folder names and the clock](#emergency-rollback-write)); if that folder's name is ahead of the correct time, stop and ask the owner. An earlier folder still looks current: don't review an earlier final read or rely on an earlier `RESTORED-STATE-OK`. Find the cause; a read (7c, 7e) may run again within its own approval, but another restore is a new WRITE with its own approval. Never remove or rename a folder |
| 7e's review (Launcher variant) prints no `RESTORED-STATE-OK`, or ends with an error | **If the folder's `SHA256SUMS` doesn't list `accounting-review.txt`, nothing was recorded:** `UNEXPLAINED …` names a line without an explanation (complete it and run the review again), or the folder isn't the newest final read, of the newest passed 7c and the newest restore (a later one that printed its newest-folder line retires it, even if it failed); its `SHA256SUMS` doesn't list exactly the read's six files, still verifying; it already holds `restored-state-ok.txt`; or a report fails when read again. Report anything but an explanation or a mistyped folder name. **If it lists the review,** the review was partly recorded (a failure at its `chmod` or `tee`): don't edit the records or run the review over that folder again; report. A new review then needs a new 7e read |
| A comparison stops just before `NO-NEW-COREDUMP` (8e, 8g, 8h, 8j) | The `coredump` region changed between consecutive reads: an unexpected persistent change, possibly a new crash dump, whose cause the bytes alone don't establish. Stop, keep both reads, and review the evidence before the next step ([abnormal behaviour and the `coredump` region](#real-migration), before 8a). Older bytes in `coredump` are not new |
| An unexpected restart, freeze, boot loop or crash screen, even with `NO-NEW-COREDUMP` | A finding: an unchanged `coredump` doesn't rule out a reset or hang. Stop interacting, power off at a safe boundary (never during an install, erase or table write), take a checkpoint read as evidence, and report |
| `rgate` says the recovery session binds another source or phase, or is missing or invalid | Nothing was written: it stopped before its device checks. Compare the binding (`jq '{phase, backup_dir, image, layout}' "$BK/recovery-session.json"`) with the block's `B`/`RB`, `RBIMG` and `RPHASE`, and fix the block. Rebind only with approval ([recovery session](#recovery-session)) |
| `egate` prints no `EGATE-OK` | Nothing was erased. Read the reason it names (and `$R2/erase-plan.json`); don't change the range by hand |
| `echeck` prints no `ECHECK-OK` | Don't boot. Keep the device in download mode and keep `R2`, `E` and their evidence. If only `range_0_erased` fails and `OUTSIDE-RANGE-EQUALS-R2` printed, a retry follows 8e2's procedure: a fresh read `R2R` checked against `R2`, the agent's gate-only `egate` on it, and a new approval. `R2` stays the baseline. If anything outside the range changed, use the [emergency rollback](#emergency-rollback-write) to `P1`, with approval |
| `echeck` says `… holds no passed egate run` after the erase | `egate` was run on its gate folder (`R2`, or `R2R` after a retry) again after the erase and set its recorded range aside. In the command below, use that folder for `R2`. Nothing more was erased. Don't move files back by hand; check the erase read-only instead: `cardlab region verify-erase "$P1/flash.bin" "$R2/flash-current.bin" "$E/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-app bitpir --guest-artifact "$FWCACHE/bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin" --guest-artifact-sha256 822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` must end with `passed`. Then report before 8f (8f needs `posterase-ok.txt`, which this path doesn't write) |
| 8f stops before `pgate` with no message, or only a `cat: …: No such file or directory` line | `E`'s `posterase-ok.txt` doesn't hold `POSTERASE-OK` or `D`'s `deploy-ok.txt` doesn't hold `DEPLOY-OK` (or is missing): 8e2's post-erase or 8e3's post-deploy verification didn't pass, or the variable isn't that block's folder. Nothing was written. Use the folders those blocks printed above `POSTERASE-OK` and `DEPLOY-OK`. If `$W/volume-sha256sums-check.txt` shows `FAILED`, the volume changed since 8b: don't write it; repack from `P1` (8b) and report |
| 8e3 prints no `DEPLOYMENT-CANDIDATE-OK` | Nothing was written. `E`'s `posterase-ok.txt` doesn't hold `POSTERASE-OK`, or `BUILD` or `FWSHA` is unedited or wrong, the build folder's `SHA256SUMS` doesn't verify, or its `build-info.json` isn't a recipe build with `"deployment_candidate": true` and that `firmware.bin` digest. Write only the build S3 validated; don't edit its provenance |
| 8e3 prints no `FGATE-OK` | Nothing was written. Read the reason it names (and `$E/slot-plan.json`): a wrong slot, an artifact that isn't the planned one, `E` no longer matching the flash, or a session refusal |
| `fcheck` prints no `FCHECK-OK` | Don't boot. Keep `E` and `D`. A `usage:` line in `$E/slot-check.log` means the check couldn't run (report it); otherwise report the failing checks (`$E/slot-check.json`). With approval, the [emergency rollback](#emergency-rollback-write) to `P1`; the migration restarts from 8c |
| `fcheck` says `$E holds no passed fgate run` after the write | `fgate` was run on `E` again after the write and set its records aside into `$E/gate-history/`. Nothing more was written. Don't move files back by hand and don't roll back by default. Check the write read-only instead, with the set-aside copy: `cardlab slot verify-write "$E/flash-current.bin" "$D/flash-current.bin" --label meshco --subtype ota_0 --offset 0x170000 --size 0x170000 --artifact "$E/gate-history/FOLDER/slot-artifact.bin" --artifact-sha256 FWSHA`, with `FOLDER` the history folder holding that run's `slot-offset.txt` and `FWSHA` the block's digest. It must end with `passed`. Then report; 8f needs `deploy-ok.txt`, which this path doesn't write, so how to continue is the owner's decision |
| `compare-unallocated` doesn't pass | Something wrote outside every partition, or the erased free tail isn't `0xFF` any more. Nothing was written by the check. Stop, keep both reads and report |
| A checkpoint fails `guest_unchanged` after the guest's save | The guest's bytes changed after its last intentional save (a reload, a switch, or MeshCore's radio or Bluetooth activity). Stop, keep both reads and report it as a finding; don't add `partition:spiffs` to an allow-list |
| A gate prints `…; nothing was written` about `gate-history` | An earlier run's records couldn't be moved aside (for example a file named `gate-history` in the folder). Nothing was written; fix the folder and run the gate again |
| MeshCore shows onboarding after a write | **Don't complete it.** Power off. With approval, the [emergency rollback](#emergency-rollback-write) to the bound source: `P0` (`RPHASE=rehearsal`, `RBIMG=flash.bin`), `P1` (`RPHASE=migration`, `RBIMG=flash.bin`) or, once it is bound, `O1` (`RPHASE=operational`, `RBIMG=flash-current.bin`) |
| MeshCore shows onboarding after a guest was installed or used | **Don't complete it.** Power off and take a checkpoint read into a new directory, as evidence. The guest probably shares MeshCore's partition (rehearsal attempt 1). A rollback needs approval |
| A checkpoint after the rename shows no `mcdata` | The rename wasn't written. Rename again, then Apply Changes |
| Launcher's delete confirmation reads "… + SPIFFS?" or "… + FAT?" | **Cancel.** The app links a data partition that the delete would erase. Take a checkpoint read with `--deleting APP` |
| A checkpoint doesn't print `CHECKPOINT-OK` | Stop. Don't boot MeshCore or the guest. Nothing was written; report the failing check names |
| `cardlab image compare` fails between two Launcher-layout reads | Across a layout change it fails by design; use only its `DIFF` lines ([comparing reads](#checkpoint-read-read-only)). Otherwise, first check it had the roles (`--resident … --guest …`) and, around a launch, `--expect-boot-b` naming the app launched last ([comparing reads](#checkpoint-read-read-only)). Then list the failed checks (`jq -r '.checks[] \| select(.passed == false) \| .name' compare.json`): `b_boots_expected_app` means otadata doesn't select that app (or is invalid or pending); anything else is a real difference. A missing `COMPARE-OK` with a passing `compare` means a region outside the step's allow-list changed. Nothing was written; stop and report |
| An owner-operated write's summary is missing a line | Stop. Don't retry. If `PGATE-OK`/`GATE-OK`, `ROLLBACK-SOURCE` or the safety-read line is missing, nothing was written; otherwise take a read-only verification before deciding |
| Bluetooth connects but doesn't synchronise | Without the Cap the firmware doesn't serve the companion link at all (established from source, not hardware-confirmed; [#80](https://github.com/skwid138/cardputer-lab/issues/80)): power off, fit the Cap with its antenna, and try again. With the Cap: remove the phone's stale bond, pair again with the PIN, then restart the app and refresh its device list (8i) |
| Launcher doesn't see the SD card (Launcher #460) | Try another card or reformat as FAT32/MBR; nothing on flash changed |
| Power lost during a Launcher partition-table write; device boot-loops | Manual download mode, then (with approval) the [emergency rollback](#emergency-rollback-write) |
| Bit Pirate or another guest overwrote `mcdata` | The [emergency rollback](#emergency-rollback-write) (with approval), then review the guest against the rules above |

**A rollback has succeeded only when its verification passes.** `rgate` checks before writing that the image is a verified full image of this device; that makes a rollback safe to attempt, not certain to finish. Success is the read-only verification afterwards (7c's checks against the selected image, or its Launcher variant's for a Launcher-layout source such as `O1`). If the write is interrupted (power loss, an unplugged cable, summary lines missing after `GATE-OK`) or that verification fails, the flash may be partly written and its state is unknown: don't boot it. Put it in download mode (hold G0 while connecting USB), take a read-only read as evidence, and report. Another attempt is a new write with its own approval.
