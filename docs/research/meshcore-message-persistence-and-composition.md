# MeshCore fork: message-history persistence and the composition of the fork PRs

Research record, 2026-12-15. It covers how the lab's MeshCore Cardputer fork ([skwid138/meshcore_cardputer](https://github.com/skwid138/meshcore_cardputer), a fork of zbruceli/meshcore_cardputer) keeps its message history on flash, what the open draft fork PRs change, and how they compose into one build.

- **States.** Everything below is **implemented** on draft fork PRs and **automatically validated** at most: host tests with ASan/UBSan, exhaustive and seeded host models, targeted mutants, and a host build of the real SPIFFS code on an emulated flash. **Nothing here is hardware-validated.** A model result is evidence about the model, not the device.
- **Not a candidate.** The composed build in §5.5 is a measurement build, not a deployment candidate. Nothing here is proposed upstream.
- **Builds and recipes** are in [`research/meshcore-builds`](../../research/meshcore-builds/README.md). That README already covers the frozen `combined-opt-82` candidate and its ACK-attribution limits. Flash wear from `/msgs` rewrites is in [flash-endurance.md](flash-endurance.md).
- **Labels:** **[V]** verified here against a cited primary source (public code at the named commit, the public PR state, the public lab tooling); **[S]** a prior session's recorded run or review (private session records, 2026-12-13 to 2026-12-15), or the PR authors' own claims; **[I]** inference; **[HW]** needs physical validation; **[?]** unresolved.

## 1. The pieces

Fork PR heads, bases and draft state [V `gh pr view`, 2026-12-15; ancestry by `git log`]:

| Fork PR | Branch @ head | Base | Lab issue | What it changes |
|---|---|---|---|---|
| [#5](https://github.com/skwid138/meshcore_cardputer/pull/5) | `feat/log-app-composed-sends` @ `948bf01` (frozen) | `main` | [#82](https://github.com/skwid138/cardputer-lab/issues/82) | Logs messages sent from the phone app; adds the ACK table `src/sent_msgs.*`. In `combined-opt-82` |
| [#10](https://github.com/skwid138/meshcore_cardputer/pull/10) | `fix/ack-entry-lifetime` @ `2987761` | #5 | #82 | ACK entry lifetime and attribution (`src/sent_msgs.*`, three call sites in `chat_client.cpp`) |
| [#7](https://github.com/skwid138/meshcore_cardputer/pull/7) | `fix/validate-stored-messages` @ `944ae44` | `main` (starts at #5's first commit `2ee35dd`) | [#98](https://github.com/skwid138/cardputer-lab/issues/98) | Checks each record as `/msgs` is loaded (`src/msg_record.*`, `msgsLoad()`) |
| [#8](https://github.com/skwid138/meshcore_cardputer/pull/8) | `fix/save-messages-before-app-reboot` @ `a43f94e` | `main` | [#99](https://github.com/skwid138/cardputer-lab/issues/99) | Saves the log before a reboot the app or the CLI asks for (`src/reboot_save.*`) |
| [#9](https://github.com/skwid138/meshcore_cardputer/pull/9) | `fix/bound-lazy-message-save` @ `651d296` | `main` | [#100](https://github.com/skwid138/cardputer-lab/issues/100) | Bounded lazy save, size-checked swap, boot recovery that keeps what it can't classify (`src/file_swap.*`, `src/lazy_save.*`, `store.cpp`) |
| [#11](https://github.com/skwid138/meshcore_cardputer/pull/11) | `fix/save-messages-before-power-off` @ `4141342` | #9 | #99 (referenced) | Saves the log before every software power off and says when it wasn't saved |

The deployed inputs, fork PRs #1 and #2, sit under all of these as in the public recipes. Base v0.5.0 is `a06ed3a`; MeshCore library `81dbae5`.

## 2. Baseline: the log on `main` and in the frozen #82 candidate

- **Format [V `a06ed3a` `src/store.h:55`; `948bf01` `src/msg_log.h:8,29`].** `/msgs` holds at most 96 records of 188 B, written whole. The record layout is pinned by a `static_assert`; no PR changes it, and #9 states it adds no file names [S, PR #9].
- **Eviction [V `a06ed3a` `src/store.cpp:169-180`].** When the log is full, a new record evicts the oldest record of the conversation with the most records. The frozen `combined-opt-82` candidate keeps `store.cpp` byte-identical to the deployed tree, so it evicts the same way.
  - So any test session on a full log evicts real history, and an app-slot rollback doesn't bring it back [S, #82 hardware plan]. The #82 smoke test therefore needs the owner's explicit acceptance of that loss as part of its own approvals.
- **Save timing [V `a06ed3a` `src/store.cpp:4,189,216-228`].** A change arms a save 5 s later, and each further change pushes it back. `storeLoop()` and `storeFlush()` clear the pending mark *before* saving, so a failed save looks like a completed one.
- **Swap.** Write `<path>.tmp`, remove `<path>`, rename. On this Arduino framework `SPIFFS.exists()` is true for every name, so `main`'s recovery always removes the temp file, the only copy included [S: review against framework-arduinoespressif32 `3.20017.241212`, `vfs_api.cpp`].

## 3. Persistence design (#9, with #8 and #11)

### 3.1 Saving

- **Timing [V `651d296` `src/lazy_save.h:11-13`].** 5 s after the last change, at most 30 s after the first unsaved change, a retry 30 s after a failure (changes don't pull it earlier). `storeFlush()` (reboot, power off) tries at once; it then prints no "next try" (`src/store.cpp:261-268, 292-294`).
- **Only a completed save clears "unsaved"** (`lazyAttempted`). Every check of the form "was it saved?" relies on this.
- **Size check after close [V `651d296` `src/file_swap.h:11-13`].** `File::write()` reports what reached the stdio buffer and `File::close()` returns nothing, so a flush that fails at close is invisible. The size read back after close is what counts.
- **No write over a possible only copy [V `src/file_swap.h:4-7`].** While the temp file is the only copy and its rename keeps failing, saves write nothing and fail.

### 3.2 Boot: what is read, kept or held

A hold makes that file's saves fail without writing for the rest of the session; the next boot reads the file again [V `651d296` `src/file_swap.h:59-96`]. Rows below are for `/msgs`; `/prefs` and `/quick` use the same mechanism.

| What the boot finds | What it does | Saves this session |
|---|---|---|
| `<path>` reads whole | Loads it | Normal |
| `<path>` whole, temp file beside it | Leaves the temp file (it may be `<path>`'s other name); asks for a save (`resave`) | One save at once (`/prefs`, `/quick`) or within 5 s (`/msgs`); it removes the temp file with the file in RAM |
| Temp file only, a whole save, rename works | Renames it in; boot line says so | Normal |
| Temp file only, rename fails or not a whole save | Reads it in place, never renames it in at boot | A save renames it in only if this session read it to its end |
| A size query fails | `HOLD_UNKNOWN`, nothing read | Refused |
| A read stops with an error | `HOLD_READ`; what was read is in RAM | Refused |
| `<path>` listed but its data read as missing (`READ_GONE`, ESP-IDF's ENOENT) beside a whole, non-empty temp file | Reads the temp file into RAM first, then removes `<path>` and renames the temp file in | One save |
| `<path>` read as missing, otherwise | Keeps its whole records, `HOLD_READ`, changes nothing on flash | Refused |
| Only copy (temp file) bigger than the 96-record buffer | `HOLD_EXTRA` | Refused |
| `<path>` bigger than the 96-record buffer | Reads up to 96, flags it partial | Normal |

- **Visible state [V `651d296` `src/store.cpp:279-290`, `src/ui.cpp:37-48, 346-348`, `src/file_swap.h:110-112`, `src/file_swap.cpp:178-192`].** A boot line names what was found. The 10 s serial health line carries ` only-in-tmp`, ` partial`, ` gone`, ` held`. While a file is held, or its last save failed, the status bar shows a `!` and the boot toast says `Not saving: msgs+prefs+replies` (whichever apply).
- **A held `/prefs`** runs that session on defaults, possibly "not onboarded" [S].

### 3.3 SPIFFS behaviour the design rests on

All [S] from source reads of SPIFFS `0dbb3f7` and ESP-IDF v4.4.7 `esp_spiffs.c`, reproduced on a host build of that SPIFFS; summarized in the public header [V `651d296` `src/file_swap.h:20-34`]:

- **Rename is not atomic.** It writes the new name's header, then deletes the old one. A cut in between leaves `<path>` and `<path>.tmp` as two names of one object, and removing or truncating either deletes the data both name.
- **ENOENT is not proof of loss.** Garbage collection moves a live page and deletes the original before it rewrites the file's index. A cut in between reads as `SPIFFS_ERR_DELETED` (ENOENT through the VFS), with the data whole on flash; a later collection can relink it. GC runs inside saves once the partition reaches its steady state.
- **A cut temp file is never a whole save of the log.** SPIFFS updates a file's size at the end of each write, and the stdio buffer is 4096 B, so a cut temp file lists 0 or a multiple of 4096 B. That is never a whole number of 188 B records below 192,512 B (188 KiB, the least common multiple), and the log is at most 18,048 B. So "whole and non-empty" separates a completed temp file from a cut one.
- **A SPIFFS data page holds 251 B** (256 less a 5-byte header), so reads go 251 B at a time and one bad page drops one page [V `651d296` `src/store.cpp:53`].
- **SPIFFS's own check is no way out.** `SPIFFS_check` on a two-names state removed both names.

### 3.4 Interruption evidence

| Evidence | Result at `651d296` | State |
|---|---|---|
| Exhaustive host model, two sessions, at most one fault per save or boot (cuts, torn writes, failed calls, GC relocation, split names, relink) | **0 violations in 1,663,488 sequences.** Counted apart: 27,810 lose what only RAM held, and 27,724 end in a stuck hold (both need two faults, §3.5). 226,484 resume only after a collection relinks moved pages | Automated. Counts [S]; the sweep and its oracle are in the public test (`651d296` `test/host/file_swap_test.cpp:965-976`) [V] |
| Seeded host model, 20,000 longer runs | 0 violations; 769 lose what only RAM held, 837 stuck holds, 6,498 resume after a relink | Automated [S] |
| Red runs: each round's new tests against the previous logic | `7b8d3ba`: 166 checks fail; `0fd767e`: 36,885 of 247,808 lose a record, 50,228 stop saving; `6755551`: 211,471 of 1,663,488 lose a record | Automated (red runs) [S] |
| Mutants on `file_swap.cpp` | 65: 62 killed, 3 equivalent | Automated [S] |
| Real SPIFFS `0dbb3f7` on the host, emulated NOR flash (64 and 112 blocks of 4 KiB), a cut at every flash program or erase | Single-cut sweeps of steady-state saves, torn programs, the boot's rename and `/prefs`: 0 lost. GC-relocation cuts: 0 lost, held, whole again after a later collection. GC steady state with a static second file (16,004 and 12,060 cut points): 0 records lost, the affected points held. A third cut after the second: 0 of 70 lose records | Automated; reproduced separately by the session's coordinator, with the reviewer's probe rebuilt from `git archive` of the head [S] |

- **What the evidence does not cover [HW]:** the real flash chip under brown-out (the emulation's NOR model is unvalidated), the device's real file mix and GC rate (the GC layouts are synthetic), and ESP-IDF's `stat()`/ENOENT behaviour on the device.
- **A record-boundary cut passes the size check.** A temp file cut exactly at a record boundary passes as a whole save; #7 checks the records themselves [V `src/file_swap.h:36-37`].

### 3.5 Repeated interruption: the stuck hold

- **Sequence [V `651d296` `src/file_swap.h:37-39`; S counts].** A rename is cut between its two steps. The next save of that file removes the temp name with the file in RAM, and a second cut stops it before it completes. What is left reads as missing, and the boot cannot tell that from a GC cut. It holds the file: the session starts from the records before the gap (often none), and saves of that file stop **at every boot**. No exit is automatic.
- **Trade-off chosen (owner direction, 2026-12-15):** never discard or overwrite a copy whose state is uncertain. At `6755551` the same two cuts lost what only RAM held and saving resumed. A third cut could then lose the kept records (294 of 658 cut points on the host SPIFFS build), which can't happen now [S].
- **A related pre-existing state.** 7 of 16,004 GC cut points leave SPIFFS's index pointing into reused pages for good: a read error, and so a hold, at every boot. This is the same at every head since `0fd767e`, while `main` loses the log there and resumes [S].
- **Possible exits (not implemented, owner decisions; §8):** a confirmed "replace it" in the UI, or a third file name, which would be a format change.

### 3.6 Reboots, power off, factory reset

- **#8 reboot save [V `a43f94e` `src/reboot_save.h`, `src/reboot_save.cpp:6-11`, `src/main.cpp:49,143-144`].** `RebootSaveLink` wraps the engine's app link and calls `storeFlush()` before a frame on which the engine reboots, using the engine's own predicate. `CardputerBoard::handleCommand` does the same for the CLI command `reboot` only. The factory reset is left alone: a save between the engine's format and its reboot would write the whole history back.
- **#11 power-off save [V `4141342` `src/main.cpp:238-251`, `src/target.h:15`, `src/ui.cpp:322`].** `CardputerBoard::powerOff()` runs the device's own power off for CLI `poweroff`/`shutdown`; G0 held 3 s and an empty battery already did (path list per PR #11's description [S]). It makes one save attempt and then goes on. If the log is still unsaved, the screen adds "Messages not saved". The serial line is `power off: no unsaved msgs` or `msgs NOT saved`, plus `; not saving: <what>`.
- **#11 needs #9 [V].** On `main`, `storeFlush()` clears the pending mark before saving (§2), so a failed save would read as saved. #11 is stacked on #9 for #9's completed-versus-attempted state.
- **Factory-reset failure path (pre-existing, open) [S, MeshCore `81dbae5`].** If the engine's factory reset fails to format, it sends an error and doesn't reboot. The lazy save, or a later power off, then writes `/msgs` back. The device's own reset formats and restarts, whatever the format returns. No PR changes either.

### 3.7 Where failures are reported

In the composed tree (§5):

| Path | Screen | Serial |
|---|---|---|
| Lazy save fails or the file is held | Status-bar `!` (boot toast at boot) | `msgs save failed (N of M attempts), next try in 30 s`; health line flags |
| Reboot save (#8) fails or is refused | **Nothing: the device reboots at once** | `msgs save failed (N of M attempts)` only |
| Power-off save (#11) fails or is refused | "Messages not saved" | `power off: msgs NOT saved; not saving: …` |
| #7 drops a record whose conversation is neither a DM nor a channel (erased from `/msgs` at the next save) | Nothing | `msgs: N damaged records dropped` only [V `944ae44` `src/msg_record.cpp:16`, `src/store.cpp:210`] |

## 4. ACK attribution limits

- **Frozen #5 (`combined-opt-82`).** Its limits are in the [builds README](../../research/meshcore-builds/README.md#82-candidate-deployed-protections--app-send-logging-built-2026-12-12): 16 entries, attribution by value, an ACK with a value two messages expect marks neither only while both entries are kept, and foreign ACK collisions.
  - In addition [V `948bf01` `src/sent_msgs.cpp:16-18, 71-76`]: an ACK marks every record of the message with a non-zero `out`, records loaded from flash included. So a record from an earlier session with the same conversation, timestamp and text (for example after a clock restart) can be flipped to `[ok]` [S: 24 violations in a review probe on #5 alone].
- **#10 [V `2987761` `src/sent_msgs.h:9-55`, `src/sent_msgs.cpp:18, 41-44, 71-80`]:**
  - **Lifetime.** An entry lives `min(24 h, max(10 min, 2 × the attempt's timeout))`; a repeat keeps the later end.
  - **Who it marks.** Only this session's records of a known direction (`out` 1 typed, 2 app). An unknown `out` is never marked.
  - **Memory.** A heard or ambiguous value is remembered until its entry ends.
  - **Making room.** A new entry takes a free (or expired) one. When all 16 are live, it takes, in this order: an entry whose ambiguous value another entry also holds; then a heard one; then a waiting one; last, the only entry left of an ambiguous value. Within each class, the one with the least time left.
- **Bound and residue [S: review probes P2, P3, P6 at `2987761`; adversarial generator, not field rates].**
  - No revival of an ambiguous value up to 200 other attempts, except the stated bound: all 16 entries lone ambiguous values.
  - With table pressure, unsafe marks fall from 18,403 (at `d92be14`) to 4,171, at −1.7 % correct marks and +1.8 % missed ACKs. The rest come from forgotten heard or waiting entries; none from ambiguous ones. Without pressure: 0 unsafe marks.
- **Consequences that remain [S].**
  - A misattributed ACK marks a DM `[ok]` and **stops a typed DM's retries**: a delivery consequence, not only display.
  - An ambiguous ACK marks nothing, so a typed DM is retried and can end `[x]` though it was delivered.
  - Another node's ACK with the same 32-bit value is not excluded.
  - The app's and the device's views can differ (the engine confirms its first match).
  - Exception, owner-acknowledged: when the app sends an earlier session's app message again, the loaded app record is updated and takes its ACK.
  - None of this is complete attribution.
- **Host-only cases.** The ambiguity and table-pressure cases can't be arranged by hand: typed timestamps are whole RTC seconds. The hardware steps in PR #10 cover only `[ok]` on typed and app DMs and liveness [S].

## 5. Composition

### 5.1 Order and constraints

Recorded order, on top of the deployed inputs #1 and #2: **#5 → #10 → #7 → #8 → #9 → #11**.

| Constraint | Why | Evidence |
|---|---|---|
| **#7 never with #5 unless #10 is included** | #7 makes loaded records safe (an unknown direction loads as ours and `ST_FAILED`), but #5's ACK and repeat code marks any record with a non-zero `out`, loaded ones included, so a session ACK can still flip such a record to `[ok]` (§4). #10 restricts marks to this session's known-direction records. The merge is textually clean, so nothing catches it | [V code; S probe: 27 violations on #5 + #7, 0 with #10]. Stated in PR #7 and PR #10 |
| **#11 depends on #9** | Stacked on #9's branch; uses `msgsSaveState().unsaved` and `storeNotSaving()` | [V: `651d296` is an ancestor of `4141342`; `4141342` `src/main.cpp:244-245`] |
| **#8 with #5: nest the app links** | Both define `static … app_link`, so the plain merge is textually clean but doesn't compile (loud, not silent). Nest them: `RebootSaveLink reboot_save(interface_manager, storeFlush)`, `AppSendTap app_link(reboot_save, appSent)` (with #4's radio gate, gate innermost) | [V `948bf01` `src/main.cpp:23`, `a43f94e` `src/main.cpp:49`]; PR #8 integration notes |
| **#7 with #9: resolve `msgsLoad()`** | A real conflict, one function. Keep #9's single `loadFile()` read; apply #7's `msgLoaded()` to each whole record, compacting; keep #7's drop line, then `if (msgs_file.resave) msgsChanged();` | [V both heads' `msgsLoad()`]; resolution text in PR #9's description |
| **The flash erase range grows by one sector** | 0x170000–0x2cafff (deployed, `combined-opt-82`) becomes 0x170000–0x2cbfff; the slot plan passes | [S measurement build] |

- **The final tree doesn't depend on the order [S].** With the same two function-level resolutions, three other merge orders gave the same final tree. The nesting placement is a free choice (the tree differs only there).
- **Rejected resolution of the #7 × #9 conflict [S].** The resolution for an earlier #9 head ended with `if (msgs_file.gone) msgsChanged();`. Kept with the current head, that line would arm a save for a held `/msgs`; a mutant with it is killed.

### 5.2 Semantic checks on the composed tree

All [S]: a host integration harness that compiles the real `store.cpp`, `msg_record`, `file_swap`, `lazy_save`, `sent_msgs` and `reboot_save` over a fake SPIFFS/VFS, with `main.cpp`, `chat_client.cpp`, `ui.cpp` and the engine transcribed (lines cited), not executed. The harness is published in `test/integration/` on the fork's test branch `integration/host-tested-messaging-2026-12-15` (head `7a478d9`, §5.5).

- **Storage protections.** The deployed storage-protection sources and `platformio.ini` are blob-identical to the deployed tree `e34760b`. Every new write goes through `store.cpp`'s one SPIFFS mount. There is no new format, erase or unmount.
- **Logging.** One accepted app attempt is logged exactly once through the nested links. A refused send logs nothing. A reboot frame saves once and logs nothing. The factory reset saves nothing through either link.
- **No unintended retry.** Records loaded from `/msgs`, from an only-copy temp file or from a cut temp file never load as `ST_SENDING`, and 10 minutes of the transcribed loop transmit nothing. Refused saves keep the 30 s ceiling.
- **Reboot and power off.** Each saves first, once. No engine path triggers both. A refused or failed save is reported (§3.7) and the reboot or power off goes on.
- **ACKs.** An ACK marks only the registering record. Loaded records stay byte-unchanged.
- **Holds.** A held `/msgs` arms no save and changes nothing on flash. A whole log with a temp file beside it gets exactly one save.
- **Results.** 8/8 host suites; 31 integration tests pass apart from one deliberately pinned difference (§5.3); 23/23 targeted seam mutants killed.

### 5.3 Behaviour that differs when composed

- **More than 96 records with damaged ones [V reading both heads; S test].** On #7 alone, `msgsLoad()` drops a damaged record and reads on until it has 96. Composed, #9 reads at most 96 once and #7 then drops, so fewer load (92 instead of 96 in one host case), and the next save keeps only those.
  - This firmware never writes more than 96 records; only damage or other software makes such a file.
  - Back-filling would need a second read, against #9's single-read design. The recorded recommendation is to accept and document it [?: not yet stated in the PRs].
- **Reboot path.** A failed reboot save is reported on serial only (§3.7). A `reboot: msgs NOT saved` line like #11's was suggested; it is #8's author's call.

### 5.4 Recipe shape and the recipe-tool hazard

Lab tooling `mc-test-build.sh` @ `2dfe4bd`, unchanged:

- **All 8 PRs listed as patches: refused [V lines 221-245].** The tool refuses stacked patches ("patches N and M are stacked, not independent"), and #10 stacks on #5 and #11 on #9.
  - Without that refusal, the fixed-base pre-resolution would have dropped all of #10, and #9's and #11's hunks in `store.cpp`, `store.h` and a test [S simulation].
- **Stack tips only (#1, #2, #10, #7, #8, #11): accepted [S].**
  - `conflicts_resolved` must list exactly the five conflicted files [V lines 404-470]: `README.md`, `src/main.cpp`, `src/msg_log.h`, `src/store.cpp`, `test/host/run.sh`.
  - Each conflicted file is pre-resolved by taking the accumulated side whole. That drops all of #9's `store.cpp` change, so the tracked resolution must restore it, plus the #7 × #9 `msgsLoad()`, the app-link nesting, #5's `run.sh` and #2's `README.md`/`main.cpp`.
  - A resolution limited to the conflict hunks would not reproduce the tree. The tool's final tree check catches that: the failure is loud, not silent.
  - The resolution patch is specific to that patch order.
- A draft recipe and resolution patch for this shape exist in private records and are not in this repository. The published composition branch (§5.5) carries the resolved tree, not the recipe or the patch. The tool's `--describe` expects the patch as `resolutions/<tree>.patch`.

### 5.5 Measurement build of the final composition

**Tree `9ab4dff9c68081868e40aafedd7e5b95b6207e22`.** A measurement snapshot of the six PR heads above plus #1, #2 and the recorded resolutions. Published 2026-12-15 as fork branch `integration/host-tested-messaging-2026-12-15`: the composition commit `d63a2c7` has this tree, and the head `7a478d9` adds the host integration harness on top [V `ls-remote`, GitHub API]. It is a measurement and integration-test branch. Built in recipe mode without `--repo`, so `"deployment_candidate": false` [V tool lines 861-877; S build]. It uses `combined-opt-82`'s flags (`DATA_PARTITION="mcdata"`, `DATA_PARTITION_STRICT=1`, prefix maps, `-fno-exceptions`), epoch and pins.

Deployed and #82 rows from the public builds README [V]; composed row [S].

| Build | `firmware.bin` | Static RAM | Free in `meshco` | Erase range |
|---|---|---|---|---|
| Deployed (`e34760b`) | 1,417,376 B | 115,724 B | 89,952 B | 0x170000–0x2cafff |
| `combined-opt-82` (frozen #82 candidate) | 1,419,360 B | 115,988 B | 87,968 B | 0x170000–0x2cafff |
| Composed `9ab4dff9` (measurement only) | 1,424,736 B (+5,376 vs #82) | 116,172 B (+184) | 82,592 B | **0x170000–0x2cbfff** (81,920 B unerased) |

New strings and symbols from each PR were found in the image [S]. **This is not a deployment candidate.** It was built from merges made for measurement (now public only as that test branch), it was not reviewed as a candidate, and its exact digests are specific to one PlatformIO core path.

## 6. What a real candidate would need

1. **Owner decisions first (§8).** Some of them (a "replace it" exit, a third file name, reboot-path reporting) would change code and invalidate the composition evidence.
2. **Published inputs.** The final fork heads must be public (they are, as of 2026-12-15), and the composition re-run on them if any moves.
3. **A tracked recipe and resolution.** A stack-tips recipe in `research/meshcore-builds/recipes/` with `resolutions/<tree>.patch`, reviewed, and `--integrate` reproducing the tree from public commits.
   - Consider a `static_assert` tying #7's `OUT_LAST` (`944ae44` `src/msg_record.cpp:5`) to #5's `OUT_APP`, so a new direction value can't silently load as failed.
4. **A fresh build with `--repo`** (`deployment_candidate: true` only when inputs and integration verify). Then: reproducibility from two build paths, the CI build and masked digest, the slot plan with the larger erase range, sizes, and a provenance record.
5. **Independent review.** Firmware and persistence lenses, on one snapshot, as the project's review rules require for firmware and persistence changes.
6. **Hardware, in order, each with its own approval.** #82 validated alone on its frozen candidate first; then the combined candidate on a separate test device in a disposable test configuration, never the daily-use device.
   - Use the steps, failure indicators and recovery in PRs #8–#11 ("Not done here").
   - Power-cut tests only in a disposable test configuration: MeshCore saves `/contacts3` in place, so a cut there risks the real contacts.
   - Separate approvals for deployment, the test session, RF transmission and accepted history eviction.
7. **Rollback caveat [S; HW to confirm].** Before installing any build without #9 (for example the deployed one), check the 10 s health line after at least one completed save: it must end `unsaved 0` with none of ` only-in-tmp`, ` partial`, ` gone`, ` held`, and no `!` may show. Otherwise the older build reads the kept state the old way: it can replace the history and remove a temp file that is `/msgs`'s other name.

## 7. Rejected alternatives (kept for the record)

| Alternative | Why rejected | Source |
|---|---|---|
| Save in a `board.reboot()` override (#8) | It covers every reboot, but the factory-reset exclusion would then fail unsafe: a missed exclusion writes the history back. The chosen hooks fail safe (a missed save = today's behaviour) | [S] |
| Treat ENOENT as confirmed loss: remove the dangling name, start empty, resume saving | Refuted by the GC-relocation cut: intact data read as missing. The head that did this lost log records at 14 of 16,004 and 90 of 12,060 cut points, and `/prefs` at 12 and 3 | [S] |
| Remove a lost name at boot and keep its records in RAM only | The host model found a third-fault window (a reset before the session's first save loses them) | [S] |
| On a gone `<path>` beside a whole temp file, remove `<path>` before reading the temp file | A seeded counterexample lost records when the temp read then failed; now read first, remove second | [S] |
| Hold every `READ_GONE` like a read error, never taking a whole temp file | Same safety, more holds (84 host checks fail) | [S] |
| Run `esp_spiffs_check()` on a gone read | It removed both names of a two-names state | [S] |
| Count a 0-byte temp file as a whole `/msgs` save | A cut temp file lists 0 B; with a third cut, kept records were lost (294 of 658 points) | [S] |
| Leave a two-names state until the next save | GC from other writes later split it; boots failed after 99 (64 blocks) or 179 (112 blocks) sessions. Now `resave` at once | [S] |
| Rank every ambiguous ACK entry last (#10) | Beaten on all three adversarial measures by "one kept entry per ambiguous value, freed last" | [S] |
| Heard entries, ambiguous ones included, make room before waiting ones (#10) | Ambiguity revived after about 13 newer attempts | [S] |
| Change `main`'s two ACK/echo loops in #7 | Loaded records are unreachable there (append-only log, newest-record rule); the change would conflict with #5, which replaces both loops | [S] |
| Back-fill past 96 records in the #7 × #9 resolution | Needs a second read, against #9's single read | [S] |
| List all eight PRs in one recipe | The tool refuses stacked patches; its pre-resolution would have dropped #10 | [V tool, S sim] |
| Stack #11 on #8 | #11 needs #9's completed-save state, not #8's hook | [S] |

## 8. Open owner questions (not decided here)

1. **Held files.** A confirmed "replace it" exit (new UI behaviour), a third file name (a format change), or fail-closed at every boot as now.
2. **Repeated SPIFFS interruption.** Accept the two-cut stuck hold as the residue (27,724 of 1,663,488 model sequences, 0 violations) together with the pre-existing permanent index-error hold, or choose an exit from question 1.
3. **Factory-reset failure path.** Leave as is (pre-existing), add an engine hook (`DataStore::formatFileSystem()` is not virtual: an engine patch, or intercepting the reset command before the engine), or a store rule (new behaviour).
4. **Power off after a failed save.** Whether it should cancel a G0 power off once. Also whether the engine's pending contact writes should be flushed at power off.
5. **ACK limitations.** Accept misattribution under table pressure and foreign collisions (which can stop a typed DM's retries or show a wrong `[ok]`/`[x]`) as a stated limitation, or not. Acknowledge the app-resend exception.
6. **Failure reporting.** The reboot path reports on serial only. #7 drops non-DM, non-channel records with a serial note only, and the next save erases them: keep or drop such records, and whether to show it.
7. **The more-than-96-records difference** (§5.3): accept and document.
8. **Rollback procedure.** Whether the lab's rollback procedure adopts the `unsaved 0` check (§6, item 7) before any build without #9 is installed.

## Provenance

- **Date:** 2026-12-15 (US Central); publication status updated 2026-12-16.
- **Public revisions read [V]:** fork `main`/v0.5.0 `a06ed3a`; PR heads #5 `948bf01`, #7 `944ae44`, #8 `a43f94e`, #9 `651d296`, #10 `2987761`, #11 `4141342` (heads, bases and draft state by `gh pr view`; ancestry by `git log`; code by `git show`); lab `origin/main` `2dfe4bd` (`research/meshcore-builds/README.md`, `mc-test-build.sh`, `docs/research/flash-endurance.md`).
- **Published after this record was written [V `ls-remote`, GitHub API, 2026-12-15]:** fork branch `integration/host-tested-messaging-2026-12-15` at `7a478d9aa5a3`; its composition commit `d63a2c7ca378` has tree `9ab4dff9`.
- **Upstream sources behind the [S] items** (read in prior sessions, not re-read here): MeshCore `81dbae5` (companion v1.18.0; its `library.json` says 1.10.0); SPIFFS `0dbb3f7`; ESP-IDF v4.4.7 `esp_spiffs.c`; framework-arduinoespressif32 `3.20017.241212`.
- **Session evidence [S]:** private session records, 2026-12-13 to 2026-12-15. These cover implementation records, two independent reviews (logic; persistence and embedded), a coordinator's reproductions, and the semantic-composition record with its re-runs. Commit hashes cited there are public unless described as local here.
- **Tooling of the recorded runs:** Apple clang 21.0.0, `-Wall -Wextra -Werror -O1 -fsanitize=address,undefined -fno-sanitize-recover=all`; PlatformIO Core 6.2.0.post1 for the measurement builds; every run bounded.

## Limitations

- Host only. The composed harness transcribes Arduino glue and the engine; the SPIFFS probe emulates NOR flash with an unvalidated model and synthetic GC layouts. The model sweeps allow at most one fault per save or boot (two sessions exhaustive, longer runs seeded).
- The ACK numbers come from an adversarial generator; rates are not field rates.
- The composed tree and its integration harness are published as a test branch (§5.5), not as a candidate; the draft recipe and the resolution patch stay in private records.
- No independent review of the composition record itself.
- Nothing here is hardware-validated, and nothing here claims durability against every power cut, complete ACK attribution, or upstream readiness.
