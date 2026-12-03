# Supplemental research on the byte harness, 2026-12-02 (B8, #9)

These are the scripts, variant patches and representative outputs from the 2026-12-02 supplemental research. That research re-examined the [byte-level fault harness](../README.md#byte-level-fault-harness-track-c-2026-12-02) and the abstract model after premise B was found.

- **Status:** research artefacts. Every result is **[model]**: a statement about a host model under named fault assumptions, never about silicon, an SD card or this board's flash. Nothing here is hardware-validated, an approved design, or a chosen record-store configuration.
- **Review state:** the variant code was written in one session. A targeted independent review on 2026-12-03 checked the claims below against the tracked outputs and read the variant code. Its findings are applied here: claims are scoped to what the tracked runs show, two tooling defects were fixed, two outputs were regenerated, and the rest are [open items](#open-items-from-the-2026-12-03-review). No search was re-run for it. The fast replays below run in CI. The longer searches were run once.
- **What lives elsewhere:** the reasoning is in local, git-ignored notes. This directory holds what reproduces. The findings it supports are summarised in the [byte-harness section](../README.md#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples) (which also defines the fault levels L4–L7 and the hardware questions E2, E3 and E7) and, for premise B, in the guest-environment findings (PR #33).

## Tracks

Each variant harness differs from the tracked `harness/` only in `system.py`, and is kept as `<track>/system.patch`. Every option it adds is off by default; with defaults, the variants pass the 31 byte-harness tests unchanged.

| Track | Question | Variant options (`Policy`) | Key results [model] | Replayed in CI (`tests/test_supplemental.py`) |
|---|---|---|---|---|
| `premise-b/` | Which premise-B fixes are clean, and at what record-store cost? | `blank='tomb'`; `firm='bump'`, `'same-seq'`, `'inplace'`; a `premise_b` fault filter; fault profiles `recs-w1`, `recs-w12`. The epoch variants are monkeypatches inside `pbm.py` | Under the `abstract` profile (torn erases are 2-level only), F1, gc-all, firm-without-bump and tomb are clean at depth 4 (3 + 0 and 8 + 1), and so are two-transaction records (2txn). Firm is also clean at depth 5 (3 + 0), as is 2txn under that profile, so depth 5 does not separate them. `firm-inpl` is clean only under premise R (below). Once an erase can be cut after one charge level, 2txn alone fails at 5 faults (4 + 0 slots, `pick='next'`). Under such cuts this track searched only 2txn, F1 + 2txn, tomb + 2txn and G1c+premB2 (depth 4). F1 alone has one such search, at depth 3 under R-THRESH (`f1-dedup/results/f1-dedup-thresh.txt`); gc-all, firm and tomb alone have none. Epoch ordering defeats the replayed witness but has no exhaustive bound. Record-store **erases** per switch at 8 + 1: G1c 6, F1 14, tomb 3; but tomb issues 14 program transactions per switch (G1c 3) | The 5-fault witness and the mitigations from its state (5 tests) |
| `finding-8/` | Can the open finding 8 (a BITLINE leak fools G3c and G5′) be closed? | `erase_first`, `intent='sd'`, `refuse_torn`, `witness`; mutants `no_erase_first`, `no_intent_recover`, `no_refuse` | `erase_first` (erase every image unit to completion before reading live data) closes both minimized witnesses and is clean to depth 3 (3 slots, no SD revert). That it adds no erase to an uninterrupted switch is a review check (2026-12-03), not a tracked output. **34 of the 35** seed-9 storm failures are finding 8; one needs no BITLINE. Every *classified* remaining case with `erase_first` (seeds 9 and 11) needs an unreadable generation plus an SD revert; the R-CORR and R-THRESH remainders were counted, not classified | W1, W2 and the storm witnesses, with and without each mitigation; replay of a freshly recorded storm run at its recorded trace indices (11 tests) |
| `f1-dedup/` | What do F1 and slot count cost, and can F1 skip a redundant erase? | mutant `f1_dedup`: skip the pre-program erase of a slot this session already erased to completion | F1: S + 5 record erases per switch (8 + 1: 14), hottest 1.625, reserve 1.0; 4 + 1 is hotter (2.25). F1 + dedup at 8 + 1: 11 and 1.25. Its safety searches used 3 + 0 and 8 + 0 slots, not 8 + 1: clean to 4 faults, and to 3 under AN500 and under R-THRESH. Dedup decides from `ctx.known`, which is an oracle under fault level L5. `record_patterns.py` writes the patterns that the endurance study reads (PR #34) | Costs and patterns; compared byte for byte with `results/record-patterns.json` once PR #34 is merged |
| `observability/` | Does any protocol decision depend on state an implementation cannot read? | none: `noninterference.py` monkeypatches a copy of `txn_model.py` in-process; `audit_observability.py` is a static lint | Depth 3, 8 + 1: 1,610 leaking observation groups, **0** with F1 patched in (also 4 + 1). The 2-slot G1 configuration still leaks (its scrub is outside F1). The lint flags every premise-B site. Neither tool reaches the variant code (see Limitations) | Exact leak and solidified-twin counts at depth 2, with and without F1, for each accepted `txn_model.py` revision |

**Premise R and the `premise_b` filter** [V code; review instrumentation, 2026-12-03]:
- `firm='inplace'` re-programs the authoritative record's own bytes over its slot (`premise-b/system.patch`, the `write_record` hunk). In `harness/nor.py` (`_tear_prog`, lines 198-212) a torn program only adds charge, so the model cannot make an in-place re-program read worse than before. "Firm without a seq bump is clean at depth 4 (and 5)" therefore holds for `firm-inpl` only under premise R. `firm-same` copies the record to a blank slot and does not depend on it.
- The `premise_b` filter (`violates_premise_b`, hunk `@@ -987`) drops every torn state in which **any** record slot reads blank at one threshold and valid at another, including an older, superseded record that is being collected. With one-transaction records under the `abstract` profile this removes every torn record-store primitive that has an effect: in the review's instrumented runs (8 + 1 and 3 + 0) every torn record primitive the filter kept was a no-op. So "G1c+premB: clean" (`exh-3+0-d4.txt`, `exh-8+1-d4.txt`) means "G1c is safe if record programs and erases never tear", not "G1c is safe given premise B". Under `recs-w12` the filter removed every torn erase of a slot holding a solid valid record, so G1c+premB2's clean result (`exh-4+0-recsw12-d4.txt`) likewise says little about torn record erases.
- In the one-transaction `abstract` profile a torn record reads only valid or blank, never invalid, so the `ff` scrub never fires and one-transaction searches cannot separate variants by how they handle torn slots. That makes their clean results weaker evidence than the two-transaction and `recs-w*` searches.

## Reproduce

`materialize.py` rebuilds one track's original working layout in a new directory. It first checks that the tracked harness is the revision the patches were made against (SHA-256 of every harness file), applies the patch in memory and checks the patched `system.py`, and for `observability` checks that `models/txn_model.py` is one of the two revisions its outputs were recorded with. Only then does it build the track in a temporary directory beside the output directory and rename it into place. It fails closed: on any refusal or error the temporary tree is removed and the output directory is left as it was. Standard library only; it prints a JSON summary (`"version": 1`, including which `txn_model.py` revision it copied) and exits 0, 1 (refused) or 2 (usage).

From the repository root (zsh-safe; the output paths are examples):

```sh
python3 -I research/guest-environments/supplemental/materialize.py premise-b /tmp/cardlab-supplemental/premise-b
cd /tmp/cardlab-supplemental/premise-b
python3 -I test_premise_b_variants.py -v
python3 -I pbm.py costs
python3 -I pbm.py slot
python3 -I pbm.py exh --cfg 3+0 --depth 4
```

Run every command inside a materialized directory, never in the tracked tree. Some scripts write into `results/` of the directory they run in.

| Track | Command, run inside the materialized directory | Output | Wall time (one core) |
|---|---|---|---|
| `premise-b` | `python3 -I test_premise_b_variants.py -v` | 5 tests | < 1 s |
| | `python3 -I pbm.py costs` / `pbm.py slot` | `results/costs.txt`, `results/slot-study.txt` | about 1 s each |
| | `python3 -I pbm.py exh --cfg 3+0 --depth 4` (11 variants) | `results/exh-3+0-d4.txt` | about 11 min |
| | `python3 -I pbm.py exh --cfg 8+1 --depth 4 --only G1c,G1c+premB,F1,2txn,F1+2txn,gc-all,firm-same,firm-inpl,tomb,tomb+2txn` | `results/exh-8+1-d4.txt` | about 16 min |
| | `python3 -I pbm.py exh --cfg 3+0 --depth 5 --only firm-inpl` (and `firm-same`) | `results/exh-3+0-d5-firm-*.txt` | about 2 min each |
| | `python3 -I pbm.py exh --cfg 4+1 --depth 4 --only G1c,F1,firm-inpl,tomb,uepoch,epoch` (the recorded argv) | `results/exh-4+1-d4-partial.txt` | about 3 min for the four that finished; the `uepoch` search after them was stopped at about 8 min, so `epoch` never ran |
| | `python3 -I pbm.py exh --cfg 4+0 --depth 4 --faults recs-w1 --only 2txn,F1+2txn,tomb+2txn,epoch+2txn,uepoch+2txn,firm-same+2txn,G1c+premB2` (the recorded argv) | `results/exh-4+0-recsw1-d4-partial.txt` | about 3.5 min for the three that finished (2txn, F1 + 2txn, tomb + 2txn); the run was stopped in `epoch+2txn` |
| | `python3 -I pbm.py exh --cfg 4+0 --depth 4 --faults recs-w12 --only G1c+premB2,2txn` | `results/exh-4+0-recsw12-d4.txt` | about 3 min |
| `finding-8` | `python3 -I -m unittest discover -s tests` | 11 tests | < 1 s |
| | `python3 -I a4.py witnesses` | `results/witnesses.txt` | < 1 s |
| | `python3 -I a4.py exhaustive 2` / `python3 -I a4.py exhaustive 3 erase_first` | `results/exhaustive-depth2.txt`, `results/exhaustive-depth3-erase_first.txt` | 175 s / 391 s |
| | `python3 -I a4.py storm 9 20000` (and seed 11) | `results/storm-seed9.txt`, `results/storm-seed11.txt` (stdout only) | about 224 s each |
| | `python3 -I a4.py classify 9 20000` (also with `erase_first`, `intent_sd`, `refuse_torn`; seed 11 with `erase_first`) | `results/classify-*.txt` (stdout). It also writes the raw failing runs to `results/storm-seed<seed>-<mitigation>.json` (not tracked) and **overwrites** `results/witnesses-storm-seed<seed>-<mitigation>.json`; compare that with the tracked file | 25–30 s each |
| | `python3 -I a4.py f1` | `results/f1-census.txt` | < 1 s |
| | `python3 -I a4.py f1search 2` | `results/f1search-depth2.txt` | about 5 min |
| | `python3 -I a4.py sweep 2` | `results/sweep-depth2.txt` | not recorded |
| | `python3 -I a4.py sweepfull 2 <block sizes in KiB, comma-separated> [layout substrings ...]` | `results/sweepfull-contiguous.txt`, `results/sweepfull-spread-1M.txt` | about 4 min together. **The block and layout arguments were not recorded**; each output line names the layout and block size it ran |
| | `python3 -I -u witness_genrot2.py` | `results/witness-genrot2.txt` | about 40 s |
| | `python3 -I -u regression_other_models.py storms` / `... skip` | `results/regression-storms.txt`, `results/regression-skip.txt` | 25 s per storm / about 7 min |
| `f1-dedup` | `python3 -I record_costs.py` / `python3 -I slot_sweep.py` | `results/record-costs.txt`, `results/slot-sweep.txt` | about 1 s each |
| | `python3 -I variants/f1_dedup_check.py` | `results/f1-dedup.txt` | 123 s |
| | `python3 -I variants/f1_bitline_reference.py` / `python3 -I variants/f1_dedup_thresh.py` | `results/f1-bitline-reference.txt`, `results/f1-dedup-thresh.txt` | 10 s / 152 s |
| | `python3 -I record_patterns.py` | the endurance study's `results/record-patterns.json` (PR #34) | < 1 s |
| `observability` | `{ echo '### variant: baseline'; python3 -I noninterference.py work 2 300000; echo '### variant: --f1'; python3 -I noninterference.py work 2 300000 --f1; } > results/noninterference_pr33_d2.txt` | `results/noninterference_pr33_d2.txt` | < 1 s |
| | the same with `work 3 400000` | `results/noninterference_pr33_d3_variants.txt` | 3–5 s each |
| | `python3 -I noninterference.py work 3 400000 --f1 --obs-gc --obs-blank` and `python3 -I noninterference.py work 4 1500000 --f1` (flags after the numbers, one word each) | `results/noninterference_pr33_more.txt` | about 5 s / 40 s |
| | `python3 -I audit_observability.py txn work/txn_model.py`; `... byte <repo>/research/guest-environments/harness/system.py` | `results/audit_txn_*.txt`, `results/audit_byte_pr36.txt` | < 1 s |

Seeds: the exhaustive searches are deterministic (fixed DFS order). Storms use `random.Random(seed)` exactly as `system.random_runs`: seed 9 is the byte harness's own, and seed 11 is new.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-02 (research only; no device, SD card or network writes). Corrections from the targeted review: 2026-12-03 |
| Python | CPython 3.15.2, standard library only, for every tracked output, including the 2026-12-03 regenerations. The CI replays also pass under CPython 3.12.15 |
| Baseline | The tracked `harness/` at commit `2d4d8461670f9522a0cfd6b3c6d63f82988af8c6`; `materialize.py` records each file's SHA-256 (they match the byte-harness provenance table) |
| Patched `system.py` | `premise-b` `32930d08b8f2b3cc94723fe23ba8ab9161b0c30023643953011c13b97d3b52f3`; `finding-8` `920c2588e938781c5880b00a36982b6646d9a558c3f98faf4446748e4894e878`; `f1-dedup` `bbe951f3bb6208ba12d0c023d50772ed9a9289576c8f7068d1d6b2872c661aed` |
| Scripts | Byte-identical to the scripts that produced the outputs, except: `f1-dedup/record_patterns.py` and `materialize.py`, written when this directory was assembled (`materialize.py` changed again on 2026-12-03 to fail closed and pin `txn_model.py`); and `finding-8/a4.py` and `finding-8/tests/test_a4_witnesses.py`, changed on 2026-12-03 ([below](#post-hoc-change-to-a4py-2026-12-03)). The originals are in commit `dfc8a69`. SHA-256 of every file: [`SHA256SUMS`](SHA256SUMS), checked by `tests/test_supplemental.py` |
| Outputs | Copied unchanged from the original runs, except the two observability files regenerated on 2026-12-03 ([below](#observability-outputs-regenerated-2026-12-03)). Re-run when this directory was assembled (2026-12-02), with identical output (timing lines aside): the premise-B witness replay, `costs` and `slot`; the finding-8 witness tests and `witnesses`; all five `f1-dedup` scripts; both audits. Re-run on 2026-12-03 with the fixed `a4.py`, with identical output: all five finding-8 `classify` runs |
| Observability input | PR #33's `txn_model.py`, SHA-256 `1247d29971801f984550afafd4adb78f2fb9a43b908f7ffab7ad70f600a55a84` (hence the `_pr33` file names), on `main` since #33's merge commit `0a18e87`. `materialize.py` accepts only that revision and `main`'s earlier one, `bc07754dd7d7c00136f23c833d35d2d0f305fcd73c8ee869f66b103d0a897faf`, and reports which it copied. The leak and twin counts at depths 2 and 3 are identical on both (checked 2026-12-03) |
| Not tracked | The raw storm records (`storm-seed*.json`, up to 45 KB each), timing logs, extracted copies of the harness and models, and the upstream source files read for the notes (ESP-IDF v5.5.4 NVS and flash driver, littlefs v2.11.3, MCUboot v2.4.0; their hashes are in the local notes) |

### Post-hoc change to `a4.py` (2026-12-03)

- **What changed.** `replay()` used to ignore a crash step's recorded trace index `i` and cut the first op with the recorded name. It now cuts `trace[i]` and raises `ReplayMismatch` if that op has another name. `minimize()` deletes steps, which shifts later sessions' traces, so a minimized schedule keeps the original run's indices without them identifying its ops. `minimize()` and the tracked minimized witnesses therefore use `replay(..., retarget=True)`, which is the old behaviour. The `minimize()` docstring no longer claims to turn cuts into plain sessions: it never does, so the fault counts in `classify-*.txt` are upper bounds.
- **Why.** A replay that can cut a different op than the recorded one does not check that it re-executes the recorded run.
- **Effect on recorded results: none.** All five `classify` runs were re-run with the fixed script (2026-12-03, CPython 3.15.2, about 25 s each). Their output is identical to the tracked `classify-*.txt` apart from the timing line, and the `witnesses-storm-*.json` they write are byte-identical. All 62 recorded failing runs replay at their recorded indices. In those runs, 2 of 283 crash steps name an op that also occurs earlier in the same session; the old replay cut the earlier one and still reached the same verdict.
- **Tests.** Three tests were added to `finding-8/tests/test_a4_witnesses.py`: a freshly recorded seed-9 run (run 90) replays its verdict at its recorded indices; a crash step that does not match its index is refused; and a tracked minimized witness with a stale index (seed 9, `erase_first`, run 5637) replays only with `retarget=True`. The CI replays pass.

### Observability outputs regenerated (2026-12-03)

- `noninterference_pr33_d2.txt` had been made by an earlier `noninterference.py` that did not print the solidified-twin lines. `noninterference_pr33_d3_variants.txt` had been filtered by an unrecorded step that removed the witness detail lines. Its third section (`--f1 --obs-gc --obs-blank`) was a mis-invocation: the flags were passed as one argument, so no variant was applied and the section repeated the baseline. The properly invoked run of that variant at depth 3 is in `noninterference_pr33_more.txt`.
- Both files were regenerated with the tracked `noninterference.py` and PR #33's `txn_model.py` (`1247d299…5a84`). The tree was materialized from a scratch copy of `harness/` and `supplemental/` whose `models/txn_model.py` was `git show origin/main:research/guest-environments/models/txn_model.py` (hash checked). Then the two `observability` commands in the Reproduce table ran inside it, each giving a baseline and an `--f1` section. Once this branch is synced with `main`, plain `materialize.py observability` copies the same file.
- **Counts unchanged.** Leaking observation groups for 8 + 1 / 4 + 1 / G1-rp-2: depth 2, 229 / 229 / 19 (baseline) and 0 / 0 / 19 (F1); depth 3, 1,610 / 1,610 / 178 and 0 / 0 / 178. Solidified-twin leaks: depth 2, 712 / 712 / 236 and 0 / 0 / 236; depth 3, 9,916 / 10,516 / 1,527 and 0 / 0 / 1,527. Apart from the added lines, the new files match the originals line for line (timings aside). The same commands with `main`'s earlier `txn_model.py` (`bc07754d…7faf`) give identical output, timings aside. The originals are in commit `dfc8a69`.

## Limitations

- **Model only, and bounded.** Exhaustive results hold to the stated depth, mostly with 3 slots and at depth 4 for 8 + 1. A clean depth-4 result is weak evidence for premise-B-class bugs: the two-transaction witness needs 5 faults.
- **Not finished.** No exhaustive bound exists for either epoch variant: every search hit its time cap, because the growing counter defeats state merging. F1 and tomb were not searched at depth 5. The candidate-rule-set storms with each premise-B variant swapped in were never run.
- **Fault profiles.** The premise-B variants ran under the `abstract` and `recs-w1`/`recs-w12` profiles only, not under AN500 or BITLINE. Only F1 has AN500 evidence. Under 1-level erase cuts this track searched only 2txn, F1 + 2txn, tomb + 2txn (`recs-w1`, a partial run) and G1c+premB2 and 2txn (`recs-w12`), plus F1 alone at depth 3 in `f1-dedup/`; gc-all, firm and tomb alone were never searched under them. One-transaction `abstract` searches cannot exercise torn-slot handling (see [above](#tracks)).
- **Premises built into some clean results.** `firm-inpl` relies on premise R: the model has no torn re-program that leaves a slot reading worse. "G1c+premB: clean" assumes record programs and erases never tear (the filter is broader than premise B).
- **Fault assumptions never exercised.** Every premise-B search ran with `sd_revert=0` and `gen_rot=0`. The SD model's revert undoes only the newest pending write or all of them (`harness/sdcard.py:66-74`), so reordered SD writes are not modelled. Tomb re-programs 0x00 over existing tombs (14 program transactions per switch at 8 + 1), and `harness/nor.py` has no program-disturb model; how often a programmed page may be re-programmed on this part is a hardware question [HW].
- **Base harness: SD-absent sessions read the manifest.** `ctx.manifest()` reads the card's files whether or not the card is present (`harness/system.py:426-428`), and `write_record` stamps `store_seq` from it (`:527-529`). A hidden record can therefore carry a `store_seq` that no device could have read. No stated result is known to change [I, review]. The harness was left unchanged.
- **Finding 8.** One fixed leak pattern (byte 0 of every 16-byte line reads 0xFF), 3 slots and abstract addresses, except the "real table" sweep. Unit CRCs make every leak misread detectable, so a leak that passes a CRC is not modelled. `erase_first` relies on the image being re-copyable from SD. On the device's partition table, 8 + 1 record slots cannot each get their own physical block of 128 KiB or more without repartitioning [I, arithmetic]. Classifications exist for seeds 9 and 11 only. `refuse_torn` is clean only in the depth-2 exhaustive search (3 slots, no SD revert); in the storms it leaves 2 INV3 runs at seed 9 (both the two-SD-fault class) and 6 at seed 11 (not classified). `witness` ran only in the AN500 storms (seeds 9 and 11) and in exhaustive searches without SD revert, never under R-CORR or R-THRESH.
- **Observability.** The runtime check covers `txn_model.py` only, not the byte harness. It compares only session start states the explorer reached (plus one synthesized twin each), so absence of leaks is bounded by depth. The lint is syntactic and cannot see simulator premises such as `SD.settle()`. **Neither tool reaches the variant code:** the lint visits only the functions named in its `byte` spec (`audit_observability.py`, `SPECS['byte']['protocol']`), not the variants' helpers (`tomb_op`, `erase_unit`, `intent_parse`) or `pbm.py`'s epoch monkeypatches. The 2026-12-03 review read the patched code by hand and found no oracle reads in it; that is a review finding, not a tool result.
- **Costs** are uninterrupted switches; recovery sessions after faults add erases. "Erases per switch" counts erases only: tomb's 3 hides 14 program transactions with in-place re-programming. Program timings are assumptions [I]: the GD25Q64C datasheet revision that would give them needs a vendor login and was not read.
- **Mutation check of `replay()`.** Removing the recorded-name check is caught by the new tests. Replacing `trace[i]` with the first op of the recorded name is not: no tracked or cheaply recorded run distinguishes the two.

## Open items from the 2026-12-03 review

None of these was run; each is a bounded follow-up, not an approved campaign.

1. Add a torn re-program fault (a re-program cut part-way that can leave the slot reading worse) and re-run `firm-inpl`.
2. Restrict the `premise_b` filter to a slot whose valid reading has a seq above the pre-fault authoritative seq, report how many torn states it filters, and re-run G1c+premB and G1c+premB2.
3. Search gc-all, firm and tomb alone (and F1 beyond depth 3) under 1-level erase cuts (`recs-w1`/`recs-w12`), since one-transaction `abstract` searches cannot show torn-slot handling.
4. Exercise `sd_revert` and `gen_rot` in the premise-B searches; model reordered SD writes and program disturb.
5. Classify the remaining R-CORR and R-THRESH runs and the seed-11 `refuse_torn` runs; run `witness` under R-CORR and R-THRESH.
6. Track an erase census for `erase_first` (uninterrupted switches, with and without it).
7. Finding 1a: isolate which of the three differences from the 5-fault bound's configuration (1-level erase cuts, 4 slots instead of 3, `pick='next'` instead of `'first'`) the 5-fault witness needs.
8. Port the observability checks to the variant code, or extend the lint's `byte` spec to the variants' helpers.
9. Base harness: let an SD-absent session read no manifest, then re-run the searches whose records stamp `store_seq`.
