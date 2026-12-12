# Firmware catalog research: release-image inspection (#6, #9)

The reproducible evidence behind the binary facts in the [firmware compatibility catalog](../../docs/ecosystem/firmware-compatibility.md): app sizes, embedded partition tables, IDF versions, and what M5Launcher 3.0.0 would create for each image beside the resident layout.

- **Status:** research artefact. Not a `cardlab` command and not the #6 manifest; #6 can port the parts it needs.
- **Data only.** The script reads image bytes. It never executes, flashes or modifies an image, and needs no device.
- **What a result means:** what Launcher 3.0.0's code *would* do with the image, by emulation of its sizing and placement rules. It is not a hardware observation. One case has been checked against the device: Bit Pirate v1.8 as the first guest. The inspector's plan, `spiffs` 0x70000 at 0x730000, matches the table read in rehearsal attempt 2 (2026-12-02, #5), and `tests/test_inspect_images.py` keeps it as a regression check.

| Path | What |
|---|---|
| `inspect_images.py` | Inspector (stdlib only). Its docstring lists the Launcher rules it mirrors, with file references |
| `tests/test_inspect_images.py` | Regression checks on synthetic images (stdlib `unittest`, well under a second), run in CI |
| `results/images.json` | The inspector's output for every image in the table below |
| `results/candidates-2026-12-10.json` | The inspector's output for the [candidate leads](#candidate-leads-inspected-only-2026-12-10): inspected only, not catalogued |
| `results/candidates-2026-12-11.json` | The same for the lead added on 2026-12-11 ([GhostBLE](#candidate-lead-added-2026-12-11-inspected-only)): inspected only, not catalogued |

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-01. Meshtastic 2.7.26 added and the candidate leads inspected on 2026-12-10; one more lead inspected on 2026-12-11 |
| Launcher rules from | bmorcelli/Launcher `3.0.0` `4b06de691df15b0fe6a9f09f56d1d107bbf32b12`: `src/sd_functions.cpp` (`updateFromSD`, `measureSdEspImage`, `effectiveSdAppSize`), `src/partition_install_layout.cpp`, `src/partition_table_model.cpp` |
| Resident layout modelled | Launcher 3.0.0's own entries, `meshco` (ota_0, 0x170000 at 0x170000) and `mcdata` (SPIFFS, 0x70000 at 0x2E0000), as in the [migration guide](../../docs/guides/m5launcher-migration.md). "Later guest" adds the `spiffs` (0x70000 at 0x350000) that survives a deleted guest |
| Python | CPython 3.12.15 (`uv run --no-project --python 3.12`). Standard library only |
| Determinism | No randomness. The output depends only on the image bytes |
| Replay (2026-12-10) | The inspector at this revision, run over the 33 cached images of 2026-12-01 in their recorded order with CPython 3.15.2, reproduced `results/images.json` byte for byte. Meshtastic's entry was then appended by the same run with its image last |

## Images

Downloaded 2026-12-01 (Launcher, zbruceli and Bit Pirate on 2026-11-30, from the migration's pinned set; Meshtastic on 2026-12-10). "Matches" means the local SHA-256 equals the digest the upstream release publishes for the asset. Meshtastic 2.7.26's ADV image sits inside a 170 MB release zip: the zip matches GitHub's published digest (`339650ced8b8c859751f04be69c6af845fea96baca1327518f199afd2595a9d4`, 170,272,165 bytes), and the image is the zip member below. It was parsed on 2026-11-30 and run through the inspector on 2026-12-10.

| Image | Firmware (commit) | Source | SHA-256 | Upstream digest |
|---|---|---|---|---|
| `Launcher-m5stack-cardputer.bin` | M5Launcher 3.0.0 (`4b06de6`) | GitHub release bmorcelli/Launcher `3.0.0` | `de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee` | matches |
| `meshcore-cardputer-v0.5.0.bin` | zbruceli MeshCore v0.5.0 (`a06ed3a`) | GitHub release zbruceli/meshcore_cardputer `v0.5.0` | `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676` | matches |
| `bit_pirate_18_cardputer-adv.bin` | ESP32 Bit Pirate v1.8 (`8a91778`) | GitHub release geo-tp/ESP32-Bit-Pirate `v1.8` | `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` | matches |
| `Bruce-m5stack-cardputer.bin` | Bruce 1.17 (`2b6ba4d`) | GitHub release BruceDevices/firmware `1.17` | `b5609a1f96b07a6de6c3402b4b932467d1147277b6bb1d587ae1780e3f3146c6` | matches |
| `Bruce-m5stack-cardputer.bin` | Bruce 1.16.1 (`ba519c9`) | GitHub release BruceDevices/firmware `1.16.1` | `e0a06966e601fecdb78470168b423690392f5ca14502a703588d4d14d0722033` | matches |
| `esp32_marauder_v1_21_0_20261120_m5cardputer_adv.bin` | ESP32 Marauder v1.21.0 (`d9197cf`) | GitHub release justcallmekoko/ESP32Marauder `v1.21.0` | `018968c04f1b23174b8ad0f42fbb50a675a762794a40275243ef8a33c452b78d` | matches |
| `CARDPUTER_ADV.bin` | MicroHydra v2.6-preview (`efc6202`) | GitHub pre-release echo-lalia/MicroHydra `v2.6-preview` | `2ef98f063470004d8e9a1241e2b4957f4358b266337f8921b21d31a4cda13732` | matches |
| `ESP32_GENERIC_S3-20260824-v1.29.0.bin` | MicroPython v1.29.0 (`0fd6c57`) | micropython.org download, ESP32_GENERIC_S3 | `1dd9dcd27ba2d6a1cb7f7b49a063f46d3d807d68b0151161233920228285e300` | none published |
| `Picoware-Cardputer.bin` | Picoware v2.6.0 (`8915fbe`) | repository file jblanked/Picoware `builds/MicroPython/` at the tag | `8f12dcbb238851a2945432afeadc4932d2d115f9de56cd94ddecab21a9a3edc1` | blob hash matches the tree |
| `uiflow-a61a294-esp32s3-8mb-cardputeradv-v2.5.5-20261118.bin` | UIFlow2 2.5.5 (`a61a294`) | GitHub release m5stack/uiflow-micropython `2.5.5` | `4144d3a24022261f0210fc60b561493a8277fc2688790a7c219176927973147b` | matches |
| `breezybox_cardputer.bin` | BreezyBox v1.4.1 (`0a168b2`) | GitHub release chrisdiana/breezybox-cardputer `v1.4.1` | `a6f2338fe41f9477abd3dec73780ccf0197e7909e5b835316799f84f18b58248` | matches |
| `M5Nemo-v3.2.2-M5Cardputer.bin` | NEMO v3.2.2 (`0b8c5c7`) | GitHub release n0xa/m5stick-nemo `v3.2.2` | `90e65f8c83081bd08b64c7343b5b0e6d603f0f04feda17b2985f3278b1a1faac` | matches |
| `Evil-Cardputer-v1-5-9.bin` | Evil-Cardputer v1.5.9 (`0644df4`) | repository file 7h30th3r0n3/Evil-M5Project `binaries/` (no releases) | `bf6b2718f48bb7f39b95f52f2fe6dd08a1f60b1f3156aeb6057fdb7d82387c5e` | blob hash matches the tree |
| `M5Apps_2.7_full.bin` | M5Apps 2.7 (`e35868a`) | GitHub release d4rkmen/M5Apps `2.7` | `04a87f9352ad402ede9a7f683ccd657dc6b2ff7339aa9b0895fe69f01c47348f` | matches |
| `PocketWUI.bin` | PocketWUI v2.2.0 (`5e4f491`) | GitHub release AFetisa/pocket-wui `v2.2.0` | `d182bea6f030cf2aba23496e724553a6dfbc1ebea3f2dc9f2d7a9092f511e852` | matches |
| `PocketWUI-full-flash.bin` | PocketWUI v2.2.0 (`5e4f491`) | same | `67b0973098095ec0acf25e0b6daec368bda44af1adc6aab1c497f589b0290302` | matches |
| `nvs-manager-1.0.0-cardputer-launcher.bin` | NVS Manager v1.0.0 (`9cd7411`) | GitHub release FoxKyong/nvs-manager `v1.0.0` | `720fd5c1658cb24c7f59b08305847ef3e1830f720bfeb3bdcf5935eee1f88509` | matches |
| `nvs-manager-1.0.0-cardputer-full-ERASES-NVS.bin` | NVS Manager v1.0.0 (`9cd7411`) | same | `8b46c7317293a8dec2e992e2e7a47d42bc1962ea50e93b667e433c1c6cfed69e` | matches |
| `meshtastic-adv-v1.1.2.factory.bin` | Meshtastic-ADV v1.1.2 (`ec63cc3`) | GitHub release anton-vinogradov/meshtastic-adv `v1.1.2` | `b8a472815f21ae2636a3712e92bd8c1bd2aeb4569b4b3e3c5077f3657ac49c1a` | matches |
| `meshtastic-adv-cardputer-adv-merged.bin` | Meshtastic-ADV v1.1.2 (`ec63cc3`) | same | `533ad6667c5171211bb2d8357ae5ced37e78f1b994ab6ccadcbc658ffe1821a1` | matches |
| `cardputer_adv_companion_ble-v1.0.0.bin` | arthubhub MeshCore v1.0.0 (`75b5ee3`) | GitHub release arthubhub/meshcore-cardputer `cardputer-v1.0.0` | `c6c54178c3647399ea198bc95eedc0a2cb05b48ccaba26c4473aaa13d26f3d2f` | matches |
| `cardputer_adv_dual-v1.0.0.bin` | arthubhub MeshCore v1.0.0 (`75b5ee3`) | same | `b349e1264076a418eae7e0ef1f9046f8b5a235c0fdd1c476916f46e266bf421d` | matches |
| `cardputer_adv_standalone-v1.0.0.bin` | arthubhub MeshCore v1.0.0 (`75b5ee3`) | same | `28e8894d276e134d3ab33811b58358e87c1302e5858ee2d3d0b842a9f0dea454` | matches |
| `cardputer_adv_standalone_map-v1.0.0.bin` | arthubhub MeshCore v1.0.0 (`75b5ee3`) | same | `914f97aaf37f80bb2bb9bf9144c72c1266409e8d02adbb961a641ee9fb507f8e` | matches |
| `cardputer_adv_companion_radio_ble-v1.17.1-2026.10.1.bin` | MultiMote MeshCore 2026.10.1 (`4c40f44`) | GitHub release MultiMote/meshcore-cardputer-adv `2026.10.1` | `99318001d2d94ff123ab2a300e411a8371505297d72d90dff6dba298d1a24aa1` | matches |
| `cardputer_adv_companion_radio_ble-v1.17.1-2026.10.1-merged.bin` | MultiMote MeshCore 2026.10.1 (`4c40f44`) | same | `fead1e1c46b6097c3ce89c2181e4b463e57d96d263f12110812924433d915e36` | matches |
| `firmware_CapLoRa1262.bin` | Stachugit MeshCore v1.10 (`9b21688`) | GitHub release Stachugit/MeshCore-Cardputer-ADV `Meshcore-Cardputerv1.10` | `54e9dbf1e901f088ce56755b317a66d8609d41a8c2e635ca3f0c5e22407162b9` | matches |
| `cardputer-standalone-launcher.bin` | Ratspeak handheld 2.3.5 (`aea4e9d`) | GitHub release ratspeak/ratspeak-handheld `v2.3.5` | `5ed50f0fcaa4cb372855060f06c7fb01a4887c70d70759cb09d4206319e5eec3` | matches |
| `cardputer-standalone.bin` | Ratspeak handheld 2.3.5 (`aea4e9d`) | same | `c014e32ea6ab538b496098a3dfd5bf3b30ef11b0f1d15b949cedbb8bb216d492` | matches |
| `cardputer-rnode.bin` | Ratspeak handheld 2.3.5 (`aea4e9d`) | same | `0b919534db6587529dae22cab366ed044b99c5ae79931f987e87df66ba0beaf7` | matches |
| `cardputer-full.bin` | Ratspeak handheld 2.3.5 (`aea4e9d`) | same | `fdaccebd1ac94db2dd53bd767206215708560564f8c99ce35f21bf2bfb4cfc64` | matches |
| `roro9stack-v0.36.0-factory.bin` | roro9stack v0.36.0 (`a08ac17`) | Forgejo release twisla/roro9stack `v0.36.0` (self-hosted) | `3a7b12fe30087e80e15db3c70759529e28f34e78ec8a20b0d1c9076fe346d666` | matches its SHA256SUMS |
| `K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin` | M5Stack Cardputer-Adv UserDemo ADV-V0.3 (`452db44`) | GitHub release m5stack/M5Cardputer-UserDemo `ADV-V0.3` | `7bb1532427c875445b16186b6139afa371f67ddbdc83ae5bfe4a9089c7883b74` | matches |
| `firmware-m5stack-cardputer-adv-2.7.26.54e0d8d.factory.bin` | Meshtastic 2.7.26 (`54e0d8d`) | member of `firmware-esp32s3-2.7.26.54e0d8d.zip`, GitHub release meshtastic/firmware `v2.7.26.54e0d8d` | `fcac1774fa88b5bf44662bcefa74e33879a68c3e8b057b9bd441bec98f590959` | the zip matches |

## Reproduce

Download each image into its own new, empty directory, check its digest, then run the inspector. Paths are examples; the repository's `.cache/` is git-ignored and disposable.

```sh
mkdir -p .cache/research/firmware-catalog/bin/bit-pirate-v1.8
gh release download v1.8 --repo geo-tp/ESP32-Bit-Pirate --pattern 'bit_pirate_18_cardputer-adv.bin' --dir .cache/research/firmware-catalog/bin/bit-pirate-v1.8
shasum -a 256 .cache/research/firmware-catalog/bin/bit-pirate-v1.8/bit_pirate_18_cardputer-adv.bin
python3 -I research/firmware-catalog/inspect_images.py .cache/research/firmware-catalog/bin/*/*.bin > .cache/research/firmware-catalog/images.json
python3 -I -m unittest discover -s research/firmware-catalog/tests -v
```

- *Expect:* each digest matches the table above, and the per-image entries match `results/images.json` (`file`, `sha256` and `launcher` are the fields the catalog uses).
- The order of images in the output follows the command line. To reproduce `results/images.json` exactly, pass the images in its order, Meshtastic's last.
- **Meshtastic** comes out of its release zip. Extract only the ADV image, into its own new directory:

```sh
mkdir -p .cache/research/firmware-catalog/zip/meshtastic-2.7.26 .cache/research/firmware-catalog/bin/meshtastic-2.7.26
gh release download v2.7.26.54e0d8d --repo meshtastic/firmware --pattern 'firmware-esp32s3-2.7.26.54e0d8d.zip' --dir .cache/research/firmware-catalog/zip/meshtastic-2.7.26
shasum -a 256 .cache/research/firmware-catalog/zip/meshtastic-2.7.26/firmware-esp32s3-2.7.26.54e0d8d.zip
unzip -j .cache/research/firmware-catalog/zip/meshtastic-2.7.26/firmware-esp32s3-2.7.26.54e0d8d.zip firmware-m5stack-cardputer-adv-2.7.26.54e0d8d.factory.bin -d .cache/research/firmware-catalog/bin/meshtastic-2.7.26
shasum -a 256 .cache/research/firmware-catalog/bin/meshtastic-2.7.26/firmware-m5stack-cardputer-adv-2.7.26.54e0d8d.factory.bin
```

## Candidate leads (inspected only, 2026-12-10)

Binaries of the [catalog's candidate leads](../../docs/ecosystem/firmware-compatibility.md#candidate-leads-not-rated-2026-12-10) for #73, read as data and never executed. **They are not catalogued:** an entry here is a placement prediction, not a class. `results/candidates-2026-12-10.json` holds the inspector's output, in this table's order.

| Image | Firmware (commit) | Source | SHA-256 | Upstream digest | Launcher 3.0.0 placement [model: inspector replay] |
|---|---|---|---|---|---|
| `flock-you.ino.bin` | Cypher Flock (`9da9ea6`) | repository file dkyazzentwatwa/cypher-flock `build/m5stack.esp32.m5stack_cardputer/` (no releases) | `c9ea7fbbec002e877f92ef946111e513706d62873a59ebd4dafa7622347469d7` | blob hash matches the tree | app-only, slot 0x160000, fits |
| `flock-you.ino.merged.bin` | Cypher Flock (`9da9ea6`) | same | `3d9ba0eb47629391fd755bc32fa3ef98b6f47c5e9682931d6b877a53df8a4488` | blob hash matches the tree | `littlefs` 0x9E0000 requested: layout menu (H7) |
| `RadarV4.0.ino.bin` | Wi-Fi & BLE Radar ADV v4.0 (`95dab77`, closed source) | GitHub release Zeloksa/Cardputer-ADV-WiFi-BLE-Radar `v4.0` | `59cd852b80ad98e491601ac205454aeab22f77a539823067f8b2ef0b82eba3af` | matches | app-only, slot 0x180000, fits |
| `RadarV4.0.ino.merged.bin` | Wi-Fi & BLE Radar ADV v4.0 | same | `7091c217ce047f379595e94e55b88f6ef579c9782f9457983d24424d833d4791` | matches | slot 0x180000 + `spiffs` 0x70000, fits |
| `cardputer-adv-firmware.bin` | SquachWatch-CYD v1.52.0 (`b90ea77`) | GitHub release skizzophrenic/SquachWatch-CYD `v1.52.0` | `8aded6490ee5bd6c8d8ddb1cd8bcaa4d4cd7aee36c5fd9cfea9d140df501cceb` | matches | app-only, slot 0x1D0000, fits |
| `firmware-cardputer-adv-merged.bin` | SquachWatch-CYD v1.52.0 | same | `b5681197e56c208ad73924b2323914607aa9d8b417d0c4122074ea14bb864b99` | matches | slot 0x1D0000, no data partition, fits |

- **The Cypher Flock binary predates its source:** it was last committed in `f34fac7` (2026-05-31), and `9da9ea6` (2026-06-19) changed only the source. It was built in the author's Arduino IDE with M5Stack's core 3.3.7 (`build.options.json`), with a sketch-local 16 MB partition table on an 8 MB board.
- **Repository files** are fetched by path at the commit, and their git blob hashes compared with the tree (`git hash-object`), as for Picoware and Evil-Cardputer above.
- M5Knife has no binary to inspect.

**Provenance of `candidates-2026-12-10.json`:**

| Item | Value |
|---|---|
| Date | 2026-12-10 (digests checked and inspector run) |
| Inspector | `inspect_images.py` at this revision: last changed in `bb8aac3` (2026-12-01), SHA-256 `c3806836607baab96c4123c33c06667158112fdfcb39926412663f1be0b37650`; the same inspector that reproduces `results/images.json` |
| Python | CPython 3.15.2, run as `python3 -I -B` from outside the download directories. Standard library only |
| Other tools | GitHub CLI 2.106.0 (downloads and API reads); `git hash-object` for repository files; `shasum -a 256` |
| Upstream digests | GitHub's published asset digests for Radar and SquachWatch; git blob hashes from the tree at `9da9ea6` for Cypher Flock |
| Determinism | The output depends only on the image bytes and the command-line order; re-running the commands below on 2026-12-11 reproduced the file byte for byte |

**Reproduce** (from the repository root; each candidate in its own new directory; `.cache/` is git-ignored and disposable). Expect the digests in the table above and `cmp` to report nothing:

```sh
mkdir -p .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6 .cache/research/firmware-catalog/candidates/radar-v4.0 .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0
gh api -H 'Accept: application/vnd.github.raw' 'repos/dkyazzentwatwa/cypher-flock/contents/build/m5stack.esp32.m5stack_cardputer/flock-you.ino.bin?ref=9da9ea66e1ef1525b0e8dfe4c06771baf67767b8' > .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.bin
gh api -H 'Accept: application/vnd.github.raw' 'repos/dkyazzentwatwa/cypher-flock/contents/build/m5stack.esp32.m5stack_cardputer/flock-you.ino.merged.bin?ref=9da9ea66e1ef1525b0e8dfe4c06771baf67767b8' > .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.merged.bin
gh api 'repos/dkyazzentwatwa/cypher-flock/git/trees/9da9ea66e1ef1525b0e8dfe4c06771baf67767b8?recursive=1' --jq '.tree[] | select(.path | endswith("/flock-you.ino.bin") or endswith("/flock-you.ino.merged.bin")) | "\(.sha) \(.path)"'
git hash-object --no-filters .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.bin .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.merged.bin
gh release download v4.0 --repo Zeloksa/Cardputer-ADV-WiFi-BLE-Radar --pattern 'RadarV4.0.ino.bin' --pattern 'RadarV4.0.ino.merged.bin' --dir .cache/research/firmware-catalog/candidates/radar-v4.0
gh release download v1.52.0 --repo skizzophrenic/SquachWatch-CYD --pattern 'cardputer-adv-firmware.bin' --pattern 'firmware-cardputer-adv-merged.bin' --dir .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0
shasum -a 256 .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.bin .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.merged.bin .cache/research/firmware-catalog/candidates/radar-v4.0/RadarV4.0.ino.bin .cache/research/firmware-catalog/candidates/radar-v4.0/RadarV4.0.ino.merged.bin .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0/cardputer-adv-firmware.bin .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0/firmware-cardputer-adv-merged.bin
python3 -I -B research/firmware-catalog/inspect_images.py .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.bin .cache/research/firmware-catalog/candidates/cypher-flock-9da9ea6/flock-you.ino.merged.bin .cache/research/firmware-catalog/candidates/radar-v4.0/RadarV4.0.ino.bin .cache/research/firmware-catalog/candidates/radar-v4.0/RadarV4.0.ino.merged.bin .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0/cardputer-adv-firmware.bin .cache/research/firmware-catalog/candidates/squachwatch-v1.52.0/firmware-cardputer-adv-merged.bin > .cache/research/firmware-catalog/candidates-2026-12-10.json
cmp .cache/research/firmware-catalog/candidates-2026-12-10.json research/firmware-catalog/results/candidates-2026-12-10.json
```

- The two `git hash-object` lines must equal the tree's blob hashes printed just before them.
- Compare the Radar and SquachWatch digests with GitHub's, for example `gh release view v1.52.0 --repo skizzophrenic/SquachWatch-CYD --json assets --jq '.assets[] | "\(.digest) \(.name)"'`.

## Candidate lead added 2026-12-11 (inspected only)

From the 2026-12-11 search for one passive defensive candidate ([catalog](../../docs/ecosystem/firmware-compatibility.md#candidate-leads-not-rated-2026-12-10)). Read as data and never executed; **not catalogued**, and not passive as shipped (the catalog row says why). cypher-airtag, the other lead, has no binary.

| Image | Firmware (commit) | Source | SHA-256 | Upstream digest | Launcher 3.0.0 placement [model: inspector replay] |
|---|---|---|---|---|---|
| `GhostBLE-Cardputer-v1.5.0.bin` | GhostBLE v1.5.0 (`cc9dd3e`) | GitHub release SmonSE/GhostBLE `v1.5.0` (built by the project's release workflow, run `41292458102`, at the tag) | `1d7a3de283a56b31888230572039d5dca20d619d442fbe8420d23442f1c98ca1` | matches | merged; slot 0x240000 + `spiffs` 0x70000, fits first and later |

**Provenance of `candidates-2026-12-11.json`:** 2026-12-11; the inspector at `bb8aac3` (SHA-256 `c3806836607baab96c4123c33c06667158112fdfcb39926412663f1be0b37650`, unchanged); CPython 3.12.15 and 3.15.2, run as `python3 -I -B` from outside the download directory, both giving the same bytes; GitHub CLI 2.106.0. The output depends only on the image bytes.

**Reproduce** (from the repository root, into a new directory; `.cache/` is git-ignored and disposable). Expect the digest above and `cmp` to report nothing:

```sh
mkdir -p .cache/research/firmware-catalog/candidates/ghostble-v1.5.0
gh release download v1.5.0 --repo SmonSE/GhostBLE --pattern 'GhostBLE-Cardputer-v1.5.0.bin' --dir .cache/research/firmware-catalog/candidates/ghostble-v1.5.0
gh release view v1.5.0 --repo SmonSE/GhostBLE --json assets --jq '.assets[] | "\(.digest) \(.name)"'
shasum -a 256 .cache/research/firmware-catalog/candidates/ghostble-v1.5.0/GhostBLE-Cardputer-v1.5.0.bin
python3 -I -B research/firmware-catalog/inspect_images.py .cache/research/firmware-catalog/candidates/ghostble-v1.5.0/GhostBLE-Cardputer-v1.5.0.bin > .cache/research/firmware-catalog/candidates-2026-12-11.json
cmp .cache/research/firmware-catalog/candidates-2026-12-11.json research/firmware-catalog/results/candidates-2026-12-11.json
```

## Limitations

- **Emulation, not observation.** Launcher's layout menu, the SPIFFS copy prompt, "Previous backup found" restores and the beta `update_exist_firm` path are not emulated.
- **Placement assumes the modelled layouts.** Another device state (more guests, gaps, a resized `mcdata`) gives different offsets.
- **Payload detection is Launcher's heuristic**: the first 16 bytes of a data region, all 0xFF or all 0x00, mean "no payload".
- **App descriptions in Arduino builds** carry the prebuilt Arduino libraries' `version` and `project_name`, not the firmware's; only `idf_ver` is meaningful there.
- **Privacy:** the output contains public release digests and partition tables only. No device data.
- **Candidate results are inspection only.** They don't rate anything, and they don't reflect the device's state since Stage 8 (Bit Pirate installed, 0x60000 free), where every candidate here would bring up the layout menu.
