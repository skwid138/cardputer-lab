# MeshCore hardware test builds (B3, #51)

The MeshCore builds for the disposable hardware session: the stock control, the combined fork (fallback) and the optimized combined fork (target). It covers how they are built from pinned recipes, their versions, sizes and digests, and whether the target reproduces from another directory.

- **Status:** implemented and automatically checked (offline builds, recipe and tree verification, image validity, version stamp, sizes, digests, reproducibility). **None is hardware-validated.**
- **Decisions (owner, 2026-12-03):**
  - **B3:** validate stock v0.5.0 (control) → the combined fork → the optimized combined fork, keeping each optimization attributable. No newlib-nano, LTO, NimBLE or rebuilt framework libraries at this stage.
  - **C1:** lightweight recipe-based integration builds from clean upstream mirrors, ordered independent contribution patches, pinned inputs and verified source trees.
  - **C2:** local builds; the artifacts are retained privately (git-ignored). No binary is in Git. Durable snapshots or tracked conflict resolutions only where work would otherwise be unreproducible.
  - **C3:** deterministic lab versions, `0.5.0-lab.1+<short recipe digest>`. Interoperability-sensitive protocol identifiers are preserved; provenance records the full recipe digest.
- **Not a release.** C4–C10 (fork CI, upstream work and the rest) are undecided and not prerequisites for these builds.

## Hardware candidates: versioned recipe builds (built 2026-12-03)

Slot: Launcher's `meshco` app partition, 0x170000 = 1,507,328 B.

| Role | Recipe | Firmware version (on screen) | `firmware.bin` | Free in slot | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| **Control** | none: the stock v0.5.0 release asset, unchanged | `v0.5.0` | 1,498,400 (app part) | 8,928 | see build 1 below | none published |
| **Fallback** | [`recipes/combined.json`](recipes/combined.json) | `v0.5.0-lab.1+12750f77` | 1,504,832 | 2,496 | `2208722eea7b206829c1ff6004d2431991f4a97b88e50e7617fb9290c9666608` (path-dependent) | `17dffedea3c9a99c5d2347bb19a279bcc1d0bf738047a6715deb200335113230` (path-dependent) |
| **Target** | [`recipes/combined-opt.json`](recipes/combined-opt.json) | `v0.5.0-lab.1+8f9fc03b` | 1,417,376 | 89,952 | `e9763c66bdcf958db8ffe1a91d7275cff729db43d4ab09cd2547bcfc6376879c` | `2256ae571a4ee6fb7d5da796bfafa6e076ced755787f78a2026b41cf8cb3f97d` |

| Recipe | Full recipe digest (SHA-256 of the canonical recipe) |
|---|---|
| `combined` | `12750f771480ee1294e80fa0878a79dd5814d3e873c96a51e267d113f6b8cce3` |
| `combined-opt` | `8f9fc03b21d5feacab1bba7f7dd07b19a6a1c0e7a6960640c2b6073c21c83b94` |

- **Same inputs as the earlier builds 2 and 3 [V]:** tree `e34760b`, epoch, flags and toolchain are identical; the only addition is the `FW_VERSION` define. The fallback grew 16 B; the target kept its size (alignment). RAM is unchanged at 115,724 B.
- **Checked by the script on these builds [V]** (the clone check is the optional `--repo`):
  - the source tar is git tree `e34760b`;
  - the base and both patch commits are in the fork clone with the recipe's trees, each patch descends from the base, and neither contains the other;
  - the cached PlatformIO Core, platform, packages and seeded libraries match the recipe's pins, before building and again in the build log;
  - the image is a valid ESP32-S3 app image (chip id 9, appended SHA-256 correct);
  - the image contains `MeshCore Cardputer v<lab version>` and no longer the stock splash `MeshCore Cardputer v0.5.0`, and still contains the app-reported `cardputer-v0.5.0`.
- **Reproducibility of the target [V]:** built from four absolute work directories of three lengths (up to 48 characters apart), `firmware.bin` and `firmware.elf` are byte-identical. Scope and caveats are those of the earlier build 3 (below): only the tree path was varied, not the PlatformIO core path.
- **The fallback has no prefix map** (no compiler changes, by B3), so its digests are specific to its build and core paths, like the earlier build 2. Rebuilt from a work directory of the same length but another name, it differed in exactly 64 bytes [V]. They are the embedded ELF SHA-256 (32 bytes at 0xb0) and the appended image SHA-256. Its size and code were unchanged. The table gives the retained build.
- **The stock control is not rebuilt or stamped.** A `FW_VERSION` define would need no source patch, but a source build is not the release binary (build 1a below differs from it even without the define). So the control stays the unmodified release asset, the binary of record. It identifies itself as `v0.5.0`, distinct from both lab versions.
- **Validate the versioned binaries, not the earlier unversioned ones.** On the device, Settings → Firmware shows `v0.5.0-lab.1+8f9fc03b` (target) or `v0.5.0-lab.1+12750f77` (fallback), and the serial boot line prints `MeshCore Cardputer v<version>, boot ok` [HW]. Give #48's `fgate` this exact `firmware.bin`; its read-only `fcheck` then confirms the slot holds exactly that artifact.

## Recipe format

A recipe is one JSON file in [`recipes/`](recipes/). It describes one build completely: the upstream base, the ordered contribution patches, the expected source tree, the build flags, the toolchain pins and the version base.

| Field | Meaning |
|---|---|
| `format` | `cardputer-lab/meshcore-build-recipe/1` |
| `name` | Short name (lower case, digits, `.`, `-`) |
| `version_base` | SemVer pre-release without build metadata, e.g. `0.5.0-lab.1`. It must extend the tree's own `FW_VERSION` (`0.5.0`). |
| `source.base` | Upstream repository, commit and tree: the clean upstream revision (v0.5.0 = `a06ed3a`; the fork's `main` mirrors it) |
| `source.patches` | Ordered list of contributions, each `name`, `repository`, `branch`, `commit` and `tree`. Each must descend from the base and not contain another (independent, C1). |
| `source.conflicts_resolved` | Files whose integration needed a manual resolution (here `README.md` and `src/main.cpp`) |
| `source.tree` | The git tree id of the integrated source: what the build must be given |
| `build.env`, `build.source_date_epoch`, `build.flags` | PlatformIO env, `SOURCE_DATE_EPOCH` and extra build flags, joined with spaces. The `@TREE@` and `@FW@` tokens are resolved at build time. Flags must not set `FW_VERSION`, `FIRMWARE_VERSION`, `FIRMWARE_VER_CODE` or `FIRMWARE_BUILD_DATE`. |
| `pins` | PlatformIO Core version, platform name and version, the version of every package the build uses, and the seeded libraries' manifest digest |

- **Canonical form and digest.** The canonical form is `jq -jSc .` of the recipe: keys sorted, no whitespace, no trailing newline. The **recipe digest** is its SHA-256: `jq -jSc . recipes/combined-opt.json | shasum -a 256`. Reformatting or reordering keys keeps the digest; any value or patch-order change makes a new one.
  - Recipes may hold only objects, arrays and printable-ASCII strings (the epoch is a string). Then no jq version can change the canonical form. For such documents it coincides with RFC 8785 (JCS) [I].
- **Conflict resolutions (C2).** The two fork PRs conflict in `README.md` and `src/main.cpp`. The resolution is retained privately with the artifacts, and the result is pinned by `source.tree`, which the build verifies. It is not tracked in Git: the retained source tar and resolution patch preserve it. Under C2, a tracked resolution would be needed only if that private copy were the sole record of work that could not be redone.
- **What the digest does not cover.** The script itself (its SHA-256 is in each build's provenance), the host, and the PlatformIO core path.

## Lab version (C3)

`FW_VERSION = <version_base>+<first 8 hex digits of the recipe digest>`, e.g. `0.5.0-lab.1+8f9fc03b`. It is a valid SemVer: pre-release `lab.1`, build metadata = short digest.

- **Mechanism [V]:** the tree defines `-D FW_VERSION='"0.5.0"'` in `platformio.ini`'s `build_flags` (line 13). PlatformIO appends `PLATFORMIO_BUILD_FLAGS` after `build_flags`. Source: PlatformIO Core 6.2.0.post1, `platformio/project/config.py`, `ProjectConfig.getraw`, where `multiple` options get the environment value appended. The script adds `-D FW_VERSION='"<lab version>"'` last, and GCC keeps the last definition. No source file is patched.
- **Where `FW_VERSION` appears [V]:** only on the device (tree `e34760b`):
  - `src/ui.cpp:366`: the splash, `"MeshCore Cardputer v" FW_VERSION`;
  - `src/ui_screens.cpp:1606`: Settings → Firmware, `"v%s"`;
  - `src/main.cpp:487`: the serial boot line.
  It is not sent over Bluetooth, the companion protocol or the radio.
- **Why 8 hex digits [V]:** Settings shows the label and the value in one 30-column row. The value buffer is `char v[24]` (`src/ui_screens.cpp:1552`); the row width is `COLS 30` (`src/ui.h:23`, `drawRow` at `src/ui.cpp:104`). `v0.5.0-lab.1+8f9fc03b` is 21 characters, the most that keeps the label `Firmware` whole. The script warns if a version is longer.
- **Splash [I, HW]:** the splash uses `AsciiFont8x16` from x = 8, so only 29 characters fit. It shows `MeshCore Cardputer v0.5.0-lab` and the rest is expected to be clipped at the screen edge. Settings and serial show the full version.

## Interoperability-sensitive identifiers (unchanged)

The recipes change no source file and add only `FW_VERSION`, so all of these keep their stock values. Evidence [V] from tree `e34760b` (`zbruceli/meshcore_cardputer` v0.5.0 + fork PRs) and the pinned MeshCore library `meshcore-dev/MeshCore@81dbae592ffad40b4212bc0b37e82b38da08f4bc` (`platformio.ini:78`), checked 2026-12-03:

| Identifier | Value | Where it is defined and used |
|---|---|---|
| App-reported firmware version `FIRMWARE_VERSION` | `cardputer-v0.5.0` | defined `platformio.ini:14`; sent in the device-info reply, 20-byte field (`examples/companion_radio/MyMesh.cpp:1071`); CLI `ver` reply (`MyMesh.cpp:2190`). The image check requires it. |
| Companion protocol version `FIRMWARE_VER_CODE` | `14` | `examples/companion_radio/MyMesh.h:7`; device-info byte (`MyMesh.cpp:1061`) |
| Build date `FIRMWARE_BUILD_DATE` | `15 Oct 2026` (library default; the tree sets none) | `MyMesh.h:10`; copied into a 12-byte device-info field (`MyMesh.cpp:1067`) |
| Manufacturer name | `M5Stack Cardputer-Adv` | `src/target.h:15`; 40-byte device-info field (`MyMesh.cpp:1069`) |
| Reported limits | `MAX_CONTACTS 100`, `MAX_GROUP_CHANNELS 8` | `platformio.ini:43-44`; device info (`MyMesh.cpp:1062-1063`) |
| Companion frame codes | e.g. `CMD_DEVICE_QUERY 22`, `RESP_CODE_DEVICE_INFO 13` | `MyMesh.cpp:30`, `MyMesh.cpp:88` |
| BLE service and characteristics (Nordic UART) | `6E400001-…`, `6E400002-…` (RX), `6E400003-…` (TX), `-B5A3-F393-E0A9-E50E24DCCA9E` | `src/helpers/esp32/SerialBLEInterface.cpp:7-9`, advertised at `:53` |
| BLE name prefix, default PIN | `MeshCore-`; `BLE_PIN_CODE 123456` | `MyMesh.h:66`, used at `src/main.cpp:480`; `platformio.ini:23` |
| Node type in adverts | `ADV_TYPE_CHAT` (1) | `src/helpers/AdvertDataHelpers.h:8`; self advert `src/helpers/BaseChatMesh.cpp:25,36`; self info `MyMesh.cpp:1086` |
| Packet and payload versions | `PH_VER_SHIFT 6`, `PAYLOAD_VER_1 0x00`, `PAYLOAD_TYPE_ADVERT 0x04` | `src/Packet.h:11,34,23` |
| Radio power-on defaults | `LORA_FREQ 910.525` etc. (the region preset sets the real parameters) | `platformio.ini:46-51` |

- **Does the version format matter to the app?** The lab version (`FW_VERSION`) is never sent to it [V, above]. The app receives `FIRMWARE_VERSION`, which is unchanged, so every build reports `cardputer-v0.5.0`. Whether the official MeshCore app parses that string is [?]: the app was not inspected.
- **Why `FIRMWARE_VERSION` is left alone [V]:** the device-info field holds at most 19 characters plus NUL (`StrHelper::strzcpy(…, 20)`, `src/helpers/TxtDataHelpers.cpp:11`). `0.5.0-lab.1+8f9fc03b` (20 characters) would be cut. The script refuses recipe flags that set any of the four version identifiers.

## Earlier unversioned builds (#54, built 2026-12-03)

The builds of PR #54, kept with their provenance. Builds 2 and 3 are superseded for hardware testing by the versioned recipe builds above (same inputs plus the version define). The attribution builds 2a and 2b remain the evidence for each optimization's effect. Slot: Launcher's `meshco` app partition, 0x170000 = 1,507,328 B.

| Build | Source | Extra build flags | `firmware.bin` | Free in slot | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| **1. Stock v0.5.0 (control)** | release asset | — | 1,498,400 (app part) | 8,928 | release `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676`; app part `3855ed6c4bf138708bfe1ec662279790774adad534c96632381112e7f41a3549` | none published |
| 1a. Stock, source build (symbol aid only) | `a06ed3a` | — | 1,499,440 | 7,888 | path-dependent | path-dependent |
| **2. Combined (fallback)** | tree `e34760b` | `LAB` | 1,504,816 | 2,512 | `222b146b55d10365bd66936125a83d860696099eaab2b64961c8260c02db1464` | `ee48d035fe96c1b83bb9902ea3fb1ac37b7a4d5d135c6df3f18786f11bfd4ff6` |
| 2a. Combined + `-fno-exceptions` | tree `e34760b` | `LAB -fno-exceptions` | 1,419,680 | 87,648 | `b49cfb2be82fa1c8127b5771f16985d02d961e76549048d3ffbfcceaf9db7b59` | `cb02a2f70682c2a971fbbadcf7ca398e8e7664a6c525f03f06952833f55f94dc` |
| 2b. Combined + prefix map | tree `e34760b` | `LAB PMAP` | 1,502,512 | 4,816 | `b33d7230652b202be9eabad99f707f26e6d6c14df1f6da571d97fd8c4debad06` | `e77f3114689e32930c57c749427ba1497b36edc47eb78e47f46b36ec2938390f` |
| **3. Optimized (target)** | tree `e34760b` | `LAB PMAP -fno-exceptions` | 1,417,376 | 89,952 | `c5869b7757ec8f2c420defbcb94ad4fb82a52105d975c6f66fdbb80f0b34a1ea` | `7165a9dcfe3ef3918917d30802aec1bdfee5c30d52db87ef0c6c590d4b1549f1` |

- `LAB` = `-D DATA_PARTITION='"mcdata"' -D DATA_PARTITION_STRICT=1`. Under Launcher, MeshCore's data partition is `mcdata`; strict mode never falls back to another SPIFFS partition. These are configuration defines, not compiler changes.
- `PMAP` = `-ffile-prefix-map=@FW@=arduino-esp32 -ffile-prefix-map=@TREE@=.` (`@FW@`: the cached `framework-arduinoespressif32` directory; `@TREE@`: the build tree).
- **Attribution [V]:** `-fno-exceptions` saves 85,136 B and the prefix map 2,304 B; together 87,440 B, exactly additive. Static RAM is 115,724 B in all four fork builds. The sizes equal the lab's earlier size-research probes of the same tree (a local research note, 2026-12-03).
- Every image is a valid ESP32-S3 app image (chip id 9, checksum and appended SHA-256 correct). Every fork image contains the `No "mcdata" partition` refusal string and `cardputer-v0.5.0`.
- The stock **release asset is the binary of record.** It is a merged image (bootloader, default_8MB table, `boot_app0`, app at 0x10000). Its app part is the release's bytes from 0x10000 to the end. That is what Launcher installs into `meshco` and what a slot-write gate (#48) would write.
- **The stock source build is not byte-identical to the release.** Its rodata is 1,040 B larger, because of local absolute `__FILE__` paths. Its flash-code segment has the same load address and length but different bytes, and its IRAM segments split differently. Use its ELF only to orient a backtrace [I].
- `bootloader.bin` and `partitions.bin` are the same in every build: the standalone default_8MB set. They must never be written under Launcher.

### Reproducibility of the optimized build

- **Tree path [V]:** built from two absolute directories of different lengths, `firmware.bin` and `firmware.elf` are byte-identical.
- **A third directory [V]:** with `SOURCE_DATE_EPOCH=1796259951` instead of the recipe's 1796259925, the same tree and flags reproduce, byte for byte, the size research's earlier build of this configuration (`firmware.bin` `370c0461…`, `firmware.elf` `995b0799…`), made from another directory the same day.
- **Not covered [I, untested]:** every build used the same PlatformIO core directory.
  - The image holds no local path. Its 4 remaining absolute strings are Espressif's toolchain build paths, the same for everyone.
  - The ELF's DWARF still records about 1,000 toolchain include paths under the core directory. So a different core path should change the ELF and with it the image's embedded ELF SHA-256 (65 bytes), but not the code.
  - Mapping the toolchain directory as well would probably close this; it is not part of the approved configuration.
- `firmware.map` lists build paths and is never reproducible across directories.
- Builds 2 and 2a have no prefix map, so their digests are specific to the build and core paths. Rebuilt from another tree directory, they keep their size and code and differ in the embedded ELF hash, the checksum and the image hash. A different core directory also changes their size (28 framework `__FILE__` strings). Build 2b uses the same maps as build 3 and is expected to behave like it [I].

## Source tree `e34760b` and the earlier build commands

Tokens: `<fork>` = a clone of the MeshCore fork (`skwid138/meshcore_cardputer`); `<lab>` = this repository's checkout with its `.cache/`; `<w>` = any absolute scratch directory.

**Source of builds 2–3.** Fork PR #1 (`fix/no-silent-format` @ `7f27c7dd99cced1817ca91468524b6307c3feef1`) and PR #2 (`feat/data-partition-by-label` @ `010cfcb8f20a4160d4f90aefb828e8bc1daac752`) on the v0.5.0 base `a06ed3ac10977ea53f1c337c759d14ec924903c6`:

1. Export each with `git -C <fork> archive`. Never check out or change anything in the clone.
2. In a new scratch repository under `<w>`, commit the base, PR #1 and PR #2 trees. Their tree ids must equal the fork's: `0bc61e2b…`, `4348ccad…`, `3c28615b…`.
3. Merge PR #2 into PR #1. `README.md` and `src/main.cpp` conflict.
4. Resolve them as the lab's earlier local combination did. The resolution adds 5 lines of merge glue in `main.cpp` and keeps PR #1's README wording.
5. **The result must be git tree `e34760b04ca064bf4ddcfce902f67fd8808e9e55`.**
6. `git archive --format=tar --mtime=@1796259925 e34760b0…` gives the source tar (SHA-256 `31c5de0bb83004cb830fad995f402091e651b72bba947c923dddce3a41c9e4e3`).

- The resolution patch and the source tar are retained with the private artifacts (C2), not published here. The tree id pins the result.
- The fork's host tests (`test/host/run.sh`) pass on this tree.

**Build.** [`mc-test-build.sh`](mc-test-build.sh) builds env `cardputer_adv_lora1262` offline.
- **Inputs:** the lab's cached PlatformIO packages and seeded libraries.
- **Network:** HTTP(S) goes to a dead proxy, so any download fails the build.
- **Outputs:** the images, the map, the log, a `build-info.json` and `SHA256SUMS`.
- `--help` documents the options. Exit codes: 0 built; 1 a check or the build failed; 2 usage or invalid recipe; 3 missing cache or a pin mismatch.
- The commands below are the script's **legacy mode** (`--epoch`, `--flags`), kept unchanged so the earlier builds stay reproducible. The same script's legacy mode rebuilt build 3 from a third directory with the #54 digests (`c5869b77…`, `7165a9dc…`) [V].

```sh
cd <lab>/research/meshcore-builds
LAB="-D DATA_PARTITION='\"mcdata\"' -D DATA_PARTITION_STRICT=1"
PMAP="-ffile-prefix-map=@FW@=arduino-esp32 -ffile-prefix-map=@TREE@=."
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2 --out <w>/o2 --flags "$LAB"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2a --out <w>/o2a --flags "$LAB -fno-exceptions"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2b --out <w>/o2b --flags "$LAB $PMAP"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b3 --out <w>/o3 --flags "$LAB $PMAP -fno-exceptions"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/a-longer-second-path/b3 --out <w>/o3b --flags "$LAB $PMAP -fno-exceptions"
git -C <fork> archive --format=tar a06ed3a > <w>/a06ed3a.tar
./mc-test-build.sh --source <w>/a06ed3a.tar --epoch 1795634079 --work <w>/b1a --out <w>/o1a --flags ""
```

- **Expected:** the sizes and, for builds 2, 2a, 2b and 3, the digests above. Builds 2 and 2a match only at the original paths; 1a matches in size only. `o3` and `o3b` are identical.
- **Epochs.** `SOURCE_DATE_EPOCH` 1796259925 is the later of the two PR heads' commit times. 1795634079 is `a06ed3a`'s. RadioLib embeds `__DATE__ __TIME__`, so the epoch fixes those bytes.
- Run builds **one at a time**: they share one PlatformIO core directory. Each took about 25 s on an Apple-silicon Mac.

## Reproducing the recipe builds

The source tar is the `git archive` of tree `e34760b`, made by the steps above. It can also come from any repository that already holds the tree, e.g. `git -C <repo> archive --format=tar --mtime=@1796259925 e34760b04ca064bf4ddcfce902f67fd8808e9e55`. The script refuses any other tree. Set `LAB_CACHE` when running from a worktree without `.cache/`.

```sh
cd <lab>/research/meshcore-builds
./mc-test-build.sh --recipe recipes/combined-opt.json --describe --repo <fork>
./mc-test-build.sh --recipe recipes/combined-opt.json --repo <fork> --source <w>/combined-e34760b.tar --work <w>/r3 --out <w>/r3-out
./mc-test-build.sh --recipe recipes/combined-opt.json --source <w>/combined-e34760b.tar --work <w>/a-longer-second-path/r3 --out <w>/r3b-out
./mc-test-build.sh --recipe recipes/combined.json --repo <fork> --source <w>/combined-e34760b.tar --work <w>/r2 --out <w>/r2-out
cmp <w>/r3-out/firmware.bin <w>/r3b-out/firmware.bin
cmp <w>/r3-out/firmware.elf <w>/r3b-out/firmware.elf
```

- **Expected:** `--describe` prints the digest and version in the tables above, with `"inputs_verified": true`. The target's digests match the table from other tree paths with the same PlatformIO core path [V for the four paths tried]; the fallback's match in size only, except at the original paths.
- **Outputs (recipe mode):** the images, the map and the log, plus:
  - `recipe.json`, the recipe as given;
  - `recipe.canonical.json`, whose SHA-256 is the recipe digest;
  - `build-info.json`, the provenance: full recipe digest, version, verified tree and inputs, source-tar SHA-256, flags, pinned and reported toolchain, libraries, host, script SHA-256, artifact sizes and SHA-256s, slot headroom and image checks;
  - `SHA256SUMS` over all of them.
  A failed check leaves only the log: images are checked in the build directory before they are copied.
- `--repo` only reads the clone (`cat-file`, `rev-parse`, `merge-base`).
- **Tests:** `bats research/meshcore-builds/tests` (35 tests). They cover argument and recipe validation, digest properties, input verification against a fixture repository, and recipe builds against a fake cache. The fake cache's `pio` ([`tests/fixtures/pio`](tests/fixtures/pio)) writes a minimal image and the log lines the script checks. They also cover every refusal path (wrong tree, `.git` in the tar, pin mismatches, a log with unpinned or no packages, missing stamp, leftover stock splash, missing app version, bad image header or hash, failed build) and legacy mode's summary. CI doesn't run them.
- **Targeted mutation check (2026-12-03):** In a scratch copy, each of the 28 guarded conditions (tree, `.git`, pins, log, image header and hash, stamp, app version, version base, stamp order, recipe validation, input checks, digest) was broken in turn. A test failed for every one. The first pass left 5 survivors (image magic, chip id and hash flag, an empty package list, a leftover stock splash) and 1 that changed only the error message (a missing commit). Each was closed with a stub knob and a test.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-03, issue #51 (Workstream 3) |
| Host | macOS 26.7.3 (Darwin 25.6.0), arm64; git 2.56.1 |
| PlatformIO | Core 6.2.0.post1; `platformio/espressif32` 6.11.0 |
| Framework | `framework-arduinoespressif32` 3.20017.241212+sha.dcc1105b (arduino-esp32 2.0.17, ESP-IDF v4.4.7 precompiled) |
| Toolchain | `toolchain-xtensa-esp32s3` 8.4.0+2021r2-patch5 (GCC 8.4.0); `tool-scons` 4.41101.0; `tool-esptoolpy` 1.40501.0 |
| Libraries | MeshCore 1.10.0+sha.81dbae5, RadioLib 7.7.1, M5Cardputer 1.1.1, M5Unified 0.2.29, M5GFX 0.2.36, Crypto 0.4.0, RTClib 2.1.4, Melopero RV3028 1.2.0, CayenneLPP 1.6.1, base64 1.4.0, ArduinoJson 7.4.3, Adafruit BusIO 1.17.4, IRremote 5.0.0 (seeded set: 2,249 files, manifest digest `2137862d0f16759cdcd9daa900113f0d02a44d900af0e97c4d240a51b79b4f7b`) |
| Stock release | `zbruceli/meshcore_cardputer` `v0.5.0`, published 2026-11-25; GitHub's asset digest equals the pinned SHA-256 |
| Network | none: no download or install in any build log |
| Recipe builds | 2026-12-03, same host, cache and core path; script mode `--recipe`; inputs checked against the fork clone (`--repo`); `jq` 1.8.2 for the canonical form |
| Fork state used | fork `main` = upstream `main` = tag `v0.5.0` = `a06ed3a` (clean mirror); PR #1 head = `7f27c7d` (8 commits on the base), PR #2 head = `010cfcb` (7 commits on the base); neither contains the other |

## Limitations

- **Build-time results only.** Nothing here says how a build behaves at runtime, on the radio or over Bluetooth. That needs the owner-operated disposable session (#51).
- **The digests depend on the lab's cached inputs.** A fresh library resolution or another framework package changes them.
- **One host, one core path.** Path independence was shown for the build tree only.
- **The size research's other options were not built.** newlib-nano, LTO and the rest are excluded at this stage by the owner's decision.
- **The recipe digest pins the recipe, not the script, host or core path.** The provenance records the script's SHA-256 and the host. A changed script that still accepts a recipe could in principle build differently; the pinned tree, toolchain and flags make that unlikely [I].
- **The version stamp is verified in the image's splash string only.** That Settings and the serial line show the same value follows from the define applying to every file [I]. Check it on the device [HW]. That the splash is clipped is [I].
- **The phone app cannot tell the builds apart.** All report `cardputer-v0.5.0` by design. Use Settings → Firmware or the serial boot line.
- **The fallback's digests are path-dependent** (no prefix map), and the fallback has only 2,496 B of slot headroom.
- **The conflict resolution is private.** The public steps describe it and the tree id pins it. Rebuilding the tree from public sources alone means redoing those 5 lines of merge glue.

Privacy review before committing: no keys, MACs, device data, flash-image digests, private folder names or absolute paths.
