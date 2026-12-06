# CLAUDE.md: agent instructions for cardputer-lab

An experimental engineering lab for the M5Stack Cardputer ADV and its Cap LoRa-1262 module.

Start here:
- [README.md](README.md): status, validation table, layout.
- [CONTEXT.md](CONTEXT.md): domain glossary. Use its terms.
- Open GitHub issues: approved scope.
- On the owner's machine, the newest `.project-plans/*_cardputer-development-roadmap.md` (older generations are in `archive/`): direction and sequencing.

## Roles

The owner decides product direction. The agent owns engineering execution of **approved** work. GitHub issues hold approved scope and progress. Propose new features or material scope changes before building them. Within an approved issue, proceed without asking about ordinary implementation details.

**Pragmatic autonomy.** Scale process to the consequence of failure, not to habit. Don't re-ask for what is already authorized, and don't start another broad review cycle without a concrete safety or correctness concern. Escalate only scope changes, new risks and irreversible decisions.

## Hard boundaries (explicit owner approval required every time)

- Flashing, erasing or writing to any physical device; overwriting or regenerating a device identity.
- Experimental RF transmission. Verify band, antenna and region settings first.
- Potentially damaging electrical connections.
- Modifying real homelab systems, live shutdowns, active security tests against real systems, public service exposure.
- Upstream issues/PRs/posts, new repositories, visibility changes, purchases.
- Force pushes, history rewrites, destructive cleanup, and anything else hard to reverse.

**How approvals work:**
- An approval covers only the operation or stage it names. It never carries over to the next stage, a retry or a rollback.
- Run the documented preflight gate before every approved write (e.g. `rgate`, `pgate`). Never bypass, weaken or work around a gate.
- If a precondition fails or a result changes the risk, stop before writing and report. Never roll back or retry a destructive step automatically.

**Project non-goals (never, not approval items):** burning eFuses, enabling irreversible security features (secure boot, flash encryption), disabling recovery interfaces (USB, JTAG, download mode), or any other permanent hardware modification. Keep the Cardputer a flexible, recoverable development platform. Removable hardware changes (SD cards, antennas, expansion modules) are fine under the approvals above.

Product approval is not permission to operate hardware or live infrastructure. Design such features offline first, with mocks or emulators. If blocked on hardware, continue other useful work and state exactly what the owner must do.

## Privacy (this repository is public)

- Never commit or publish private keys, channel secrets, config exports, flash images, messages, GPS tracks, credentials, or real network inventory/topology. That covers code, docs, fixtures, logs, screenshots, issues, PR bodies and review artifacts.
- Inside this working tree, private material goes only in `private/` (ignored; see [private/README.md](private/README.md)). Storing it outside the repository entirely is also fine. Use sanitized `*.example` configs and synthetic fixtures.
- Before every commit, inspect the staged diff. A gitleaks pre-commit hook may exist locally, but don't rely on it.
- Never clone one MeshCore device's private key onto another device.
- The Heltec T114 peer node is nRF52840. ESP32 tooling and procedures do not apply to it.

## Evidence

- Label material technical claims: **[V]** verified against a cited primary source, **[S]** secondary/community source, **[I]** inference, **[HW]** needs physical validation, **[?]** unresolved. Cite URLs plus versions or commit SHAs and a date. Earlier conversations are not evidence.
- Never claim a physical test passed based on compilation or simulation.
- Keep three states apart in every report, issue and PR: **implemented**, **automatically validated** (tests, models, CI) and **hardware-validated**. A passing model is evidence about the model, not the device.

## Planning and documentation

- **Local planning** goes in `.project-plans/` (git-ignored).
  - Name files `yyyy-mm-dd_descriptive-kebab-name.md`, using the creation date. Never re-date a file when you update it; a rollover (below) creates a new file instead.
  - Research goes in `research/`. Move completed or superseded plans to `archive/`.
  - **Rolling over a living document** (the roadmap, the decision queue, the findings tracker): when its history starts to obscure the current state, or at a milestone. Not on a schedule.
    - Start a new generation named with that day's date and the same suffix.
    - Carry forward decisions, rationale, dependencies, open findings, deferred work and links to evidence. Summarize finished work.
    - Move the previous generation unchanged to `archive/` (never overwrite a file there), and update references.
- **The roadmap** (the newest `.project-plans/*_cardputer-development-roadmap.md`) is the living plan. Update it whenever priorities, findings, decisions, experiment outcomes or progress change.
- **Implementation plans:** persist one for meaningful work, not for trivial tasks.
- **Where knowledge lives:**
  - `CONTEXT.md` is a glossary only: Language, Relationships, Example dialogue, Flagged ambiguities. One-sentence definitions of domain terms. No status, specs or notes. Edit existing entries when meaning sharpens; never duplicate a term.
  - Status and validation state go in `README.md`.
  - Approved scope and progress go in GitHub issues.
  - Validated findings are promoted to `docs/`.
- **ADRs** (`docs/adr/NNNN-slug.md`) only when all three gates pass: hard to reverse, surprising without context, and the result of a real trade-off. Keep them short. Never delete an ADR; mark it superseded.
- Update affected docs in the same change as the code.
- **Preserve reproducible research in Git.** `.cache/` is disposable. Models, simulations, decisive counterexamples and representative results go in the tracked research area, with:
  - provenance: date, tool versions, upstream revisions, seeds, file hashes;
  - exact reproduction commands;
  - limitations.

  Commit an original before refactoring it. Keep bulky raw output, downloaded upstream trees, build artifacts and private material out of Git.

## Scripts and tooling

- **Read the owner's conventions first.** Before writing a substantial script, read `~/code/scripts/docs/{CONVENTIONS,EXIT-CODES,ADDING-A-SCRIPT}.md`.
- **Reference repos are read-only.** Treat `~/code/scripts`, `~/code/opencode-*`, `~/code/ai-dev-bootstrap-mac` and `~/.config/opencode` as references. Never modify them without approval, and don't copy OpenCode's agent-orchestration rules here.
- **CLI contract:**
  - `-h/--help` prints to stdout and exits 0.
  - Machine output is JSON on stdout with top-level `"version": 1`. Logs and errors go to stderr.
  - Exit codes: 0 success, 1 soft "no", 2 usage, 3 missing dependency, 4 unauthenticated, 5 upstream failure.
  - Commands are read-only by default. Any device, SD or remote write needs an explicit off-by-default flag and offers a dry-run preview.
- **Shell:** `#!/usr/bin/env bash`, `set -uo pipefail` (not `-e`), bash 3.2-portable, `shfmt -i 2 -ci`, shellcheck and bats.
  - Command blocks meant for the owner to paste must be zsh-safe: no inline comments, no word-split variables, absolute output paths.
- **Ownership:**
  - Cardputer-specific tooling stays here: firmware management, flash inspection, identity validation, Launcher compatibility, SD sync, deployment.
  - Propose generally useful utilities for `~/code/scripts` instead.

## Engineering

- Keep modules cohesive with descriptive names. Avoid speculative abstractions and needless dependencies. Comments explain *why*: hardware behavior, timing, constraints.
- Keep hardware access behind narrow interfaces so domain logic is testable on the host and in CI.
- Pin toolchains and dependencies. Record artifact sizes and RAM/flash usage when meaningful.
- Use TDD for understood behavior. Spikes may precede tests when behavior is unknown. Test failure and recovery paths for persistence, firmware tooling and any consequential operation. No mock-only tests, no coverage chasing.
- Never assume arbitrary firmware binaries can be merged, run concurrently, or booted from SD.
- **Targeted mutation checks for consequential logic:** recovery and restore gates, integrity and corruption detection, fail-closed paths, transaction state machines, storage migration, security and privacy safeguards, and destructive-operation preconditions.
  - In a scratch copy, break each guarded condition and confirm a test fails.
  - Close real gaps with tests. Document equivalent mutants.
  - Report the results in the review summary.
  - No mutation tooling, no score targets, and no use on ordinary low-risk changes.
- **Host-side fault injection** where it pays off: for persistence, transactions and recovery, inject power loss, torn writes and corrupt reads in host tests or models.
  - Turn every discovered counterexample into a deterministic regression test.
  - Keep a fast, seeded subset in CI. Run deep randomized or exhaustive searches manually or on a schedule.
  - Research models stay research. They never become production dependencies.

## Definition of done (track explicitly in issues)

1. implementation complete
2. automated validation passed
3. ready for hardware validation (provide steps, expected results, failure indicators and recovery)
4. hardware validation passed (when applicable; the owner participates)
5. complete

Do not close hardware-dependent issues because code builds.

## Git workflow

- Conventional Commits, small and atomic (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`, `refactor:`).
- Branch from `main` as `<type>/<issue>-<slug>`, e.g. `feat/12-firmware-manifest`. Merge via PR without squashing multi-commit work, so history stays bisectable. This deliberately differs from the owner's squash-only package repos.
- No force pushes or history rewrites without approval. Rebasing an unpublished branch is fine. Preserve unrelated changes.
- **Link PRs to issues:**
  - Use `Closes #N` or `Fixes #N` only when merging fully satisfies the issue.
  - Otherwise use `Refs #N`. Never use a closing keyword while hardware validation, further implementation or an owner decision is still pending.
- **Keep issues accurate:**
  - Tick acceptance criteria and definition-of-done items with evidence links: PR, commit, CI run, hardware log.
  - Record superseded criteria explicitly rather than silently ticking them.
  - Close an issue as soon as its criteria are met.
- **Check every PR's base branch before recommending a merge,** especially stacked PRs. Don't rely on GitHub's automatic retargeting.
- **Forks of upstream projects** (e.g. the owner's Launcher fork):
  - Keep `main` a clean, fast-forward mirror of upstream.
  - Each change goes on its own branch from a recorded upstream base.
  - No project-specific docs or agent instructions in upstream-facing branches.
  - Posting upstream needs owner approval.

## Review

Use risk-based, adversarial review.
- **Routine low-risk changes:** a self-review.
- **Firmware, persistence, electrical, security-sensitive and recovery-procedure changes:** independent parallel reviewers.
  - Each reviewer has one distinct lens: test quality, embedded correctness, architecture, security/privacy, product/usability, docs/reproducibility.
  - Reviewers try to break the change: failure paths, bypassed safeguards, wrong assumptions about hardware or upstream behavior.
  - Give all reviewers the same snapshot and no shared preliminary findings.
- **Afterwards:**
  - Verify each finding before acting on it.
  - Consolidate, and fix the substantive ones.
  - Record outcomes in the issue/PR.
  - Fix targeted follow-ups with targeted tests, not another full review cycle.
