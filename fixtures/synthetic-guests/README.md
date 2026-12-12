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
- **Excluded by design.** Radio, Wi-Fi/BLE, networking, OTA or self-update, raw flash access, NVS. The manifests
  therefore carry `fs_only: true` and the other admission flags `false`.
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
export PLATFORMIO_BUILD_DIR=/absolute/path/to/build
pio run
```

Images land in `$PLATFORMIO_BUILD_DIR/fixture-a/firmware.bin` and `.../fixture-b/firmware.bin`: keep them out of Git. A
build at 2026-12-12 (PlatformIO 6.2.1, `SOURCE_DATE_EPOCH=1765497600`) gave 584,672 bytes each (flash 558,455 B of the
3,342,336 B `default_8MB` app partition, RAM 25,052 B); the slot is `0x3E0000` bytes. Digests are in the manifests.

## Package manifests

`manifests/fixture-a/manifest.json` and `manifests/fixture-b/manifest.json` are the packages the fork's lifecycle reads
(`/lc/pkg/<app id>/manifest.json` next to `fixture-a-0.1.0.bin`): app id, image size and SHA-256, the data shape
(`spiffs`, subtype 130, `0x70000`, `littlefs`), state format `fixture-lfs-1`, and the admission flags. They are generated
from the built images. `cardlab pkg check` mirrors the fork's `parseManifest` rules; the committed manifests were also
parsed once by the fork's own `parseManifest` and `dataShapeMatches` (compiled from `lc_store.cpp` at 09a0674 with
ArduinoJson 7.4.3, a one-off run, not in CI): both parse, are admitted and match the managed data slot.

```sh
cd tools/cardlab
uv run cardlab pkg manifest /absolute/path/to/fixture-a/firmware.bin --app-id fixture-a --name "Synthetic fixture A" --version 0.1.0 --format fixture-lfs-1 --output /absolute/path/to/new/manifest.json
uv run cardlab pkg check /absolute/path/to/manifest.json --image /absolute/path/to/fixture-a/firmware.bin --dir-name fixture-a
```

A rebuild with another toolchain, cache or source change gives another digest: regenerate the manifest, never edit it.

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
- Host tests use an in-memory filesystem, not LittleFS.
