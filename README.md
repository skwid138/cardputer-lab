# cardputer-lab

An experimental engineering lab for the **M5Stack Cardputer ADV** with the **Cap LoRa-1262** (SX1262 LoRa + GNSS). It explores reproducible firmware management and recovery, the existing firmware ecosystem, hardware and radio diagnostics, and practical original applications.

This is a personal tinkering and learning project. Expect experiments, research notes and small tools rather than a product.

## Status

**The real M5Launcher migration (Stage 8) ran on 2026-12-10 and was accepted by the owner the same day** ([record](docs/research/m5launcher-stage-8-record.md)). It followed the migration rehearsal (2026-12-02) and the disposable hardware session (S1–S7, 2026-12-06 to 2026-12-07, accepted by the owner 2026-12-08). Approved work is tracked in [GitHub issues](https://github.com/skwid138/cardputer-lab/issues). The migration and its rehearsal are #5; the disposable session is [#51](https://github.com/skwid138/cardputer-lab/issues/51).

Device state (2026-12-10; the image facts are tool-verified, the rest is owner-reported). The Cardputer runs **stock M5Launcher 3.0.0 with a resident MeshCore holding the real identity, and Bit Pirate v1.8 as a guest:**

| Partition | Offset | Size | Holds |
|---|---|---|---|
| `app0` | 0x10000 | 0x150000 | Launcher 3.0.0 |
| `meshco` (app, `ota_0`) | 0x170000 | 0x170000 | The resident: the lab's MeshCore build `0.5.0-lab.1+8f9fc03b` (zbruceli v0.5.0 with fork PRs #1 and #2, combined) |
| `mcdata` (data, SPIFFS) | 0x2E0000 | 0x70000 | MeshCore's node data: the real identity, contacts, channels, messages and preferences |
| `bitpir` (app, `ota_1`) | 0x350000 | 0x3E0000 | The guest: ESP32 Bit Pirate v1.8 |
| `spiffs` (data, LittleFS) | 0x730000 | 0x70000 | The guest's data |

`nvs`, `otadata` and `coredump` keep Launcher's defaults; 0x7A0000–0x7FFFFF is unallocated and was erased in Stage 8.

- **Stage 8 validated this once, on this device, on success paths only.** Every host write and erase (8c, 8e2, 8e3, 8f) changed only its planned range. The real identity file stayed byte-identical to `P1`'s from the transplant to the final read. Bit Pirate's saved data survived three switches, a reload and the mesh test. Direct and private-channel messages with the peer node worked both ways, and the MeshCore companion app re-paired over Bluetooth with the Cap fitted.
- **The final verified read, `R4` (2026-12-10),** is the migration's evidence. The device has been used since, so its flash need not equal `R4`.
- **`P1` is still the bound rollback image:** the fresh standalone read taken just before the migration (8a). **Restoring it undoes the migration.** The device would return to standalone MeshCore, without Launcher or Bit Pirate, and lose everything MeshCore stored after `P1`. A recovery point for the migrated layout, `O1`, has a merged procedure ([#86](https://github.com/skwid138/cardputer-lab/pull/86), in the [migration guide](docs/guides/m5launcher-migration.md)) but hasn't been acquired. Its read, accounting, scratch rehearsal, live binding and gate-only run each need the owner's approval ([#76](https://github.com/skwid138/cardputer-lab/issues/76)).
- **The rehearsal passed Stages 1–7** with a disposable identity (Stages 1–2 in attempt 1; Stages 3–7 in attempt 2, from attempt 1's device state): Launcher 3.0.0 with MeshCore as the resident and Bit Pirate v1.8 as a guest with its own data partition, a `spiffsgen.py` transplant of the identity, and the rollback. See the [record](docs/research/m5launcher-rehearsal-attempt-2.md). Attempt 1 had failed at Stage 3/4 ([findings](docs/research/m5launcher-rehearsal-attempt-1.md)).
- **Fresh backup S0 (2026-12-05; the device was only read):** two full reads were identical. The image verifies, and its identity file is byte-identical to the pre-migration read's. Compared with the pre-migration read and the rehearsal's final checkpoint, only MeshCore application data differs. S0 was the disposable session's rollback image until Stage 8 bound `P1` in its place.
- Verified full flash images (the original, the pre-migration read, each rehearsal checkpoint, S0 and every Stage 8 read from `P1` to `R4`) are kept outside this repository, with the device MAC recorded.
- **microSD (2026-12-11): a 32 GB card (MBR, FAT32) is the daily-use card.** It holds the pinned firmware images, Launcher's config and its `/bkp` index, copied from the previous 16 GB card in an owner-approved migration. Every copied file matched by SHA-256, and `cardlab sd status` reported both library files `verified`, as it did on the source card. With the new card, the owner confirmed that Launcher and MeshCore work normally [HW, owner-reported] ([#7](https://github.com/skwid138/cardputer-lab/issues/7#issuecomment-7661334862)). The 16 GB card is set aside unchanged, and repurposing it needs approval. Before that, read-only inventories of the 16 GB card (2026-12-06, and 2026-12-10 before Stage 8) verified the pinned images against the manifest. An SD backup covers only the card, not flash ([#87](https://github.com/skwid138/cardputer-lab/issues/87)).

> **⚠ In the migrated layout, don't use Launcher's data actions on MeshCore's tile.**
> - Launching and switching apps as Stage 8 validated them (an app tile's Launch, or a digit key at Launcher's start screen) is fine.
> - **Without a reviewed plan, don't** use "Backup Data" or "Restore Last Data" on MeshCore's tile, and don't delete, reinstall or replace an app or edit partitions in Launcher.
> - **Why:** Launcher still links MeshCore to the partition labelled `spiffs`, which is now the guest's. That is deliberate, so that deleting an app can't erase MeshCore's `mcdata`. But a backup from MeshCore's tile would copy the guest's data, not MeshCore's, and a restore would overwrite the guest's data with whatever is filed as MeshCore's last backup, if the SD card holds one.
> - **Evidence [V source; consequence I]:** Launcher `3.0.0` source (`app_registry.cpp:542-610`) and a read-only read of Launcher's registry on Stage 8's final checkpoint. The consequences are not exercised on hardware, and not to be tested destructively. Details: the [migration guide](docs/guides/m5launcher-migration.md#rules-while-launcher-is-installed) and [#77](https://github.com/skwid138/cardputer-lab/issues/77).
> - **Launcher 3.1.0 is not the deployed 3.0.0** and isn't validated here. Never write a merged Launcher release image at 0x0 on the migrated device: it carries a stock partition table and blank NVS and otadata. 3.1.0's "Update …" menu entry can compact flash and move spiffs-subtype data such as `mcdata` [V 3.1.0 `partition_install_layout.cpp:95-110`, `139-140`; consequences I].

### Validation status

| Artifact | State | Hardware validation |
|---|---|---|
| [Hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md) | Written, sources cited | Not started (see its open questions) |
| [Identity backup runbook](docs/guides/meshcore-identity-backup.md) | Revision 2; restore gate in [`tools/recovery`](tools/recovery/recovery.sh) with bats tests; recovery session (`rbind`) binding the rollback image and its layout, checked again after the device checks; `pgate`'s migration source bound to it too ([#47](https://github.com/skwid138/cardputer-lab/issues/47)) | L1 and L2 validated (2026-11-30). **R1 full restore validated once (2026-12-02, this device):** byte-identical to the backup, identity verified on the mesh. R2 not run; R3's procedure ran once with the real identity in Stage 8 (2026-12-10). **Recovery session, first device use (2026-12-05, S0):** `rbind` bound S0 for the disposable session, and a gate-only `rgate` passed on the standalone layout, with no write. **Disposable session (2026-12-07):** standalone restores under a recovery session (S5 and S7, each read back exactly before boot) and a mixed-layout rollback (S6) ran on hardware. S6's application slots were identical before and after, so an application rollback wasn't discriminated. **Stage 8 (2026-12-10):** `rbind` bound `P1` for phase `migration`, and `rgate` (8c) and `pgate` (8f) passed on the real device before their writes. No restore has run since the migration |
| Owner's flash images | Original, the pre-migration read, every rehearsal checkpoint, S0 (2026-12-05) and every Stage 8 read (2026-12-10) (`verify-flash` matched), sha256 at rest, MAC recorded | Verified with `cardlab`; the pre-migration read was restored byte for byte (2026-12-02) |
| [M5Launcher migration guide](docs/guides/m5launcher-migration.md) | Rehearsal-corrected; gates `rgate`/`pgate` with bats tests; checkpoint reads; owner-operated gated writes. Updated 2026-12-03 for the merged gates: recovery session with a literal `RPHASE` in every `rgate` block and in 8f's `pgate` block (its source bound to the session), explicit emergency-rollback source and phase, Stage 8 identity-file comparison with `P1` ([#49](https://github.com/skwid138/cardputer-lab/issues/49)), and Launcher-layout `compare` with roles and `--expect-boot-b` ([#39](https://github.com/skwid138/cardputer-lab/issues/39)). Blocks parse-checked and run against stubbed device commands. Stage 8e3 (2026-12-04, R59.2) deploys the exact resident build that passed the disposable session's S3 into `meshco` with the single app-slot gate `fgate` and the read-only `fcheck` ([#48](https://github.com/skwid138/cardputer-lab/issues/48)), after the stock layout creation and the erase and before the identity transplant; the real migration now requires the disposable session (#51) to have passed S3 with exactly that build, S5 and S6. Stage 8 keeps the guest digest after its last intentional save (R59.4) and checks unallocated flash with `compare-unallocated` for every checkpoint pair from 8e2 on (R59.5), and Stage 0 uses `fw fetch` and `sd status`/`sd plan` instead of a card-wide `dot_clean`. Stage 8e2 erases the reclaimed flash once (owner decision B6) with the erase gate `egate` and the read-only post-erase check `echeck` ([#50](https://github.com/skwid138/cardputer-lab/issues/50)): implemented and tested, the blocks stub-run. Updated for [#76](https://github.com/skwid138/cardputer-lab/issues/76): a literal emergency-rollback phase and image, a gate-only twin with an offline session pre-check, Launcher-layout 7c–7e, and the [operational recovery point](docs/guides/m5launcher-migration.md#operational-recovery-point-o1) (O1a–O1e); stub-run only; `O1` not yet taken | **Rehearsal Stages 1–7 passed once** (Stages 3–7 in attempt 2, 2026-12-02; [record](docs/research/m5launcher-rehearsal-attempt-2.md)), before the 2026-12-03 gate changes. **Disposable session ([#51](https://github.com/skwid138/cardputer-lab/issues/51), S1–S7, disposable identities):** private owner-run scripts derived from these blocks ran `fgate`/`fcheck` (S2, S3), Launcher over a standalone image with its post-write check, `egate`/`echeck` (S5; partial validation: non-blank filesystem metadata erased and verified, not residual private file contents, not runtime isolation), the mixed-layout rollback (S6) and a standalone restore (S7) on hardware; MeshCore's radio and Bluetooth ran as a Launcher resident (S1–S3). **Updated 2026-12-08 (RT.37–RT.42):** Launcher's post-write verification, a temporary identity baseline, an interrupted-erase retry that keeps the original baseline, a first-boot comparison against the transplant, a fresh `P1` verified and accepted against S7's final read, and `coredump`-region checks. **After the owner's final review (RT.43–RT.47, RT.49):** `P1`'s automated verification, accounting review and acceptance, and owner-approved binding are separate recorded steps; crash claims stay within what the byte comparison shows; 8d's on-device steps have their own approvals; the known-file `FILE` accounting limit is accepted. **Final corrections (RT.50, RT.51):** 8a confirms its new attempt is `P1`'s newest before verifying anything, with a stop rule for a run that can't make a newer attempt; 8j generates, checks and records its accounting like 8a, from its read's recorded checkpoint, and records the agent's review only when every line is explained. These blocks are stub-run (`tools/recovery/tests/guide-stage8.bats`). **Stage 8 then ran them once on the real device (2026-12-10, accepted by the owner the same day),** through private scripts holding them verbatim with literal paths and values (owner-run writes, agent-run reads and host checks): success paths only; their failure paths are stub-tested only ([record](docs/research/m5launcher-stage-8-record.md)) |
| [`tools/cardlab`](tools/cardlab/README.md) | `image verify` (incl. `--resident`, `--guest`, `--identity-source`) / `compare` (incl. Launcher context and `--expect-boot-b`) / `extract-spiffs`, `spiffs pack`/`verify`, `table show`, `slot plan`/`verify-write`, `region plan`/`verify-erase`, `image compare-unallocated` (R59.5: flash outside every partition); the identity is judged in exactly one partition ([#44](https://github.com/skwid138/cardputer-lab/issues/44)); pytest, ruff, mypy --strict | n/a (offline tool); every rehearsal checkpoint ran through it. The options added since ([#39](https://github.com/skwid138/cardputer-lab/issues/39) context and `--expect-boot-b`, #44, #49, `slot`, `region`, `compare-unallocated`) are tested on synthetic images. On real reads: `--identity-source` passed on S0 against the pre-migration read (2026-12-05), and the disposable session's checkpoints (S1–S7) used the Launcher roles, `--identity-source`, `--expect-boot-b`, `slot`, `region` and `compare-unallocated`, and so did Stage 8's checkpoints on the real device (2026-12-10). `sd status` and `sd plan` ran read-only on the real card (2026-12-06). The first attempt stopped at macOS's protected `.Spotlight-V100` folder; the fix is [#67](https://github.com/skwid138/cardputer-lab/pull/67) |
| [MeshCore test builds](research/meshcore-builds/README.md) | Stock v0.5.0 release (control), the combined fork (fork PRs #1 + #2; fallback `0.5.0-lab.1+12750f77`) and the optimized combined fork (`-fno-exceptions`, `-ffile-prefix-map`; target `0.5.0-lab.1+8f9fc03b`), built offline 2026-12-03 from pinned recipes (C1–C3) as deployment candidates. Each has snapshotted and verified inputs, a source tree reproducible from the fork commits and a tracked conflict resolution, and cardlab image and slot checks, with sizes, digests and provenance. The target reproduces byte for byte from other build directories. Binaries are kept privately. Build-only CI (C4) runs the build tooling's tests on Linux and macOS and builds both recipes from public pinned inputs. On macOS ARM64 the target matches the recorded candidate except for the 65 bytes the PlatformIO core path changes; Linux's toolchain package gives a slightly different image. Nothing is published | **Hardware-validated on disposable data** ([#51](https://github.com/skwid138/cardputer-lab/issues/51)): the fallback passed S2 and the target `0.5.0-lab.1+8f9fc03b` passed S3 (2026-12-06), each written with `fgate`. The target is the selected deployment build. **Since Stage 8 (2026-12-10) it is the migrated device's resident, with the real identity** (LoRa and Bluetooth with the Cap fitted, 8i). That is evidence for this combined build only, never for either fork branch alone ([#29](https://github.com/skwid138/cardputer-lab/issues/29)) |
| [Synthetic guest fixtures](fixtures/synthetic-guests/README.md) | Two LittleFS guests (`fixture-a`, `fixture-b`) with self-verifying state and a state fingerprint ([#9](https://github.com/skwid138/cardputer-lab/issues/9)); host core tests (ASan/UBSan) and a Python mirror in CI; a reproducible build (582,496 B each, 2026-12-13); package manifests generated by `cardlab pkg manifest` from explicit admission declarations and accepted by the fork's own `parseManifest` (manual run) | Not started: built, never run on a device |
| [Firmware catalog](docs/ecosystem/firmware-compatibility.md) | Guest catalog 2026-12-01: 24 guest builds, each with a compatibility class and a validation level against the resident layout (owner policy A2, 2026-12-03); Launcher installs replayed on 33 pinned images ([`research/firmware-catalog`](research/firmware-catalog/README.md), CI-tested); ecosystem snapshot 2026-11-30 | In the tested layout (2026-12-02, Cap removed): Launcher 3.0.0 and MeshCore v0.5.0 as resident; Bit Pirate v1.8 install, storage persistence and profile load (one unexplained crash; radio and peripherals not validated). Stage 8 (2026-12-10): Bit Pirate v1.8's save, switches and reload beside the real identity, with the lab's MeshCore build as resident. Compatibility of these versions only, not security isolation. Every other guest is desk research |

## Read this before touching hardware

- The lab's Cardputer holds a **MeshCore identity that must be preserved**: its private key, contacts and a private channel. Flashing *anything*, including installing M5Launcher, can silently replace that identity. Follow the [identity backup runbook](docs/guides/meshcore-identity-backup.md) first. Its backup and verification steps are validated on the device, and its full restore (R1) once (2026-12-02), before the recovery session and literal `RPHASE` were added; the updated R1 block as written and the partial restores have not run on hardware. The disposable session's restores under a recovery session (S5, S6, S7) ran through private scripts derived from these guides.
- **This repository is public.** Never commit flash images, config exports, keys, GPS logs or real network details. Use `private/` (git-ignored); see [ADR-0001](docs/adr/0001-public-repo-privacy-model.md).
- **RF:** US operation is 902–928 MHz. Verify the antenna and region settings before any transmission. See the [hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md#antenna-and-us-operation).

## Documentation

| Doc | Purpose |
|---|---|
| [CONTEXT.md](CONTEXT.md) | Domain glossary: the project's terms, how they relate, and ambiguities to avoid |
| [CLAUDE.md](CLAUDE.md) | Working agreement for agents (and humans): boundaries, privacy, conventions, workflow, definition of done |
| [docs/hardware/cardputer-adv-cap-lora-1262.md](docs/hardware/cardputer-adv-cap-lora-1262.md) | Pin map, buses, power, electrical rules, open hardware questions |
| [docs/guides/meshcore-identity-backup.md](docs/guides/meshcore-identity-backup.md) | Back up, verify and restore the MeshCore identity (draft) |
| [docs/guides/m5launcher-migration.md](docs/guides/m5launcher-migration.md) | Resident MeshCore plus one guest under M5Launcher: rehearsal, rollback and migration |
| [docs/research/](docs/research/) | Migration records (rehearsal [attempt 1](docs/research/m5launcher-rehearsal-attempt-1.md) and [attempt 2](docs/research/m5launcher-rehearsal-attempt-2.md); the real migration, [Stage 8](docs/research/m5launcher-stage-8-record.md)) and labelled research findings |
| [docs/ecosystem/firmware-compatibility.md](docs/ecosystem/firmware-compatibility.md) | Firmware catalog: each guest's compatibility class and validation level beside the resident MeshCore under Launcher, and the ADV + Cap ecosystem |
| [docs/adr/](docs/adr/) | Architecture decision records |

## Repository layout

```text
README.md, CLAUDE.md, CONTEXT.md
docs/
  hardware/     # hardware reference (with source citations and confidence labels)
  guides/       # procedures: backup, recovery, flashing
  ecosystem/    # third-party firmware research summaries
  research/     # promoted research findings (labelled; not approved designs)
  adr/          # decision records
fixtures/
  synthetic-guests/  # two LittleFS test guests for the fixed-slot lifecycle (#9), their admission declarations and package manifests
manifests/
  firmware.toml # pinned firmware definitions and the resident layout (#6); binaries go in .cache/
research/
  guest-environments/  # B8 host models, reproducible results and regression checks (stdlib Python)
  firmware-catalog/    # release-image inspector that replays Launcher installs; pinned results (stdlib Python)
  meshcore-builds/     # MeshCore build recipes (C1–C3), lab versions, sizes, digests and reproducibility (#51); no binaries
tools/
  cardlab/      # offline, read-only host tooling (Python, uv)
private/        # git-ignored: backups, exports, personal configs (README only is tracked)
```

Planned: when firmware work is approved, `firmware/` (PlatformIO projects).

Local, untracked working notes live in `.project-plans/`: dated plans, the living roadmap, `research/` and `archive/`.

## Resuming after a break

1. Read this Status section, then the open GitHub issues.
2. Skim [CONTEXT.md](CONTEXT.md) for the vocabulary.
3. Before any hardware step, check the validation table above and the runbook.
4. If this machine has `.project-plans/`, the roadmap there holds the reasoning and sequencing. A fresh clone won't have it; everything needed to act safely is in the tracked docs.

## Workflow

- GitHub issues record approved scope and progress.
- Branches are named `<type>/<issue>-<slug>`. Use Conventional Commits, and merge multi-commit PRs without squashing.
- Hardware-dependent work stays open until physical validation passes.

Details are in [CLAUDE.md](CLAUDE.md).

## License

Original cardputer-lab code and documentation are released under the [MIT License](LICENSE). Third-party projects referenced or downloaded here keep their own licenses.
