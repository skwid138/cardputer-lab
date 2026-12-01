# cardputer-lab

An experimental engineering lab for the **M5Stack Cardputer ADV** with the **Cap LoRa-1262** (SX1262 LoRa + GNSS). It explores reproducible firmware management and recovery, the existing firmware ecosystem, hardware and radio diagnostics, and practical original applications.

This is a personal tinkering and learning project. Expect experiments, research notes and small tools rather than a product.

## Status

**Discovery complete (2026-11-30). No code yet.** A prioritized backlog is awaiting owner approval. Approved work will be tracked as GitHub issues.

Device state (owner-reported, not verified by tooling):

- The Cardputer runs zbruceli MeshCore v0.5.0 with an established identity, and has **not** been migrated to M5Launcher.
- A full flash image and app config exports exist outside this repository.
- The image has not yet been verified offline, and no device MAC has been recorded for the restore check.
- A microSD card is formatted (MBR, FAT32) and empty.

### Validation status

| Artifact | State | Hardware validation |
|---|---|---|
| [Hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md) | Written, sources cited | Not started (see its open questions) |
| [Identity backup runbook](docs/guides/meshcore-identity-backup.md) | Draft; independently reviewed; command blocks paste-tested in zsh | **Not run as written** |
| Owner's flash image | Exists (single read, sha256 at rest) | Not structurally verified |
| [Compatibility matrix](docs/ecosystem/firmware-compatibility.md) | Snapshot 2026-11-30 | No firmware tried |

## Read this before touching hardware

- The lab's Cardputer holds a **MeshCore identity that must be preserved**: its private key, contacts and a private channel. Flashing *anything*, including installing M5Launcher, can silently replace that identity. Follow the [identity backup runbook](docs/guides/meshcore-identity-backup.md) first. It is currently an unvalidated draft.
- **This repository is public.** Never commit flash images, config exports, keys, GPS logs or real network details. Use `private/` (git-ignored); see [ADR-0001](docs/adr/0001-public-repo-privacy-model.md).
- **RF:** US operation is 902–928 MHz. Verify the antenna and region settings before any transmission. See the [hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md#antenna-and-us-operation).

## Documentation

| Doc | Purpose |
|---|---|
| [CONTEXT.md](CONTEXT.md) | Domain glossary: the project's terms, how they relate, and ambiguities to avoid |
| [CLAUDE.md](CLAUDE.md) | Working agreement for agents (and humans): boundaries, privacy, conventions, workflow, definition of done |
| [docs/hardware/cardputer-adv-cap-lora-1262.md](docs/hardware/cardputer-adv-cap-lora-1262.md) | Pin map, buses, power, electrical rules, open hardware questions |
| [docs/guides/meshcore-identity-backup.md](docs/guides/meshcore-identity-backup.md) | Back up, verify and restore the MeshCore identity (draft) |
| [docs/ecosystem/firmware-compatibility.md](docs/ecosystem/firmware-compatibility.md) | Firmware/app compatibility matrix for ADV + Cap |
| [docs/adr/](docs/adr/) | Architecture decision records |

## Repository layout

```text
README.md, CLAUDE.md, CONTEXT.md
docs/
  hardware/     # hardware reference (with source citations and confidence labels)
  guides/       # procedures: backup, recovery, flashing
  ecosystem/    # third-party firmware research summaries
  adr/          # decision records
private/        # git-ignored: backups, exports, personal configs (README only is tracked)
```

Planned, pending approval: `tools/` (host-side CLIs; language pending a decision), `firmware/` (PlatformIO projects), `manifests/` (pinned upstream firmware artifacts with provenance) and `.github/workflows/`.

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

Not yet chosen; this is pending an owner decision. Until a license is added, no rights are granted. Third-party projects referenced here keep their own licenses.
