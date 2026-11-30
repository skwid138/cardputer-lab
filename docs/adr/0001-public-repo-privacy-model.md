# ADR-0001: Privacy model for a public lab repository

- Status: Accepted
- Date: 2026-11-30

## Context

This repository is public on GitHub. The work involves material that must never be published:

- **Flash images.** A Cardputer flash image contains the MeshCore Ed25519 private key, channel secrets, plaintext messages and BLE bond keys (see the [backup runbook](../guides/meshcore-identity-backup.md)).
- **Configuration exports**, which can hold the same secrets.
- **Personal data:** GPS/wardrive logs and real homelab topology, hostnames and credentials.

Git ignore rules are easy to get wrong. A file that is already tracked stays tracked even after it is ignored. A `.env` file does not solve the problem of binary backups.

## Decision

1. **One private location.** Inside the working tree, sensitive material lives only under `private/`. Git ignores everything there except `private/README.md`, which documents the convention so it survives a fresh clone. Keeping such material outside the repository entirely is equally acceptable, and preferable for flash images.
2. **Defense in depth.** `*.bin`, `*.img`, `*.elf` and `*.map` are ignored repo-wide, so a stray flash dump outside `private/` is still not staged. Small synthetic fixtures, when needed, get a narrow negation next to their tests.
3. **Sanitized examples only.** Reusable code ships `*.example` configs and synthetic fixtures. Real configs live in `private/config/`. Code must not embed personal topology.
4. **No secrets in derived artifacts.** That covers issues, PR bodies, logs, screenshots, review artifacts and test fixtures. Tools that inspect backups print hashes, sizes and public identifiers by default, never key material.
5. **Checks before every commit.** Inspect the staged diff. Run gitleaks, either through the owner's local pre-commit hook or manually. A CI-side scan is proposed in the backlog, because local hooks don't travel with clones.
6. **Encrypted at rest where practical.** Use an encrypted container (for example a `hdiutil` AES-256 sparsebundle) for flash images. Git-ignoring is not a backup strategy. Keep a second copy elsewhere, treated as equally sensitive.

## Alternatives considered

- **A separate private repository for backups and configs.** Rejected for now. Binary dumps don't belong in Git at all, and a second repo adds sync overhead. It may be revisited for sanitized-but-personal configs.
- **Allowlist-only ignore (ignore everything, then un-ignore known paths).** Strongest protection, but awkward for normal development. The targeted rules plus the `private/` convention give most of the benefit.
- **Relying on `.env` / environment variables.** Insufficient for binary backups and multi-file exports.

## Consequences

- Contributors (human or agent) must put sensitive files in `private/`. The ignore rules catch common mistakes, not all of them.
- Firmware build outputs (`*.bin`, `*.elf`, `*.map`) are never committed. CI publishes them as workflow artifacts instead.
- Because `private/` is ignored, it is not backed up by Git. The owner must back it up separately.
