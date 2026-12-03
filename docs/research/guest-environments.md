# Guest environments under M5Launcher: research findings (B8, #9)

The durable findings of the 2026-12-01 guest-environment research.
- **Models and outputs:** [`research/guest-environments/`](../../research/guest-environments/README.md).
- **Status:** research. Nothing here is an approved architecture or a hardware-validated guarantee.
- **Protocol P is the preferred research candidate.** It is not approved, and it is not hardware-validated.
- **Owner decision (2026-12-01): G3c and G5′ are part of P's preferred research design**, with the safeguards they implement:
  - re-verify the outgoing generation before staging can overwrite the outgoing data, and capture again while that data is still live;
  - keep already-staged, verified data when a source becomes unreadable, rather than rolling back over it.

  This adopts them into the research design only. P is still not an approved production architecture and not hardware-validated.
- **Two caveats from the 2026-12-01 model review:**
  - P as researched **depends on an unvalidated physical premise R** (in-place re-programming never degrades a record).
    - **Designed out in the model** by variant **G1c** (firm by appending a copy, never by re-programming). Its price is liveness: after S − 1 well-placed faults, S being the number of record slots, recovery stops for the owner instead of guessing. See [Designing out premise R](#designing-out-premise-r-g1c).
    - **Owner decision (2026-12-01):** G1c is the preferred research direction, with an **eight-slot** initial research baseline. That is not a production flash layout. See [G1c slot study](#g1c-slot-study-2026-12-01).
  - It also depends on an **SD-durability assumption**.
  - See [Model hardening](#model-hardening-2026-12-01-review).
- **Byte-level harness (2026-12-02) [model]:** an implementation that decides only from what flash *reads* needs rules the abstract model gets for free by inspecting true slot contents. Examples: a record slot that reads blank can later read valid, and P3's disable must not depend on a read-back. Counterexamples, mitigations, costs and the AN500 / SD-revert fault classes: [byte-level fault harness](../../research/guest-environments/README.md#byte-level-fault-harness-track-c-2026-12-02). The harness makes SD writes durable at every session start and gives data units self-describing tags, so its SD-barrier result and two of its mitigations are optimistic. Those assumptions, the 2026-12-02 supplemental results and the remaining counterexamples are listed in its [supplemental section](../../research/guest-environments/README.md#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples). None of it validates an architecture.
- **Labels:**
  - **[V]** verified in a cited primary source, or measured by the stated command;
  - **[I]** inference;
  - **[HW]** needs physical validation;
  - **[?]** unresolved;
  - **[model]** a result of the host model. It describes the protocol *as modelled*, not silicon.

## Background

A **guest environment** is a firmware that Launcher installs into one shared app slot. The guest's data and `nvs` are swapped in from, and captured back to, the SD card.
- **The switch transaction** has to make sure a guest only ever runs on its own complete image and data, and that nothing a guest wrote is lost.
- **Two protocols are compared:**
  - **design D:** the first design study, 2026-11-30;
  - **protocol P:** the fix proposed below.

### Boot facts the analysis stands on [V]

- **Launcher's keyboot** (myLibBuilder `launcher_keyboot` `0e6e513d`, `bootloader_start.c:125-165`):
  - It boots Launcher (the `test` app) only on a power-on-class reset (reason 0x01), or on a deep-sleep wake.
  - If `LauncherOnKey` is configured, it boots Launcher only while that key is held.
  - Every other reset boots the app selected in otadata.
- **ESP-IDF's fallback** (v5.5.4 `bootloader_utility.c:594-626`): when the selected OTA app is invalid, it tries lower slots, then higher slots, then the test app. **Any valid OTA app, such as a resident, wins over Launcher.**
- **Image validation** (`esp_image_format.c:205,225`): every boot checks the magic byte, segments, checksum and appended SHA-256. **With a JTAG debugger attached, the checksum and SHA-256 are skipped.**
- **NOR programming only clears bits** [I]:
  - 0xFF→0xE9 and 0xE9→0x00 clear disjoint bit sets.
  - A torn enable or a torn disable therefore can never produce 0xE9 from the other direction.
  - The magic-byte check is exact, so a single-byte program works as an atomic bootability switch.

## Finding 1: design D lets the incoming guest run before the switch is committed

- **The gap [V code; model]:** design D makes the incoming guest bootable at step 10, but writes the ACTIVE record only at step 12.
- **Who boots the guest in that gap** (stock keyboot):
  - every non-power-on reset (panic, watchdog, brown-out ISR, USB reset, deep-sleep wake with DDLB);
  - with `LauncherOnKey` configured, also every power-on without the key.

  The guest then writes data normally.
- **Result:** at depth 4, the model records thousands of schedules in which a guest wrote while the record said STAGED or STAGING ([counterexamples](../../research/guest-environments/results/counterexamples.md), §4).
- **If a torn record write always reads invalid:** D loses nothing (exhaustive search to 5 faults) [model].
- **If an interrupted record program can read valid on some boots and invalid on others** (a "marginal" program; an adversarial assumption [I][HW]):
  - D re-stages over the guest's writes (INV3);
  - or it boots a guest on torn `nvs` (INV1).
  - Each needs only 2–3 faults.
  - In 100k random runs with up to 12 faults, **312 runs** violated INV1 or INV3 [model].
- **D also mis-reconciles in three other ways** [model/I]:
  - Its "record seq < SD seq ⇒ a full image was restored" rule fires after an ordinary interrupted capture.
  - A "fresh / erase guest" option after the commit would discard post-commit writes.
  - Launcher's own boot can alter the staged `nvs` before the guest's first run.

## Finding 2: protocol P closes the window in the model

**Rules:**
- Commit (ACTIVE) **before** the image can boot.
- Disable the outgoing image **before** capturing its data.
- After the commit, touch only one byte.

**Switch A→B:**

| # | Step |
|---|---|
| P0 | **Precheck.** Refuse if a debugger is attached, or if the image has no appended SHA-256. Pre-verify B's generation |
| P1 | Write **LEAVING(A→B)** to the other record slot, then read it back |
| P3 | **Disable A:** program its magic byte 0xE9→0x00. A single-byte program; no erase |
| P4 | **Reuse or capture.** Reuse a committed generation equal to A's live data, or capture a new one. Read it back, verify it, commit it on SD |
| P5 | Write **STAGING(A@g′ → B@h)** |
| P6 | **Stage B, unit by unit.** Write sector 0 with the magic left at 0xFF, then the body, data and `nvs`. **Skip a unit only if its content hash matches the target** |
| P6′ | **G3c:** before the first unit that overwrites A's data, re-verify g′. If it's unreadable while A's data is still live, capture again and re-point STAGING (added 2026-12-01, see [Model hardening](#model-hardening-2026-12-01-review)) |
| P7 | *(residents only)* Write otadata → B's slot |
| P8 | Write **ACTIVE(B@h)**: the commit |
| P9 | **Enable B:** program its magic 0xFF→0xE9, then verify the image |

**Recovery,** first thing on every Launcher boot, before any other write:
1. **RP:** re-program the authoritative record **in place**.
2. **Scrub:** erase the other slot if it doesn't read valid.
3. Resume according to the state:
   - **ACTIVE** with enable pending → P9 only; **never touch data**.
   - **LEAVING** → P3.
   - **STAGING** → P6.
   - Target generation unreadable:
     - if every unit already matches B's manifest hashes, **finish the switch** (G5′);
     - otherwise roll back by rolling forward to A@g′.

**Model results** [model; [`deep-runs.txt`](../../research/guest-environments/results/deep-runs.txt)]:

| Configuration | Faults | Violations |
|---|---|---|
| P, marginal cells | exhaustive to 7 (15,778 nodes) | none |
| P, target generation corrupted mid-switch | exhaustive to 5 | none (safe refusals only) |
| P, 3 body blocks, B→A→B | exhaustive to 5 | none |
| P + resident + B1′ | exhaustive to 6 | none |
| P, three configurations × 100k random runs, ≤ 12 faults | — | none (safe stops only) |
| P (hardened), any one generation unreadable | exhaustive to 5; 100k random | none |
| P (hardened), two generations unreadable | exhaustive to 4 | no data violations; read-only recovery stops when both environments' only copies are lost |

- **Mutants [model]:** each guard was removed in turn, and every non-equivalent removal produced a violation: 15 of 15 originally, plus the three hardening guards (18 of 18).
  - *Verified-skip* and *scrub* are each equivalent alone, but required together.
- **Livelock [model]:** P converges if each session gets roughly one 64 KiB unit of progress. D needs a whole uninterrupted staging pass.

## Model hardening (2026-12-01 review)

An independent review of the models raised four items. Details and mutation results are in the [models README](../../research/guest-environments/README.md#changes-since-the-baseline).

### Corrupted generations (item 2)

- **The problem:** the original model let P reuse a capture that had become unreadable, and counted unreadable generations as valid copies.
- **Why the original runs missed it:** only the switch target could become unreadable in them, so the bug was latent.
- **With a fault that can make any generation unreadable,** and INV3 counting only readable copies, **P as researched loses writes** [model]:
  - **Rollback over the target's data:** a target generation becomes unreadable after the target is fully staged. P rolls back, overwriting the only readable copy of the target's data.
  - **Staging over the outgoing data:** the outgoing capture becomes unreadable before staging overwrites the outgoing data.
- **The two guards added above (G3c, G5′) plus "verify before reuse" at P4** make P clean with any one unreadable generation (exhaustive to 5 faults; 100k random runs).
  - **Adopted by the owner into P's preferred research design (2026-12-01).** P itself stays a research candidate.
- **With two unreadable generations,** P stops in read-only recovery only when both environments' only copies are gone [model].
- **Remaining assumptions:**
  - Rot between G3c's verification and the first overwrite within one session isn't modelled.
  - A single SD store with no replica can always lose data that exists only there.

### In-place re-programming (item 1): an explicit premise

- **Re-persisting (RP):** P re-programs the authoritative record in place, with identical bytes, to firm up cells that may be marginal.
- **The original model assumed an interrupted RP can't make a record read worse.** Call this **premise R**. It treated the operation as atomic.
- **What the sources say:**
  - The GD25Q64C datasheet only says "data corruption may happen" when a program is interrupted. It sets no limit on re-programming programmed bytes [V].
  - ESP-IDF's own NVS re-programs already-programmed bitmap words in place on every entry update [V].
  - Physics makes R plausible: identical data adds charge only to 0-cells [I].
- **Model results:**
  - With interrupted *erases* of record slots leaving the old record marginal (the best-founded new fault), P stays clean: exhaustive to 7 faults; to 5 combined with one unreadable generation [model].
  - **Without premise R, P fails at two faults.** A torn RP degrades ACTIVE, the older STAGING record wins while the guest's magic reads 0xE9, the stock keyboot boots the guest, and Launcher later re-stages over its writes [model].
- **Premise R must be validated on a sacrificial device, or designed out, before P could be adopted** [HW]. The owner prefers designing it out (2026-12-01); see the next section.

### Designing out premise R: G1c

**Goal:** keep P's guarantees under a conservative model in which any interrupted program or erase of a record slot can leave it torn: unreadable, or marginal (valid on some boots, invalid on others). Premise R is dropped entirely.

**G1c replaces G1** (the in-place re-program). It is a research candidate, not a mandated implementation.

| Rule | Why |
|---|---|
| Never re-program a written record | Nothing can degrade a record once it is programmed |
| Before acting on the authoritative record, erase torn slots, then **append a copy** (seq + 1) to a blank slot and read it back | A torn copy leaves the authoritative record exactly as it was, and nothing has acted on it yet |
| **Erase a valid record only after a newer record was programmed completely in the same session**, then erase all others | Without premise R the protocol cannot tell which valid record is the solid one an earlier session acted on. A record this session completed is known solid and has the highest seq |
| With no blank slot, **stop for the owner**; never erase a valid record to make room | Overwriting the oldest valid record instead is killed by the model: a run of torn copies can make the solid record the oldest |

- **Premises G1c still needs** [I], all of them already assumed by P:
  - a record program that completes is solid;
  - an interrupted program or erase affects only the slot being written;
  - a torn record reads invalid or as its intended content, never as other valid content (CRC);
  - each record slot is its own erase unit.
- **Model results** [model; [`premise-r-runs.txt`](../../research/guest-environments/results/premise-r-runs.txt); premise R dropped in every row]:

  | Configuration | Faults | Safety violations | Stops for the owner |
  |---|---|---|---|
  | P with G1 (reference) | exhaustive to 3 | INV1, INV2, INV3 | — |
  | P with G1 + B1′ keyboot | exhaustive to 3 | INV1, INV2, INV3 | — |
  | G1c, 3 or 4 slots | exhaustive to 5 | **none** | yes |
  | G1c, conservative profile (torn erases, 1 unreadable generation), 4 slots | exhaustive to 5 | **none** | yes |
  | G1c, conservative profile + resident + B1′; target corrupted mid-switch; 3 body blocks B→A→B | exhaustive to 4 | **none** | yes |
  | G1c, conservative profile, 100k random runs (≤ 12 faults, stops retried) | — | **none** | did not converge: 3 slots 2.7%, 4 slots 0.2%, 8 slots **0** |

- **The price is liveness.** The first stop needs exactly **S − 1 faults** with S record slots (measured for S = 2–5). Each fault that lands between a completed record program and the cleanup after it, or that tears a copy which then reads valid, leaves one more record the protocol cannot safely erase.
  - **This is inherent [I]:** whichever valid record the protocol erased, an adversary could have made it the only solid one. Only premise R, or knowing which program completed, avoids it.
  - **A stop is safe:** the model checks whatever any later reset would boot out of a stopped state (guest or resident), and retries Launcher.
- **Also slower to converge** under repeated power cuts: each session needs about 6 uninterrupted flash operations, against 3 for G1 [model livelock].
- **Not the answer:**
  - **A bootloader check alone** (B1′ with G1): it reads marginal records too.
  - **Copying to the other slot with only 2 slots:** the original `rp_other_slot` failure. With G1c's rules, 2 slots stay safe but stop after one fault.
- **Not modelled:**
  - **Witnesses as a second commit record** (the magic byte, sector 0 state): the stock keyboot would still boot an enabled image under a regressed record, so it would also need B1′ [I].
  - **Write hold-up hardware** [HW].
- **For an implementation [I]:** each firm costs an erase, a program and a cleanup erase; a sector erase takes 50–300 ms (datasheet). Packing records into sectors is studied below.

### G1c slot study (2026-12-01)

The owner adopted G1c as the preferred research direction, accepting less automatic recovery for stronger modelled data preservation, with **eight slots** as the initial research baseline. Not a production layout. Details, mutants and commands: [models README](../../research/guest-environments/README.md#g1c-slot-study-owner-adopted-baseline-8-slots); output: [`slot-study.txt`](../../research/guest-environments/results/slot-study.txt). Premise R is dropped in every row [model].

| Slots | Flash | Faults before an automatic stop (worst case) | Hottest sector erases per switch: first blank / rotating | Worst cleanup before a stop | Random storms not converged (100k, ≤ 12 faults) |
|---|---|---|---|---|---|
| 3 | 12 KiB | 2 | 3.00 / 2.00 | ≤ 0.9 s | 2,664 |
| 4 | 16 KiB | 3 | 3.00 / 1.50 | ≤ 1.2 s | 205 |
| **8** | 32 KiB | 7 | 3.00 / 0.75 | ≤ 2.4 s | 0 |
| 16 | 64 KiB | 15 | 3.00 / 0.38 | ≤ 4.8 s | 0 |

- **Independent of S:**
  - each switch writes 3 records (6 record erases, about 0.3 s typical and 1.8 s worst case);
  - recovery after one interruption is a single session;
  - a session needs at least 6 uninterrupted flash operations to make progress.
- **Endurance [S/I]:** at the datasheet's 100k cycles, the hottest record sector lasts about 33k switches when the first blank slot is reused, and about 133k with **rotation** over 8 slots. Rotation is safe in the model.
- **Owner-assisted recovery when no blank slot remains:**
  - Launcher stops without writing; every later boot from the stopped state is checked.
  - The owner removes the likely cause (power), then may confirm **one session that appends into a reserve slot** automatic sessions never use. The normal cleanup then frees the store.
  - Safe in the model; an unresolved stop then needs S + V − 1 faults.
  - Never safe: erasing or formatting the store; choosing a record by inspection; erasing the oldest record; writing back an old store image.
  - Beyond the reserve, only a host full-image restore remains: an owner decision that can lose recent writes.
- **Log-structured packing** (K sectors × E entries), with correlated faults (a torn sector erase degrades every record in it; optional program disturb):
  - the first automatic stop needs **(K − 1) × E** faults without program disturb, but only **K − 1** with it;
  - with disturb, a store must keep one record per sector, so packing becomes G1c with K slots;
  - G1c's "authoritative + 1" numbering is **unsafe** with packing (a torn, unscrubbable entry can tie it; INV3 at 3 faults). Ordering by log position fixes it in the model;
  - without disturb it also cuts wear (2 × 4 in 8 KiB: 0.75 erases per switch on the hottest sector) and needs fewer uninterrupted operations per session (k ≥ 4 instead of 6);
  - whether an interrupted program disturbs other records in its sector on this flash is unknown [?]. **Logical entries should not be counted as fault tolerance** until that is shown.
- **Liveness without R:**
  - the worst case is set by the number of independently erasable slots;
  - a "re-read" scrub of records that read both ways is safe but barely helps (2,664 → 2,604 unconverged runs at 3 slots);
  - rotation helps wear, not liveness;
  - write hold-up hardware is not modelled.
- **G1c still requires [I]:**
  - completed record programs are solid;
  - an interrupted operation affects only its own slot;
  - a torn record never reads as different valid content;
  - each slot is its own erase unit and failure domain.
- **These model results do not establish:**
  - physical flash-write durability;
  - independent physical failure domains;
  - CRC acceptance under every corruption;
  - SD durability;
  - cryptographic implementation correctness.

### SD durability (item 3): an explicit, unvalidated assumption

- **What the model assumes:** a synced, read-back generation file and an A/B manifest update survive later power cuts.
- **Why that isn't established:**
  - FatFs documents that an interrupted write can break the FAT structure [V appnote].
  - FatFs `f_rename` (ESP-IDF v5.5.4, R0.15) is a non-atomic register-then-remove sequence [V code].
  - Flash media can corrupt previously written data on power loss [S, by analogy from SSD/MLC sources; no SD-card-specific study found].
- **What still holds:** P's ordering and the G3c re-verification catch a capture lost *before* the outgoing data is overwritten.
- **What doesn't:** a committed generation damaged *afterwards* can be lost without a host replica.
- **Validate** with host fault injection on FatFs, then a power-cut rig on the real card type [HW].

### Crypto model scope (item 4)

- **The crypto model is symbolic,** and its header now says so. It finds (key, nonce) reuse scenarios.
- **It is not an implementation or a proof.** Implementation would need:
  - specialist review;
  - real test vectors;
  - interoperability tests;
  - a rehearsed offline recovery.

## Finding 3: bootloader changes

| Layout | Keyboot change needed | Size |
|---|---|---|
| No resident, single partition class | **None.** P on the stock keyboot is clean in the model | 0 |
| Resident app present (today's Option A) | **B1′:** boot Launcher if the record is valid **and** (state ≠ ACTIVE **or** guest magic ≠ 0xE9). Plain B1, which checks the record only, is killed by the model (a resident runs during "ACTIVE + enable pending") | ≈130–200 B [I] |

## Finding 4: what a proof of concept on today's device can and cannot show

- **Option A** (MeshCore resident, stock keyboot): an invalidated guest falls back to **MeshCore, not Launcher** [V fallback order].
- **That is not evidence for the no-resident invariant.** It only shows that real silicon rejects the invalidated image and that a resident beats Launcher [I].
- **First safe step: read-only.** Observe which app boots after a non-power-on reset (for example the hard reset after `esptool read-mac`), and record the reset reason.
- **No destructive proof of concept is authorized.** Physical tests of the bootability switch need a no-resident layout (a sacrificial device, or a later approved layout change).

## Finding 5: SD encryption (recommendation only; symbolic model)

- **Counter-derived schemes fail [model].** Every scheme that derives the per-file key, or the nonce, from a generation number (SD maximum + 1, flash counter + 1, parent + 1) reuses a (key, nonce) pair with different plaintext. That happens in at least two of: an interrupted-capture retry, restoring an older flash image, restoring an older SD backup, branching, and re-enrolment ([`crypto.txt`](../../research/guest-environments/results/crypto.txt)).
- **Recommended direction:** a per-file key `HKDF(SK, salt = random 32 B, info = context ‖ keyed content tag)`, in **Tink's AES-GCM-HKDF Streaming AEAD layout**, so the host can decrypt with tink-py.
  - Because the key is bound to the content, even a stuck RNG cannot encrypt two different plaintexts under one (key, nonce) [model].
  - mbedTLS 3.6.5 in the Launcher libs has GCM with hardware AES, and HKDF is enabled but not yet linked [V sdkconfig].
- **Scope:**
  - The model works on **symbolic** labels. It finds reuse scenarios.
  - It is **not** a cryptographic implementation and **not** a proof.
  - Any implementation needs:
    - specialist review;
    - real test vectors cross-checked against tink-py;
    - interoperability tests;
    - a rehearsed offline recovery on synthetic data.
  - **Do not build a bespoke protocol because the symbolic model passes.**

## Finding 6: Launcher space without losing observability [V size, real builds; function [HW]]

These are measurements of Launcher 3.0.0 (`4b06de69`), built offline. The baseline has 10,144 B free in its 0x150000 slot.

| Lever | Δ flash | Observability |
|---|---|---|
| `-flto-partition=one` | **−23,088 B** | Unchanged. The best first lever |
| newlib-nano with float, plus Launcher's four `%lld` sites patched | **−24,400 B** | Unchanged. Needs a nano libs build plus smoke tests |
| Both together | **57,792 B free** | Logs and asserts untouched |
| Fold `coredump` into `test` (environment mode only) | +64 KiB | Loses flash core dumps |
| Core dump off | −6,960 B flash, −2,824 B RAM | Today's libs produce **working** crash dumps; keep them in dev builds |
| No `-fstack-protector` | −8,480 B | **Not recommended**: loses stack-smash detection |

- **A development profile** (INFO logs plus the RAM log) still fits, with 22,688 B free, once partition=one and nano+float are applied.
- **Every destructive gate stays an explicit runtime check** in both profiles, never only an `assert`.

## Finding 7: a second SD partition as the store (feasible; not a security boundary)

- **Launcher can mount partition 2** through an offset diskio wrapper [V FatFs `FF_MULTI_PARTITION 1` in the libs].
- **Caveat 1: fall-through** [V `ff.c` v5.5.4:3336-3384]. Unmodified guests mount the first valid FAT volume. If partition 1 is missing, damaged or exFAT, **every guest silently mounts partition 2, the store.**
- **Caveat 2: USB mass storage** [V]. Launcher, Bruce and Bit Pirate expose the raw card over USB, partition 2 included.
- **Migrating the current card is destructive** (repartitioning) and needs explicit owner approval.

## Open hardware items

1. Do interrupted programs on this flash produce marginal reads? [?][HW, sacrificial device]
2. Is the second-stage boot log visible over the Cardputer's USB-C? [HW, read-only]
3. What reset reason does an esptool hard reset produce on this board? [HW, read-only]
4. **Premise R:** can an interrupted in-place re-program of identical bytes make a record read worse on this flash? (RP in place; magic 0x00 over 0xE9.) P with G1 depends on the answer; P with G1c does not [model]. A finite number of trials would be evidence, not a guarantee. [HW, sacrificial device]
5. Which Launcher boot-time code writes the default `nvs`? [HW, read-only plus two reads]

## Sources (accessed 2026-12-01)

- **M5Launcher** `3.0.0` `4b06de69` and beta `update_exist_firm` `a62a078d`: <https://github.com/bmorcelli/Launcher>.
- **myLibBuilder** `launcher_keyboot` `0e6e513d`: `bootloader_start.c`, `defconfig.common.append`.
- **ESP-IDF v5.5.4:** `bootloader_utility.c`, `esp_image_format.c`, `reset_reasons.h`, `ff.c`. <https://github.com/espressif/esp-idf/tree/v5.5.4>.
- **Tink AES-GCM-HKDF Streaming AEAD:** <https://developers.google.com/tink/streaming-aead/aes_gcm_hkdf_streaming>.
- **Models:**
  - [`txn_model.py`](../../research/guest-environments/models/txn_model.py)
  - [`crypto_model.py`](../../research/guest-environments/models/crypto_model.py)
  - [`deep_runs.py`](../../research/guest-environments/models/deep_runs.py)
