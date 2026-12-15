# Synthetic guest fixtures

Two tiny Cardputer ADV applications, `fixture-a` and `fixture-b`, built from one source, whose only job is to be
**guests in the fixed-slot lifecycle** ([#9](https://github.com/skwid138/cardputer-lab/issues/9), ADR-0004 draft):
each keeps deterministic, recognisable, self-checking state in the guest's data partition, so a save, install,
restore or prune can be judged right or wrong without trusting the guest.

**Status: implemented and host-validated. Nothing here is hardware-validated:** the firmware has been compiled, never run on
a device, and the LittleFS behaviour (mount, occupancy, the near-full profile fitting) is [HW].

## What the state is

- **Where.** A LittleFS volume on the partition labelled `spiffs` (data, subtype `0x82`, `0x70000` bytes on the managed
  layout), mounted by label and never formatted at boot, the way Bit Pirate uses it. This is the partition and
  filesystem the lifecycle captures per app id and generation, and the manifests declare exactly that shape. [V] the
  fork's `lc_layout.cpp` (`spiffs`, `0x730000`, `0x70000`) and `lc_store.cpp` at `skwid138/Launcher` 09a0674; Bit Pirate
  LittleFS by label: `docs/research/m5launcher-rehearsal-attempt-1.md`.
- **Excluded by design.** Radio, Wi-Fi/BLE, networking, OTA or self-update, raw flash access, NVS. The fixture code
  calls none of those APIs, and the board is fixed (`BOARD_ID=24`, the Cardputer ADV) so M5GFX's board detection, which
  otherwise stores a board hint in NVS, is skipped ([V] at source level, [HW] on the device; `platformio.ini`; M5GFX 0.3.1 `M5GFX.cpp`, M5Unified 0.3.1 README
  "Fixed-board firmware"). These are **claims, declared explicitly** in [`declarations/`](declarations/) (one per app,
  bound to the image's SHA-256, with their basis). The manifests are generated from them: `fs_only: true`, the other
  flags `false`. The claims cover the fixture's application persistence only; the Arduino runtime's own writes are
  under Limitations.
- **Files.**

  | Path | Role | In the integrity set |
  |---|---|---|
  | `/manifest.txt` | app id, seed, profile, partition size, one `size sha256 path` line per generated file, a SHA-256 over its own bytes | the check's root |
  | `/data/NNN.bin` | generated, seeded test data (16000-byte files and one remainder) | yes: size and SHA-256 |
  | `/counter.txt` | `boot N` (canonical decimal), incremented on every boot that mounts | syntax only; shown, and in the state id |
  | `/user/note.txt` | first line `note from <app id>`, then free text (key `n` or serial) | the first line; the rest is user data but is in the fingerprint |

  Any other file on the volume, at any depth, is an `extra-file` failure.

- **Determinism.** File content is a counter-based SplitMix64 stream keyed by app id, seed and file index, so state is a
  pure function of `(app id, seed, profile, partition size)`. Seeds: `fixture-a` `0xA11CE5EED0000001`, `fixture-b`
  `0xB0B5EED000000002`.
- **Profiles (occupancy).** Payload is a share of the partition times 97 % (LittleFS pointer and metadata overhead):

  | Profile | Key | Files | Payload | Conservative block model |
  |---|---|---|---|---|
  | `empty` | 1 | 0 | 0 | metadata only |
  | `p25` | 2 | 7 | 111,247 B | 28 of 112 blocks |
  | `p75` | 3 | 21 | 333,742 B | 84 of 112 blocks |
  | `near-full` | 4 | 24 | 378,240 B | 95 of 112 blocks (about 85 %, about 90 % with metadata) |

  The device shows LittleFS's own used/total figure: record it in the hardware log, because the block model is a
  host estimate [HW]. The near-full level stops short of 100 % on purpose: LittleFS needs free blocks to update the counter
  and manifest; filling it completely would test LittleFS, not the lifecycle.
- **State fingerprint (what identifies a generation).** The PASS line is
  `PASS p25 files=7 note=20 counter=3 id=0123456789ab`. `id` is the first 12 hex of SHA-256 over every file's path,
  length and content in sorted path order, **leaving out the counter**, so it is the same before and after a reboot and
  changes when any data file, the manifest or the note changes (even to text of the same length). Serial (115200) also prints
  `state=` (the same over all files **including** the counter), `content=`, `counter=` and `note=`. To compare a save with a
  restore: record `id` and `counter` before saving; the saved copy holds exactly those, and the first boot after a restore
  bumps the counter by one, so expect the same `id` and `counter` + 1 (plus one more for each further boot). Same app and
  profile with a different note or counter is therefore distinguishable. The counter is shown, not authenticated: it
  proves which copy came back only together with `id`.
- **The check.** `verify` never trusts the manifest's own digests: it recomputes every expected file digest from the
  compiled-in identity and compares file by file, and requires the manifest to equal the one this identity would
  generate. It reports `PASS`/`FAIL` with the first failure (`wrong-app`, `wrong-seed`, `file-hash-bad`, `file-size-bad`,
  `file-missing`, `extra-file`, `manifest-missing`, `counter-bad`, `note-bad`, `not-mounted`, ...) on the screen and on serial (115200). So A's state
  never verifies as B's, and a blank, wiped or partly restored volume fails.

## Use

Keys on the Cardputer keyboard, or the same characters on the serial console:

| Key | Action |
|---|---|
| `v` | verify now |
| `1` `2` `3` `4` | provision `empty`, `p25`, `p75`, `near-full` (erases the volume's files; asks for Enter, or `y` on serial) |
| `n` | append a line to the editable note |
| `f` | format the volume (asks for Enter) |

A partition that does not mount (blank or erased) shows `FAIL not-mounted`: press `f` and Enter to format it, then `1`-`4` to provision (a key `1`-`4` on an unmounted volume says so and does nothing else). A mountable but empty LittleFS shows `FAIL ... manifest-missing`; provision it with `1`-`4`. The fixture never formats by itself, so a
lifecycle bug that blanks or reformats the data stays visible instead of being papered over.

## Build

Pinned like the Launcher fork: platform `pioarduino/platform-espressif32` 61.04.00, the fork's Arduino libs tarball,
`m5stack/M5Cardputer` 1.1.1, `M5Unified` and `M5GFX` 0.3.1, `IRremote` 5.0.0 (pulled in by M5Cardputer). Use a core
directory of your own (a clone of an existing one is fine), not the shared cache:

```sh
cd fixtures/synthetic-guests
export PLATFORMIO_CORE_DIR=/absolute/path/to/pio-core
export PLATFORMIO_WORKSPACE_DIR=/absolute/path/to/new-workspace
export SOURCE_DATE_EPOCH=1765497600
"$PLATFORMIO_CORE_DIR/penv/bin/python" -m platformio run
```

Images land in `$PLATFORMIO_WORKSPACE_DIR/build/fixture-a/firmware.bin` and `.../fixture-b/firmware.bin`: keep them out
of Git. With a cloned core, run its own `penv/bin/python -m platformio`, not its `pio` script. The script's first line
still names the original core's interpreter, so it would run, and could modify, the core it was cloned from.

**The build is reproducible.** `-ffile-prefix-map` keeps the project, workspace and packages paths out of the image. Without
it, `__FILE__` strings and the DWARF behind the image's embedded ELF SHA-256 made every checkout or core location give
another digest, and the image carried the build machine's paths. Two fresh builds of this tree on 2026-12-13 (commit `c7362e6`), with
different project, workspace and core directories and no build cache, were byte-identical:

| App | Size | SHA-256 |
|---|---|---|
| `fixture-a` | 582,496 B | `e481396b4ba70c5aeb9cf7be77e46df05fc934da5a0e64ab77e349c14e9aba8a` |
| `fixture-b` | 582,496 B | `9f1e3763c6693371430fad3f83f68585d19b5e54a1fc909fce5c8ba3aa26047d` |

That build used macOS arm64, PlatformIO Core 6.2.1 (run as `penv/bin/python -m platformio` from its own core directory),
platform 61.04.00, `toolchain-xtensa-esp-elf` 15.2.0+20251204, `framework-arduinoespressif32` 4.0.0, the fork's libs
6.1.1+sha.051e4c4eb2, `tool-esptoolpy` 5.6.0, `tool-scons` 4.41101.0, `SOURCE_DATE_EPOCH=1765497600` and `PLATFORMIO_OFFLINE=1` (the platform's Python dependency check skipped). Sizes: flash
556,283 B of the 3,342,336 B `default_8MB` app partition, RAM 25,052 B. The managed slot is `0x3E0000` bytes. No local
path is left in the image strings. `esptool image-info` shows both images are valid ESP32-S3 images (checksum and hash
valid). Another host OS or toolchain may give other bytes; this was not tried. The 2026-12-12 images (584,672 B,
digests in the history) came from a build without the prefix maps and with board detection.

## Package manifests

`manifests/fixture-a/manifest.json` and `manifests/fixture-b/manifest.json` are the packages the fork's lifecycle reads
(`/lc/pkg/<app id>/manifest.json` next to `fixture-a-0.1.0.bin`): app id, image size and SHA-256, the data shape
(`spiffs`, subtype 130, `0x70000`, `littlefs`), state format `fixture-lfs-1`, and the admission flags. They are generated
from the built images and from `declarations/<app id>.json`, the admission declaration for that exact image (claims,
image SHA-256 and what they rest on). `cardlab pkg manifest` refuses to run without a declaration: an image can't show
its own admission. The declarations stay outside `manifests/`, so each package directory is exactly what goes on the card.

Verified on 2026-12-13 against the fresh images above:
- regenerating from either build gives byte-identical manifests;
- `cardlab pkg check --declaration --image --dir-name` passes for both, each with its own declaration;
- the fork's own `parseManifest`, `admitted` and `dataShapeMatches` accept both: parse `Ok`, admitted, data shape
  matches, size 582,496. Those were compiled unmodified from `lc_store.cpp` at the core branch head `5765fb9`
  (`parseManifest` is unchanged since 09a0674) with ArduinoJson 7.4.3 (`77771d3`), ASan/UBSan. A second run went
  through the fork's own `loadManifest`, at `791c63e`, with the same result. These are manual runs, not in CI.

```sh
cd tools/cardlab
uv run cardlab pkg manifest /absolute/path/to/fixture-a/firmware.bin --app-id fixture-a --name "Synthetic fixture A" --version 0.1.0 --format fixture-lfs-1 --declaration /absolute/path/to/fixtures/synthetic-guests/declarations/fixture-a.json --output /absolute/path/to/new/manifest.json
uv run cardlab pkg check /absolute/path/to/manifest.json --declaration /absolute/path/to/fixtures/synthetic-guests/declarations/fixture-a.json --image /absolute/path/to/fixture-a/firmware.bin --dir-name fixture-a
```

Regenerate a manifest, never edit it. A source change gives another digest, and so does a toolchain change. Its
declaration then names another image, and generation fails until someone re-checks the claims for the new source and
writes a new declaration.

## Verify (host)

```sh
fixtures/synthetic-guests/test/host/run.sh
```

C++17 with AddressSanitizer and UBSan, plus `python3 -I test/host/golden_mirror.py check test/host/golden.txt`: an
independent Python implementation of the generator and manifest that must reproduce the same golden vectors the C++ test
checks. Covered: deterministic and random-access generation, the occupancy targets inside the partition, corruption,
truncation, extension, missing and extra files (every generated file, every profile; strays at any depth), the note's header,
the fingerprint (same state same id; note-only and counter-only changes differ; path and length framing; listing order), a damaged or missing manifest, A against B (including a forged header
and a repaired manifest hash), a different partition size, every single write failure, transient write errors and failed
closes during provisioning, and re-provisioning. `cardlab` tests (`uv run pytest tests/test_lifecycle.py`) cover the
manifests, including these two.

## Limitations

- Not hardware-validated. Compiled for the ESP32-S3 only; the M5Cardputer display and keyboard code and LittleFS mount on
  the managed layout are [HW].
- The 16000-byte files assume the usual LittleFS 4 KiB block with 4 skip-list pointers; actual occupancy is whatever the
  device reports.
- The fixture is an oracle for filesystem-level restores. It does not exercise NVS, raw flash, BLE bonds or a guest that
  formats on its own (Bit Pirate's mount-failure format): real guests do, so they are tested after these.
- **What the admission declarations don't cover.** The claims describe application persistence only: the fixture's
  own code and the libraries it links. The Arduino-ESP32 runtime, not the fixture, also writes flash outside the data
  partition. By policy, those writes are admitted only as listed one by one for the fixtures' runtime (Arduino-ESP32
  4.0.0 on the `launcher_v4` libraries `20261201-132518`, ESP-IDF v6.1.1) in cardlab's README,
  [What the claims cover](../../tools/cardlab/README.md#fixed-slot-lifecycle-files-9): NVS initialisation at every boot
  (R1), erasing the whole `nvs` partition when initialisation finds no free page or a newer format (R2), the rollback
  mark-valid in `otadata` for a `PENDING_VERIFY` app, which Launcher's launch never sets up (R3), and a core dump on a
  panic (R4). The fixtures trigger none of the subsystem writes listed there (no radio, Wi-Fi or Bluetooth), and mount
  their data partition by its label. All [V] at source level; the device behaviour is [HW]. Every Arduino guest built
  with these libraries shares these writes, and so does Launcher.

  The declarations' `basis` (a dated review record, unchanged) names Arduino-ESP32 4.0.0 and R1-R3 as outside the
  claims, not the libraries build, the ESP-IDF commit or R4; the list in cardlab's README is the complete one. That the
  fixtures meet the policy is a reviewer's judgement from their source and build pins: cardlab checks only that a basis
  is given. A hardware run digests `nvs`, `otadata` and `coredump` before and after a guest boot and accounts for every
  change against R1-R4.
- Host tests use an in-memory filesystem, not LittleFS.
