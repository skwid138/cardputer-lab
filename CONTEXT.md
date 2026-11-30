# CONTEXT: current state of cardputer-lab

Last updated: 2026-11-30 (end of the discovery phase).

## Where things stand

- **Phase:** discovery complete. The prioritized backlog is awaiting owner approval. No GitHub issues exist yet: they are created only for approved items. No code has been written.
- **Device state (owner-reported 2026-11-30, not verified by tooling):**
  - The Cardputer ADV + Cap LoRa-1262 runs zbruceli/meshcore_cardputer v0.5.0 with an established identity, contacts and a private channel shared with a Heltec T114 MeshCore node.
  - It has **not** been migrated to M5Launcher.
  - **The owner has taken a full 8 MiB flash image** (esptool 5.7.0, single read, sha256 recorded, stored outside the repository), plus MeshCore app and config exports for both devices. The image has **not yet been verified offline** (runbook L2), and **no MAC has been recorded** for the restore gate.
  - A 16 GB microSD card is prepared and empty: MBR, FAT32, 8 KB clusters. Spotlight indexing is still enabled on it.
- **Hardware validation performed:** none. Everything in `docs/` is desk research labelled by confidence.

## Key findings (details in docs/)

1. **Identity preservation is the gating risk** ([runbook](docs/guides/meshcore-identity-backup.md)).
   - All MeshCore state is in one SPIFFS partition (`0x670000`, `0x180000`).
   - There is no key export.
   - If storage is lost, the firmware silently generates a new identity (the onboarding screen is the only sign).
   - Installing M5Launcher, the web installer's erase, factory resets, or installing Meshtastic/Bruce would all lose the identity unless it is restored from a full flash image.
2. **M5Launcher 3.0.0 is hostile to this firmware's data** (sources in the runbook).
   - It rewrites the partition table, erases NVS on install, and gives new firmwares a default 448 KB data partition. For an image with an empty data payload, that holds regardless of label (verified in `sd_functions.cpp`).
   - It shares one `spiffs` data partition across firmwares. Different filesystems on that partition (MeshCore SPIFFS vs Bruce/Meshtastic LittleFS) format each other.
   - **With a verified full image, migration becomes a reversible trial:** install Launcher, install MeshCore from SD without completing onboarding, resize `spiffs` to 0x180000, transplant the SPIFFS image, and prove the identity with the T114. The rollback is a full-image restore.
   - Coexistence with LittleFS firmwares needs a label-isolated MeshCore build.
3. **Hardware** ([reference](docs/hardware/cardputer-adv-cap-lora-1262.md)):
   - ESP32-S3FN8, 8 MB flash, no PSRAM.
   - The SD card and LoRa radio share one SPI bus.
   - The Cap uses the whole EXT header; only Grove G1/G2 stays free.
   - Cap GNSS is always powered (~33 mA).
   - The 5 V boost is always on.
   - The RF switch must be enabled through IO-expander 0x43 P0.
   - The Cap's front end covers 862–928 MHz. The kit antenna is labelled 868 MHz: a likely modest efficiency loss at 915 MHz, unlikely to cause damage.
   - TCXO voltage is inconsistent across firmwares (1.8 V vs 3.0 V) [HW].
4. **Ecosystem** ([matrix](docs/ecosystem/firmware-compatibility.md)):
   - Meshtastic has first-class ADV + Cap support but cannot talk to MeshCore.
   - ESP32 Bit Pirate is the best hardware-hacking tool.
   - Bruce 1.17 has ADV memory regressions.
   - UIFlow2 has an open unauthenticated cloud-REPL issue.
   - Most LoRa defaults are EU868.
   - M5Burner and LauncherHub publish no checksums.
5. **Toolchain recommendation** (pending approval): Arduino-ESP32 3.3.13 on the pioarduino platform `55.03.313` via PlatformIO Core 6.2.0, with M5Unified/M5GFX 0.3.1, M5Cardputer 1.2.0 and RadioLib 8.0.0. Host tooling in Python ≥ 3.12 with `uv`, standard library first, plus pytest/ruff/mypy. Native ESP-IDF only when power management or footprint demands it; Rust later, as a learning track.
6. **Infrastructure companion:** worthwhile only in a narrow form. That means an offline outage reference plus a few credential-free read-only probes (DNS comparison, NUT UPS status, an aggregated status JSON). The device does not outlast a phone; it spares it. Tailscale on ESP32 exists only as unofficial clients and is unverified on this no-PSRAM device. Shutdown features should not be built.

## Decisions

| ADR | Decision | Status |
|---|---|---|
| [0001](docs/adr/0001-public-repo-privacy-model.md) | Public-repo privacy model: `private/`, ignored binaries, sanitized examples | Accepted |

## Pending owner decisions

1. Approve or adjust the backlog and the first milestone.
2. Who verifies the existing image (L2): the owner, the agent with redacted output, or the agent only through a purpose-built redacting tool.
3. Multi-firmware ambition: MeshCore plus apps that don't touch `spiffs` under Launcher, coexistence via a label-isolated build, or a second development device.
4. Repository license.
5. RF: buy a 915 MHz RP-SMA antenna, or reuse one from another US radio if the connector matches.

## Validation status

| Artifact | Implementation | Automated checks | Hardware validation |
|---|---|---|---|
| Hardware reference | Written | n/a | Not started (see its open-questions list) |
| Identity backup runbook | Draft, independently reviewed; blocks paste-tested in zsh | n/a | **Not run as written.** The owner's own full image exists; L2 verification and MAC capture are pending |
| Owner's full flash image | Exists (single read, sha256 at rest) | n/a | Not structurally verified (L2) |
| microSD card | Formatted (MBR/FAT32), empty | n/a | Not yet tested in the device |
| Compatibility matrix | Written (snapshot 2026-11-30) | n/a | None installed |

## How to resume

1. Read [CLAUDE.md](CLAUDE.md) (working agreement), then this file, then the open GitHub issues.
2. Local working notes, if present on this machine, are in `.project-plans/`:
   - `research/00–07` (raw research with per-claim sources);
   - `discovery-summary.md` (backlog proposal).
   - They are git-ignored, so a fresh clone will not have them. The tracked docs above hold the promoted findings.
3. Before any hardware step, check the validation status above and the runbook.
