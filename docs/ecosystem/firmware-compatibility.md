# Firmware compatibility: Cardputer ADV + Cap LoRa-1262

A catalog of third-party firmware for the lab's Cardputer, in two parts:

- **[Guest catalog](#guest-catalog-under-the-resident-layout)** (2026-12-01; Bit Pirate's validation updated 2026-12-02; classes re-rated under owner policy A2, 2026-12-03; Stage 8 scope, Meshtastic's inspection and candidate leads added 2026-12-10; the held-out class added, Meshtastic 2.7.26 moved to it and the candidate leads rechecked, 2026-12-11): how each firmware behaves as a **guest** installed by M5Launcher 3.0.0 next to the resident zbruceli MeshCore and its `mcdata` partition. Per exact release asset, from upstream source and release images.
- **[Ecosystem overview](#ecosystem-overview)** (2026-11-30): what exists for the ADV and the Cap, and how well it supports them.

Every guest has a **compatibility class** and a **validation level**, defined [below](#classes-and-validation-levels). One guest, Bit Pirate v1.8, is hardware-validated, and only within the scope its row names. Everything else is desk research. Since Stage 8 of the migration (2026-12-10, #5) the lab's device runs the [assessed layout](#the-assessed-layout) with the real identity, Bit Pirate v1.8 as its guest and a [lab build of the resident](#resident-zbruceli-meshcore-v050-a06ed3a). Re-verify before installing anything: versions change quickly.

Labels: **[V]** verified in upstream source (file:line at the cited commit), a release image (SHA-256), or official docs · **[V device]** observed on the lab's Cardputer in a read-only checkpoint read, or by the owner on its screen where the text says so (rehearsal attempt 2, 2026-12-02; the disposable session, 2026-12-05 to 2026-12-07, #51; Stage 8 of the migration, 2026-12-10; the evidence is private, and the [rehearsal record](../research/m5launcher-rehearsal-attempt-2.md), #5 and #51 summarize it) · **[model]** a host model or replay of Launcher's rules: a prediction, not an observation. The inspector's placement (app slot, data partitions created, fit, layout menu) is such a replay, written **[model: inspector replay]** in text added from 2026-12-10; older rows' "[V inspector]" and "V by emulation" placement labels mean the same. **[V inspector]** alone covers facts read from the image: its digest, embedded table and app size · **[S]** community report · **[I]** inference · **[HW]** needs hardware validation · **[?]** unresolved.

## Classes and validation levels

**Policy (owner decision A2, 2026-12-03).** Classes follow these rules:

- **Protected state:** application binaries (Launcher, the resident and every guest), partition tables, identities, persistent application data, Launcher's registry and configuration, the shared NVS, SD-backed application state, and correct boot behaviour (Launcher's boot choice, `otadata`).
- **Expected changes are permitted:** an app writing its own data partition, its own NVS namespace or its own SD folder, and Launcher's install, delete and launch bookkeeping. **Unexpected destructive changes are not.**
- **Automatic destructive behaviour that affects protected state makes a guest incompatible:** at boot, on a mount failure, through a fallback, a self-update or a schedule, or as a side effect of ordinary use.
- **An operator-triggered destructive action** (a factory reset, an erase or format command, exposing the raw SD card over USB) **allows at most compatible with conditions**, and only when it is realistically avoidable (a deliberate, named choice, not a startup default or a routine keystroke) and the row names it.
- **Platform recovery paths don't count against a guest** (owner-confirmed, 2026-12-03). The framework's erase of a full or unreadable NVS (H5, "core only") is shared by Launcher, the resident and nearly every guest. It is a platform risk that the backups cover. A guest's own code that erases the shared NVS does count.
- **A runtime-unverified candidate is held out** (owner direction, 2026-12-11). When the hazard checklist finds nothing that makes a guest incompatible, but specific evidence leaves open whether it works as a guest at all, it is **held out** of the daily-use library. Only a first run in a disposable test configuration answers that question, and the owner then rates it. Desk evidence (source, inspection, a placement replay) never lifts the hold.
- **Unassessed, held-out and incompatible firmware stay out of the daily-use library.** They may be explored only in a **disposable test configuration**: no real identity or daily-use data on the device or its SD card, a verified full-flash image to restore afterwards, and each test approved as its own hardware operation.
- **Compatibility is not security isolation** ([below](#compatibility-is-not-security-isolation)).

**Compatibility class:** how one exact release asset behaves as a guest in the [assessed layout](#the-assessed-layout), rated as if `mcdata` held the real identity.

| Class | Meaning | In the daily-use library? |
|---|---|---|
| **Compatible** | Fits beside the resident, and no destructive behaviour affecting protected state was found, automatic or operator-triggered, beyond the platform recovery path. Needs no precautions beyond the [general rules](#choosing-a-guest). The other hazards in its row still apply | Yes, at that exact asset |
| **Compatible with conditions** | Fits, has no automatic destructive behaviour, and its operator-triggered destructive actions are realistically avoidable. Usable only while every condition in its row holds. A condition is something the operator does once, or never does, such as never using a factory reset | Yes, while its conditions are kept |
| **Held out** | A **runtime-unverified candidate**. The checklist found nothing that makes it incompatible, but specific evidence leaves open whether it works as a guest at all: whether it boots, runs, returns to Launcher or keeps its data. Its row names that open question and the conditions it would carry if admitted (provisional). It is never hardware-validated: a passed run in the assessed layout answers the question, and the owner then re-rates it | No. Disposable test configurations only, until a first run there answers its open question and the owner rates it |
| **Incompatible** | Automatic destructive behaviour affecting protected state: writing `mcdata`, another app's slot, the partition table or the boot choice at boot, on a mount failure, through a fallback or a self-update, or through an action that isn't realistically avoidable. Or it doesn't fit beside the resident (H7), or its author reports that Launcher installs fail | No. Disposable test configurations only |
| **Unassessed** | Anything not rated here at that exact asset: other firmware, other versions, other assets of a rated release | No. Disposable test configurations only, until assessed |

**Validation level:** how far the class has been checked. Each level includes the ones before it.

| Level | Meaning |
|---|---|
| **Source-assessed** | The [hazard checklist](#what-makes-a-guest-dangerous) was answered from upstream source at the pinned commit. The row names any gaps |
| **Binary-inspected** | Also, the pinned asset's SHA-256 was recorded and matched against upstream's digest where one is published, and the [inspector](../../research/firmware-catalog/README.md) replayed Launcher 3.0.0's install of it |
| **Hardware-validated** (scope) | Also, observed on the lab's device in the assessed layout, **for the named scope only**. Everything outside that scope is unvalidated |

- **A class is a desk-research finding** until it is hardware-validated, and afterwards only within the validated scope. "No mechanism found" means none was found in that version's source, not that none exists.
- **No class is hardware proof.** Compatible, compatible with conditions and held out each say what the desk evidence found. Only a hardware-validated level, within its named scope, reports an observation on the device.

### Compatibility is not security isolation

Every guest runs with full access to the flash. Nothing on the device stops a guest, another version of it, or a code path this review missed from writing `mcdata`. The verified flash images and the [restore path](../guides/meshcore-identity-backup.md) remain the protection.

## At a glance

Classes as of 2026-12-03, under [policy A2](#classes-and-validation-levels); the held-out class as of 2026-12-11. The exact assets, conditions and evidence are in the [guest table](#guest-catalog-under-the-resident-layout).

| Class | Guests | Validation |
|---|---|---|
| **Compatible** | NEMO v3.2.2 | Binary-inspected |
| **Compatible with conditions** | ESP32 Bit Pirate v1.8 (never its USB mass-storage mode) | **Hardware-validated**: install, storage persistence and profile load beside a disposable identity (2026-12-02). In Stage 8 (2026-12-10): installed (8d) beside the stock resident and a temporary identity; save, three switches and reload (8h) beside the real identity and the lab build. One crash (2026-12-02) is unexplained; radio, Bluetooth, Wi-Fi and peripherals are not validated ([scope](#esp32-bit-pirate-v18-8a91778)) |
| | Ratspeak 2.3.5 `cardputer-standalone-launcher.bin` · Bruce 1.16.1 · MicroHydra v2.6-preview · MicroPython v1.29.0 (its [free-flash](#micropython-v1290-esp32_generic_s3-0fd6c57) condition is mandatory) · Picoware v2.6.0 · Evil-Cardputer v1.5.9 · PocketWUI v2.2.0 (app-only) · NVS Manager v1.0.0 (app-only) · MultiMote MeshCore 2026.10.1 (app-only) · M5Stack UserDemo ADV-V0.3 | Binary-inspected |
| **Held out** | Meshtastic 2.7.26: a runtime-unverified candidate. Whether it runs as a Launcher guest at all is unknown, and a fork on its core reports that Launcher installs fail ([note](#meshtastic-2726-54e0d8d-and-meshtastic-adv-v112-ec63cc3)) | Binary-inspected (2026-12-10): image facts and a placement replay only. Never run on the device |
| **Incompatible** | Reaches `mcdata`, another app's slot, the partition table or the boot choice: ESP32 Marauder v1.21.0 · BreezyBox v1.4.1 · M5Apps 2.7 · roro9stack v0.36.0 · arthubhub MeshCore v1.0.0 (all four assets) · Stachugit MeshCore v1.10 · Ratspeak `cardputer-rnode.bin` | Binary-inspected |
| | Doesn't fit (H7), or Launcher installs reported to fail: Bruce 1.17 · UIFlow2 2.5.5 · Meshtastic-ADV v1.1.2 | Binary-inspected |
| **Unassessed** | Everything else. That includes newer versions (Bit Pirate after v1.8, Bruce `dev`, Ratspeak 2.3.6 to 2.3.8), the [candidate leads](#candidate-leads-not-rated-2026-12-10) (Cypher Flock, Wi-Fi & BLE Radar ADV, M5Knife, SquachWatch, GhostBLE, cypher-airtag), the other assets of rated releases (Ratspeak `cardputer-standalone.bin` and `cardputer-full.bin`, PocketWUI's full-flash image, NVS Manager's `-ERASES-NVS` image, MultiMote's merged image), and any future official MeshCore ADV build | None |

## Choosing a guest

1. **Pick from [at a glance](#at-a-glance)**: a compatible guest, or one compatible with conditions whose conditions you will keep. Only these two classes make up the **daily-use library**. Then read its row and note. A [held-out](#classes-and-validation-levels) guest (Meshtastic 2.7.26) is not in it: run it only in a disposable test configuration, as its own approved hardware step.
2. **Use the exact asset.** Download the named file from the pinned release and compare its full SHA-256 with the [image table](../../research/firmware-catalog/README.md#images) before copying it to SD. Another file, version or digest is unassessed.
3. **One guest at a time.** Each row is rated as the only guest. With Bit Pirate installed as the first guest, only 0x60000 stays free, and the smallest catalogued app slot is 0xA0000, so any further install brings up Launcher's layout menu (H7) [V inspector]. Cancel it. That is the device's state since Stage 8: any other guest needs Bit Pirate deleted first. In the migrated layout, deleting or replacing an app can destroy or misattribute data, so it needs a reviewed plan first (#77).
4. **General rules for every guest**, on top of its row's conditions:
   - the [migration guide's rules](../guides/m5launcher-migration.md#rules-while-launcher-is-installed), including a checkpoint read after every layout change;
   - never use a factory reset, NVS erase or explicit format command, in a guest or in the resident (MeshCore's on-device reset formats `mcdata`; its phone-app reset also erases the shared NVS): most erase the shared NVS (H5), and some format storage;
   - never expose the SD card over USB (mass storage, "drive mode"; H6);
   - follow the [RF rules](../guides/m5launcher-migration.md#radio-cap-and-antenna) before any transmission. No guest's radio use has been validated.
5. **Anything not in the table is unassessed.** Don't install it beside the real identity; explore it only in a [disposable test configuration](#classes-and-validation-levels).

## Maintaining the catalog

- **The binary columns are reproducible.** App slot, data partitions and fit come from [`research/firmware-catalog/`](../../research/firmware-catalog/README.md), which reads each pinned release image as data and replays Launcher's install rules. `results/images.json` holds the per-image output.
- **To add or update a firmware:** pin the tag, commit and asset digest; run the inspector on the asset; then answer the [hazard checklist](#what-makes-a-guest-dangerous) from source, citing file:line at that commit. Add a row with its class and validation level, and a short note. Change a class only with a citation and under the [policy](#classes-and-validation-levels), and raise a validation level only with evidence of that level.
- **Holding a guest out.** Use [held out](#classes-and-validation-levels) only when the checklist found nothing that makes the guest incompatible and specific evidence (an author's or a fork's report, an exit path the source can't settle) leaves open whether it works as a guest. Its row names the open question, the provisional conditions and the evidence of its level. The hold ends only with a recorded first run in a disposable test configuration and the owner's rating. A new inspection, model or source read never ends it.
- **Structured data for #6** (the firmware manifest): the manifest's fields map onto this table's columns, including the class and the validation level. The inspector's JSON already carries digests, tables and Launcher plans. The behaviour columns stay here until #6 defines its schema.

## The assessed layout

Launcher 3.0.0 (`4b06de6`; `Launcher-m5stack-cardputer.bin`, SHA-256 `de1f3f28…`) occupies `app0` (test, 0x10000) and keeps one shared `nvs` (0x9000, 0x5000) and one shared `coredump` (0x160000). zbruceli MeshCore v0.5.0 (`a06ed3a`; `meshcore-cardputer-v0.5.0.bin`, `f84e4a48…`) sits in `meshco` (ota_0, 0x170000) and keeps its identity in `mcdata` (SPIFFS subtype, 0x70000 at 0x2E0000). MeshCore mounts **the first SPIFFS-subtype partition, whatever its label**, so `mcdata` must stay the first and lowest-offset one. A guest gets the next OTA slot and, if it declares one, a `spiffs` partition above `mcdata`. **0x4B0000 (4.69 MiB) is free** for the first guest. Launcher never deletes `spiffs` (H10), so **0x440000** remains for every later guest that reuses it. Details: [migration guide](../guides/m5launcher-migration.md#why-this-layout-works). Full digests: [image table](../../research/firmware-catalog/README.md#images).

- **Tested on the device:** rehearsal attempt 2 built this layout on the lab's Cardputer and ran Bit Pirate v1.8 as the first guest, Cap removed [V device]. Bit Pirate's `spiffs` landed at 0x730000, as the inspector predicts.
- **Two states are modelled:** the first guest (0x4B0000 free), and a later guest after a deleted guest's `spiffs` survived (0x440000 free).
- **In use since Stage 8 (2026-12-10, #5):** the lab's device runs this layout with the real identity in `mcdata`, Bit Pirate v1.8 as the first guest (`bitpir`, ota_1, 0x3E0000 at 0x350000; `spiffs` 0x70000 at 0x730000) and the [lab build of the resident](#resident-zbruceli-meshcore-v050-a06ed3a) [V device]. Only 0x60000 is free. Deleting Bit Pirate leaves its `spiffs` (H10), which Launcher's delete moves down to 0x350000, giving the *later* state [model: a host replay of Launcher 3.0.0's delete rules, 2026-12-10; not run on the device].
- **The resident's lab build changes no guest mechanism**, so the classes, rated against the stock asset, stand ([note](#resident-zbruceli-meshcore-v050-a06ed3a)).
- **A class doesn't carry over** to another Launcher version, a resized or moved `mcdata`, another resident, or two guests at once. Launcher 3.1.0 (released upstream 2026-12-08) is unassessed for this device; the device and every class here are on 3.0.0.

## What makes a guest dangerous

Each item is a mechanism found in source. The guest table says which apply.

| # | Hazard | Mechanism | Effect under our layout |
|---|---|---|---|
| H1 | **Mounts SPIFFS without a label** | Arduino `SPIFFS.begin()` defaults to a NULL label [V arduino-esp32 2.0.17 `SPIFFS.h:27`]; with a NULL label ESP-IDF looks up the first SPIFFS-subtype partition [V ESP-IDF v4.4.7 `esp_spiffs.c:163-166`] | Opens **`mcdata`**. It shares the identity's filesystem, and any mount failure with format-on-fail **formats the identity** |
| H2 | **Filesystem-image update** (`U_SPIFFS`, `U_FLASHFS`) | arduino-esp32 **3.3.2 and later ignore the `label` argument** of `Update.begin`. The command alone picks the partition: `U_SPIFFS` writes the first SPIFFS-subtype partition, and `U_FLASHFS` does the same, falling back to the first FAT, then LittleFS, partition only when there is no SPIFFS one. **Source:** every release tag from 3.3.2 to 3.3.13, 4.0.0 and `master` `6793dff027` looks partitions up with a NULL label only [V tags 3.3.1–3.3.13 and 4.0.0 checked 2026-12-06; 3.3.13, 4.0.0 and `master` `Updater.cpp:204` `(void)label`, `:271,292-297`]. The regression is from arduino-esp32 #11856, commit `ef453a5832`, first released in 3.3.2: 3.3.1 passes the label at `Updater.cpp:157`, 3.3.2 passes NULL there. 3.3.3 added `(void)label` (#11920). **Hardware (2026-12-04, one disposable ESP32-S3 test board, not the Cardputer):** reproduced on 3.3.2, 3.3.13 and 4.0.0, where labelled `U_SPIFFS` and `U_FLASHFS` requests, made as direct `Update.begin()` calls, wrote the first SPIFFS partition. 3.3.1, the control, honoured a label that names a SPIFFS partition. A label matching none (a missing label, or one naming a non-SPIFFS partition) fell back to the first FAT partition, 3.3.1's older behaviour, not a rejection ([esp32-lab #2](https://github.com/skwid138/esp32-lab/pull/2), cases 7–9). The 3.3.x releases between 3.3.2 and 3.3.13 are affected by the source check, not by a hardware run. ArduinoOTA's network update and `U_FATFS` were not run; their behaviour is inferred from source [I]. On 2.0.x a NULL label does the same [V 2.0.17 `Updater.cpp:141-142`] | An ArduinoOTA, web or SD "filesystem update" **overwrites `mcdata`**, even if the firmware passes a label |
| H3 | **Self-update or boot switching** | `Update.begin(U_FLASH)` and `esp_ota_begin` target `esp_ota_get_next_update_partition(NULL)`: the next OTA subtype after the running app, wrapping to `ota_0` [V ESP-IDF v5.5.4 `esp_ota_ops.c:737-781`] | Overwrites **another installed app**, usually MeshCore's `ota_0`, then may set it as the boot app. `mcdata` survives; the resident app does not |
| H4 | **Writes the partition table or raw flash** | Firmware-specific | Can destroy Launcher's layout, including `mcdata` |
| H5 | **Erases the shared NVS** | arduino-esp32's `initArduino()` erases the whole first `nvs` partition on `ESP_ERR_NVS_NO_FREE_PAGES` or `NEW_VERSION_FOUND` [V 2.0.17 `esp32-hal-misc.c:250-253`; 3.3.7 `:329-332`; 3.3.9 `:332-335`]; most ESP-IDF and MicroPython startups do the same; some firmwares call `nvs_flash_erase()` on factory reset | Loses Launcher's settings and app registry (names, data links, backup numbers [V Launcher `app_registry.cpp:19-115`]), every guest's settings and BLE bonds. **Not** the MeshCore identity (it is in SPIFFS), and not Launcher's install decisions, which read the partition table [V `partition_install_layout.cpp:84-87,117`] |
| H6 | **Formats or exposes the SD card** | SD format calls; USB mass-storage modes that hand raw sectors to the host | The SD card holds firmware images and, later, the guest-environment store |
| H7 | **Doesn't fit beside the resident** | App slot + new data partitions > free space | Launcher shows its **layout menu**. Its "Use … partition" choice overwrites an app slot (MeshCore's, for small guests); its "Remove … data" choices **drop `mcdata`** [V `partition_install_layout.cpp:183-306,392`; `partition_table_model.cpp:862-885`] |
| H8 | **Multi-app image** | Launcher installs only the first factory/ota_0/test app of a merged image [V `sd_functions.cpp:829-849`] | Dual-boot or bundled-launcher features switch into **whatever app Launcher put in that slot** |
| H9 | **Claims unallocated flash** | MicroPython ≥ v1.26.0 registers a RAM-only `vfs` from the end of the last partition to the end of flash when no `vfs`/`ffat` exists [V v1.29.0 `ports/esp32/main.c:255-275`; added in `2a0e2b578265`] | Its filesystem lives in space Launcher will hand to the next install, unerased. It can't reach `mcdata` ([details](#micropython-v1290-esp32_generic_s3-0fd6c57)) |
| H10 | **Inherits the surviving `spiffs`** | Launcher never deletes `spiffs` and reuses it by label without erasing [V `app_registry.cpp:426-428`; `partition_install_layout.cpp:20-26`] | A new guest mounts the previous guest's files. Another LittleFS guest shares them; a SPIFFS guest that opens `spiffs` by label formats them; web file managers expose them |

**Negative results** (mechanisms checked and ruled out) [V]:
- **NVS format versions match.** ESP-IDF v4.4.7, v5.5.4 and v6.1.1 all use NVS page version 0xfe (v4.4.7 `nvs_page.hpp:50`; v5.5.4 `nvs_constants.h:33`, checked at `nvs_page.cpp:74`; v6.1.1 `nvs_constants.h:30`), so NVS written by Launcher (IDF 5.5) or an IDF 6.1 guest cannot trigger `NEW_VERSION_FOUND` in IDF 4.4 guests such as MeshCore. Only pre-IDF-4.0 firmware could. `NO_FREE_PAGES` (a full NVS) remains the realistic trigger.
- **LittleFS can't reach `mcdata` by default.** Arduino's LittleFS defaults to the label `spiffs` (`LittleFS.h:27`); with a NULL label, esp_littlefs looks up the first **LittleFS-subtype (0x83)** partition (v1.20.0 `esp_littlefs.c:799-810,1097-1108`); and an empty-string label matches no labelled partition (ESP-IDF v5.5.4 `partition.c:343`).
- **An NVS wipe doesn't trigger Launcher's silent data removal.** That path runs only when the partition table holds no other OTA app.
- **Launcher never formats the SD card** (no format or mkfs call in `src/` at 3.0.0).

## Guest catalog under the resident layout

**Install** columns come from the [inspector](../../research/firmware-catalog/README.md) [V by emulation of Launcher 3.0.0; V device only for Bit Pirate as the first guest]. "First" = the first guest (0x4B0000 free); "later" = a guest after another was deleted (0x440000 free, `spiffs` reused). The SHA-256 prefix identifies the asset; check the full digest in the [image table](../../research/firmware-catalog/README.md#images). Classes and validation levels are [defined above](#classes-and-validation-levels).

| Firmware · version · asset (SHA-256 prefix) | Install beside the resident | Finds its data | Formats | Other hazards | Class and conditions | Validation |
|---|---|---|---|---|---|---|
| *Resident:* **zbruceli MeshCore v0.5.0** · `meshcore-cardputer-v0.5.0.bin` (`f84e4a48`) | Merged. Slot 0x170000 + `spiffs` 0x70000 (renamed `mcdata`) | SPIFFS, NULL label: first SPIFFS subtype | At boot, on mount failure | H5: the phone app's factory reset erases all NVS | Resident | Hardware-validated as the resident: `mcdata` unchanged through every guest step of rehearsal attempt 2; radio and Bluetooth with the Cap fitted, with a disposable identity, in the disposable session's S1 (2026-12-06, #51; owner-observed) [V device]. Since Stage 8 (2026-12-10) the device's resident is a [lab build](#resident-zbruceli-meshcore-v050-a06ed3a) of it, not this asset |
| **ESP32 Bit Pirate v1.8** · `bit_pirate_18_cardputer-adv.bin` (`822f66b8`) | Merged. Slot 0x3E0000 + `spiffs` 0x70000. Fits first and later | LittleFS, label `spiffs` | On demand only (storage features, web terminal) | H5 (core only), H6 (USB raw SD), H10 | **Compatible with conditions**: never use its USB mass-storage mode (it hands the raw SD card to the host) | **Hardware-validated**: install, storage persistence and profile load beside a disposable identity (rehearsal attempt 2, 2026-12-02). In Stage 8 (2026-12-10): installed (8d) beside the stock resident and a temporary identity; save, three switches and reload (8h) beside the real identity and the lab build ([scope](#esp32-bit-pirate-v18-8a91778)) [V device]. The Cap was removed whenever it ran. A core dump during the 2026-12-02 profile load is unexplained; Stage 8 wrote none. Radio, Bluetooth, Wi-Fi and peripherals not validated |
| **Bruce 1.17** · `Bruce-m5stack-cardputer.bin` (`b5609a1f`) | Merged. Slot 0x450000 + `spiffs`. **Doesn't fit** (needs 0x4C0000; later 0x450000 of 0x440000) | LittleFS, label `spiffs` | At boot | H7, H5, H6 (raw SD, selectable at startup), H10; ADV regressions open; Cap pin conflicts | **Incompatible** (H7: doesn't fit) | Binary-inspected |
| **Bruce 1.16.1** · same asset name (`e0a06966`) | Merged. Slot 0x3F0000 + `spiffs`. Fits first and later | LittleFS, label `spiffs` | At boot | H5, H6, H10; Cap pin conflicts | **Compatible with conditions**: no Bruce radio features while the Cap LoRa is attached; never use Mass Storage, and never choose it as the startup app; never run the pwnagotchi spam feature (its code erases all NVS when it is full) | Binary-inspected |
| **ESP32 Marauder v1.21.0** · `esp32_marauder_v1_21_0_20261120_m5cardputer_adv.bin` (`018968c0`) | App-only. Slot 0x1B0000, no data partition. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot | **H1**, **H3** (SD self-update wraps to MeshCore's slot) | **Incompatible** (H1, H3) | Binary-inspected |
| **MicroHydra v2.6-preview** · `CARDPUTER_ADV.bin` (`2ef98f06`) | Merged. Slot 0x250000 + FAT `vfs` 0x70000 (unerased). Fits first and later | LittleFS on label `vfs` | Only if the first sector is 0xFF; else hangs | H5; Python apps get raw flash access; Wi-Fi password to SD | **Compatible with conditions**: Format `vfs` in Partition Manager before its first boot; install only Python apps you trust | Binary-inspected |
| **MicroPython v1.29.0** ESP32_GENERIC_S3 · `ESP32_GENERIC_S3-20260824-v1.29.0.bin` (`1dd9dcd2`) | Merged. Slot 0x1B0000, **no data partition**. Fits | Label `vfs`, else **H9**: free flash after the last partition | Only if that region starts with 0xFF | H9, H5; user code has raw flash access | **Compatible with conditions**: add and Format a `vfs` data partition before its first boot ([why](#micropython-v1290-esp32_generic_s3-0fd6c57)); without it, incompatible. Run only code you trust | Binary-inspected; the `vfs` precaution is untested [HW] |
| **Picoware v2.6.0** · `Picoware-Cardputer.bin` (`8f12dcbb`, repository file) | App-only. Slot 0x2B0000. Fits | As MicroPython (**H9**) [I] | As MicroPython | H9, H5; plain-text secrets on SD; no automatic download-mode reset | **Compatible with conditions**: as MicroPython | Binary-inspected; H9 inferred from its MicroPython base |
| **UIFlow2 2.5.5** · `uiflow-a61a294-esp32s3-8mb-cardputeradv-v2.5.5-20261118.bin` (`4144d3a2`) | Merged. Slot 0x4E0000 + FAT `sys` 0x100000 + `vfs` 0x70000. **Doesn't fit** (needs 0x650000) | Labels `sys`, `vfs` | `vfs`, unconditionally, on any mount error | H7, H5; open cloud-REPL issue #130 | **Incompatible** (H7: doesn't fit) | Binary-inspected |
| **BreezyBox v1.4.1** · `breezybox_cardputer.bin` (`a6f2338f`) | Merged. Slot 0x240000 + `spiffs` 0x70000 **with a LittleFS payload** (copy prompt). Fits first and later | LittleFS on `spiffs`, then `storage`, then **scans every data partition** | Each candidate, on mount failure | **H1 by fallback:** formats `mcdata` if `spiffs` is missing or won't mount and format; H5 at boot; H10 | **Incompatible**: the fallback runs automatically at boot ([why](#breezybox-v141-0a168b2)) | Binary-inspected |
| **NEMO v3.2.2** · `M5Nemo-v3.2.2-M5Cardputer.bin` (`90e65f8c`) | Merged (4 MB layout). Slot 0x230000 + unused `spiffs`. Fits | None (NVS `eeprom`) | — | H5 (core only) | **Compatible** | Binary-inspected |
| **Evil-Cardputer v1.5.9** · `Evil-Cardputer-v1-5-9.bin` (`bf6b2718`, repository file) | Merged. Slot 0x3F0000 + `spiffs`. Fits first and later | None reachable (latent NULL-label SPIFFS) | — | Erases the shared coredump at boot; H5 and H6 on demand | **Compatible with conditions**: read out any core dump you still need before running it; never use its pwnagotchi NVS erase or its SD-to-USB mode | Binary-inspected (repository file) |
| **M5Apps 2.7** · `M5Apps_2.7_full.bin` (`04a87f93`) | Merged. Slot 0x170000. Fits | Its own `apps_nvs` (absent) | — | **H4**: rewrites the partition table and otadata | **Incompatible** (H4) | Binary-inspected |
| **PocketWUI v2.2.0** · `PocketWUI.bin` (`d182bea6`, app-only) | App-only. Slot 0x170000. Fits | None | — | H6 (raw SD "drive mode"); no serial console while running | **Compatible with conditions**: never use drive mode; host recovery only through download mode | Binary-inspected |
| **NVS Manager v1.0.0** · `nvs-manager-1.0.0-cardputer-launcher.bin` (`720fd5c1`) | App-only. Slot 0xA0000. Fits | None | — | Operator can erase any namespace; SD backups hold secrets | **Compatible with conditions**: never erase Launcher's namespaces and never raw-restore NVS: Launcher's registry decides what a delete erases | Binary-inspected |
| *Not available:* **MeshCore official** companion-v1.18.0 (`81dbae5`) | No Cardputer ADV variant; PR #2496 open and unmerged (2026-12-01) | — | — | Any ESP32 companion build is H1 and H5 | **No ADV build.** A port of the stock companion: **incompatible** (H1) | Source-assessed |
| **Meshtastic 2.7.26** · ADV `factory.bin` from `firmware-esp32s3-2.7.26.54e0d8d.zip` (`fcac1774`; digests re-verified 2026-12-10) | Merged; its own table gives `spiffs` 0x180000 [V inspector]. Under Launcher: slot 0x220000 + `spiffs` 0x70000, no payload copied; fits first and later; beside Bit Pirate, as on the device since Stage 8, the layout menu (H7) [model: inspector replay] | LittleFS, label `spiffs` | At boot, on mount failure | H5 (its full factory reset, from an admin client such as the phone app), H10 (a deleted guest's `spiffs`); OTA reboots into `ota_1` only if a MeshtasticOTA loader is there | **Held out**: a runtime-unverified candidate. Open question: whether it runs as a Launcher guest at all, returns to Launcher and keeps its data in a 0x70000 `spiffs` [?]. Provisional conditions if the owner admits it: never its full factory reset; set the US region before any transmission | Binary-inspected (2026-12-10). Never run on the device: the inspector shows where Launcher would put it, not that it runs. Held out of the daily-use library until a first run in a disposable test configuration |
| **Meshtastic-ADV v1.1.2** · `meshtastic-adv-v1.1.2.factory.bin` (`b8a47281`); `meshtastic-adv-cardputer-adv-merged.bin` (`533ad666`) | factory: slot 0x220000 + empty `font` + `spiffs`. Fits. merged: `font` payload 0x230000, **doesn't fit** | LittleFS `spiffs`; fonts read from label `font` | At boot | Author says Launcher installs fail; private keys synced to SD in plain text automatically; H5, H10 | **Incompatible**: Launcher installs reported to fail; the merged image doesn't fit (H7) | Binary-inspected |
| **arthubhub MeshCore v1.0.0** · `cardputer_adv_standalone-v1.0.0.bin` (`28e8894d`), `_standalone_map` (`914f97aa`), `_dual` (`b349e126`) | standalone(_map): slot 0x100000 + `spiffs` **"use remaining"** (all free flash). dual: only its first app is installed (H8). Fit | LittleFS, label `spiffs` | Any unmountable content, at boot | H8 (switches boot slot under Launcher), H10; standalone's `spiffs` survives and starves later guests (H7) | **Incompatible**: under Launcher it runs from `ota_1`, so three presses of its back key within 3 s switch the boot choice to MeshCore's slot and restart, bypassing Launcher; that isn't realistically avoidable ([why](#arthubhub-meshcore-v100-75b5ee3)) | Binary-inspected |
| arthubhub MeshCore v1.0.0 · `cardputer_adv_companion_ble-v1.0.0.bin` (`c6c54178`) | Merged. Slot 0x160000 + `spiffs`. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot | H1, H5; would use the resident's identity files | **Incompatible** (H1) | Binary-inspected |
| **MultiMote MeshCore 2026.10.1** · `cardputer_adv_companion_radio_ble-v1.17.1-2026.10.1.bin` (`99318001`, app-only) | App-only. Slot 0x160000. Fits | The SD card (identity at the SD root, unencrypted) | — | Factory reset erases all NVS [V] and probably formats `mcdata` [I] | **Compatible with conditions**: never use its factory reset, on the device or from the phone app [I] | Binary-inspected; the factory reset's format target is unconfirmed [?] |
| **Stachugit MeshCore v1.10** · `firmware_CapLoRa1262.bin` (`54e9dbf1`, 8 MiB padded) | Merged. Slot 0x160000 + `spiffs`. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot; UI factory reset | H1 | **Incompatible** (H1) | Binary-inspected |
| **Ratspeak 2.3.5** · `cardputer-standalone-launcher.bin` (`5ed50f0f`) | Merged. Slot 0x1F0000 + `littlefs` (SPIFFS subtype, linked to the app) 0x70000. Fits | LittleFS, label `littlefs`, then `spiffs` | Only a blank partition; otherwise asks | H5 on a confirmed factory reset; deleting the app erases `littlefs` | **Compatible with conditions**: never use its factory reset (it erases the shared NVS) | Binary-inspected |
| Ratspeak 2.3.5 · `cardputer-rnode.bin` (`0b919534`) | Merged. Slot 0x190000 + `spiffs`. Fits | RNode console mode: **SPIFFS, NULL label** | On mount failure | H1 | **Incompatible** (H1) | Binary-inspected |
| **roro9stack v0.36.0** · `roro9stack-v0.36.0-factory.bin` (`3a7b12fe`) | Merged OTA pair: only `app0` installed. Slot 0x2E0000 + `spiffs`. Fits | No flash filesystem found [I, partial review] | — | **H3**: signed OTA to the next slot (wraps to MeshCore's); rollback rewrites otadata; whole-card SD format on request (H6); EU868-only TX | **Incompatible** (H3) | Binary-inspected; source review partial |
| **M5Stack UserDemo ADV-V0.3** · `K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin` (`7bb15324`) | Merged. Slot 0x290000, no data partition. Fits | None | — | H5 at startup; LoRa fixed at 868.0 MHz, and "GPS mode" sends the position about every second | **Compatible with conditions**: never use LoRa Chat or GPS mode in the US (fixed 868.0 MHz) | Binary-inspected |

### Per-firmware notes

Citations are file:line at the pinned commit in the table. Upstream URLs are in [Upstream links](#upstream-links).

#### Resident: zbruceli MeshCore v0.5.0 (`a06ed3a`)

- **Mount:** `SPIFFS.begin(false)`, then `SPIFFS.begin(true)` on failure, which formats (`src/main.cpp:256-262`). NULL label, so the first SPIFFS-subtype partition. Arduino 2.0.17, IDF v4.4.7 [V].
- **Other wipes:** the on-device factory reset formats SPIFFS only (`src/store.cpp:230-233`). The MeshCore phone app's factory reset (`CMD_FACTORY_RESET`) also calls `nvs_flash_erase()`, which wipes **Launcher's and every guest's NVS** (engine `81dbae5` `examples/companion_radio/DataStore.cpp:166-177`, `MyMesh.cpp:1965-1970`) [V].
- **SD:** mounted only while wardrive logging, never formatted (`src/target.cpp:202`; `format_if_empty` defaults to false, arduino 2.0.17 `SD.h:31`) [V].
- **No OTA, no partition writes** [V grep]. USB-Serial-JTAG console (`platformio.ini:16-17`) [V].
- **The deployed resident since Stage 8 (2026-12-10, #5) is a lab build, `0.5.0-lab.1+8f9fc03b`:** this release's source plus the lab's two fork changes, `fix/no-silent-format` and `feat/data-partition-by-label`, built with `DATA_PARTITION="mcdata"` and `DATA_PARTITION_STRICT=1` ([MeshCore builds](../../research/meshcore-builds/README.md); the fork PRs are tracked in #29). It is stricter about its own data than the stock asset [V fork source, combined tree `e34760b`]:
  - it opens `mcdata` by its label only, never another SPIFFS partition, and stops with nothing changed when that partition is missing or ambiguous;
  - when `mcdata` doesn't mount, it formats only a verifiably blank partition. Anything else needs the owner's go-ahead on a warning screen, and declining powers off with the data untouched.

  Its refusal of a missing `mcdata` passed on disposable data in the disposable session (2026-12-07, #51) [V device]; the warning screen for an unmountable `mcdata` has never run on hardware. Stage 8 exercised only normal operation with the real identity. This evidence is for the combined build, never for either fork change alone.
- **The lab build changes no guest mechanism.** H1 and H2 guests still reach the first SPIFFS-subtype partition, which is `mcdata`, and the phone app's factory reset still erases all NVS [I: the same MeshCore engine, `81dbae5`]. So the layout keeps `mcdata` first and lowest, and every class stands.

#### ESP32 Bit Pirate v1.8 (`8a91778`)

- **Mount:** LittleFS with the default label `spiffs`, format-on-fail, **only on demand**: storage features and the Wi-Fi web terminal (`src/Services/LittleFsService.cpp:7-16`; call sites in `HttpServer.cpp`, `ProfileShell.cpp`, `SysInfoShell.cpp`) [V].
- **Explicit format** (`LittleFsService.cpp:267-272`) formats the stored label `spiffs`. Its remount passes an empty label, which matches no partition and fails without formatting [V; see negative results].
- **NVS:** `wifi_settings` (SSID and password in plain text). Its own code never erases NVS (`SdrCaptureService.cpp:154-155`: "Never erase the user's NVS"); the Arduino core still does when NVS is full [V].
- **USB:** TinyUSB (`ARDUINO_USB_MODE=0`, `platformio.ini:26-31`), so no USB-Serial-JTAG while it runs; use download mode for host steps. Its USB mass-storage mode hands the raw SD card to the host (`UsbS3Service.cpp:183-234`) [V].
- **Class under policy A2:** compatible with conditions. The mass-storage mode is an operator-triggered action that puts SD-backed state at risk, and it is avoidable (a deliberate menu choice), so it becomes a named condition. Its explicit format touches only its own `spiffs`, which is an expected change. The hardware validation below is unchanged.
- **Pins:** ADV `PROTECTED_PINS` omits the internal I2C (8/9) and keyboard interrupt (11) (`platformio.ini:294`) [V]. Cap RF-switch support is on `main`, not v1.8.
- **No storage changes on `main` since v1.8** (GitHub compare, 2026-12-01: 35 commits; LittleFS read-buffer size only) [V].
- **Hardware validation** ([rehearsal attempt 2](../research/m5launcher-rehearsal-attempt-2.md), 2026-12-02, #5). One Cardputer ADV, the [assessed layout](#the-assessed-layout) with Bit Pirate as the first guest, Cap removed, the pinned asset `822f66b8…`. The flash observations come from read-only full-flash checkpoint reads; the profile load was observed on the device [V device].
  - **Installation:** installed from SD by Launcher with its own `spiffs` (0x70000 at 0x730000). The installed app slot equals the pinned asset's app image byte for byte (with a 0xFF tail), so Launcher didn't transform it. Its first boot wrote nothing.
  - **Storage persistence:** the first profile save formatted its own `spiffs` as LittleFS. The partition's bytes then stayed identical across three MeshCore ↔ Bit Pirate switches through Launcher.
  - **Profile load:** the saved profile loaded successfully, judged at application level.
  - **The resident:** MeshCore's data stayed byte-identical through a delete of Bit Pirate ("Remove Without Backup"), its reinstall, the profile save, the switches and the load. This shows that these versions coexist in this layout, not that anything prevents Bit Pirate from writing MeshCore's data.
- **Hardware validation in Stage 8 of the migration** (2026-12-10, #5): the same asset in the same layout. It was installed before the real identity was written; its storage steps then ran beside the **real identity** and the [lab-build resident](#resident-zbruceli-meshcore-v050-a06ed3a). The Cap was removed whenever Bit Pirate ran; it was fitted only for MeshCore's mesh test [V device]:
  - **Installation (8d):** from SD, with its own `spiffs` (0x70000 at 0x730000), beside the **stock** v0.5.0 resident and a temporary identity. The guest's stale `spiffs` bytes were then erased (8e2), and the lab build (8e3) and the real identity (8f) written.
  - **Storage persistence (8h):** its first profile save, beside the real identity and the lab build, formatted that `spiffs` as LittleFS. The guest filesystem then stayed byte-identical across three MeshCore ↔ Bit Pirate switches, MeshCore's mesh test (8i) and the final read (8j).
  - **Profile load (8h):** the saved profile reloaded, judged at application level.
  - **The resident:** the real identity and every other MeshCore file were unchanged by the 8h steps, and no core dump was written.
  - Most launches used Launcher's digit shortcuts; the reload used the tile's Launch.
- **Recorded but unexplained:** during the profile-load run an ESP-IDF core dump was written whose note names Bit Pirate v1.8's ELF. The profile still loaded, and the dump touched only the core-dump partition, NVS bookkeeping and `otadata`. It hasn't been decoded, so the cause is unknown [?]. Decoding it is deferred.
- **Not validated** (in either run): radio (the Cap was removed), Bluetooth, Wi-Fi and its web terminal, USB mass storage, the bus and peripheral tools (UART, I2C, SPI, 1-Wire, JTAG scan, logic analyser), and every other function [HW].
- **Tooling:** the first saved-guest checkpoint misread the new LittleFS, written over leftover SPIFFS block headers, as unformatted. That was a `cardlab` false negative, fixed in #37/#38; the same read then passed.
- **Earlier:** in rehearsal attempt 1 it shared MeshCore's partition because the rename hadn't been written, which lost a disposable identity ([findings](../research/m5launcher-rehearsal-attempt-1.md)). That was a layout error, not a Bit Pirate defect.

#### Bruce 1.17 (`2b6ba4d`) and 1.16.1 (`ba519c9`)

- **Mount:** LittleFS, label `spiffs`; boot formats on mount failure (`src/main.cpp:182-185`; 1.16.1 `:190-192`). No SPIFFS or FFat use [V grep].
- **1.17 doesn't fit** beside the resident (app slot 0x450000). **1.16.1 fits** (0x3F0000). The ADV memory regressions (#3090, #3108) are still open, with fixes only on `dev` and no 1.17.x release (2026-12-01) [V].
- **NVS:** `clock`, `ble_spam`, `u2f` (a FIDO secret). The pwnagotchi spam feature erases all NVS on `NO_FREE_PAGES` (`src/modules/pwnagotchi/spam.cpp:371-374`) [V].
- **SD / USB:** "Mass Storage" exposes the raw SD card (`src/core/massStorage.cpp:56-72`) and can be chosen as the **startup app** (`startup_app.cpp:38`), in both versions [V]. Settings mirror to SD `/bruce.conf` (contains Wi-Fi and web-UI passwords).
- **No OTA, no `Update` use** [V grep].
- **Cap LoRa:** defaults to SX1276 at 434.5 MHz with no BUSY pin and no RF switch (`src/modules/lora/LoRaRF.cpp:46-70`) [V].
- **Its Cap CC1101 preset drives Cap LoRa pins.** It sets G3 high and G6 as a high output, then talks on CS G5 (`src/modules/rf/rf_utils.cpp:240-249`; `boards/m5stack-cardputer/m5stack-cardputer.ini:92-95`) [V]. On the Cap LoRa those are the SX1262's reset, **BUSY (an output of the radio)** and chip select, so the radio and the ESP32 could drive G6 against each other [I][HW]. Don't use Bruce's radio features with the Cap LoRa attached.

#### ESP32 Marauder v1.21.0 (`d9197cf`)

- **Mount:** `SPIFFS.begin(FORMAT_SPIFFS_IF_FAILED)` with the macro `true`, at boot (`esp32_marauder/settings.cpp:122-124`, `settings.h:12`, `esp32_marauder.ino:437`). **NULL label: it opens `mcdata`** and writes `/settings.json` there. If the volume doesn't mount for it, it formats the identity [V code; HW for which happens].
- **App-only image**, so Launcher creates no partition for it, and nothing else would be found.
- **Self-update from SD** (`/update.bin`, `SDInterface.cpp:386-470,540`): `Update.begin` targets the next OTA slot, which wraps to MeshCore's `ota_0`, then `esp_ota_set_boot_partition` (`:453-454`). Today the write fails the size check only because Marauder's image is larger than MeshCore's slot [V code; I outcome].
- **NVS:** `backlight` [V].

#### MicroHydra v2.6-preview (`efc6202`; MicroPython fork `647c8b9`)

- **Mount:** LittleFS on the partition **labelled `vfs`** (FAT subtype). It formats only when the first sector is all 0xFF; otherwise it loops on "filesystem corrupted" [V].
- **Launcher creates `vfs` unerased** (0x70000), so stale bytes hang it. **Erase `vfs` once** with Partition Manager → Format before the first boot. Deleting MicroHydra erases its linked `vfs` [V Launcher code].
- **NVS:** namespace `editor`; the startup erases all NVS when full (fork `ports/esp32/main.c:223-226`) [V].
- **SD:** mounted, never formatted; settings export writes `config.json` with the **Wi-Fi password in plain text** to SD (`src/launcher/settings.py:94-106`) [V]. ADV SD mount issue #212 still open [S].
- **Python apps have raw flash access** (`esp.flash_*`, `esp32.Partition`, `set_boot`, `get_next_update`), so third-party apps from GetApps are trusted code [V API; I risk].

#### MicroPython v1.29.0, ESP32_GENERIC_S3 (`0fd6c57`)

- **No Cardputer board upstream.** The generic image's table has no `vfs`, so Launcher creates no data partition [V].
- **Free flash (H9), what it does** [V v1.29.0, rechecked 2026-12-02]:
  - When no data partition is labelled `vfs` or `ffat`, startup registers a RAM-only FAT-subtype `vfs` from the **highest end of any partition** to the end of flash. The partition table isn't changed (`ports/esp32/main.c:255-275`, since v1.26.0).
  - `_boot.py` mounts whatever filesystem it finds there. If none mounts and the first sector is all 0xFF, it creates LittleFS. Otherwise it stops, printing "The filesystem appears to be corrupted" every 3 s (`modules/_boot.py:5-11`, `modules/inisetup.py:5-46`).
- **Where that lands in the assessed layout** [V inspector placement; I outcome]: as the first guest its app ends at 0x500000, so it claims 0x500000–0x800000 (3 MiB). As a later guest it claims 0x570000–0x800000.
- **What it can't reach:** the region starts above every partition in the table, so it never overlaps `mcdata`, MeshCore's app or the table itself [V `main.c`: the maximum over all partitions].
- **What it puts at risk** [I]:
  - **Its own files** sit in flash that Launcher's table calls free. The next install places an app or data partition there and overwrites them without warning. Launcher's delete and `/bkp` backups don't know they exist, and neither do checkpoints that check named partitions.
  - **Later guests:** Launcher doesn't erase a data partition it creates [V `sd_functions.cpp:701-702`]. A later guest's partition there starts with MicroPython's leftover filesystem, which that guest may mount or format.
  - **Hidden state:** a guest whose data lives outside every partition breaks the assumption that a guest's state is its app slot plus its declared partitions. The [guest-environment notes](#notes-for-the-guest-environment-research-non-normative) depend on that assumption.
- **Hence the condition:** before its first boot, add a data partition labelled `vfs` in Partition Manager, **Apply Changes**, take a checkpoint read, then **Format** it. MicroPython finds `vfs` by label, any subtype, and then stays inside it [V `main.c`]. Launcher doesn't link that partition to the app, so delete it by hand after deleting MicroPython. Neither step has been tried on the device [HW]. **Without that partition, MicroPython is incompatible**: the procedure has no checks for writes outside a partition.
- **User code has raw flash access** (`esp32.Partition`, `esp.flash_*`), so any script can write `mcdata`. Run only code you trust [V API; I risk].
- **NVS:** erased when full (`main.c:245-249`) [V]. **USB:** TinyUSB CDC with esptool's reset into download mode supported [V].

#### Picoware v2.6.0 (`8915fbe`)

- **App-only** image from the repository's `builds/MicroPython/` (no release assets) [V]. Its own table is ignored under Launcher.
- **H9 like upstream MicroPython** (its base, `e48f50b`, `main.c:261-280`) [V base; I that the frozen boot path is unchanged]. The same [free-flash analysis and condition](#micropython-v1290-esp32_generic_s3-0fd6c57) apply. As the first guest its app ends at 0x600000, so it would claim 0x600000–0x800000 [I].
- **Secrets on SD in plain text** under `picoware/` (email password, Bluetooth secrets) [V strings]. Its updater only downloads to SD on ESP32; nothing is flashed [V build files; I runtime].
- **USB:** TinyUSB CDC with esptool's automatic reset into download mode disabled, so host recovery needs a manual G0 boot [V `mpconfigboard.h:11-12`].

#### UIFlow2 2.5.5 (`a61a294`)

- **Doesn't fit:** app slot 0x4E0000 plus `sys` 0x100000 and `vfs` 0x70000 needs 0x650000 [V inspector].
- **Reformats `vfs` unconditionally** when `sys` or `vfs` fails to mount: `check_bootsec()` is commented out (`m5stack/modules/_boot.py:22-32`, `inisetup.py:37-40`). Launcher would copy only the first 0x70000 of its 0x1AE000 LittleFS `vfs` payload [V code; I outcome].
- **Wi-Fi credentials in plain text** in the shared NVS namespace `uiflow`, which Launcher pre-creates on every boot (`settings.cpp:383-423`) [V].
- **Open security issue #130** (cloud WebREPL started at boot on the ADV) is still open (2026-12-01) [V].

#### BreezyBox v1.4.1 (`0a168b2`)

- **Install:** merged image whose `spiffs` carries a **3 MiB LittleFS payload**. Launcher asks "SPIFFS No / SPIFFS Yes" (on by default, `settings.h:16`); Yes copies the first 0x70000 bytes into `spiffs` and patches the LittleFS block count; No leaves the partition to be formatted (`sd_functions.cpp:918-944`, `:536-545`) [V image, Launcher code]. With a later guest, Yes overwrites the surviving `spiffs`.
- **Mount, with a dangerous fallback** (`breezybox-cardputer/breezy_vfs.c:388-453`) [V]:
  1. LittleFS on `spiffs`, then `storage`, each with `format_if_mount_failed = true` (`:260-267`).
  2. If neither exists or both fail, it walks **every LittleFS- and then every SPIFFS-subtype partition** and mounts each as LittleFS **with format-on-fail** (`:317-337`). **`mcdata` is the first SPIFFS-subtype partition, so it would be formatted.**
  3. Then FAT partitions, then SPIFFS, also with format-on-fail.
- **Incompatible under policy A2** (automatic destructive behaviour). The fallback runs automatically at boot. Whether it runs depends on partition state the operator doesn't see before each boot: a `spiffs` that is missing, renamed, or won't mount and format. A single miss formats the identity. Keeping `spiffs` in place would be a condition the operator can't verify, so the guide's rule is not to install BreezyBox at all.
- **Re-rating** needs an upstream change that formats only its own `spiffs`/`storage` and never partitions found by the scan ([contribution candidates](#upstream-contribution-candidates-none-filed-owner-approval-required)).
- **NVS:** the startup erases all NVS when full (`breezybox-firmware/main/main.c:472-475`) [V]. `eget` downloads and runs native ELF apps [I: full flash access].
- **SD:** `format_if_mount_failed = false` (`breezy_vfs.c:64-72`). USB-Serial-JTAG console [V].

#### NEMO v3.2.2 (`0b8c5c7`)

- No flash filesystem; the `spiffs` Launcher creates goes unused [V grep]. Settings in NVS namespace `eeprom` (Arduino EEPROM library), which any other EEPROM-library guest would share [V; I collision].
- SD: `/nemo-portal-creds.txt`; no format. Built for a 4 MB layout, which Launcher ignores [V].

#### Evil-Cardputer v1.5.9 (repository binary at `0644df4`; no GitHub releases)

- **No reachable flash filesystem.** Its only `SPIFFS.begin(true)` (NULL label) sits behind `bool sd_ok = true; if (!sd_ok)` (`Evil-Cardputer-v1-5-9.ino:28044-28046`). One upstream edit would make it H1 [V].
- **Erases the shared coredump partition at every boot** with an SD card present, after logging a summary to `/evil/crash.log` (`:1679-1718`). That removes crash evidence from other apps [V].
- NVS erase on demand (pwnagotchi feature, `:16145-16148`); raw SD over USB on demand (`sdToUsb()`, `:21635-21725`) [V].
- Offensive features (Wi-Fi, BLE, MeshCore/Meshtastic attack menus) are out of scope here; authorized targets only.

#### M5Apps 2.7 (`e35868a`)

- **Rewrites the partition table:** it erases and rewrites the sector at 0x8000 (`main/apps/utils/flash/ptable_tools.cpp:774-784`) on every install and every FDISK save. Its default layout puts its own partitions over Launcher's `nvs` and app (`:419-436`) [V].
- Also writes and erases otadata and calls `esp_ota_set_boot_partition` (`main/apps/app_ota/app_ota.cpp:18`) [V]. **Never run it under Launcher.**

#### PocketWUI v2.2.0 (`5e4f491`)

- **Self-update is disabled under Launcher:** it looks for a `test` app first (`src/firmware.cpp:12-17`) [V]. A good pattern for other firmwares.
- **Boots straight into TinyUSB CDC-NCM** with no serial console (`platformio.ini:16-17`, `usb.cpp:62-63`); host recovery needs download mode. "Drive mode" exposes the raw SD card [V].
- NVS namespaces `wui-auth`, `wui-net`, `wui-usb`, `wui-ui`; its reset clears only those (`ui.cpp:100-103`) [V].

#### NVS Manager v1.0.0 (`9cd7411`)

- Use the app-only Launcher binary. The full binary erases NVS by design (named `-ERASES-NVS`) [V].
- **Blocks the Arduino core's automatic NVS erase** by wrapping `nvs_flash_init` and `esp_partition_erase_range` (`platformio.ini:28-30`, `NvsBootGuard.cpp:28-49`) [V]. The only firmware found that does.
- The operator can erase any namespace, including Launcher's `l_apps`. A raw restore rewrites the whole shared NVS, sector by sector, rolling Launcher's registry back with it; it only ever opens NVS-subtype partitions (`src/nvs/NvsRestore.cpp:23-40`). Backups go to SD `/NVSManager/backups/` with a SHA-256 manifest; they contain secrets [V].

#### MeshCore official (companion-v1.18.0, `81dbae5`)

- **No Cardputer ADV variant** at the tag or on `main`; PR #2496 is open and unmerged (it sets 868.0 MHz and `BOARD_HAS_PSRAM=1`) [V, 2026-12-01].
- **Every ESP32 companion build** mounts `SPIFFS.begin(true)` with a NULL label (`examples/companion_radio/main.cpp:181`), and its factory reset formats SPIFFS and erases all NVS (`DataStore.cpp:166-177`). As a guest it would open, use and possibly format `mcdata` [V]. Ports built on it inherit this (arthubhub companion, Stachugit).

#### Meshtastic 2.7.26 (`54e0d8d`) and Meshtastic-ADV v1.1.2 (`ec63cc3`)

- **Pins (re-verified 2026-12-10)** [V]: the release zip `firmware-esp32s3-2.7.26.54e0d8d.zip` (170,272,165 bytes; tag `v2.7.26.54e0d8d` → `54e0d8d`) matches GitHub's published digest `339650ce…a9d4`. Inside it, the ADV `factory.bin` is `fcac1774…0959` (2,291,856 bytes). Its `mt.json` marks the target `"activelySupported": false`.
- **Mount:** LittleFS, label `spiffs`, `FSCom.begin(true)` at boot (`src/FSCommon.h:34-40`) [V]. So it formats its `spiffs` whenever that doesn't mount as LittleFS, a previous guest's included (H10).
- **Placement under Launcher 3.0.0** [model: inspector replay, unless marked]: the image's `app0` holds 0x21F890 bytes, and its own table gives `spiffs` 0x180000 [V inspector]. Launcher would install only `app0`, into a 0x220000 slot, and create `spiffs` at 0x70000, copying no payload. It fits as the first or a later guest. On the device as Stage 8 left it, with Bit Pirate installed, only 0x60000 is free [V device], so Launcher would show its layout menu (H7). After Bit Pirate is deleted, its `spiffs` survives and moves to 0x350000 [model: delete replay], and Meshtastic would install at 0x3C0000 on Bit Pirate's LittleFS volume (H10). It would then use that volume if it mounts, or format it [I]. `mcdata` stays the first SPIFFS-subtype partition throughout.
- **Is 0x70000 enough?** The release's LittleFS image is empty apart from its metadata (3 of 384 blocks written) [V image], so the smaller partition loses no payload. At runtime the node database is capped at 200 nodes on an 8 MB ESP32-S3 (`src/mesh/mesh-pb-constants.h:45-63`), each entry at most 200 bytes (`:42`) [V]. Its message store keeps at most 20 messages on the ESP32-S3, each at most 220 bytes of text (`src/MessageStore.h:23-39`) [V, rechecked 2026-12-11]. That is of the order of 50 to 60 KB with its settings, so it probably fits in 448 KiB with room for LittleFS's copy-on-write [I]. Nobody has measured it [?].
- **State:** settings, channels, keys and the node database under `/prefs/`, messages in its message store [V]. Messages autosave every 2 h by default (`src/MessageStore.cpp:16-18`). The menu's Shutdown saves the node database and the messages, then enters deep sleep (`src/Power.cpp:795-832`) [V]. Leaving it by switching off loses whatever wasn't saved [I]. Its private key is in `/prefs/config.proto` (`src/mesh/NodeDB.h:101`, `NodeDB.cpp:285-302`) [V], so any copy of its `spiffs` holds a secret.
- **Getting back to Launcher** (answered from source on 2026-12-11; unverified on hardware [HW]). Launcher 3.0.0 boots through its own bootloader, "keyboot" (`bmorcelli/myLibBuilder` branch `launcher_keyboot`, `patches/esp-idf/components/bootloader/subproject/main/bootloader_start.c:103-200` at `c0132d4`). The pinned Launcher image's bootloader carries that revision's messages [V image strings; I that it is exactly that revision]. With Launcher's defaults ("DeepSleep starts Launcher" on, no LauncherOnKey; Launcher `src/main.cpp:163-165`), a power-on or a wake from deep sleep starts Launcher, and any other reset (Meshtastic's own reboot, a crash) restarts the selected app [V source; I outcome]. So the menu's Shutdown, then a wake or a power cycle, should come back to Launcher. A configured LauncherOnKey, or that setting switched off, changes this; the device's own settings weren't read.
- **OTA:** an admin `ota_request` reboots into `ota_1` only if that slot holds a MeshtasticOTA loader (`src/platform/esp32/MeshtasticOTA.cpp:64-106`). Under Launcher `ota_1` holds the guest itself or another app, never that loader, so the request is refused [V code; I outcome]. The check compares the slot's project name with the loader's (`:78-95`, called at `src/modules/AdminModule.cpp:258-271`), and Meshtastic's own image reports `arduino-lib-builder` [V inspector]. The request stores the Wi-Fi SSID and PSK in NVS in plain text (`MeshtasticOTA.cpp:50-62`) [V].
- **NVS (H5):** the full factory reset calls `nvs_flash_erase()` (`src/mesh/NodeDB.cpp:539-544`) [V].
- **Its other NVS use is peripheral** [V, 2026-12-11]: a `meshtastic` namespace written at every boot (reboot counter, version; `src/platform/esp32/main-esp32.cpp:134-149`), the OTA Wi-Fi credentials above, an HTTPS key and certificate if its web server runs (`src/mesh/http/WebServer.cpp:98`), and BLE bonds.
- **No other flash writes found** [V grep of `src/` at `54e0d8d`, 2026-12-11]: no partition, raw-flash or OTA-image write. Its retry format after a failed save is nRF52-only (`src/mesh/NodeDB.cpp:1628-1633`).
  - It is reachable through the admin message `factory_reset_device` (`src/modules/AdminModule.cpp:305-308`), i.e. from an admin client: the phone app, a computer, or a remote admin the owner has authorised [I]. `factory_reset_config` clears only its own `/prefs` and keeps NVS (`:297-300`).
  - The input event that also calls it (`src/modules/SystemCommandsModule.cpp:119-122`) is generated only for one other board (`src/input/InputBroker.cpp:348-349`). No keyboard path to it was found on the ADV [V grep of `src/input/CardputerKeyboard.cpp`, `TCA8418KeyboardBase.cpp`, `kbI2cBase.cpp`].
- **ADV variant:** drives the Cap RF switch (PI4IOE P0), TCXO 1.8 V marked optional; no SD use [V]. The region defaults to UNSET (`src/mesh/NodeDB.cpp:617-621`), so it doesn't transmit until a region is set [V code]. Its radio on this Cap is unvalidated [HW]. 2.8.3 (alpha) keeps the same storage and OTA logic [V].
- **Meshtastic-ADV** adds a `font` partition (SPIFFS subtype, read only) and **syncs profiles holding the private keys to SD automatically, unencrypted** (`/meshtastic-adv/<device id>/profile-*.bin`; README:93-103). Its README says Launcher app-slot installs end in restarts and a dead keyboard (README:76) [V].
- **Whether official 2.7.26 runs as a Launcher guest is unknown** [?]. The fork shares its core, and its README doesn't say why installs fail, so the failure may or may not carry over. **An inspector pass is not admission:** nothing here recommends installing it.
- **Class: [held out](#classes-and-validation-levels)** (owner direction, 2026-12-11; until then compatible with conditions plus a hold in prose). The checklist found nothing that makes it incompatible, but it is a runtime-unverified candidate. The open questions are whether it boots and runs under Launcher, how it gets back to Launcher, and whether its state fits and survives in the 0x70000 `spiffs` Launcher gives it instead of its own 0x180000. None of the evidence above, inspected, modelled or read from source, answers them. Its provisional conditions, if the owner admits it, are never its full factory reset, and the US region set before any transmission. A first run in a disposable test configuration, as its own approved hardware step with the Cap removed and the region UNSET, answers them; the owner then rates it.

#### arthubhub MeshCore v1.0.0 (`75b5ee3`)

- **standalone / standalone_map / dual:** LittleFS on `spiffs` that **formats any unmountable content** at boot (`variant/CpadvDataFs.cpp:41,54-69`; `app/device/main.cpp:422`) [V].
- **Boot switching under Launcher:** `dualBootImage()` is true whenever `ota_0` and `ota_1` both hold valid apps, which Launcher makes true; Settings "Phone mode", the console `boot` command and Esc×3 then call `esp_ota_set_boot_partition` on the other slot (`variant/CpadvBoot.cpp:27-73`) [V]. That bypasses Launcher and boots whatever app is there, usually the resident [I].
- **Why it is incompatible (policy A2, 2026-12-03):** Launcher installs it in `ota_1` [V inspector], so it takes itself for the dual image's phone-mode app. At boot it then arms a key watcher (`variant/CardputerBoard.cpp:111-116`, called from the standalone's `app/device/main.cpp:504,513`). Three presses of Esc, `` ` `` or `~` within 3 s, where `` ` `` is its own back key, set MeshCore's `ota_0` as the boot app and restart (`CardputerBoard.cpp:120-140`) [V code; I that it fires under Launcher, HW unverified]. Correct boot behaviour is protected state, and a routine navigation gesture isn't a realistically avoidable trigger, so a condition can't cover it. Earlier drafts rated it compatible with conditions.
- **"Use remaining" `spiffs`:** the standalone images declare 0x560000, so Launcher gives `spiffs` all free flash; the author designs for this [S]. After the guest is deleted that `spiffs` survives at full size and later guests no longer fit [V inspector].
- **companion_ble** compiles the stock companion (`platformio.ini:93-110`): H1 [V].
- SD backup `/cardputer_backup.bin` on request contains `/identity/_main.id` unencrypted (`DeviceBackup.cpp:10-55`) [V].

#### MultiMote MeshCore 2026.10.1 (`4c40f44`)

- **All node data on SD**, identity at `/identity/_main.id` (unencrypted); halts without a card (`variants/cardputer_adv/companion_radio/main.cpp:31-37,86-90`) [V].
- **Factory reset** erases all NVS (`DataStore.cpp:175-177`) [V]. It formats through `((fs::SPIFFSFS*)_fs)->format()` on the SD object; the label pointer is read from an unrelated field and is probably NULL, which would format `mcdata` [I; needs confirmation]. Never use it.

#### Stachugit MeshCore v1.10 (`9b21688`)

- `SPIFFS.begin(true)` with a NULL label (`examples/companion_radio/main.cpp:205`): opens `mcdata` and reads and writes the resident's identity and contacts. The UI factory reset formats it [V]. Also 868.0 MHz, TCXO 3.3 V, and no Cap RF-switch drive [V; I for P0]. Dormant.

#### Ratspeak handheld 2.3.5 (`aea4e9d`)

- **Use `cardputer-standalone-launcher.bin`.** It finds its LittleFS by label `littlefs`, then `spiffs` (`src/core/storage/FlashStore.cpp:21,44-50`), formats only blank partitions and asks before formatting anything else (`:178-190,493-502`), and detects Launcher by its `test` app (`StorageStartup.h:44-60`) [V].
- Its "return to launcher" boot switch re-arms `ota_0` only when that slot is labelled `launcher`, so under Launcher it leaves otadata alone (`src/boards/cardputer/platform/RsCardputerModeSwitch.h:64-73`). Only the bundled launcher in `cardputer-full.bin` switches slots unconditionally (`launcher/src/cardputer/main.cpp:144`) [V].
- Factory reset (confirmed) erases all NVS (`FactoryReset.cpp:32`) and its own `/ratcom` tree on SD [V]. Default radio 915 MHz, 17 dBm, Cap RF switch driven [V].
- **Class under policy A2:** compatible with conditions (earlier: compatible). The confirmed factory reset is operator-triggered and avoidable, but it erases the shared NVS, so it becomes a named condition.
- `cardputer-full.bin` bundles its own launcher with two more apps (H8); `cardputer-rnode.bin`'s console mode mounts SPIFFS with a NULL label (`vendor/rnode_firmware/Console.h:160`) [V].
- 2.3.6, 2.3.7 (2026-12-01) and 2.3.8 (2026-12-02) are not assessed.

#### roro9stack v0.36.0 (`a08ac17`)

- **Signed OTA to `esp_ota_get_next_update_partition(nullptr)`**, then `esp_ota_set_boot_partition` (`src/platform/ota_device.h:25`, `ota_device.cpp:24-36`), reachable from Settings, SD `/updates/*.ota`, a daily check and a TCP update server [V]. Under Launcher the next slot wraps to MeshCore's `ota_0` [I].
- Built for app rollback (`CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`); its boot guard calls `esp_ota_mark_app_invalid_rollback_and_reboot`, which rewrites otadata [V code; I under Launcher's bootloader].
- Built with ESP-IDF v6.1.1. Whether Launcher's bootloader boots it is unknown [?]. Its NVS format version is still 0xfe (v6.1.1 `nvs_constants.h:30`) [V].
- Maintenance page offers a whole-card `f_fdisk` + FAT32 format (`maintenance_page.cpp:54`, `card.cpp:86-104`) [V]. Transmits only on EU868 (2026-11-30 note).

#### M5Stack Cardputer-Adv UserDemo ADV-V0.3 (`452db44`)

- No flash filesystem, OTA or flash writes; SD mounted without format (`main/hal/hal.cpp:730`); NVS erased when full (`hal.cpp:114-118`) [V].
- **LoRa Chat is fixed at 868.0 MHz, 10 dBm** (`cap_lora868.h:19-25`), and its "GPS mode" transmits the position about once a second (`app_lora_chat.cpp:79-131`) [V]. Never use it in the US.

## Candidate leads (not rated, 2026-12-10)

Bounded desk research for #73, prioritising passive defensive monitoring. **None of these is rated or in the daily-use library: each stays unassessed** until a full [hazard checklist](#what-makes-a-guest-dangerous) pass under [Maintaining the catalog](#maintaining-the-catalog). *Inspected* means the binary's digest was checked against upstream [V] and the inspector replayed Launcher 3.0.0's install [model: inspector replay]. It says nothing about running. The inspector output is in [`research/firmware-catalog/results/candidates-2026-12-10.json`](../../research/firmware-catalog/results/candidates-2026-12-10.json). Meshtastic 2.7.26, the motivating candidate, is in the [guest table](#guest-catalog-under-the-resident-layout). **Rechecked and extended 2026-12-11:** the four leads against their current upstream state, and two leads from a search for one passive defensive candidate (GhostBLE, inspected, in [`candidates-2026-12-11.json`](../../research/firmware-catalog/results/candidates-2026-12-11.json); cypher-airtag, source only). *Passive* here means it only receives: it never connects to or transmits at other people's devices, and it records no one's data by default.

| Candidate | Source (commit, date) | ADV · Cap | Licence | Binary · Launcher install | Flash, NVS, SD | Transmits | Status and gaps |
|---|---|---|---|---|---|---|---|
| **Cypher Flock** (Flock-camera and Raven detector) | `dkyazzentwatwa/cypher-flock` `main` `9da9ea6` (2026-06-19) | A Cardputer ADV profile with its keyboard; no LoRa, GNSS or SD logging in that profile [V `src/profiles/Cardputer_ADV.h`] | **None** | Repository files, no release. App `flock-you.ino.bin` (`c9ea7fbb`, git blob matches the tree) [V]: slot 0x160000, fits [model: inspector replay]. Its merged image's table declares a 0x9E0000 `littlefs`, a 16 MB layout [V inspector], so it wouldn't fit (H7) [model: inspector replay] | LittleFS on the default label `spiffs`, formatted at boot on mount failure (`src/FlockYouCore.h:65,3647`). Without a `spiffs` partition it runs without persistence; with a surviving one, H10 [V code; I outcome] | **Yes, always:** a Wi-Fi access point at every boot with a fixed SSID and a password published in its source, serving its logs and a reset endpoint (`src/profiles/Cardputer_ADV.h`; `src/FlockYouCore.h:2016-2017,2066-2070,3663-3668`); active BLE scanning (`:1811`) [V] | Inspected only. **Gaps:** the binary predates the last source change (`f34fac7`, 2026-05-31; source `9da9ea6`); its return-to-launcher library isn't in the repository, so its exit under M5Launcher is unknown [?]; no licence. The always-on access point rules it out as a passive monitor without changes. Unchanged on 2026-12-11: no new commits, still no licence [V] |
| **Wi-Fi & BLE Radar ADV** | `Zeloksa/Cardputer-ADV-WiFi-BLE-Radar` v4.0 (`95dab77`, 2026-10-27; unchanged on 2026-12-10) | ADV-aware (TCA8418 strings); Cap use unknown [V strings] | **None** ("Proprietary"); closed source, the repository is a README | `RadarV4.0.ino.bin` (`59cd852b`, matches GitHub's digest; IDF v5.5.4) [V]: slot 0x180000, fits [model: inspector replay] | Strings name `/radar_log.csv`, `SPIFFS`, `/spiffs` and LittleFS [V strings]. Whether it mounts a flash filesystem, and by label or not (H1), can't be told without source [?] | Unknown. Strings include deauth and beacon-flood alerts and a "deauth shield" [V strings]; whether these only detect is unknown [?] | Inspected only; it can never be source-assessed. **Gaps:** H1 unknown, so it must not run beside `mcdata` until that is settled; no licence. Rechecked 2026-12-11 (still v4.0): its own README lists an active BLE GATT probe that connects to a selected nearby device, MAC "de-anonymization", a close-range device locator and a CSV export of every device seen [V README @ `95dab77`], which are outside this lab's passive scope |
| **M5Knife** (multifunction toolkit) | `ReconditeBox/M5Knife` `main` `b3e348e` (2026-12-01; unchanged on 2026-12-10) | A Cardputer ADV build environment; no Cap use found [V `platformio.ini`, grep] | **None** | **No binary:** no release, only CI artifacts. Its platform and libraries are pinned (`espressif32@6.7.0`, M5Cardputer 1.1.1) [V] | NVS `m5knife`; no flash filesystem or OTA [V grep]. **H6:** an SD FAT32 formatter and USB mass storage, on demand (`src/main.cpp:10,289,2797`) [V] | **Yes, on demand:** a BLE keyboard (HID, `src/ble_keyboard.h`), IR (`src/main.cpp:194-196`), a Wi-Fi hotspot (`:2449-2450`), active BLE scanning (`:272-274`) [V] | Gap note only: it needs a build from source, has no licence, and offers little passive monitoring: scanners, port scans and tools, with no detection or alerts [V README @ `b3e348e`]. Unchanged on 2026-12-11 |
| **SquachWatch-CYD** | `skizzophrenic/SquachWatch-CYD` v1.52.0 (`b90ea77`, 2026-12-07) | Studied under #75 (defensive wireless monitoring) | GPL-3.0 | ADV app `cardputer-adv-firmware.bin` (`8aded649`, matches GitHub's digest) [V]: slot 0x1D0000, fits [model: inspector replay] | See #75 | See #75 | Not rated here. The owner ruled v1.51.2 incompatible (2026-12-03): its squad self-update installs after a countdown unless cancelled. v1.52.0 keeps that update path, on by default [V `src/settings.cpp:835`, `src/main.cpp:12705`]. The rest is in #75. **Rechecked 2026-12-11** (still the latest release; later commits change only CI and its web flasher): the updater writes the next OTA slot and the boot choice (`src/ota_core.cpp:387-401,507`), the resident's slot under Launcher, and only its size stops it today (H3). Its raw-flash black box at 0x710000 switches itself off when a partition covers that range (`src/blackbox.cpp:32-47,83-99`): a guest slot of 0x3E0000 at 0x350000 would [I]. Its NVS wipe is opt-in: PIN lock, duress PIN and wipe-on-fail all default off (`src/security.cpp:144-155`) [V] |
| **GhostBLE** (BLE privacy scanner: Find My trackers, card-skimmer modules, drone Remote ID) | `SmonSE/GhostBLE` v1.5.0 (`cc9dd3e`, tagged 2026-10-14, released 2026-11-01; added 2026-12-11) | Lists the ADV; `TCA8418` in the binary [V README, strings]. Cap LoRa used only as an EU868 receiver [V] | MIT | `GhostBLE-Cardputer-v1.5.0.bin` (`1d7a3de2`, matches GitHub's digest; built by the project's release workflow with unpinned libraries) [V]: merged; slot 0x240000 + `spiffs` 0x70000 (its own table: 0x4E0000), unused; fits first and later [model: inspector replay] | No flash filesystem, OTA or raw-flash call; NVS `ghostble`, `ghostble_menu`; SD `/GhostBLE/` logs [V grep] | **Yes, by default:** its scan connects to every connectable device above -98 dBm and reads its GATT services, health sensors included, and no setting turns that off (`src/infrastructure/ble/ble_scanner.cpp:1143-1191`, `src/config/scan_config.cpp`). On demand: a sound command to a tracker, a web access point with a published password, WiGLE wardriving [V]. Its LoRa receiver decodes Meshtastic default-channel text and logs LoRaWAN packets with position to SD (`src/infrastructure/lora/lora_scanner.cpp:48-61,355-402`) [V] | Inspected only. Licensable, with useful passive detectors, but **not passive as shipped**. A passive-only build (no GATT client, LoRa capture, wardriving or access point) would need a fork change |
| **cypher-airtag** (Find My follow detector) | `dkyazzentwatwa/cypher-airtag` `main` `bb62575` (2026-09-22, its only commit; added 2026-12-11) | Built for the ADV (`m5stack:esp32` 3.3.9, M5Cardputer 1.1.1, NimBLE-Arduino 2.5.1, pinned in `sketch.yaml`) [V]; no Cap use | **None** | **No binary:** source only | No flash filesystem, OTA or raw-flash call [V grep]; NVS `cyairtag` (settings, a boot counter written at every boot); an SD log of nearby Find My advertisers' addresses, **on by default**, switchable (`src/device/settings.cpp`, `event_log.cpp:50-136`) [V] | **No:** passive BLE scan only (`src/device/ble_scanner.cpp:61`); no Wi-Fi, advertising or connections anywhere in the tree [V grep] | Gap note only. The closest passive fit found, but it has no licence and no release. Its return to a launcher is a plain restart outside its own launcher OS (`src/device/launcher_return.h`), which under Launcher's bootloader restarts the app itself [V source; I outcome]. Same author as Cypher Flock |

**Result of the search (2026-12-11): no passive defensive candidate is admissible as shipped.** cypher-airtag is passive but has no licence and no release; GhostBLE is MIT and released but connects to devices by default. Either could inform #75's adapt-or-write-anew decision; neither is recommended for installation.

**Not identified:** "FUD". No matching project was found on GitHub or the web (2026-12-10) [?].

## Notes for the guest-environment research (non-normative)

**Nothing above depends on this section.** The classes rate each guest against today's layout and procedure. If the guest-environment design is adopted, the layout changes and every class needs re-rating.

The [guest-environment research](../research/guest-environments.md) (protocol P with G1c) stages a guest's app, data partition and `nvs` from SD and captures them back. This catalog surfaces requirements on guests that P assumes but has not yet stated [I from the mechanisms above]:

- **P protects guests from each other, not the resident from a guest.** Under Option A (a resident present), H1–H4 reach `mcdata` and MeshCore's app regardless of staging. A guest with any of them stays excluded.
- **Capture must cover everything a guest writes.** H9 guests write outside any declared partition, so a capture of "the guest's data partition" would miss their filesystem. P would need to stage the region explicitly, or give such guests a declared `vfs`.
- **Guests can declare more than one data partition** (Meshtastic-ADV `font` + `spiffs`; UIFlow2 `sys` + `vfs`). Capture and staging must handle a list, not one partition.
- **H3 and H8 write otadata or other app slots.** P's commit and enable steps assume only Launcher changes otadata and the bootability bytes. A guest that calls `esp_ota_set_boot_partition` breaks that assumption.
- **H6 targets P's store.** Guests with SD format features or raw USB mass storage can destroy the SD generations. The [second-SD-partition idea](../research/guest-environments.md#finding-7-a-second-sd-partition-as-the-store-feasible-not-a-security-boundary) already notes the USB exposure.
- **H5 becomes contained** if `nvs` is staged per guest and Launcher's own state lives in the record store; today it is not.
- **Against the fixed-slot lifecycle model** of the [Stage 0 contract](../research/lifecycle-stage0.md#4-the-smallest-safe-implementation-contract-proposal) (#9, #77: a 0x3E0000 guest slot at 0x350000, one LittleFS `spiffs` data slot of 0x70000, filesystem-only state, no guest writes outside its slots), desk evidence only (2026-12-11) [I from the notes above]:
  - **Meshtastic 2.7.26:** no disqualifier found. Its app needs a 0x220000 slot; it mounts LittleFS by the label `spiffs`; its state is in that filesystem apart from bonds and counters; no raw-flash or reachable OTA write. Whether it runs at all is still the open question that holds it out.
  - **SquachWatch v1.52.0:** doesn't fit as shipped. Its updater writes the next OTA slot (H3) and its state is in NVS. Its raw-flash black box would switch itself off inside a 0x3E0000 slot at 0x350000, because that slot covers the black box's range.
  - **GhostBLE v1.5.0 and cypher-airtag:** their flash use fits (no filesystem, OTA or raw-flash writes; settings in NVS), but neither is passive and licensed as shipped ([candidate leads](#candidate-leads-not-rated-2026-12-10)).

## Ecosystem overview

Snapshot **2026-11-30**. "Works on ADV" means source or binary evidence of ADV support, not a hardware test.

### Rules that apply to everything below

1. **A full or merged image flashed at 0x0 wipes NVS** (BLE bonds, Wi-Fi credentials, app settings). Most images also replace the partition table, which orphans the old data partition. Classify a binary before using it: an `AA 50` partition-table magic at offset 0x8000 means it is a merged image [V].
2. **Format on mount failure.** MeshCore, Meshtastic, Bruce, Bit Pirate, Marauder and UIFlow2 reformat their data partition if it does not mount with *their* filesystem [V].
   - Under M5Launcher, firmwares that declare `spiffs` share that one partition. A SPIFFS firmware and a LittleFS firmware on it wipe each other [V code; HW: rehearsal attempt 1 lost an identity this way].
   - **Treat every firmware swap as identity-destroying unless the identity is backed up and the restore path has been tested.** See the [backup runbook](../guides/meshcore-identity-backup.md).
3. **ADV keyboard.** Builds made before M5Cardputer 1.1.0, or with their own GPIO-matrix keyboard code, leave only Enter/G0 working on the ADV. A quick check is `grep -a TCA8418 <bin>` [V].
4. **Cap RF switch.** The Cap's antenna path is powered only after firmware sets IO-expander 0x43 pin P0 [V]. Firmware that skips this cannot use the antenna properly. That includes Bruce and possibly UIFlow2's Cap library.
5. **LoRa defaults are mostly EU.** The factory demo uses a fixed 868.0 MHz; UIFlow2 examples use 868 MHz; roro9stack has EU868 only; Bruce defaults to 434.5 MHz. **Confirm US 902–928 MHz settings before any transmission** [V].
6. **M5Burner and LauncherHub are discovery sources, not trust anchors.** They carry third-party re-uploads, stale versions, and the same version label with different bytes, and publish no checksums [V]. Pin GitHub release assets by SHA-256.
7. **No PSRAM.** Memory-heavy features regress on the ADV, for example Bruce 1.17 Wi-Fi/BLE (#3090, #3108) [V].

### Mesh, LoRa and GNSS

| Project | Version (date) | License | ADV | Cap LoRa | Cap GNSS | US region | Install | Data / persistence | Notes |
|---|---|---|---|---|---|---|---|---|---|
| **zbruceli/meshcore_cardputer** ("Bruce's MeshCore"): the lab's resident under Launcher since 2026-12-10, as the lab build `0.5.0-lab.1+8f9fc03b` ([note](#resident-zbruceli-meshcore-v050-a06ed3a)) | v0.5.0 (2026-11-25; still the latest release on 2026-12-10) | MIT | Yes, ADV-only [V] | Yes (P0, DIO2, TCXO 1.8 V) [V] | Yes, plus a wardrive CSV logger [V] | USA preset 910.525 MHz / 62.5 kHz / SF7 [V] | Merged @0x0 (`default_8MB`) | SPIFFS: identity, contacts, channels, messages. Standalone (its own `default_8MB` table) at `0x670000/0x180000`; under Launcher in `mcdata` at `0x2E0000/0x70000`. **No key export** [V] | Upstream MeshCore 1.18.0 engine plus a keyboard UI and BLE companion. GPIO46 fix still pending (PR #3, open on 2026-12-10) |
| MeshCore (official) | companion-v1.18.0 (2026-10-15) | MIT | **No target** [V] | — | — | USA preset | — | — | Feature request #2458 closed "not planned". Community PR #2496 open, unreviewed |
| arthubhub/meshcore-cardputer | v1.0.0 (2026-11-22) | **none** | Yes [V] | Yes [V] | Yes [V] | Yes [V] | Merged; Launcher-oriented layouts | LittleFS (standalone); the companion build mounts SPIFFS with no label. **On-device SD backup including the private key** [V] | No license, so its code cannot be reused |
| MultiMote/meshcore-cardputer-adv | 2026.10.1 (2026-10-18) | MIT | Yes | Yes | Yes (CASIC standby) | Configurable [I] | Custom flasher / esptool | **Entire MeshCore data store, including the identity, on SD** [V] | Development "paused" |
| Stachugit/MeshCore-Cardputer-ADV | v1.10 (2026-01-27) | MIT | Yes | Yes | Yes | Unclear [?] | Web flasher | SPIFFS with no label: opens the resident's `mcdata` under Launcher | Dormant; GPIO46/Cap init fix unmerged. Avoid |
| **Meshtastic** (official) | 2.7.26 stable (2026-06-24); 2.8.x alpha | GPL-3.0 | Yes, `m5stack-cardputer-adv` [V] | Yes [V] | Yes [V] | Yes: LongFast 906.875 MHz / 250 kHz; 2.8 BaseUI → 500 kHz LongTurbo [V] | Web flasher (tier 1), esptool | LittleFS on `spiffs` @0x670000. SD backup only on an unreleased branch [V] | Best-supported radio firmware. **Not interoperable with MeshCore** (different sync word/protocol) [V] |
| Meshtastic ADV (fork) | v1.1.2 (2026-10-09) | GPL-3.0 | Yes [V] | Yes [V] | Yes [I] | Yes [I] | Web flasher, Launcher catalog, esptool | Flash plus **automatic SD profile including keys** [V] | Keyboard chat UI on the 2.7.26 core |
| Ratspeak handheld (Reticulum) | 2.3.5 (2026-11-08) | Reticulum License (non-OSI) | Yes [V] | Yes [V] | GPS time [V] | 915.000 MHz [V] | Web flasher, Launcher bin | Flash, optional SD | Standalone LXMF plus RNode mode for Sideband |
| roro9stack | v0.36.0 (2026-11-25) | GPL-3.0 | ADV-only [V] | MeshCore messenger [V] | Yes [V] | **EU868 only** [V] | factory.bin, signed OTA | SD, NVS | Strong engineering practice; US TX missing. Its OTA writes the next app slot, so it is incompatible as a Launcher guest |
| Cardputer GPS Info | v1.2.1 (2026-11-04) | Apache-2.0 | Yes [V] | n/a | Yes [V] | n/a | Launcher bin | SD config | Receive-only GNSS viewer |
| GPS Logger / NMEA server (cdaller) | v1.11.6 (2026-11-05) | Apache-2.0 | Yes [V] | n/a | Yes [I] | n/a | Release bin | SD CSV/GPX | GNSS logging plus Wi-Fi NMEA server |
| RNode firmware (upstream/CE) | 1.86 / 1.75 | GPL-3.0 | **No board** [V] | — | — | — | — | — | Port possible (T-Deck precedent); low priority |
| LoRa APRS (CA2RXU) | V4.0.2 | GPL-3.0 | No variant [V] | — | — | — | — | — | Impractical in the US on this hardware [I] |

### General-purpose and hardware-hacking

| Project | Version (date) | License | ADV | Cap | Install | Data / persistence | Notes |
|---|---|---|---|---|---|---|---|
| **ESP32 Bit Pirate** | v1.8 (2026-10-11) | MIT | Yes, separate `cardputer-adv` build [V] | Pin map yes; **RF-switch support only on `main` (after v1.8)** [V] | Merged (~4.1 MB) | LittleFS (formats on mount failure), NVS Wi-Fi | Best hardware-hacking tool: UART/I2C/SPI/1-Wire/JTAG scan/SUMP logic analyser. **No standalone UART→SD logging** |
| **Bruce** | 1.17 (2026-11-12) | AGPL-3.0 | Yes, runtime detection [V] | **No** (no RF-switch/BUSY handling) [V]; GNSS yes | Merged (~4.6 MB), web flasher, Launcher | LittleFS 3 MB on `spiffs` (formats on mount failure); SD config | **1.17 has ADV memory regressions** (#3090, #3108) and doesn't fit beside the resident; pin 1.16.1 ([guest catalog](#guest-catalog-under-the-resident-layout)). Includes Wi-Fi/BLE/RF attack features (authorized targets only) |
| ESP32 Marauder | v1.21.0 (2026-11-20) | MIT | Yes, `MARAUDER_CARDPUTER_ADV` [V] | GNSS only | App-only (1.74 MB) | SPIFFS with no label (formats on mount failure): **opens the resident's `mcdata` under Launcher**; SD | Open ADV black-screen report #1655 [S]. M5Burner entry is a 2024 fork |
| NEMO | v3.2.2 (2026-07-15) | GPL-2/3 | Yes [V] | — | Merged | NVS, SD | Low activity |
| BreezyBox | v1.4.1 (2026-10-01) | MIT | Yes, runtime detection [V] | — | Merged (Launcher-compatible layout) | LittleFS on `spiffs`, with a fallback that formats other data partitions; SD | Shell, SSH client with known-hosts, vi, Lua. **Incompatible** as a guest beside the resident ([guest catalog](#guest-catalog-under-the-resident-layout)) |
| PocketWUI | v2.2.0 (2026-10-05) | MIT | Yes [V] | — | Launcher app bin + full bin | SD | Browser/WebDAV SD manager. SD sync without removing the card |
| NVS Manager | v1.0.0 (2026-09-18) | MIT | Yes [S] | — | Launcher app bin; full bin named `-ERASES-NVS` | Reads/writes NVS; SD backups with SHA-256 | Useful to inspect and back up NVS before experiments |
| Ultimate Remote | v1.3 (2026-10-18) | MIT | Yes [V] | — | Merged | SD (Flipper `.ir`) | IR TX only (the ADV has no IR receiver) |
| M5 Cardputer-Adv UserDemo (factory) | ADV-V0.3 | MIT | Yes [V] | Partial; **LoRa chat fixed at 868.0 MHz** [V] | Merged | NVS | Known-good baseline and reference drivers. Do not transmit in the US |
| M5Apps | v2.7 (2026-11-15) | MIT | Yes [V] | — | Merged; its own multi-app installer | `apps_nvs`, SD | Alternative to Launcher. Rewrites the partition table: **never run it under Launcher** |
| EMBER (audio) | v2.0 (2026-09-29) | MIT | ADV-only [V] | — | App bin | SD | Music player |
| MicroCOM (UART terminal) | v1.1 (2025-01-14) | MIT | **GitHub bin: no**; M5Burner bin: yes (different bytes) [V] | — | Merged | — | Stale; no logging |
| Legacy original-only bins (I2C-Scanner, Esp32-USB-Stick, old SSH clients) | 2023–2024 | MIT | **No** [V] | — | Merged (some full 8 MB) | — | Avoid on ADV unless rebuilt |

### Scripting platforms

| Platform | Version | ADV support | Notes |
|---|---|---|---|
| UIFlow2 (M5Stack) | 2.5.5 (2026-11-18) | Full, separate ADV image [V] | Richest hardware libraries, including Cap LoRa/GNSS classes. **Open security issue #130:** the web REPL makes an unauthenticated connection to M5's cloud and feeds remote input into the REPL. Keep it off trusted networks. The full image overwrites NVS, and it doesn't fit beside the resident under Launcher |
| MicroHydra | v2.6-preview | Partial: keyboard and IMU yes, **no ES8311 audio** (#203), SD mount issue (#212) [V] | GPL-3.0 community app host. Upstream contribution candidate |
| Picoware | v2.6.0 (2026-11-04) | ADV-only [V] | GPL-3.0 MicroPython "OS"; fast-moving, single developer |
| Plain MicroPython | v1.29.0 | No Cardputer board; generic S3 build plus your own drivers [V] | Most control; drivers are DIY. Since v1.26.0 it puts its filesystem in unallocated flash when no `vfs` exists (H9) |
| CircuitPython | 11.0.0-beta.0 | No ADV board definition [V] | Upstream gap |

## Upstream contribution candidates (none filed; owner approval required)

| Project | Opportunity | Status |
|---|---|---|
| zbruceli/meshcore_cardputer | Identity backup/restore (SD export of engine files with warnings), or enabling upstream's default key export/import flags; full public-key display | No existing issue. Highest value for this lab |
| Bruce | Cap LoRa-1262 support: BUSY pin, RF-switch enable via 0x43 P0, in-band default frequency | #2872 closed as stale; no PR |
| ESP32 Bit Pirate | Standalone timestamped UART→SD logging | Gap confirmed; #71 related |
| MicroHydra | ES8311 audio on ADV (#203, help wanted); SD mount (#212) | Open; check for fresh PRs first |
| Meshtastic | Forward-port SD prefs backup (#10884) to `develop`; keyboard lock (#10550) | No duplicate found |
| Meshtastic / MeshCore ports | TCXO voltage evidence (1.8 V vs 3.0 V) | Needs hardware measurement first |
| M5Launcher | Per-app data partition separation, warnings on filesystem-type change, SHA-256 in catalog manifests | Not found as issues |
| arduino-esp32 | `Update.begin()` ignores its `label` argument since 3.3.2 (#11856), so filesystem updates write the first partition the command's subtype search finds (H2). A report with a minimal reproduction and a small fix | No report found (2026-12-01); none and no pending fix on recheck (2026-12-03). Reproduced on hardware (2026-12-04, [esp32-lab](https://github.com/skwid138/esp32-lab)); nothing posted upstream. Related open feature request #10516 |
| BreezyBox | Don't format partitions found by the fallback scan; format only its own `spiffs`/`storage` | Not found as an issue |
| ESP32 Marauder | Mount SPIFFS by label; disable SD self-update under Launcher, as PocketWUI does (`firmware.cpp:12-17`) | Not found as issues |
| MicroPython | Skip the dynamic `vfs` when the region isn't erased or a launcher app (`test`/`factory` beside OTA apps) is present | Discussion first; not found |
| M5Launcher | Never offer a layout-menu choice that drops a data partition no installed app links (such as `mcdata`) without naming it | Fits the fork's small-fix series |

## Upstream links

Accessed 2026-11-30 and 2026-12-01; the items marked below were rechecked on 2026-12-02, and Meshtastic's release and source on 2026-12-10.


- MeshCore ports: https://github.com/zbruceli/meshcore_cardputer · https://github.com/meshcore-dev/MeshCore · https://github.com/arthubhub/meshcore-cardputer · https://github.com/MultiMote/meshcore-cardputer-adv · https://github.com/Stachugit/MeshCore-Cardputer-ADV
- Meshtastic: https://github.com/meshtastic/firmware (`variants/esp32s3/m5stack_cardputer_adv`; release `v2.7.26.54e0d8d` and source at `54e0d8d` rechecked 2026-12-10, `src/` read again 2026-12-11; still the latest stable release then) · https://github.com/anton-vinogradov/meshtastic-adv
- Candidate leads (accessed 2026-12-10, rechecked 2026-12-11): https://github.com/dkyazzentwatwa/cypher-flock · https://github.com/Zeloksa/Cardputer-ADV-WiFi-BLE-Radar · https://github.com/ReconditeBox/M5Knife · https://github.com/skizzophrenic/SquachWatch-CYD; added 2026-12-11: https://github.com/SmonSE/GhostBLE · https://github.com/dkyazzentwatwa/cypher-airtag
- Launcher's bootloader ("keyboot", 2026-12-11): https://github.com/bmorcelli/myLibBuilder (branch `launcher_keyboot`, `bootloader_start.c` at `c0132d43f0`; Launcher 3.0.0 pins its build `launcher_keyboot_esp32-arduino-libs-20260910-173758` in `platformio.ini:129`)
- Reticulum / other radio: https://github.com/ratspeak/ratspeak-handheld · https://git.twis.la/twisla/roro9stack · https://github.com/markqvist/RNode_Firmware · https://github.com/richonguzman/LoRa_APRS_Tracker
- GNSS: https://github.com/alcor55/Cardputer-GPS-Info · https://github.com/cdaller/cardputer-gps-logger-nmea-server
- General: https://github.com/geo-tp/ESP32-Bit-Pirate · https://github.com/BruceDevices/firmware · https://github.com/justcallmekoko/ESP32Marauder · https://github.com/n0xa/m5stick-nemo · https://github.com/chrisdiana/breezybox-cardputer · https://github.com/AFetisa/pocket-wui · https://github.com/FoxKyong/nvs-manager · https://github.com/geo-tp/Ultimate-Remote · https://github.com/m5stack/M5Cardputer-UserDemo (branch `CardputerADV`) · https://github.com/d4rkmen/M5Apps · https://github.com/HorseyofCoursey/EMBER · https://github.com/geo-tp/MicroCOM
- Scripting: https://github.com/m5stack/uiflow-micropython · https://github.com/echo-lalia/MicroHydra · https://github.com/jblanked/Picoware · https://github.com/adafruit/circuitpython
- Launcher: https://github.com/bmorcelli/Launcher (`app_registry.cpp` delete path rechecked at `4b06de6` on 2026-12-02)
- Frameworks: https://github.com/espressif/arduino-esp32 (tags 2.0.17, 3.3.0–3.3.13, 4.0.0; commits `ef453a5832`, `298e40c765`, `master` `6793dff027`; the 3.3.1 and 3.3.2 `Updater.cpp` rechecked 2026-12-02, every tag's `Updater.cpp` from 3.3.1 to 4.0.0 on 2026-12-06) · https://github.com/espressif/esp-idf (v4.4.7, v5.5.4) · https://github.com/joltwallet/esp_littlefs (v1.20.0) · https://github.com/micropython/micropython (v1.29.0; commit `2a0e2b578265`; `main.c`, `_boot.py` and `inisetup.py` rechecked 2026-12-02) · https://github.com/7h30th3r0n3/Evil-M5Project

Asset digests and Launcher install plans for the guest catalog are tracked in [`research/firmware-catalog/`](../../research/firmware-catalog/README.md). Older detailed notes and per-claim sources for the ecosystem overview are kept locally in `.project-plans/research/` (2026-11-30 radio and general ecosystem notes; 2026-12-01 catalog note).
