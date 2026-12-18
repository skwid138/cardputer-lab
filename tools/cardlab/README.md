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
  - the partition table (MD5, alignment, overlaps, bounds, duplicate labels, and nothing but `0xFF` after the MD5 entry with room for an end marker). This is the one strict reading every gate shares: `PartitionTable.valid` in `partitions.py`, and the same verdict in `slot plan`, `table show`, `spiffs verify` and `extract-spiffs`. ESP-IDF v4.4.7's bootloader reads on past the MD5 entry, while the running app, Launcher and the MD5 stop at it, so anything else there would be read differently by each;
  - the app the bootloader would boot: its checksum, its SHA-256 when one is appended (any nonzero flag, as ESP-IDF reads it), its embedded description (reported, not required), and that it is built for the ESP32-S3 (`boot_app_chip_esp32s3`, since the bootloader refuses an app for another chip and falls back to another slot). The bootloader also compares the app's minimum and maximum chip revision with the chip's; the device's revision isn't recorded with an image, so cardlab doesn't check that. Which app that is, `boot_selection`, is **an inference under a model** of ESP-IDF v4.4.7's bootloader, the same reading `--expect-boot-b` uses ([#57](https://github.com/skwid138/cardputer-lab/issues/57)): the valid otadata entry with the highest sequence, or with none the factory app, else `ota_0`. It doesn't model the bootloader's fallback to another slot when the selected app won't load, nor how the bootloader actually on the device was built and configured (Launcher ships its own), so it can't prove what the device boots on every path. `boot_selection` reports `status` (`otadata`, `default`, `ambiguous` or `none`), `partition`, `otadata_sequence` and `detail`. `boot_app_valid` **fails closed** when the image leaves the boot app open (`ambiguous`: more than one otadata partition, because the bootloader reads the last and the running app writes the first; a selected entry that is `PENDING_VERIFY`; OTA subtypes that aren't `ota_0`…`ota_N` where the slot index matters; more than one factory app where the factory app is the default) or would boot nothing as far as cardlab models it (`none`: an otadata partition smaller than two 4 KiB sectors makes the bootloader reset; no factory or OTA app partition, where a lone test app is only the bootloader's last resort);
  - every SPIFFS data partition: block magic (which also reveals the size the filesystem was formatted for), and consistency (no damaged files, no duplicate live pages). SPIFFS tolerates one block with a wrong magic and erases it at mount, so that block is a warning, and a file with any page in it counts as damaged ([#57](https://github.com/skwid138/cardputer-lab/issues/57)). This is the shared reader's verdict, so `verify`, `compare`, `extract-spiffs` and `spiffs verify` all treat such a volume as damaged (`spiffs pack`'s read-back of its own fresh output checks magic, volume problems and contents, not per-file problems);
  - when present, the MeshCore identity: it is 96 bytes, its private half derives its public half, and the public key starts with `--expect-pubkey-prefix` (the ID shown on the device, any length);
  - that there is exactly one identity file in that volume (`identity_file_unique`, which appears only when it fails): which of two same-named files the firmware opens depends on its lookup order;
  - **which partition holds that identity** ([#44](https://github.com/skwid138/cardputer-lab/issues/44)). With more than one SPIFFS-subtype partition and no `--resident`, it is ambiguous, and `identity_partition_unambiguous` fails. Under Launcher a guest's data shares the subtype, and which partition MeshCore mounts depends on the layout and the build, so the first one found is never assumed.
- **`image compare`** reports which regions of two reads differ.
  - It passes when:
    - both reads are complete 8 MiB images;
    - the bootloader, partition table and apps are identical, each app judged by its address, since OTA apps may share a label;
    - otadata boots the same slot (the same table entry, not merely the same label), established in both reads (or, with `--expect-boot-b`, the second read's otadata selects exactly that app). Two reads whose boot app is open are never `boot_slot_identical`;
    - every SPIFFS partition readable in the first read is still mountable in the second;
    - the MeshCore identity file is unchanged, judged in exactly one partition: the `--resident`, or else the only SPIFFS-subtype partition in both reads ([#44](https://github.com/skwid138/cardputer-lab/issues/44)). With more than one and no `--resident`, `identity_identical` is `null` and compare fails. An identity file absent from both reads is `null`, absent from one is `false`, and a volume holding two identity files, or a damaged one (such as one with a page in the block SPIFFS erases at mount), is `null`.
  - Messages, contacts and preferences may legitimately change between reads; differences in those are reported, not treated as failures.
  - **Launcher layouts need context** ([#39](https://github.com/skwid138/cardputer-lab/issues/39)). Pass the same **`--resident LABEL`** (with optional **`--resident-size`**) and **`--guest LABEL`** (with optional **`--guest-size`** and **`--guest-filesystem`**) that the reads' checkpoint `verify` used. Then:
    - each read must pass `verify` with that context, including its layout checks; a context that doesn't fit a read (a missing label, a resident that isn't the first and lowest SPIFFS partition, a wrong size) fails that read;
    - the guest is classified, never read as SPIFFS, and its region is still reported as equal or different; `a.guest_filesystem` and `b.guest_filesystem` say what each read holds;
    - **the guest's filesystem must survive** (`guest_filesystem_kept`), even without `--guest-filesystem`: if the first read's guest holds `littlefs`, `spiffs` or `ambiguous` contents, the second read's must hold the same. A wipe or a reformat between the reads fails; changed bytes in the same filesystem (normal use) pass, and so does `erased` or `unformatted` becoming a filesystem (the guest's first save);
    - MeshCore's files and identity are compared in the resident only; every other SPIFFS partition must still be undamaged in both reads and usable in the second;
    - the pass/fail conditions are listed as named `checks` (`a_passes_verify`, `b_passes_verify`, `code_identical`, `same_size`, `boot_slot_identical`, `data_partitions_usable_in_b`, with `--guest` also `guest_filesystem_kept`, then `identity_identical`), and `boot_slot` names the app each read boots;
    - if the first read's partition table can't be read, the report has an `error` and its `checks` are `a_passes_verify`, `b_passes_verify` and a failed `a_partition_table_readable`, so `.checks[]` always works with context.
  - **Without the context, a Launcher read with a guest data partition fails** (#44): the guest's partition makes two SPIFFS-subtype partitions, so each read fails `identity_partition_unambiguous` and `identity_identical` is `null`. A guest holding LittleFS over residual SPIFFS block headers also fails `data_partition_<guest>_magic`, as `verify` without `--guest` does. The region report is still correct, and the report's fields are the same as before.
  - **A boot-slot change fails by default, with or without context.** Under Launcher every app launch changes the boot slot, so two reads around a launch fail `boot_slot_identical`. With context that is its own named check, so it can be told apart from a verification failure:

    ```sh
    jq -r '.checks[] | select(.passed == false) | .name' compare.json
    ```

  - **`--expect-boot-b APP`** (needs `--resident`) is for two reads around an expected launch (owner decision A3, [#39](https://github.com/skwid138/cardputer-lab/issues/39)). It replaces `boot_slot_identical` with **`b_boots_expected_app`**: the second read's otadata must select exactly the OTA app partition `APP`. Every other check stays, including that the selected app verifies. `boot_slot` gains `expected_b`, and `boot_slot_identical` is still reported. Following ESP-IDF v4.4.7's bootloader, the check **fails closed** when:
    - the second read's table is unreadable;
    - it has no otadata partition, or more than one (cardlab's reading and the bootloader's could differ), or one smaller than two 4 KiB sectors (the bootloader refuses it and resets);
    - its OTA app subtypes aren't exactly `ota_0`…`ota_N`, with no gaps or duplicates (the bootloader indexes slots by subtype);
    - no partition, or more than one, is labelled `APP`, or `APP` isn't an OTA app partition;
    - otadata has no valid entry: erased, bad CRC, or `INVALID`/`ABORTED` states. The bootloader would then fall back to factory or `ota_0`, and a fallback is not a selection, even when it happens to land on `APP`;
    - the selected entry is `PENDING_VERIFY`, which a bootloader built with app rollback aborts instead of booting.
    - Otherwise it passes only if the selected slot is `APP`.

    ```sh
    uv run cardlab image compare BEFORE_LAUNCH AFTER_LAUNCH --resident mcdata --guest spiffs --expect-boot-b bitpir
    ```
- **`image compare-unallocated OLDER NEWER`** checks the flash `image compare` doesn't cover: every byte outside the bootloader and table area (0x0–0x8FFF) and outside every partition, including the free tail after the last partition (review finding R59.5, [#5](https://github.com/skwid138/cardputer-lab/issues/5)). It is a separate command so that `compare`'s checks, report and exit status stay exactly as they are.
  - It passes only when:
    - both reads are complete 8 MiB images with valid, **byte-identical** partition tables (`same_size`, `a_partition_table_valid`, `b_partition_table_valid`, `same_layout`). Reads of different layouts are not compared;
    - every unallocated byte is unchanged from `OLDER` (`unallocated_unchanged`), except inside an **`--expect-erased OFFSET:LENGTH`** range;
    - inside such a range, every unallocated byte of `NEWER` is `0xFF`, whatever `OLDER` held (`expected_ranges_erased`), and each range covers some unallocated flash (`expected_ranges_cover_unallocated`), since one that covers none was stated for another layout.
  - `--expect-erased` is repeatable; ranges must be 4 KiB aligned, inside the 8 MiB flash and clear of 0x0–0x8FFF. Partition bytes inside a range (such as a guest's partition) are not judged here: `compare` and `verify` judge them.
  - **The one expected change is the sanitation erase** (owner decision B6, [#50](https://github.com/skwid138/cardputer-lab/issues/50)): on the Launcher layout, `0x730000:0xd0000` (the guest's `spiffs`, the free space and the old core dump's place). Afterwards the free tail must stay `0xFF`, so later checkpoints pass the same range:

    ```sh
    uv run cardlab image compare-unallocated PRE_ERASE POST_ERASE --expect-erased 0x730000:0xd0000
    uv run cardlab image compare-unallocated POST_ERASE LATER --expect-erased 0x730000:0xd0000
    ```

  - **The report is allow-listed:** per range `offset`, `end`, `length`, `expect` (`unchanged` or `erased`), `equal`, `differing_sectors` and whether it is all `0xFF` in each read (`a_erased`, `b_erased`); `unallocated` (range and byte counts); `expect_erased` (each range with the unallocated bytes it covers); and the reads' sizes. Never contents or digests.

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
uv run cardlab image verify IMAGE --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --identity-source P1_IMAGE --identity-source-partition spiffs
uv run cardlab image compare OLDER NEWER --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs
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
- **`image verify`** also reads Launcher layouts. A guest's LittleFS (or an erased partition) in a SPIFFS-subtype partition is reported, not failed. Without `--resident`, though, such a layout fails `identity_partition_unambiguous` (#44).
  - On its own it cannot tell whether MeshCore's data is shared with a guest: a node whose identity sits in a partition labelled `spiffs` looks healthy.
  - **`--resident LABEL`** (with optional **`--resident-size`**) adds the migration's layout checks. They pass only when:
    - exactly one partition in the table has that label, and it is SPIFFS-subtype. Launcher lets an OTA app share a label, and such a table is valid, but a label that names more than one partition never selects one;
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
    - **Ambiguity is reported, never resolved** (owner decision A4). `ambiguous` appears in `guest.filesystem` (and in `compare`'s `a/b.guest_filesystem`). It fails wherever a filesystem is required (`--guest-filesystem`, in `verify` and `compare`; the library treats `ambiguous` as a requirement that matches nothing). cardlab never formats, erases or writes anything to resolve it.
    - **Recognition is not integrity:** `littlefs` means the superblock signature is there. It doesn't mean the filesystem is intact or would mount, and nothing else in it is parsed. Byte-level persistence is `--guest-sha256`'s job, and whether the guest can still load its data is a hardware check.
    - Data partitions other than the named guest are still read as SPIFFS. A guest's LittleFS over residual SPIFFS headers therefore fails `data_partition_<label>_magic` when `--guest` isn't given (fails closed).
    - **`--guest-sha256 DIGEST`** requires the guest's bytes to equal an earlier report's `guest.sha256`. This is how a final read proves the guest's data persisted, rather than merely that a filesystem is there.
  - **`--deleting APP --deleting-spiffs-link LABEL|none`** checks, before the app is deleted in Launcher, that the delete neither erases nor moves the resident.
    - APP must name exactly one partition in the table, an OTA app.
    - The registry must be established and must hold exactly the expected association: APP registered, its data link `LABEL` (or none), no FAT links.
    - It replays Launcher 3.0.0's delete: the app, its FAT links, and its data link unless that is `spiffs`.
    - It then replays compaction, with apps and FAT/SPIFFS/LittleFS data aligned to 64 KiB and everything else to 4 KiB.
  - **`--deleted APP`** checks, after a delete, that no partition carries APP's label and that the established registry holds none of its keys.
  - **`--identity-source SOURCE`** (with optional **`--identity-source-partition LABEL`**) compares the 96-byte identity file `/identity/_main.id` in this image with the one in SOURCE, the authoritative image (`P1`), byte for byte ([#49](https://github.com/skwid138/cardputer-lab/issues/49)). It adds the check `identity_matches_source`.
    - **In this image** the file is read from the `--resident`, or else from the image's only SPIFFS partition. **In SOURCE** it is read from `--identity-source-partition`, or else from SOURCE's only SPIFFS partition. A layout with several SPIFFS partitions and no label is ambiguous and fails.
    - **It fails closed** unless every step is established on both sides:
      - SOURCE's partition table parses and is valid, by the same strict reading;
      - exactly one SPIFFS-subtype partition is selected, and a label given for it names no other partition;
      - it is a readable SPIFFS volume with valid magic, no volume problems, and no block that SPIFFS would erase at mount (the one wrong-magic block it tolerates);
      - it holds exactly one identity file, undamaged and exactly 96 bytes.
      - Anything else fails with a detail naming the step, and `equal` is `null`.
    - **It reports only allow-listed metadata** in `identity_source`: `partition`, `present`, `size`, the same three with `source_` for SOURCE, and `equal` (`true`, `false`, or `null` when it couldn't be compared). It never prints, logs or writes the identity's bytes or any digest or encoding of them. Its tests scan stdout, stderr and the JSON (also re-serialised compactly) for every 8-byte window of each test identity as hex, Python bytes repr and integer lists, for base64 runs at every alignment, and for SHA-256/SHA-512/SHA-1/MD5/BLAKE2b digests of the file and of its parts. They also check that the internal records' reprs hold no bytes, and that nothing is written.
    - It is read-only, like every `verify` option. An unreadable SOURCE file, or SOURCE being the very file being verified (which would always pass), is a usage error (exit 2). A different file with the same contents is compared normally, e.g. a full restore read against `P1`.

### Single app-slot writes

These are the host-side, read-only checks behind `fgate` and `fcheck` in [`tools/recovery`](../recovery/recovery.sh) ([#48](https://github.com/skwid138/cardputer-lab/issues/48)). They work on files only.

```sh
uv run cardlab slot plan PREWRITE --label meshco --subtype ota_0 --offset 0x170000 --size 0x170000 --artifact FW.bin --artifact-sha256 DIGEST
uv run cardlab slot verify-write PREWRITE POSTWRITE --label meshco --subtype ota_0 --offset 0x170000 --size 0x170000 --artifact FW.bin --artifact-sha256 DIGEST
```

The example targets MeshCore's slot in the rehearsal device's Launcher layout: `meshco` (app, `ota_0`, 0x170000 at 0x170000; [rehearsal record](../../docs/research/m5launcher-rehearsal-attempt-1.md#what-the-device-read-shows-hw)). `app0` there is Launcher's own `test` partition at 0x10000. Take the four values from the pre-write read's `cardlab table show`, never from this example.

- **`slot plan`** passes only when:
  - `PREWRITE` is a complete 8 MiB read with a valid partition table, by the shared strict reading (`partition_table_valid`; this replaces the earlier separate `partition_table_ends_after_md5` check);
  - exactly one partition has the label, and it is an app partition with exactly that subtype, offset and size. A label two OTA apps share is valid in the table but is never a target;
  - the artifact has that SHA-256 and is exactly one valid ESP32-S3 app image: checksum and appended SHA-256 valid, an app description, no trailing bytes. So a bootloader, a merged full-flash image or a truncated download fails;
  - the range the write really erases (the artifact rounded up to whole 4 KiB sectors, as esptool erases) starts at the slot, ends inside it, and touches neither the bootloader and partition-table area nor any other partition.
  - Its report gives the write's `offset`, `length` and `erase_end`, and the pre-write read's SHA-256.
- **`slot verify-write`** recomputes the plan, then passes only when `POSTWRITE` holds exactly the artifact at the slot, `0xFF` for the rest of the erased sectors, and `PREWRITE`'s bytes everywhere else. A failing region names its first differing address, never the bytes.
- These protect the flashing operation, not what the installed firmware does when it runs.

### One-time sanitation of reclaimed flash

These are the host-side, read-only checks behind `egate` and `echeck` in [`tools/recovery`](../recovery/recovery.sh) ([#50](https://github.com/skwid138/cardputer-lab/issues/50), owner decision B6). They work on files only.

```sh
uv run cardlab region plan SOURCE PREERASE --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-app bitpir --guest-artifact FIRMWARE.bin --guest-artifact-sha256 DIGEST
uv run cardlab region verify-erase SOURCE PREERASE POSTERASE --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-app bitpir --guest-artifact FIRMWARE.bin --guest-artifact-sha256 DIGEST
```

- **Reclaimed** bytes are those that `SOURCE` (the verified standalone image, `P1`) kept in one of its data partitions (MeshCore's node data in `spiffs`, the core dump) and that `PREERASE` (a verified full read of the Launcher layout) gives to the guest's new data partition or leaves unallocated. Launcher erases neither, so without an erase they keep what the standalone layout left there (in the rehearsal, block headers of MeshCore's old SPIFFS volume).
- **The checks read the flash as it is (observable state), not its history.** A sector erased and programmed again can look exactly like one never touched. **That the guest has not used its storage since its install is a prerequisite the controlled procedure establishes** (the guest powered off at its first screen, the device untouched since the pre-erase read); the guest-signature and consistency checks below only support it.
- **`region plan`** passes only when:
  - both are complete 8 MiB reads with valid partition tables (MD5, Launcher's layout rules, nothing hidden after the MD5 entry);
  - `SOURCE` is a standalone layout: exactly one SPIFFS-subtype partition, and otherwise only app partitions and `nvs`, `otadata`, `phy` and `coredump` (`source_partitions_expected`). Another filesystem or partition type would be neither reclaimed nor verified, so it fails;
  - `PREERASE` holds exactly the stated resident and guest data partition (both `data/spiffs`, the stated sizes, the resident the first and lowest-offset SPIFFS entry as MeshCore mounts it, the guest above it), and otherwise only app partitions and `nvs`, `otadata`, `phy` and `coredump`. Any other partition fails;
  - the guest data partition shows no filesystem signature (`guest_has_no_filesystem_signature`): `erased` or `unformatted`, as `image verify --guest` classifies it;
  - there is a reclaimed range, and every range is 4 KiB aligned and touches neither the bootloader and partition-table area nor any partition but the guest data partition (the same rule as `slot plan`);
  - **every sector in the ranges is consistent with `SOURCE`'s bytes, partly or wholly erased** (`reclaimed_bytes_consistent_with_source`: every bit set in the source is still set). Most data written there in a way the signatures miss fails here, but not all: a sector erased and programmed again only with bits the source had clear passes;
  - **the source data `PREERASE` keeps is positively verified:**
    - every stretch of a source data partition that a partition other than the guest data partition keeps (`retained`) lies in the stated guest app partition (`retained_source_data_only_in_guest_app`). The one exception is the source's own `nvs`, `otadata` or `phy` partition kept in place as the very same partition (type, subtype, offset and size), listed as `kept_in_place`: those are the destination's own system partitions, neither erased nor verified here. A kept core dump fails;
    - the guest app partition starts with exactly the app that Launcher 3.0.0 installs from the pinned artifact (`guest_app_holds_artifact`): the artifact has the stated SHA-256, Launcher would install it (`launcher.install_plan`: a merged image's app entry, or an app-only image), and its app is one valid ESP32-S3 app image (the `slot plan` checks, as `guest_artifact_*`) whose sectors fit the partition;
    - every byte of those stretches past the app's end is `0xFF` (`retained_source_data_erased_past_artifact`). Launcher erases exactly the 4 KiB sectors an install writes, so the rest of the app's last sector is erased padding, while a slot tail past it keeps whatever it held, such as old node pages (whether or not their SPIFFS magic survived). The plan refuses those rather than claim they are gone.
  - Its report lists each reclaimed stretch (`offset`, `length`, the source partition's label, the destination role), the merged erase ranges (`offset`, `length`, `end`, inclusive `last`), the SHA-256 of both reads and the artifact, the guest app partition, the artifact's install (`format`, `app_offset`, `app_size`), the `retained` and `kept_in_place` stretches, and the **block roles** found in each erase range by address: `erased`, `source-spiffs` (a block of the source's SPIFFS volume at its own position, with its pages counted as data, index, deleted or free from the lookup page), or `other` (non-erased bytes). Never contents or file names.
  - For the migration's layouts it plans one range: `0x730000`, length `0xd0000` (the guest's `spiffs`, the free space above it, and the source's `coredump` at `0x7F0000`, which the Launcher layout leaves unallocated). `bitpir` (0x350000, 0x3E0000) keeps the source's `spiffs` from 0x670000 to 0x72FFFF; Bit Pirate v1.8's app (0x3DF920 bytes from its pinned merged image) covers it up to 0x72F920, and the rest is the erased padding of its last sector.
- **`region verify-erase`** recomputes the plan, then passes only when `POSTERASE` is `0xFF` in every planned range and equal to `PREERASE` everywhere else. A failing region names its first differing address, never the bytes. An erase that was interrupted, stopped short, ran one sector too far or changed anything else fails.
- **Limits.** This removes stale data from reclaimed flash once, for this supported model: every source data byte is reclaimed (erased), kept under one verified guest app, or part of the source's `nvs`, `otadata` or `phy` kept in place, which this step neither erases nor verifies (for the migration: `nvs` and `otadata`, which the destination uses as its own). It does not detect arbitrary deleted data, and it is not isolation between firmware: any firmware can still read, erase or format any partition. Another firmware or layout (source data under a partition other than the guest app, or an app slot whose tail keeps source data) fails closed; supporting it would be a future extension (for example, erasing the tail of a verified app slot as part of the planned range).

### Firmware library commands (#6)

The firmware manifest, [`manifests/firmware.toml`](../../manifests/firmware.toml), is the declarative part of the firmware library. Three kinds of state stay apart:
- **Declarations, in Git:** each firmware's pinned release binary (repository, tag, commit, asset, URL, size, SHA-256 and the upstream digest), license, chip and format, its SD destination, what Launcher 3.0.0 creates when it installs it, what it mounts at runtime, and its assessment. Also the resident layout guests are assessed against.
- **Reproducible artifacts, in a git-ignored cache:** `.cache/firmware/<id>/<version>/<asset>`, accepted only when size and SHA-256 match and the file is a sound image: a merged image's embedded partition table is structurally valid, and the app Launcher would install passes its checksum, and its appended SHA-256 when it has one, and lies wholly inside its declared partition and the bytes Launcher installs (padding and data payloads after it don't count). A pinned digest proves only that the bytes are the ones pinned. Nothing below the cache directory is read or written through a symlink: a symlinked or non-directory `<id>` or `<version>` directory, or a symlinked artifact, is a `mismatch` and left alone. The cache directory itself may be a symlink, say to another disk.
- **Mutable state** (identities, configs, app data): never read or written here. The manifest is not a backup.

**Each guest is rated under the [firmware catalog](../../docs/ecosystem/firmware-compatibility.md#classes-and-validation-levels)'s policy A2**, in its `[firmware.assessment]`, and three things stay separate:
- **`class`**, the compatibility class of the exact pinned asset: `compatible`, `compatible-with-conditions`, `held-out`, `incompatible` or `unassessed`. A `compatible-with-conditions` guest lists its **`conditions`**, word for word as the catalog's row names them. `held-out` is a runtime-unverified candidate: nothing found makes it incompatible, but whether it works as a guest at all is open until a first run in a disposable test configuration, so it stays outside the daily-use library.
- **`validation`**, the level that class has reached: `source-assessed`, `binary-inspected` or `hardware-validated` (`none` for an unassessed guest). A class is a desk-research finding until it is hardware-validated.
- **`[[firmware.hardware]]` records**, each with its layout, date, `scope`, `not_validated` items and open issues. `hardware-validated` means a passed record in the manifest's layout, and only within that record's scope.

The launcher and the resident have no class: the layout defines their roles. **The daily-use library** is the guests classed `compatible` or `compatible-with-conditions`, at their pinned assets. Nothing else admits a guest: not a download, a cached file or a hardware record. `sd = true` selects guests from the library for the SD card.

```sh
uv run cardlab fw list
uv run cardlab fw fetch
uv run cardlab fw fetch bit-pirate
uv run cardlab fw inspect /path/to/firmware.bin
uv run cardlab fw check bit-pirate
uv run cardlab fw check bruce --resident-label spiffs
```

- **`fw list`** prints every entry with its role (launcher, resident or guest), SD path, `assessment` (class, conditions, validation level, summary and sources), `daily_use_library` (`true` or `false` for a guest, `null` for the launcher and the resident), hardware validation records, and cache state (`missing`, `verified`, `mismatch`, or `invalid`: the pinned bytes, but not a sound image). It fails if a cached file is not the pinned one (`cache_has_no_mismatched_artifacts`) or is invalid (`cache_has_no_invalid_artifacts`, which names the problem: the pin itself needs review).
- **`fw fetch [ID[@VERSION] ...]`** downloads into the cache.
  - **With no names, it fetches Launcher, the resident and the daily-use library.** The other guests are listed under `not_fetched_by_default`.
  - **A named firmware is fetched whatever its class.** Held-out, incompatible and unassessed firmware may be downloaded for research, to explore in a [disposable test configuration](../../docs/ecosystem/firmware-compatibility.md#classes-and-validation-levels); no override flag is needed.
  - **Downloading never admits a firmware to the daily-use library.** Each artifact reports its `class` and `daily_use_library`, the report states this in `admission`, and a held-out, incompatible or unassessed firmware gets a note (class and validation level) saying a download is for research only.
  - Every download, whatever its class, goes to a temporary file and is kept only if its size and SHA-256 match.
    - Wrong bytes, or more than the pinned size, are deleted and fail (exit 1).
    - The pinned bytes that aren't a sound image are deleted too, as `invalid` (exit 1): fetching again brings the same bytes.
    - A cache on a filesystem without hard links (FAT, exFAT, some network shares) can't publish: `publish-failed` (exit 1), nothing kept.
    - A network or HTTP error, a short transfer, a dropped connection or a local write error deletes the partial file and exits 5 (worth retrying).
  - Redirects are followed, but never from https to plain http (except to a loopback host).
  - A cached file is verified, never overwritten; a mismatched or invalid one is left for you to inspect. That holds for a file that appears while the download runs, too: a verified download is published with a hard link, which never replaces an existing name, and the file that got there first is judged like any cached file. The cache must therefore be on a filesystem with hard links. `--dry-run` downloads nothing.
- **`fw inspect FILE...`** reads bytes only and reports:
  - merged or app-only, the embedded partition table, chip and app description;
  - what Launcher 3.0.0 would install: app size and slot, data partitions with their sizes, payload copies, and apps a multi-app image would drop;
  - the manifest entry with the same SHA-256, if any.
  - It fails for a file that isn't an installable ESP32-S3 image, and for a merged image whose embedded partition table isn't structurally valid (`partition_table_valid`: an MD5 entry that matches and no structural problem, the strict reading `image verify` applies to a flash image's table).
  - `app_image_valid` also requires the whole parsed app to lie inside its declared partition and the bytes Launcher would install, so a checksum that holds only by reading into the next partition fails.
  - Whether the input is sound and what Launcher would attempt stay separate: `launcher_install` is reported even when the table or app is invalid.
- **`fw check ID[@VERSION] ...`** assesses installing those guests, in order, beside the resident layout. It fails unless:
  - each guest is in the daily-use library (`<id>@<version>_in_daily_use_library`: class `compatible` or `compatible-with-conditions`, printed with its validation level). A held-out, incompatible or unassessed guest fails, with a note to explore it only in a disposable test configuration. Each admitted guest's conditions are listed in the report's `conditions` and printed as `CONDITION` lines;
  - only one guest is named (`one_guest_at_a_time`, added when several are). Each class was rated with that guest as the only one, and doesn't carry over to two guests at once, so a combination is unassessed. The other checks still run, so the report still shows fit and collisions;
  - Launcher 3.0.0 would place each guest without its layout menu;
  - the resident still mounts its own data partition (`mcdata`, the first SPIFFS-subtype partition);
  - no guest's install declares the resident's data label. Launcher adopts an existing partition with that label, without erasing it and possibly copying the image's payload into it, whatever the guest mounts later (`adoptions` in the report, with `payload_copied` when the artifact is cached);
  - no partition is mounted by two firmwares (a **storage collision**). A guest that mounts the first SPIFFS partition (no label) collides with the resident; two guests on `spiffs` collide with each other. Each collision is reported as `formats` (different filesystems with format-on-fail) or `shares`;
  - a cached artifact matches the declared install requirements (format, chip, app slot, data partitions). An uncached one is noted, not assumed; **`--require-artifacts`** makes it fail instead.
  - A mount that finds no partition is noted.
  - **`--resident-label LABEL`** is a what-if: the resident's data partition carries that label instead. `spiffs` reproduces rehearsal attempt 1, where the rename was never written and Bit Pirate shared MeshCore's partition.
- **`fw check` is not hardware validation.** Its result rests on the manifest's classes plus an emulation of Launcher's install code (the report's `basis`). Hardware validation records come from the manifest, with their layout, scope, date and open issues, and are reported beside it. They are never inferred. The notes say what the records in the assessed layout show: hardware-validated only within the recorded scope, a partial or failed record, or none.

Manifest rules, enforced on every load (an invalid manifest exits 2, listing every problem):
- unknown or missing fields, malformed digests, commits, sizes or dates;
- an `upstream_digest` that disagrees with the pinned `sha256`;
- a URL that isn't https (http only to a loopback host), or doesn't end in the asset name;
- ids, versions and assets that aren't plain path components (no `/`, no `..`), and ids or versions ending in a dot, which FAT would drop;
- a missing `mounts` key (write `mounts = []` for a firmware that mounts nothing);
- a guest without a `class` or `validation`, or with a value outside the lists above;
- `conditions` missing on a `compatible-with-conditions` guest, or present on any other class;
- `validation = "none"` on a rated guest, or any other level on an unassessed one;
- `hardware-validated` without a passed hardware record in the manifest's layout, or such a record without `hardware-validated` (records in other layouts, and partial ones, don't count);
- a failed hardware record in the manifest's layout on a `compatible` or `compatible-with-conditions` guest, or a passed one on a `held-out` guest (it answers the hold's open question): re-rate it in the catalog first;
- `class`, `validation` or `conditions` on the launcher or the resident;
- `sd = true` on a guest outside the daily-use library, or on Launcher;
- duplicate `id@version` entries or digests;
- two entries that would share a `/firmware/<id>/<version>/` directory on the case-insensitive FAT card, such as versions `v1.0` and `V1.0`;
- an install data partition with `size = "use-remaining"` and subtype `fat` (Launcher sizes FAT partitions itself; only SPIFFS and LittleFS can take the remaining space);
- a resident layout with overlaps or misalignment, or whose `resident_data` isn't one data/spiffs partition.

Updates are deliberate: a new version is a new `[[firmware]]` entry, and the previous known-working one stays. Where several versions of an id exist, name one as `id@version`. A new version or asset is unassessed until the catalog rates it.

**The manifest must agree with the catalog.** `tests/test_manifest_catalog.py` (run in CI) checks that the catalog's class and validation-level definitions are the manifest's lists, in order, and that the classes the catalog puts in the daily-use library are the manifest's. It then finds each entry's catalog row by its SHA-256 prefix and checks:
- each guest's class and validation level against the row's leading class and level;
- a `compatible-with-conditions` guest's conditions against the row's text after the class, split at `; `: word for word and in number, so a merged or split condition fails too;
- that a guest without a row is `unassessed`;
- that the resident's row says Resident, and the assessed layout names Launcher's asset;
- each entry's size, asset name, format, app slot and data partitions against the inspector's `research/firmware-catalog/results/images.json`.

The hardware-validation scope is prose, so it is cross-checked by hand. Change the catalog first (under its policy, with citations), then the manifest.

The Launcher sizing and placement rules are ported from the firmware catalog's research inspector (`research/firmware-catalog/inspect_images.py`, PR #35), which mirrors Launcher 3.0.0 (`4b06de6`) source. On 2026-12-02 `fw inspect` matched the catalog's recorded results for all 33 of its release images, and placement matched all 66 of its first- and later-guest outcomes.

### SD library commands (#7)

The SD card's firmware library is `/firmware/<id>/<version>/<asset>` for manifest entries, the layout the migration guide's Stage 0 created. These commands only read the directory they are given: a mounted card or a staging directory. They never write, delete, mount, format or partition anything, and there is no apply step yet (`sd sync`, `--apply` and `--prune` are an approved direction, deferred until practical use shows the need; #7).

The card is meant to offer the resident and guests from the **daily-use library** (class `compatible` or `compatible-with-conditions`, see [Firmware library commands](#firmware-library-commands-6)). The plan never proposes anything else, and never proposes removing anything.

```sh
uv run cardlab sd status /Volumes/CARDPUTER
uv run cardlab sd plan /Volumes/CARDPUTER
uv run cardlab sd plan /path/to/staging bit-pirate
```

- **`sd status DIR`** reports each library file as `verified`, `modified`, `missing`, `not-a-file` or `ambiguous`.
  - `ambiguous`: two names that differ only in case or in trailing dots or spaces, which a FAT card would treat as one: the file's own name, or any directory above it (`/firmware`, `/firmware/<id>`, `/firmware/<id>/<version>`). Only a staging directory can hold both.
  - Only library files are opened, to hash them.
  - `missing` counts only entries with `sd = true`. Entries with `sd = false` are reported when present.
  - Each entry carries its `class` and `daily_use_library` (`null` for the launcher and the resident).
  - **`outside_daily_use_library`** names manifest entries found on the card that are `held-out`, `incompatible` or `unassessed`, with a note: Launcher can install them from the card, so if they shouldn't be offered beside the real identity, move exactly those files off by hand, with the owner's approval. This doesn't fail `status`; the card may legitimately hold them, and cardlab never deletes.
  - **`unmanaged_in_library`** names every other file under `/firmware`; **`other_versions_in_library`** is the subset at a version of a manifest firmware that the manifest doesn't list (older known-working versions, say). Unlisted versions are unassessed, so outside the daily-use library. They are reported and kept.
  - It fails on a modified, missing, non-file or ambiguous library file, and on any AppleDouble (`._*`) file. Launcher would list `._*.bin` as installers.
  - **AppleDouble cleanup is targeted and manual** (owner decision B7). Files under `/firmware` are named in `appledouble_in_library`: remove exactly those by hand, with the owner's approval. Those elsewhere sit beside Launcher's backups or application data and are only counted: review them with the owner before any change. Never run a card-wide cleanup (such as `dot_clean` on the card's root).
- **`sd plan DIR [ID[@VERSION] ...]`** is a dry run for the `sd = true` entries, or the named ones. Each path gets one action:
  - `skip`: verified;
  - `copy`: from the cache, only if the cached file is verified;
  - `conflict`: a modified file, a non-file, an ambiguous name (the file's or a directory's above it), or a file or symlink where a directory must be. Never overwritten or written through;
  - `blocked`: the artifact is missing from the cache or mismatched (`cardlab fw fetch` first), or invalid (the pinned bytes, but not a sound image: review the pin).
  - `blocked` (`selection_allowed` fails), checked before anything else: Launcher, which is flashed over USB; a guest outside the daily-use library (`held-out`, `incompatible` or `unassessed`); an entry with `sd = false`, even when named. The manifest already refuses `sd = true` on such guests.
  - `blocked` (`selection_allowed` fails) too: an artifact whose app is built for another chip than the Cardputer's ESP32-S3, judged from the verified bytes on the card, or else in the cache, the way `image verify` judges a boot app. It is never copied or kept as part of the library, even when it is already on the card. `fw fetch` still downloads and caches such a pinned file for research, and `fw check` reports the chip difference.

  Each action carries the entry's `class` and `daily_use_library`. A guest the plan keeps or copies has its conditions listed in `conditions` and printed as `CONDITION` lines: it is usable only while they hold.

  It also estimates the space needed, rounding each file up to the filesystem's block size and adding a block per new directory, and compares it with the free space. **It never plans a delete:** other versions, unmanaged files, Launcher's backups and application data stay, and any cleanup is a separate step the owner approves (done by hand for now).
- **`daily_use_readiness`**, in both reports, is a separate verdict from `passed`. A passing `sd status` means only that the library files are verified and complete, and a passing `sd plan` only that the additive copies can be made; neither means the card suits daily use.
  - `not-ready` lists its `blockers`: library files that aren't verified (for a plan, those its copies don't fix), held-out, incompatible or unassessed manifest firmware, library files whose app is built for another chip, versions the manifest doesn't list, unknown files under `/firmware`, AppleDouble files, and `.bin` files outside `/firmware` that Launcher may offer (`bin_files_outside_library`: unknown places and Launcher's `/downloads`, counted but never named; `/bkp` backups and `/meshcore` data don't count).
  - `needs-owner-review` means cardlab found nothing against daily use. It never says `ready`: FAT32/MBR, Spotlight, other files and the firmware's behaviour on the device aren't checked, and **the owner reviews daily-use readiness before any real migration**.
  - It is printed as a `READINESS` line, and doesn't change the exit code. Nothing is deleted or planned away to reach it: any removal is a separate, owner-approved step.
- **Everything else is preserved and never opened:**
  - Launcher's files (`/config.conf*`, `/bkp/**`, `/downloads/**`, `/Launcher_error.log`);
  - zbruceli MeshCore's (`/meshcore/**`, its wardrive logs);
  - filesystem and macOS metadata (`.Spotlight-V100`, `.fseventsd`, `.Trashes`, `.metadata_never_index`, `.DS_Store`). Those directories, at the card's root, are listed but never entered, so the files inside them aren't counted; macOS refuses a card's `.Spotlight-V100` to a process without Full Disk Access. Any other directory that can't be read stops the scan with an error;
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

Per-file digests are computed for `compare` but never printed: a digest of a low-entropy file, such as prefs holding a PIN, could confirm a guess. `verify --identity-source` compares the identity file's bytes in memory and computes no digest at all.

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

## Fixed-slot lifecycle files ([#9](https://github.com/skwid138/cardputer-lab/issues/9))

Read-only helpers for the Launcher fork's managed fixed-slot lifecycle (`skwid138/Launcher` `09a0674`; `parseManifest`,
its helpers and `loadManifest` are unchanged up to the core branch at `791c63e`). Mirrors of the fork's formats, not the
fork's code; synthetic or sanitised files only.

```sh
uv run cardlab pkg manifest /path/to/firmware.bin --app-id fixture-a --version 0.1.0 --format fixture-lfs-1 --declaration /path/to/declaration.json --output /path/to/new/manifest.json
uv run cardlab pkg check /path/to/manifest.json --declaration /path/to/declaration.json --image /path/to/firmware.bin --dir-name fixture-a
uv run cardlab lcrec decode /path/to/lcrec-region.bin
```

- **`pkg manifest`** builds the package manifest for a guest in the managed data partition's shape (`spiffs`, LittleFS,
  `0x70000`): size and SHA-256 from the image, admission flags from a **required admission declaration**. A binary's
  size and header can't show where it keeps state, or whether it writes flash outside its data partition, uses NVS or
  updates itself, so the tool never assumes those claims: without `--declaration` it is a usage error (exit 2), and a
  declaration that is incomplete, ambiguous or made for another app or image generates nothing (exit 1). Only an
  admitted guest gets a manifest (`fs_only` true; `nvs_state`, `raw_flash`, `self_update` false). It also refuses an image
  that is not an ESP32-S3 image or does not fit the `0x3E0000` app slot, any field `parseManifest` would refuse, and a
  `--name` or `--version` that is not UTF-8 text.
  The same inputs always give the same bytes; the report carries the declaration's SHA-256 and `basis`. `--output`
  writes a new file and never overwrites.

  The declaration is a JSON object with exactly these keys, none repeated, unknown keys refused:

  ```json
  {
    "schema": 1,
    "app_id": "fixture-a",
    "image_sha256": "<the image's SHA-256, 64 lowercase hex digits>",
    "admission": {"fs_only": true, "nvs_state": false, "raw_flash": false, "self_update": false},
    "basis": "what the claims rest on: a source review at a revision, a desk check of a release, ..."
  }
  ```

  Each claim must be a JSON boolean. Bind a declaration to one image: a rebuild with another digest needs a new
  declaration, made by someone who checked that the claims still hold. The fixtures' own declarations are in
  [`fixtures/synthetic-guests/declarations/`](../../fixtures/synthetic-guests/declarations/).

  **What a declaration establishes.** cardlab checks a declaration's form and its binding to one app id and one image,
  never whether its claims are true: a claim covers what its `basis` says it covers.

  **What the claims cover.** The four claims describe **application persistence** only: the state the guest's own code,
  and the libraries it links, keep and write. `fs_only: true`: all of it is in the declared data partition, and every
  filesystem mount resolves to that partition by its label. `nvs_state: false`: none of it is in NVS. `raw_flash: false`:
  that code writes or erases no flash outside the data partition. `self_update: false`: it never changes an app image or
  the boot selection. A library's own writes (an NVS hint, a calibration save) count as the guest's.

  The **platform runtime's own writes** are outside the claims. The policy: they are admitted only one by one, as listed
  here for a pinned runtime, and only for a guest built on that runtime, which its declaration's `basis` names. There is
  no general exemption for NVS erasure or raw flash: a runtime write not listed here, a runtime not listed here, or
  anything unknown is not admitted. **Nothing checks this policy yet.** It binds whoever writes and reviews a
  declaration: cardlab checks only that `basis` is non-empty text, so `pkg check` passes a declaration whose basis names
  no listed runtime, and the device reads only the four claims. A mechanical check (for example, comparing the image's
  ESP-IDF version with the listed runtimes) is not decided yet.
  Listed so far, one runtime: Arduino-ESP32 4.0.0 on the Launcher `launcher_v4` libraries `20261201-132518` (ESP-IDF
  v6.1.1, `051e4c4eb2`), ESP32-S3. Line numbers are in the Arduino core's `cores/esp32/esp32-hal-misc.c`, the libraries'
  `esp32s3/sdkconfig` and ESP-IDF at that commit; all [V] at source level, none hardware-validated yet:

  - **R1, NVS initialisation, every boot** (`initArduino` calls `nvs_flash_init`, `esp32-hal-misc.c:335`). Writes in
    `nvs` only: a first page on an empty partition, and repairs after a power cut (finishing a page move, dropping a
    duplicate item or orphaned blob data) (`nvs_pagemanager.cpp:48-49, 60-125`, `nvs_storage.cpp:236, 239`).
  - **R2, erasing the whole `nvs` partition**, then initialising again, when initialisation returns
    `ESP_ERR_NVS_NO_FREE_PAGES` (no free page left, `nvs_pagemanager.cpp:130-133`) or `ESP_ERR_NVS_NEW_VERSION_FOUND` (a
    page in a newer format than `0xfe`, `nvs_page.cpp:72-73`) (`esp32-hal-misc.c:336-350`). That loses every NVS
    namespace on the device: Launcher's app registry and managed bond ownership, and the resident's NVS-held state.
    Launcher and other Arduino firmware run the same initialisation.
  - **R3, otadata mark-valid** (`esp_ota_mark_app_valid_cancel_rollback`; mark invalid and reboot if `verifyOta()`
    fails) when the running app is `PENDING_VERIFY` (`esp32-hal-misc.c:318-331`; `CONFIG_APP_ROLLBACK_ENABLE=y`). Not
    reached for a guest Launcher launches: Launcher writes the guest's otadata entry as `ESP_OTA_IMG_UNDEFINED` (fork
    `src/partition_table_model.cpp`, `launcherBootAppByLabel`).
  - **R4, a core dump on a panic**, to the `coredump` partition only (`CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=y`;
    `core_dump_flash.c:54-56`).

  Writes the runtime makes only when the guest's code starts a subsystem are the guest's own, so they are claims, not
  runtime writes: PHY calibration data in NVS when it starts the radio (`CONFIG_ESP_PHY_CALIBRATION_AND_DATA_STORAGE=y`,
  `phy_init.c:948-968`), Wi-Fi settings in NVS when it starts Wi-Fi (`CONFIG_ESP_WIFI_NVS_ENABLED=y`). Bluetooth is not
  compiled into these libraries. **Partition choice** is part of `fs_only`: `SPIFFS.begin()` with no label mounts the
  first SPIFFS-subtype data partition (`SPIFFS.h:25`, IDF `esp_spiffs.c:157-160`), which on the managed table is the
  resident's `mcdata`, not the guest's `spiffs`; `LittleFS.begin()` defaults to the label `spiffs` (`LittleFS.h:29`).
  A guest whose mount doesn't resolve to its declared label doesn't satisfy `fs_only`.

  A hardware run digests `nvs`, `otadata` and `coredump` around every guest boot and accounts for each change against
  R1-R4. See also the [fixtures' Limitations](../../fixtures/synthetic-guests/README.md#limitations).
- **`pkg check`** applies the same rules to an existing manifest (unknown keys, the 1 KiB loader buffer, admission, the
  data shape) and optionally its image. It refuses what the fork's `loadManifest` refuses, and also repeated keys, text
  that is not UTF-8, a NUL in a string, JSON beyond RFC 8259 and trailing content. Fork builds up to `957f73a` accept
  those; the fork's strict manifest reader (branch `feat/managed-fixed-slots-strict-manifest`) refuses them too. The
  shared corpus [`tests/vectors/manifest-corpus/`](tests/vectors/manifest-corpus/), a byte-identical copy of the fork's
  `test/host/lifecycle/manifest-corpus/`, pins the same verdict from both readers on 128 cases; its README says how to
  re-sync the copies. Keep cardlab this strict: never loosen it to match a fork build. A manifest passes only with
  `--declaration`: a
  declaration that `pkg manifest` would accept for the manifest's app id and image SHA-256, declaring exactly the
  manifest's claims (`declared: true` in the report, with the declaration's SHA-256 and `basis`). Without one it fails.
  Otherwise a hand-made manifest, or one edited after a rebuild (new digest, old claims), would pass as if generated: the
  fork's schema has no room to carry its declaration. With `--image`, the image, the manifest and the declaration are tied by one digest. As in the fork, the
  app id must equal the package directory's name: by default the directory the manifest is in, or `--dir-name` (the
  report's `dir_name`). It also refuses a repeated key. ArduinoJson 7.4.3 takes the last copy, so
  `"nvs_state": true, "nvs_state": false` is admitted by fork builds before the strict reader (checked with the fork's
  own `parseManifest`). The manifest is ambiguous to a reader, so `pkg check` refuses it. So is a manifest that is not
  UTF-8 text: an invalid byte, or an escaped lone surrogate such as `"\udcff"`. Fork builds before the strict reader
  accept some of these (an invalid byte in `name`, `"v\udcff"` as a `version`). A NUL in any string is refused too: the
  fork reads strings only up to it, so it would show less than cardlab read. The size limit counts the file's bytes.
  In both commands' reports, `passed` is the verdict;
  `claims_admitted` says only that the four claims are the values the managed slot admits, and can be true in a report
  that fails (another image, no declaration).
- **`lcrec decode`** reads a dump of the record region (at least eight 4 KiB sectors) and classifies it as
  `RecordStore::load` does: `ok`, `blank`, `corrupt`, `ambiguous` or `foreign`, with each ring sector's state, the record
  in force (operation, owner, marks) and each app's latest generation. **Fails closed**: an unknown version, a bad
  length or hash, a bad field or trailing bytes make a copy invalid; only `ok` and `blank` exit 0. Note the fork's own
  reading that a single bad sector 0 is a cut first write and reads `blank`. Vectors in `tests/vectors/lcrec/` come from
  the fork's own encoder (`gen_vectors.cpp`, fork `09a0674`, `RecordStore` on its `FakeFlash`) and carry the fork's
  `load()` verdict, which the decoder must reproduce. The layout fingerprint equals the one pinned in the fork's
  `test_lifecycle.cpp`. `--require ok` makes a procedure strict: exit 1 unless the region is `ok` with no operation pending and no slot or data in flux (`pending_operation` in the report), so a blank or wiped region fails. Never point it at a real device read.
