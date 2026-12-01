# Guest-environment research models (B8, #9)

These are the host-side models behind the guest-environment research for M5Launcher (issue #9). They are kept so the evidence survives cleanup of ignored caches.

- **Status:** research artefacts only. This is not product code and not a `cardlab` dependency.
- **Protocol P is a research candidate.** It is not an approved architecture, and nothing here is hardware-validated.
- **What a model result means:** a statement about the protocol *as modelled*. It says nothing about silicon, flash cells or SD cards.

## Why this location

- **`research/`** holds executable research evidence: models, their small reproducible outputs and their regression checks.
- **Findings** are promoted to [`docs/research/guest-environments.md`](../../docs/research/guest-environments.md).
- **Local planning notes** stay in the git-ignored `.project-plans/`.
- **Not under `tools/cardlab`, deliberately.** The models are stdlib-only scripts, not production tooling. Keeping them out means they're never imported by `cardlab` and aren't held to its ruff/mypy gates, so the baseline stays byte-for-byte as researched.

| Path | What |
|---|---|
| `models/txn_model.py` | Switch-transaction model: design D versus protocol P, fault injection, invariants, mutants, livelock |
| `models/crypto_model.py` | Symbolic (key, nonce) reuse model for chunked AEAD under restores and retries |
| `models/deep_runs.py` | The slower runs behind the findings' results table (about a minute) |
| `results/` | Regenerated outputs and the explained design-D counterexamples ([`counterexamples.md`](results/counterexamples.md)) |

## Provenance

| Item | Value |
|---|---|
| Research date | 2026-12-01 (B8 v3 review, issue #9) |
| Written by | The lab's agent, for the owner. The docstring's `.project-plans/research/…` path is the local, git-ignored research note; its durable findings are in `docs/research/` |
| Python | Originally run with CPython 3.15.2. Re-run 2026-12-01 with CPython 3.12.12: byte-identical output (`--suite baseline --depth 3`, and `crypto_model.py`). Standard library only |
| Determinism | The exhaustive search order doesn't depend on hash order. Random runs use fixed seeds (`random_runs(seed=1)` in the CLI). Repeated runs and both Python versions gave identical output |

### Original files and hashes

| File | Original SHA-256 (research cache) | Tracked baseline |
|---|---|---|
| `txn_model.py` | `716032a53d3f0931900b29f1e8576e8a4380b03fcb8cb4558d955843bd157da2` | identical |
| `crypto_model.py` | `9ced170a0c2366539414184779643feb6b1c991f00bf244a41b5355b1f4dfc13` | identical |

- **Privacy review before committing:** no keys, MACs, device data, image digests, private folder names or absolute paths. The only path is the repo-relative reference to the local note. **No sanitization was needed.**
- **Later commits** change `txn_model.py` (hardening); see [Changes since the baseline](#changes-since-the-baseline). Use git history to get the baseline back: the commit that added this README.

### Upstream revisions the models abstract

| Thing | Revision | Used for |
|---|---|---|
| M5Launcher | `3.0.0` `4b06de691df15b0fe6a9f09f56d1d107bbf32b12`; beta `update_exist_firm` `a62a078dfb55df246bac5fe639261aef29e35375` | Partition handling, backup paths, Wi-Fi/`nvs` behaviour |
| Launcher keyboot | myLibBuilder `launcher_keyboot` `0e6e513ddf90746294e8221cfc1e11a872e9b793` (`bootloader_start.c`) | Which reset reasons boot Launcher (`keyboot()`) |
| ESP-IDF | v5.5.4 `735507283d` (`bootloader_utility.c`, `esp_image_format.c`, `reset_reasons.h`); v4.4.7 for older guests | OTA fallback order, image validation, debugger-attached checksum skip |
| mbedTLS | 3.6.5 (as linked in the Launcher libs) | What the crypto recommendation can use |
| Tink | AES-GCM-HKDF Streaming AEAD (<https://developers.google.com/tink/streaming-aead/aes_gcm_hkdf_streaming>, read 2026-12-01) | Proposed segment layout |

"Design D" is the 2026-11-30 guest-environment design study §2.5 (a local note). "P" is the protocol proposed in the findings.

## Reproduce

```sh
cd research/guest-environments/models
python3 -I txn_model.py --suite all --depth 4
python3 -I crypto_model.py
```

- To regenerate the tracked results, from `models/`:
  - `python3 -I txn_model.py --suite all --depth 4 > ../results/suite-all-depth4.txt` (about 15 s);
  - `python3 -I deep_runs.py > ../results/deep-runs.txt` (about a minute; timings go to stderr);
  - `python3 -I crypto_model.py > ../results/crypto.txt`.
- Suites are `baseline`, `keyboot`, `mutants`, `livelock` and `random`.
- `--depth` is the number of injected faults for the exhaustive searches.

### Results provenance

- **`results/` was regenerated from the tracked models,** not copied from the research cache.
- **Some cached `out-*.txt` files predate the final model revision,** so their node counts differ slightly, for example in the P rows at depth 3. Their conclusions are the same.
- **Regenerated results match the research note's figures,** including D's 312 violating runs out of 100k and the clean P rows.

## Limitations

1. **Model scope.** These are not modelled:
   - FAT internals;
   - partition-table writes and class changes;
   - full-image restore (covered only by the crypto model);
   - Launcher's own `nvs` writes;
   - marginal cells in data blocks;
   - concurrency.
2. **The physics is assumed, not measured.** "Marginal" programs (cells that read differently from boot to boot) are an adversarial assumption [I].
3. **The 2026-12-01 independent review raised four items:**
   1. **In-place re-programming** (`repersist()`) re-programs the authoritative record in place, and the model gives that operation no torn variant. That rests on an unverified physical assumption.
   2. **Corrupt generations:** `find_committed()` and `check_inv3()` don't exclude generations marked corrupt. A capture that can't be recovered could be reused, or counted as a valid copy.
   3. **SD durability:** the SD generation commit (file write plus A/B manifest) is modelled as atomic. FAT32, `fsync`/`close`/`rename` and SD-controller durability across abrupt power loss are unvalidated.
   4. **The crypto model is symbolic.** It labels key-derivation inputs and nonces to find (key, nonce) reuse scenarios. It is not a cryptographic implementation and not a proof. Any implementation needs specialist review, real test vectors, interoperability tests and an offline-recovery rehearsal.

## Changes since the baseline

None yet.
