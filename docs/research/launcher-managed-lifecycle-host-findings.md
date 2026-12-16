# Launcher managed fixed-slot lifecycle: host findings after the safety and manifest follow-ups

The state of the managed fixed-slot lifecycle in the lab's Launcher fork (`skwid138/Launcher`, a fork of
`bmorcelli/Launcher`) after two follow-ups on 2026-12-14/15: a lifecycle correctness follow-up (draft
[Launcher#16](https://github.com/skwid138/Launcher/pull/16)) and a strict manifest parser (draft
[Launcher#17](https://github.com/skwid138/Launcher/pull/17), with lab draft #96). It records ownership semantics,
interruption behaviour, what was host-tested, measured sizes, residual risks, rejected alternatives and what remains
before any device test.

- **Status:** research record. All four fork PRs (#14–#17) are unmerged drafts. **No owner decision is taken here.**
- **Three states, kept apart:** the changes are *implemented* on public draft branches; they are *automatically
  validated* on the host only (unit and fault-injection tests under ASan/UBSan, targeted mutants, differential fuzzing);
  **nothing is hardware-validated**. No candidate firmware for the managed layout exists. A passing host test is
  evidence about the code against its fakes, not about the device, the card or the flash.
- **Builds on, does not repeat:** [Stage 0](lifecycle-stage0.md) (stock flows, the safeguard contract, architectures),
  ADR-0004 "Managed fixed slots as the first lifecycle increment"
  ([`../adr/0004-managed-fixed-slots-first-lifecycle-increment.md`](../adr/0004-managed-fixed-slots-first-lifecycle-increment.md);
  merged with lab PR #92 as `785e68f` on 2026-12-16),
  [ADR-0003](../adr/0003-launcher-resident-meshcore-co-install.md) and the
  [guest-environment findings](guest-environments.md). Issues [#9](https://github.com/skwid138/cardputer-lab/issues/9),
  [#77](https://github.com/skwid138/cardputer-lab/issues/77).
- **Labels:** [V] verified here against public source at the cited commit (`git show`, `git log` and `gh` reads;
  the #16 + #17 merge tree with `git merge-tree`, reproducible from the two public heads); [S] from the lab's
  private session records of 2026-12-13/15, not re-run here; [I] inference; [HW] needs the device; [?] unresolved.
- **Finding IDs** (C1-…, C2-…, M-…, D-M…) are the labels used in private review records; they are kept so later public
  notes can refer to the same items. Their full records are private.

## 1. Summary

1. **Free no longer gives away owned data** [V `cf4201f`]. Freeing the slot keeps the data's recorded owner, so the
   next switch must capture it under the durability barrier first. Free is refused (`OwnerUnknown`, nothing changed)
   when nothing is pending and the slot no longer holds the data's owner.
2. **A switch never redoes its data step once the target may have run** [V `cf4201f`]. If the image's magic byte is or
   was 0xE9 and the data no longer reads exactly as chosen, Resume stops with `TargetMayHaveRun` and leaves the data
   alone. A failed read or hash is not evidence of change: it returns `FlashError` and changes nothing.
3. **Prune is disabled** [V `cf4201f`] (an owner-accepted interim limitation, 2026-12-14 [S]). Sidecar schema 1 has no
   record or device identity, so a copy's owner can't be shown; `Engine::prune` returns `PruneUnavailable` without
   reading the card or asking.
4. **The manifest loader is now as strict as the host checker** [V `0d6440e`; results S]. A raw-text scan runs before
   ArduinoJson. A 128-case corpus is shared byte-for-byte with cardlab. Two million differential cases at the final
   heads showed no verdict or field disagreement.
5. **The r3c managed build (the lab's third provenance build round, 2026-12-13) is not a hardware candidate**
   [V source; S artefact]. Its merged image carries the stock four-entry table, and a full-flash write erases `nvs`
   and `otadata`. Only an app-only `firmware.bin` at 0x10000 would apply to a managed unit, and it predates items 1–4.
6. **Admission stays partly unresolved.** "Only listed runtime writes are admitted" is review policy, not a check. The
   runtime's whole-`nvs` erase on `NO_FREE_PAGES`/`NEW_VERSION_FOUND` is an open shared-state risk, not an accepted
   exception.
7. **Headroom is about 17 KB** in `app0` [S measured for #17 alone: 17,744 B; I for the combination].

## 2. Revisions described

| PR (fork) | Head | Base | Content | State |
|---|---|---|---|---|
| #12, #13 | `791c63e`, `41e8fae` | stacked | core engine, generations, barrier; stock-flow fence | ancestors of #14 [V] |
| #14 | `957f73a` | #13 | device port, menu, `m5stack-cardputer-managed` env | draft |
| #15 | `3bb5573` | #14 | host runner self-deadline (`LC_DEADLINE_S`, default 600 s, exit 124) and first-failure status | draft [V `run.sh`] |
| #16 | `cf4201f` | #14 | lifecycle safety fixes (§4, §5); eight commits, code final at `3324a82` | draft |
| #17 | `0d6440e` | #15 | strict manifest scan, shared corpus (§6) | draft; contains `3bb5573` [V ancestry] |
| (none) | `df5ca93` (tree `337c34ff4c6a…`) | #16 + #17 | #16 merged with #17 | published 2026-12-15 as branch `integration/host-tested-lifecycle-2026-12-15`; host-tested composition, **not a hardware candidate** [V `ls-remote`] |

`git merge-tree --write-tree cf4201f 0d6440e` gives tree `337c34ff4c6af124b51520136d6cd793b24d45a5` with no
conflict [V]. #16 does not contain #15 [V]; #17 does. Lab side: draft #96 head `8f6defb` (cardlab corpus copy,
admission wording), held by the owner and unmerged.

## 3. Ownership: what the record owns

The record lives in `lcrec` (custom type 0x40 at 0x7F0000; ADR-0004 decision 2). It names three things [V
`cf4201f` `lc_record.h`, `lc_engine.h`]:

| Item | States | Meaning |
|---|---|---|
| Slot | `Empty`, `Installed`, `InFlux` | which app's image the managed app slot holds, by app id and image digest |
| Data | `Empty`, `Owned`, `InFlux` | whose state the managed data slot holds; `InFlux` = a switch's own work, owned by nobody yet |
| Operation | phase `Leaving` → `Captured` → `Writing` → `Enabling`; choice `Restore`, `Fresh`, `Keep` | the switch in progress |

The record also holds per-app "latest" marks (generation number and digest) and a never-reused generation counter.
Generations on the card are `<gen>.bin` plus a sidecar whose keys are `schema`, `app_id`, `format`, `label`, `subtype`,
`size`, `gen`, `sha256` and `session` [V `lc_store.cpp`]. `session` is a per-boot random id, not a record identity
[V `lc_device.cpp`]. The layout policy is the nine-entry table, which must match entry for entry, or the device is
`Mismatch` (refuse) or, with no record entry, `Unmanaged` (stock behaviour) [V `lc_layout.cpp`]:

| `nvs` | `otadata` | `app0` | `coredump` | `meshco` | `mcdata` | `bitpir` | `spiffs` | `lcrec` |
|---|---|---|---|---|---|---|---|---|
| 0x9000 / 0x5000 | 0xE000 / 0x2000 | 0x10000 / 0x150000 | 0x160000 / 0x10000 | 0x170000 / 0x170000 | 0x2E0000 / 0x70000 | 0x350000 / 0x3E0000 (managed app) | 0x730000 / 0x70000 (managed data) | 0x7F0000 / 0x10000 |

## 4. Operation semantics at `cf4201f`

| Operation | Behaviour [V `lc_engine.cpp`, `lc_choices.cpp`, `lc_menu.cpp`] |
|---|---|
| Switch, `Keep` | Never writes the data; the target must be the same app and state format. Unchanged by #16 |
| Switch, `Fresh` / `Restore` | Captures the outgoing owner's data, passes the barrier, writes the image held (magic 0xFF), erases or restores the data, enables last |
| Save | Only while the slot holds the data's owner (the menu now hides it otherwise; the engine already refused) |
| Free (`discard`) | Disables the slot's image and frees the slot. **Owned data keeps its owner.** Data in flux is freed: a `Fresh`/`Restore` target still being written, or one held in `Enabling` whose magic was never complete. On a blank record the data is freed. Refused (`OwnerUnknown`) with nothing pending if the slot holds another app than the data's owner |
| Recover (another copy / fresh start) | `Writing` only. **Refused for a `Keep` switch** (`DataNotSaved`): its data was never captured. The recovery screen no longer offers those choices for `Keep` |
| Abort | Only before anything was overwritten (`Leaving`, `Captured`). Unchanged |
| Prune | `PruneUnavailable`, plans empty, nothing read or asked (`BadRequest` without a confirmation callback). The old mechanics remain as private `pruneUnchecked()`, reachable only from host tests |

New `Status` values `TargetMayHaveRun`, `DataNotSaved` and `PruneUnavailable` renumber later values. `Status` is not
stored in the record and not used outside `src/lifecycle` [V grep at `cf4201f`]. A freed slot with owned data
launches nothing until a switch; the menu offers Switch, and Keep when switching to the owner [S].

## 5. Interruption and power-loss behaviour

**Barrier** (from #12–#14, unchanged): a capture is reused only after a later boot whose reset reason is
`ESP_RST_POWERON`, i.e. a full power cycle with USB unplugged. The prompt reads "Power off, unplug USB, wait 10
seconds, power on" [V `lc_engine.cpp`; `lc_device.cpp`]. A reboot or deep-sleep wake is never the barrier. The check is
necessary, not sufficient (ADR-0004).

**The may-have-run rule** [V `lc_engine.cpp` `enabling()`]. NOR programming only clears bits. So the magic was "never
complete" only while the head byte reads 0xFF or a torn program over it (every bit of 0xE9 still set, but not 0xE9).
Any other value means a software reset may have started the target:

| Head byte | Data reads as chosen | Resume does |
|---|---|---|
| any | read or hash failed | `FlashError`, nothing changed |
| was or is 0xE9 (`Fresh`/`Restore`) | — and the image verifies and is bootable | finishes |
| was or is 0xE9 (`Fresh`/`Restore`) | no | stops `TargetMayHaveRun`, data kept; another image carrying the magic is disabled; the verified target is left for a later Resume |
| was or is 0xE9 (`Fresh`/`Restore`) | yes | may rewrite the image; the data step writes nothing |
| never complete | no | back to `Writing`; **the record is written before any disable** (`36d4d7e`), so a cut can't leave a cleared head that reads as "may have run" |
| `Keep`, any | — | as before #16 (a `Keep` step never writes data) |

A failed enable falls back to `Writing` and marks `Fresh`/`Restore` data `InFlux`. A later Free then frees it, and
torn data is never kept as the target's [V].

**Defects fixed in #16**, each reproduced red on the `957f73a` engine before the fix [S]:

| ID | Defect at `957f73a` | Fix |
|---|---|---|
| C1-S1 | Free cleared the data owner, so the next switch overwrote a stuck `Keep` switch's only copy without capture; recovery offered lossy choices for `Keep` | `cddeb5a`: Free keeps the owner; `recover` refuses `Keep` |
| C1-S3 | Save → Free → Switch skipped both the capture and the barrier (same root cause) | `cddeb5a`; a same-boot save is reused only after a power-on boot |
| C1-S2 | In `Enabling`, a failed hash, a decayed cell, a failed bootloader check or a cut disable after the target ran sent the switch back to `Writing`, which erased (`Fresh`) or rolled back (`Restore`) the target's own data. A failed read counted as "data changed" | `db2eda4`, follow-up `36d4d7e` |
| C2-S1 | Prune removed files in 6 of 10 crafted card cases, including another record's latest copy, and read or asked in all 10 | `38f2596`: refused |
| review A | After the first fix, Free on a slot holding another app kept the recorded owner, so foreign data could be filed as the owner's newest copy | `dcbecd8`: refused |
| review B | A cut between the disable and the record write, while rewriting a never-enabled target, left a permanent false `TargetMayHaveRun` | `36d4d7e`: record first |
| review D | Free of a switch held in `Enabling` (magic never set) kept blank or chosen data as the target's | `dcbecd8`: such data is freed; a held `Keep` keeps it |

## 6. Strict manifest parser (#17) and the shared corpus

At `957f73a` the loader used ArduinoJson leniently. It accepted trailing content, single quotes, `+1`, `01`, raw
controls, invalid UTF-8, `\u0000`, misread surrogates, and repeated keys where the last one wins. A NUL-suffixed key
such as `"nvs_state\u0000": true` beside `"nvs_state": false` could be admitted [S]. None of these could come from a
cardlab-generated manifest [S].

At `0d6440e` [V `lc_store.h`, `lc_store.cpp`]:
- `parseManifest` refuses input over `kManifestMax` = 1023 bytes. It then runs `strictObjectKeys`, a scan of the raw
  text: one RFC 8259 object, valid UTF-8, no raw or escaped NUL, no unpaired surrogate escape, at most 32 levels, JSON
  whitespace only. The scan reads nothing past the given length and allocates nothing.
- Exactly 19 keys must be present across all objects; the scan counts them before `deserializeJson`. That is how
  repeated keys are refused: ArduinoJson merges them, so no post-parse check can see them.
- The scan is declared in `lc_store.h` so host tests can pin its rules directly. Without that, ArduinoJson's own
  refusals hide a weakened rule.
- No schema, record or format change. The loader's 1024-byte buffer is unchanged.

The corpus has 128 cases: 103 refuse, 16 admit, 9 load (loads, but the claims exclude it or the shape differs) [V
`cases.tsv`]. It is pinned by the digest of its `SHA256SUMS`, `c8703e1f1646e408…`, in both repositories [V]. No test
compares the two copies' pins; the corpus README says to compare them by hand [V].

## 7. Admission: what is settled and what is open

The four manifest claims (`fs_only`, `nvs_state`, `raw_flash`, `self_update`) describe *application persistence*: the
state the guest's own code and its linked libraries keep [V `lc_store.h` comment]. The platform runtime's own writes
are outside the claims. For Arduino-ESP32 4.0.0 on ESP-IDF v6.1.1 (`051e4c4e`), draft lab PR #96's cardlab README
lists four, with source citations [V `8f6defb` `tools/cardlab/README.md`]: NVS initialisation at every boot; a
**whole-`nvs` erase** when initialisation finds no free page or a newer format; the rollback mark-valid in `otadata`,
not reached for a guest Launcher launches; and a core dump on a panic.

- **Policy, not a check** [V `lc_store.h`; S cardlab]: "admitted only as listed, for a pinned runtime, nothing unknown"
  is enforced by reviewing each declaration. cardlab checks only that a declaration states a non-empty basis. A lab
  test pins that it does not judge the basis. The device reads only the four claims.
- **Mount labels (C2-F3)** [S]: `SPIFFS.begin()` with no label takes the first SPIFFS partition, which on the managed
  table is the resident's `mcdata`. `LittleFS.begin()` defaults to `spiffs`. `fs_only: true` therefore requires every
  mount to resolve to the declared partition by its label: naming it, or using a default that equals it. This is
  written into the claim's definition (draft wording); nothing in Launcher checks it.
- **Open owner decisions:**
  - D-M1: whether the whole-`nvs` erase is acceptable for admitted guests. It erases every namespace, including
    Launcher's registry and bond ownership and the resident's NVS-held state. Recorded here as an **unresolved
    shared-state risk**.
  - D-M2: how to refuse an unlisted runtime mechanically. The options are review only (today), an image `idf_ver`
    comparison (necessary, not sufficient) or a declaration `runtime` key (a format change).
  - D-M3: when to re-issue the fixture declarations.
- ADR-0004 as merged (#92, `785e68f`) says "Runtime admission is unresolved": admission is review policy, and the
  mechanical checks don't show that a claim is true. D-M1 to D-M3 above stay open under #96.

## 8. What was host-tested

All results below are [S] (private session records, 2026-12-14/15), not re-run for this note. The fork's own CI does not
run `test/host` [S].

| Revision | Lifecycle + legacy host tests | Further checks |
|---|---|---|
| `957f73a` (#14) | 143/143 + 5/5 | baseline |
| `3bb5573` (#15) | 143/143 + 5/5 at the earlier head `87ebca7` | runner self-tests 38/38 under bash 5.3 and 3.2 (12/38 fail on the previous head `87ebca7`) |
| `3324a82`/`cf4201f` (#16) | 166/166 + 5/5, each commit green on its own | red: 16 of 163 fail on the `957f73a` engine plus a declaration-only shim, 4 pass by design; mutants 19/20 killed (M07 equivalent: for `Keep`, "as chosen" is set by `writing()` and unchanged in `Enabling`), then 7/7 on the review fixes |
| `0d6440e` (#17) | 148/148 + 5/5 | mutants 44: 33 killed by tests, 6 by ASan/UBSan, 5 equivalent, 0 survivors. Independent reviewer: 31/35 killed, 4 equivalent. Differential fuzzing against cardlab's `pkg check`: 720,000 cases (implementer) and 2,001,280 (reviewer) at final heads, 0 disagreements; the same harness finds 3,730 disagreements in 50,000 cases against the base parser |
| `df5ca93` (#16 + #17; tree `337c34ff`) | 171/171 + 5/5 | composition only; no build |
| lab `8f6defb` (#96) | cardlab 1301 passed, 5 skipped; CI 11/11 | corpus tests 258 |

The `safety` test group covers [V `test/host/lifecycle/README.md`]: Free during stuck `Keep`, `Fresh` and `Restore`
switches, at every cut and with a failed record write; Free on a slot holding another app; save → Free → switch across
the barrier, a reboot without a power cycle, card revert and an unreadable copy; a failed hash at every Resume point;
every cut in `Enabling` followed by a target run; and prune refusal on ten card shapes.

**Limits of the fakes** [V README]: names match exactly, whereas FatFs ignores case; no subdirectories; "a power cycle
makes card writes durable" is the barrier's own assumption, not a property of real cards. A known test gap: a prefix
mutant of the store's name match survives (it only adds false "present" answers, which refuse).

## 9. Measured sizes and headroom

`app0` is 0x150000 = 1,376,256 B.

| Build | `firmware.bin` | `app0` headroom | Static RAM | Basis |
|---|---|---|---|---|
| stock env, integration `44431d7` (r3c) | 1,323,296 B | 52,960 B | 83,024 B | provenance build [S] |
| managed env, #14 `957f73a` (r3c) | 1,357,552 B | 18,704 B | 83,376 B | provenance build [S]; superseded for hardware readiness |
| managed env, #17 at `21f73dc` (final firmware code) | 1,358,512 B (+960) | 17,744 B | 83,376 B | measurement build, not a candidate [S] |
| #16 | not linked | — | — | objects only: `lc_engine.o` text 12,818 → 13,611 B (+793), `lc_choices.o` +4 B (Xtensa GCC 15.2.0, `-Os`, no LTO) [S]; `lc_menu.cpp` was not compiled |
| #16 + #17 | not built | about 17 KB [I] | — | prune mechanics are unreferenced on the device and should be dropped by `--gc-sections` [I] |

## 10. Residual risks and limitations

| Residual | Effect | State |
|---|---|---|
| False-positive `TargetMayHaveRun` | A target that never ran, whose data changed by other means after a cut in its own disable, stops instead of being rewritten. A later Free keeps those bytes as the target's, and the next switch captures them as its newest copy (older copies remain) | liveness and labelling, not loss [I]; a residual recorded by the review, not an owner decision (§12) |
| C1-N1 | the latest mark is set before the barrier | not addressed [S] |
| C1-N2 | a transient classify failure disables a good image in abort or writing | liveness; not addressed [S] |
| C1-N5 | a stock NVS restore brings back another app's bonds | not addressed [S] |
| C2-F3 unlabelled SPIFFS mount | a guest's `SPIFFS.begin()` would mount the resident's `mcdata` | claim definition only; not checked; not in Launcher code [S] |
| Full card, prune off | a switch away is refused when no copy fits, and Free keeps the data. The only exit is removing old copies on a computer; the device does not say so | by design; a device hint is an owner choice [S] |
| Free refused, slot not the owner's | no device-side exit; bytes kept for recovery on a computer (`957f73a` freed them instead) | owner decision if a lossy exit is wanted [S] |
| Base-era pending records | a pending switch written by `957f73a` code may already have stepped back to `Writing` after its target ran; the new code can't tell | matters only if one survives a firmware update; the proof of concept was never deployed [I] |
| Outside writes during a pending switch | another app's bootable image written into the slot during `Enabling` (the #77 class) is disabled, but its data is attributed to the target | can't be told apart afterwards [I] |
| Whole-`nvs` runtime erase | every Arduino guest, Launcher included, can erase the whole shared `nvs` | for the firmware catalog, the owner rule of 2026-12-03 is that this platform recovery path doesn't count against a guest ([catalog](../ecosystem/firmware-compatibility.md)); for managed-slot admission it is unresolved (D-M1) |
| Runtime admission | an unlisted runtime passes the mechanical checks | review policy only (D-M2) |
| M-N4 | a manifest over 1023 bytes reports `PackageMissing` (right verdict, misleading status) | pre-existing; deferred, needs a `Status` choice |
| M-N7 | cardlab: an oversized declaration ends in `RecursionError`, failing closed | pre-existing; deferred |
| Not isolation; plaintext copies | any running firmware can write any flash; card copies are plaintext | by design (ADR-0004) |

## 11. Alternatives considered and rejected or deferred

| Question | Rejected or deferred | Chosen | Why |
|---|---|---|---|
| Stuck `Keep`, Save → Free → Switch | refusing Free outright | Free keeps the owner of owned data | fits the existing record; keeps a way out of a stuck switch; fixes C1-S1 and C1-S3 together [S]. Owner to confirm |
| After the target may have run | automatic conversion to `Keep`; a new phase or record field | stop with `TargetMayHaveRun`; recovery is Free, then switch with `Keep` | the head byte and the data contents already encode the needed certainty; no format change [S] |
| Replaying a data step | never replaying | replay only when the data reads byte-identical to the chosen data | keeps torn-erase and hash-failure recovery [S] |
| Free on a slot holding another app | freeing the data (the `957f73a` behaviour) | refuse, change nothing | no record vouches for the data's owner [S] |
| Prune | inferring ownership from names or hashes; keeping it on; hiding the menu item | off, item shown with the reason | sidecar schema 1 has no identity. Re-enabling needs a record identity in records and sidecars (a format change) plus planning rules listed at `prune()` [V] |
| Repeated JSON keys | a post-parse check | count keys in a raw-text scan before parsing | ArduinoJson merges repeats [S] |
| Merged image for a managed unit | full flash of the r3c merged image | app-only image plus a separate table artefact | the merged image holds the stock table (§12) |
| Barrier | a reboot or deep sleep; session tricks kept in RTC memory | power-on reset reason passed to the engine as a boot fact | nothing shows that a reboot makes card writes durable (ADR-0004) |
| Generation counter at its top | reusing `CaptureFailed` or `SdFull` | `GenerationsExhausted` (`ebf708b`) | neither existing status says why [S] |

## 12. Before any device test

The r3c managed build is **superseded for hardware readiness** [S]. Its merged image's table equals the build's
`partitions.bin`, which comes from `support_files/custom_8Mb.csv`, because the managed env extends the stock Cardputer
env [V `957f73a` `boards/m5stack-cardputer/platformio.ini`]. That table has four entries: `nvs`, `otadata`, `app0`,
`coredump`. Written at 0x0 it erases `nvs` and `otadata`, and leaves no `lcrec`, so Launcher would run as `Unmanaged`.
Its lifecycle code also predates #16 and #17. A device test needs, in order, each step separately owner-approved:

1. Owner decisions: the semantics in §4 and §11 (rows 1, 2 and 4, and the false-positive stop in §10); for prune, whose
   interim disabling is owner-accepted, whether the menu item stays shown and whether records and sidecars get an
   identity so it can return; a full-card hint; D-M1 to D-M3.
2. Owner merges: #14, then #16 and #15 → #17. Record the merge commit and tree, and compare it with `337c34ff…`.
3. A fresh provenance build of the integrated tree from the verified, pinned toolchain. It must compile `lc_menu.cpp`,
   pass the host suites and measure headroom again.
4. An **app-only artefact** (`firmware.bin` for `app0` at 0x10000) with an app-only flashing statement. Never the merged
   image.
5. A **separately built and reviewed nine-entry table artefact**, checked against the `lc_layout.cpp` policy (§3).
   Generating, reviewing and writing it are three separate approved stages. None exists yet.
6. **A recovery plan for the test device, in place before any write**, in a disposable test configuration. Every
   write runs its preflight gate. The daily-use device is not a target.
7. Carry every §10 residual into the candidate statement.

**Hardware questions still open** [HW]:
- exclusive file creation (`FR_EXIST`) on the real card;
- the reset reason per power event (power cycle with USB unplugged, reset button, switch-off with USB connected,
  shorter off times), and whether the 10-second off time is enough;
- session ids differing across power-on boots;
- digests of `nvs`, `otadata`, `coredump` and the resident's data before and after each guest boot, with every change
  accounted for.

Proposed proof-of-concept steps, each needing approval: a stuck `Keep` → Free → switch captures under the barrier;
save → Free → switch waits for a power cycle; prune shows its refusal. Enabling after a target run can't be produced
safely without fault injection and stays host-only.

## Provenance

- **Date:** 2026-12-15 (publication status updated 2026-12-16). Written from private session records of 2026-12-13 to
  2026-12-15 (lifecycle safety follow-up, host hardening and manifest lane, independent parser review, build
  provenance, decision packet). Those records stay private and are not cited by path.
- **Public revisions described:** `skwid138/Launcher` drafts #14 `957f73af0e35`, #15 `3bb557329c77`, #16
  `cf4201fc5e6a`, #17 `0d6440e7ffba` (ancestors #12 `791c63e9b22b`, #13 `41e8fae04cd2`, integration base
  `44431d79ae80`); lab draft #96 `8f6defb9d879`, ADR PR #92 `744ac9e61557` (merged 2026-12-16 as `785e68f` after a
  wording amendment `947191c`), lab `main` `2dfe4bd69c6e`; the integration branch
  `integration/host-tested-lifecycle-2026-12-15` `df5ca9372b70` (published 2026-12-15). Commits cited in §4–§11
  (`cddeb5a`, `db2eda4`, `38f2596`, `dcbecd8`, `36d4d7e`, `3324a82`, `21f73dc`, `ebf708b`) are on those public
  branches.
- **Verified here (read-only):** the #16 diff (`957f73a..cf4201f`); the layout policy, sidecar keys, barrier and
  exclusive-create code at `cf4201f`; `lc_store.h`/`.cpp`, the corpus counts and the pin at `0d6440e`; the runner
  deadline at `3bb5573`; ancestry; the conflict-free merge tree; and the managed env's partition source at `957f73a`.
- **Not re-run:** every test, mutant, fuzz and size figure (§8, §9) is [S]. The ESP-IDF and Arduino citations behind the
  admission list were not re-read.
- **Limitations:** nothing is hardware-validated. Host fakes and models say nothing about real NOR cells, cards or
  reset behaviour. The combined tree is published as a host-tested branch, not a candidate; its test result is [S] and
  its size is an inference. No firmware for the managed layout has been built from #16 or #17.
