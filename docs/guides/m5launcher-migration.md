# M5Launcher migration: resident MeshCore plus one guest (Cardputer ADV)

> **Status: DRAFT.**
> - The tooling and gates are tested offline: `tools/cardlab`, plus bats tests for `tools/recovery`.
> - **No step below has run on hardware yet.**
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
  - zbruceli MeshCore mounts the **lowest-offset SPIFFS-subtype partition**, whatever its label (`SPIFFS.begin()` with no label).
  - Bit Pirate, Bruce and Meshtastic mount the partition **labelled `spiffs`** (LittleFS).
  - So a renamed MeshCore partition at the lowest offset stays MeshCore's, and guests get their own `spiffs`.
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

- **Keep MeshCore installed.** Never delete it, and never delete *all* apps.
- **Never choose "Remove … data"** in Launcher. With no apps, or through that option, Launcher drops every data partition not named `spiffs`, including `mcdata`.
- **No guest that mounts SPIFFS without a label** (for example Marauder). It would mount `mcdata`.
- **Don't rely on Launcher's `/bkp` backups for `mcdata`.** Renamed partitions keep stale backup links, and `/bkp` has no integrity checks.
- **Installing Launcher erases NVS.** BLE bonds are lost; re-pair the phone app afterwards.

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

- `P0` is the verified pre-migration read. It holds `flash.bin`, `SHA256SUMS` and `mac.txt`, and is the rollback image for the rehearsal.
- Set `BK` in the runbook's setup to wherever your backups live.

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
   cp -X "$FW/zbruceli-v0.5.0/meshcore-cardputer-v0.5.0.bin" "$SD/firmware/zbruceli-meshcore/v0.5.0/"
   cp -X "$FW/bit-pirate-v1.8/bit_pirate_18_cardputer-adv.bin" "$SD/firmware/bit-pirate/v1.8/"
   dot_clean -m "$SD"
   (cd "$SD/firmware" && shasum -a 256 zbruceli-meshcore/v0.5.0/meshcore-cardputer-v0.5.0.bin bit-pirate/v1.8/bit_pirate_18_cardputer-adv.bin)
   diskutil eject "$SD"
   ```

   - *Expect:* the two SD digests match the table.
   - No `._*` files are left behind; Launcher would list them as installable binaries.
   - Turning Spotlight indexing fully off for the card needs `sudo mdutil -i off`; that's your call.

## Rehearsal (disposable identity)

### Stage 1: install Launcher (WRITE)

Put the device in download mode (runbook L1 step 1; Cap removed). Take a fresh safety read, then write Launcher only if the gate passes:

```sh
PORT=/dev/cu.usbmodemXXXX
B="$P0"
IMG="$P0/flash.bin"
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
- Boot it and **complete onboarding with a disposable name**, choosing the same US region preset as the real node.
- Note the disposable **My ID**. Completing onboarding lets it send normal MeshCore adverts on the configured band.

**3. Partition Manager:** rename MeshCore's `spiffs` to **`mcdata`**. Boot MeshCore again.
- *Expect:* the **same** disposable ID, and no onboarding.
- This shows the label-free mount found `mcdata` [HW].

**4. Install Bit Pirate from SD.** Boot it and use a storage feature once (for example, save a profile), so it formats its own LittleFS `spiffs`.
- Switch **MeshCore → Bit Pirate → MeshCore three times**.
- *Expect:* MeshCore's ID never changes, and Bit Pirate's saved item persists [HW].
- *Optional research timing* (issue #9): time a Partition Manager backup and restore of Bit Pirate's `spiffs` to SD.

### Stage 5: read the rearranged device (read-only)

```sh
PORT=/dev/cu.usbmodemXXXX
R1="$BK/$(date +%Y%m%d-%H%M%S)-rehearsal-layout"
mkdir -m 700 "$R1"
esp read-flash 0 ALL "$R1/flash-current.bin"
esp verify-flash 0x0 "$R1/flash-current.bin"
cardlab table show "$R1/flash-current.bin" > "$R1/table.json"
jq -r '.partitions[] | "\(.label) \(.type)/\(.subtype) \(.offset) \(.size)"' "$R1/table.json"
cardlab image verify "$R1/flash-current.bin" --expect-pubkey-prefix XXXXXXXX > "$R1/verify.json"
```

- **Replace `XXXXXXXX`** with the disposable My ID prefix.
- *Expect:*
  - `mcdata` is the lowest-offset `data/spiffs` partition, size `0x70000`;
  - Bit Pirate's `spiffs` shows as `littlefs` in `verify.json`;
  - verify ends with `passed` [HW].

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
SRC="$R1/flash-current.bin"
SRCPART=mcdata
PART=mcdata
VOL="$X/mcdata.spiffs.bin"
pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"
```

- **What `pgate` proves first:**
  - it's this device, and security is off;
  - `R1` still matches the flash (it is the rollback point);
  - the table is valid;
  - `mcdata` is the unique lowest-offset SPIFFS partition, sized exactly like the volume;
  - the volume holds exactly `mcdata`'s files.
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
- **Power-cycle.** *Expect:* standalone MeshCore with the **real** identity.
- **Then run the runbook's [verification checklist](meshcore-identity-backup.md#verification-checklist-after-any-restore-or-migration) with the T114:**
  - same My ID;
  - DMs delivered both ways;
  - the private channel works;
  - no onboarding [HW].

## Real migration

### Stage 8 (WRITE at the marked steps)

**8a. Take a fresh read.** Repeat runbook L1 into a new directory `P1`.
- Check it with `cardlab image compare "$P0/flash.bin" "$P1/flash.bin"`. *Expect:* `passed`; only messages and contacts may differ.
- From here on, `P1` is both the source and the rollback image.

**8b. Extract, pack and verify the real identity** (owner runs `pack`):

```sh
X="$BK/$(date +%Y%m%d-%H%M%S)-migration-pack"
mkdir -m 700 "$X"
cardlab image extract-spiffs "$P1/flash.bin" --partition spiffs --output "$X/files"
cardlab spiffs pack --spiffsgen /tmp/spiffsgen-v4.4.7.py --from "$X/files" --size 0x70000 --output "$X/mcdata.spiffs.bin"
cardlab spiffs verify "$X/mcdata.spiffs.bin" --against "$P1/flash.bin" --partition spiffs --expect-size 0x70000
```

**8c. Rebuild the layout. WRITE (needs approval)** for the Launcher install.
- Stage 1, with `B="$P1"` and `IMG="$P1/flash.bin"`.
- Stage 2: install MeshCore from SD, **but do not complete onboarding**. Until onboarding is done the throwaway identity it creates never transmits, and it is overwritten next.
- Stage 3: rename to `mcdata`.
- Stage 4: install Bit Pirate.
- Stage 5: read into `R2`.

**8d. Write the real identity. WRITE (needs approval):**

```sh
B="$P1"
P="$R2"
SRC="$P1/flash.bin"
SRCPART=spiffs
PART=mcdata
VOL="$X/mcdata.spiffs.bin"
pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"
```

**8e. Prove it.**
- Power-cycle and boot MeshCore, then run the runbook's verification checklist with the T114.
- Switch to Bit Pirate and back three times, then repeat the identity check.
- Finally take a read and run `cardlab image verify … --expect-pubkey-prefix` with the **real** prefix.

## Acceptance

- The identity check passes after the migration and again after three guest switches.
- The guest's data persists across switches.
- **The rollback was exercised for real** (Stage 7) and restored the real identity.
- No secret material was printed, committed or written inside the repository.
- Any co-install policy is recorded (as an ADR only if it passes the three gates).

## If something goes wrong

| Symptom | Action |
|---|---|
| A gate prints no `GATE-OK`/`PGATE-OK` | Fix the reason it names; nothing was written |
| MeshCore shows onboarding after a write | **Don't complete it.** Power off, then run the Stage 7 rollback with the latest verified read |
| Launcher doesn't see the SD card (Launcher #460) | Try another card or reformat as FAT32/MBR; nothing on flash changed |
| Power lost during a Launcher partition-table write; device boot-loops | Manual download mode, then the Stage 7 rollback |
| Bit Pirate or another guest overwrote `mcdata` | Stage 7 rollback, then review the guest against the rules above |

Every rollback writes a verified full image of this device (`rgate`), so the device always returns to a known state.
