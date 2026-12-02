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
| `tests/test_txn_model.py` | Fast deterministic regression checks (stdlib `unittest`, about 6 s), run in CI |
| `results/` | Regenerated outputs and the explained design-D counterexamples ([`counterexamples.md`](results/counterexamples.md)) |

## Provenance

| Item | Value |
|---|---|
| Research date | 2026-12-01 (B8 v3 review, issue #9) |
| Written by | The lab's agent, for the owner. The docstring's `.project-plans/research/…` path is the local, git-ignored research note; its durable findings are in `docs/research/` |
| Python | Originally run with CPython 3.15.2. Re-run 2026-12-01 with CPython 3.12.12: byte-identical output (`--suite baseline --depth 3`, and `crypto_model.py`). G1c runs and the byte-identity checks: CPython 3.12.15 (`uv run --no-project --python 3.12`). Standard library only |
| Determinism | The exhaustive search order doesn't depend on hash order. Random runs use fixed seeds (`random_runs(seed=1)` in the CLI). Repeated runs and both Python versions gave identical output |

### Original files and hashes

| File | Original SHA-256 (research cache) | Tracked baseline | After hardening (#27) | Tracked now (after G1c) |
|---|---|---|---|---|
| `txn_model.py` | `716032a53d3f0931900b29f1e8576e8a4380b03fcb8cb4558d955843bd157da2` | identical | `c727e49e945b0b708e1f3bdd8b40a6ddcfee2583d6295e3b6e2a4c369bc6cf44` | `7fc1431e693f56dbd1e8b5f4bfc9f73110f86955971823dfc15706f8b75efcfd` |
| `crypto_model.py` | `9ced170a0c2366539414184779643feb6b1c991f00bf244a41b5355b1f4dfc13` | identical | `27ec01ee83563aff118c1fec09f42298188d7bab9ad3d5772ec2d1439600f2e0` (docstring only) | unchanged |
| `premise_r_runs.py` | — (new) | — | — | `ccc9da21f6b0cfcff8bff3e8beffa47f0354b0bdd3fa73b30efa3b03226ef9dc` |

- **Privacy review before committing:** no keys, MACs, device data, image digests, private folder names or absolute paths. The only path is the repo-relative reference to the local note. **No sanitization was needed.**
- **Later commits** change `txn_model.py` (hardening, then G1c); see [Changes since the baseline](#changes-since-the-baseline). Use git history to get any earlier revision back: the baseline is the commit that added this README. G1c's defaults keep every earlier result reproducible from the current model.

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
  - `python3 -I crypto_model.py > ../results/crypto.txt`.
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
   - marginal cells in data blocks;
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
  - log-structured packing of many records per sector (a large S cheaply, but a per-sector reclaim rule).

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

