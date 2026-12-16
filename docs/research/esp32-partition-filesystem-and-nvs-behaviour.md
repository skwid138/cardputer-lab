# ESP32 partitions, filesystem mounts and NVS under multi-firmware switching (#9)

How the ESP32-S3 boot chain, the partition table, Arduino-ESP32's filesystem mounts and its NVS start-up decide which
flash a firmware actually touches when several firmwares share one 8 MiB flash. It collects the platform facts behind
the lab's Launcher layouts and the managed fixed-slot design, at the versions the lab builds with today.

- **Status:** research. Source-level facts and inferences only. **Nothing here is hardware-validated**, except where a
  row names the public hardware record it comes from (one disposable ESP32-S3 test board, not the Cardputer).
- **Three states, kept apart:** the managed Launcher fork and cardlab's declaration checks are *implemented* and
  *automatically validated* on the host (draft PRs, not merged); none of the behaviour below has been observed on the
  Cardputer as part of this note.
- **Not decided here:** admission policy. Which runtime writes, if any, an admitted guest may cause is an open owner
  decision. Mechanical manifest checks (what cardlab and the fork parse) are a different thing from the review-based
  policy (what a declaration's author asserts); this note keeps them apart.
- **Related:** stock flows and boot facts in [Stage 0](lifecycle-stage0.md) §2 and
  [guest environments](guest-environments.md#boot-facts-the-analysis-stands-on-v); guest hazards H1–H10 in the
  [firmware catalog](../ecosystem/firmware-compatibility.md#what-makes-a-guest-dangerous); the co-install layout in
  [ADR-0003](../adr/0003-launcher-resident-meshcore-co-install.md); the managed design in
  [ADR-0004](../adr/0004-managed-fixed-slots-first-lifecycle-increment.md) (merged with PR #92 on 2026-12-16); build
  pinning in
  [reproducible builds and supply chain](reproducible-builds-and-supply-chain.md).
- **Labels:** [V] verified on 2026-12-15 in the cited source at the tag or commit in [Provenance](#provenance);
  [S] a prior lab record or community source, not re-verified here; [I] inference; [HW] needs physical validation;
  [?] unresolved.

## Summary

1. **A NULL partition label means "first match in table order".** `esp_partition_find_first` walks the table in order
   and compares labels only when one is given [V]. So a mount or update without a label lands on whichever partition of
   that subtype comes first, which the table decides, not the firmware.
2. **`SPIFFS.begin()` defaults to a NULL label; `LittleFS.begin()` defaults to `"spiffs"`** [V Arduino-ESP32 3.3.13 and
   4.0.0]. ESP-IDF resolves the NULL SPIFFS label to the first SPIFFS-subtype data partition [V v6.1.1]. On both the
   co-install table and the managed table that is the resident's `mcdata`, not the guest's `spiffs` [S ADR-0003,
   ADR-0004].
3. **An unlabelled mount cannot be admitted** under the managed design's `fs_only` claim as worded in draft lab PR #96
   and the fork's draft #17, because where it lands is a
   property of the table, it can reach another firmware's data (and format it on a failed mount), and nothing in an
   image's header or size shows it. Whether a guest names its label is established only by source review (§2.3).
4. **Every Arduino-ESP32 firmware erases the whole first NVS partition** when `nvs_flash_init()` returns
   `ESP_ERR_NVS_NO_FREE_PAGES` or `ESP_ERR_NVS_NEW_VERSION_FOUND` [V 3.3.13, 4.0.0]. On a shared `nvs` that removes every
   namespace, Launcher's included. For the firmware catalog's compatibility classes, an owner rule (2026-12-03) says
   this platform recovery path doesn't count against a guest. For managed-slot admission it is a **shared-state risk
   with no decided policy**, not an accepted exception (§3).
5. **A merged build image carries a partition table.** Written at 0x0 it replaces the bootloader and table and erases
   `nvs` and `otadata`; an image built for the managed environment still carries the stock four-entry table. Only the
   app-only `firmware.bin` applies to an existing layout (§4).
6. **Arduino-ESP32's `Update.begin()` label bug is fixed upstream but not released.** Since 3.3.2 every filesystem
   update ignored the label [V]. The fix, PR #13245, was merged on 2026-12-14 as `b458900`; on 2026-12-15 it is on
   `master` only, in no release tag [V]. Guests built on 3.3.2 to 4.0.0 keep hazard H2 (§5).

## 1. Partition table, app slots and boot selection

**Table format** [V `tools/gen_esp32part.py` 1.5 at Arduino-ESP32 4.0.0]:
- The table lives at 0x8000 in one 4 KiB sector; entries, then an MD5 record (`EB EB` + 14×`FF` + MD5), then `FF`
  padding, all within 0xC00 bytes (`:21-23`, `to_binary` `:392-399`). The generator refuses a table that reaches
  0xC00 bytes, so with the MD5 record at most **94** entries fit [I arithmetic on 32-byte entries; the lab's pinned
  generator was observed to write 94 and refuse 95, S].
- App partitions are 0x10000-aligned, data partitions 0x1000-aligned (`:105-110`); the first partition starts at or
  above the end of the table sector (`:222, 301-306`).

**Layouts in use or planned:**

| Layout | Entries | Status |
|---|---|---|
| Stock Launcher 3.1.0 (`support_files/custom_8Mb.csv`) | `nvs` 0x9000/0x5000, `otadata` 0xE000/0x2000, `app0` (**`test`** subtype) 0x10000/0x150000, `coredump` 0x160000/0x10000 | [V Launcher `20f41f0`] |
| Co-install (ADR-0003) | stock prefix + resident `meshco` (ota_0) + `mcdata` (SPIFFS, first) + one guest app + guest `spiffs` | in use since 2026-12-10 [S ADR-0003] |
| Managed fixed slots (ADR-0004) | stock prefix + `meshco`, `mcdata` 0x2E0000, managed app `bitpir` 0x350000, managed data `spiffs` 0x730000, `lcrec` 0x7F0000 (nine entries in all) | **plan only**: no table binary has been built or reviewed [S] |

**Boot selection** [V ESP-IDF v6.1.1 `components/bootloader_support/src/bootloader_utility.c`]:
- With both `otadata` entries invalid, or no OTA app in the table, the bootloader boots the factory app if there is one,
  else `ota_0` (`:404-421`). Otherwise the active entry's sequence number, modulo the number of OTA apps, picks the
  slot (`:437-442`).
- An entry in state `NEW` is rewritten to `PENDING_VERIFY` only when the *bootloader* was built with rollback enabled
  (`:443-447`).
- If the chosen image is invalid, the bootloader tries lower slots down to factory, then higher OTA slots, and only
  then the `test` app (`:575-623`). Launcher sits in the `test` slot, so **any valid OTA app wins over Launcher** on a
  plain fallback [V; consistent with S guest-environments.md].
- An image is invalid when its magic byte is not 0xE9 or its appended SHA-256 fails; the managed design uses the magic
  byte as its enable/disable switch [S guest-environments.md, Stage 0 §2].
- Launcher's own boot-on-power-on behaviour comes from its keyboot bootloader, not from ESP-IDF [S guest-environments.md].
  **The bootloader that runs is whichever one was last written to the device**; an app-only update keeps it, and whether
  an older bootloader boots a newer app correctly is [HW].

**otadata writers** that matter for switching:
- Launcher 3.1.0 writes a guest's entry with state `ESP_OTA_IMG_UNDEFINED` (`src/partition_table_model.cpp:988`
  [V `20f41f0`]; the managed fork keeps it, `:1002` at `957f73a` [V]). The bootloader therefore never moves it to
  `PENDING_VERIFY`, and Arduino's start-up rollback check (below) is not reached for a guest Launcher launches [I from V].
- Arduino's `initArduino()` marks a `PENDING_VERIFY` app valid (or invalid and reboots, if the weak `verifyOta()` hook
  returns false) when built with `CONFIG_APP_ROLLBACK_ENABLE` and unless the weak `verifyRollbackLater()` hook returns
  true (`cores/esp32/esp32-hal-misc.c:318-331` [V 4.0.0]).
- Erasing `otadata` is not a fail-closed gate: with no factory app the bootloader boots `ota_0` and initialises
  `otadata` itself [V `:404-421, 487-497`; S Stage 0 §1 item 2].

## 2. Filesystem mount-label resolution

### 2.1 What each default resolves to

| Call (Arduino-ESP32 3.3.13 / 4.0.0) | Default label | Lookup | Co-install and managed tables |
|---|---|---|---|
| `SPIFFS.begin()` | `NULL` (`libraries/SPIFFS/src/SPIFFS.h:25`) [V] | ESP-IDF: NULL → first **SPIFFS-subtype** data partition; a label → that label, **any** data subtype (`components/spiffs/esp_spiffs.c:157-160`) [V v6.1.1] | **`mcdata`**, the resident's data |
| `SPIFFS.begin(…, "spiffs")` | explicit | by label, any subtype [V] | the guest's `spiffs` |
| `LittleFS.begin()` | `"spiffs"` (`libraries/LittleFS/src/LittleFS.h:29`) [V] | esp_littlefs: a label → that label, any subtype; NULL → first LittleFS-subtype (0x83) partition (`src/esp_littlefs.c:1398-1450`) [V v1.22.1; the exact version in the prebuilt libraries is ?] | the guest's `spiffs` |
| `FFat.begin()` | `"ffat"` (`libraries/FFat/src/FFat.h:22, 29`) [V] | by label | no such partition: the mount fails [I] |
| `Update.begin(n, U_SPIFFS / U_FLASHFS, …, label)` | label ignored on 3.3.2–4.0.0 | `U_SPIFFS`: first SPIFFS partition; `U_FLASHFS`: first SPIFFS, else FAT, else LittleFS | **`mcdata`** (§5) |

`esp_partition_find_first` builds its list in table order and skips an entry only when a label is given and differs
(`components/esp_partition/partition.c:204-208, 363`) [V v6.1.1]. An empty-string label matches no labelled partition
[S firmware-compatibility.md, v5.5.4].

### 2.2 Format on failure follows the same resolution

`SPIFFS.begin(true)` retries a failed mount by calling `format()` on the same NULL label, then mounts again
(`libraries/SPIFFS/src/SPIFFS.cpp:66-73` [V 4.0.0]). With no label, the partition formatted is the first SPIFFS-subtype
one: on our tables the resident's `mcdata`. A guest whose SPIFFS mount fails there (for example because it expects
another format version or size) erases another firmware's data [I from V; the effect is H1 in the catalog].

### 2.3 Why an unlabelled mount cannot be admitted

The managed design's `fs_only: true` claim says that all of a guest's application persistence is in its declared data
partition and that every mount resolves to that partition by its label (wording on
[draft PR #96](https://github.com/skwid138/cardputer-lab/pull/96), cardlab README "What the claims cover").
An unlabelled mount fails that claim for four reasons:
- **The table decides, not the guest.** A NULL label lands on the first partition of its subtype. On the managed table
  `mcdata` precedes `spiffs`, so `SPIFFS.begin()` reaches the resident [V lookup; S layout order, ADR-0004].
- **It is a storage collision** (CONTEXT.md): two firmwares mount one data partition, and §2.2 can turn a failed mount
  into a format.
- **No image property shows it.** Header, size and digest say nothing about which label a mount passes. Only a review of
  the guest's source, and of the libraries it links, establishes it [I].
- **Nothing enforces it on the device.** The managed fork reads only the four declared claims and does not inspect
  mounts; cardlab checks a declaration's form and binding, not whether its claims are true [S draft #96 README].

The resulting rule, stated for declaration review: **every mount names the declared label, or uses a default that
equals it** (`LittleFS.begin()` on a guest slot labelled `spiffs` does; `SPIFFS.begin()` does not). This is a review
criterion, not a mechanical check.

## 3. Runtime NVS behaviour

**What Arduino does at every boot** (`initArduino()`, `cores/esp32/esp32-hal-misc.c:335-351` [V 4.0.0; same code at
3.3.13 `:336-352`]):
1. `nvs_flash_init()` initialises the partition labelled `nvs` (`NVS_DEFAULT_PART_NAME`, `nvs.h:57`;
   `nvs_api.cpp:184-209`) [V ESP-IDF v6.1.1].
2. On `ESP_ERR_NVS_NO_FREE_PAGES` or `ESP_ERR_NVS_NEW_VERSION_FOUND` it looks up the **first NVS-subtype data partition
   with a NULL label**, erases the whole of it with `esp_partition_erase_range(partition, 0, partition->size)`, and
   initialises again [V].
3. `NO_FREE_PAGES` means no free page is left (`nvs_pagemanager.cpp:130-133`); `NEW_VERSION_FOUND` means a page header
   carries a newer format than this build's (`nvs_page.cpp:72-73`) [V v6.1.1]. All ESP-IDF versions the catalog
   compares use the same page version, so a full NVS is the realistic trigger [S firmware-compatibility.md].

**Consequences on a shared `nvs`:**
- The erase covers **all namespaces**: Launcher's app registry and settings, the managed fork's bond ownership and bond
  stash, the resident's NVS-held settings, and every other firmware's preferences, Wi-Fi and BLE data [S draft #96
  README; I].
- It is not specific to guests. Launcher and every Arduino-ESP32 firmware on the device run the same start-up [V same
  core], and some firmwares erase NVS on purpose (factory resets, a full-NVS fallback) [S catalog H5].
- The erase looks up the first NVS-subtype partition while the failing init used the label `nvs`. On a table where
  those differ, the erase would hit a partition other than the one that failed [I from V]. On the stock, co-install and
  managed tables there is one NVS partition, so they coincide [V stock CSV; S the other two].
- As NVS fills, churn concentrates on the remaining free pages before the full condition is reached
  ([flash endurance](flash-endurance.md#nvs-fill-concentrates-wear)) [S].
- The managed design never captures or restores NVS; NVS-held state is lost per switch by design (ADR-0004) [S].

**Policy state.** For the firmware catalog, the owner rule of 2026-12-03 applies: the framework's erase of a full or
unreadable NVS is a platform recovery path that doesn't count against a guest, a platform risk the backups cover; a
guest's own code that erases the shared NVS does count ([catalog](../ecosystem/firmware-compatibility.md)). For
managed-slot admission, a listing of this erase as an expected *runtime* write (outside a guest's claims, for one pinned
runtime) exists in the draft cardlab README. Whether admitted guests may cause it at all, and how an unlisted runtime
would be refused mechanically (for example by comparing an image's `esp_app_desc_t.idf_ver` with listed runtimes), are
**open owner decisions**. Today cardlab requires only a non-empty `basis` and the device reads only the claims [S].
A proposed hardware criterion, digesting `nvs`, `otadata` and `coredump` before and after each guest boot and
accounting for every change, has not been run [HW].

## 4. App-only versus merged images

- **How a merged image is laid out.** esptool's `merge_bin` writes each input at its flash offset and pads the gaps
  with `0xFF` (`esptool/cmds.py:3263, 3372-3377` [V esptool v5.6.0]). The lab's Launcher builds merge the bootloader at
  0x0, the table at 0x8000 and the app at 0x10000 [S build records].
- **What writing it at 0x0 does.** It replaces the bootloader and the table, and its `0xFF` gap over 0x9000–0xFFFF
  erases `nvs` and `otadata` on the stock layout [S: decoded build image, 2026-12-15; I from the gap rule].
- **A managed build's merged image is a stock-layout image.** Its table is the build's `partitions.bin` from the stock
  four-entry CSV; it has no `lcrec`. A device flashed with it is unmanaged and behaves as stock. An earlier lab
  statement that it was for a full-flash procedure on a managed unit was wrong and was corrected on 2026-12-15 [S].
- **App-only.** `firmware.bin` written to `app0` at 0x10000 changes only the 4 KiB sectors it covers (esptool rounds
  up to whole sectors); cardlab's `slot plan` checks that range against the real table before any write [S cardlab
  README]. It keeps the device's bootloader (see §1).
- **The managed table is a separate artefact.** Generating it, reviewing it against the fork's layout policy and writing
  it are three separately approved stages; none has happened [S].
- **Launcher installs only the first app of a merged image** (catalog H8) [S].

## 5. Arduino-ESP32 `Update` partition-label issue (espressif/arduino-esp32 #13238, #13245)

| Ref | Filesystem lookups in `libraries/Update/src/Updater.cpp` | Source |
|---|---|---|
| 3.3.1 | `U_SPIFFS` passes `label` (`:157`), falls back to the first FAT partition (`:160`) | [V] |
| 3.3.2 | every filesystem branch passes `NULL` (`:157, 164, 171, 178-183`); from PR #11856, commit `ef453a5832` | [V `ef453a5` is in 3.3.2, not in 3.3.1] |
| 3.3.13, 4.0.0 | `(void)label;` (`:204`); `NULL` at `:271, 278, 285, 292-297` | [V] |
| `master` after PR #13245 | `label` passed to all six lookups; `(void)label` removed | [V `b458900`] |

- **The fix** (merged 2026-12-14T10:53:56Z as `b458900`; issue #13238 closed as completed) [V GitHub API, 2026-12-15]:
  a NULL label keeps the first-match search and `U_FLASHFS`'s SPIFFS → FAT → LittleFS order; a label that names no
  eligible partition fails with `UPDATE_ERROR_NO_PARTITION` instead of writing another partition; `U_FLASH` is
  unchanged. It adds the `tests/validation/update_partition_label` suite, whose table holds two partitions of each
  filesystem subtype [V commit].
- **Release state** [V 2026-12-15]: `b458900` is an ancestor of `master` (`3594ab5`) and of no tag; the newest
  releases are 4.0.0 (2026-11-19) and 3.3.13 (2026-11-17). Neither contains it.
- **Hardware evidence:** the regression and the patch were run on one disposable ESP32-S3 test board, not the Cardputer
  ([esp32-lab results](https://github.com/skwid138/esp32-lab/blob/d533db9f87df39cf012578d7142791ca0c1c495c/docs/update-partition-label-results.md)):
  3.3.2, 3.3.13 and 4.0.0 wrote the first SPIFFS partition for labelled requests; patched 3.3.13 passed all 11 cases.
  The merged `Updater.cpp` is the same git blob (`4440f7bb7f`) as the post-image of that experiment's patch, and 3.3.13,
  4.0.0 and the merge's parent share the pre-image (`b85c966130`) [V blob IDs]. So the tested file is the shipped file;
  it was run on a 3.3.13 base only, not on 4.0.0 or `master` [I]. Upstream CI built the new suite but did not run it on
  its simulated targets for this fork PR [S PR #13245 checks].
- **For the lab:** until a guest is built on a release that contains `b458900` *and* passes a label, a filesystem
  update from that guest writes the first SPIFFS partition, `mcdata`, on our tables. Hazard H2 stands for every guest on
  3.3.2 through 4.0.0 [I from V].

## 6. What is established, and how far

| Claim | State |
|---|---|
| Lookup and default-label behaviour (§2.1), NVS start-up erase (§3), rollback hook, bootloader selection (§1) | source-verified [V]; not observed on the Cardputer [HW] |
| Merged-image contents and the stock table inside a managed build | decoded from build artefacts [S]; never written to a device |
| `fs_only` mount rule and the NVS listing | review policy on draft PRs; no mechanical check [S] |
| Update label regression and fix | hardware-validated on one test board for 3.3.1–4.0.0 and patched 3.3.13 (the merged file, by blob ID); not run on 4.0.0 or `master` |
| Managed table | plan only; no artefact |

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-15 |
| Arduino-ESP32 | tags `3.3.1` `54154c7806b9922cba24bdcd5b4086482f22209d`, `3.3.2` `ee98cf3ca1bccebcfb9e74ed906b51983e416202`, `3.3.13` `d5dda5840f16908e937f74377931f1f04e7cc346`, `4.0.0` `bc8ab15634eb0402d39e1e259a5a4a29be3e6e1c`; fix `b458900fb53903844f5d383e044d5e64527e5cb6` (PR #13245); `master` `3594ab50062dfe8fc2869ad7278e8be01b277c39`; #11856 `ef453a58328c5ed2313da0df7b176573ec0e4ba3`. Read with `git show`/`git grep` on a local clone at those refs (no checkout) |
| ESP-IDF | `v6.1.1` (signed tag object `28569fea03f8059256af6cf37d2651b030382c06`, GitHub reports it verified) → commit `051e4c4eb20346e043cdd47bc388fde75ff8af63`, the commit the lab's precompiled libraries report. Files read through the GitHub contents API at that tag: `esp_spiffs.c`, `partition.c`, `bootloader_utility.c`, `nvs_api.cpp`, `nvs.h`, `nvs_pagemanager.cpp`, `nvs_page.cpp`, `nvs_page.hpp` |
| esp_littlefs | `v1.22.1` → `7b72caff1de089598a9b5b0b15a7226b790f3c96` (the lower bound of Arduino-ESP32 4.0.0's `idf_component.yml` range `^1.22.1`) |
| esptool | `v5.6.0` → `e970488de2c8f1906ca9b08de681b3f9dc58b2d5`, `esptool/cmds.py` |
| Launcher | upstream 3.1.0 `20f41f0d315fefc6903cc4016ef72d571f5f475b`; lab fork `957f73af0e35e60d0d3b587c5787d4a78b205a99` (draft #14) |
| esp32-lab | `d533db9f87df39cf012578d7142791ca0c1c495c`: `docs/update-partition-label-results.md` and `experiments/update-partition-label/patch/update-honour-partition-label.diff` (index line `b85c96613..4440f7bb7`) |
| Upstream refs | fetched read-only on 2026-12-15 ~20:05 CST; PR and issue state read through the GitHub API the same evening |
| Lab records | private session records of 2026-12-13/14 (admission contract, merged-image correction, managed table plan); public PR #92 (read at `744ac9e` while open; merged 2026-12-16 as `785e68f` with a wording amendment) and draft PR #96 (`8f6defb`) |

**Limitations.**
- Source reading, not execution. The lab builds Arduino-ESP32 4.0.0 against third-party prebuilt ESP-IDF libraries
  (see the supply-chain note); their sources and patches are not fully known, so the IDF-side citations describe
  upstream v6.1.1, which those libraries report, not the bytes in them [I].
- The esp_littlefs version actually compiled into those libraries was not identified [?].
- The keyboot bootloader and the device's installed bootloader were not re-read here; boot statements about them are [S].
- Line numbers drift between versions; every claim names the version it was read at.
- The merged-image and managed-table statements rest on private build records, summarised, not reproduced here.
