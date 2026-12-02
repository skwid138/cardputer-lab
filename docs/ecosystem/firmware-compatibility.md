# Firmware compatibility: Cardputer ADV + Cap LoRa-1262

A catalog of third-party firmware for the lab's Cardputer, in two parts:

- **[Guest catalog](#guest-catalog-under-the-resident-layout)** (2026-12-01): how each firmware behaves as a **guest** installed by M5Launcher 3.0.0 next to the resident zbruceli MeshCore and its `mcdata` partition. Per exact version, from upstream source and release images.
- **[Ecosystem overview](#ecosystem-overview)** (2026-11-30): what exists for the ADV and the Cap, and how well it supports them.

Desk research only. **Nothing here is hardware-validated** unless a row says so. "Safe" means "no mechanism found in source that endangers the resident", not a test result. Re-verify before installing anything: versions change quickly.

Labels: **[V]** verified in upstream source (file:line at the cited commit), a release image (SHA-256), or official docs · **[S]** community report · **[I]** inference · **[HW]** needs hardware validation · **[?]** unresolved.

## How to use and maintain this catalog

- **Before installing a guest:** find its row, follow its conditions, and keep to the [migration guide's rules](../guides/m5launcher-migration.md#rules-while-launcher-is-installed). A firmware or version that isn't listed is **unassessed**, not safe.
- **The binary columns are reproducible.** App slot, data partitions and fit come from [`research/firmware-catalog/`](../../research/firmware-catalog/README.md), which reads each pinned release image as data and replays Launcher's install rules. `results/images.json` holds the per-image output.
- **To add or update a firmware:** pin the tag, commit and asset digest; run the inspector on the asset; then answer the [hazard checklist](#what-makes-a-guest-dangerous) from source, citing file:line at that commit. Add a row and a short note. Change a verdict only with a citation.
- **Structured data for #6** (the firmware manifest): the manifest's fields map onto this table's columns. The inspector's JSON already carries digests, tables and Launcher plans. The behaviour columns stay here until #6 defines its schema.

## The resident layout in one paragraph

Launcher 3.0.0 occupies `app0` (test, 0x10000) and keeps one shared `nvs` (0x9000, 0x5000). zbruceli MeshCore v0.5.0 sits in `meshco` (ota_0, 0x170000) and keeps its identity in `mcdata` (SPIFFS subtype, 0x70000 at 0x2E0000). MeshCore mounts **the first SPIFFS-subtype partition, whatever its label**, so `mcdata` must stay the first and lowest-offset one. A guest gets the next OTA slot and, if it declares one, a `spiffs` partition above `mcdata`. **0x4B0000 (4.69 MiB) is free** for the first guest. Launcher never deletes `spiffs`, so **0x440000** remains for every later guest that reuses it. Details: [migration guide](../guides/m5launcher-migration.md#why-this-layout-works).

## What makes a guest dangerous

Each item is a mechanism found in source. The guest table says which apply.

| # | Hazard | Mechanism | Effect under our layout |
|---|---|---|---|
| H1 | **Mounts SPIFFS without a label** | Arduino `SPIFFS.begin()` defaults to a NULL label [V arduino-esp32 2.0.17 `SPIFFS.h:27`]; with a NULL label ESP-IDF looks up the first SPIFFS-subtype partition [V ESP-IDF v4.4.7 `esp_spiffs.c:163-166`] | Opens **`mcdata`**. It shares the identity's filesystem, and any mount failure with format-on-fail **formats the identity** |
| H2 | **Filesystem-image update** (`U_SPIFFS`, `U_FLASHFS`) | arduino-esp32 **3.3.2 and later ignore the `label` argument** of `Update.begin` and write the first SPIFFS-subtype partition [V 3.3.7 `Updater.cpp:183,241,262`; 3.3.9 `:185,243,264`; regression from arduino-esp32 #11856, commit `ef453a5832`, first released in 3.3.2; 3.3.1 still passes the label (`Updater.cpp:157`); 3.3.3 added `(void)label` (#11920)]. On 2.0.x a NULL label does the same [V 2.0.17 `Updater.cpp:141-142`] | An ArduinoOTA, web or SD "filesystem update" **overwrites `mcdata`**, even if the firmware passes a label |
| H3 | **Self-update or boot switching** | `Update.begin(U_FLASH)` and `esp_ota_begin` target `esp_ota_get_next_update_partition(NULL)`: the next OTA subtype after the running app, wrapping to `ota_0` [V ESP-IDF v5.5.4 `esp_ota_ops.c:737-781`] | Overwrites **another installed app**, usually MeshCore's `ota_0`, then may set it as the boot app. `mcdata` survives; the resident app does not |
| H4 | **Writes the partition table or raw flash** | Firmware-specific | Can destroy Launcher's layout, including `mcdata` |
| H5 | **Erases the shared NVS** | arduino-esp32's `initArduino()` erases the whole first `nvs` partition on `ESP_ERR_NVS_NO_FREE_PAGES` or `NEW_VERSION_FOUND` [V 2.0.17 `esp32-hal-misc.c:250-253`; 3.3.7 `:329-332`; 3.3.9 `:332-335`]; most ESP-IDF and MicroPython startups do the same; some firmwares call `nvs_flash_erase()` on factory reset | Loses Launcher's settings and app registry (names, data links, backup numbers [V Launcher `app_registry.cpp:19-115`]), every guest's settings and BLE bonds. **Not** the MeshCore identity (it is in SPIFFS), and not Launcher's install decisions, which read the partition table [V `partition_install_layout.cpp:84-87,117`] |
| H6 | **Formats or exposes the SD card** | SD format calls; USB mass-storage modes that hand raw sectors to the host | The SD card holds firmware images and, later, the guest-environment store |
| H7 | **Doesn't fit beside the resident** | App slot + new data partitions > free space | Launcher shows its **layout menu**. Its "Use … partition" choice overwrites an app slot (MeshCore's, for small guests); its "Remove … data" choices **drop `mcdata`** [V `partition_install_layout.cpp:183-306,392`; `partition_table_model.cpp:862-885`] |
| H8 | **Multi-app image** | Launcher installs only the first factory/ota_0/test app of a merged image [V `sd_functions.cpp:829-849`] | Dual-boot or bundled-launcher features switch into **whatever app Launcher put in that slot** |
| H9 | **Claims unallocated flash** | MicroPython ≥ v1.26.0 registers a RAM-only `vfs` from the end of the last partition to the end of flash when no `vfs`/`ffat` exists [V v1.29.0 `ports/esp32/main.c:255-275`; added in `2a0e2b578265`] | Its filesystem lives in space Launcher will hand to the next install, unerased |
| H10 | **Inherits the surviving `spiffs`** | Launcher never deletes `spiffs` and reuses it by label without erasing [V `app_registry.cpp:426-428`; `partition_install_layout.cpp:20-26`] | A new guest mounts the previous guest's files. Another LittleFS guest shares them; a SPIFFS guest that opens `spiffs` by label formats them; web file managers expose them |

**Negative results** (mechanisms checked and ruled out) [V]:
- **NVS format versions match.** ESP-IDF v4.4.7, v5.5.4 and v6.1.1 all use NVS page version 0xfe (v4.4.7 `nvs_page.hpp:50`; v5.5.4 `nvs_constants.h:33`, checked at `nvs_page.cpp:74`; v6.1.1 `nvs_constants.h:30`), so NVS written by Launcher (IDF 5.5) or an IDF 6.1 guest cannot trigger `NEW_VERSION_FOUND` in IDF 4.4 guests such as MeshCore. Only pre-IDF-4.0 firmware could. `NO_FREE_PAGES` (a full NVS) remains the realistic trigger.
- **LittleFS can't reach `mcdata` by default.** Arduino's LittleFS defaults to the label `spiffs` (`LittleFS.h:27`); with a NULL label, esp_littlefs looks up the first **LittleFS-subtype (0x83)** partition (v1.20.0 `esp_littlefs.c:799-810,1097-1108`); and an empty-string label matches no labelled partition (ESP-IDF v5.5.4 `partition.c:343`).
- **An NVS wipe doesn't trigger Launcher's silent data removal.** That path runs only when the partition table holds no other OTA app.
- **Launcher never formats the SD card** (no format or mkfs call in `src/` at 3.0.0).

## Guest catalog under the resident layout

**Install** columns come from the [inspector](../../research/firmware-catalog/README.md) [V by emulation of Launcher 3.0.0; HW for the actual install]. "First" = the first guest (0x4B0000 free); "later" = a guest after another was deleted (0x440000 free, `spiffs` reused). Verdicts: **Safe**, **Conditional** (safe only with the stated precautions), **Unsafe** (don't install while the resident holds a real identity), **Doesn't fit**.

| Firmware · version · asset (SHA-256 prefix) | Install beside the resident | Finds its data | Formats | Other hazards | Verdict |
|---|---|---|---|---|---|
| *Resident:* **zbruceli MeshCore v0.5.0** · `meshcore-cardputer-v0.5.0.bin` (`f84e4a48`) | Merged. Slot 0x170000 + `spiffs` 0x70000 (renamed `mcdata`) | SPIFFS, NULL label: first SPIFFS subtype | At boot, on mount failure | H5: the phone app's factory reset erases all NVS | Resident |
| **ESP32 Bit Pirate v1.8** · `bit_pirate_18_cardputer-adv.bin` (`822f66b8`) | Merged. Slot 0x3E0000 + `spiffs` 0x70000. Fits first and later | LittleFS, label `spiffs` | On demand only (storage features, web terminal) | H5 (core only), H6 (USB raw SD), H10 | **Safe** [I; HW pending, rehearsal attempt 2] |
| **Bruce 1.17** · `Bruce-m5stack-cardputer.bin` (`b5609a1f`) | Merged. Slot 0x450000 + `spiffs`. **Doesn't fit** (needs 0x4C0000; later 0x450000 of 0x440000) | LittleFS, label `spiffs` | At boot | H7, H5, H6 (raw SD, selectable at startup), H10; ADV regressions open; Cap pin conflicts | **Doesn't fit** |
| **Bruce 1.16.1** · same asset name (`e0a06966`) | Merged. Slot 0x3F0000 + `spiffs`. Fits first and later | LittleFS, label `spiffs` | At boot | H5, H6, H10; Cap pin conflicts | **Conditional**: no radio features with the Cap LoRa; treat the SD card as exposed |
| **ESP32 Marauder v1.21.0** · `esp32_marauder_v1_21_0_20261120_m5cardputer_adv.bin` (`018968c0`) | App-only. Slot 0x1B0000, no data partition. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot | **H1**, **H3** (SD self-update wraps to MeshCore's slot) | **Unsafe** |
| **MicroHydra v2.6-preview** · `CARDPUTER_ADV.bin` (`2ef98f06`) | Merged. Slot 0x250000 + FAT `vfs` 0x70000 (unerased). Fits first and later | LittleFS on label `vfs` | Only if the first sector is 0xFF; else hangs | H5; Python apps get raw flash access; Wi-Fi password to SD | **Conditional**: Format `vfs` in Partition Manager before first boot |
| **MicroPython v1.29.0** ESP32_GENERIC_S3 · `ESP32_GENERIC_S3-20260824-v1.29.0.bin` (`1dd9dcd2`) | Merged. Slot 0x1B0000, **no data partition**. Fits | Label `vfs`, else **H9**: free flash after the last partition | Only if that region starts with 0xFF | H9, H5; user code has raw flash access | **Conditional**: add and Format a `vfs` partition first |
| **Picoware v2.6.0** · `Picoware-Cardputer.bin` (`8f12dcbb`, repository file) | App-only. Slot 0x2B0000. Fits | As MicroPython (**H9**) [I] | As MicroPython | H9, H5; plain-text secrets on SD; no automatic download-mode reset | **Conditional**: as MicroPython |
| **UIFlow2 2.5.5** · `uiflow-a61a294-esp32s3-8mb-cardputeradv-v2.5.5-20261118.bin` (`4144d3a2`) | Merged. Slot 0x4E0000 + FAT `sys` 0x100000 + `vfs` 0x70000. **Doesn't fit** (needs 0x650000) | Labels `sys`, `vfs` | `vfs`, unconditionally, on any mount error | H7, H5; open cloud-REPL issue #130 | **Doesn't fit** |
| **BreezyBox v1.4.1** · `breezybox_cardputer.bin` (`a6f2338f`) | Merged. Slot 0x240000 + `spiffs` 0x70000 **with a LittleFS payload** (copy prompt). Fits first and later | LittleFS on `spiffs`, then `storage`, then **scans every data partition** | Each candidate, on mount failure | **Latent H1:** formats `mcdata` if `spiffs` is missing or won't format; H5 at boot; H10 | **Conditional**: only while `spiffs` exists; never remove or rename it |
| **NEMO v3.2.2** · `M5Nemo-v3.2.2-M5Cardputer.bin` (`90e65f8c`) | Merged (4 MB layout). Slot 0x230000 + unused `spiffs`. Fits | None (NVS `eeprom`) | — | H5 (core only) | **Safe** |
| **Evil-Cardputer v1.5.9** · `Evil-Cardputer-v1-5-9.bin` (`bf6b2718`, repository file) | Merged. Slot 0x3F0000 + `spiffs`. Fits first and later | None reachable (latent NULL-label SPIFFS) | — | Erases the shared coredump at boot; H5 and H6 on demand | **Conditional** |
| **M5Apps 2.7** · `M5Apps_2.7_full.bin` (`04a87f93`) | Merged. Slot 0x170000. Fits | Its own `apps_nvs` (absent) | — | **H4**: rewrites the partition table and otadata | **Unsafe** |
| **PocketWUI v2.2.0** · `PocketWUI.bin` (`d182bea6`, app-only) | App-only. Slot 0x170000. Fits | None | — | H6 (raw SD "drive mode"); no serial console while running | **Conditional**: treat the SD card as exposed; recover through download mode |
| **NVS Manager v1.0.0** · `nvs-manager-1.0.0-cardputer-launcher.bin` (`720fd5c1`) | App-only. Slot 0xA0000. Fits | None | — | Operator can erase any namespace; SD backups hold secrets | **Safe** (operator care) |
| *Not available:* **MeshCore official** companion-v1.18.0 (`81dbae5`) | No Cardputer ADV variant; PR #2496 open and unmerged (2026-12-01) | — | — | Any ESP32 companion build is H1 and H5 | **No ADV build** (a port of the stock companion would be Unsafe) |
| **Meshtastic 2.7.26** · ADV `factory.bin` from `firmware-esp32s3-2.7.26.54e0d8d.zip` (`fcac1774`; parsed 2026-11-30, not re-inspected) | Merged. Slot 0x220000 + `spiffs` 0x70000. Fits [arithmetic] | LittleFS, label `spiffs` | At boot | H5 (factory reset), H10; OTA reboots into `ota_1` only if a MeshtasticOTA loader is there | **Conditional** |
| **Meshtastic-ADV v1.1.2** · `meshtastic-adv-v1.1.2.factory.bin` (`b8a47281`); `meshtastic-adv-cardputer-adv-merged.bin` (`533ad666`) | factory: slot 0x220000 + empty `font` + `spiffs`. Fits. merged: `font` payload 0x230000, **doesn't fit** | LittleFS `spiffs`; fonts read from label `font` | At boot | Author says Launcher installs fail; private keys synced to SD in plain text automatically; H5, H10 | **Unsupported** |
| **arthubhub MeshCore v1.0.0** · `cardputer_adv_standalone-v1.0.0.bin` (`28e8894d`), `_standalone_map` (`914f97aa`), `_dual` (`b349e126`) | standalone(_map): slot 0x100000 + `spiffs` **"use remaining"** (all free flash). dual: only its first app is installed (H8). Fit | LittleFS, label `spiffs` | Any unmountable content, at boot | H8 (switches boot slot under Launcher), H10; standalone's `spiffs` survives and starves later guests (H7) | **Conditional** |
| arthubhub MeshCore v1.0.0 · `cardputer_adv_companion_ble-v1.0.0.bin` (`c6c54178`) | Merged. Slot 0x160000 + `spiffs`. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot | H1, H5; would use the resident's identity files | **Unsafe** |
| **MultiMote MeshCore 2026.10.1** · `cardputer_adv_companion_radio_ble-v1.17.1-2026.10.1.bin` (`99318001`, app-only) | App-only. Slot 0x160000. Fits | The SD card (identity at the SD root, unencrypted) | — | Factory reset erases all NVS [V] and probably formats `mcdata` [I] | **Conditional**: never use its factory reset |
| **Stachugit MeshCore v1.10** · `firmware_CapLoRa1262.bin` (`54e9dbf1`, 8 MiB padded) | Merged. Slot 0x160000 + `spiffs`. Fits | **SPIFFS, NULL label: opens `mcdata`** | At boot; UI factory reset | H1 | **Unsafe** |
| **Ratspeak 2.3.5** · `cardputer-standalone-launcher.bin` (`5ed50f0f`) | Merged. Slot 0x1F0000 + `littlefs` (SPIFFS subtype, linked to the app) 0x70000. Fits | LittleFS, label `littlefs`, then `spiffs` | Only a blank partition; otherwise asks | H5 on a confirmed factory reset; deleting the app erases `littlefs` | **Safe** |
| Ratspeak 2.3.5 · `cardputer-rnode.bin` (`0b919534`) | Merged. Slot 0x190000 + `spiffs`. Fits | RNode console mode: **SPIFFS, NULL label** | On mount failure | H1 | **Unsafe** |
| **roro9stack v0.36.0** · `roro9stack-v0.36.0-factory.bin` (`3a7b12fe`) | Merged OTA pair: only `app0` installed. Slot 0x2E0000 + `spiffs`. Fits | No flash filesystem found [I, partial review] | — | **H3**: signed OTA to the next slot (wraps to MeshCore's); rollback rewrites otadata; whole-card SD format on request (H6); EU868-only TX | **Unsafe** |
| **M5Stack UserDemo ADV-V0.3** · `K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin` (`7bb15324`) | Merged. Slot 0x290000, no data partition. Fits | None | — | H5 at startup; LoRa fixed at 868.0 MHz, and "GPS mode" sends the position about every second | **Safe** for storage; **no LoRa in the US** |

### Per-firmware notes

Citations are file:line at the pinned commit in the table. Upstream URLs are in [Upstream links](#upstream-links-accessed-2026-11-30-and-2026-12-01).

#### Resident: zbruceli MeshCore v0.5.0 (`a06ed3a`)

- **Mount:** `SPIFFS.begin(false)`, then `SPIFFS.begin(true)` on failure, which formats (`src/main.cpp:256-262`). NULL label, so the first SPIFFS-subtype partition. Arduino 2.0.17, IDF v4.4.7 [V].
- **Other wipes:** the on-device factory reset formats SPIFFS only (`src/store.cpp:230-233`). The MeshCore phone app's factory reset (`CMD_FACTORY_RESET`) also calls `nvs_flash_erase()`, which wipes **Launcher's and every guest's NVS** (engine `81dbae5` `examples/companion_radio/DataStore.cpp:166-177`, `MyMesh.cpp:1965-1970`) [V].
- **SD:** mounted only while wardrive logging, never formatted (`src/target.cpp:202`; `format_if_empty` defaults to false, arduino 2.0.17 `SD.h:31`) [V].
- **No OTA, no partition writes** [V grep]. USB-Serial-JTAG console (`platformio.ini:16-17`) [V].

#### ESP32 Bit Pirate v1.8 (`8a91778`)

- **Mount:** LittleFS with the default label `spiffs`, format-on-fail, **only on demand**: storage features and the Wi-Fi web terminal (`src/Services/LittleFsService.cpp:7-16`; call sites in `HttpServer.cpp`, `ProfileShell.cpp`, `SysInfoShell.cpp`) [V].
- **Explicit format** (`LittleFsService.cpp:267-272`) formats the stored label `spiffs`. Its remount passes an empty label, which matches no partition and fails without formatting [V; see negative results].
- **NVS:** `wifi_settings` (SSID and password in plain text). Its own code never erases NVS (`SdrCaptureService.cpp:154-155`: "Never erase the user's NVS"); the Arduino core still does when NVS is full [V].
- **USB:** TinyUSB (`ARDUINO_USB_MODE=0`, `platformio.ini:26-31`), so no USB-Serial-JTAG while it runs; use download mode for host steps. Its USB mass-storage mode hands the raw SD card to the host (`UsbS3Service.cpp:183-234`) [V].
- **Pins:** ADV `PROTECTED_PINS` omits the internal I2C (8/9) and keyboard interrupt (11) (`platformio.ini:294`) [V]. Cap RF-switch support is on `main`, not v1.8.
- **No storage changes on `main` since v1.8** (GitHub compare, 2026-12-01: 35 commits; LittleFS read-buffer size only) [V].
- **Hardware:** installed and booted in rehearsal attempt 1, where it shared MeshCore's partition because the rename hadn't been written. With `mcdata` separate it is untested [HW].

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
- **H9:** at boot it registers a RAM-only `vfs` from the end of the last partition to the end of flash (`ports/esp32/main.c:255-275`, since v1.26.0) and creates LittleFS there if that region starts with 0xFF [V]. Under Launcher that region is free space the next install will reuse without erasing.
- **Workaround [I][HW]:** before its first boot, add a `vfs` data partition in Partition Manager and Format it (MicroPython finds `vfs` by label, any subtype). Delete it by hand later: Launcher doesn't link it to the app.
- **NVS:** erased when full (`main.c:245-249`) [V]. **USB:** TinyUSB CDC with esptool's reset into download mode supported [V].

#### Picoware v2.6.0 (`8915fbe`)

- **App-only** image from the repository's `builds/MicroPython/` (no release assets) [V]. Its own table is ignored under Launcher.
- **H9 like upstream MicroPython** (its base, `e48f50b`, `main.c:261-280`) [V base; I that the frozen boot path is unchanged].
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
- So it is safe only while a `spiffs` partition exists and formats cleanly. Never remove or rename `spiffs` while BreezyBox is installed.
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

- **Mount:** LittleFS, label `spiffs`, `FSCom.begin(true)` at boot (`src/FSCommon.h:34-40`) [V].
- **OTA:** an admin `ota_request` reboots into `ota_1` only if that slot holds a MeshtasticOTA loader (`src/platform/esp32/MeshtasticOTA.cpp:64-106`). Under Launcher `ota_1` holds another app, so the request is refused [V code; I outcome]. The request stores the Wi-Fi SSID and PSK in NVS in plain text (`:50-62`) [V].
- **NVS:** a full factory reset calls `nvs_flash_erase()` (`src/mesh/NodeDB.cpp:539-544`), from the admin API or a keyboard event [V].
- **ADV variant:** drives the Cap RF switch (PI4IOE P0), TCXO 1.8 V marked optional; no SD use [V]. 2.8.3 (alpha) keeps the same storage and OTA logic [V].
- **Meshtastic-ADV** adds a `font` partition (SPIFFS subtype, read only) and **syncs profiles holding the private keys to SD automatically, unencrypted** (`/meshtastic-adv/<device id>/profile-*.bin`; README:93-103). Its README says Launcher app-slot installs end in restarts and a dead keyboard (README:76) [V].

#### arthubhub MeshCore v1.0.0 (`75b5ee3`)

- **standalone / standalone_map / dual:** LittleFS on `spiffs` that **formats any unmountable content** at boot (`variant/CpadvDataFs.cpp:41,54-69`; `app/device/main.cpp:422`) [V].
- **Boot switching under Launcher:** `dualBootImage()` is true whenever `ota_0` and `ota_1` both hold valid apps, which Launcher makes true; Settings "Phone mode", the console `boot` command and Esc×3 then call `esp_ota_set_boot_partition` on the other slot (`variant/CpadvBoot.cpp:27-62`) [V]. That bypasses Launcher and boots whatever app is there, usually the resident [I].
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

## Against the guest-environment architecture

The [guest-environment research](../research/guest-environments.md) (protocol P with G1c) stages a guest's app, data partition and `nvs` from SD and captures them back. This catalog adds requirements on guests that P assumes but has not yet stated [I from the mechanisms above]:

- **P protects guests from each other, not the resident from a guest.** Under Option A (a resident present), H1–H4 reach `mcdata` and MeshCore's app regardless of staging. A guest with any of them stays excluded.
- **Capture must cover everything a guest writes.** H9 guests write outside any declared partition, so a capture of "the guest's data partition" would miss their filesystem. P would need to stage the region explicitly, or give such guests a declared `vfs`.
- **Guests can declare more than one data partition** (Meshtastic-ADV `font` + `spiffs`; UIFlow2 `sys` + `vfs`). Capture and staging must handle a list, not one partition.
- **H3 and H8 write otadata or other app slots.** P's commit and enable steps assume only Launcher changes otadata and the bootability bytes. A guest that calls `esp_ota_set_boot_partition` breaks that assumption.
- **H6 targets P's store.** Guests with SD format features or raw USB mass storage can destroy the SD generations. The [second-SD-partition idea](../research/guest-environments.md#finding-7-a-second-sd-partition-as-the-store-feasible-not-a-security-boundary) already notes the USB exposure.
- **H5 becomes contained** if `nvs` is staged per guest and Launcher's own state lives in the record store; today it is not.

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
| **zbruceli/meshcore_cardputer** ("Bruce's MeshCore"), *currently installed* | v0.5.0 (2026-11-25) | MIT | Yes, ADV-only [V] | Yes (P0, DIO2, TCXO 1.8 V) [V] | Yes, plus a wardrive CSV logger [V] | USA preset 910.525 MHz / 62.5 kHz / SF7 [V] | Merged @0x0 (`default_8MB`) | SPIFFS `0x670000/0x180000`: identity, contacts, channels, messages. **No key export** [V] | Upstream MeshCore 1.18.0 engine plus a keyboard UI and BLE companion. GPIO46 fix pending (PR #3) |
| MeshCore (official) | companion-v1.18.0 (2026-10-15) | MIT | **No target** [V] | — | — | USA preset | — | — | Feature request #2458 closed "not planned". Community PR #2496 open, unreviewed |
| arthubhub/meshcore-cardputer | v1.0.0 (2026-11-22) | **none** | Yes [V] | Yes [V] | Yes [V] | Yes [V] | Merged; Launcher-oriented layouts | LittleFS (standalone); the companion build mounts SPIFFS with no label. **On-device SD backup including the private key** [V] | No license, so its code cannot be reused |
| MultiMote/meshcore-cardputer-adv | 2026.10.1 (2026-10-18) | MIT | Yes | Yes | Yes (CASIC standby) | Configurable [I] | Custom flasher / esptool | **Entire MeshCore data store, including the identity, on SD** [V] | Development "paused" |
| Stachugit/MeshCore-Cardputer-ADV | v1.10 (2026-01-27) | MIT | Yes | Yes | Yes | Unclear [?] | Web flasher | SPIFFS with no label: opens the resident's `mcdata` under Launcher | Dormant; GPIO46/Cap init fix unmerged. Avoid |
| **Meshtastic** (official) | 2.7.26 stable (2026-06-24); 2.8.x alpha | GPL-3.0 | Yes, `m5stack-cardputer-adv` [V] | Yes [V] | Yes [V] | Yes: LongFast 906.875 MHz / 250 kHz; 2.8 BaseUI → 500 kHz LongTurbo [V] | Web flasher (tier 1), esptool | LittleFS on `spiffs` @0x670000. SD backup only on an unreleased branch [V] | Best-supported radio firmware. **Not interoperable with MeshCore** (different sync word/protocol) [V] |
| Meshtastic ADV (fork) | v1.1.2 (2026-10-09) | GPL-3.0 | Yes [V] | Yes [V] | Yes [I] | Yes [I] | Web flasher, Launcher catalog, esptool | Flash plus **automatic SD profile including keys** [V] | Keyboard chat UI on the 2.7.26 core |
| Ratspeak handheld (Reticulum) | 2.3.5 (2026-11-08) | Reticulum License (non-OSI) | Yes [V] | Yes [V] | GPS time [V] | 915.000 MHz [V] | Web flasher, Launcher bin | Flash, optional SD | Standalone LXMF plus RNode mode for Sideband |
| roro9stack | v0.36.0 (2026-11-25) | GPL-3.0 | ADV-only [V] | MeshCore messenger [V] | Yes [V] | **EU868 only** [V] | factory.bin, signed OTA | SD, NVS | Strong engineering practice; US TX missing. Its OTA writes the next app slot, so it is unsafe as a Launcher guest |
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
| BreezyBox | v1.4.1 (2026-10-01) | MIT | Yes, runtime detection [V] | — | Merged (Launcher-compatible layout) | LittleFS on `spiffs`, with a fallback that formats other data partitions; SD | Shell, SSH client with known-hosts, vi, Lua |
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
| M5Launcher | Per-app data partition isolation, warnings on filesystem-type change, SHA-256 in catalog manifests | Not found as issues |
| arduino-esp32 | `Update.begin()` ignores its `label` argument since 3.3.2 (#11856), so filesystem updates write the first SPIFFS-subtype partition (H2). A report with a synthetic reproduction and a one-line fix | No report found (2026-12-01); related open feature request #10516 |
| BreezyBox | Don't format partitions found by the fallback scan; format only its own `spiffs`/`storage` | Not found as an issue |
| ESP32 Marauder | Mount SPIFFS by label; disable SD self-update under Launcher, as PocketWUI does (`firmware.cpp:12-17`) | Not found as issues |
| MicroPython | Skip the dynamic `vfs` when the region isn't erased or a launcher app (`test`/`factory` beside OTA apps) is present | Discussion first; not found |
| M5Launcher | Never offer a layout-menu choice that drops a data partition no installed app links (such as `mcdata`) without naming it | Fits the fork's small-fix series |

## Upstream links (accessed 2026-11-30 and 2026-12-01)

- MeshCore ports: https://github.com/zbruceli/meshcore_cardputer · https://github.com/meshcore-dev/MeshCore · https://github.com/arthubhub/meshcore-cardputer · https://github.com/MultiMote/meshcore-cardputer-adv · https://github.com/Stachugit/MeshCore-Cardputer-ADV
- Meshtastic: https://github.com/meshtastic/firmware (`variants/esp32s3/m5stack_cardputer_adv`) · https://github.com/anton-vinogradov/meshtastic-adv
- Reticulum / other radio: https://github.com/ratspeak/ratspeak-handheld · https://git.twis.la/twisla/roro9stack · https://github.com/markqvist/RNode_Firmware · https://github.com/richonguzman/LoRa_APRS_Tracker
- GNSS: https://github.com/alcor55/Cardputer-GPS-Info · https://github.com/cdaller/cardputer-gps-logger-nmea-server
- General: https://github.com/geo-tp/ESP32-Bit-Pirate · https://github.com/BruceDevices/firmware · https://github.com/justcallmekoko/ESP32Marauder · https://github.com/n0xa/m5stick-nemo · https://github.com/chrisdiana/breezybox-cardputer · https://github.com/AFetisa/pocket-wui · https://github.com/FoxKyong/nvs-manager · https://github.com/geo-tp/Ultimate-Remote · https://github.com/m5stack/M5Cardputer-UserDemo (branch `CardputerADV`) · https://github.com/d4rkmen/M5Apps · https://github.com/HorseyofCoursey/EMBER · https://github.com/geo-tp/MicroCOM
- Scripting: https://github.com/m5stack/uiflow-micropython · https://github.com/echo-lalia/MicroHydra · https://github.com/jblanked/Picoware · https://github.com/adafruit/circuitpython
- Launcher: https://github.com/bmorcelli/Launcher
- Frameworks: https://github.com/espressif/arduino-esp32 (tags 2.0.17, 3.3.0–3.3.9; commits `ef453a5832`, `298e40c765`) · https://github.com/espressif/esp-idf (v4.4.7, v5.5.4) · https://github.com/joltwallet/esp_littlefs (v1.20.0) · https://github.com/micropython/micropython (v1.29.0; commit `2a0e2b578265`) · https://github.com/7h30th3r0n3/Evil-M5Project

Asset digests and Launcher install plans for the guest catalog are tracked in [`research/firmware-catalog/`](../../research/firmware-catalog/README.md). Older detailed notes and per-claim sources for the ecosystem overview are kept locally in `.project-plans/research/` (2026-11-30 radio and general ecosystem notes; 2026-12-01 catalog note).
