# Cardputer Lab

An engineering lab for one M5Stack Cardputer ADV with a Cap LoRa-1262. It covers firmware management and recovery, the firmware ecosystem, radio and hardware diagnostics, and original applications. Above all, it avoids losing the device's MeshCore identity.

This file is the domain glossary. Status lives in [README.md](README.md), approved work in GitHub issues, and decisions in [docs/adr/](docs/adr/).

## Language

### Devices

**Cardputer**:
The lab's M5Stack Cardputer ADV (ESP32-S3FN8, 8 MB flash, no PSRAM).
_Avoid_: "original Cardputer" (a different, earlier model), handheld

**Cap**:
The Cap LoRa-1262 module (SX1262 radio plus GNSS) attached to the Cardputer's EXT header.
_Avoid_: hat, shield, LoRa module

**Peer node**:
The owner's Heltec T114 (nRF52840) MeshCore node, used as the other end of every identity check.
_Avoid_: T114 procedures borrowed from ESP32 (they do not apply)

### Firmware

**zbruceli MeshCore**:
`zbruceli/meshcore_cardputer`, a MeshCore firmware for the Cardputer that works from its own keyboard and screen as well as with the MeshCore companion app.
_Avoid_: "Bruce's MeshCore", "Bruce" (see Flagged ambiguities)

**Bruce**:
The BruceDevs multi-tool security firmware. It is unrelated to zbruceli MeshCore.

**MeshCore**:
The LoRa mesh protocol and firmware family that the Cardputer and the peer node use to talk to each other.
_Avoid_: Meshtastic (a different, non-interoperable mesh)

**Launcher**:
`bmorcelli/Launcher` (M5Launcher), the on-device manager that installs firmwares from SD into flash and switches between them.
_Avoid_: bootloader (Launcher ships one, but is not one), LauncherHub (its online catalog), M5Burner (M5Stack's desktop flasher)

**Resident**:
The firmware that stays installed under Launcher and keeps its own data partition while guests come and go; today zbruceli MeshCore with `mcdata`.
_Avoid_: host, main app

**Guest**:
A firmware installed next to the resident in a Launcher app slot and swapped in and out from SD.
_Avoid_: guest environment (the staged app-plus-data design in the B8 research), app (too vague)

**Compatibility class**:
How one exact guest release asset behaves beside the resident (compatible, compatible with conditions, incompatible or unassessed), always stated with how far it was validated; the firmware catalog defines both scales.
_Avoid_: safe, unsafe (they hide what was checked)

**Protected state**:
What a guest must not change unexpectedly: app binaries, partition tables, identities, persistent app data, Launcher's registry and configuration, the shared NVS, SD-backed app state and correct boot behaviour.
_Avoid_: protected assets (the narrower earlier list)

**Daily-use library**:
The guests admitted for everyday use beside the real identity: those classed compatible or compatible with conditions, at their exact assets.
_Avoid_: approved list, safe list

**Disposable test configuration**:
A device and SD state whose loss is acceptable (no real identity or daily-use data, a verified full-flash image to restore) in which unassessed or incompatible firmware may be explored.
_Avoid_: sandbox (it confines nothing)

**Release binary**:
A firmware file published by its upstream project, identified by version and digest.
_Avoid_: firmware dump, a download of unknown origin (M5Burner/LauncherHub entries are sometimes dumps)

**Build recipe**:
A pinned JSON description of one lab firmware build: upstream base, ordered independent contribution patches, expected source tree, toolchain pins, build flags and version base.
_Avoid_: build script (the script executes a recipe), integration branch

**Recipe digest**:
The SHA-256 of a build recipe's canonical form; its first 8 hex digits identify the build in its lab version.

**Deployment candidate**:
A lab build from a **Build recipe** whose source tree was reconstructed from its verified commits and conflict resolution and that passed every build-time check, including cardlab's slot plan for its target slot; only such a build is written to the device for validation or use.
_Avoid_: release; a legacy build (experimental evidence, never a deployment candidate)

**Lab version**:
The on-screen version of a lab build, `<upstream version>-lab.<n>+<short recipe digest>`, for example `0.5.0-lab.1+8f9fc03b`.
_Avoid_: release (lab builds are not upstream releases)

### Identity and data

**Identity**:
A MeshCore node's Ed25519 key pair; its public key is the node's address on the mesh.
_Avoid_: account, profile, node name

**Node name**:
The human-readable label a node advertises. It is not the identity.

**Node data**:
Everything a MeshCore node stores: identity, contacts, channel secrets, preferences and messages.
_Avoid_: settings, config

**Data partition**:
A flash region holding a filesystem (SPIFFS, LittleFS or FAT) that a firmware mounts at boot, found either by its label or as the first partition of its subtype.
_Avoid_: "the spiffs" (ambiguous between label and filesystem)

**Storage collision**:
Two firmwares mounting the same data partition, so that one formats or corrupts the other's data.
_Avoid_: conflict (too vague)

### Backups and recovery

**Flash image**:
A byte-for-byte copy of the Cardputer's entire 8 MiB flash, valid only for the device it was read from.
_Avoid_: dump (as a noun), firmware, backup (unqualified)

**Config export**:
A file of selected settings exported by a MeshCore app or firmware; zbruceli MeshCore compiles key export out, so it is not expected to hold the private key.
_Avoid_: backup (unqualified)

**Partition image**:
A copy of a single partition, cut from a flash image or read from the device.

**Device MAC**:
The Cardputer's factory MAC address, recorded with every flash image to prove which device it belongs to.

**Restore**:
Writing a flash image or partition image back to the same device it came from, after the device MAC matches.
_Avoid_: reflash (implies a release binary)

**Rollback image**:
The verified flash image a full restore would write if something went wrong now: for the real migration, the fresh read taken just before it; afterwards, once bound, an operational recovery point.
_Avoid_: backup (unqualified), the latest read (a checkpoint read is not automatically one)

**Operational recovery point**:
A fresh verified flash image of the migrated configuration, with every difference from the last accepted read explained, that can be bound as the rollback image.
_Avoid_: the final read (a migration's final read is evidence, not a recovery point)

**Recovery session**:
The private record binding the rollback image to its device, phase and layout context, so the restore gate refuses any other source; it prevents operator mistakes and authorizes nothing.
_Avoid_: lock, authorization

**Baseline image**:
A flash image of a development unit's factory or as-found state that holds no MeshCore identity, verified in its own mode (none of its data-type partitions names MeshCore's identity file) and never accepted where a MeshCore-verified image is required.
_Avoid_: factory image (also used for a vendor's release binary), clean image

**Mixed layout**:
A Launcher layout with the resident's data partition and a guest's own data partition, today `mcdata` (SPIFFS) and `spiffs` (LittleFS).
_Avoid_: Launcher image (unqualified)

**Reclaimed region**:
Flash that the standalone layout used for data and the migration's Launcher layout gives to a guest's new data partition or leaves unallocated.
_Avoid_: sandbox, isolation (erasing it once confines nothing at run time)

**Transplant**:
Restoring a partition image into a different partition layout on the same device, for example into a Launcher-managed data partition.

**Clone**:
Placing one device's identity on another device. This is never done.

**Identity check**:
The proof that an identity survived a change: the node's public key is unchanged, direct messages are acknowledged in both directions with the peer node, and the private channel still works.

### Process

**Independent review**:
A review by someone other than the author, working in a separate context (another agent session or a person), with one assigned lens, given the same snapshot as its peers and none of their findings, which covers only that snapshot: not later commits, an integration of several branches, or the device. The reviewer's model family is recorded, not prescribed: a reviewer of the author's own family still counts.
_Avoid_: "reviewed" or "independently verified" without naming the snapshot and lens; calling a self-review, or a coordinator's re-run of the tests, an independent review

## Relationships

- A **Flash image** belongs to exactly one **Cardputer**, proven by its **Device MAC**.
- A **Flash image** contains zero or more **Data partitions**. On zbruceli MeshCore, one **Data partition** holds all **Node data**, including the **Identity**.
- A **Config export** holds part of the **Node data** and cannot replace a **Flash image** for recovery.
- **Launcher** installs one or more firmwares; two firmwares that select the same **Data partition** create a **Storage collision**.
- A **Build recipe** has exactly one **Recipe digest**, which fixes its **Lab version**.
- A **Restore** or **Transplant** is complete only after an **Identity check** with the **Peer node** passes.
- A **Recovery session** binds one **Rollback image** of one **Cardputer** for one phase; restoring any other **Flash image** needs a new, separately approved binding.
- A **Baseline image** holds no **Identity**, so its **Restore** is proven by a read taken before boot being byte-identical to it; of the gates, only the restore gate accepts a **Recovery session** binding one.
- Writing an **Identity** to any device other than its own is a **Clone**, which is forbidden.

## Example dialogue

> **Dev:** "If we install **Launcher** and then reinstall **zbruceli MeshCore** from SD, do we keep the **Identity**?"
> **Owner:** "No. **Launcher** gives it a new, smaller **Data partition**, so the firmware formats it and creates a new **Identity**. We'd **Transplant** the partition image cut from our **Flash image**, then run the **Identity check** with the **Peer node**."
> **Dev:** "And if **Bruce** is installed too?"
> **Owner:** "**Bruce** mounts LittleFS on the same label, so that's a **Storage collision**. One of them formats the other's data. Fix that before co-installing anything."

## Flagged ambiguities

- **"independent review"** was sometimes read as covering more than its snapshot: a branch's review as if it covered an integration candidate built from it, or a re-run of tests as if it were a review. Resolved: name the snapshot and lens (**Independent review**). An integration candidate needs its own check of the composition.
- **"reviewed"** (clarified 2026-12-13) was used for any review, including the author's own. A 2026-12-11 status summary said every lane of that work had reached a reviewed state; catalog PR #88 had only a self-review, which its coordinator record states. Resolved: say "self-reviewed" or name the **Independent review**; earlier records stay as written.
- **"Bruce's MeshCore"** referred to zbruceli MeshCore, which is unrelated to the **Bruce** firmware. Resolved: say **zbruceli MeshCore**.
- **"backup"** was used for a **Flash image**, a **Config export**, and Launcher's `/bkp` partition copies. Resolved: always name which one.
- **"companion"** meant two things: the MeshCore phone app/companion firmware (BLE link), and the charter's "infrastructure companion" (an offline homelab reference app). Resolved: say **MeshCore companion app**, or **infrastructure reference** for the lab app idea.
- **"safe"** rated guests in the first catalog draft, but meant only "no mechanism found in source". Resolved: give the **Compatibility class** and its validation level.
- **"firmware version"** of zbruceli MeshCore means three things: `FW_VERSION` (on screen and serial; the **Lab version** replaces it in lab builds), `FIRMWARE_VERSION` (`cardputer-v0.5.0`, reported to the MeshCore companion app; never changed) and the companion protocol version `FIRMWARE_VER_CODE` (never changed). Resolved: say **Lab version**, app-reported version or protocol version.
- **"spiffs"** is both a filesystem type and the default partition label; Launcher labels LittleFS partitions `spiffs` too. Resolved: say "label `spiffs`" or "SPIFFS filesystem" explicitly.
- **"GPS"** on zbruceli MeshCore meant three settings: the firmware's own GPS mode in `/prefs` (off, clock or location: whether the Cap's GNSS runs and whether its fixes update the stored node position), the MeshCore engine's GPS flag `gps.en` in `/prefs.json` (which this firmware never uses) and location in adverts (`gps.adv_loc`: whether the stored position is shared). Resolved: say GPS mode, the engine's GPS flag or location in adverts.
