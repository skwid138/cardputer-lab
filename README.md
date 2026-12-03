# cardputer-lab

An experimental engineering lab for the **M5Stack Cardputer ADV** with the **Cap LoRa-1262** (SX1262 LoRa + GNSS). It explores reproducible firmware management and recovery, the existing firmware ecosystem, hardware and radio diagnostics, and practical original applications.

This is a personal tinkering and learning project. Expect experiments, research notes and small tools rather than a product.

## Status

**M5Launcher migration rehearsal in progress (2026-12-01).** Approved work is tracked in [GitHub issues](https://github.com/skwid138/cardputer-lab/issues). The migration and its rehearsal are #5.

Device state (2026-12-01; the image facts are tool-verified, the rest is owner-reported):

- The Cardputer runs **M5Launcher 3.0.0** (rehearsal Stage 1, owner-approved) with MeshCore v0.5.0 and Bit Pirate v1.8 installed.
- Rehearsal attempt 1 lost its **disposable** identity: a partition rename was never written, and the two firmwares then shared one data partition. See the [findings](docs/research/m5launcher-rehearsal-attempt-1.md).
- **The real MeshCore identity is no longer on the device.** It is preserved in verified full flash images outside this repository, with the device MAC recorded.
  - The original image's firmware is byte-identical to the official v0.5.0 release, and its identity key pair is consistent.
  - The fresh pre-migration read (2026-11-30) matches the original's code and identity, and is the rollback image.
- A microSD card (MBR, FAT32) holds the two pinned firmware images for the rehearsal.

### Validation status

| Artifact | State | Hardware validation |
|---|---|---|
| [Hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md) | Written, sources cited | Not started (see its open questions) |
| [Identity backup runbook](docs/guides/meshcore-identity-backup.md) | Revision 2; restore gate in [`tools/recovery`](tools/recovery/recovery.sh) with bats tests | L1 and L2 validated on the device (2026-11-30); restores **not yet run** |
| Owner's flash images | Original plus a fresh pre-migration read (`verify-flash` matched), sha256 at rest, MAC recorded | Both verified with `cardlab`; `compare` passes (2026-11-30) |
| [M5Launcher migration guide](docs/guides/m5launcher-migration.md) | Draft; gates `rgate`/`pgate` with bats tests; checkpoint reads | Stages 1–2 passed (2026-12-01); attempt 1 failed at Stage 3 ([findings](docs/research/m5launcher-rehearsal-attempt-1.md)); restores **not yet run** |
| [`tools/cardlab`](tools/cardlab/README.md) | `image verify` (incl. `--resident`) / `compare` / `extract-spiffs`, `spiffs pack`/`verify`, `table show`; pytest, ruff, mypy --strict | n/a (offline tool); `--resident` checked against the attempt-1 read |
| [Firmware catalog](docs/ecosystem/firmware-compatibility.md) | Guest catalog 2026-12-01: 24 guest builds, each with a compatibility class and a validation level against the resident layout; Launcher installs replayed on 33 pinned images ([`research/firmware-catalog`](research/firmware-catalog/README.md), CI-tested); ecosystem snapshot 2026-11-30 | In the tested layout (2026-12-02, Cap removed): Launcher 3.0.0 and MeshCore v0.5.0 as resident; Bit Pirate v1.8 install, storage persistence and profile load (one unexplained crash; radio and peripherals not validated). Compatibility of these versions only, not isolation. Every other guest is desk research |

## Read this before touching hardware

- The lab's Cardputer holds a **MeshCore identity that must be preserved**: its private key, contacts and a private channel. Flashing *anything*, including installing M5Launcher, can silently replace that identity. Follow the [identity backup runbook](docs/guides/meshcore-identity-backup.md) first. Its backup and verification steps are validated on the device; its restore steps are not yet.
- **This repository is public.** Never commit flash images, config exports, keys, GPS logs or real network details. Use `private/` (git-ignored); see [ADR-0001](docs/adr/0001-public-repo-privacy-model.md).
- **RF:** US operation is 902–928 MHz. Verify the antenna and region settings before any transmission. See the [hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md#antenna-and-us-operation).

## Documentation

| Doc | Purpose |
|---|---|
| [CONTEXT.md](CONTEXT.md) | Domain glossary: the project's terms, how they relate, and ambiguities to avoid |
| [CLAUDE.md](CLAUDE.md) | Working agreement for agents (and humans): boundaries, privacy, conventions, workflow, definition of done |
| [docs/hardware/cardputer-adv-cap-lora-1262.md](docs/hardware/cardputer-adv-cap-lora-1262.md) | Pin map, buses, power, electrical rules, open hardware questions |
| [docs/guides/meshcore-identity-backup.md](docs/guides/meshcore-identity-backup.md) | Back up, verify and restore the MeshCore identity (draft) |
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
research/
  guest-environments/  # B8 host models, reproducible results and regression checks (stdlib Python)
  firmware-catalog/    # release-image inspector that replays Launcher installs; pinned results (stdlib Python)
tools/
  cardlab/      # offline, read-only host tooling (Python, uv)
private/        # git-ignored: backups, exports, personal configs (README only is tracked)
```

Planned: `manifests/` (pinned upstream firmware artifacts with provenance, #6) and, when firmware work is approved, `firmware/` (PlatformIO projects).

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
