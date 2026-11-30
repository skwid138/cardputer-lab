# CLAUDE.md: agent instructions for cardputer-lab

An experimental engineering lab for the M5Stack Cardputer ADV and its CAP LoRa-1262 module. Read [CONTEXT.md](CONTEXT.md) first for current state, decisions and open work. [README.md](README.md) covers purpose and layout.

## Roles

The owner decides product direction. The agent owns engineering execution of **approved** work. GitHub issues hold approved scope and progress. Propose new features or material scope changes before building them. Within an approved issue, proceed without asking about ordinary implementation details.

## Hard boundaries (explicit owner approval required every time)

- Flashing, erasing or writing to any physical device; overwriting or regenerating a device identity.
- Experimental RF transmission. Verify band, antenna and region settings first.
- Potentially damaging electrical connections.
- Modifying real homelab systems, live shutdowns, active security tests against real systems, public service exposure.
- Upstream issues/PRs/posts, new repositories, visibility changes, purchases.
- Force pushes, history rewrites, destructive cleanup, and anything else hard to reverse.

Product approval is not permission to operate hardware or live infrastructure. Design such features offline first, with mocks or emulators. If blocked on hardware, continue other useful work and state exactly what the owner must do.

## Privacy (this repository is public)

- Never commit or publish private keys, channel secrets, config exports, flash images, messages, GPS tracks, credentials, or real network inventory/topology. That covers code, docs, fixtures, logs, screenshots, issues, PR bodies and review artifacts.
- Private material goes in `private/` (ignored; see [private/README.md](private/README.md)). Use sanitized `*.example` configs and synthetic fixtures.
- Before every commit, inspect the staged diff. A gitleaks pre-commit hook may exist locally, but don't rely on it.
- Never clone one MeshCore device's private key onto another device.
- The Heltec T114 peer node is nRF52840. ESP32 tooling and procedures do not apply to it.

## Evidence and documentation

- Label material technical claims: **[V]** verified against a cited primary source, **[S]** secondary/community source, **[I]** inference, **[HW]** needs physical validation, **[?]** unresolved. Cite URLs plus versions or commit SHAs and a date. Earlier conversations are not evidence.
- Never claim a physical test passed based on compilation or simulation.
- Update affected docs in the same change as the code. Use ADRs in `docs/adr/` for consequential decisions.
- `.project-plans/` (ignored, local only) holds research notes, working plans and drafts. Archive superseded plans in `.project-plans/archive/`. Promote validated findings into tracked docs so they survive a fresh clone.

## Engineering

- Keep modules cohesive with descriptive names. Avoid speculative abstractions and needless dependencies. Comments explain *why*: hardware behavior, timing, constraints.
- Keep hardware access behind narrow interfaces so domain logic is testable on the host and in CI.
- Pin toolchains and dependencies. Record artifact sizes and RAM/flash usage when meaningful.
- Use TDD for understood behavior. Spikes may precede tests when behavior is unknown. Test failure and recovery paths for persistence, firmware tooling and any consequential operation. No mock-only tests, no coverage chasing.
- Never assume arbitrary firmware binaries can be merged, run concurrently, or booted from SD.

## Definition of done (track explicitly in issues)

1. implementation complete
2. automated validation passed
3. ready for hardware validation (provide steps, expected results, failure indicators and recovery)
4. hardware validation passed (when applicable; the owner participates)
5. complete

Do not close hardware-dependent issues because code builds.

## Git workflow

- Conventional Commits, small and atomic (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`, `refactor:`).
- Branch from `main` as `<type>/<issue>-<slug>`, e.g. `feat/12-firmware-manifest`. Merge via PR without squashing multi-commit work, so history stays bisectable.
- No force pushes or history rewrites without approval. Preserve unrelated changes.

## Review

Use risk-based review. Routine low-risk changes get a self-review. Firmware, persistence, electrical, security-sensitive and recovery-procedure changes get independent parallel reviewers, each with one distinct lens (test quality, embedded correctness, architecture, security/privacy, product/usability, docs/reproducibility). Give all reviewers the same snapshot and no shared preliminary findings. Consolidate, fix substantive findings, and record outcomes in the issue/PR.
