# Guest environments under M5Launcher: research findings (B8, #9)

The durable findings of the 2026-12-01 guest-environment research.
- **Models and outputs:** [`research/guest-environments/`](../../research/guest-environments/README.md).
- **Status:** research. Nothing here is an approved architecture or a hardware-validated guarantee. **No production record-store configuration has been chosen** (2026-12-02).
- **Protocol P is the preferred research candidate.** It is not approved, and it is not hardware-validated.
- **Owner decision (2026-12-01): G3c and G5′ are part of P's preferred research design**, with the safeguards they implement:
  - re-verify the outgoing generation before staging can overwrite the outgoing data, and capture again while that data is still live;
  - keep already-staged, verified data when a source becomes unreadable, rather than rolling back over it.

  This adopts them into the research design only. P is still not an approved production architecture and not hardware-validated.
- **Premise B (found 2026-12-02) [model]: a record slot that reads blank can later read valid.** `txn_model.py` decides which record slots to erase from their true contents; an implementation can only read them. With a rule that decides from reads, G1c loses a committed guest's writes after 4 faults, with 3, 4 or 8 record slots. So:
  - every earlier G1c result, including the 8 + 1 rotating configuration below, holds only under its original fault model, in which a slot that reads blank is blank. Those results are kept unchanged as historical evidence;
  - **a slot that reads blank can subsequently read valid**, so an implementation must not trust a blank-looking slot;
  - F1 and the other mitigations are research candidates. None has been chosen.

  See [Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02).
- **Two caveats from the 2026-12-01 model review:**
  - P as researched **depends on an unvalidated physical premise R** (in-place re-programming never degrades a record).
    - **Designed out in the model** by variant **G1c** (firm by appending a copy, never by re-programming). Its price is liveness: after S − 1 well-placed faults, S being the number of record slots, recovery stops for the owner instead of guessing. See [Designing out premise R](#designing-out-premise-r-g1c).
    - **Owner decision (2026-12-01):** G1c is the preferred research direction, with an **eight-slot** initial research baseline. That is not a production flash layout. See [G1c slot study](#g1c-slot-study-2026-12-01).
    - **Owner decision (2026-12-01), preferred research configuration:** G1c with **8 automatic record slots + 1 owner-confirmed reserve slot**, **rotating** allocation across the 8, and sector packing kept as a non-default alternative. That is 36 KiB at one 4 KiB erase sector per slot. It was approved as a **research baseline**: not a production architecture or flash layout, and not authorization to implement. Since premise B it is a **historical baseline** for comparisons. See [Preferred research configuration: historical 8 + 1 baseline](#preferred-research-configuration-historical-8--1-baseline-owner-decision-2026-12-01).
  - It also depends on an **SD-durability assumption**.
  - See [Model hardening](#model-hardening-2026-12-01-review).
- **Byte-level harness (2026-12-02) [model]:** an implementation that decides only from what flash *reads* needs rules the abstract model gets for free by inspecting true slot contents. Examples: a record slot that reads blank can later read valid, and P3's disable must not depend on a read-back. Counterexamples, mitigations, costs and the AN500 / SD-revert fault classes: [byte-level fault harness](../../research/guest-environments/README.md#byte-level-fault-harness-track-c-2026-12-02). The harness makes SD writes durable at every session start and gives data units self-describing tags, so its SD-barrier result and two of its mitigations are optimistic. Those assumptions, the 2026-12-02 supplemental results and the remaining counterexamples are listed in its [supplemental section](../../research/guest-environments/README.md#supplemental-research-2026-12-02-assumptions-qualifications-and-remaining-counterexamples). None of it validates an architecture.
- **Lifecycle Stage 0 (2026-12-10/11, #9, #77) [model]:** a byte-level model of stock Launcher 3.0.0's backup, restore,
  delete and install flows and of an owner-driven minimal safeguard set, compared with C/S2, D, R-data, G3 and protocol
  P. See [lifecycle-stage0.md](lifecycle-stage0.md). It reuses this harness's NOR and SD fault models and doesn't change
  any result here.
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
  - each record slot is its own erase unit;
  - *implicit, identified 2026-12-02:* a slot that reads blank holds no record (premise B). The model's cleanup reads true slot contents, so every row below assumes it; it fails in the byte-level model. See [Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02).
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

The owner adopted G1c as the preferred research direction, accepting less automatic recovery for stronger modelled data preservation, with **eight slots** as the initial research baseline. Not a production layout. Details, mutants and commands: [models README](../../research/guest-environments/README.md#g1c-slot-study-owner-adopted-baseline-8-slots); output: [`slot-study.txt`](../../research/guest-environments/results/slot-study.txt). Premise R is dropped in every row [model]. Premise B is assumed in every row, including the packing rows (identified 2026-12-02; see [Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02)).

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
- **Owner-assisted recovery when no blank slot remains** (modelled behaviour and its limits for the preferred 8 + 1 configuration: [The owner-confirmed reserve](#the-owner-confirmed-reserve-modelled-behaviour-and-boundaries)):
  - Launcher stops without writing; every later boot from the stopped state is checked.
  - The owner investigates and removes the likely cause (power), then may confirm **one session that appends into a reserve slot** automatic sessions never use. The normal cleanup then frees the store. The model does not assume the investigation succeeds: owner sessions are interrupted like any other.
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
  - each slot is its own erase unit and failure domain;
  - *implicit, identified 2026-12-02:* a slot that reads blank holds no record (premise B).
- **These model results do not establish:**
  - physical flash-write durability;
  - independent physical failure domains;
  - CRC acceptance under every corruption;
  - SD durability;
  - cryptographic implementation correctness.

### Preferred research configuration: historical 8 + 1 baseline (owner decision, 2026-12-01)

**Status (2026-12-02): historical baseline.** The owner approved this configuration on 2026-12-01 as a **research baseline**. It was never a production architecture, and no production record-store configuration has been chosen. Every result in this section comes from `txn_model.py`, whose cleanup reads true slot contents, so each holds only under premise B; [Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02) gives the counterexample and what changes without it. The results below are unchanged, kept as historical evidence about the model.

| Element | Preferred research configuration |
|---|---|
| Record firming | **G1c**: firm by appending a copy, never by re-programming a record in place |
| Automatic record slots | **8**, each its own independently erasable 4 KiB sector |
| Owner-confirmed reserve | **1** more slot (sector), used only by a session the owner confirms |
| Allocation | **Rotation** across the 8 ordinary slots (`pick='next'`) |
| Sector packing | Kept as a **non-default** research alternative |
| Flash | **36 KiB** (9 × 4 KiB) |

- **Status:** a research baseline. It is not a production flash layout, not an approved architecture and not authorization to implement; a production implementation needs a separate design and implementation authorization. Nothing here is hardware-validated.
- **Why packing stays non-default:** its capacity saving rests on unverified assumptions about correlated damage and program disturb inside one erase sector [?]. The packing counterexample (the "authoritative seq + 1" tie) and its corrected model behaviour are kept, with a regression test. A physical experiment would need separate approval and sacrificial hardware.
- **The slot study measured rotation and the reserve separately, never together.** The combination is now modelled directly: [`preferred_config.py`](../../research/guest-environments/models/preferred_config.py), output [`preferred-config.txt`](../../research/guest-environments/results/preferred-config.txt), method and provenance in the [models README](../../research/guest-environments/README.md#preferred-research-configuration-8--1-reserve-rotation-historical-baseline). Premise R is dropped throughout.

#### What the model showed for the combination [model; assumes premise B]

| Check | Result |
|---|---|
| Exhaustive from a fresh store, marginal programs | **No safety violations** to 6 faults (270,446 nodes); no stop |
| Exhaustive, conservative profile (torn erases, one unreadable generation) | **No safety violations** to 5 faults (571,791 nodes); no stop |
| 100k random storms, ≤ 12 faults, seed 7, conservative | **None failed to converge** (the rest ended in safe refusals: SD absent or target unreadable); no owner confirmation was needed |
| Out of a full store (7 torn copies), any reset: 2 more faults; conservative, 1 more | **No safety violations**; one more well-placed fault can leave an unresolved stop |
| The same rules at 2 + 1 and 3 + 1 (owner checkpoints reachable), conservative, exhaustive to 4 faults | **No safety violations**; first unresolved stop at exactly S + V − 1 faults (2 and 3) |
| Worst-case faults before an unresolved stop | **8 = S + V − 1.** A constructive witness reaches it with 8: 7 torn copies fill the ordinary slots, then 1 fault during or right after the reserve write. Exhaustive search finds no stop of any kind below 7 faults (to 6); that the bound is exactly 8 at this size is inferred from the S − 1 pattern and the exhaustive small analogues [I] |
| Livelock | Unchanged: a session needs at least 6 uninterrupted flash operations |

- **A fix found by combining them:** with rotation, an owner-confirmed session took the reserve even when its own scrub had just freed an ordinary slot ("next blank after the authoritative slot" can be the reserve). Safety was unaffected, but it spent the reserve needlessly. The model now uses the reserve only when no ordinary slot is blank, which is what `pick='first'` already did; earlier results are unchanged.

#### Endurance: modelled erase frequency is not measured endurance

| Quantity | Value | What it is |
|---|---|---|
| Modelled erase frequency [model] | **0.75 erases per switch** on each of the 8 ordinary sectors; **0** on the reserve | Erase operations the modelled protocol issues per uninterrupted switch (3 records per switch, each erased before programming and cleaned up after) |
| Extra erases from interruptions [model] | ≤ 7 record erases to recover from one interruption; ≤ 8 for the worst cleanup before a stop; 2 reserve erases per owner recovery | Only when interruptions happen |
| Manufacturer rating [V datasheet; S for this board] | 100k program/erase cycles per sector | GD25Q64C datasheet Rev 3.0. This board's in-package flash is identified only as GigaDevice JEDEC `C8 4017` (GD25Q64 class); the exact part, revision and its own guarantee are **unknown** |
| Measured endurance [HW] | **None** | No cycling test has been run. One would need sacrificial hardware and separate approval |
| Switches before the hottest record sector reaches 100k cycles [I] | ~133k (rotation) vs ~33k (first blank) | Arithmetic on the two rows above. It assumes the rating applies to this part, even wear and no other writes. A ratio, not a lifetime prediction |

- **These rates assume premise B** (added 2026-12-02). Cleanup that decides from reads must erase blank-looking slots too. With F1 at 8 + 1 rotating, the byte-level model gives 14 record erases per switch instead of 6, **1.625** on the hottest ordinary slot instead of 0.75 (about 62k switches to 100k cycles instead of 133k), and **1.0 on the reserve**, which F1 scrubs every session [model]. See [Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02).
- **Rotation spreads record-store wear without new physical assumptions** [model]: it changes only which blank slot is chosen. It is safe in the model and has regression tests.
- **Record-store rotation does not establish the endurance of the whole system** [I]. In the same model each switch also rewrites about once: the guest slot's sector 0 (erased), each image unit, the data partition and `nvs`, plus two magic-byte programs and usually one SD capture. Those regions already take more erases per switch than the rotating record store. Not modelled at all:
  - the guest's own runtime writes to its data partition and `nvs`;
  - application replacement (installing new firmware, Launcher updates);
  - data staging and other writable partitions (Launcher's own `nvs`, the core-dump partition);
  - SD-card wear inside the card's controller.

  A whole-system wear budget is an open item ([category 2](#open-research-items-by-priority-2026-12-01)).

#### The owner-confirmed reserve: modelled behaviour and boundaries

**What the reserve is for.** It adds a **deliberate investigation checkpoint**: a fault storm that fills the automatic slots stops the device, and another write happens only after the owner has looked at the cause and confirmed it. **It does not add fault tolerance:** 9 automatic slots would also tolerate 8 faults before a stop (S − 1 = 8), the same as 8 + 1 before an unresolved stop (S + V − 1 = 8) [model pattern, exhaustive for small S; I at this size].

**How owner-assisted recovery is initiated** [model]:
1. An automatic session scrubs records that read invalid, finds no blank ordinary slot, and **stops** (`wait:no-blank-record-slot`) without writing anything further. It never erases a valid record, formats the store or picks a record by inspection.
2. Every later boot from the stopped device (Launcher on power-on, whatever the keyboot selects on other resets) is checked under every possible read: no violations. A guest whose ACTIVE record is authoritative may keep running, and its writes are tracked.
3. A stop is not necessarily permanent. In the modelled full store, only 1 of the 256 read combinations stops; in the others the next session either scrubs a torn copy that now reads invalid and continues (127), or finds the device already stable (128).
4. The owner then **confirms one session**. It runs the same protocol but may append into the reserve, and only if no ordinary slot is blank even after its own scrub. When the copy completes, the normal cleanup erases every ordinary slot.

- **Not modelled:** how the stop is shown, how the confirmation is given or authenticated, the investigation itself, or whether the cause was actually removed. Faults are injected into owner-confirmed sessions exactly as into automatic ones, so the results do not depend on the investigation succeeding.

**If the reserve write is interrupted** [model; 8 + 1, torn erases modelled, next boot with every torn record reading valid]:

| Interrupted | Store afterwards | Next boot |
|---|---|---|
| Before or during the reserve erase; or the program, with the copy reading invalid | Reserve still blank, or scrubbed as soon as the torn copy reads invalid | Stops again; **the owner may confirm again** |
| During the program, with the torn copy reading valid | Reserve holds a torn copy | **Unresolved stop**: no usable reserve |
| After the copy completed, before the first cleanup erase completed | Reserve holds a solid copy, ordinary slots still full | **Unresolved stop**: the next session cannot know the copy completed |
| After the first cleanup erase | At least one ordinary slot blank | **Automatic sessions continue** |

- Every boot from every one of these states is safe in the model, and exhaustive searches out of the full store add no safety violations (table above).
- So one well-placed fault during or right after the reserve session uses the reserve up.

**How the reserve becomes available again** [model]:
- After a successful owner session the reserve holds the only record, and the device is stable.
- There is **no separate re-arm step.** The reserve is erased by the normal cleanup after the **next completed record program**: on the next switch, the first record goes into an ordinary slot and its cleanup erases the reserve.
- **Until then the reserve is occupied.** A storm during that next switch that fills all 8 ordinary slots before any session completes (8 faults) reaches an unresolved stop with no reserve left. That is still S + V − 1 faults, so the worst case is unchanged, but there is no usable owner checkpoint before the last one. In the small analogues, the first unresolved stop from the recovered state also comes at S faults (2 + 1: 2; 3 + 1: 3).
- Re-arming inside the owner session (one more copy into an ordinary slot, whose cleanup erases the reserve) would close that window. It is not modelled [I]; see [category 2](#open-research-items-by-priority-2026-12-01).

**When no usable reserve remains** [model]:
- Every session, automatic or owner-confirmed, **stops without writing**, and every boot from that state is checked and safe.
- Still not necessarily permanent: if a later boot reads a torn copy as invalid, it is scrubbed and the protocol continues on its own; a torn reserve copy that reads invalid is scrubbed too, and the owner may confirm again.
- Otherwise the protocol offers nothing more. The remaining path lies outside it: a host full-image restore (not modelled; an explicit owner decision that can lose writes made since that image), or a design change.
- Never, even for the owner: erasing or formatting the record store; choosing a record because it "looks right"; erasing the oldest record to make room; writing back an old copy of the store.

**Boundaries.** Owner intervention is **not a guarantee of recovery from arbitrary hardware failure.** All of the above holds only within G1c's premises: completed record programs are solid; an interrupted operation affects only its own slot; a torn record never reads as different valid content; each slot is its own erase unit and failure domain [I]; and, implicitly, a slot that reads blank holds no record (premise B, identified 2026-12-02 and violated in the byte-level model). None of the reserve questions has been re-checked with a premise-B mitigation. A part that wears out or stops erasing, a correlated failure across sectors, a CRC that accepts a corrupted record, or SD damage after the outgoing data is gone is outside the model, and a reserve write cannot repair it.

### Premise B: a blank-looking slot can later read valid (2026-12-02)

**Status.** Every G1c result above, including the [historical 8 + 1 baseline](#preferred-research-configuration-historical-8--1-baseline-owner-decision-2026-12-01), was obtained under a hidden assumption that fails in the byte-level model. Those results are kept unchanged: they remain correct statements about `txn_model.py`, and they hold only under that model's original fault model. **No production record-store configuration has been chosen.** F1 and the other mitigations below are research candidates.

**The assumption** [V code; model]. `txn_model.py` decides which record slots to erase from their true contents: `scrub_others()`, `collect()` and `blank_slot()` test whether a slot holds anything (`s.lra[i] is not None`). Code on the device can only read the slot. The model therefore assumes **premise B: a slot that reads blank (all 0xFF) holds no record, and stays blank.** The historical G1 scrub (`repersist()`) and the packing variant (`blank_entry()`) decide the same way, so their rows assume it too.

**The counterexample** [model]. In PR #36's byte-level fault harness every decision reads bytes. A record copy whose program or erase was interrupted can read 0xFF on one boot and as a valid record on a later boot. Under the implementable rule "a slot that reads 0xFF is blank; erase non-blank slots that fail their check", G1c loses a committed guest's writes after **4 faults**, with 3 and 4 slots and with 4 and 8 rotating slots:
1. A switch to B is cut during a cleanup erase, leaving a marginal record (fault 1).
2. Three later boots run with the SD card absent. Each session firms the authoritative STAGING record by appending a copy with the next sequence number, and each copy's program is cut (faults 2–4). The torn copies read differently from boot to boot.
3. On the next boot the torn copies read blank, so neither the scrub nor the cleanup erases them. The switch completes, ACTIVE(B) is committed, and B runs and writes.
4. On a later boot one torn copy reads valid as STAGING with sequence number 6, above the commit's. It becomes authoritative, and Launcher re-stages over B's writes (`INV3:lost-writes-of-B`).

The witness is a deterministic regression test in PR #36 (`PremiseB.test_witness_a_blank_reading_copy_outranks_the_commit` in `tests/test_byte_harness.py`). An independent abstract-model study (track A, 2026-12-01, a local note) found the same class at the same bound.

**A cheaper detector** [model; reproduced 2026-12-02]. A runtime noninterference check on the abstract model (sessions that read the same bytes must issue the same operations) finds the dependency without needing an invariant to break: 1,610 leaking observation groups for 8 + 1 at depth 3, and **0** with F1 patched in, for 8 + 1 and for 4 + 1. The historical 2-slot G1 configuration still leaks (178 groups), because its scrub is outside F1.

**What changes** [model]:

| Earlier result (kept) | What it assumed | Without premise B |
|---|---|---|
| 8 + 1: no safety violations to 6 faults (5 conservative); 8 faults to an unresolved stop; the reserve's four questions | Cleanup knows which slots hold a record | G1c with a read-only rule loses writes at 4 faults. With F1: clean to 4 faults in the byte harness (3 slots and 8 rotating), to 3 under the AN500 erase faults. The 8-fault worst case and the reserve questions have **not** been re-checked with any mitigation |
| Record wear at 8 + 1 rotating: 6 erases per switch, 0.75 on each ordinary slot, 0 on the reserve (about 133k switches to 100k cycles) | The same | F1: 14 erases per switch, 1.625 on the hottest slot (about 62k), and **1.0 on the reserve**. F1 + dedup: 11 and 1.25 (about 80k) |
| More slots, less record wear (4 + 1: 1.50; 8 + 1: 0.75) | The same | Much weaker under F1, which costs about one erase per slot per writing session: 4 + 1 at 2.25, 8 + 1 at 1.625, 16 slots at 1.31. **Fewer slots do not win on hottest-sector wear**; they win only on total erases (10 against 14) and record-store time |
| The record store wears less than any staged region | The same | Under F1 the record store is the hottest sector for switches that stage a guest (1.62 against 1.07 for guest data). See the full-system endurance study (PR #34) |

**Candidate mitigations** (research only; none chosen) [model unless marked]:

| Candidate | Evidence so far | Record erases per switch; hottest slot (8 + 1, rotating) | Open |
|---|---|---|---|
| **F1:** before the first append, erase every non-authoritative slot that does not read valid, blank-looking ones included | Clean to 4 faults (3 slots; 8 rotating) and to 3 under AN500 erase faults (PR #36). No noninterference leaks at depths 3 and 4 | 14; 1.625; reserve 1.0 | Depth ≥ 5; the combined fault storms; the most expensive known fix |
| **F1 + dedup:** F1, but skip the pre-program erase of a slot this session already erased to completion | Clean at F1's depths: 4 (3 slots; 8 rotating), 3 under AN500, 3 under any-threshold reads; same outcome kinds as F1 under AN500 + BITLINE. *Scoped 2026-12-03:* the 8-slot search was 8 + 0, not the 8 + 1 of the cost column; dedup decides from "this session completed that erase", which cannot be trusted if an erase that reported completion can leave weak cells, for example under low supply | 11; 1.25 | One guarded change, not independently reviewed |
| **gc-all:** after an append, erase every other slot | Clean to 4 faults (PR #36; abstract profile, 3 slots, torn erases 2-level only) | 13; 1.50 | — |
| **Two-transaction records** | Remove the torn-*program* source (PR #36 finding 1a). **Not a fix alone:** a 5-fault counterexample exists once an erase can be cut after one charge level (its witness also uses 4 slots with rotation; which difference it needs was not isolated). The protection depends on the write path issuing at least two program transactions per record | 6; 0.75 (6 program transactions) | A write-path guarantee; the erase question below |
| **Firm without a seq bump** (re-program in place, or copy with the same seq) | Clean at depth 4 (3 + 0, 8 + 1) and depth 5 (3 + 0). *Scoped 2026-12-03:* abstract profile only (torn erases 2-level), where two-transaction records are also clean to 5. Re-programming in place is clean only because the model cannot make a re-program read worse (premise R); the same-seq copy does not need that | 6; 0.75 | Re-programming programmed cells [?][HW] |
| **Tomb:** retire slots by programming them to 0x00, as ESP-IDF NVS retires entries | Clean at depth 4 (3 + 0, 4 + 1, 8 + 1). *Scoped 2026-12-03:* abstract profile only (torn erases 2-level); the low erase count comes with 14 program transactions per switch at 8 + 1 (G1c: 3), re-programming 0x00 in place, and the model has no program disturb | 3; 0.375 | The reserve is re-programmed without an erase [?][HW]; a record-format change |
| **Epoch ordering:** an SD-claimed epoch, or a unary counter in flash | Defeats the replayed witnesses; **no exhaustive bound** (every search hit its time cap) | 6; 0.75, plus one SD write or one 1-byte program per switch | A bound; SD coupling, or counter rollover |
| Treat premise B as a physical premise to test (E2) | — | As published | A test that can see charged cells that read blank [?][HW] |

**Evidence classes.** Rows marked PR #36 are tracked tests and searches there. Everything else comes from the 2026-12-02 supplemental research (local notes; PR #36 adds the scripts, patches and representative outputs under `research/guest-environments/supplemental/`). Re-run on 2026-12-02 with identical output: the cost tables, the 4 + 1 and slot-count comparison, the 5-fault two-transaction witness, the noninterference counts at depth 3, and the F1 + dedup checks. Run once by the research agent and not repeated: the depth-4 and depth-5 searches of firm, tomb and epoch, and the depth-4 noninterference run. None of the alternative rules has been independently reviewed, and none has been run under the AN500 + BITLINE storms. *Added 2026-12-03:* a targeted review of PR #36's supplemental research scoped these results to the tracked runs; its corrections and open items are in [`supplemental/README.md`](../../research/guest-environments/supplemental/README.md).

**The most decision-relevant physical question** [?][HW]: does this board's GD25Q64-class flash pre-program a sector before erasing it, as Renesas AN500 §1 describes for its parts? If it does, a partially erased record would read uniformly rather than as blank-then-valid, so in this model two-transaction records might close premise B [I]. The GD25Q64C datasheet revision that might say so needs a vendor login and was not read.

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

## Open research items by priority (2026-12-01)

Sorted into the owner's three categories. The sorting is a proposal for the owner to adjust [I]. The next decision it is measured against is the separate design-and-implementation authorization, and the narrowly scoped local proof of concept in issue #9's acceptance criteria. Categories 1 and 2 come first; category 3 may run in parallel when justified, but must not delay practical work or lengthen the critical path.

**Unresolved, and kept visible:** physical durability (2.1), SD durability (1.1, 2.5), failure-domain independence (2.2) and cryptographic correctness (2.4). No model result here establishes any of them.

**Added 2026-12-02:** this list was written before premise B was found. Item 1.4 is new, and items 2.6 and 2.8 now depend on its answer (F1 changes the record store's wear and the reserve's).

**1. Needed for an upcoming engineering decision**

| # | Item | Why now | Kind |
|---|---|---|---|
| 1.1 | **SD commit durability, host side:** FatFs on a file-backed disk, with power cuts injected between sector writes | P's correctness assumes an atomic SD commit, and FatFs `f_rename` is not atomic [V]. The design has to name its commit format (A/B manifests with CRC and seq, not rename) | Host fault injection |
| 1.2 | **Record-store placement and encoding:** where the 36 KiB lives, how it coexists with Launcher's partition tables and existing installations; record header, check code and sequence encoding | Any design must specify them; the check code feeds 2.3 | Design input [I] |
| 1.3 | **Read-only observations for the proof-of-concept plan:** [hardware items](#open-hardware-items) 2, 3 and 5 | The validation plan needs the actual boot log, reset reasons and Launcher's own `nvs` writes | [HW, read-only] |
| 1.4 | **A premise-B mitigation** (added 2026-12-02): F1, F1 + dedup, firming without a seq bump, tomb, epoch ordering, or premise B as a physical premise to test ([Premise B](#premise-b-a-blank-looking-slot-can-later-read-valid-2026-12-02)) | Every record-store result depends on it, and it sets the record format and the wear budget. Missing: deeper searches and the combined fault storms for the alternatives, an independent review, and whether the flash pre-programs before erasing | Model searches and review; vendor documentation; [HW] E2 |

**2. Strengthens the established design against a concrete risk**

| # | Item | Risk it addresses | Kind |
|---|---|---|---|
| 2.1 | **Physical durability of a completed record program** (G1c premise 1) | A record that completed later reads invalid or different | [HW, sacrificial; separate approval] |
| 2.2 | **Failure-domain independence** (premises 2 and 4): do sectors share failure modes (block, charge pump, page buffer), and can an interrupted operation affect another sector? | Correlated damage across slots | [?]; vendor documentation first, then [HW, sacrificial] |
| 2.3 | **Check-code acceptance** (premise 3): the chance that a torn or corrupted record passes the chosen CRC or hash, for the record size used | A damaged record accepted as valid | Host analysis and fault injection |
| 2.4 | **Cryptographic correctness**, before any implementation that encrypts SD data: specialist review, real test vectors cross-checked against tink-py, interoperability tests, a rehearsed offline recovery on synthetic data | The symbolic model proves nothing about a real construction | Specialist review |
| 2.5 | **SD durability on the real card type** (after 1.1) | A committed generation damaged by a later write | [HW, power-cut rig] |
| 2.6 | **Whole-system wear budget:** erases per switch for every region (guest slot, data, `nvs`, Launcher's own writes, application replacement, staging, SD), and whether switching needs a rate limit | Record-store rotation does not bound the hottest region outside the store | Model counts plus source reading [I] |
| 2.7 | **The exact flash part and its own rating** | Endurance figures currently borrow the GD25Q64C datasheet [S] | [HW, read-only ID read] and vendor confirmation |
| 2.8 | **Re-arm the reserve inside the owner session** | The window after a recovery in which the reserve is occupied (above) | Model change and tests [I] |
| 2.9 | **Finer fault points:** rot between G3c's verification and the first overwrite in the same session | A capture lost inside that window | Model change [I] |
| 2.10 | **Harness coverage:** after a stop that a Launcher session reached by scrubbing, a guest boot is checked but the sessions after it are not explored. The searches out of a full store with any reset cover the main case | A missed interleaving | Model change [I] |

**3. Exploratory, no immediate engineering dependency**

| # | Item | Why it can wait |
|---|---|---|
| 3.1 | Premise R trials ([hardware item](#open-hardware-items) 4) | G1c designs R out |
| 3.2 | Do interrupted programs produce marginal reads ([hardware item](#open-hardware-items) 1)? | G1c already assumes the worst; a measurement could only relax the model. A torn record reading as *different valid* content would fall under 2.1–2.3 |
| 3.3 | Program disturb and correlated damage inside a sector; a log-order encoding that survives torn headers | Matters only if packing is reconsidered; a physical test needs separate approval and sacrificial hardware |
| 3.4 | Measured cycling endurance | Destroys the sample; no decision depends on it while the modelled record-store rate stays below the guest regions' (2.6 and 2.7 come first) |
| 3.5 | Write hold-up hardware (brown-out detection plus capacitance) | A hardware change; it would make "completed" observable |
| 3.6 | Witnesses as a second commit record | Would also need B1′ |
| 3.7 | Re-read scrub; slot counts other than 8 | Small or no gain at the chosen size |
| 3.8 | Model scope: FAT internals, partition-table writes, full-image restore after an unresolved stop, Launcher's own `nvs`, marginal cells in data blocks, concurrency | No current design choice depends on them |

## Open hardware items

1. Do interrupted programs on this flash produce marginal reads? [?][HW, sacrificial device] (category 3)
2. Is the second-stage boot log visible over the Cardputer's USB-C? [HW, read-only] (category 1)
3. What reset reason does an esptool hard reset produce on this board? [HW, read-only] (category 1)
4. **Premise R:** can an interrupted in-place re-program of identical bytes make a record read worse on this flash? (RP in place; magic 0x00 over 0xE9.) P with G1 depends on the answer; P with G1c does not [model]. A finite number of trials would be evidence, not a guarantee. [HW, sacrificial device] (category 3)
5. Which Launcher boot-time code writes the default `nvs`? [HW, read-only plus two reads] (category 1)

## Sources (accessed 2026-12-01)

- **M5Launcher** `3.0.0` `4b06de69` and beta `update_exist_firm` `a62a078d`: <https://github.com/bmorcelli/Launcher>.
- **myLibBuilder** `launcher_keyboot` `0e6e513d`: `bootloader_start.c`, `defconfig.common.append`.
- **ESP-IDF v5.5.4:** `bootloader_utility.c`, `esp_image_format.c`, `reset_reasons.h`, `ff.c`. <https://github.com/espressif/esp-idf/tree/v5.5.4>.
- **Tink AES-GCM-HKDF Streaming AEAD:** <https://developers.google.com/tink/streaming-aead/aes_gcm_hkdf_streaming>.
- **Models:**
  - [`txn_model.py`](../../research/guest-environments/models/txn_model.py)
  - [`crypto_model.py`](../../research/guest-environments/models/crypto_model.py)
  - [`deep_runs.py`](../../research/guest-environments/models/deep_runs.py)
  - [`premise_r_runs.py`](../../research/guest-environments/models/premise_r_runs.py)
  - [`slot_study.py`](../../research/guest-environments/models/slot_study.py)
  - [`preferred_config.py`](../../research/guest-environments/models/preferred_config.py)
