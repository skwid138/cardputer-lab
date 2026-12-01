# cardputer-lab

An experimental engineering lab for the **M5Stack Cardputer ADV** with the **Cap LoRa-1262** (SX1262 LoRa + GNSS). It explores reproducible firmware management and recovery, the existing firmware ecosystem, hardware and radio diagnostics, and practical original applications.

This is a personal tinkering and learning project. Expect experiments, research notes and small tools rather than a product.

## Status

**Backup verification and first tooling in progress (2026-11-30).** Approved work is tracked in [GitHub issues](https://github.com/skwid138/cardputer-lab/issues), starting with backup verification (#2) and the offline image inspector (#3).

Device state (2026-11-30; the image facts are tool-verified, the rest is owner-reported):

- The Cardputer runs zbruceli MeshCore v0.5.0 with an established identity, and has **not** been migrated to M5Launcher.
- A full flash image and app config exports exist outside this repository. The image passes offline verification: its firmware is byte-identical to the official v0.5.0 release, and its identity key pair is consistent. The device MAC is recorded. A fresh pre-migration read (2026-11-30) matches the original backup's code and identity.
- A microSD card is formatted (MBR, FAT32) and empty.

### Validation status

| Artifact | State | Hardware validation |
|---|---|---|
| [Hardware reference](docs/hardware/cardputer-adv-cap-lora-1262.md) | Written, sources cited | Not started (see its open questions) |
| [Identity backup runbook](docs/guides/meshcore-identity-backup.md) | Revision 2; restore gate in [`tools/recovery`](tools/recovery/recovery.sh) with bats tests | L1 and L2 validated on the device (2026-11-30); restores **not yet run** |
| Owner's flash images | Original plus a fresh pre-migration read (`verify-flash` matched), sha256 at rest, MAC recorded | Both verified with `cardlab`; `compare` passes (2026-11-30) |
| [`tools/cardlab`](tools/cardlab/README.md) | `image verify` / `image compare`; pytest, ruff, mypy --strict | n/a (offline tool) |
| [Compatibility matrix](docs/ecosystem/firmware-compatibility.md) | Snapshot 2026-11-30 | No firmware tried |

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
| [docs/ecosystem/firmware-compatibility.md](docs/ecosystem/firmware-compatibility.md) | Firmware/app compatibility matrix for ADV + Cap |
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
