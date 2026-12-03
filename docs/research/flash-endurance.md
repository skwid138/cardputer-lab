# Full-system flash endurance for guest environments (#9)

The G1c slot study bounded wear in the transaction-record store only. This note asks the system question: which 4 KiB erase sectors of the 8 MiB flash are erased most often when environments switch, and which optimisations change that.

- **Status:** research. Nothing here is an approved architecture, a production layout or a hardware-validated figure.
- **Model:** [`research/guest-environments/models/endurance_model.py`](../../research/guest-environments/models/endurance_model.py), output [`results/endurance.txt`](../../research/guest-environments/results/endurance.txt), tests [`tests/test_endurance_model.py`](../../research/guest-environments/tests/test_endurance_model.py).
- **What a number here means:** how often the protocol *as modelled* erases a sector, divided into a datasheet endurance figure. It is not a lifetime prediction for this board's flash. **Nothing here is measured endurance:** no cycling test has been run, and "years" below is arithmetic on a modelled erase rate and a datasheet rating, not an expected service life.
- **Update (2026-12-02): premise B.** The 2026-12-01 study took its record-store pattern from `txn_model.py`, whose cleanup decides on true slot contents. The byte-level fault harness (PR #36) showed that this assumes **premise B** (a slot that reads blank holds no record), which fails once a torn record can read blank on one boot and valid on a later one. Under the implementable fixes (F1, and F1 + dedup) the **record store becomes the hottest region** whenever a switch stages a guest. The original measurements, assumptions and results below are unchanged, and the items that depend on premise B are marked. The newer comparison is in [Record-store candidates after premise B](#record-store-candidates-after-premise-b-2026-12-02). No production record-store configuration has been chosen.
- **Labels:** [V] verified in a cited primary source; [S] secondary, or a primary source for a different part; [I] inference; [A] assumption chosen for the study (workloads, rates); [model] a result of the model; [HW] needs physical validation; [?] unresolved.

## Summary

1. **The record store is not the hottest region once anything is staged** [model]. With 8 rotating G1c slots its hottest sector takes 0.75 erases per switch. Every switch that stages a different guest erases each differing sector of the shared app slot, the guest data partition and `nvs` once: **≥ 1.0 per switch**, plus the guest's own filesystem writes (1.02–1.08 in the modelled workloads).
   - *Qualified 2026-12-02:* true for G1c as published, which assumes premise B. With F1 at 8 + 1 rotating slots the record store's hottest sector takes **1.62** erases per switch, above guest data's 1.07; with F1 + dedup, 1.25 [model]. [Details](#record-store-candidates-after-premise-b-2026-12-02).
2. **Rotation is necessary, not optional** [model]. Without it (first blank slot), the record store's two hot sectors take 3.0 erases per switch, three times any staged sector. With it, the record store is never the limiting region. More than 8 slots buys no system endurance.
   - *Qualified 2026-12-02:* rotation is still necessary, but under F1 the record store *is* the limiting region in staging workloads. F1 costs about one erase per slot per writing session, so slot count changes the peak only slowly: 4 + 1 gives 2.25 (hotter than 8 + 1's 1.62), 16 slots 1.31 [model].
3. **The peak rate is set by how often a sector's content changes, not by the staging policy** [model]. Content-aware staging cuts total erases by up to 88% and erase time by up to 87%, but alternating guests whose sectors differ still erase those sectors once per switch. Only *not staging* (a resident, or a guest already in its slot) lowers the peak.
4. **At the family spec (100k cycles), the hottest staged sector lasts about 13 years at 20 staged switches a day, 51 years at 5, 2.6 years at 100** [model; workload A]. Under a tenfold derating [A] it is 1.3 years at 20 a day.
   - *Clarified 2026-12-02:* "lasts" means the modelled erase count reaches the datasheet's 100k rating. It is not a measured endurance or an expected service life. *Qualified:* under F1 at 8 + 1 the hottest sector is a record slot, which reaches 100k after about 8.4 years at 20 staged switches a day (0.8 at the derated 10k); with F1 + dedup about 11 years (1.1) [model; workload A].
5. **Two concentrators outside switching can be worse than switching** [I, mechanism V]:
   - **A crash-looping firmware wears out the core-dump partition in days.** Each panic erases its first sectors; at one panic every 3 s the first sector reaches 100k erases in 3.5 days.
   - **MeshCore's own message log** rewrites a ~18 KB file after every message. In a busy mesh that is on the order of 100 erases per block per day in the 448 KiB `mcdata` (about 2.3 years to 100k), 3.4 times the rate of the original 1.5 MiB partition.

## Spec classes

| Class | Figure | Evidence |
|---|---|---|
| Exact part | Cardputer ADV = Stamp-S3A with an **ESP32-S3FN8** (8 MB in-package flash) | [V] M5 docs ([hardware note](../hardware/cardputer-adv-cap-lora-1262.md)) |
| Exact die | Reads JEDEC `C8 4017` (GigaDevice, GD25Q64 class). The die and revision inside the package are not published | [?] |
| Chip family | **≥ 100,000 program/erase cycles, ≥ 20 years retention**; 4 KB sector erase 70 ms typ / 500 ms max; 64 KB block erase 0.3 / 3 s; page program 0.8 / 5 ms. "Sourced from the memory vendor datasheet … guaranteed through design and/or characterization but are not fully tested in production" | [V] ESP32-S3 Series Datasheet v2.2 (2026-03-05), §5.7, Table 5-11. The table does not name the in-package die |
| Vendor class | GD25Q64C: 100k cycles, 20 years; 4 KiB erase 50 / 300 ms; page 0.6 / 2.4 ms | [V] datasheet Rev 3.0; [S] for this die |
| ESP-IDF guidance | "maximum number of flash page erase cycles, which is typically around 100,000 for NOR flash devices"; "Projects with Flash write frequency around 500ms are fully capable to destroy average ESP32 flash in few days time" | [V] ESP-IDF v5.5.4 `docs/en/api-guides/file-system-considerations.rst:168,202` |
| Derated sensitivity | 10,000 cycles | [A] a tenfold margin for temperature, retention after cycling and the unknown die. Not a datasheet figure |
| Retention after heavy cycling | Not specified as a function of cycles in either datasheet | [?] |

The model's time estimates use the family table, whose maxima (500 ms per 4 KB, 3 s per 64 KB) are slower than the GD25Q64C figures used in earlier switch-time estimates.

## Inventory: every repeatedly rewritten region

| Region | Who writes it, when | Erases per event | Evidence |
|---|---|---|---|
| **Guest app slot** | Staging, on every switch to a different guest (P6) | One per sector whose content changes. Launcher 3.0.0's installer erases every sector an image covers; P's verified skip erases only differing units | [V] Launcher `src/idf/idf_update.cpp:130-160`; P (findings) |
| **Guest app slot, sector 0** | P3 disables the outgoing image in place (magic 0xE9 → 0x00, no erase); re-enabling needs an erase | **1 per transaction, always**, even for the same image | [V] `txn_model.py` trace: one `erase-s0` per switch (test) |
| **Guest data partition** | Staging (P6), plus the guest's own filesystem writes | 1 per differing sector per switch; Launcher's restore erases the **whole** partition | [V] Launcher `src/backup_manager.cpp:434` |
| **`nvs` (shared)** | Environment mode: staged per switch (design §8). Today: Launcher's settings save and BLE-bond swap on every app switch | Staging: 1 per differing page per switch. Today: see [NVS](#nvs-fill-concentrates-wear) | [V] Launcher `settings.cpp:1078-1123`, `ble_bonds.cpp:100-184` |
| **Record store (G1c)** | 3 records per transaction, each erased before it is programmed and cleaned up after | 6 erases per transaction: 0.75 per slot with 8 rotating slots; 3.0 on two slots without rotation. *Premise-B fixes (2026-12-02):* F1 at 8 + 1, 14 (1.62 per slot, 1.0 on the reserve); F1 + dedup, 11 (1.25) | [model] `txn_model.py` (test); F1 rows from the byte harness ([below](#record-store-candidates-after-premise-b-2026-12-02)) |
| **otadata** (2 sectors) | Launcher's `launcherBootAppByLabel()` on every switch, **even when the selection is unchanged**; P7 in resident layouts. **Not** on the boot-screen timeout | 1 erase of the inactive sector: 0.5 per switch per sector | [V] `partition_table_model.cpp:939-999`; `app_registry.cpp:297-302`; `main.cpp:449` |
| **Partition table** (0x8000, 1 sector, no redundancy) | Install, delete, Apply Changes, class changes | 1 (up to 3 on verify failure); 0 per switch within one class | [V] `partition_table_model.cpp:491-543` |
| **Partition moves** | Compaction after a delete | 1 per destination sector | [V] `partition_table_model.cpp:425-475` |
| **Core dump** (Launcher's table: 0x160000, 64 KiB) | Every panic of any build with core dump to flash: Launcher's libs, arduino-esp32 2.0.17, the 3.x lib-builder defaults | ceil(dump / 4 KiB) sectors from the partition start, **every panic** | [V] ESP-IDF v5.5.4 `espcoredump/src/core_dump_flash.c:228-243`; arduino-esp32 2.0.17 `tools/sdk/esp32s3/sdkconfig:1264`; esp32-arduino-lib-builder `release/v5.5` `configs/defconfig.common:124-125` |
| **`mcdata`** (resident MeshCore, SPIFFS) | `/msgs` rewritten (temp, remove, rename) 5 s after every message change; `/contacts3` rewritten 5 s after a known contact's advert, path update or signed message; prefs and channels on settings changes | Page writes; block erases come from SPIFFS garbage collection, levelled by erase age | [V] zbruceli `src/store.cpp:4,25-41,183-221` @ `a06ed3a`; MeshCore `MyMesh.cpp:112,392,414,554,2430` and `DataStore.cpp:291` @ `81dbae5`; SPIFFS `spiffs_gc.c:297-315` @ `0dbb3f71` |
| **LRA header stash** (design §2.2) | If written on every transaction | 1 per transaction on one fixed sector | [model] (test) |
| **Launcher per power-on boot** | `nvs_flash_init()`; `ensureM5StackUiFlowNVSDefaults()` writes only **missing** keys; the NVS boot toggle (`BOOT_LOGIC_ON_NVS`) is built only for the Tab5 | None on a healthy NVS | [V] `main.cpp:233-238`, `settings.cpp:77-87,383-423`, `boards/m5stack-tab5/platformio.ini:25` |
| **PHY calibration** | Stored in `nvs` only when loading fails or the data check fails | Rare | [V] ESP-IDF `esp_phy/src/phy_init.c:926-940` |

**NVS never rewrites an unchanged value.** `Storage::writeItem()` compares first and returns without writing ("cheaper to purposefully not write out new data, since it may invoke an erasure of flash") [V] ESP-IDF v5.5.4 `nvs_storage.cpp:470-505`. So Launcher's ~25-key settings save costs only the keys that changed.

## Modelled rates

Hottest sector per switch and years until it reaches 100k (family). Workloads, guest sizes and filesystem write rates are assumptions [A]; L is Bit Pirate-sized (3.9 MiB app, full 0x70000 data), M is 2 MiB, S is 1 MiB. Full tables, including every region and policy: [`endurance.txt`](../../research/guest-environments/results/endurance.txt).

| Workload | Hottest region (erases/switch) | Years @ 1 / 5 / 20 / 100 switches a day | 10k @ 20 a day |
|---|---|---|---|
| MeshCore resident ↔ the guest already staged | otadata (0.50) | 548 / 110 / 27 / 5.5 | 2.7 |
| Same, but each side keeps its own `nvs` | `nvs` (1.00); records 0.75 | 274 / 55 / 14 / 2.7 | 1.4 |
| Two guests through the shared slot (L ↔ M) | guest data (1.07); app slot and `nvs` 1.00 | 257 / 51 / 13 / 2.6 | 1.3 |
| Three guests, round robin | guest data (1.02–1.05) | ~265 / 53 / 13 / 2.6 | 1.3 |
| Guest, resident, other guest, resident … | guest data (0.53) | 513 / 103 / 26 / 5.1 | 2.6 |
| One image, two data profiles | guest data (1.08); app slot sector 0 only | 253 / 51 / 13 / 2.5 | 1.3 |
| No resident: MeshCore ↔ L both staged | guest data (1.07) | 255 / 51 / 13 / 2.5 | 1.3 |

**Write amplification of the staging primitives** [model]: total erases per switch relative to content-aware staging:

| Workload | Launcher 3.0.0 primitives | P's 64 KiB verified skip | Per-4 KiB content-aware | Erase time typ (family) |
|---|---|---|---|---|
| L ↔ M | 1.40× | 1.00× | 1.00× (634 erases) | 17.3 s → 12.4 s |
| MeshCore ↔ L, no resident | 1.65× | 1.01× | 1.00× (492 erases) | 16.2 s → ~10 s |
| One image, two profiles | 8.6× | 1.01× | 1.00× (132 erases) | 22.0 s → 2.9 s |

- **Why the stale tail matters:** after MeshCore (366 sectors) replaces L (999 sectors), L's sectors beyond MeshCore's extent are untouched. Switching back finds them already equal, so only 366 sectors ever wear, against 999 with erase-the-extent staging [model].
- **Reads are cheap:** a compare pass reads about 4.8 MiB per transaction, about 0.25 s at an assumed 20 MB/s, against seconds of erasing.

## Optimisations, ranked by benefit against correctness risk

| # | Optimisation | Wear benefit | Correctness risk |
|---|---|---|---|
| 1 | **Don't stage the frequent environment.** Keep it resident, or leave the last guest in its slot and switch to the resident by otadata alone | Peak 1.0 → 0.5 (otadata only) | Depends on `nvs` ownership: if the resident must have its own `nvs`, every resident switch stages `nvs` (1.0) and writes records (0.75) — see decision 1 |
| 2 | **Record-slot rotation** (already modelled safe) | Record store 3.0 → 0.75; keeps it below every staged region. *Under F1 (2026-12-02):* first blank 3.5 → rotating 1.62, now **above** every staged region | Low: exhaustively safe in the model |
| 3 | **Verified skip at 64 KiB units, as P already does** | 1.4–8.6× fewer erases and up to 87% less erase time; peak unchanged | Low if skip decisions use trustworthy inputs (below); otherwise a torn sector can be skipped. *2026-12-02:* PR #36 finding 3 shows a skip over marginal data cells is unsound; if the skip is dropped (`skip='never'`), the `naive` rows approximate the cost: about 40% more total erases and erase time, same peak [model, approximation] |
| 4 | **Allow a stale app tail** | 999 → 366 worn sectors in MeshCore ↔ L | Low: the bootloader reads only the image's segments and checks its appended SHA-256. The tail holds another firmware's code; flash is not a confidentiality boundary anyway |
| 5 | **Guest data on SD** (for guests that support it) | Removes guest-data staging (−112 erases per switch for L); peak unchanged (app slot, `nvs`) | Guest-specific; moves durability onto the [SD assumption](guest-environments.md#sd-durability-item-3-an-explicit-unvalidated-assumption) |
| 6 | **No fixed per-switch sectors:** write the LRA header stash only when its content changes; skip otadata when it already selects the target | Removes a second sector at 1.0 per switch; halves otadata wear for repeated selections | Low; a skipped otadata write leaves the state unchanged [I] |
| 7 | Per-4 KiB skipping instead of 64 KiB units | ≤ 1% fewer erases in every modelled workload | Same as 3. **Not worth the complexity** |
| 8 | Rotating staging slots / slot caches | 1/k per switch with k slots | **Does not fit** a 3.9 MiB guest beside MeshCore on 8 MiB; fits only S-sized guests |
| 9 | Delta or compressed staging | **None** beyond 3: erase granularity is 4 KiB. Cuts SD traffic (0.43 → 0.03 MiB per switch when only changed sectors are written) | SD format complexity |

### What a skip may trust

A skip leaves a sector unwritten because it "already holds the target". That is only as good as the comparison.

- **Safe inputs** [I]:
  - **Manifest to manifest.** For `data` and `nvs`, the outgoing capture g′ covers the whole partition and was verified when captured, and the outgoing image was disabled before capture, so g′ equals flash. A sector whose hash in g′ equals its hash in the target generation needs no write, and this transaction never touches it, so it cannot be torn by it.
  - **A plan-time read**, taken before the transaction's first destructive write and fixed for the transaction.
  - **Then a full read-back** of every staged region before ACTIVE, as P already requires for the image.
- **Unsafe:** re-deriving skips from a flash read *after an interrupted session*. A sector torn by this transaction's own interrupted erase or program can read as the target now and differently later. The transaction model does not model marginal cells in data units, so this case is outside its guarantees. For app images the boot-time SHA-256 check turns a later flip into a refused boot (availability, not silent corruption); for `data` and `nvs` nothing catches it. The byte-level harness (PR #36, finding 3) reproduces this: a skip commits over a unit whose cells read complete on one boot and otherwise on another.
- **Interaction with G1c:** none for safety. Skips happen inside STAGING, before the ACTIVE record; the three records per transaction are unchanged. Fewer flash operations per session make convergence under repeated power cuts easier.

## Concentrators outside switching

### Core-dump crash loop

- **Mechanism [V]:** with core dump to flash, ESP-IDF erases the first `ceil(dump / 4 KiB)` sectors of the core-dump partition on every panic, with no check for an existing dump (`core_dump_flash.c:228-243`). arduino-esp32 2.0.17 (zbruceli MeshCore pins PlatformIO `espressif32@6.11.0`, which ships that core [I]) and the arduino lib-builder `release/v5.5` defaults (Bit Pirate's 3.3.x core [I]) enable it. So do Launcher's own libs (the 2026-11-30 design study, a local note: `CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=y` in both shipped lib tarballs).
- **Why it loops:** a panic is not a power-on reset, so the keyboot boots the otadata app again, directly ([boot facts](guest-environments.md#boot-facts-the-analysis-stands-on-v)). On USB power the loop has no end.
- **Rate** [I; period A]: the first core-dump sector reaches 100k erases after 1.2 days at one panic per second, 3.5 days at 3 s, 12 days at 10 s.
- **Today's layout has the partition** (Launcher's `custom_8Mb.csv`: `coredump` 0x160000). Folding core dump into `test` ([Finding 6](guest-environments.md#finding-6-launcher-space-without-losing-observability-v-size-real-builds-function-hw)) leaves no core-dump partition. ESP-IDF then finds none at init and has no space to write at panic, so nothing is erased [V `core_dump_flash.c:123-127,217-220`]. That removes the hazard for every firmware, at the cost of flash core dumps.

### MeshCore `mcdata` (resident)

- Every message change rewrites the whole `/msgs` log (up to 96 × 188 B = 18 KB, 74 SPIFFS pages) after a 5 s debounce; a known contact's advert rewrites `/contacts3` (up to 15 KB, 62 pages) [V code; I sizes].
- SPIFFS levels wear by erase age across all blocks (`SPIFFS_GC_HEUR_W_ERASE_AGE` 50 against 5 for deleted pages) [V], so the rate is roughly even per block [I].

| Saves per day (messages, contacts) [A] | 0x70000 (448 KiB, today) | 0x180000 (1.5 MiB, original) |
|---|---|---|
| quiet (20, 20) | 2.3 erases/block/day, 117 years | 400 years |
| active (200, 200) | 23.5, 12 years | 40 years |
| busy (1,000, 1,000) | 117, 2.3 years | 8 years |

Garbage-collection amplification is approximated as 1/(1 − 0.31) at MeshCore's worst-case 31% use [I]; erase-age weighting also moves static blocks, so the true factor is higher. The message rate on the owner's mesh is unknown [HW, read-only: count messages per day].

### NVS fill concentrates wear

- ESP-IDF's NVS garbage collector always reclaims the page with the most unused entries and reuses free pages in order [V `nvs_pagemanager.cpp:139-203`]. Pages full of static data are never chosen, so there is **no static wear levelling**: as NVS fills, churn concentrates on the remaining pages [model].
- **Today's Launcher, per app switch** (no environment manager; 5-page shared `nvs`; 3 BLE bonds of 96 B each [A]):

  | Static fill | Hottest page, erases per switch | Years @ 20 a day |
  |---|---|---|
  | 30% | 0.074 | 185 |
  | 60% | 0.142 | 96 |
  | 80% | 0.214 | 64 |
  | 90% | 0.875 | 16 |
  | 95% | NVS full | — |

- Launcher issue [#432](https://github.com/bmorcelli/Launcher/issues/432) reports a shared NVS that filled up on an ADV [S, read 2026-11-30 for the local flash-layout note]. Environment mode moves Launcher's state into a private `lnvs` and stages `nvs` per environment, which replaces this with 1.0 per switch on staged pages.

## Record-store candidates after premise B (2026-12-02)

**Why.** `endurance_model.py` takes its record-store pattern from `txn_model.py`, whose cleanup erases only slots that truly hold a record. Code on the device can only read a slot, and a torn record copy can read blank on one boot and valid on a later one: premise B (PR #36 finding 1; the guest-environment findings once PR #33 is merged). The sound cleanup rules found so far erase more record sectors per switch. This section reruns the same workloads with their patterns.

It adds no model. `endurance_model.py` is unchanged; [`endurance_candidates.py`](../../research/guest-environments/models/endurance_candidates.py) passes its `records=` argument the per-switch slot-erase patterns in [`results/record-patterns.json`](../../research/guest-environments/results/record-patterns.json), which were measured on the byte harness. Output: [`results/endurance-candidates.txt`](../../research/guest-environments/results/endurance-candidates.txt). Tests: [`tests/test_endurance_candidates.py`](../../research/guest-environments/tests/test_endurance_candidates.py).

**Record store alone** [model; uninterrupted switches]:

| Candidate | Record erases per switch | Hottest ordinary slot | Reserve slot | Switches until the hottest slot's count reaches 100k |
|---|---|---|---|---|
| G1c, 8 rotating, as published (premise B; the 2026-12-01 study) | 6 | 0.75 | — | 133k |
| G1c 8 + 1 + F1 | 14 | 1.625 | 1.00 | 62k |
| G1c 8 + 1 + F1 + dedup | 11 | 1.25 | 1.00 | 80k |
| G1c 4 + 1 + F1 | 10 | 2.25 | 1.00 | 44k |
| G1c 4 + 1 + F1 + dedup | 7 | 1.50 | 1.00 | 67k |

**Whole system** [model; workloads A]. The hottest region and its erases per switch, then the years until that sector's modelled erase count reaches the family rating (100k) at 20 switches a day, and in brackets the derated 10k [A]. These are not service-life predictions.

| Workload | As published (premise B) | F1, 8 + 1 | F1 + dedup, 8 + 1 | F1, 4 + 1 |
|---|---|---|---|---|
| Two guests, L ↔ M (verified skip) | guest data 1.07; 13 (1.3) | **records 1.62**; 8.4 (0.8) | **records 1.25**; 11 (1.1) | **records 2.25**; 6.1 (0.6) |
| Mixed: L, resident, M, resident | guest data 0.53; 26 (2.6) | **records 0.82**; 17 (1.7) | **records 0.63**; 22 (2.2) | **records 1.12**; 12 (1.2) |
| Resident ↔ staged guest, each with its own `nvs` | `nvs` 1.00; 14 (1.4) | **records 1.62**; 8.4 (0.8) | **records 1.25**; 11 (1.1) | **records 2.25**; 6.1 (0.6) |
| No resident: MeshCore ↔ L | guest data 1.07; 13 (1.3) | **records 1.62**; 8.4 (0.8) | **records 1.25**; 11 (1.1) | **records 2.25**; 6.1 (0.6) |

- **What changes:** in every workload that writes records, the record store becomes the hottest region under F1 and under F1 + dedup, at 8 + 1 and at 4 + 1. No other region's rate changes. F1 adds 8 erases per switch to the total (L ↔ M: 636.7 → 644.7, about 1%) and about 0.6 s of typical erase time.
- **What does not change:** the 2026-12-01 measurements and assumptions. With `txn_model.py`'s pattern on the same layout, the script reproduces the original rows exactly, and the byte harness's published (premise-B) pattern gives the same per-region rates (both tested).
- **The reserve wears under F1.** F1 scrubs it in every writing session (1.0 per switch), so the owner-confirmed reserve is not fresh when it is needed. Whether F1 may leave the reserve alone is untested [?].
- **Without the verified skip** (PR #36 finding 3, `skip='never'`), approximated by the `naive` rows: about 40% more total erases and erase time (L ↔ M with F1: 644.7 → 893.5 erases, 13.0 → 17.8 s typical); the peak is unchanged [model; an approximation, not the harness's exact rule].
- **Not covered:**
  - the other premise-B candidates (firming without a seq bump, tomb, epoch ordering), whose record wear at 8 + 1 is 0.375–0.75 per switch in the byte harness;
  - recovery sessions after faults;
  - whether any candidate is safe, which is PR #36's subject.

  Nothing here is hardware-validated. The dedup rule is one guarded change that has not been independently reviewed.

**Provenance.**
- **Patterns:** PR #36's byte harness at commit `2d4d846` (`harness/system.py` SHA-256 `3b3470f16a341dce52894da9669803fcf13c00e25e539e1d075f2cc63322aec0`), measured 2026-12-02 with CPython 3.15.2 by `record_costs.measure()`: 48 uninterrupted switches from the initial state. One period is stored: 8 switches at 8 + 1, 4 at 4 + 1. F1 + dedup adds the guarded `f1_dedup` change.
- **Generator:** PR #36 tracks the generator and the patch under `research/guest-environments/supplemental/f1-dedup/`. Until PR #36 is merged they are not on `main`; this PR carries only the data. Regenerating the patterns therefore depends on PR #36. Running this study does not.
- **First run:** the same whole-system numbers came first from the 2026-12-02 architecture study (a local note), which drove an unmodified copy of this model. This script reproduces them.
- **Layout:** the model's layouts, with a ninth record sector taken from `lnvs` [I].

## Negative results

- **More record slots do not improve system endurance** once staged regions are at ≥ 1.0 per switch. *Under premise B only (2026-12-02):* with F1 the record store sets the peak, and more slots lower it slowly (4 + 1: 2.25; 8 + 1: 1.62; 16: 1.31).
- **Per-4 KiB skipping gains ≤ 1% over P's 64 KiB units** in every modelled workload.
- **Content-aware staging does not lower the peak** for alternating guests whose sectors differ.
- **Delta or compressed staging has no flash-wear effect** beyond skipping.
- **Hybrid layouts and slot caches do not fit** a 3.9 MiB guest beside resident MeshCore on 8 MiB.
- **Correction to an earlier local note** (isolation architectures A.5: "a restore resets each filesystem's allocator state"): LittleFS derives its allocator start from the CRCs of the metadata it mounts (`lfs.c:1219,4637` @ v2.11.2) [V], so restoring the latest capture behaves like a reboot. Only restoring an older generation or a fixed template replays the same start [I].

## Decisions for the owner

1. **`nvs` ownership in resident layouts.** Either the resident shares the staged guest's `nvs` (resident switches stay otadata-only, but the resident runs on another environment's `nvs`: INVR in the [models README](../../research/guest-environments/README.md)), or it keeps its own (`nvs` becomes the hottest region at 1.0 per resident switch and records 0.75).
2. **Core-dump partition.** Adopt S1 (no core-dump partition in environment classes), and/or a keyboot crash-loop breaker (count consecutive non-power-on resets in RTC memory, then boot Launcher). Today's Option A layout keeps the hazard.
3. **Confirm rotation** (`pick='next'`) as part of the 8-slot G1c baseline: for system endurance it is necessary. *2026-12-02:* the larger record-store decision is now the premise-B mitigation, which sets the record store's wear (F1 1.62, F1 + dedup 1.25 at 8 + 1; other candidates in the [guest-environment findings](guest-environments.md), once PR #33 is merged).
4. **A switching envelope**, e.g. "≤ 20 staged switches a day" (about 13 years at the family spec; 1.3 years at a tenfold derating).
5. **Whether to raise MeshCore message-log wear upstream** (append-only log, or a longer debounce). Upstream activity needs approval.

## Open items

1. The exact flash die and its real erase times [?][HW: time one known erase].
2. This device's NVS fill: count used and erased entries in an existing private dump with `nvs_tool.py` (counts only; no values) [HW, read-only, offline].
3. Real guest and MeshCore write rates [HW].
4. Physical endurance and retention after cycling: not tested, and out of scope for this lab without a sacrificial device.

## Provenance and reproduction

| Item | Value |
|---|---|
| Date | 2026-12-01 (issue #9) |
| Python | CPython 3.15.2 and 3.12 (byte-identical output). Standard library only |
| Determinism | No randomness: round-robin workloads, a fixed 2-cycle warm-up and a 120-switch measurement window |
| Upstream read | M5Launcher `3.0.0` `4b06de691df15b0fe6a9f09f56d1d107bbf32b12`; ESP-IDF `v5.5.4` `735507283d5b2f9fb363a1901172dbd9e847945d`; SPIFFS `0dbb3f71c5f6fae3747a9d935372773762baf852` (ESP-IDF's submodule); littlefs `v2.11.2` `adad0fbbcf5382c20978d07f94f9c13be9041c1b`; MeshCore `companion-v1.18.0` `81dbae592ffad40b4212bc0b37e82b38da08f4bc`; zbruceli/meshcore_cardputer `v0.5.0` `a06ed3ac10977ea53f1c337c759d14ec924903c6`; Bit Pirate `v1.8` `8a91778e25b699c59f34542d8ea8d405fa7e4020`; arduino-esp32 `2.0.17` `tools/sdk/esp32s3/sdkconfig` (SHA-256 `a70d5c071e68c07e82fe5e71c3225b0854e1021ecd8a902da20523aa3123b476`); esp32-arduino-lib-builder `release/v5.5` `5a3e8902334ef9d028194901ba863d704fdeafb4` `configs/defconfig.common` (SHA-256 `5925972e1774ca748e7e0f10949e25cd38ff17d4fcee6291ecbe832ce0376d8e`) |
| Datasheet | ESP32-S3 Series Datasheet v2.2, <https://documentation.espressif.com/esp32-s3_datasheet_en.pdf> (read 2026-12-01; SHA-256 `2d5a7cb7fd559d8d972bd88db32669c0196d23f22d7afaafb0f63d099b589a3f`); text extracted with a stdlib FlateDecode/ToUnicode parser |
| Files as committed | `endurance_model.py` `9d2ec346624f270d1120fdb10159bc3f7ea41e9f5ef2087be886ad573bd74e64`; `test_endurance_model.py` `255ab32fc274f755a80881b6db6d012bc5f617a87725dd8b85db8feeffbfb2da`; `endurance.txt` `f990804330ce61a9da5fc02b15d9c823b1a73357dab849db11f5b77261af3772` (SHA-256) |
| Mutation check | 12 of 12 targeted mutants killed (below) |
| Added 2026-12-02 (premise-B candidates) | `endurance_candidates.py` `fc3ce7d902580de2875c525df2501ec13cb9d99b02366a9fcb9db71efa69aa8a`; `test_endurance_candidates.py` `52aeebe2252dcd9c31a0c399200ec30a157e76baea572b7e0b0c308c11005127`; `endurance-candidates.txt` `83f4c966a73e600b195cfe7f4837d7fff528494c4050de24973061954d53734b`; input `record-patterns.json` `70770c64f0bfe0a94c9cf6b8ddc98012853cb03322266bb4fe84749983d64fe2` (SHA-256). The original three files are unchanged. CPython 3.15.2 and 3.12.15 give byte-identical output; about 1 s |

```sh
cd research/guest-environments/models
python3 -I endurance_model.py > ../results/endurance.txt      # about 1 s
cd ../../..
python3 -I -m unittest discover -s research/guest-environments/tests -p 'test_endurance_model.py' -v
```

The test suite includes a check that `results/endurance.txt` equals the model's current output.

The premise-B candidate study, from the repository root:

```sh
cd research/guest-environments/models
python3 -I endurance_candidates.py > ../results/endurance-candidates.txt
cd ../../..
python3 -I -m unittest discover -s research/guest-environments/tests -p 'test_endurance_candidates.py' -v
```

Its tests check each stored pattern against its recorded summary, the F1 costs and reserve wear, that 4 + 1 is hotter than 8 + 1 under F1, that malformed patterns are rejected, the ninth-sector layout, that the published pattern reproduces the original rows, that F1 makes the record store the hottest region in every record-writing workload and changes no other region, and that the tracked output matches. **Targeted mutation checks** of the new script (scratch copy, results-equality test excluded): 6 of 6 killed — record region not extended; reserve column dropped; the default pattern switched to first-blank; per-slot rate with a fixed divisor; the row-width check removed; `lnvs` not shrunk (overlapping regions).

**Targeted mutation checks** (scratch copies, behavioural tests only; the results-equality test excluded so each verdict rests on a behavioural test): 12 of 12 killed — no sector-0 disable; sector staging not blank-aware; no verified skip; app tail scrubbed; records applied three times per transaction; resident switches staged; NVS same-value skip removed; NVS garbage collection choosing the fullest page; NVS collecting with two free pages left; otadata not alternated; SPIFFS ignoring partition size; erase-the-extent also erasing the tail.

**Limitations:** counts only. No physical wear, retention, erase-time drift, read disturb or SD-card wear. Filesystem behaviour is approximated (round-robin block writes for LittleFS; analytic SPIFFS). The NVS model follows ESP-IDF's page manager but not blob chunking across pages. Layouts are illustrative. Workloads and rates are assumptions; the rates scale linearly, so any other switch rate can be read off the per-switch figures.
