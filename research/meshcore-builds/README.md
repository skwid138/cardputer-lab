# MeshCore hardware test builds (B3, #51)

The three MeshCore builds for the disposable hardware session, plus two attribution builds: how they were made, their sizes and digests, and whether the target build reproduces from another directory.

- **Status:** implemented and automatically checked (offline builds, image validity, sizes, digests, reproducibility). **None is hardware-validated.**
- **Not a release and not an integration policy.** The artifacts are kept privately (git-ignored), provisionally, until the owner's artifact-storage decision (C2). No binary is in Git.
- **Decision context (owner, 2026-12-03, B3):** validate stock v0.5.0 (control) → the combined fork → the optimized combined fork, keeping each optimization attributable. No newlib-nano, LTO, NimBLE or rebuilt framework libraries at this stage.

## Results (built 2026-12-03)

Slot: Launcher's `meshco` app partition, 0x170000 = 1,507,328 B.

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

## Recipe

Tokens: `<fork>` = a clone of the MeshCore fork (`skwid138/meshcore_cardputer`); `<lab>` = this repository's checkout with its `.cache/`; `<w>` = any absolute scratch directory.

**Source of builds 2–3.** Fork PR #1 (`fix/no-silent-format` @ `7f27c7dd99cced1817ca91468524b6307c3feef1`) and PR #2 (`feat/data-partition-by-label` @ `010cfcb8f20a4160d4f90aefb828e8bc1daac752`) on the v0.5.0 base `a06ed3ac10977ea53f1c337c759d14ec924903c6`:

1. Export each with `git -C <fork> archive`. Never check out or change anything in the clone.
2. In a new scratch repository under `<w>`, commit the base, PR #1 and PR #2 trees. Their tree ids must equal the fork's: `0bc61e2b…`, `4348ccad…`, `3c28615b…`.
3. Merge PR #2 into PR #1. `README.md` and `src/main.cpp` conflict.
4. Resolve them as the lab's earlier local combination did. The resolution adds 5 lines of merge glue in `main.cpp` and keeps PR #1's README wording.
5. **The result must be git tree `e34760b04ca064bf4ddcfce902f67fd8808e9e55`.**
6. `git archive --format=tar --mtime=@1796259925 e34760b0…` gives the source tar (SHA-256 `31c5de0bb83004cb830fad995f402091e651b72bba947c923dddce3a41c9e4e3`).

- The resolution patch is kept with the private artifacts, not published here: where integration resolutions live is the owner's open decision (C1/C2).
- The fork's host tests (`test/host/run.sh`) pass on this tree.

**Build.** [`mc-test-build.sh`](mc-test-build.sh) builds env `cardputer_adv_lora1262` offline.
- **Inputs:** the lab's cached PlatformIO packages and seeded libraries.
- **Network:** HTTP(S) goes to a dead proxy, so any download fails the build.
- **Outputs:** the images, the map, the log, a `build-info.json` and `SHA256SUMS`.
- `--help` documents the options; exit codes are 0 built, 1 build failed, 2 usage, 3 missing cache.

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
- `tests/mc-test-build.bats` covers the script's argument checks and its missing-cache exit. Run it with `bats research/meshcore-builds/tests`. CI doesn't run it.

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

## Limitations

- **Build-time results only.** Nothing here says how a build behaves at runtime, on the radio or over Bluetooth. That needs the owner-operated disposable session (#51).
- **The digests depend on the lab's cached inputs.** A fresh library resolution or another framework package changes them.
- **One host, one core path.** Path independence was shown for the build tree only.
- **The size research's other options were not built.** newlib-nano, LTO and the rest are excluded at this stage by the owner's decision.

Privacy review before committing: no keys, MACs, device data, flash-image digests, private folder names or absolute paths.
