# cardlab

Offline tools for the cardputer-lab Cardputer. They check full flash images before any firmware change ([#3](https://github.com/skwid138/cardputer-lab/issues/3)) move MeshCore node data during the M5Launcher migration ([#5](https://github.com/skwid138/cardputer-lab/issues/5)), and manage the firmware library ([#6](https://github.com/skwid138/cardputer-lab/issues/6), [#7](https://github.com/skwid138/cardputer-lab/issues/7)). Nothing here writes to a device or SD card.

## Run

Requires [uv](https://docs.astral.sh/uv/). Python 3.12 is pinned in `.python-version`. There are no runtime dependencies beyond the standard library.

```sh
cd tools/cardlab
uv run cardlab image verify /path/to/full-flash.bin --sha256sums /path/to/SHA256SUMS
uv run cardlab image verify /path/to/full-flash.bin --expect-pubkey-prefix 1a2b3c4d
uv run cardlab image compare /path/to/older-read.bin /path/to/newer-read.bin
```

- **`image verify`** checks:
  - image size (8 MiB) and its SHA-256 against a checksum file;
  - the bootloader (ESP32-S3 chip id, checksum, SHA-256);
  - the partition table (MD5, alignment, overlaps);
  - the app that otadata would boot (checksum, SHA-256, embedded description);
  - every SPIFFS data partition: block magic (which also reveals the size the filesystem was formatted for), and consistency (no damaged files, no duplicate live pages);
  - when present, the MeshCore identity: it is 96 bytes, its private half derives its public half, and the public key starts with `--expect-pubkey-prefix` (the ID shown on the device, any length).
- **`image compare`** reports which regions of two reads differ.
  - It passes when:
    - both reads are complete 8 MiB images;
    - the bootloader, partition table and apps are identical;
    - otadata boots the same slot;
    - every SPIFFS partition readable in the first read is still mountable in the second;
    - the MeshCore identity file is unchanged.
  - Messages, contacts and preferences may legitimately change between reads; differences in those are reported, not treated as failures.

### Migration commands

These support the [M5Launcher migration](../../docs/guides/m5launcher-migration.md).

```sh
uv run cardlab image extract-spiffs IMAGE --partition spiffs --output /private/dir/files
uv run cardlab spiffs pack --spiffsgen /tmp/spiffsgen-v4.4.7.py --from /private/dir/files --size 0x70000 --output /private/dir/mcdata.spiffs.bin
uv run cardlab spiffs verify /private/dir/mcdata.spiffs.bin --against IMAGE --partition spiffs --expect-size 0x70000
uv run cardlab table show TABLE_DUMP_OR_IMAGE
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --expect-pubkey-prefix 1a2b3c4d
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --guest spiffs --guest-filesystem littlefs --guest-sha256 DIGEST
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --deleting bitpir --deleting-spiffs-link spiffs
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --deleted bitpir
```

- **`image extract-spiffs`** writes a partition's files into a **new** 0700 directory (files 0600).
  - It refuses destinations inside a git work tree, damaged volumes, and unsafe or colliding file names.
  - It removes partial output if a write fails.
- **`spiffs pack`** runs Espressif's `spiffsgen.py` only if its SHA-256 matches the pinned ESP-IDF v4.4.7 copy, using arduino-esp32 2.0.17's SPIFFS settings.
  - It reads the result back and deletes it unless every file matches.
- **`spiffs verify`** passes only when the volume:
  - has the expected size, valid magic and no damage;
  - holds exactly the source partition's files and contents;
  - has an unchanged, self-consistent identity.
- **`table show`** prints a partition table, with numeric offsets for scripts, from a raw dump of 0x8000–0x8FFF or from a full image.
- **`image verify`** also accepts Launcher layouts. A guest's LittleFS (or an erased partition) in a SPIFFS-subtype partition is reported, not failed.
  - On its own it cannot tell whether MeshCore's data is shared with a guest: a node whose identity sits in a partition labelled `spiffs` looks healthy.
  - **`--resident LABEL`** (with optional **`--resident-size`**) adds the migration's layout checks. They pass only when:
    - exactly one SPIFFS-subtype partition has that label;
    - it is the first SPIFFS entry in table order (what MeshCore's label-free mount picks) and has the lowest offset;
    - it has the expected size;
    - the MeshCore identity is in it.
  - The label may not be `spiffs`: Launcher installs and LittleFS guests use that label, so a partition with it is never MeshCore's alone.
  - `--resident` also fails if Launcher's app registry links the resident to any app, because deleting that app would erase it.
    - The registry is read from NVS by an **allow-listed** reader (`cardlab.nvs`). It decodes only written `l_apps` registry entries; Wi-Fi credentials, Bluetooth keys and erased records are never decoded.
    - The reader is **fail-closed**. It reports problems, naming only pages, slots and registry keys, when:
      - a page or entry is damaged and its namespace can't be known;
      - a registry copy is undecodable or torn, or copies disagree;
      - the namespace is ambiguous;
      - there isn't exactly one `nvs` partition.
    - Any such problem fails `launcher_registry_established` and every check that relies on the registry. Uncertainty never reads as "no links".
    - Its tests mix the registry with synthetic secret-bearing records, including value bytes forged to look like registry entries.
  - **`--guest LABEL`** (with optional **`--guest-size`**) is for the checkpoint after a guest's install, before its first storage use.
    - It requires exactly one `data/spiffs` partition with that label, above the resident, overlapping nothing.
    - Its contents and SHA-256 are reported, not judged, because Launcher never erases a new data partition. The contents are classified by **signature only**:
      - `erased` (all 0xFF);
      - `littlefs` (a LittleFS v2 superblock magic at its place in block 0 or 1);
      - `spiffs` (SPIFFS block magic valid for this partition's size);
      - `unformatted` (neither; for example stale bytes, or block headers left by an older, differently sized SPIFFS volume);
      - `ambiguous` (both a LittleFS superblock and valid SPIFFS magic).
    - Residual SPIFFS headers never mask a LittleFS superblock (#37).
    - **`--guest-filesystem KIND`** requires those contents, e.g. `littlefs` once the guest has saved data. `ambiguous` matches no KIND, so the check fails closed.
    - **Recognition is not integrity:** `littlefs` means the superblock signature is there. It doesn't mean the filesystem is intact or would mount, and nothing else in it is parsed. Byte-level persistence is `--guest-sha256`'s job, and whether the guest can still load its data is a hardware check.
    - Data partitions other than the named guest are still read as SPIFFS. A guest's LittleFS over residual SPIFFS headers therefore fails `data_partition_<label>_magic` when `--guest` isn't given (fails closed).
    - **`--guest-sha256 DIGEST`** requires the guest's bytes to equal an earlier report's `guest.sha256`. This is how a final read proves the guest's data persisted, rather than merely that a filesystem is there.
  - **`--deleting APP --deleting-spiffs-link LABEL|none`** checks, before the app is deleted in Launcher, that the delete neither erases nor moves the resident.
    - The registry must be established and must hold exactly the expected association: APP registered, its data link `LABEL` (or none), no FAT links.
    - It replays Launcher 3.0.0's delete: the app, its FAT links, and its data link unless that is `spiffs`.
    - It then replays compaction, with apps and FAT/SPIFFS/LittleFS data aligned to 64 KiB and everything else to 4 KiB.
  - **`--deleted APP`** checks, after a delete, that no partition carries APP's label and that the established registry holds none of its keys.

### Firmware library commands (#6)

The firmware manifest, [`manifests/firmware.toml`](../../manifests/firmware.toml), is the declarative part of the firmware library. Three kinds of state stay apart:
- **Declarations, in Git:** each firmware's pinned release binary (repository, tag, commit, asset, URL, size, SHA-256 and the upstream digest), license, chip and format, its SD destination, what Launcher 3.0.0 creates when it installs it, and what it mounts at runtime. Also the resident layout guests are assessed against.
- **Reproducible artifacts, in a git-ignored cache:** `.cache/firmware/<id>/<version>/<asset>`, accepted only when size and SHA-256 match.
- **Mutable state** (identities, configs, app data): never read or written here. The manifest is not a backup.

```sh
uv run cardlab fw list
uv run cardlab fw fetch bit-pirate
uv run cardlab fw inspect /path/to/firmware.bin
uv run cardlab fw check bit-pirate
uv run cardlab fw check bruce --resident-label spiffs
```

- **`fw list`** prints every entry with its role (launcher, resident or guest), SD path, source assessment, hardware validation records, and cache state (`missing`, `verified`, `mismatch`). It fails if a cached file is not the pinned one.
- **`fw fetch [ID[@VERSION] ...]`** downloads into the cache (default: every entry).
  - A download goes to a temporary file and is kept only if its size and SHA-256 match.
    - Wrong bytes, or more than the pinned size, are deleted and fail (exit 1).
    - A network or HTTP error, a short transfer, a dropped connection or a local write error deletes the partial file and exits 5 (worth retrying).
  - Redirects are followed, but never from https to plain http (except to a loopback host).
  - A cached file is verified, never overwritten; a mismatched one is left for you to inspect. `--dry-run` downloads nothing.
- **`fw inspect FILE...`** reads bytes only and reports:
  - merged or app-only, the embedded partition table, chip and app description;
  - what Launcher 3.0.0 would install: app size and slot, data partitions with their sizes, payload copies, and apps a multi-app image would drop;
  - the manifest entry with the same SHA-256, if any.
  - It fails for a file that isn't an installable ESP32-S3 image.
- **`fw check ID[@VERSION] ...`** assesses installing those guests, in order, beside the resident layout. It fails unless:
  - Launcher 3.0.0 would place each guest without its layout menu;
  - the resident still mounts its own data partition (`mcdata`, the first SPIFFS-subtype partition);
  - no guest's install declares the resident's data label. Launcher adopts an existing partition with that label, without erasing it and possibly copying the image's payload into it, whatever the guest mounts later (`adoptions` in the report, with `payload_copied` when the artifact is cached);
  - no partition is mounted by two firmwares (a **storage collision**). A guest that mounts the first SPIFFS partition (no label) collides with the resident; two guests on `spiffs` collide with each other. Each collision is reported as `formats` (different filesystems with format-on-fail) or `shares`;
  - each guest's source assessment is `safe` or `conditional` (conditions are printed as notes), not `unsafe` or `unassessed`;
  - a cached artifact matches the declared install requirements (format, chip, app slot, data partitions). An uncached one is noted, not assumed; **`--require-artifacts`** makes it fail instead.
  - A mount that finds no partition is noted.
  - **`--resident-label LABEL`** is a what-if: the resident's data partition carries that label instead. `spiffs` reproduces rehearsal attempt 1, where the rename was never written and Bit Pirate shared MeshCore's partition.
- **`fw check` is not hardware validation.** Its result is a source assessment plus an emulation of Launcher's install code (the report's `basis`). Hardware validation records come from the manifest, with their layout, scope, date and open issues, and are reported beside it. They are never inferred.

Manifest rules, enforced on every load (an invalid manifest exits 2, listing every problem):
- unknown or missing fields, malformed digests, commits, sizes or dates;
- an `upstream_digest` that disagrees with the pinned `sha256`;
- a URL that isn't https (http only to a loopback host), or doesn't end in the asset name;
- ids, versions and assets that aren't safe path components;
- a missing `mounts` key (write `mounts = []` for a firmware that mounts nothing);
- `sd = true` on a guest whose verdict isn't `safe` or `conditional`, or on Launcher;
- duplicate `id@version` entries or digests;
- a resident layout with overlaps or misalignment, or whose `resident_data` isn't one data/spiffs partition.

Updates are deliberate: a new version is a new `[[firmware]]` entry, and the previous known-working one stays. Where several versions of an id exist, name one as `id@version`.

The Launcher sizing and placement rules are ported from the firmware catalog's research inspector (`research/firmware-catalog/inspect_images.py`, PR #35), which mirrors Launcher 3.0.0 (`4b06de6`) source. On 2026-12-02 `fw inspect` matched the catalog's recorded results for all 33 of its release images, and placement matched all 66 of its first- and later-guest outcomes.

### SD library commands (#7)

The SD card's firmware library is `/firmware/<id>/<version>/<asset>` for manifest entries, the layout the migration guide's Stage 0 created. These commands only read the directory they are given: a mounted card or a staging directory. They never write, delete, mount, format or partition anything, and there is no apply step yet.

```sh
uv run cardlab sd status /Volumes/CARDPUTER
uv run cardlab sd plan /Volumes/CARDPUTER
uv run cardlab sd plan /path/to/staging bit-pirate
```

- **`sd status DIR`** reports each library file as `verified`, `modified`, `missing`, `not-a-file` or `ambiguous`.
  - `ambiguous`: two names that differ only in case, which a FAT card would treat as one.
  - Only library files are opened, to hash them.
  - `missing` counts only entries with `sd = true`. Entries with `sd = false` are reported when present.
  - It fails on a modified, missing, non-file or ambiguous library file, and on any AppleDouble (`._*`) file. Launcher would list `._*.bin` as installers; remove them with `dot_clean -m`.
- **`sd plan DIR [ID[@VERSION] ...]`** is a dry run for the `sd = true` entries, or the named ones. Each path gets one action:
  - `skip`: verified;
  - `copy`: from the cache, only if the cached file is verified;
  - `conflict`: a modified file, a non-file, an ambiguous name, or a file or symlink where a directory must be. Never overwritten or written through;
  - `blocked`: the artifact is missing from the cache or mismatched (`cardlab fw fetch` first).
  - `blocked` (`selection_allowed` fails), checked before anything else: Launcher, which is flashed over USB; a guest whose verdict is `unsafe` or `unassessed`; an entry with `sd = false`, even when named. The manifest already refuses `sd = true` on such guests.

  It also estimates the space needed, rounding each file up to the filesystem's block size and adding a block per new directory, and compares it with the free space. **It never plans a delete.**
- **Everything else is preserved and never opened:**
  - Launcher's files (`/config.conf*`, `/bkp/**`, `/downloads/**`, `/Launcher_error.log`);
  - zbruceli MeshCore's (`/meshcore/**`, its wardrive logs);
  - filesystem and macOS metadata (`.Spotlight-V100`, `.fseventsd`, `.Trashes`, `.metadata_never_index`, `.DS_Store`);
  - unknown files, including other versions under `/firmware`, such as previous known-working ones.
- **Paths match case-insensitively**, as on FAT.
- **Names are reported only inside `/firmware`.** Everything outside it is counted by category, because file names elsewhere (wardrive logs, backups, notes) can be private.
- **Not checked from a directory:** FAT32/MBR and Spotlight's state on the card. A missing `/.metadata_never_index` is noted.

## Output contract

This follows the owner's script conventions:
- `-h/--help` prints to stdout.
- The report is JSON on stdout with `"version": 1`.
- A PASS/FAIL summary goes to stderr.
- Exit codes: `0` all checks passed, `1` a check failed (or an internal error, reported in one line without a traceback), `2` usage error, unreadable input or an invalid manifest, `5` a failed download (`fw fetch` only).

**Redaction is by construction.** Reports contain only derived facts:
- sizes, counts and verdicts;
- the whole image's SHA-256;
- a 4-byte public-key prefix;
- names of files the firmware is known to write.

Reports never contain key material, channel names or secrets, contact data, message contents, or the names of unrecognised files. Tests assert that the fake secrets in the fixtures never appear in any output, as hex or base64.

Per-file digests are computed for `compare` but never printed: a digest of a low-entropy file, such as prefs holding a PIN, could confirm a guess.

## What it understands

| Area | Format source |
|---|---|
| Partition table, ESP image header, `esp_app_desc_t`, otadata | ESP-IDF documentation and source (`gen_esp32part.py`, `esp_image_format.h`, `otatool.py`) |
| SPIFFS | SPIFFS 0.3.7 (`0dbb3f71`) as configured by ESP-IDF v4.4.7 / arduino-esp32 2.0.17: 256 B pages, 4 KiB blocks, 32 B names, 4 B metadata, magic with length, unaligned index tables |
| Launcher installs from SD | M5Launcher 3.0.0 (`4b06de6`): `sd_functions.cpp` (merged vs app-only, app sizing, data partition sizing), `partition_table_model.cpp` and `partition_install_layout.cpp` (first-fit placement, label reuse), via the firmware catalog's inspector |
| MeshCore node data | zbruceli/meshcore_cardputer v0.5.0 on MeshCore 1.18.0: `/identity/_main.id` (public 32 B + expanded private 64 B), `/contacts3` (152 B records), `/channels2` (68 B records) |

Not parsed yet: LittleFS, FAT, NVS. A SPIFFS build with a different configuration would be reported as unreadable rather than misread.

## Develop

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

The tests build synthetic images with `tests/builders.py` and `tests/spiffs_builder.py`.

**Independent SPIFFS check.** `tests/fixtures/make_fixtures.py` generates fake SPIFFS images with Espressif's own `spiffsgen.py` from ESP-IDF v4.4.7, whose SHA-256 is pinned in the script:
- a small MeshCore-like volume;
- the same files at 0x70000, the size Launcher creates and the migration target;
- an empty volume.

The tests then check cardlab's reader against an implementation that is not ours. Once the fixtures are committed, CI sets `REQUIRE_SPIFFS_ORACLE=1`, so missing fixtures fail instead of skipping. To generate them:

```sh
cd "$(git rev-parse --show-toplevel)/tools/cardlab"
curl -fsSL -o /tmp/spiffsgen-v4.4.7.py https://raw.githubusercontent.com/espressif/esp-idf/38eeba213aa695aabfd6d89aa9f5078dbe5a94c3/components/spiffs/spiffsgen.py
uv run python tests/fixtures/make_fixtures.py --spiffsgen /tmp/spiffsgen-v4.4.7.py
ls -l tests/fixtures/*.spiffs.bin
```

The script refuses to run unless the downloaded file's SHA-256 matches the pinned value.
