# Supplemental research on the byte harness, 2026-12-02 (B8, #9)

These are the scripts, variant patches and representative outputs from the 2026-12-02 supplemental research. That research re-examined the [byte-level fault harness](../README.md#byte-level-fault-harness-track-c-2026-12-02) and the abstract model after premise B was found.

- **Status:** research artefacts. Every result is **[model]**: a statement about a host model under named fault assumptions, never about silicon, an SD card or this board's flash. Nothing here is hardware-validated, an approved design, or a chosen record-store configuration.
- **Review state:** the variant code was written in one session and has **not been independently reviewed**. The fast replays below run in CI. The longer searches were run once.
- **What lives elsewhere:** the reasoning is in local, git-ignored notes. This directory holds what reproduces. The findings it supports are summarised in the [byte-harness section](../README.md#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples) and, for premise B, in the guest-environment findings (PR #33).

## Tracks

Each variant harness differs from the tracked `harness/` only in `system.py`, and is kept as `<track>/system.patch`. Every option it adds is off by default; with defaults, the variants pass the 31 byte-harness tests unchanged.

| Track | Question | Variant options (`Policy`) | Key results [model] | Replayed in CI (`tests/test_supplemental.py`) |
|---|---|---|---|---|
| `premise-b/` | Which premise-B fixes are clean, and at what record-store cost? | `blank='tomb'`; `firm='bump'`, `'same-seq'`, `'inplace'`; a `premise_b` fault filter; fault profiles `recs-w1`, `recs-w12`. The epoch variants are monkeypatches inside `pbm.py` | Two-transaction records alone fail at 5 faults once an erase can be cut after one charge level. F1, gc-all, firm-without-bump and tomb are clean at depth 4 (firm also at depth 5, 3 + 0). Epoch ordering defeats the replayed witness but has no exhaustive bound. Costs per switch at 8 + 1: G1c 6 erases, F1 14, tomb 3 | The 5-fault witness and the mitigations from its state (5 tests) |
| `finding-8/` | Can the open finding 8 (a BITLINE leak fools G3c and G5′) be closed? | `erase_first`, `intent='sd'`, `refuse_torn`, `witness`; mutants `no_erase_first`, `no_intent_recover`, `no_refuse` | `erase_first` (erase every image unit to completion before reading live data) closes both minimized witnesses at no extra erase in an uninterrupted switch, and is clean to depth 3. **34 of the 35** seed-9 storm failures are finding 8; one needs no BITLINE. What remains with `erase_first` needs an unreadable generation plus an SD revert | W1, W2 and the storm witnesses, with and without each mitigation (8 tests) |
| `f1-dedup/` | What do F1 and slot count cost, and can F1 skip a redundant erase? | mutant `f1_dedup`: skip the pre-program erase of a slot this session already erased to completion | F1: S + 5 record erases per switch (8 + 1: 14), hottest 1.625, reserve 1.0; 4 + 1 is hotter (2.25). F1 + dedup: 11 and 1.25, clean at F1's depths. `record_patterns.py` writes the patterns that the endurance study reads (PR #34) | Costs and patterns; compared byte for byte with `results/record-patterns.json` once PR #34 is merged |
| `observability/` | Does any protocol decision depend on state an implementation cannot read? | none: `noninterference.py` monkeypatches a copy of `txn_model.py` in-process; `audit_observability.py` is a static lint | Depth 3, 8 + 1: 1,610 leaking observation groups, **0** with F1 patched in (also 4 + 1). The 2-slot G1 configuration still leaks (its scrub is outside F1). The lint flags every premise-B site | Leak counts at depth 2, with and without F1 |

## Reproduce

`materialize.py` rebuilds one track's original working layout in a new directory. It first checks that the tracked harness is the revision the patches were made against (SHA-256 of every harness file), then applies the patch and checks the patched `system.py`. It refuses on any mismatch and writes only under the output directory. Standard library only; it prints a JSON summary (`"version": 1`) and exits 0, 1 (refused) or 2 (usage).

From the repository root (zsh-safe; the output paths are examples):

```sh
python3 -I research/guest-environments/supplemental/materialize.py premise-b /tmp/cardlab-supplemental/premise-b
cd /tmp/cardlab-supplemental/premise-b
python3 -I test_premise_b_variants.py -v
python3 -I pbm.py costs
python3 -I pbm.py slot
python3 -I pbm.py exh --cfg 3+0 --depth 4
```

| Track | Command, run inside the materialized directory | Output | Wall time (one core) |
|---|---|---|---|
| `premise-b` | `python3 -I test_premise_b_variants.py -v` | 5 tests | < 1 s |
| | `python3 -I pbm.py costs` / `pbm.py slot` | `results/costs.txt`, `results/slot-study.txt` | about 1 s each |
| | `python3 -I pbm.py exh --cfg 3+0 --depth 4` (11 variants) | `results/exh-3+0-d4.txt` | about 11 min |
| | `python3 -I pbm.py exh --cfg 8+1 --depth 4 --only G1c,G1c+premB,F1,2txn,F1+2txn,gc-all,firm-same,firm-inpl,tomb,tomb+2txn` | `results/exh-8+1-d4.txt` | about 16 min |
| | `python3 -I pbm.py exh --cfg 3+0 --depth 5 --only firm-inpl` (and `firm-same`) | `results/exh-3+0-d5-firm-*.txt` | about 2 min each |
| | `python3 -I pbm.py exh --cfg 4+1 --depth 4 --only G1c,F1,firm-inpl,tomb` | `results/exh-4+1-d4-partial.txt` | about 3 min (the `uepoch` search after them was stopped at about 8 min) |
| | `python3 -I pbm.py exh --cfg 4+0 --depth 4 --faults recs-w12 --only G1c+premB2,2txn` | `results/exh-4+0-recsw12-d4.txt` | about 3 min |
| `finding-8` | `python3 -I -m unittest discover -s tests` | 8 tests | < 1 s |
| | `python3 -I a4.py witnesses` | `results/witnesses.txt` | < 1 s |
| | `python3 -I a4.py exhaustive 2` / `python3 -I a4.py exhaustive 3 erase_first` | `results/exhaustive-depth2.txt`, `results/exhaustive-depth3-erase_first.txt` | 175 s / 391 s |
| | `python3 -I a4.py storm 9 20000` (and seed 11) | `results/storm-seed9.txt`, `results/storm-seed11.txt` (raw failing runs to `results/storm-seed*.json`, not tracked) | about 224 s each |
| | `python3 -I a4.py classify 9 20000` (also with `erase_first`, `intent_sd`, `refuse_torn`; seed 11 with `erase_first`) | `results/classify-*.txt` | 25–30 s each |
| | `python3 -I -u regression_other_models.py storms` / `... skip` | `results/regression-storms.txt`, `results/regression-skip.txt` | 25 s per storm / about 7 min |
| `f1-dedup` | `python3 -I record_costs.py` / `python3 -I slot_sweep.py` | `results/record-costs.txt`, `results/slot-sweep.txt` | about 1 s each |
| | `python3 -I variants/f1_dedup_check.py` | `results/f1-dedup.txt` | 123 s |
| | `python3 -I variants/f1_bitline_reference.py` / `python3 -I variants/f1_dedup_thresh.py` | `results/f1-bitline-reference.txt`, `results/f1-dedup-thresh.txt` | 10 s / 152 s |
| | `python3 -I record_patterns.py` | the endurance study's `results/record-patterns.json` (PR #34) | < 1 s |
| `observability` | `python3 -I noninterference.py work 3 400000` and the same with `--f1` (flags after the numbers, one word each) | `results/noninterference_pr33_d3_variants.txt` | 3–5 s |
| | `python3 -I noninterference.py work 4 1500000 --f1` | `results/noninterference_pr33_more.txt` | about 40 s |
| | `python3 -I audit_observability.py txn work/txn_model.py`; `... byte <repo>/research/guest-environments/harness/system.py` | `results/audit_txn_*.txt`, `results/audit_byte_pr36.txt` | < 1 s |

Seeds: the exhaustive searches are deterministic (fixed DFS order). Storms use `random.Random(seed)` exactly as `system.random_runs`: seed 9 is the byte harness's own, and seed 11 is new.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-02 (research only; no device, SD card or network writes) |
| Python | CPython 3.15.2, standard library only, for every tracked output. The CI replays also pass under CPython 3.12.15 |
| Baseline | The tracked `harness/` at commit `2d4d8461670f9522a0cfd6b3c6d63f82988af8c6`; `materialize.py` records each file's SHA-256 (they match the byte-harness provenance table) |
| Patched `system.py` | `premise-b` `32930d08b8f2b3cc94723fe23ba8ab9161b0c30023643953011c13b97d3b52f3`; `finding-8` `920c2588e938781c5880b00a36982b6646d9a558c3f98faf4446748e4894e878`; `f1-dedup` `bbe951f3bb6208ba12d0c023d50772ed9a9289576c8f7068d1d6b2872c661aed` |
| Scripts | Byte-identical to the scripts that produced the outputs, except `f1-dedup/record_patterns.py` and `materialize.py`, which were written when this directory was assembled. SHA-256 of every file: [`SHA256SUMS`](SHA256SUMS) |
| Outputs | Copied unchanged from the original runs. Re-run when this directory was assembled, with identical output (timing lines aside): the premise-B witness replay, `costs` and `slot`; the finding-8 witness tests and `witnesses`; all five `f1-dedup` scripts; `noninterference.py` at depth 3 with and without F1; both audits |
| Observability input | The original runs used PR #33's `txn_model.py` (SHA-256 `1247d299…5a84`; hence the `_pr33` file names). On this branch `work/txn_model.py` is `main`'s (`bc07754d…7faf`); the leak counts at depths 2 and 3 are identical on both |
| Not tracked | The raw storm records (`storm-seed*.json`, up to 45 KB each), timing logs, extracted copies of the harness and models, and the upstream source files read for the notes (ESP-IDF v5.5.4 NVS and flash driver, littlefs v2.11.3, MCUboot v2.4.0; their hashes are in the local notes) |

## Limitations

- **Model only, and bounded.** Exhaustive results hold to the stated depth, mostly with 3 slots and at depth 4 for 8 + 1. A clean depth-4 result is weak evidence for premise-B-class bugs: the two-transaction witness needs 5 faults.
- **Not finished.** No exhaustive bound exists for either epoch variant: every search hit its time cap, because the growing counter defeats state merging. F1 and tomb were not searched at depth 5. The candidate-rule-set storms with each premise-B variant swapped in were never run.
- **Fault profiles.** The premise-B variants ran under the `abstract` and `recs-w1`/`recs-w12` profiles only, not under AN500 or BITLINE. Only F1 has AN500 evidence.
- **Finding 8.** One fixed leak pattern (byte 0 of every 16-byte line reads 0xFF), 3 slots and abstract addresses, except the "real table" sweep. Unit CRCs make every leak misread detectable, so a leak that passes a CRC is not modelled. `erase_first` relies on the image being re-copyable from SD. On the device's partition table, 8 + 1 record slots cannot each get their own physical block of 128 KiB or more without repartitioning [I, arithmetic].
- **Observability.** The runtime check covers `txn_model.py` only, not the byte harness. It compares only session start states the explorer reached (plus one synthesized twin each), so absence of leaks is bounded by depth. The lint is syntactic and cannot see simulator premises such as `SD.settle()`.
- **Costs** are uninterrupted switches; recovery sessions after faults add erases. Program timings are assumptions [I]: the GD25Q64C datasheet revision that would give them needs a vendor login and was not read.
