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
| `models/deep_runs.py` | The slower runs behind the findings' results table (about two minutes) |
| `models/premise_r_runs.py` | The slower runs behind [designing out premise R](#designing-out-premise-r-g1c) (about seven minutes) |
| `models/slot_study.py` | The runs behind the [G1c slot study](#g1c-slot-study-owner-adopted-baseline-8-slots) (about fourteen minutes) |
| `models/preferred_config.py` | The runs behind the [preferred research configuration](#preferred-research-configuration-8--1-reserve-rotation-historical-baseline) (about fifteen minutes) |
| `models/endurance_model.py` | Full-system flash endurance: per-sector erase rates by workload and staging policy (about 1 s). Findings, provenance and limitations: [`docs/research/flash-endurance.md`](../../docs/research/flash-endurance.md); tests `tests/test_endurance_model.py`; output `results/endurance.txt`. `models/endurance_candidates.py` (2026-12-02) reruns it with the premise-B record-store candidates from `results/record-patterns.json` (measured on PR #36's byte harness); tests `tests/test_endurance_candidates.py`; output `results/endurance-candidates.txt` |
| `tests/test_txn_model.py` | Fast deterministic regression checks (stdlib `unittest`, about 8 s), run in CI |
| `harness/` | [Byte-level fault harness](#byte-level-fault-harness-track-c-2026-12-02): synthetic NOR flash and SD store, a byte-level rendering of P with G1c, differential checks against `txn_model.py`, and `searches.py` (about twelve minutes) |
| `tests/test_byte_harness.py` | The harness's counterexample witnesses and mitigations as fast regression checks (about 2 s), run in CI |
| `supplemental/` | [2026-12-02 supplemental research](supplemental/README.md) on the harness: premise-B variants, finding-8 mitigations, F1 + dedup, observability checks. Variant harnesses kept as patches, rebuilt by `materialize.py` |
| `tests/test_supplemental.py` | Rebuilds each supplemental track and replays its decisive counterexamples and costs (about 2 s), run in CI |
| `results/` | Regenerated outputs and the explained design-D counterexamples ([`counterexamples.md`](results/counterexamples.md)) |
| `lifecycle/` | [Lifecycle Stage 0](lifecycle/README.md) (2026-12-10/11, #9, #77): the post-Stage-8 placement replay, a byte-level model of stock Launcher 3.0.0's data flows and boot selection with a minimal safeguard set (reusing `harness/nor.py` and `harness/sdcard.py`), searches and mutation checks. Findings: [`docs/research/lifecycle-stage0.md`](../../docs/research/lifecycle-stage0.md) |
| `tests/test_lifecycle_replay.py`, `tests/test_lifecycle_flows.py` | The lifecycle regressions and fast seeded subset (66 tests, about 3 s), run in CI |

## Provenance

| Item | Value |
|---|---|
| Research date | 2026-12-01 (B8 v3 review, issue #9) |
| Written by | The lab's agent, for the owner. The docstring's `.project-plans/research/…` path is the local, git-ignored research note; its durable findings are in `docs/research/` |
| Python | Originally run with CPython 3.15.2. Re-run 2026-12-01 with CPython 3.12.12: byte-identical output (`--suite baseline --depth 3`, and `crypto_model.py`). G1c runs and the byte-identity checks: CPython 3.12.15 (`uv run --no-project --python 3.12`). Slot study and its byte-identity checks: CPython 3.15.2. Preferred configuration (2026-12-01) and its byte-identity checks: CPython 3.15.2; regression tests also under CPython 3.12.15 via uv 0.13.10 (`--offline`), as in CI. Standard library only |
| Determinism | The exhaustive search order doesn't depend on hash order. Random runs use fixed seeds (`random_runs(seed=1)` in the CLI; `seed=7` in `deep_runs.py`, `premise_r_runs.py`, `slot_study.py` and `preferred_config.py`). Repeated runs and both Python versions gave identical output |

### Original files and hashes

| File | Original SHA-256 (research cache) | Tracked baseline | After hardening (#27) | After G1c (#30) | After the slot study (#31) | Tracked now (after the preferred configuration) |
|---|---|---|---|---|---|---|
| `txn_model.py` | `716032a53d3f0931900b29f1e8576e8a4380b03fcb8cb4558d955843bd157da2` | identical | `c727e49e945b0b708e1f3bdd8b40a6ddcfee2583d6295e3b6e2a4c369bc6cf44` | `7fc1431e693f56dbd1e8b5f4bfc9f73110f86955971823dfc15706f8b75efcfd` | `bc07754dd7d7c00136f23c833d35d2d0f305fcd73c8ee869f66b103d0a897faf` | `1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84` |
| `crypto_model.py` | `9ced170a0c2366539414184779643feb6b1c991f00bf244a41b5355b1f4dfc13` | identical | `27ec01ee83563aff118c1fec09f42298188d7bab9ad3d5772ec2d1439600f2e0` (docstring only) | unchanged | unchanged | unchanged |
| `premise_r_runs.py` | — (new) | — | — | `ccc9da21f6b0cfcff8bff3e8beffa47f0354b0bdd3fa73b30efa3b03226ef9dc` | unchanged | unchanged |
| `slot_study.py` | — (new) | — | — | — | `2b0f9fa95098b95f3fbbb9c84a7b4a4d502adb3a3f6369acb46f43ca48130914` | unchanged |
| `preferred_config.py` | — (new) | — | — | — | — | `334e79a19b94661b20b5867090ed4aa7c125143fd8e7fbe248820d99c73f6cd2` |

- **Privacy review before committing:** no keys, MACs, device data, image digests, private folder names or absolute paths. The only path is the repo-relative reference to the local note. **No sanitization was needed.**
- **Later commits** change `txn_model.py` (hardening, G1c, the slot study, then the preferred configuration); see [Changes since the baseline](#changes-since-the-baseline). Use git history to get any earlier revision back: the baseline is the commit that added this README. G1c's defaults keep every earlier result reproducible from the current model.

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
  - `python3 -I txn_model.py --suite all --depth 4 > ../results/suite-all-depth4.txt` (about 20 s);
  - `python3 -I deep_runs.py > ../results/deep-runs.txt` (about two minutes; timings go to stderr);
  - `python3 -I premise_r_runs.py > ../results/premise-r-runs.txt` (about seven minutes; timings go to stderr);
  - `python3 -I slot_study.py > ../results/slot-study.txt` (about fourteen minutes; timings go to stderr);
  - `python3 -I preferred_config.py > ../results/preferred-config.txt` (about fifteen minutes; timings go to stderr);
  - `python3 -I crypto_model.py > ../results/crypto.txt`;
  - from `harness/`: `python3 -I searches.py > ../results/byte-harness.txt` (about twelve minutes; timings go to stderr).
- Suites are `baseline`, `keyboot`, `mutants`, `hardening`, `livelock` and `random`.
- **Regression checks,** from the repository root: `python3 -m unittest discover -s research/guest-environments/tests -v`.
- `--depth` is the number of injected faults for the exhaustive searches.

### Results provenance

- **`results/` is regenerated from the current tracked models,** not copied from the research cache.
- **The unmodified baseline's outputs** are in the commit that first added `results/` ("add reproducible model results"). For configurations without unreadable generations, the hardened model gives the same D and P numbers.
- **Some cached `out-*.txt` files predate the final model revision,** so their node counts differ slightly, for example in the P rows at depth 3. Their conclusions are the same.
- **Regenerated results match the research note's figures,** including D's 312 violating runs out of 100k and the clean P rows.

## Limitations

1. **Model scope.** These are not modelled:
   - FAT internals;
   - partition-table writes and class changes;
   - full-image restore (covered only by the crypto model);
   - Launcher's own `nvs` writes;
   - marginal cells in data blocks (now covered by the [byte-level harness](#byte-level-fault-harness-track-c-2026-12-02));
   - concurrency.
2. **The physics is assumed, not measured.** "Marginal" programs (cells that read differently from boot to boot) are an adversarial assumption [I].
3. **The 2026-12-01 independent review raised four items:**
   1. **In-place re-programming** (`repersist()`) re-programs the authoritative record in place, and the model gives that operation no torn variant. That rests on an unverified physical assumption. **Investigated:** P depends on it. It is now an explicit, testable *premise R*, and variant G1c designs it out in the model at a liveness cost; see below.
   2. **Corrupt generations:** `find_committed()` and `check_inv3()` don't exclude generations marked corrupt. A capture that can't be recovered could be reused, or counted as a valid copy. **Addressed;** see [Changes since the baseline](#changes-since-the-baseline).
   3. **SD durability:** the SD generation commit (file write plus A/B manifest) is modelled as atomic. FAT32, `fsync`/`close`/`rename` and SD-controller durability across abrupt power loss are unvalidated. **Still an explicit, unvalidated assumption;** see below.
   4. **The crypto model is symbolic.** It labels key-derivation inputs and nonces to find (key, nonce) reuse scenarios. It is not a cryptographic implementation and not a proof. Any implementation needs specialist review, real test vectors, interoperability tests and an offline-recovery rehearsal. **This scope is now stated in the model's header;** see below.

## Changes since the baseline

Each change is a separate commit, with tests in `tests/test_txn_model.py`.

### Review item 2: a generation's existence is not its integrity

**Model corrections:**
- **`find_committed()`** skips unreadable generations. In P, this means step P4 must verify a reused generation end to end, not just compare manifest hashes.
  - Mutant `reuse_unreadable` restores the old behaviour.
- **`check_inv3()`** counts only **readable** copies. It reports `INV3:writes-of-E-only-in-unreadable-generation` separately from writes that are in no generation at all.
- **INV4 (new):** a forward `STAGING(E@g′→T)`, with T ≠ E, must reference a readable g′ at the moment it is written.
- **Fault accounting, `rot()`:**
  - Some losses are caused by the fault itself: the copy it made unreadable was the only one. The harness records these as `media-loss-injected` and stops tracking those writes.
  - That's the accepted single-store risk; a host replica mitigates it.
  - **Every other loss is the protocol's.**

**New fault class:** `gen_rot=N` lets any committed generation become unreadable at a crash point, with at most N unreadable at once. Before this, only the switch *target* could become unreadable (`corrupt_mid`), so the bug in `find_committed()` was latent.

**What the stricter model found in P as researched.** That is `mutants=['reuse_unreadable', 'strict_source', 'no_reverify']`.

| Fault | Result |
|---|---|
| Target corrupted mid-switch (`corrupt_mid`), depth 4 | INV3 ×370 |
| One unreadable generation (`gen_rot=1`), depth 4 | INV3 ×1,679, INV4 ×366 |

The baseline's "no violations" relied on counting unreadable generations as copies.

**Two failure mechanisms:**
1. **The target's only readable copy is overwritten.** The target generation becomes unreadable *after* the target is fully staged. P then rolls back, overwriting the only readable copy of the target's data, which is in flash.
2. **The outgoing data is overwritten.** The outgoing capture g′ becomes unreadable after STAGING is written but before the outgoing data is overwritten. Staging then destroys the only copy.

**Refinements to P, each removable by a mutant and each killed:**

| Guard | Rule | Mutant |
|---|---|---|
| **G3c** | Before staging can overwrite the outgoing data, re-verify g′. If it is unreadable and the live data still matches its manifest hash, capture again and re-point STAGING | `no_reverify` |
| **G5′** | A generation's file is needed only for units that still differ. If every data unit already matches the target's manifest hashes, an unreadable target file doesn't block the commit, so staging rolls forward rather than back | `strict_source` |

**Owner decision, 2026-12-01:** G3c and G5′ are adopted into P's *preferred research design*, with the safeguards they implement: re-verify the outgoing generation before overwriting the outgoing data, and keep already-staged, verified data when a source becomes unreadable. P remains a research candidate, not an approved production architecture, and nothing here is hardware-validated.

**Results for hardened P** (`deep-runs.txt`):

| Fault | Result |
|---|---|
| One unreadable generation, exhaustive to depth 5 (44,899 nodes) | **clean** |
| One unreadable generation, 100k random runs | **clean** |
| Two unreadable generations | **STUCK** (read-only recovery, owner decides) and no INV violations: depth 4 ×2,024; 92 of 100k random runs |

Every STUCK case is a double media fault that destroyed both environments' only copies. No automatic action is possible then.

**Targeted mutation checks of the changes.** Each change was broken in turn in a scratch copy:

| Mutant | Result |
|---|---|
| Rot accounting always forgets | killed |
| INV4 removed | killed |
| INV3 counts unreadable copies | killed |
| `find_committed` ignores integrity | killed |
| Live-equal source without a hash match | killed |
| G3c also applied to rollback records | **equivalent**: performance only, it recaptures data that is still live |
| G5′ ignoring `noskip` | **equivalent**: it only affects the `noskip` mutant |

A pre-check before the rollback record was dropped as equivalent once INV4 exempted rollback records.

**Remaining granularity limit:** faults, rot included, are injected only between Launcher's flash operations. In reality a generation can rot between G3c's verification and the overwrite within one session. Keep that window short: verify immediately before the first outgoing-data unit [I].

### Review item 1: in-place re-programming and record-slot erases

**Sources, read 2026-12-01:**

- **GigaDevice GD25Q64C datasheet**, Rev 3.0 (2018-08). Read from the copy at <https://www.espruino.com/datasheets/GD25Q64C.pdf> (SHA-256 `6b559a3426119f43424374ece43139c4a70cf80fee2ac1eebd7bcff91dd55e0d`).
  - **§7.14 Page Program:** sending fewer than 256 bytes programs them "without having any effects on the other bytes of the same page".
  - **Timings:** `tPP` 0.6 ms typical, 2.4 ms max; first byte 30 µs; 4 KiB sector erase 50 ms typical, 200–300 ms max.
  - **§7.34 Reset:** "Data corruption may happen if there is an on-going or suspended internal Erase or Program operation when Reset command sequence is accepted".
  - **Also stated:** 100k program/erase cycles; write-inhibit voltage 1.5–2.5 V.
  - **Not stated:** any limit on re-programming bytes already programmed; the cell state after an interrupted program or erase.
- **Which chip:** this board's in-package flash is identified only as GigaDevice JEDEC `C8 4017` (GD25Q64 class). The exact part and revision are unknown [I].
- **ESP-IDF `spi_flash_chip_generic_write()`** (v4.4.7 and v5.5.4): programs in transactions of at most 64 bytes, sliced at page boundaries, padded with 0xFF (1-bits aren't programmed).
  - In v4.4.7, `esp_flash_write()` also chunks at `CONFIG_SPI_FLASH_WRITE_CHUNK_SIZE`.
  - v5.5.4's optional `CONFIG_SPI_FLASH_WARN_SETTING_ZERO_TO_ONE` check computes `flash & data`, the AND semantics this model assumes.
- **ESP-IDF NVS** (`nvs_page.cpp`, `Page::alterEntryState`, v4.4.7 and v5.5.4): every entry-state change re-programs a whole 32-bit bitmap word in place, including 15 other entries' already-programmed bits. **Espressif's own storage relies on in-place re-programming of identical bits.**
- **Physics [I]:** programming adds charge only to cells whose data bit is 0. Re-programming identical data doesn't pulse the 1-cells, so an interruption cannot weaken a solid 0-cell. The remaining risk is program disturb on the page's 1-cells, which no source characterises for interrupted operations.

**Model changes:**

- **`erase_torn`:** an interrupted erase of a record slot (in `write_record` or the scrub) leaves the old record **marginal**.
  - This is the best-founded new fault. Erase is the longest operation, and partially erased cells can read either way.
  - It only applies when marginal cells are modelled at all (`unstable`).
- **`reprogram_torn='marginal' | 'invalid'`:** an interrupted in-place re-program (RP) leaves the record marginal, or reading invalid.
  - The default `'none'` is **premise R**: *re-programming identical bytes in place never makes a record read worse, even if interrupted.*

**Results** (`deep-runs.txt`; *hardened profile* = `erase_torn=True, gen_rot=1`):

| Configuration | Result |
|---|---|
| P with torn slot erases | Clean, exhaustive to 7 faults |
| P, hardened profile | Clean, exhaustive to 5 faults and over 100k random runs |
| P, hardened profile + resident + B1′ | Clean, exhaustive to 4 faults |
| **P without premise R** | **Fails at 2 faults** (INV1, INV2, INV3); 3,117 of 100k random runs violate |

**Mechanism** (deterministic test `test_without_premise_r_a_torn_rp_lets_the_guest_run_under_an_older_record`):
1. A torn enable leaves B's magic marginal.
2. Launcher re-persists ACTIVE(B) in place, and that RP is interrupted.
3. On the next boot ACTIVE reads invalid, so the older STAGING record wins, while the magic reads 0xE9.
4. The stock keyboot boots B under STAGING (INV2). Launcher later re-stages over B's writes (INV3).

**Conclusion (for P with G1 as researched):**
- **Premise R is load-bearing for P.** No primary source found excludes a violation, and the physics makes R plausible [I]. It must be validated [HW, sacrificial device] or designed out before P could be adopted.
- **Directions, not modelled:**
  - measure R: repeatedly interrupt the RP of a CRC-protected record with controlled power cuts, and log boot-to-boot read stability;
  - **write hold-up:** brown-out detection plus enough capacitance that an in-flight program (≤ 2.4 ms) completes;
  - store the commit decision redundantly, so that one degraded record cannot regress it.

**Follow-up:** the owner chose to design premise R out rather than rely on trials (2026-12-01); see [Designing out premise R](#designing-out-premise-r-g1c).

**Targeted mutation checks of the fault injection:** six mutants, all killed:
- no torn slot erase;
- torn erase ignoring `unstable`;
- no marginal RP;
- no invalid RP;
- untorn scrub;
- untorn `write_record` erase.

### Designing out premise R: G1c

The owner's direction (2026-12-01): prefer designing premise R out over relying on hardware trials, which give evidence but no universal guarantee. This is research, not a mandated implementation.

**Conservative interruption model.** Every G1c run sets `reprogram_torn='invalid'`, and the conservative profile adds `erase_torn=True, gen_rot=1`:
- an interrupted program of a record slot leaves it unreadable or marginal;
- an interrupted erase leaves the old record marginal;
- any one generation may become unreadable.

The magic byte was already modelled without premise R: its torn outcomes are adversarial, and a solid value is never re-programmed.

**G1c, `Cfg(firm='copy', slots=S)`.** The default `firm='rp', slots=2` is P exactly as researched.

| Rule | Code | Why |
|---|---|---|
| Never re-program a written record | `repersist()` | Nothing can degrade a record once it is programmed |
| Before acting, scrub torn slots, then **append a copy** (seq + 1) of the authoritative record to a blank slot | `scrub_others()`, `blank_slot()`, `write_record(firm=True)` | A torn copy leaves the authoritative record as it was, and nothing has acted on it yet |
| **Erase valid records only after a newer record was programmed completely in this session**, then erase all of them | `collect()` | Which valid record is solid can't be observed. A record completed in this session is solid and has the highest seq. Consequence: whenever Launcher acts, the store holds exactly one record |
| With no blank slot, **stop** (`wait:no-blank-record-slot`) | `SafeStop` | Erasing a valid record to make room is unsafe (mutant `reclaim_valid`) |
| A copy is not a new decision, so INV4 (a decision-time check) skips it | `write_record(firm=True)` | G3c still re-verifies g′ before any overwrite. Without the exemption the model reports INV4 on copies |

**Premises G1c needs [I]** (all already assumed by P):
1. a record program that completes is solid;
2. an interrupted program or erase affects only the slot being written;
3. a torn record reads invalid or as its intended content (CRC), never as other valid content;
4. each slot is its own erase unit.

*Implicit, identified 2026-12-02:* a slot that reads blank holds no record (**premise B**). `scrub_others()`, `collect()` and `blank_slot()` test `s.lra[i] is not None`, the true contents, so every G1c result in this README assumes it. It fails in the byte-level model; see [premise B](../../docs/research/guest-environments.md#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02) in the findings.

**Results** (`results/premise-r-runs.txt`):

| Configuration | Faults | Safety (INV1–4, INVR) | Stops |
|---|---|---|---|
| P with G1, no premise R (reference) | exhaustive 3 | INV1, INV2, INV3 | — |
| P with G1 + B1′ keyboot, no premise R | exhaustive 3 | INV1, INV2, INV3 | — |
| G1c, 3 slots / 4 slots | exhaustive 5 (93,213 / 135,961 nodes) | **clean** | yes |
| G1c, conservative profile, 3 slots | exhaustive 4 | **clean** | yes |
| G1c, conservative profile, 4 slots | exhaustive 5 (1,231,961 nodes) | **clean** | yes |
| G1c, conservative + resident + B1′; target corrupted mid-switch; 3 body blocks B→A→B | exhaustive 4 | **clean** | yes |
| G1c, conservative profile, 100k random runs, ≤ 12 faults, seed 7 | — | **clean** | did not converge: 3 slots 2,664; 4 slots 205; 8 slots 0 |

- **`reprogram_torn` has nothing to act on in copy mode:** outcomes are identical with `'none'` and `'invalid'` (a test checks this).
- **Liveness: the first stop needs exactly S − 1 faults** (S = 2–5, both profiles).
  - Each fault that lands between a completed program and `collect()`, or that tears a copy which then reads valid, leaves one more record the protocol may not erase.
  - **This is inherent:** any valid record the protocol chose to erase could be the only solid one an earlier session acted on. Only premise R, or knowledge of which program completed, avoids it [I].
- **Stops are checked, not assumed safe.** From a stopped state the explorer:
  - checks the guest or resident that any next reset would boot, under every read resolution (`check_stopped()`);
  - retries Launcher if the stopped session changed flash (it scrubbed a slot). Launcher on the same state with other reads is already explored as a sibling branch.
- **Livelock:** with a power cut after every k flash operations, G1c needs k ≥ 6, against k ≥ 3 for G1. A copy costs an erase, a program and the cleanup.
- **Examined and rejected:**
  - **B1′ alone** keeps G1, and fails (table above).
  - **Copying into the only other slot** is the old `rp_other_slot`. With G1c's rules, 2 slots are safe but stop after one fault.
  - **"Reclaim superseded decisions"** erased records older than the authoritative record's predecessor. It was implemented, never fired because `collect()` already removes them, and was dropped as an equivalent mutant.
- **Not modelled:**
  - witnesses as a second commit record (magic byte or sector 0 state; the stock keyboot would still boot under a regressed record, so they'd need B1′);
  - write hold-up hardware;
  - log-structured packing of many records per sector (modelled since in the [slot study](#g1c-slot-study-owner-adopted-baseline-8-slots)).

**Targeted mutants of G1c** (built in; 3 slots):

| Mutant | Result |
|---|---|
| `no_RP`: act without firming | **killed** (INV1, INV2, INV3) |
| `reclaim_valid`: erase the oldest valid record to make room | **killed** (INV2, no-record) |
| `copy_no_scrub`: append without scrubbing torn slots | safety-equivalent: stops only (a torn copy that reads invalid blocks the store; test) |
| `no_gc`: never erase superseded records | safety-equivalent: stops with no faults at all |

**Targeted mutation check of the new code** (scratch copies, full test suite): 10 of 10 killed:
- scrub valid slots;
- target any non-authoritative slot;
- cleanup also erases the new record;
- cleanup before the program;
- no INV4 exemption for copies;
- copy mode re-programs in place (killed by three targeted tests; the exploring tests run too long under it);
- `SafeStop` not caught;
- the stopped-state boot check ignored, and no retry after a stop that scrubbed (both killed by harness tests added for them).

**Model changes, defaults unchanged:**
- `Cfg(slots, firm)`: an S-slot record store; `__repr__` adds `/records=copyxS` only for non-defaults.
- `pick_slot()` keeps the two-slot rule.
- `SafeStop` reports a `wait:` status.
- `explore()` records `wait:` stops and keeps exploring out of them.
- **Old results reproduce byte-for-byte:** `--suite all --depth 4` equals `suite-all-depth4.txt`, and `deep_runs.py` equals `deep-runs.txt`.

### G1c slot study (owner-adopted baseline: 8 slots)

**Owner decision, 2026-12-01:** G1c is the preferred research direction for record firming, accepting less automatic recovery in exchange for stronger modelled data-preservation guarantees. **Eight slots** is the initial research baseline. This is research, not a production flash layout or an approved architecture.

Every row drops premise R (`reprogram_torn='invalid'`). "Conservative" adds torn record erases and one unreadable generation. Output: `results/slot-study.txt`.

**Slot counts** (one independently erasable 4 KiB sector per slot):

| S | Flash | Worst-case faults before an automatic stop | Hottest sector, erases per switch: first blank / rotation | Switches until that sector reaches 100k cycles | Worst cleanup before a stop | Random fault storms not converged (100k runs, ≤ 12 faults) |
|---|---|---|---|---|---|---|
| 3 | 12 KiB | 2 | 3.00 / 2.00 | ~33k / ~50k | 3 erases, ≤ 0.9 s | 2,664 |
| 4 | 16 KiB | 3 | 3.00 / 1.50 | ~33k / ~67k | 4 erases, ≤ 1.2 s | 205 |
| **8** | 32 KiB | 7 | 3.00 / 0.75 | ~33k / ~133k | 8 erases, ≤ 2.4 s | **0** |
| 16 | 64 KiB | 15 | 3.00 / 0.38 | ~33k / ~267k | 16 erases, ≤ 4.8 s | 0 (the run's 12-fault budget is below 15) |

- **The same for every S:**
  - an uninterrupted switch writes 3 records: 3 programs and 6 record erases (each record is erased before it is programmed, and its predecessor is cleaned up). That's about 0.3 s typical and 1.8 s worst case of record-store time [datasheet timings: 4 KiB erase 50 ms typ / 300 ms max; page program 0.6 / 2.4 ms];
  - recovery after **one** interruption anywhere in a switch, with marginal cells read either way: 1 session, ≤ 7 record erases, 3 programs, 18 flash operations;
  - livelock: a session needs at least 6 uninterrupted flash operations to make progress.
- **The fault bound is S − 1** [model]: exhaustive first stops for S = 2–5 (`premise-r-runs.txt`); for S = 8, exhaustive with no stop up to 5 faults (152,732 nodes) plus a constructive witness that stops after exactly 7 torn copies; for S = 16, the witness stops after 15.
- **Worst cleanup before a stop:** after S − 2 torn copies, the next uninterrupted session erases all S slots once. Recovery time therefore grows with S, by one sector erase (≤ 0.3 s) per slot.
- **Endurance [S/I]:** 100k program/erase cycles per sector is the GD25Q64C datasheet figure; this board's in-package flash is GD25Q64-class, exact part unknown. Taking the first blank slot (as researched) concentrates wear on two sectors (3 erases per switch). **Rotation** (`pick='next'`: append into the next blank slot after the authoritative one) spreads it evenly, and is safe (exhaustive: 3 slots conservative to 4 faults; 4 slots to 5 faults). With 8 rotating slots the record store wears more slowly than the guest-slot sectors it protects, which are rewritten about once per switch [I].

**Owner-assisted recovery when no blank slot remains** (`reserve=V`; modelled):
- **What stops:** automatic G1c stops (`wait:no-blank-record-slot`) without writing. The model checks every later boot from the stopped state (`check_stopped()`).
- **What the owner may do:**
  1. **Remove the likely cause first.** S − 1 interruptions before one session completes points to a power problem.
  2. **Confirm one reserve-slot session.** Launcher appends the firm copy into a **reserve slot**: blank, never used by automatic sessions. Once that copy completes, the normal cleanup erases every other slot.
  3. Read-only actions (reads, host backups) at any time.
- **Model results:** exhaustive, no safety violations (3 + 1 conservative to 4 faults; 2 + 2 to 4 faults). An unresolved stop needs **S + V − 1** faults (2+1: 2, 3+1: 3, 2+2: 3, 3+2: 4). Random storms: 3 + 1 leaves 189 of 100k unconverged (44,193 owner confirmations); 8 + 1 never needed the owner.
- **Trade-off:** a reserve gives no more worst-case tolerance than S + V automatic slots. It turns the last V slots into an owner checkpoint, an alarm for a fault storm. Two policy mutants, neither affecting safety:
  - `reserve_auto` lets automatic sessions use the reserve too, which delays the checkpoint until the whole store is full (the same as S + V automatic slots);
  - `reserve_unused` leaves stops unresolved after S − 1 faults.
- **Never safe, even for the owner:**
  - erasing or formatting the record store;
  - choosing a record because it "looks right" (which record is solid cannot be observed);
  - erasing the oldest record to make room (mutant `reclaim_valid`, killed);
  - writing back an old copy of the record store.
- **If the reserve is used up,** the device stays in the checked stopped state. The only remaining path is outside the protocol: a host full-image restore, an explicit owner decision that can lose writes made since that image.
- The combination with rotation, interrupted reserve writes, re-arming and the no-reserve state are modelled in the [preferred configuration](#preferred-research-configuration-8--1-reserve-rotation-historical-baseline) section below.

**Log-structured packing** (`per_sector=E`: K sectors of E record entries; ordered by log position):
- **Correlated faults are modelled explicitly:**
  - erases work on whole sectors, and a torn sector erase leaves **every** record in it marginal;
  - with `disturb`, a torn entry program can also leave every other record in its sector marginal (program disturb).
- **Results** [model]:

  | Shape (K × E) | Flash | Entries | First automatic stop: no disturb / disturb | Hottest sector, erases per switch: no disturb / disturb |
  |---|---|---|---|---|
  | 2 × 2 | 8 KiB | 4 | 2 / 1 | 1.50 / 3.00 |
  | 2 × 3 | 8 KiB | 6 | 3 / 1 | 1.00 / 3.00 |
  | 2 × 4 | 8 KiB | 8 | 4 / 1 | 0.75 / 3.00 |
  | 3 × 2 | 12 KiB | 6 | 4 / 2 | 1.50 / 3.00 |
  | 4 × 2 | 16 KiB | 8 | 6 / 3 | 1.50 / 3.00 |
  | 3 × 3 | 12 KiB | 9 | 6 / 2 | 1.00 / 3.00 |
  | G1c, 8 slots (for comparison) | 32 KiB | 8 | 7 | 3.00 (0.75 rotating) |

  - **First stop = (K − 1) × E faults without program disturb, and K − 1 with it.**
  - Safety, exhaustive to 4 faults, conservative profile: 2 × 4 and 3 × 2 clean; 2 × 2 with disturb clean.
  - Random storms (100k, ≤ 12 faults, conservative, seed 7): 2 × 4 leaves 107 unconverged, 4 × 2 leaves 1, and 4 × 2 with disturb 233. G1c with 8 independent slots leaves none.
  - Livelock: packing without disturb needs only k ≥ 4 uninterrupted operations per session (an append into an open sector needs no erase), against k ≥ 6 for G1c.
- **Correlated-failure findings:**
  1. **G1c's ordering rule is unsafe with packing.** A torn entry that shares a sector with valid records cannot be scrubbed. A later copy numbered "authoritative seq + 1" can tie it, and a later boot can then regress to the torn decision and re-stage over the guest's writes (INV3 at 3 faults, 2 × 4; mutant `pack_seq_readable`, with a deterministic regression test). **Fix in the model:** order by log position, so a new entry follows every occupied entry, readable or not. A real encoding (per-sector epoch plus entry index) that survives torn headers is not modelled [I].
  2. **With program disturb, appending into a sector that holds any record is unsafe** (INV2 at 1 fault; mutant `same_sector_append`). The store then holds one record per sector, and **packing is G1c with K slots**: the extra entries buy no fault tolerance, and no wear benefit.
  3. **Without disturb, entries do add tolerance and cut wear** (2 × 4 in 8 KiB: 4 faults, 0.75 erases per switch on the hottest sector), but always less tolerance than the same number of independently erasable slots ((K − 1) × E < K × E − 1).
  4. **Whether an interrupted page program can disturb other records in the same sector on this flash is unknown [?].** The datasheet covers completed partial-page programs only. Until that is shown on hardware, the conservative reading is one record per sector, so **logical entries should not be counted as fault tolerance.**
- **Packing mutants, all killed:**
  - `pack_seq_readable`: INV3 at 3 faults;
  - `same_sector_append` under disturb: INV2 at 1 fault;
  - cleanup that also erases the new record's own sector (`gc_own_sector`): INV2 at 1 fault;
  - scrubbing a sector that still holds a valid record (`scrub_any_sector`): INV2 at 2 faults.

**Liveness without premise R:**
- **The worst-case bound stays S − 1** (or (K − 1) × E for packing without disturb). It is inherent without R: whichever valid record the protocol erased could be the only solid one. Only more independently erasable slots raise it.
- **More slots:** at 8 slots, none of the 100k random storms of up to 12 faults failed to converge.
- **Re-read scrub** (`reread`): a record that reads both ways within a session is torn, so it can be scrubbed unless it is authoritative.
  - Safe in the model (3 slots, conservative, exhaustive to 4 faults), because a completed program always reads valid (premise 1). The mutant that also scrubs a solid record (`reread_any`) is killed (INV2 at 2 faults).
  - Detection can fail, so the worst case is unchanged (2 and 3 faults for 3 and 4 slots). The average gain is small: 2,664 → 2,604 unconverged runs (3 slots), 205 → 192 (4 slots). Not worth its complexity on its own [I].
- **Rotation** changes wear only.
- **Owner reserve** converts stops into owner checkpoints (above).
- **Livelock is unchanged for every S** (k ≥ 6): progress under periodic power cuts depends on how much one session gets done, not on the number of slots. Packing without disturb lowers it to k ≥ 4.
- **Not modelled:** write hold-up hardware. If an in-flight program can always complete, "completed" becomes observable, which is what premise R stood in for [I].

**What G1c still requires [I]:**
1. A record program that completes is solid: it always reads valid.
2. An interrupted program or erase affects only the slot being written (with packing and no disturb: only the entry being programmed).
3. A torn record reads invalid, or as its intended content; never as different valid content (CRC acceptance).
4. Each slot is its own erase unit and its own failure domain.
5. With packing: log order survives torn entries.
6. *Implicit, identified 2026-12-02:* a slot (or, with packing, an entry) that reads blank holds no record (premise B, above).
7. P's other assumptions still apply: faults happen only between Launcher's flash operations; SD durability; the symbolic crypto model.

**What these model results do not establish:**
- physical flash-write durability (premise 1 is assumed, not measured);
- independence of physical failure domains (premises 2 and 4: sectors can share a block, the charge pump, the page buffer);
- correct CRC-based acceptance under every corruption (premise 3: a CRC has a non-zero miss rate);
- SD durability (review item 3, below);
- cryptographic implementation correctness (review item 4).

**Model changes, defaults unchanged:**
- `Cfg(per_sector, disturb, reserve, pick, reread)`: G1c-only, and rejected for `firm='rp'`. `__repr__` changes only for non-defaults.
- `run_session(owner=)`: an owner-confirmed session.
- `explore()` adds an owner-checkpoint branch, and `random_runs()` an owner confirmation, only when `reserve > 0`.
- `resolutions(s, cfg)` adds a `reread` choice only when `reread`.
- **Old results reproduce byte-for-byte:** `--suite all --depth 4`, `deep_runs.py` and `premise_r_runs.py`.

**Targeted mutation checks** of the new code (scratch copies, full test suite): **17 of 17 killed**:
- the reserve ignored by automatic sessions;
- rotation disabled;
- re-read scrubbing any record, or ignoring the session's read;
- a packed sector scrubbed when *any* (not every) record in it is torn, or the authoritative record's own sector scrubbed (killed by a re-read + packing test added for it);
- the disturb restriction removed;
- cleanup erasing the new record's sector;
- no erase before a sector's first entry;
- packing numbered "authoritative + 1";
- no disturb torn variants, or disturb affecting nothing;
- an untorn sector erase;
- no owner branch in `explore()`, or the owner session not marked as one;
- `random_runs()` never confirming;
- no `reread` choice in `resolutions()`.

### Preferred research configuration (8 + 1 reserve, rotation): historical baseline

**Owner decision, 2026-12-01:** protocol G1c (firm by copy, never re-program a record); **8** independently erasable automatic record slots; **1** owner-confirmed reserve slot; **rotating** allocation across the 8; sector packing kept as a non-default alternative. That is 36 KiB at one 4 KiB erase sector per slot. It is a research baseline, not a production flash layout; a production implementation needs a separate design and implementation authorization.

**Status (2026-12-02): historical baseline.** This was an approved research baseline, never a production architecture, and no production record-store configuration has been chosen. Every result in this section rests on **premise B**: `scrub_others()`, `collect()` and `blank_slot()` decide on a slot's true contents (`s.lra[i] is not None`), so the model assumes that a slot that reads blank holds no record. In the byte-level model a blank-reading slot can later read valid, and G1c with a rule that decides from reads loses writes at 4 faults. The model, `preferred_config.py` and `results/preferred-config.txt` are unchanged and remain reproducible; read them as results under that original fault model. Counterexample, consequences and candidate mitigations: [premise B](../../docs/research/guest-environments.md#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02) in the findings.

**Why a separate study.** The slot study ran rotation and the reserve separately: `pick='next'` at 3 and 4 slots, and `reserve` with `pick='first'` at 2 + 2, 3 + 1, and in random runs at 8 + 1. It reached owner checkpoints only with 2–3 automatic slots. Nothing ran `Cfg(slots=8, reserve=1, pick='next')`, and the reserve's behaviour after an interrupted reserve write, after a successful recovery, and with no reserve left was described in prose rather than checked. `models/preferred_config.py` checks it; output in `results/preferred-config.txt`.

**Model changes** (defaults unchanged):
- **`blank_slot()`:** an owner-confirmed session appends into a reserve slot **only when no ordinary slot is blank**. Found by combining the two variants: under rotation, "the next blank slot after the authoritative one" could be the reserve even after the session's own scrub had freed an ordinary slot. Safety was unaffected, but it spent the reserve needlessly. With `pick='first'` the order was already ordinary-first, so no earlier result changes.
- **`explore(s0=, mode=)`:** start the exhaustive search from a given state, booted by Launcher (`'L'`) or by any reset (`'O'`, as after a fault). It searches out of a full store without first spending the 7 faults that fill it, which is beyond exhaustive reach at 8 slots.
- **Earlier results reproduce byte-for-byte** with the changed model (CPython 3.15.2): `--suite all --depth 4`, `deep_runs.py`, `premise_r_runs.py` and `slot_study.py`. All four were first re-run with the unchanged model too, to check PR #31's outputs: identical.

**Provenance:**
- Run 2026-12-01 with CPython 3.15.2, standard library only, from `models/`: `python3 -I preferred_config.py > ../results/preferred-config.txt`. Deterministic: exhaustive DFS plus random runs with `seed=7`. Wall time 942 s on the author's machine, alongside other model runs; per-section timings go to stderr.
- SHA-256: `preferred_config.py` `334e79a19b94661b20b5867090ed4aa7c125143fd8e7fbe248820d99c73f6cd2`; `txn_model.py` `1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84`; output `results/preferred-config.txt` `3b5b0a9bfeb3d0c8ebaa1aa977685f138f14f93ecd8f275a0c69cb0a91130614`.
- Upstream revisions and datasheet: as for the rest of the models (tables above; GD25Q64C Rev 3.0 for the endurance and timing figures).

**Results** [model; premise R dropped throughout; "conservative" adds torn record erases and one unreadable generation]:

| Check | Result |
|---|---|
| Exhaustive from a fresh store, marginal programs, to 6 faults | 270,446 nodes; **no safety violations**; no stop |
| Exhaustive, conservative, to 5 faults | 571,791 nodes; **no safety violations**; no stop |
| 100k random storms, ≤ 12 faults, 4 intents, seed 7, conservative | 80,563 ok; 10,067 and 9,370 safe refusals (SD absent, target unreadable); **0 not converged, 0 owner confirmations** |
| 2 + 1 and 3 + 1, rotation, conservative, exhaustive to 4 faults | 332,314 / 218,677 nodes; **no safety violations**; owner checkpoints reached; first unresolved stop at **2 / 3 faults = S + V − 1** |
| Out of a full 8 + 1 store (7 torn copies), any reset: to 2 more faults; conservative, to 1 | 181,936 / 31,734 nodes; **no safety violations**; an unresolved stop after 1 more fault |
| Out of a full 2 + 1 / 3 + 1 store, conservative, any reset, to 3 more faults | 124,748 / 211,034 nodes; **no safety violations** |
| Constructive witness at 8 + 1 | 7 torn copies stop the automatic protocol; a torn reserve copy that reads valid leaves both sessions stopped: **8 = S + V − 1 faults** |
| Livelock (power cut every k operations) | k ≥ 6, unchanged |

- **The exact bound 8 at this size is inferred** [I]: exhaustive search excludes any stop below 7 faults (to 6), witnesses reach 7 (a checkpoint) and 8 (unresolved), and the small analogues match S + V − 1 exhaustively.
- **Modelled erase frequency** (48 uninterrupted switches): 0.75 erases per switch on each of the 8 ordinary sectors, **0** on the reserve (8 + 1 first blank: 3.00 on two sectors). An owner recovery adds 2 reserve erases (before its program, and the cleanup that re-arms it). In the same model each switch also issues, outside the record store: 1 erase of the guest slot's sector 0 and 1 program of it, 1 rewrite of each image unit, of `data` and of `nvs`, 2 magic-byte programs and 0.98 SD captures. These are counts of modelled operations, not endurance.
- **Recovery cost, the same as in the slot study:** after one interruption anywhere in a switch (conservative), 1 session, ≤ 7 record erases, 3 programs, 18 flash operations; the worst cleanup before a stop (after S − 2 torn copies) erases 8 record sectors, none of them the reserve.

**The reserve, question by question** [model]:

1. **Initiation.** A full store (7 torn copies that read valid, enable pending) stops the automatic session with no flash operation and the state unchanged; every later boot (all resets, all reads) is checked safe. Over all 256 reads of that state, the next session stops in only 1; it continues after scrubbing a copy that reads invalid in 127 and finds the device stable in 128. The owner-confirmed session then runs `erase-lra8 prog-lra8 gc-lra0 … gc-lra7 magic:=E9` and leaves only the reserve holding a record.
2. **Interrupted reserve write** (torn erases modelled; next boot with every torn record reading valid):

   | Interrupted at | Next boot |
   |---|---|
   | `erase-lra8` (crash or torn); `prog-lra8` crash before, or torn so the copy reads invalid | automatic stop; the owner may confirm again |
   | `prog-lra8` torn so the copy reads valid | unresolved: both sessions stop, writing nothing |
   | `gc-lra0` (crash before, or torn): copy complete, no cleanup erase finished | unresolved |
   | `gc-lra1` onwards, `magic:=E9` | automatic sessions continue |

   Every boot from every one of these states is safe.
3. **Re-arming.** No separate step: the next completed record program's cleanup erases the reserve. On the next switch: `erase-lra0 prog-lra0:LEAVINGB->A gc-lra8`. Until then a storm that fills all 8 ordinary slots (8 torn records) leaves both sessions stopped with no reserve left: still 8 faults, but with no usable checkpoint before the last. From the recovered state of the small analogues, the first unresolved stop is at S faults (2 + 1: 2; 3 + 1: 3). Re-arming inside the owner session is not modelled.
4. **No usable reserve.** Both sessions stop with no flash operation, and every boot is checked safe. Over all 512 reads of the consumed store, the next session continues in 510; in 1 the reserve's torn copy reads invalid, is scrubbed, and the owner may confirm again; in 1 it stays stopped. Beyond that only a host full-image restore remains, outside the protocol and not modelled.

**Regression tests** (`PreferredConfiguration`, 8 tests, about 1.3 s; the suite goes from 50 to 58):
- rotation spreads erases evenly over the 8 ordinary slots (6 each over 8 switches) and never erases the reserve;
- initiation: a full store stops with no write, every boot is safe, only the owner-confirmed session uses the reserve, with the exact operations above;
- an owner session takes an ordinary slot its own scrub freed and keeps the reserve (the fix);
- every crash point and torn outcome of the reserve write, classified as in the table, every boot safe, and a stopped owner session writes nothing;
- re-arming by the next switch's cleanup;
- no usable reserve, reached both ways (consumed reserve; a storm before re-arming): both sessions stop with no write, every boot is safe, and the stop clears when a torn copy later reads invalid, including the reserve's own;
- 2 + 1 and 3 + 1 with rotation and torn erases, exhaustive to S faults: owner checkpoints reached, no safety violations, first unresolved stop at exactly S + V − 1;
- out of a full 3 + 1 store, conservative, any reset: with no further fault the owner resolves every stop; one more fault can leave an unresolved stop; no safety violations; starting with any reset explores more than starting in Launcher.

**Targeted mutation checks** (scratch copies, full suite): **8 of 8 killed**:
- the pre-fix owner rule (reserve first under rotation);
- automatic sessions allowed into the reserve;
- the owner session never falling back to the reserve;
- `explore()` ignoring `s0`; ignoring `mode`;
- cleanup never erasing the reserve (no re-arm);
- scrub never touching the reserve;
- rotation off.

**Limits:**
- G1c's premises still apply unchanged (see [What G1c still requires](#g1c-slot-study-owner-adopted-baseline-8-slots)); none is established by these runs.
- **Premise B** (identified 2026-12-02) is assumed throughout: cleanup decides on true slot contents. Without it, G1c with a read-only rule loses writes at 4 faults, and the candidate fixes change the wear figures above (F1 at 8 + 1: 1.625 on the hottest ordinary slot and 1.0 on the reserve). Neither the reserve questions nor the 8-fault worst case have been re-checked with any fix. See the status note at the top of this section.
- The owner's investigation, the confirmation UI and its authentication are not modelled. Owner-confirmed sessions are interrupted like any other, so no result depends on the investigation succeeding, and none shows recovery from a hardware fault outside the premises.
- After a stop that a Launcher session reached by scrubbing, a guest boot is checked (`check_stopped()`) but the sessions after it are not explored; the searches that start out of a full store with any reset cover the main case.
- Faults still land only between Launcher's flash operations.

### Review item 3: SD durability (assumption kept, not modelled)

**What the model assumes.** A capture is `sd-file` (the generation file, written and read back) followed by `sd-commit` (an atomic A/B manifest/head update). In other words:
1. a file that was synced, closed and read back survives a later power cut;
2. an interrupted manifest update leaves either the old or the new manifest valid;
3. a power cut while writing one file never damages files that were already committed.

**What the sources say, read 2026-12-01:**

- **FatFs application note, "Critical Section"** (<https://elm-chan.org/fsw/ff/doc/appnote.html>) [V].
  - An interrupted write "can break" the FAT structure. A cross link can lose the object being changed.
  - Otherwise: file data being rewritten can collapse; an appended file returns to its initial state; a new file is gone or left empty.
  - "Each case does not affect any file not opened in write mode". That is a filesystem-level claim; it assumes the medium itself behaves.
- **`f_sync`** (<https://elm-chan.org/fsw/ff/doc/sync.html>) [V]: flushes cached file information and "minimizes the risk". Data after the last sync is lost.
- **`f_rename`** (<https://elm-chan.org/fsw/ff/doc/rename.html>) [V]:
  - The documentation makes no atomicity promise.
  - In ESP-IDF v5.5.4's FatFs R0.15 (`ff.c`, `f_rename`), it registers the new entry, removes the old one, then `sync_fs()`. That's a non-atomic critical section: an interruption can leave both entries or a cross link.
  - **So a write-then-rename commit is not atomic on FatFs** [V code].
- **SD cards** [S, by analogy; no SD-card-specific study found]:
  - A card's controller can lose or corrupt data *other* than the sector being written when power fails mid-write. Examples: paired pages in MLC/TLC NAND, or mapping-table updates.
  - Sources: US patent 8,473,814, "MLC self-RAID flash data protection scheme" (paired pages); and arXiv:1805.00140, "Investigating Power Outage Effects on Reliability of Solid-State Drives" (previously completed writes corrupted by a power fault, on SSDs).
- **No SD-card or FatFs guarantee** was found that a synced and read-back file survives a power cut during a *later* write [?].

**Consequences for P:**
- **Ordering:** P orders "SD commit (P4) before STAGING (P5) before overwriting the outgoing data (P6)". That's necessary, but it doesn't make the SD copy durable.
- **G3c re-verifies g′ at every STAGING session start.** That detects a capture lost to a power cut *before* the outgoing data is overwritten (and re-captures it while the data is still live).
- **The window that stays open:** a later write (another capture or a manifest update) damages an already-committed generation after the outgoing data is gone.

**Status:** an explicit, unvalidated assumption.
- **Mitigations:**
  - keep a host replica;
  - use A/B manifests with CRC and seq, not rename;
  - never write to the SD card while an un-replicated generation is the only copy;
  - prefer USB power for switches.
- **Validation:**
  - **Host:** FatFs on a file-backed disk with power-cut injection between sector writes.
  - **[HW]:** a power-cut rig on the actual card type.

### Review item 4: scope of the crypto model

- **`crypto_model.py` now opens with a scope statement:**
  - symbolic labels only;
  - no encryption;
  - no proof about any real construction, encoding, RNG or implementation.
  It also lists what a real design needs. The model's output is unchanged.
- **Tracked SHA-256 after this change:** `27ec01ee83563aff118c1fec09f42298188d7bab9ad3d5772ec2d1439600f2e0`. The original was `9ced170a…fc13`; the only difference is the docstring.

## Byte-level fault harness (track C, 2026-12-02)

A host-side, stdlib-only research prototype under [`harness/`](harness/). It is **not** product code, not a mandated implementation, and never a `cardlab` dependency. Every result below is **[model]**: a statement about the protocol as rendered at byte level under the named fault assumptions, not about silicon, an SD card, or this board's flash.

### Why it adds value

`txn_model.py` makes some decisions from state an implementation cannot observe:
- `scrub_others()`, `collect()` and `blank_slot()` test `s.lra[i] is not None`, the slot's true contents, while code can only read it;
- `leave_P()` re-disables only if `ctx.s.magic != '00'` (true state, including a marginal magic);
- `stage_P()` skips sector 0 or a unit on true identity;
- marginal cells are all-or-nothing and exist only in records and the magic byte; data units are never marginal ([Limitations](#limitations) item 1); SD commits are atomic.

The harness renders the same protocol so that **every decision reads bytes**. Each place where the abstract model peeks becomes a named `Policy` choice: `'oracle'` reproduces the abstract model (for differential testing), the others are implementable rules. The protocol is ported from `txn_model.py` with the same op names; the reserve rule follows PR #33 (an owner session uses the reserve only when no ordinary slot is blank; identical to `main` for the first-blank configurations compared here).

### What is modelled (each fault an explicit, named assumption)

| Layer | Model | Labels |
|---|---|---|
| Flash (`nor.py`) | Sparse 8 MiB NOR, 4 KiB erase sectors, AND-only programs in transactions of at most 64 B that never cross a 256 B page (ESP-IDF, see [review item 1](#review-item-1-in-place-re-programming-and-record-slot-erases)); cells carry charge 0–4, so interrupted operations leave weak cells; optional 8 MiB backing file in a temporary directory | [I] semantics |
| Interrupted program | `prefix`, `bits` (a torn byte), `weak1`–`weak3` (cells part-charged) | [I] |
| Interrupted erase | `weak1`–`weak3` (looks erased at one threshold, old content at another), `partial`, `zero`, and from Renesas AN500 §6.2: `preprog` (pre-program cut: "some cells programmed, some erased") and `overerase` (may "appear fully erased") | [I]; AN500 is [V vendor, generic NOR] |
| BITLINE (optional) | While a sector holds over-erased cells, a programmed 0 elsewhere in its physical block may read as 1, until that sector is erased to completion (AN500 §6.2, "very low probability"; physical blocks "typically 1 to 8 Mbit", usually not in datasheets) | [V vendor statement]; no data for the GD25Q64-class part [HW] |
| Reads | R-CORR: one threshold per sector per boot, lowest or highest (the abstract "marginal" lifted to bytes); R-THRESH: any threshold (nested, physical); R-BIT: the per-bit pattern "the magic reads 0xE9, the rest reads old" | [I], increasingly adversarial |
| SD (`sdcard.py`) | SD-ABSENT; SD-TORN (truncated file); SD-REVERT (synced, read-back writes of the interrupted session revert at the power cut); SD-ROT (`gen_rot`) | SD-REVERT is [S by analogy, SSD/MLC sources] |
| Process | Power cut before any operation, between an erase and its program, between program transactions, or inside one primitive under each fault model; then every reset class and read resolution | — |

AN500 Rev.A1 (2024-02-13), <https://www.renesas.com/en/document/apn/nor-flash-memory-erase-operation>, PDF SHA-256 `2a85a4ef710efbf15e9467f4dfb5dae27eb67547725b2d1d6ee508fabbf48102`, read 2026-12-02 (text extracted locally; same file as the track-F note). The relevant statements: §1 three phases (pre-program, erase, recovery); §6.1 an asynchronous interruption leaves bits "Programmed, Erased, or Over-erased"; §6.2 cases a–c, "may appear fully erased, BUT … may not have a sufficient erase margin or be over-erased", over-erased bits leak on the shared bitline, "very low probability that certain cells in the surrounding physical block may be read incorrectly", a stored "0" can be "read / detected as '1'"; §6.3 flag the start of an erase, remember its address, restart it after reset.

### Differential check against `txn_model.py`

With `'oracle'` decisions, the abstract fault profile, and records programmed in one transaction (so a torn record is the abstract all-or-nothing marginal record):
- **Uninterrupted traces are identical** to `txn_model.py` (op names and statuses, six switches; 3 slots, 8 rotating, 8 + 1);
- **Exhaustive verdicts agree**: the same outcome kinds at depth 3 (3 slots), depth 2 (conservative profile; 4 rotating slots), and identical `STUCK:wait:no-blank-record-slot` counts. Node and `converged` counts differ by design: the byte model has more crash points per operation;
- **Erase costs reproduce the slot study** (6 record erases per switch; hottest sector 0.75 rotating, 3.00 first-blank, 8 slots).

### Findings

| # | Class | Faults | Assumption it needs | Witness test (`tests/test_byte_harness.py`) | Mitigation, and its result [model] |
|---|---|---|---|---|---|
| 1 | **Premise B: a record slot that reads blank can later read valid.** Under the README's stated rule "erase every non-blank slot that fails its CRC", a marginal copy that reads 0xFF escapes scrub and cleanup; its seq later exceeds the commit, a later boot regresses to a stale STAGING, and Launcher re-stages over B's writes (`INV3:lost-writes-of-B`) | 4 (3 and 4 slots, 4 and 8 rotating) | R-CORR marginal record (the abstract model's own), one-transaction records | `PremiseB.test_witness_a_blank_reading_copy_outranks_the_commit` | **F1** (track A: before the first append, erase every non-authoritative slot that does not read valid, *including blank-looking ones*) and **gc-all** (cleanup erases every other slot): clean to 4 faults (F1 also with 8 rotating slots, and to 3 faults under the AN500 erase faults); `PremiseB.test_f1_gc_all_and_the_oracle_rule_erase_the_hidden_copy`. Cost: 14 / 13 record erases per switch instead of 6; hottest rotating sector 1.62 / 1.50 erases per switch instead of 0.75 (about 62k / 67k switches to 100k cycles instead of 133k; 0.7 s typical, 4.2 s worst record-store time). *2026-12-02:* these are 8 + 1 figures; F1 also erases the idle reserve every session; F1 + dedup needs 11 ([qualifications](#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples)) |
| 1a | Records written as **two transactions with the check word last** remove the torn-*program* source (no torn program state reads both blank and valid; `codec.torn_study`), but **not** the torn-*erase* source (weak and over-erased erases read blank or old) | — | — | `PremiseB.test_two_transaction_records_remove_the_torn_program_source_but_not_torn_erases` | With the natural rule, 3 slots: clean to **5 faults** in the abstract profile (961,434 nodes, 632 s), and to 4 under R-THRESH with 1–3-level erase faults (276,087 nodes, 180 s); `searches.py --suite deep`. A bound, not a proof: torn erases still produce blank-then-valid slots. *Qualified 2026-12-02:* with an erase cut after one charge level a **5-fault counterexample** exists, so two-transaction records alone are not a premise-B fix ([qualifications](#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples)) |
| 2 | **P3's "read back, re-program until stable" skips the disable** when a marginal magic reads 0x00; on a later boot it reads 0xE9 and the outgoing guest boots under STAGING (`INV2`, then INV3) | 2 | R-CORR marginal magic (the abstract model's own) | `DisableReadBack.test_witness_read_check_lets_the_guest_run_under_staging` | Program 0x00 unconditionally (what `txn_model.py` effectively does by peeking): clean to 3 faults; `DisableReadBack.test_programming_0x00_unconditionally_firms_the_magic` |
| 3 | **Verified-skip (G4) on marginal units.** A torn unit program that reads complete on one boot is skipped, the switch commits, and the guest runs on cells that read otherwise on another boot (`INV1w`, and hard `INV1` under the other read; random runs also reach `recovery:active-image-damaged`) | 1 | Marginal cells in data units (not modelled by `txn_model.py`) | `VerifiedSkipOnMarginalUnits.test_witness_content_skip_commits_over_a_marginal_unit` | Rewrite every unit on resume (`skip='never'`): clean to 2 faults, at the cost of a full re-stage per resumed session (worse livelock). **But it conflicts with G5′:** with one unreadable generation, the live units are the target's only readable copy, and a torn rewrite destroys them (INV3 at 2 faults; `RewriteOnResumeVersusG5Prime`). `txn_model.py` sidesteps this only by disabling G5′ under `noskip`, which is its killed `strict_source` mutant. **`g5_recapture`** (capture the live units as a new target generation and re-point STAGING before rewriting, the G3c pattern) is clean to 3 faults. A progress log written after each unit completes would keep the skip sound instead [I, not modelled] |
| 4 | **AN500 BITLINE with all slots in one physical block.** One interrupted, over-erasing cleanup erase makes the solid authoritative record misread: the store reads empty (`STUCK:recovery:no-record`, owner needed), and the active guest boots while its own record misreads (`INV2m`, no protocol action) | 1 | AN500 §6.2 cross-block leakage | `An500Bitline.test_witness_one_fault_empties_the_store_for_that_boot` | **No INV1/INV3 found to depth 3** with G1c as specified. At 2 faults the **scrub erases the solid authoritative record** because it misreads as torn; in the witness the session re-writes the same decision and the active guest then boots with no readable record (`INV2 … record-none`). F1 does not change this. Slots one physical block apart: identical to no-BITLINE (`test_slots_in_separate_physical_blocks_are_not_victims`). Re-erasing blank-looking slots when the store reads abnormal (AN500 §6.3 without an intent flag): clears the leak in the witness and cuts `recovery:no-record` stops (`test_re_erasing_blank_looking_slots_clears_the_leak`); it cannot help when the over-erased slot reads non-blank |
| 5 | **R-BIT sector-0 resurrection.** A torn erase of the outgoing image's sector 0 can read as that image intact with the magic as 0xE9 ("magic erased first"), so it boots under STAGING. Also with G1c's oracle decisions: it is a property of P's single-byte bootability switch, not of an implementation choice | 1 | Per-bit adversarial reads (R-BIT); never under R-CORR or R-THRESH | `BitwiseMagicResurrection.test_witness_the_outgoing_image_boots_under_staging` | **kill_hash**: at P3, also clear the first byte of the appended SHA-256, which lives in another sector: clean to 2 faults under R-BIT, and no new outcome kinds to 3 faults under the abstract profile (`test_a_second_kill_byte_in_the_hash_sector_keeps_it_invalid`) |
| 6 | **SD-REVERT.** If the card reverts the interrupted session's synced, read-back writes, one power cut after staging began loses the outgoing environment's latest writes. A barrier alone is not enough: the revert also removes g′ from the manifest, and G3c only re-captures a listed generation | 1 | SD-REVERT [S by analogy] | `SdRevert.test_witness_one_power_cut_loses_the_outgoing_writes` | **sd_barrier** (never overwrite outgoing data in the session that captured it) **plus g3c_absent** (G3c also re-captures when g′ is missing and the live data is still wholly the outgoing environment's): clean to 3 faults; each alone fails at 1–2. `SdRevert.test_barrier_and_g3c_absent_recapture_before_any_overwrite`. Cost: one extra Launcher boot per switch that captures. *Qualified 2026-12-02:* the barrier is clean by construction (`SD.settle()` makes every SD write durable at the next session), and `g3c_absent` reads unit tags that real partitions do not have ([assumptions](#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples)) |
| 7 | **Negative result: premise 3 (CRC acceptance).** No modelled tear, and none of 20,000 seeded random tears, read as a *different* valid record with CRC32 (either init), or with a 16-bit sum; magic-only checking fails on every sample. An all-0x00 slot (pre-program fault) is rejected by the magic | — | — | `TornRecordAcceptance` | Keep magic + CRC32 |
| 8 | **BITLINE fools the live-data checks (open).** With one unreadable generation, an interrupted, over-erasing *image-unit* erase leaks onto the outgoing environment's still-live `nvs` in the same physical block. G3c reads it as "already overwritten" and stages over the only readable copy (INV3). Found by the candidate rule set's random storms | 1 + one unreadable generation | AN500 BITLINE on the guest slot's block | `BitlineFoolsLiveDataChecks.test_witness_a_leak_makes_g3c_stage_over_the_only_copy` | **g3c_late** (G3c just before the first data unit, after the image erases have completed, as the hardening note already advised) closes this window (`test_g3c_after_the_image_units_recaptures_first`), but at 2 faults the same leak fools G5′ and a rollback overwrites the target's only copy (`byte-harness.txt`, suite `bitline-units`). **Unresolved [model]:** AN500 §6.3's remedy (an erase-intent flag kept outside the block, and re-erasing that sector first) or a fail-closed rule (never overwrite live data that reads garbage while no readable copy exists) are candidates, not modelled. *2026-12-02:* in a variant, `erase_first` closes both minimized witnesses and is clean to depth 3; not reviewed, not ported here ([qualifications](#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples)) |

**Agreement with track A** (independent: their scripts were not read or reused). The byte model reproduces the premise-B class from reads alone, at the same 4-fault bound for 3, 4 and 8 slots, and confirms that F1 removes it: clean to 4 faults with 3 slots and with 8 rotating slots, and to 3 faults under the AN500 erase faults. It adds two things track A's model cannot show: F1 does not help against BITLINE leakage (finding 4), and two-transaction records alone already remove the torn-*program* source of premise B, clean to 5 faults with the natural rule at no erase cost, but not the torn-*erase* source (finding 1a; qualified below).

**Disagreements with the abstract model**, all from decisions it makes on ground truth:
- G1c as researched relies on premise B. The README sentence "a real implementation erases every non-blank slot that fails its CRC" is not sufficient (finding 1);
- the slot study's wear and time figures assume cleanup knows which slots hold something; an implementable sound rule roughly doubles record-store erases and halves rotating endurance (finding 1);
- P3 must not be conditional on a read (finding 2); verified-skip is unsound once data cells can be marginal (finding 3);
- the abstract SD model cannot express a generation that vanishes from the manifest (finding 6).

### Candidate rule set (research only, not an approved design)

Tested together in seeded random storms: 8 + 1 rotating slots, two-transaction records, F1, unconditional disable, `skip='never'` with `g5_recapture`, kill_hash, sd_barrier, g3c_absent, the `byte` fault set, one unreadable generation and one SD revert; 20,000 runs of at most 8 faults for each of R-CORR (seed 7), R-THRESH (seed 8) and AN500 + BITLINE with slots one physical block apart (seed 9). **Result: not clean.** INV3 ends 4 of 20,000 runs under R-CORR, 4 under R-THRESH, and 35 under AN500 + BITLINE. Re-running the same seeds with one SD fault class at a time:
- **R-CORR is clean with SD-ROT alone and with SD-REVERT alone.** Its runs need both in one run: a revert undoes the re-capture made after a rot. That is a double SD media fault. Whether it counts as an accepted single-store loss, like `gen_rot=2` in the abstract model, is unresolved [?]; the harness's accounting forgets writes only for rot, not for revert.
- **The AN500 runs need only one unreadable generation plus BITLINE on the guest slot's block** (finding 8, open).
- *Corrected 2026-12-02:* **34** of the 35 AN500 runs are finding 8; **one** (run 8201) needs no BITLINE, only power cuts, an unreadable generation and an SD revert ([remaining counterexamples](#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples)).

- An earlier candidate without `g5_recapture` was **not** clean: those storms found the rewrite/G5′ conflict (finding 3), which the exhaustive search then reproduced at 2 faults.
- Random runs found the 1- and 2-fault classes above when their mitigations were removed, but not the 4-fault premise-B witness. The targeted exhaustive searches carry the weight.

### Provenance

| Item | Value |
|---|---|
| Date | 2026-12-02 (track C of the overnight research session, issue #9) |
| Python | CPython 3.15.2 for `results/byte-harness.txt`; the regression tests also pass under CPython 3.12.15 (CI). Standard library only |
| Determinism | Exhaustive DFS in a fixed order; the visited set holds 64-bit hashes of states (a collision, probability about n²/2⁶⁴, would prune one node); random runs use fixed seeds (7, 8, 9; codec study seed 1) |
| Commands | `cd research/guest-environments/harness && python3 -I searches.py > ../results/byte-harness.txt`; tests: `python3 -I -m unittest discover -s research/guest-environments/tests -v` |
| Runtimes | `searches.py` about twelve minutes (741 s) on one core; `--suite deep` about fourteen minutes; regression tests about 2 s; exhaustive depth-4 runs 35–90 s each. Peak resident memory about 2 GB (the depth-5 run, before the visited set was hashed); lower since |
| Abstract model compared | `txn_model.py` SHA-256 `bc07754dd7d7c00136f23c833d35d2d0f305fcd73c8ee869f66b103d0a897faf` (unchanged by this work) |

| File | SHA-256 |
|---|---|
| `harness/nor.py` | `0c6558e7aae53f45c9ef075dedb07bb72887e19faf6f399a206cf335326dd69d` |
| `harness/codec.py` | `7dc7ad58a060f7585c7a8b1668289639a6338c2139b5257a4be7f6a1d7eeff8a` |
| `harness/sdcard.py` | `6b3b7cf69dd998a1b3008837ad1f769ad72ea988417fd324498694df2f35678e` |
| `harness/system.py` | `3b3470f16a341dce52894da9669803fcf13c00e25e539e1d075f2cc63322aec0` |
| `harness/differential.py` | `4091500cb442137b99bdcb9516707b079bbd7f29c75044e4842bd6572a2ef8ea` |
| `harness/searches.py` | `6a496ba74844c7854764474dae305a9391916fa4ba30ab2a9352c40a5af1f382` |
| `tests/test_byte_harness.py` | `317a7a3ff2ee128c793c9234c2e53ab3c903a13f18867872f670114bef5ea6f4` |
| `results/byte-harness.txt` | `17769abddbddfbab823b88ecd6005b6292dd6644f94dc8ff856a7ce52632bb88` |

**Targeted mutation checks of the harness** (scratch copies, `test_byte_harness.py`): 19 of 19 killed, after one test was added for the only survivor of the first round ("INV3 counts a marginal live copy"). Mutants: torn programs leave no weak cells; torn erases do nothing; a completed erase keeps the leak; the leak crosses physical blocks; F1 trusts blank-looking slots; gc-all trusts blank-looking slots; `disable='always'` reads back first; kill_hash dropped; g3c_absent ignored; recover_blank does not re-read; verified-skip never compares; INV1w dropped; INV3 counts a marginal live copy; the barrier never pauses; crash variants omit faults inside primitives; g5_recapture ignored; `source()` never reports G5′; g3c_late never re-verifies; no CRC check.

### Limitations

- **A second model, not a measurement.** Charge levels, thresholds, BITLINE and SD-REVERT are adversarial abstractions; their plausibility on this board is [HW] (track F's E2, E3 and E7).
- **Bounds.** Exhaustive results hold to the stated depth only, mostly with 3 slots; 8-slot results come from depth-4 searches and random storms.
- **Reductions.** Only the first 256 bytes of each sector are stored (the code never reads beyond them); one data unit and one `nvs` unit; two body blocks; leak reads use one fixed pattern (the first byte of every 16-byte line reads 0xFF); R-BIT explores one targeted pattern, not every per-bit read.
- **Not covered:** residents and B1/B1′, weak validation, design D, packing, re-read scrub, FAT internals, partition-table writes, guest-side crash consistency, the progress-log idea in finding 3, and an erase-intent flag (AN500 §6.3) stored outside the record block.

### Supplemental research (2026-12-02): assumptions, qualifications and remaining counterexamples

A same-day review re-examined this harness after premise B was found. Its scripts, variant patches and representative outputs are in [`supplemental/`](supplemental/README.md), and `tests/test_supplemental.py` replays the decisive cases in CI. **Nothing here validates an architecture, chooses a record-store configuration, or replaces a finding above**: the findings table keeps its original results, with dated notes pointing here. Every statement is [model] unless labelled otherwise. A targeted independent review (2026-12-03) checked these statements against the tracked outputs; the scoping below follows it, and its open items are listed in [`supplemental/README.md`](supplemental/README.md#open-items-from-the-2026-12-03-review).

**Terms** (paraphrased from local, git-ignored notes):
- **Fault levels.** L1–L3 are what the record protocol was designed for: atomic operations, torn operations that read consistently, and torn operations whose cells read differently from boot to boot while completed operations stay solid. **L4:** an interrupted operation also disturbs other sectors of its physical block (AN500's bit-line leak, program disturb). **L5:** an erase or program that reported completion left weak cells, for example under low supply, so "completed" no longer means "reads stably". **L6:** flash faults combined with SD faults (absent, torn, unreadable or reverted writes), up to a card that reverts acknowledged writes after an unbounded time. **L7:** every authoritative copy (record store and SD manifest) is lost.
- **Hardware questions** are track F's planned experiments on real parts: **E2** interrupted erases (cells that look erased but are weak), **E3** the collateral damage of an interrupted erase and the size of the physical failure domain, **E7** SD durability (which event, if any, makes an acknowledged SD write durable). The docstring of `supplemental/finding-8/witness_genrot2.py` uses "E7" for something else, an experiment label from that session's notes (does the backup witness only move finding 8 to two media faults?); the script was left unchanged.

**Assumptions the harness grants by construction** [V code; I]:
1. **SD writes become durable at every session start.** `SD.settle()` (`sdcard.py:62-64`) runs at the top of every `run_session()` (`system.py:804`) and makes every earlier SD write durable. The SD barrier (finding 6) works because it forces a session boundary, so "barrier + `g3c_absent`: clean to 3" assumes that crossing one session, after any kind of reset, makes SD writes durable. A software reset neither power-cycles nor flushes a real card. That is hardware question E7, not a result. A re-run with `settle()` delayed by N sessions, or tied to power cycles, has not been done.
2. **Data units describe themselves.** Each synthetic data or `nvs` unit carries an environment tag, a version and a CRC (`system.py:168-179`). Two protocol rules read them: `leave()` stops with `recovery:outgoing-data-unreadable` (`system.py:702-704`), and `g3c_absent` checks the tag (`system.py:725-729`). A real SPIFFS or LittleFS partition does not say whose data it holds, so neither rule can be built as modelled. Under an AN500 leak the model also detects a misread that a device would capture silently. A candidate replacement [I]: store the outgoing capture's content hash in the STAGING record, so that "the live data is still g′" can be checked from flash alone.
3. **Abstract layouts.** The storm layout puts the record slots at 0x580000 + i × 256 KiB, inside ota_1 of the partition table read from the device ([rehearsal attempt 1](../../docs/research/m5launcher-rehearsal-attempt-1.md)), and puts `nvs` in the guest slot's physical block, which that table does not.
4. **An SD-absent session still reads the manifest.** `ctx.manifest()` reads the card's files whether or not the card is present (`system.py:426-428`), and `write_record` stamps `store_seq` from it (`system.py:527-529`). A hidden record can therefore carry a `store_seq` that no device could have read. No stated result is known to change [I; 2026-12-03 review]. This is a known limitation; the harness is unchanged.

**Observability and oracles.** The harness keeps four kinds of decision input apart:
- **declared oracles**, the `Policy` value `'oracle'`: for example `holds()` via `flash.pristine()` (`system.py:451-455`), and `need_disable()`'s default branch, which reads at two thresholds (`system.py:612-615`). They are ground truth, for differential testing against `txn_model.py` only;
- **completion knowledge** (`ctx.known`, "this session completed that erase or program"). An implementation can observe it by polling the flash's busy flag, **but only if a completed operation is solid**. Under weak completions after a brown-out (fault level L5) it is an oracle as well;
- **simulator premises** that the protocol silently relies on (`settle()`, the unit tags above). No "protocol reads ground truth" lint can see them;
- everything else reads bytes. Protocol code never branches on the fault profile or the read model.

The runtime noninterference check (sessions that read the same bytes must act the same; `supplemental/observability/`) is the stronger audit. It would have found premise B at depth 2 in `txn_model.py`. It has not been ported to this harness. Neither tool reaches the supplemental variant code: the lint visits only the byte harness's protocol functions named in its spec, not the variants' helpers (`tomb_op`, `erase_unit`, `intent_parse`) or `pbm.py`'s epoch monkeypatches, and the runtime check runs on `txn_model.py` only. The 2026-12-03 review read the patched code by hand and found no oracle reads in it; that is a review finding, not a tool result.

**Correlated flash failures** [model; I]:
- BITLINE uses one fixed leak pattern (byte 0 of every 16-byte line reads 0xFF) while a sector holds over-erased cells. The unit CRCs make every leaked misread detectable, so a misread that passes a CRC is not modelled.
- The physical block size (1–8 Mbit per AN500) is a parameter. On the device's partition table, 8 + 1 record slots cannot each get their own physical block of 128 KiB or more without repartitioning [I, arithmetic].
- Not exercised by the supplemental premise-B searches: SD reverts and unreadable generations (all ran with `sd_revert=0`, `gen_rot=0`). Not modelled at all: reordered SD writes (a revert undoes the newest pending write or all of them, `sdcard.py:66-74`) and program disturb, which matters for tomb's in-place re-programming of 0x00 (14 program transactions per switch at 8 + 1).
- Not modelled: neighbouring-sector effects outside the protocol. In the first 64 KiB, the bootloader, partition table, `nvs` and `otadata` share a block, and stock Launcher rewrites `otadata` on every app launch [I; HW].
- Fault levels beyond L4 have no record-level fix [I]. Weak "completed" operations under low supply (L5), an SD card that reverts writes over an unbounded time (L6) and the loss of every copy (L7) each need something outside the record store: a supply gate, a durability bound or an independent witness.

**Qualifications of the findings above:**
- **Finding 1, costs.** "14 / 13 instead of 6" are 8 + 1 figures (13 / 12 without the reserve). F1 also erases the idle reserve slot in every writing session (1.0 per switch). **F1 + dedup** skips re-erasing a slot that the same session already erased to completion: 11 erases per switch and hottest 1.25 at 8 + 1. Its safety searches used 3 + 0 and 8 + 0 slots, not 8 + 1 (`f1_dedup_check.py`, output header `S=8+0`): clean to 4 faults, and to 3 under AN500 and under R-THRESH. Dedup decides from `ctx.known`, which is an oracle under fault level L5 (above). Under F1, 4 + 1 has a hotter sector than 8 + 1 (2.25 against 1.625).
- **Finding 1a.** The 5-fault bound used the abstract profile, whose torn erases are 2-level only. With an erase cut after one charge level, a **5-fault counterexample** exists: a torn second transaction, then a barely started scrub erase, leaves a newer record that reads blank on one boot and valid on another. The witness also differs from the bound's configuration in two other ways: 4 slots with `pick='next'` (`test_premise_b_variants.py`, `pol2`) against 3 slots with the default `pick='first'` (`searches.py --suite deep`). Which of the three differences it needs was not isolated. Two-transaction records raise the bar from 4 faults to 5, but they are not a premise-B fix on their own, and they protect only if the write path really issues two program transactions per record.
- **Other premise-B candidates** (firming without a seq bump, tomb, epoch ordering) are compared in [`supplemental/`](supplemental/README.md). Their clean results are under the `abstract` profile (2-level tears), where two-transaction records were also clean; gc-all, firm and tomb alone were never searched with an erase cut after one charge level. `firm-inpl` re-programs the authoritative record in place and is clean only because the model's torn programs can only add charge (premise R, `nor.py:198-212`); `firm-same` copies to a blank slot and does not need premise R. "G1c+premB: clean" means "safe if record programs and erases never tear": its filter drops every effective record-store tear, not just premise-B states. Tomb's 3 erases per switch at 8 + 1 come with 14 program transactions (G1c: 3), re-programming tombs in place. None of these has been run under AN500 or BITLINE.
- **Finding 6.** Clean to 3 *given* assumption 1, with `g3c_absent` relying on assumption 2.
- **Finding 8** stays open in this harness. In a variant, **`erase_first`** erases every image unit to completion before G3c or G5′ read live data, so the STAGING record serves as AN500 §6.3's erase-intent flag. It closes both minimized witnesses and is clean to depth 3 (exhaustive, 3 slots, no SD revert). That it adds no erase to an uninterrupted switch is a review check (2026-12-03: identical image and record erases with and without it), not a tracked output. It relies on images being re-copyable from SD and on record slots not sharing the live data's physical block. An erase-intent file on SD is defeated by its own failure domain (an SD revert of the intent write). Fail-closed refusal (`refuse_torn`) is clean only in the depth-2 exhaustive search (3 slots, no SD revert) and adds many owner stops; in the 20,000-run storms it still leaves INV3 runs: 2 at seed 9 (both the two-SD-fault class, `classify-seed9-refuse_torn.txt`) and 6 at seed 11 (not classified).

**Remaining combined-profile counterexamples** (the candidate rule set in 20,000-run storms):
- **AN500 + BITLINE, seed 9: 35 runs.** Correction: **34** need an over-erase, a leaked read and one unreadable generation (finding 8). **One** (run 8201) needs no BITLINE: at most four plain power cuts, an unreadable generation and an SD revert. (The minimizer drops whole steps but never turns a cut into an uninterrupted session, so the fault counts in `classify-*.txt` are upper bounds.) The shortest finding-8 case needs one cut and one unreadable generation, at the very first switch.
- **With `erase_first`** (variant): seed 9 drops from 35 to 4 and a new seed 11 from 27 to 7; R-CORR and R-THRESH (seeds 7 and 8) drop from 4 to 1 each. **Every classified remaining case** (seeds 9 and 11: 4 and 7 runs) **needs an unreadable generation and an SD revert in the same run**, and none needs a leaked read. For R-CORR and R-THRESH only the counts are tracked (`regression-storms.txt`); their remaining run was not classified.
- So, where classified, the two-SD-fault class is the remaining counterexample. Whether it counts as an accepted single-store loss is unresolved [?]. A second, independent copy of each generation (the `witness` variant) had no INV3 runs in the AN500 storms (seeds 9 and 11) and is clean in the depth-2 exhaustive search (3 slots, no SD revert), but it was never run under R-CORR or R-THRESH. It helps only because the current fault budget cannot destroy both copies: with two unreadable generations allowed, the witness alone fails at depth 2 (`witness-genrot2.txt`).
