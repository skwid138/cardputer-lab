# M5Launcher migration: resident MeshCore plus one guest (Cardputer ADV)

> **Status: DRAFT.**
> - The tooling and gates are tested offline: `tools/cardlab`, plus bats tests for `tools/recovery`.
> - **Rehearsal attempt 1 (2026-12-01):**
>   - Stages 1 and 2 passed on hardware.
>   - Stage 3's rename was never written to flash: this guide omitted **Apply Changes**. Bit Pirate's install then shared MeshCore's partition, and the disposable identity was lost.
>   - See [the findings](../research/m5launcher-rehearsal-attempt-1.md).
>   - Stages 3–4 below are corrected, and checkpoint reads were added. Nothing from Stage 3 on has passed on hardware yet.
> - Steps marked **WRITE** change the device or the SD card and need explicit owner approval at the time.
> - Plan, rationale and tracking: issue [#5](https://github.com/skwid138/cardputer-lab/issues/5).

**Owner decisions (2026-11-30):**
- **Layout (Option A):** MeshCore keeps its data in a dedicated 448 KiB (0x70000) SPIFFS partition named `mcdata`.
- **First guest:** ESP32 Bit Pirate v1.8.
- **Packing:** the identity is repacked with Espressif's `spiffsgen.py`.
- **Rehearsal first:** a disposable identity, including a real full-image rollback, before the real identity moves.

Labels: **[V]** verified against a cited source · **[I]** inference · **[HW]** needs physical validation.

## Why this layout works

- **How firmwares find their data [V]:**
  - zbruceli MeshCore mounts the **first SPIFFS-subtype entry in partition-table order**, whatever its label (`SPIFFS.begin()` with no label).
    - ESP-IDF v4.4.7 `esp_spiffs.c:163-166` calls `esp_partition_find_first`.
    - `partition.c` builds its list in table-entry order.
  - Launcher 3.0.0 keeps its table sorted by offset (`partition_table_model.cpp`), so in practice that is also the lowest offset.
    - `pgate` requires **both** first-in-table-order and lowest-offset, so a later re-sort cannot change which partition MeshCore mounts.
  - Bit Pirate, Bruce and Meshtastic mount the partition **labelled `spiffs`** (LittleFS).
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
  - A **power-on** starts Launcher. Its boot screen starts the selected app after about 5 s unless you press Enter for the menu.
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
- **Install only guests the [firmware catalog](../ecosystem/firmware-compatibility.md#at-a-glance) classes compatible, or compatible with conditions, at the exact asset and SHA-256 it lists, and keep their conditions.** Never install an incompatible or unassessed guest; an unlisted firmware, version or asset is unassessed.
  - **Never a guest that can reach `mcdata`** [V source, catalog]: one that mounts SPIFFS without a label (Marauder), writes filesystem images (arduino-esp32 3.3.2+ sends them to the first SPIFFS partition whatever the label), or rewrites the partition table (M5Apps).
  - **Never BreezyBox (v1.4.1):** if its own `spiffs` is missing or won't mount and format, its fallback formats `mcdata`.
  - **Images that don't fit beside MeshCore** (Bruce 1.17, UIFlow2) always bring up the layout menu; Cancel it.
- **Don't rely on Launcher's `/bkp` backups for `mcdata`.** Renamed partitions keep stale backup links, and `/bkp` has no integrity checks.
- **Installing Launcher erases NVS.** BLE bonds are lost; re-pair the phone app afterwards.

## Radio, Cap and antenna

- **The rehearsal (Stages 1–6) runs with the Cap removed. No RF at all.**
  - Without the radio, zbruceli MeshCore still boots, loads or creates its identity and runs its UI.
  - It neither receives nor transmits (`src/main.cpp:265-308` @ `a06ed3a`) [V].
- **All download-mode steps** (reads and writes) are done **with the Cap removed**, as M5's Mesh Kit guidance recommends [S].
- **Attach or remove the Cap only while unpowered:** switch the Cardputer off and unplug USB first.
- **Before any step that transmits** (the Stage 7 checklist, and Stage 8 steps 8g and 8h):
  - attach the Cap **with an antenna connected**; never let the radio run without one;
  - power on, and in MeshCore's settings **confirm the frequency is inside 902–928 MHz** (the US preset the real node uses) before sending anything;
  - keep test traffic to the checklist's few messages.
  - The 915 MHz RP-SMA antenna is preferred. The kit antenna (labelled 868 MHz) works with some loss [I].
- **Remove the Cap again, while unpowered,** before the next download-mode step.

## Pinned artifacts

| Artifact | File | SHA-256 | Where |
|---|---|---|---|
| Launcher 3.0.0 | `Launcher-m5stack-cardputer.bin` | `de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee` | flashed from the Mac |
| zbruceli MeshCore v0.5.0 | `meshcore-cardputer-v0.5.0.bin` | `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676` | SD |
| ESP32 Bit Pirate v1.8 | `bit_pirate_18_cardputer-adv.bin` | `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` | SD |
| `spiffsgen.py` (ESP-IDF `38eeba2`) | `spiffsgen.py` | `5779792a4d98a12383233267511735769a201b5c2c79b582186a40c22b7c6466` | the Mac (owner runs it) |

## Session setup (every session)

Use the identity runbook's [session setup](meshcore-identity-backup.md#session-setup-every-session-including-restores), then:

```sh
FW="$REPO/.cache/firmware"
LAUNCHER="$FW/launcher-3.0.0/Launcher-m5stack-cardputer.bin"
P0="$BK/PREMIGRATION_DIR_NAME"
```

- **`P0`** is the verified pre-migration read. It holds `flash.bin`, `SHA256SUMS` and `mac.txt`, and is the rollback image for the rehearsal.
- **`P1`** (Stage 8a) replaces it for the real migration.
- **`BK`:** set it in the runbook's setup to wherever your backups live.

## Checkpoint read (read-only)

Used after every on-device layout change. Download mode, Cap removed. Replace `XXXXXXXX` with the current My ID prefix, or drop `--expect-pubkey-prefix XXXXXXXX` where a step says so.

```sh
PORT=/dev/cu.usbmodemXXXX
C="$BK/$(date +%Y%m%d-%H%M%S)-checkpoint"
mkdir -m 700 "$C" && esp read-flash 0 ALL "$C/flash-current.bin" && esp verify-flash 0x0 "$C/flash-current.bin" && cardlab table show "$C/flash-current.bin" > "$C/table.json" && jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$C/table.json" && cardlab image verify "$C/flash-current.bin" --resident mcdata --resident-size 0x70000 --expect-pubkey-prefix XXXXXXXX > "$C/verify.json" && echo CHECKPOINT-OK
jq -r '.checks[] | select(.passed == false) | .name' "$C/verify.json"
```

- The steps are chained with `&&`, so a failed read, `verify-flash` mismatch or table error stops the chain before `CHECKPOINT-OK` can print.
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

## Stage 0: prerequisites

1. **Done 2026-11-30:**
   - MAC recorded.
   - Security state checked (secure boot and flash encryption disabled).
   - Fresh pre-migration read taken, and `verify-flash` matched it.
   - `cardlab verify` and `compare` against the original backup both pass.
2. **Fetch and check the artifacts** (read-only):

   ```sh
   mkdir -p "$FW/launcher-3.0.0" "$FW/bit-pirate-v1.8" "$FW/zbruceli-v0.5.0"
   gh release download 3.0.0 --repo bmorcelli/Launcher --pattern 'Launcher-m5stack-cardputer.bin' --dir "$FW/launcher-3.0.0" --clobber
   gh release download v1.8 --repo geo-tp/ESP32-Bit-Pirate --pattern 'bit_pirate_18_cardputer-adv.bin' --dir "$FW/bit-pirate-v1.8" --clobber
   gh release download v0.5.0 --repo zbruceli/meshcore_cardputer --pattern 'meshcore-cardputer-v0.5.0.bin' --dir "$FW/zbruceli-v0.5.0" --clobber
   (cd "$FW" && shasum -a 256 launcher-3.0.0/Launcher-m5stack-cardputer.bin bit-pirate-v1.8/bit_pirate_18_cardputer-adv.bin zbruceli-v0.5.0/meshcore-cardputer-v0.5.0.bin)
   ```

   *Expect:* the three digests in the table above.
3. **Get `spiffsgen.py`** for Stages 6 and 8 (the owner runs it):

   ```sh
   curl -fsSL -o /tmp/spiffsgen-v4.4.7.py https://raw.githubusercontent.com/espressif/esp-idf/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/spiffs/spiffsgen.py
   ```

4. **Prepare the SD card (WRITE to the SD card; needs approval).** With the card mounted on the Mac:

   ```sh
   SD=/Volumes/CARDPUTER
   touch "$SD/.metadata_never_index"
   mkdir -p "$SD/firmware/zbruceli-meshcore/v0.5.0" "$SD/firmware/bit-pirate/v1.8"
   /bin/cp -X "$FW/zbruceli-v0.5.0/meshcore-cardputer-v0.5.0.bin" "$SD/firmware/zbruceli-meshcore/v0.5.0/"
   /bin/cp -X "$FW/bit-pirate-v1.8/bit_pirate_18_cardputer-adv.bin" "$SD/firmware/bit-pirate/v1.8/"
   dot_clean -m "$SD"
   (cd "$SD/firmware" && shasum -a 256 zbruceli-meshcore/v0.5.0/meshcore-cardputer-v0.5.0.bin bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin)
   diskutil eject "$SD"
   ```

   - *Expect:* the two SD digests match the table.
   - No `._*` files are left behind; Launcher would list them as installable binaries.
   - **`/bin/cp`** is macOS's own `cp`, used deliberately: GNU coreutils' `cp`, if it comes first on `PATH`, has no `-X`.
   - `dot_clean` reporting that it cannot enter `.Spotlight-V100` is expected: macOS protects that folder, and it holds no firmware files.
   - **Done 2026-12-01** on the lab card (`disk4`, 15.5 GB, MBR/FAT32): both digests matched and no AppleDouble files remained.
   - Turning Spotlight indexing fully off for the card needs `sudo mdutil -i off`; that's your call.

## Rehearsal (disposable identity)

### Stage 1: install Launcher (WRITE)

Put the device in download mode (runbook L1 step 1; Cap removed). Take a fresh safety read, then write Launcher only if the gate passes. **`RB` names the rollback backup: `P0` in the rehearsal.**

```sh
PORT=/dev/cu.usbmodemXXXX
RB="$P0"
B="$RB"
IMG="$RB/flash.bin"
P="$BK/$(date +%Y%m%d-%H%M%S)-stage1"
mkdir -m 700 "$P"
esp read-flash 0 ALL "$P/flash-current.bin"
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $LAUNCHER" | shasum -a 256 -c && rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$LAUNCHER"
```

- *Expect:* `…: OK`, then `GATE-OK`, then esptool's write and its automatic verification.
- **What `rgate` proves first:**
  - it's this device;
  - security is off;
  - the safety read is complete and matches the flash;
  - the rollback image `P0` still verifies.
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
PORT=/dev/cu.usbmodemXXXX
R1="$BK/$(date +%Y%m%d-%H%M%S)-rehearsal-layout"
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

```sh
X="$BK/$(date +%Y%m%d-%H%M%S)-rehearsal-pack"
mkdir -m 700 "$X"
cardlab image extract-spiffs "$R1/flash-current.bin" --partition mcdata --output "$X/files"
cardlab spiffs pack --spiffsgen /tmp/spiffsgen-v4.4.7.py --from "$X/files" --size 0x70000 --output "$X/mcdata.spiffs.bin"
cardlab spiffs verify "$X/mcdata.spiffs.bin" --against "$R1/flash-current.bin" --partition mcdata --expect-size 0x70000
```

- *Expect:* `extract-spiffs` reports the file count; `pack` reports `matches_source: true`; `verify` ends with `passed`.
- **The owner runs `spiffs pack`.**

**WRITE (needs approval):** device still in download mode.

```sh
B="$P0"
P="$R1"
SRC="$P/flash-current.bin"
SRCPART=mcdata
PART=mcdata
PARTSIZE=0x70000
VOL="$X/mcdata.spiffs.bin"
pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"
```

- **What `pgate` proves first:**
  - it's this device, and security is off;
  - `R1` still matches the flash (it is the rollback point);
  - the table is valid for 8 MiB flash, using Launcher's rules: aligned, in bounds, clear of the bootloader and table area, no overlaps;
  - `mcdata` is the first **and** lowest-offset SPIFFS partition, exactly `PARTSIZE`;
  - the volume is exactly `PARTSIZE` and holds exactly `mcdata`'s files.
- **Source binding:** in the rehearsal, `SRC` must be `$P/flash-current.bin`, the device's own current contents. So the identity written back is the one already on it.
- **Then power-cycle and boot MeshCore.** *Expect:* the same disposable ID, the inbox, no onboarding. This proves MeshCore accepts a spiffsgen-packed volume [HW].

### Stage 7: exercise the full-image rollback (WRITE)

Restore `P0` exactly as a real recovery would (runbook R1):

```sh
PORT=/dev/cu.usbmodemXXXX
B="$P0"
IMG="$P0/flash.bin"
P="$BK/$(date +%Y%m%d-%H%M%S)-rollback"
mkdir -m 700 "$P"
esp read-flash 0 ALL "$P/flash-current.bin"
cardlab image compare "$IMG" "$P/flash-current.bin" > "$P/compare.json"
rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"
```

- *Expect:* `compare` ends with `FAILED`. That is expected, because the layouts differ. Then `GATE-OK` and a verified write.
- **Power-cycle** (Cap still removed). *Expect:* standalone MeshCore with the **real** My ID, and no onboarding.
- **Prepare the radio:** switch off and unplug, attach the Cap with an antenna, then power on. Confirm the frequency is inside 902–928 MHz (see [Radio, Cap and antenna](#radio-cap-and-antenna)).
- **Run the runbook's [verification checklist](meshcore-identity-backup.md#verification-checklist-after-any-restore-or-migration) with the T114:**
  - same My ID;
  - DMs delivered both ways;
  - the private channel works [HW].
- **Then** switch off, unplug, and remove the Cap.

## Real migration

Run this only after the rehearsal succeeded, including the Stage 7 rollback. The Cap is removed and the device powered off unless a step says otherwise.

**8a. Take a fresh read, `P1` (read-only).**
- Follow runbook L1 into a new directory. That writes `flash.bin`, `SHA256SUMS`, `mac.txt` and `verify.json`, with `macrec`, `security_ok` and `verify-flash`.
- Then compare it with `P0`:

  ```sh
  P1="$BK/P1_DIR_NAME"
  cardlab image compare "$P0/flash.bin" "$P1/flash.bin"
  ```

  *Expect:* `passed`. Only messages and contacts may differ.
- **From here on `P1` is both the identity source and the rollback image.**

**8b. Extract, pack and verify the real identity** (host only; the owner runs `pack`):

```sh
X="$BK/$(date +%Y%m%d-%H%M%S)-migration-pack"
mkdir -m 700 "$X"
cardlab image extract-spiffs "$P1/flash.bin" --partition spiffs --output "$X/files"
cardlab spiffs pack --spiffsgen /tmp/spiffsgen-v4.4.7.py --from "$X/files" --size 0x70000 --output "$X/mcdata.spiffs.bin"
cardlab spiffs verify "$X/mcdata.spiffs.bin" --against "$P1/flash.bin" --partition spiffs --expect-size 0x70000
```

*Expect:* `matches_source: true`, and `verify` ends with `passed`.

**8c. Install Launcher (WRITE, needs approval).** Download mode, Cap removed:

```sh
PORT=/dev/cu.usbmodemXXXX
RB="$P1"
B="$RB"
IMG="$RB/flash.bin"
P="$BK/$(date +%Y%m%d-%H%M%S)-stage8c"
mkdir -m 700 "$P"
esp read-flash 0 ALL "$P/flash-current.bin"
echo "de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee  $LAUNCHER" | shasum -a 256 -c && rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$LAUNCHER"
```

**8d. Rebuild the layout on the device** (no host writes; Cap removed):
1. Install MeshCore from SD. **Boot it once and stop at the onboarding screen. Do not complete onboarding.**
   - That first boot formats its new partition with a throwaway identity, so the partition holds valid SPIFFS.
   - Without onboarding (and without the Cap) nothing is ever transmitted.
2. Power off. In Launcher's Partition Manager, rename `spiffs` to **`mcdata`**, then **Apply Changes** and confirm "Write table?", exactly as in Stage 3.
   - Press Enter at "Restart needed". The device then restarts into MeshCore, still at onboarding. **Don't complete it.** Power off.
3. [Checkpoint read](#checkpoint-read-read-only) **without** `--expect-pubkey-prefix XXXXXXXX` (the throwaway identity). *Expect:* `CHECKPOINT-OK`.
4. Install Bit Pirate from SD, as in Stage 4 steps 1–2: power off at its first screen without using storage.

**8e. Read the rearranged device (read-only):**

```sh
PORT=/dev/cu.usbmodemXXXX
R2="$BK/$(date +%Y%m%d-%H%M%S)-migration-layout"
mkdir -m 700 "$R2" && esp read-flash 0 ALL "$R2/flash-current.bin" && esp verify-flash 0x0 "$R2/flash-current.bin" && cardlab table show "$R2/flash-current.bin" > "$R2/table.json" && jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$R2/table.json" && cardlab image verify "$R2/flash-current.bin" --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 > "$R2/verify.json" && echo CHECKPOINT-OK
```

- *Expect:* `CHECKPOINT-OK`: `mcdata` is the first and lowest-offset `data/spiffs` entry, size `0x70000`, and holds the (throwaway) identity.
- No prefix check here: this is the throwaway identity.

**8f. Write the real identity (WRITE, needs approval):**

```sh
B="$P1"
P="$R2"
SRC="$P1/flash.bin"
SRCPART=spiffs
PART=mcdata
PARTSIZE=0x70000
VOL="$X/mcdata.spiffs.bin"
pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"
```

**Source binding:** in the migration, `SRC` must be `$B/flash.bin`. That is the checksum-verified `P1` read whose `mac.txt` matches the connected device. No other device's backup, and no other file, can be written.

**8g. Check the identity without radio, then take a read.**
- Power-cycle and boot MeshCore (Cap removed). *Expect:* the **real** My ID, the inbox, and no onboarding.
- Then, in download mode:

  ```sh
  PORT=/dev/cu.usbmodemXXXX
  R3="$BK/$(date +%Y%m%d-%H%M%S)-migrated"
  mkdir -m 700 "$R3"
  esp read-flash 0 ALL "$R3/flash-current.bin"
  esp verify-flash 0x0 "$R3/flash-current.bin"
  cardlab image verify "$R3/flash-current.bin" --expect-pubkey-prefix XXXXXXXX > "$R3/verify.json"
  ```

- **Replace `XXXXXXXX`** with the real My ID prefix. *Expect:* `passed`. `R3` is the new rollback point for the Launcher layout.

**8h. Prove it on the mesh.**
- **Prepare the radio:** unpowered, attach the Cap with an antenna; power on; confirm 902–928 MHz.
- Run the runbook's verification checklist with the T114.
- Switch to Bit Pirate and back three times, then repeat the identity check.
- Finally switch off, unplug, and remove the Cap before any further download-mode work.

## Acceptance

- The identity check passes after the migration and again after three guest switches.
- Every checkpoint read printed `CHECKPOINT-OK`.
- The guest's data persists across switches.
- **The rollback was exercised for real** (Stage 7) and restored the real identity.
- No secret material was printed, committed or written inside the repository.
- Any co-install policy is recorded (as an ADR only if it passes the three gates).

## If something goes wrong

| Symptom | Action |
|---|---|
| A gate prints no `GATE-OK`/`PGATE-OK` | Fix the reason it names; nothing was written |
| MeshCore shows onboarding after a write | **Don't complete it.** Power off, then run the Stage 7 rollback with the latest verified read |
| MeshCore shows onboarding after a guest was installed or used | **Don't complete it.** Power off and take a checkpoint read into a new directory, as evidence. The guest probably shares MeshCore's partition (rehearsal attempt 1). A rollback needs approval |
| A checkpoint after the rename shows no `mcdata` | The rename wasn't written. Rename again, then Apply Changes |
| Launcher's delete confirmation reads "… + SPIFFS?" or "… + FAT?" | **Cancel.** The app links a data partition that the delete would erase. Take a checkpoint read with `--deleting APP` |
| A checkpoint doesn't print `CHECKPOINT-OK` | Stop. Don't boot MeshCore or the guest. Nothing was written; report the failing check names |
| Launcher doesn't see the SD card (Launcher #460) | Try another card or reformat as FAT32/MBR; nothing on flash changed |
| Power lost during a Launcher partition-table write; device boot-loops | Manual download mode, then the Stage 7 rollback |
| Bit Pirate or another guest overwrote `mcdata` | Stage 7 rollback, then review the guest against the rules above |

Every rollback writes a verified full image of this device (`rgate`), so the device always returns to a known state.
