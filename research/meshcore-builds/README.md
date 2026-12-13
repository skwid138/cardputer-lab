# MeshCore hardware test builds (B3, #51)

The MeshCore builds for the disposable hardware session: the stock control, the combined fork (fallback) and the optimized combined fork (target). It covers how they are built from pinned recipes, their versions, sizes and digests, and whether the target reproduces from another directory.

- **Status:** implemented and automatically checked (offline builds, recipe and tree verification, image validity, version stamp, sizes, digests, reproducibility).
  - **Hardware-validated on disposable data** ([#51](https://github.com/skwid138/cardputer-lab/issues/51), 2026-12-06): the stock control passed S1, the fallback S2 and the target S3, each with a disposable identity.
  - **With the real identity:** since the real migration (Stage 8, [#5](https://github.com/skwid138/cardputer-lab/issues/5), 2026-12-10), the target `0.5.0-lab.1+8f9fc03b` is the device's resident, written by `fgate` from the exact binary that passed S3. That is evidence for this combined build only, never for either fork branch alone ([#29](https://github.com/skwid138/cardputer-lab/issues/29)).
  - **Integration candidate `0.5.0-lab.2+253aacb5`** (2026-12-11, [below](#integration-candidate-82-79-80-built-2026-12-11)): built and automatically checked only. No hardware evidence, and not approved for deployment.
  - **#82 candidate `0.5.0-lab.3+da2576c3`** (2026-12-12, [below](#82-candidate-deployed-protections--app-send-logging-built-2026-12-12)): the deployed build plus #82 only, for #82's hardware validation. Built and automatically checked only. No hardware evidence, and not approved for deployment.
- **Decisions (owner, 2026-12-03):**
  - **B3:** validate stock v0.5.0 (control) → the combined fork → the optimized combined fork, keeping each optimization attributable. No newlib-nano, LTO, NimBLE or rebuilt framework libraries at this stage.
  - **C1:** lightweight recipe-based integration builds from clean upstream mirrors, ordered independent contribution patches, pinned inputs and verified source trees.
  - **C2:** local builds; the artifacts are retained privately (git-ignored). No binary is in Git. Durable snapshots or tracked conflict resolutions only where work would otherwise be unreproducible.
  - **C3:** deterministic lab versions, `0.5.0-lab.1+<short recipe digest>`. Interoperability-sensitive protocol identifiers are preserved; provenance records the full recipe digest.
- **Not a release.** C4–C10 were approved on 2026-12-03. C4 is centralized build-only CI in cardputer-lab on Linux and macOS runners, using the shared recipes, with no workflows on upstream-facing branches. It is implemented: [Build-only CI (C4)](#build-only-ci-c4) runs this suite and builds every recipe from public pinned inputs. None of C4–C10 is a prerequisite for these builds.

## Hardware candidates: versioned recipe builds (built 2026-12-03)

Slot: Launcher's `meshco` app partition, 0x170000 = 1,507,328 B.

| Role | Recipe | Firmware version (on screen) | `firmware.bin` | Free in slot | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| **Control** | none: the stock v0.5.0 release asset, unchanged | `v0.5.0` | 1,498,400 (app part) | 8,928 | see build 1 below | none published |
| **Fallback** | [`recipes/combined.json`](recipes/combined.json) | `v0.5.0-lab.1+12750f77` | 1,504,832 | 2,496 | `2208722eea7b206829c1ff6004d2431991f4a97b88e50e7617fb9290c9666608` (path-dependent) | `17dffedea3c9a99c5d2347bb19a279bcc1d0bf738047a6715deb200335113230` (path-dependent) |
| **Target** | [`recipes/combined-opt.json`](recipes/combined-opt.json) | `v0.5.0-lab.1+8f9fc03b` | 1,417,376 | 89,952 | `e9763c66bdcf958db8ffe1a91d7275cff729db43d4ab09cd2547bcfc6376879c` | `2256ae571a4ee6fb7d5da796bfafa6e076ced755787f78a2026b41cf8cb3f97d` |

| Recipe | Full recipe digest (SHA-256 of the canonical recipe) |
|---|---|
| `combined` | `12750f771480ee1294e80fa0878a79dd5814d3e873c96a51e267d113f6b8cce3` |
| `combined-opt` | `8f9fc03b21d5feacab1bba7f7dd07b19a6a1c0e7a6960640c2b6073c21c83b94` |

- **Same inputs as the earlier builds 2 and 3 [V]:** tree `e34760b`, epoch, flags and toolchain are identical; the only addition is the `FW_VERSION` define. The fallback grew 16 B; the target kept its size (alignment). RAM is unchanged at 115,724 B.
- **Slot capacity [V]** (cardlab `slot plan`, Launcher layout):
  - Target: 89,952 B free. The write erases 0x170000–0x2cafff, leaving 86,016 B of the slot unerased.
  - Fallback: 2,496 B free. Its erase range is the whole slot (0x170000–0x2dffff), so it fits, with no spare sector.
- **Checked by the script on every recipe build [V]** ([Checks](#checks-on-a-recipe-build) below). These builds used `--repo` for the commit checks. The in-build reconstruction (R61.7) was added afterwards; for these builds, the retained `--integrate` evidence below covers it.
- **Derivation of each candidate's source (R61.7) [V].** Each retained build checked the recipe's commits (`--repo`) and verified that its source tar, `31c5de0b…` in its provenance, is tree `e34760b`. That the tree is derived from those commits and the resolution is established by retained reconstruction evidence, one run per recipe. It is kept privately with the revalidation evidence.
  - **Target `0.5.0-lab.1+8f9fc03b`:** `--integrate` with `recipes/combined-opt.json` rebuilt `e34760b` from the three pinned commits and the tracked resolution (`d9c4166d…`). It wrote a tar byte-identical to the target's recorded source tar (`31c5de0b…`).
  - **Fallback `0.5.0-lab.1+12750f77`:** the same with `recipes/combined.json` (same tree, resolution and tar).
  - **Current script:** `--describe --repo` reports `"integration_verified": true` for both recipes.
- **Revalidated with the strengthened checks (R61, 2026-12-03) [V]:** both retained artifacts pass every check below unchanged; the in-build reconstruction is covered by the evidence above. Their recipes, digests, versions and bytes are unchanged.
  - **Source:** `--integrate` rebuilt tree `e34760b` from the fork's three public commits and the tracked resolution. Its tar is byte-identical to the retained source tar (`31c5de0b…`).
  - **Target:** two of the ten target builds counted below used the R61 review-fix script on the tree merged with `main`, under the environment allowlist. `firmware.bin` and `firmware.elf` are byte-identical to the retained target, and every check passed: tooling, seeded copy and output binding.
  - **Fallback:** rebuilt at its original work path, it is byte-identical to the retained fallback.
  - **Slot:** cardlab's `slot plan` (after #60) passes for both retained `firmware.bin` files.
- **Reproducibility [V]:**
  - **Target:** built ten times, each from a different absolute work directory (six distinct path lengths, 129–186 characters), with four versions of the script. `firmware.bin` and `firmware.elf` are byte-identical in all ten.
  - **Scope:** all ten used the same PlatformIO core path, so only the tree path was varied. A rebuild with only the core path changed differs in exactly 65 bytes, and on another host's toolchain package in more ([Build-only CI (C4)](#build-only-ci-c4)).
  - **Fallback:** it is path-dependent. It was rebuilt three times at its original work path, byte-identical each time.
- **The fallback has no prefix map** (no compiler changes, by B3), so its digests are specific to its build and core paths, like the earlier build 2. Rebuilt from a work directory of the same length but another name, it differed in exactly 64 bytes [V]. They are the embedded ELF SHA-256 (32 bytes at 0xb0) and the appended image SHA-256. Its size and code were unchanged. The table gives the retained build.
- **The stock control is not rebuilt or stamped.** A `FW_VERSION` define would need no source patch, but a source build is not the release binary (build 1a below differs from it even without the define). So the control stays the unmodified release asset, the binary of record. It identifies itself as `v0.5.0`, distinct from both lab versions.
- **Validate the versioned binaries, not the earlier unversioned ones.** On the device, Settings → Firmware shows `v0.5.0-lab.1+8f9fc03b` (target) or `v0.5.0-lab.1+12750f77` (fallback), and the serial boot line prints `MeshCore Cardputer v<version>, boot ok` [HW]. Give #48's `fgate` this exact `firmware.bin`; its read-only `fcheck` then confirms the slot holds exactly that artifact.

## Integration candidate (#82, #79, #80; built 2026-12-11)

The deployed combination plus the three newer fork branches, as one lab build: [`recipes/combined-opt-2.json`](recipes/combined-opt-2.json), with the target's flags.

- **An integration candidate only.** It is implemented and automatically checked, with no hardware evidence. It is not a deployment approval: `"deployment_candidate": true` in its provenance says only that the script's checks passed with `--repo`. Writing it to a device needs its own owner approval and gates.
- **Evidence about this combination only.** It validates no branch alone; each branch's evidence is in its own pull request ([#29](https://github.com/skwid138/cardputer-lab/issues/29)). Equally, the branches' evidence does not establish how they behave together on the device [HW].
- **The deployed target's records above are unchanged.** It remains `0.5.0-lab.1+8f9fc03b`.

| Recipe | Firmware version | `firmware.bin` | Free in slot | Static RAM | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| `combined-opt-2` | `v0.5.0-lab.2+253aacb5` | 1,424,176 | 83,152 | 115,996 | `44939498be88472a543903cf4923fe140ffdad202cea6f2cda20afa3a0494cc1` | `94f006cdb052751197751fb835294a4775efa994b4efa06c005d877ea23b5488` |

- **Recipe digest:** `253aacb5ce87dea0d95147baa7f434172b1de55970f9c641eea1636d23dacd55`.
- **Source:** tree `d7a66a6599ffd196d2052d8e9fc6d9580a2508f4`. Its tar (`--integrate`, epoch 1797026084) has SHA-256 `a49fcfeab387916ecca715152a9c85aa758643a4db3a22ff7ed3490dc6ca7831`.
- **Against the deployed target [V]:** `firmware.bin` is 6,800 B larger and static RAM 272 B larger. cardlab's `slot plan` passes: the write would erase 0x170000–0x2cbfff, leaving 81,920 B of the slot unerased.
- **Masked digest** (CI's masking, see [Build-only CI (C4)](#build-only-ci-c4)): `5b06fca18374db2659665980f4b57fa716c084b571dee1d5a732a48644f3a004`.
- **History:** the first build of this recipe, the same day, was `0.5.0-lab.2+1c0afb4a` (tree `f8687b8e`). An independent review then changed the resolution (`onAppSend`'s place and three comments, below). That changed the tree, the recipe digest and the version, but not the code size. The first build is superseded.

**Inputs**, merged onto v0.5.0 (`a06ed3a`) in this order:

| # | Patch | Branch @ commit | Lab issue |
|---|---|---|---|
| 1 | fork PR #1 | `fix/no-silent-format` @ `7f27c7d` | as deployed |
| 2 | fork PR #2 | `feat/data-partition-by-label` @ `010cfcb` | as deployed |
| 3 | fork PR #4, stacked on PR #3 | `feat/offline-radio-unavailable` @ `64c8db5`, which contains `feat/fast-no-cap-startup` @ `e413c87` | [#80](https://github.com/skwid138/cardputer-lab/issues/80) |
| 4 | fork PR #5 | `feat/log-app-composed-sends` @ `5a1a380` | [#82](https://github.com/skwid138/cardputer-lab/issues/82) |
| 5 | fork PR #6 | `feat/utf8-display-transliteration` @ `aa86321` | [#79](https://github.com/skwid138/cardputer-lab/issues/79) |

- **Why PR #3 is not listed:** the script requires independent patches, so the stack enters through its head, PR #4.
- **Epoch:** the latest of the patch heads' commit times (PR #4's).

**Conflicts and their resolution.** The tracked resolution is [`resolutions/d7a66a6599ffd196d2052d8e9fc6d9580a2508f4.patch`](resolutions/d7a66a6599ffd196d2052d8e9fc6d9580a2508f4.patch), SHA-256 `c88611f1…`.

- **`README.md` and `src/main.cpp`** (PR #2 onto PR #1): the deployed tree's resolution, unchanged, at new offsets. Applying `resolutions/e34760b….patch` to the accumulated files gives the new `README.md` exactly, and the new `main.cpp` except for the composition below [V].
- **`test/host/run.sh`** (add/add): PR #1 and #2 add blob `542a168`; PR #3–#6 add `6cce034`, which adds `-fno-sanitize-recover=all`. The resolution takes `6cce034`.
- **`src/chat_client.h`** (PR #5 onto PR #4): both change the send declarations, and the resolution keeps both.
  - PR #4's `bool sendDM` and `shareContact` stay under PR #4's comment, which says that without a radio each send is refused at once, with nothing logged or queued.
  - PR #5's `onAppSend` goes just above that comment: it is a logging callback that the comment's contract does not describe. In this build it is reached only through the gate.
- **`src/main.cpp`, semantic, with no textual conflict:** PR #4 and PR #5 each define a wrapper named `app_link` around the app's link. Merged as they are, it is defined twice and does not compile.
  - The resolution nests them, gate inside and tap outside (lab decision): `static RadioGateSerial gate(interface_manager);` then `static AppSendTap<BaseSerialInterface> app_link(gate, appSent);`. A send the gate refuses never reaches the engine or the tap.
  - Three comments are adjusted to this nesting: the gate's ("inside the tap below"), the tap's (it passes every frame to and from the gate), and the loop's (the refusal is the gate's).
- **Every other file both sides changed merged cleanly:** `chat_client.cpp`, `ui.cpp`, `ui.h`, `ui_screens.cpp` and, after PR #2, `README.md`. Beyond a read of the merged diffs, the build and the host suites below are their only checks.

**Checks:**

- **Host suites [V, host]:** `test/host/run.sh` (`6cce034`) on the integrated tree passes all seven suites: `confirm`, `data_guard`, `data_partition`, `companion_gate`, `radio_presence`, `sent_msgs` and `display_text`.
  - The pinned MeshCore library was placed in the tree's `.pio/libdeps`, so `companion_gate_test`'s cross-check against the engine's command list ran.
  - PR #1 and #2's runner (`542a168`) passes too. Each branch's own suite also passes at its own head.
  - Toolchain: Apple clang 21.0.0, ASan and UBSan.
- **The composition [V, host]:** [`app-link-check.sh`](app-link-check.sh) checks it in any tree that has both wrappers. It reads only the tree.
  - **Static checks on `main.cpp`:** one `RadioGateSerial` class and instance, one `appSent()`, and one `app_link`, which is the `AppSendTap`. There is exactly one `startInterface()` call, `the_mesh.startInterface(app_link)`, and none passes `interface_manager`.
  - **Then it runs the composition on the host:** [`app-link-check.cpp`](app-link-check.cpp) compiles the class and the three declarations, copied verbatim from `main.cpp`, with the tree's own `companion_gate.cpp` and `sent_msgs.cpp`. Only the app's link, the radio state, the chat client and the engine are fakes.
  - **What it requires:** without a radio, text sends never reach the engine or the chat client, and the app gets the protocol's refusal; a local command passes. With the radio, each accepted send reaches the chat client once.
  - **Tests:** [`tests/app-link-check.bats`](tests/app-link-check.bats) runs the check on every published recipe's `--integrate` tar. Only this recipe has both wrappers, and it passes.
  - **Mutants:** seven edits applied to the integrated tree's `main.cpp` must each fail. The check runs on the edited tree itself, not a copy of the declarations. The edits:
    - the tap wraps `interface_manager`, bypassing the gate;
    - reversed nesting (gate outside, engine on the gate);
    - the engine started on `interface_manager`;
    - the tap dropped (PR #4's own wiring);
    - both wrappers named `app_link` (the plain merge);
    - the gate ignoring the radio state;
    - `appSent` not reaching the chat client.
  - **Mutants of the check itself:** a scratch copy of `app-link-check.sh` had five of its own guards broken one at a time, and each was caught by a failing test. The guards were the static gate, the behaviour verdict, the `startInterface(app_link)` match, the single-definition rule and the applicability test.
- **Reproducibility [V]:**
  - **Source:** `--integrate` run twice from the fork clone, and once from a bare repository fetched by commit id from the public repositories (as CI does), wrote the same tar. An independent manual merge gave the same tree.
  - **Build:** built from two tree paths (118 and 139 characters) with one PlatformIO core path, `firmware.bin` and `firmware.elf` are byte-identical.
  - **Core path:** a lane-local APFS clone of the lab cache, not the deployed target's core path. So the exact digests are specific to that path, as described for the target; the masked digest is not. With this clone, `combined-opt` rebuilds to 1,417,376 B with the target's recorded masked digest (`abf10341…`).
- **No fallback build.** The tree with the fallback's flags (`LAB` only; a legacy, experimental build) gives 1,513,312 B, 5,984 B more than the slot [V]. That size is path-dependent. So no `combined-2` recipe is produced.
- **Version [V]:** `v0.5.0-lab.2+253aacb5` is 21 characters.
  - PR #6 changes Settings' row layout (`rowText`, `src/display_text.cpp`): the value gets up to 30 columns and the label what is left, less one. So `Firmware` (8) stays whole.
  - `FW_VERSION` appears at `src/ui.cpp:360`, `src/ui_screens.cpp:1608` and `src/main.cpp:509` (tree `d7a66a65`).
  - **The splash cannot tell the versions apart [I].** As for the target, it is expected to show only `MeshCore Cardputer v0.5.0-lab`, the same for `lab.1` and `lab.2`; use Settings or the serial line.
  - **The serial boot line changes** with PR #4 to `MeshCore Cardputer v<version>, boot ok at <ms> ms, free heap …`. Its `… v<version>, boot ok` prefix still matches what is described above for the target.
- **Interoperability-sensitive identifiers:** unchanged. No patch touches `platformio.ini` or the MeshCore pin, and the image still reports `cardputer-v0.5.0`. The branches do change what the app sees (for example, the refusal reply without a radio); their pull requests describe it.
- **CI builds this recipe** (since 2026-12-12, [#82](https://github.com/skwid138/cardputer-lab/issues/82); [Build-only CI (C4)](#build-only-ci-c4)). The firmware job builds it with `--repo` on both runners, like the target, with the same flags and the same cache (the pins are identical). It fails if the build is not a deployment candidate or does not build `0.5.0-lab.2+253aacb5`.
  - **On macOS ARM64 the masked digest is enforced** (`5b06fca1…`), as for the target. The recipe has the target's prefix maps and toolchain, and the recorded value was built with a core path other than the target's recorded one. With that same core path, `combined-opt` reproduced the target's recorded masked digest (above). The exact digests are reported only.
  - **On Linux it is reported**, as for the target.
  - **First CI builds** (PR [#93](https://github.com/skwid138/cardputer-lab/pull/93), 2026-12-12, cache restored): both deployment candidates of `0.5.0-lab.2+253aacb5` from source tar `a49fcfea…`.
    - macOS ARM64: 1,424,176 B (= recorded), masked digest `5b06fca1…`, a **match** with a third core path;
    - Linux X64: 1,424,016 B, masked `298b1189…` (reported).
    - The target still matched `abf10341…` on macOS in the same run.
  - The suite job also covers it: its bats suite reconstructs every recipe, checks each tar against the recorded one, and runs the composition check and its mutants.
- **Provenance:** 2026-12-11, macOS 26.7.3 arm64, git 2.56.1, jq 1.8.2. The recipe has the same pins and flags as `combined-opt`. cardlab ran on Python 3.12.15, and `mc-test-build.sh` was unchanged from `main`.

## #82 candidate: deployed protections + app-send logging (built 2026-12-12)

The deployed target's inputs plus #82 and nothing else: [`recipes/combined-opt-82.json`](recipes/combined-opt-82.json), with the target's flags. It is the build for #82's hardware validation ([#82](https://github.com/skwid138/cardputer-lab/issues/82)); `combined-opt-2` above also carries #79 and #80.

- **A candidate only.** Implemented and automatically checked, with no hardware evidence. `"deployment_candidate": true` in its provenance says only that the script's checks passed with `--repo`. Writing it to a device needs its own owner approval and gates.
- **Evidence about this combination only** ([#29](https://github.com/skwid138/cardputer-lab/issues/29)). The deployed target's records above are unchanged.

| Recipe | Firmware version | `firmware.bin` | Free in slot | Static RAM | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| `combined-opt-82` | `v0.5.0-lab.3+da2576c3` | 1,419,360 | 87,968 | 115,988 | `3a51ed9dba058356108c05002ea99aa179148156fd5bea08dfed5bb5f28f9b2b` | `841e056561f248578cd8aa499328a31d6299692c287e76e7f4998d9b1b9984dc` |

- **Recipe digest:** `da2576c3e819eb4441f8782d824ffed7edca83f7a57e2438989f9e1f0c1abb44`.
- **Source:** tree `948e40f09739612dd09cd011e4e36a6108545967`. Its tar (`--integrate`, epoch 1797115737, the #82 head's commit time) has SHA-256 `398a2ff9f69f1502c62e61106e385b218ab283915868448dc61efaaf03458f8c`.
- **Against the deployed target [V]:** `firmware.bin` is 1,984 B larger and static RAM 264 B larger. cardlab's `slot plan` passes, and the erase range is the target's: 0x170000–0x2cafff, leaving 86,016 B of the slot unerased.
- **Masked digest** (CI's masking): `f8a0b9bb513a025e869e4e4648f392fd30983bf1ff7796cf4627e186564ec65e`.

**Inputs**, merged onto v0.5.0 (`a06ed3a`) in this order:

| # | Patch | Branch @ commit | Lab issue |
|---|---|---|---|
| 1 | fork PR #1 | `fix/no-silent-format` @ `7f27c7d` | as deployed |
| 2 | fork PR #2 | `feat/data-partition-by-label` @ `010cfcb` | as deployed |
| 3 | fork PR #5 | `feat/log-app-composed-sends` @ `948bf01` | [#82](https://github.com/skwid138/cardputer-lab/issues/82) |

- **#82's whole branch, including its `fix:` commits that also change messages typed on the keyboard.** The logging depends on them:
  - `3a8e9a7` creates `sent_msgs.cpp`, which the feature extends.
  - `256d8cc` (an ACK two contacts may send marks neither) and `baf76a1` (repeats only from our own packets, one at a time) fix the shared ACK and repeat code that app sends use too.
  - `8d7cc39` fixes a lost notification that the app logging itself causes, a received message logged in the same loop as an app send.
- **What differs from the deployed tree [V]:** exactly #82's 13 files. For every file but one, `git diff` from the deployed tree (`e34760b`) has the same changed lines as #82's own diff from v0.5.0. The exception is `test/host/run.sh`, which becomes #82's version.
  - Unchanged from the deployed tree: `platformio.ini`, `src/store.cpp`, `src/data_partition.*`, `src/data_guard.*` and `src/confirm.*`, with their host tests.
  - The flags are the target's: `-D DATA_PARTITION='"mcdata"' -D DATA_PARTITION_STRICT=1`, the prefix maps and `-fno-exceptions`. So strict `mcdata` selection and the fail-closed storage behaviour are the deployed build's, with the same source and flags.

**Conflicts and their resolution:** [`resolutions/948e40f09739612dd09cd011e4e36a6108545967.patch`](resolutions/948e40f09739612dd09cd011e4e36a6108545967.patch), SHA-256 `58b56b7c…`.

- **`README.md` and `src/main.cpp`** (PR #2 onto PR #1): the deployed tree's resolution. Its added and removed lines are those of `resolutions/e34760b….patch`, at new offsets [V]. PR #5 then merges into both cleanly.
- **`test/host/run.sh`** (add/add): PR #1 and #2 add blob `542a168`; PR #5 adds `6cce034`, which adds `-fno-sanitize-recover=all`. The resolution takes `6cce034`, as `combined-opt-2` does.
- **The tap's wiring** is #82's own: `static AppSendTap<BaseSerialInterface> app_link(interface_manager, appSent);` and `the_mesh.startInterface(app_link)`. There is no #80 gate, so `app-link-check.sh` reports this tree as not applicable.

**Checks:**

- **Host suites [V, host]:** `test/host/run.sh` (`6cce034`) on the integrated tree passes all four: `confirm`, `data_guard`, `data_partition` and `sent_msgs` (30 tests). Apple clang 21.0.0, ASan and UBSan, `-fno-sanitize-recover=all`.
- **Reproducibility [V]:**
  - **Source:** `--integrate` run twice from the fork clone, and once from a bare repository fetched by commit id from the public repositories, wrote the same tar.
  - **Build:** built from two tree paths (127 and 158 characters) with one PlatformIO core path. `firmware.bin` and `firmware.elf` are byte-identical.
  - **Core path:** a lane-local APFS clone of the lab cache. The exact digests are specific to it; the masked digest is not (see `combined-opt-2`).
- **Version [V]:** `v0.5.0-lab.3+da2576c3` is 21 characters, as long as the deployed `v0.5.0-lab.1+8f9fc03b`, so Settings → Firmware shows it whole. `FW_VERSION` appears at `src/ui.cpp:366`, `src/ui_screens.cpp:1606` and `src/main.cpp:490`. As for the target, the splash is expected to show only `MeshCore Cardputer v0.5.0-lab` [I]; use Settings or the serial boot line.
- **Interoperability-sensitive identifiers:** unchanged. No patch touches `platformio.ini` or the MeshCore pin, and the image still reports `cardputer-v0.5.0`.
- **CI:** the firmware job builds it like the other recipes. Its masked digest is enforced on macOS ARM64; the exact digests are reported only. First CI builds (PR [#95](https://github.com/skwid138/cardputer-lab/pull/95), 2026-12-12, cache restored), both deployment candidates of `0.5.0-lab.3+da2576c3`:
  - macOS ARM64: 1,419,360 B (= recorded), masked `f8a0b9bb…`, a **match** with another core path;
  - Linux X64: 1,419,200 B, masked `92c3fe03…` (reported).

**What it counts and logs** (MeshCore `81dbae5`, #82 @ `948bf01`; the hardware plan's expectations follow from this):

- **One app attempt** is one accepted `CMD_SEND_TXT_MSG` or `CMD_SEND_CHANNEL_TXT_MSG`. The engine queues one packet for it and the radio sends it at most once: a full send queue (`StaticPoolPacketManager.cpp:89-95`) or a failed start (`Dispatcher.cpp:329-337`) drops it [V]. Nothing on the device retries an app message; its retries are the app's.
- **One message** is a conversation, sender timestamp and text. App retries that reuse the timestamp update one record (attempt and expected ACK). A retry with a new timestamp is logged as a new message. Each retry is a separate transmission either way.
- **ACKs [V]:** the expected ACK is the first 4 bytes of SHA-256 over the timestamp, `attempt & 3` and the text, with the sender's public key (`BaseChatMesh.cpp:451-462`). So one message has up to four values, and any of them marks it `[ok]`. Which attempt was ACKed is not recorded.
- **Attribution is by value and can be wrong [V source, I rates].** An ACK is 4 bytes heard on air, with no sender. Every ACK the radio hears is checked against the device's 16 entries (`Mesh.cpp:78-87, 117-127`).
  - Another node's ACK with a value we expect marks our message: about 16 × 2⁻³² per foreign ACK heard, as for MeshCore's own ACK table.
  - The same text to two contacts in one second marks neither only while both entries are kept. Once one is overwritten (16 newer attempts), the other takes the ACK. The host test `testAmbiguityNeedsBothEntries` pins this.
  - Two different texts in one conversation and second with the same 32-bit FNV-1a text hash: an ACK of either marks both, and a typed one is no longer retried. About 2⁻³² per such pair. Not mitigated in #82: the first route is far likelier and no local change removes it. A bounded lifetime for ACK entries is proposed as follow-up work.

## Recipe format

A recipe is one JSON file in [`recipes/`](recipes/). It describes one build completely: the upstream base, the ordered contribution patches, the expected source tree, the build flags, the toolchain pins and the version base.

| Field | Meaning |
|---|---|
| `format` | `cardputer-lab/meshcore-build-recipe/1` |
| `name` | Short name (lower case, digits, `.`, `-`) |
| `version_base` | SemVer pre-release without build metadata, e.g. `0.5.0-lab.1`. It must extend the tree's own `FW_VERSION` (`0.5.0`). |
| `source.base` | Upstream repository, commit and tree: the clean upstream revision (v0.5.0 = `a06ed3a`; the fork's `main` mirrors it) |
| `source.patches` | Ordered list of contributions, each `name`, `repository`, `branch`, `commit` and `tree`. Each must descend from the base and not contain another (independent, C1). |
| `source.conflicts_resolved` | Files whose integration needed a manual resolution (here `README.md` and `src/main.cpp`) |
| `source.tree` | The git tree id of the integrated source: what the build must be given |
| `build.env`, `build.source_date_epoch`, `build.flags` | PlatformIO env, `SOURCE_DATE_EPOCH` and extra build flags, joined with spaces. The `@TREE@` and `@FW@` tokens are resolved at build time. Flags must not set `FW_VERSION`, `FIRMWARE_VERSION`, `FIRMWARE_VER_CODE` or `FIRMWARE_BUILD_DATE`. |
| `pins` | PlatformIO Core version, platform name and version, the version of every package the build uses, and the seeded libraries' manifest digest |

- **Canonical form and digest.** The canonical form is `jq -jSc .` of the recipe: keys sorted, no whitespace, no trailing newline. The **recipe digest** is its SHA-256: `jq -jSc . recipes/combined-opt.json | shasum -a 256`. Reformatting or reordering keys keeps the digest; any value or patch-order change makes a new one.
  - Recipes may hold only objects, arrays and printable-ASCII strings (the epoch is a string). Then no jq version can change the canonical form. For such documents it coincides with RFC 8785 (JCS) [I].
- **Conflict resolutions (C2, R61.3).** The two fork PRs conflict in `README.md` and `src/main.cpp`. Their resolution is tracked as [`resolutions/<source.tree>.patch`](resolutions/), named after the tree it produces.
  - The patch is `git diff` from PR #1's head to the result, for those two files only. It contains public PR source and about 5 lines of merge glue.
  - The recipe does not name the patch, so the recipe digests did not change. `source.tree` pins the result, and `--integrate` checks it.
  - No fork branch was changed, and no integration branch is needed.
- **Integration (`--integrate`) [V].** It merges the patches onto the base in order with `git merge-tree`, using the base as the merge base. It reads the clone's objects through `GIT_ALTERNATE_OBJECT_DIRECTORIES` and writes nothing to the clone. Then:
  1. every conflicted file must be listed in `conflicts_resolved`, and every listed file must conflict;
  2. each conflicted file takes the accumulated side's version (PR #1's here);
  3. the tracked resolution is applied, and it may touch only those files;
  4. the result must be `source.tree`; it is written with `git archive --mtime=@<epoch>`.

  This reproduces `e34760b` and the retained source tar exactly. It needs git ≥ 2.45: `merge-tree` accepts trees, not only commits, from 2.45 on (git 2.45.0 release notes). The script checks the version first.
  - git runs without the caller's configuration: no global or system config, none of the `git -c` values inherited through `GIT_CONFIG_PARAMETERS`, no `GIT_DIR`-style overrides, and an explicit `tar.umask`. A user's config can change neither the tree id nor the archive.
- **Essential package pins (R61.5).** Every recipe must pin:
  - `framework-arduinoespressif32`, `toolchain-xtensa-esp32s3` and `tool-esptoolpy`, which PlatformIO lists under `PACKAGES:` in its build log;
  - `tool-scons`, which runs the build and is not listed. Its version is checked only through its `package.json` in the cache.

  All pins are checked against the cache before the build. After it, the log must report every pinned package except `tool-scons`, each at its pinned version, and nothing unpinned.
- **What the digest does not cover.**
  - The script, `synthetic-prewrite.py`, the manifest and cardlab. Each build hashes them at its start, requires them unchanged at its end, and records the hashes under `tooling`.
  - The resolution file, which is pinned through the tree id it must produce.
  - The host and the PlatformIO core path.

### Checks on a recipe build

A recipe build that passes every check is a deployment candidate (`"deployment_candidate": true`) only with `--repo`, which adds two verification levels:

- **Commits (`inputs_verified`):** the recipe's commits exist with their trees and ancestry.
- **Reconstruction (`integration_verified`, R61.7):** before the build, merging those commits with the tracked resolution gives the recipe's tree, as `--integrate` does. The build then checks that its tar is that tree, so its source is derived from those commits.

Without `--repo` the build is only tree-verified: it runs and records `false`, with a warning. **Deployment workflow:** write only an artifact whose provenance says `"deployment_candidate": true`.

A failure stops the build. A failure after the build leaves no images in `--out`, and never a `SHA256SUMS`: images are checked in the build directory before they are copied.

1. **Input snapshots (R61.1).** The recipe and source tar are copied first and hashed at once. Everything after reads only the copies, in `--work/inputs`:
   - validation, pins, unpacking and the build;
   - the recorded digests;
   - the copies kept with the artifacts.

   After the build, these must still be unchanged:
   - the copies (their starting digests);
   - the source tree, minus `.pio` (the verified tree);
   - the seeded library copy (its starting digest). The one exception is `integrity.dat`, which PlatformIO writes there; it is recorded as `written_by_platformio`;
   - the tooling: the script, `synthetic-prewrite.py`, the manifest and cardlab's source.

   If an original path changed during the build, the script warns and records `origin_unchanged: false`; the build is still the snapshot's.
2. **Source:** the tar is the recipe's git tree, with no `.git` entries. It contains only regular files and directories, so no symlink can lead to content the tree id doesn't cover; the MeshCore tree has none. With `--repo`, the base and patch commits have the recipe's trees, each patch descends from the base, and neither contains the other. The recipe's tree is also reconstructed from them and the tracked resolution (R61.7).
3. **Pins:** PlatformIO Core, the platform, every pinned package's `package.json`, and the seeded libraries' entry types and manifest digest. The seeded copy the build consumes must have the same digest.
4. **Environment:** every `pio` call gets an allowlisted environment and nothing else the caller exported:
   - `PATH`, `HOME`, `TMPDIR` and the locale variables;
   - the dead proxy and `SOURCE_DATE_EPOCH`;
   - `PLATFORMIO_CORE_DIR` and `PLATFORMIO_BUILD_FLAGS`.

   So no `PLATFORMIO_*`, `PYTHON*`, `CPATH`-style compiler search path or `NO_PROXY` reaches it. The names are recorded as `build_environment`. `@TREE@` and `@FW@` resolve to physical paths, the ones the compiler sees.
5. **Build log:** the pinned platform and every pinned package except `tool-scons`, read from the `PACKAGES:` block only.
6. **Image and slot (R61.2, R61.4):** cardlab's `slot plan`, the check `fgate` (#48) runs before a real write. The script runs it against a synthetic 8 MiB image that holds only the manifest layout's partition table (`synthetic-prewrite.py`).
   - **Structure:** one ESP32-S3 app image (segment structure, checksum, chip id, appended SHA-256, app description) ending exactly at the end of the file, with no trailing bytes.
   - **Slot fit:** it fits the `meshco` slot, and its erase range (whole 4 KiB sectors) stays inside the slot and clear of every other partition.

   No ESP image parsing is done in shell.
7. **Stamp:** the image contains `MeshCore Cardputer v<lab version>`, no longer the stock splash, and still the app-reported `cardputer-v0.5.0`.
8. **Binding:** after the copy, `firmware.bin`'s SHA-256 must equal the one cardlab checked (`slot-plan.json`). Every output must still have its post-copy digest when the provenance and `SHA256SUMS` are written.

### Seeded libraries (R61.6)

The libraries come from the lab's own cache, which is trusted. The checks only make the digest's scope exact:

- **Manifest digest:** `find . -type f ! -name .DS_Store -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256`, run in the seed directory. It establishes the relative path and the contents of every regular file, except macOS `.DS_Store` files.
- **Refused entries:** a symlink, FIFO, socket or device is refused in two places, so none can reach the build uncovered:
  - in the cached seed: exit 3, before anything is created;
  - in the seeded copy the build consumes, before and after compilation (R61.8): exit 1. The regular-file digest alone cannot see a new symlink.
- **Not covered:** file modes, timestamps, ownership, extended attributes and empty directories. They don't change this build [I]:
  - GCC and SCons read contents;
  - each build starts with an empty build directory;
  - the 28 executable-bit files in the seed are headers, JSON and scripts that the build does not execute.

  The seed has no symlinks, special files, `.DS_Store` or empty directories (checked 2026-12-03).
- **Pinned by version only:** packages (framework, toolchain, tools) are checked by the version in their `package.json`, not by content.

## Lab version (C3)

`FW_VERSION = <version_base>+<first 8 hex digits of the recipe digest>`, e.g. `0.5.0-lab.1+8f9fc03b`. It is a valid SemVer: pre-release `lab.1`, build metadata = short digest.

- **Mechanism [V]:** the tree defines `-D FW_VERSION='"0.5.0"'` in `platformio.ini`'s `build_flags` (line 13). PlatformIO appends `PLATFORMIO_BUILD_FLAGS` after `build_flags`. Source: PlatformIO Core 6.2.0.post1, `platformio/project/config.py`, `ProjectConfig.getraw`, where `multiple` options get the environment value appended. The script adds `-D FW_VERSION='"<lab version>"'` last, and GCC keeps the last definition. No source file is patched.
- **Where `FW_VERSION` appears [V]:** only on the device (tree `e34760b`):
  - `src/ui.cpp:366`: the splash, `"MeshCore Cardputer v" FW_VERSION`;
  - `src/ui_screens.cpp:1606`: Settings → Firmware, `"v%s"`;
  - `src/main.cpp:487`: the serial boot line.
  It is not sent over Bluetooth, the companion protocol or the radio.
- **Why 8 hex digits [V]:** Settings shows the label and the value in one 30-column row. The value buffer is `char v[24]` (`src/ui_screens.cpp:1552`); the row width is `COLS 30` (`src/ui.h:23`, `drawRow` at `src/ui.cpp:104`). `v0.5.0-lab.1+8f9fc03b` is 21 characters, the most that keeps the label `Firmware` whole. The script warns if a version is longer.
- **Splash [I, HW]:** the splash uses `AsciiFont8x16` from x = 8, so only 29 characters fit. It shows `MeshCore Cardputer v0.5.0-lab` and the rest is expected to be clipped at the screen edge. Settings and serial show the full version.

## Interoperability-sensitive identifiers (unchanged)

The recipes change no source file and add only `FW_VERSION`, so all of these keep their stock values. Evidence [V] from tree `e34760b` (`zbruceli/meshcore_cardputer` v0.5.0 + fork PRs) and the pinned MeshCore library `meshcore-dev/MeshCore@81dbae592ffad40b4212bc0b37e82b38da08f4bc` (`platformio.ini:78`), checked 2026-12-03:

| Identifier | Value | Where it is defined and used |
|---|---|---|
| App-reported firmware version `FIRMWARE_VERSION` | `cardputer-v0.5.0` | defined `platformio.ini:14`; sent in the device-info reply, 20-byte field (`examples/companion_radio/MyMesh.cpp:1071`); CLI `ver` reply (`MyMesh.cpp:2190`). The image check requires it. |
| Companion protocol version `FIRMWARE_VER_CODE` | `14` | `examples/companion_radio/MyMesh.h:7`; device-info byte (`MyMesh.cpp:1061`) |
| Build date `FIRMWARE_BUILD_DATE` | `15 Oct 2026` (library default; the tree sets none) | `MyMesh.h:10`; copied into a 12-byte device-info field (`MyMesh.cpp:1067`) |
| Manufacturer name | `M5Stack Cardputer-Adv` | `src/target.h:15`; 40-byte device-info field (`MyMesh.cpp:1069`) |
| Reported limits | `MAX_CONTACTS 100`, `MAX_GROUP_CHANNELS 8` | `platformio.ini:43-44`; device info (`MyMesh.cpp:1062-1063`) |
| Companion frame codes | e.g. `CMD_DEVICE_QUERY 22`, `RESP_CODE_DEVICE_INFO 13` | `MyMesh.cpp:30`, `MyMesh.cpp:88` |
| BLE service and characteristics (Nordic UART) | `6E400001-…`, `6E400002-…` (RX), `6E400003-…` (TX), `-B5A3-F393-E0A9-E50E24DCCA9E` | `src/helpers/esp32/SerialBLEInterface.cpp:7-9`, advertised at `:53` |
| BLE name prefix, default PIN | `MeshCore-`; `BLE_PIN_CODE 123456` | `MyMesh.h:66`, used at `src/main.cpp:480`; `platformio.ini:23` |
| Node type in adverts | `ADV_TYPE_CHAT` (1) | `src/helpers/AdvertDataHelpers.h:8`; self advert `src/helpers/BaseChatMesh.cpp:25,36`; self info `MyMesh.cpp:1086` |
| Packet and payload versions | `PH_VER_SHIFT 6`, `PAYLOAD_VER_1 0x00`, `PAYLOAD_TYPE_ADVERT 0x04` | `src/Packet.h:11,34,23` |
| Radio power-on defaults | `LORA_FREQ 910.525` etc. (the region preset sets the real parameters) | `platformio.ini:46-51` |

- **Does the version format matter to the app?** The lab version (`FW_VERSION`) is never sent to it [V, above]. The app receives `FIRMWARE_VERSION`, which is unchanged, so every build reports `cardputer-v0.5.0`. Whether the official MeshCore app parses that string is [?]: the app was not inspected.
- **Why `FIRMWARE_VERSION` is left alone [V]:** the device-info field holds at most 19 characters plus NUL (`StrHelper::strzcpy(…, 20)`, `src/helpers/TxtDataHelpers.cpp:11`). `0.5.0-lab.1+8f9fc03b` (20 characters) would be cut. The script refuses recipe flags that set any of the four version identifiers.

## Earlier unversioned builds (#54, built 2026-12-03)

The builds of PR #54, kept with their provenance. Builds 2 and 3 are superseded for hardware testing by the versioned recipe builds above (same inputs plus the version define). The attribution builds 2a and 2b remain the evidence for each optimization's effect. Slot: Launcher's `meshco` app partition, 0x170000 = 1,507,328 B.

| Build | Source | Extra build flags | `firmware.bin` | Free in slot | `firmware.bin` SHA-256 | `firmware.elf` SHA-256 |
|---|---|---|---|---|---|---|
| **1. Stock v0.5.0 (control)** | release asset | — | 1,498,400 (app part) | 8,928 | release `f84e4a48c1a098c7f5faed84ce1638a961a649790c4fcda75d8c55256b70e676`; app part `3855ed6c4bf138708bfe1ec662279790774adad534c96632381112e7f41a3549` | none published |
| 1a. Stock, source build (symbol aid only) | `a06ed3a` | — | 1,499,440 | 7,888 | path-dependent | path-dependent |
| **2. Combined (fallback)** | tree `e34760b` | `LAB` | 1,504,816 | 2,512 | `222b146b55d10365bd66936125a83d860696099eaab2b64961c8260c02db1464` | `ee48d035fe96c1b83bb9902ea3fb1ac37b7a4d5d135c6df3f18786f11bfd4ff6` |
| 2a. Combined + `-fno-exceptions` | tree `e34760b` | `LAB -fno-exceptions` | 1,419,680 | 87,648 | `b49cfb2be82fa1c8127b5771f16985d02d961e76549048d3ffbfcceaf9db7b59` | `cb02a2f70682c2a971fbbadcf7ca398e8e7664a6c525f03f06952833f55f94dc` |
| 2b. Combined + prefix map | tree `e34760b` | `LAB PMAP` | 1,502,512 | 4,816 | `b33d7230652b202be9eabad99f707f26e6d6c14df1f6da571d97fd8c4debad06` | `e77f3114689e32930c57c749427ba1497b36edc47eb78e47f46b36ec2938390f` |
| **3. Optimized (target)** | tree `e34760b` | `LAB PMAP -fno-exceptions` | 1,417,376 | 89,952 | `c5869b7757ec8f2c420defbcb94ad4fb82a52105d975c6f66fdbb80f0b34a1ea` | `7165a9dcfe3ef3918917d30802aec1bdfee5c30d52db87ef0c6c590d4b1549f1` |

- `LAB` = `-D DATA_PARTITION='"mcdata"' -D DATA_PARTITION_STRICT=1`. Under Launcher, MeshCore's data partition is `mcdata`; strict mode never falls back to another SPIFFS partition. These are configuration defines, not compiler changes.
- `PMAP` = `-ffile-prefix-map=@FW@=arduino-esp32 -ffile-prefix-map=@TREE@=.` (`@FW@`: the cached `framework-arduinoespressif32` directory; `@TREE@`: the build tree).
- **Attribution [V]:** `-fno-exceptions` saves 85,136 B and the prefix map 2,304 B; together 87,440 B, exactly additive. Static RAM is 115,724 B in all four fork builds. The sizes equal the lab's earlier size-research probes of the same tree (a local research note, 2026-12-03).
- Every image is a valid ESP32-S3 app image (chip id 9, checksum and appended SHA-256 correct). Every fork image contains the `No "mcdata" partition` refusal string and `cardputer-v0.5.0`.
- The stock **release asset is the binary of record.** It is a merged image (bootloader, default_8MB table, `boot_app0`, app at 0x10000). Its app part is the release's bytes from 0x10000 to the end. That is what Launcher installs into `meshco` and what a slot-write gate (#48) would write.
- **The stock source build is not byte-identical to the release.** Its rodata is 1,040 B larger, because of local absolute `__FILE__` paths. Its flash-code segment has the same load address and length but different bytes, and its IRAM segments split differently. Use its ELF only to orient a backtrace [I].
- `bootloader.bin` and `partitions.bin` are the same in every build: the standalone default_8MB set. They must never be written under Launcher.

### Reproducibility of the optimized build

- **Tree path [V]:** built from two absolute directories of different lengths, `firmware.bin` and `firmware.elf` are byte-identical.
- **A third directory [V]:** with `SOURCE_DATE_EPOCH=1796259951` instead of the recipe's 1796259925, the same tree and flags reproduce, byte for byte, the size research's earlier build of this configuration (`firmware.bin` `370c0461…`, `firmware.elf` `995b0799…`), made from another directory the same day.
- **Core path [V] (2026-12-03, checked during C4):** these builds all used the same PlatformIO core directory. The target recipe was then rebuilt on the same Mac with an APFS clone of that directory at another path, so only the core path changed.
  - `firmware.bin` kept its size and differed in exactly 65 bytes: the embedded ELF SHA-256 (32 bytes at 0xb0), the checksum byte and the appended image SHA-256. `firmware.elf` differed too.
  - The cause is as predicted: the ELF's DWARF records about 1,000 toolchain include paths under the core directory. The image holds no local path.
  - Mapping the toolchain directory as well would probably close this; it is not part of the approved configuration.
- **Toolchain host [V] (C4 CI):** the image's 4 remaining absolute strings are the toolchain's own build paths, in newlib's assert messages. They are the same for every user of one toolchain package, but the macOS and Linux packages were built in different directories: the build prefix is 55 characters in the macOS ARM64 package and 12 in the Linux x86_64 one. So a Linux build differs from the recorded (macOS) target beyond those 65 bytes.
  - It is 176 B smaller; the shorter strings account for 172 B [V], the rest is presumably alignment [I].
  - Whether anything else differs is not established [?]: no binary leaves the runner, and the Linux image was not compared byte by byte.
- `firmware.map` lists build paths and is never reproducible across directories.
- Builds 2 and 2a have no prefix map, so their digests are specific to the build and core paths. Rebuilt from another tree directory, they keep their size and code and differ in the embedded ELF hash, the checksum and the image hash. A different core directory also changes their size (28 framework `__FILE__` strings). Build 2b uses the same maps as build 3 and is expected to behave like it [I].

## Source tree `e34760b` and the earlier build commands

Tokens: `<fork>` = a clone of the MeshCore fork (`skwid138/meshcore_cardputer`); `<lab>` = this repository's checkout with its `.cache/`; `<w>` = any absolute scratch directory.

**Source of builds 2–3.** Fork PR #1 (`fix/no-silent-format` @ `7f27c7dd99cced1817ca91468524b6307c3feef1`) and PR #2 (`feat/data-partition-by-label` @ `010cfcb8f20a4160d4f90aefb828e8bc1daac752`) on the v0.5.0 base `a06ed3ac10977ea53f1c337c759d14ec924903c6`:

1. Export each with `git -C <fork> archive`. Never check out or change anything in the clone.
2. In a new scratch repository under `<w>`, commit the base, PR #1 and PR #2 trees. Their tree ids must equal the fork's: `0bc61e2b…`, `4348ccad…`, `3c28615b…`.
3. Merge PR #2 into PR #1. `README.md` and `src/main.cpp` conflict.
4. Resolve them as the lab's earlier local combination did. The resolution adds 5 lines of merge glue in `main.cpp` and keeps PR #1's README wording.
5. **The result must be git tree `e34760b04ca064bf4ddcfce902f67fd8808e9e55`.**
6. `git archive --format=tar --mtime=@1796259925 e34760b0…` gives the source tar (SHA-256 `31c5de0bb83004cb830fad995f402091e651b72bba947c923dddce3a41c9e4e3`).

- These manual steps are how the tree was first made. `--integrate` now reproduces them from the fork's commits and the tracked resolution ([`resolutions/`](resolutions/)); see "Reproducing the recipe builds".
- The fork's host tests (`test/host/run.sh`) pass on this tree.

**Build.** [`mc-test-build.sh`](mc-test-build.sh) builds env `cardputer_adv_lora1262` offline.
- **Inputs:** the lab's cached PlatformIO packages and seeded libraries.
- **Downloads:** the HTTP(S) proxy variables point at a dead local port, so ordinary proxy-respecting downloads by PlatformIO fail. **This is not network isolation:** a tool that ignores the proxy variables could still reach the network.
- **Outputs:** the images, the map, the log, a `build-info.json` and `SHA256SUMS`.
- `--help` documents the options. Exit codes:
  - 0: built;
  - 1: a check or the build failed;
  - 2: usage error or invalid recipe;
  - 3: missing cache, unsupported seed entry or a pin mismatch.
- **Legacy mode is experimental (R54.3).** The commands below are the script's legacy mode (`--epoch`, `--flags`). It is kept so the earlier builds stay reproducible.
  - It makes none of the recipe, tree, pin, image or slot checks.
  - Its summary says `"mode": "legacy-experimental", "deployment_candidate": false`, and it warns on stderr.
  - Its artifacts are evidence, never deployment candidates.
  - Like recipe mode, it now snapshots the source tar at its start and records that snapshot's SHA-256 (R54.1).
  - After the R61 changes it still rebuilt build 3 with the #54 digests (`c5869b77…`, `7165a9dc…`) [V].

```sh
cd <lab>/research/meshcore-builds
LAB="-D DATA_PARTITION='\"mcdata\"' -D DATA_PARTITION_STRICT=1"
PMAP="-ffile-prefix-map=@FW@=arduino-esp32 -ffile-prefix-map=@TREE@=."
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2 --out <w>/o2 --flags "$LAB"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2a --out <w>/o2a --flags "$LAB -fno-exceptions"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b2b --out <w>/o2b --flags "$LAB $PMAP"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/b3 --out <w>/o3 --flags "$LAB $PMAP -fno-exceptions"
./mc-test-build.sh --source <w>/combined-e34760b.tar --epoch 1796259925 --work <w>/a-longer-second-path/b3 --out <w>/o3b --flags "$LAB $PMAP -fno-exceptions"
git -C <fork> archive --format=tar a06ed3a > <w>/a06ed3a.tar
./mc-test-build.sh --source <w>/a06ed3a.tar --epoch 1795634079 --work <w>/b1a --out <w>/o1a --flags ""
```

- **Expected:** the sizes and, for builds 2, 2a, 2b and 3, the digests above. Builds 2 and 2a match only at the original paths; 1a matches in size only. `o3` and `o3b` are identical.
- **Epochs.** `SOURCE_DATE_EPOCH` 1796259925 is the later of the two PR heads' commit times. 1795634079 is `a06ed3a`'s. RadioLib embeds `__DATE__ __TIME__`, so the epoch fixes those bytes.
- Run builds **one at a time**: they share one PlatformIO core directory. Each took about 25 s on an Apple-silicon Mac.

## Reproducing the recipe builds

`--integrate` rebuilds the source tar from durable contents: the fork's three pinned public commits and the tracked resolution. The script refuses any other tree.

- Set `LAB_CACHE` when running from a worktree without `.cache/`.
- cardlab runs from `tools/cardlab/src` with uv's Python 3.12 (`uv run --offline --no-project --python 3.12`); `CARDLAB_PYTHON` overrides it. Nothing is installed.

```sh
cd <lab>/research/meshcore-builds
./mc-test-build.sh --recipe recipes/combined-opt.json --describe --repo <fork>
./mc-test-build.sh --recipe recipes/combined-opt.json --repo <fork> --integrate <w>/combined-e34760b.tar
./mc-test-build.sh --recipe recipes/combined-opt.json --repo <fork> --source <w>/combined-e34760b.tar --work <w>/r3 --out <w>/r3-out
./mc-test-build.sh --recipe recipes/combined-opt.json --source <w>/combined-e34760b.tar --work <w>/a-longer-second-path/r3 --out <w>/r3b-out
./mc-test-build.sh --recipe recipes/combined.json --repo <fork> --source <w>/combined-e34760b.tar --work <w>/r2 --out <w>/r2-out
cmp <w>/r3-out/firmware.bin <w>/r3b-out/firmware.bin
cmp <w>/r3-out/firmware.elf <w>/r3b-out/firmware.elf
```

- **Expected:**
  - `--describe` prints the digest and version in the tables above, with `"inputs_verified": true`.
  - `--integrate` prints `"tar_sha256": "31c5de0b…"`.
  - The target's digests match the table from other tree paths with the same PlatformIO core path [V for the ten paths tried]. The fallback's match in size only, except at its original path.
- **Outputs (recipe mode):** the images, the map and the log, plus:
  - `recipe.json` and `source.tar`, the input snapshots the build consumed;
  - `recipe.canonical.json`, whose SHA-256 is the recipe digest;
  - `slot-plan.json`, cardlab's report;
  - `build-info.json`, the provenance: the full recipe digest and version; the snapshots' SHA-256s and whether the originals changed; the tree verified before and after the build; the inputs check; flags; pinned toolchain and how each pin was checked; the seeded copy's digest; libraries; slot geometry, headroom and erase range; cardlab's checks and app description; host; the script's and cardlab's SHA-256s; artifact sizes and SHA-256s;
  - `SHA256SUMS` over all of them.
- `--repo` and `--integrate` only read the clone (`cat-file`, `rev-parse`, `merge-base`, and objects through alternates).
- **The app description cardlab reports is the framework's** (`arduino-lib-builder`, `esp-idf: v4.4.7 38eeba213a`), not the lab version [V]. The lab version is in the splash string.
- **Tests:** `bats research/meshcore-builds/tests` (80 tests; needs uv's Python 3.12 or `CARDLAB_PYTHON`, and git ≥ 2.45). CI runs them on Linux and macOS ([Build-only CI (C4)](#build-only-ci-c4)). They cover:
  - argument and recipe validation, digest properties, and input checks against a fixture repository;
  - integration from a fixture repository, clean and with a tracked resolution. They check the clone is untouched and every refusal: unlisted conflicts, listed non-conflicts, a missing resolution, one touching other files, one giving another tree, and one for a recipe without conflicts;
  - recipe builds against a fake cache. Its `pio` ([`tests/fixtures/pio`](tests/fixtures/pio)) writes a structurally valid ESP32-S3 app made with cardlab's own test builders ([`tests/fixtures/make-app-image.py`](tests/fixtures/make-app-image.py)), and the log lines the script checks;
  - every build refusal: wrong tree, `.git` in the tar, pin mismatches, symlinks and FIFOs in the seed, a log with an unpinned, missing or no package, a bad checksum, bad hash, malformed segment, trailing bytes, wrong chip, missing app description, an otherwise valid oversized image, a missing stamp, a leftover stock splash, a missing app version, and a failed build;
  - input snapshots: an original replaced after the snapshot, originals changed during the build, a snapshot changed during the build, and a source file changed during the build;
  - the rest of the build's integrity:
    - the seed changing after the pin check, and the seeded copy changing during the build;
    - the script, the layout helper or the manifest changing during the build;
    - an image changed after cardlab checked it, or after it was copied;
    - a package line outside the `PACKAGES:` block;
    - a symlink in the source tree;
    - the `pio` environment allowlist;
    - a hostile git configuration (a `tar.umask`, autocrlf, and an attributes file with a clean filter);
    - git older than 2.45;
    - deployment-candidate status without `--repo`;
    - the in-build reconstruction: with a resolution, refusing a tree the commits do not produce, and refusing a wrong resolution;
    - a symlink in the seeded copy before and after compilation;
  - reproducibility: the stub, like the compiler, keeps the build path unless a prefix map maps it. So the second-directory comparison can see a path leak, and the test shows it does without the map;
  - legacy mode's labelling and snapshot;
  - `app-link-check.sh` ([Integration candidate](#integration-candidate-82-79-80-built-2026-12-11)), in `tests/app-link-check.bats`: its usage, applicability and static refusals on synthetic trees. Nine more of its tests need the recipes' commits:
    - set `MC_FORK_REPO` to a repository that holds them, either a fork clone with upstream fetched or a bare repository fetched by commit id. They skip without it; with `REQUIRE_MC_FORK_REPO=1`, as in CI, they fail instead;
    - they reconstruct every published recipe and check its tar against the recorded one;
    - they run the check on each integrated tree and on seven `main.cpp` mutants;
    - they also need perl and a C++17 compiler with ASan and UBSan.
- **Targeted mutation checks (2026-12-03):** each guarded condition was broken in turn in a scratch copy.
  - **First pass (28 guards):** tree, `.git`, pins, log, stamp, app version, version base, stamp order, recipe validation, input checks and digest. 6 gaps were closed with stub knobs and tests.
    - **Correction:** the independent review later showed the stamp-presence guard still survived. The test's knob also tripped the stock-splash check, and the test matched only "version". The knob now embeds an unrelated version, the test matches the guard's own message, and the mutant is killed.
  - **R61 pass (25 guards):** snapshots, origin flags, tree after the build, seed entries, log coverage, cardlab verdict, essential pins, every integration rule and the legacy label. Two gaps were closed: the unpack must use the snapshot, and the unlisted-conflict message.
  - **Review-fix pass (15 guards):** tooling hashes, the seeded copy before and after the build, the plan binding, the output re-hash, the environment allowlist, the `PACKAGES:` block, the source tree's entry types, physical paths, the `--repo` rule for candidates, the git scrubbing, the git version check, and the stamp. A test fails for each, after one more test was added (an image changed after cardlab checked it).
  - **R61.7/R61.8 pass (5 guards):** the in-build reconstruction, the copy's entry types before and after compilation, and `--integrate`'s optional tar. A test fails for each, after one test was fixed: its "pio never ran" assertion had been vacuous.
  - **Equivalent mutants (defence in depth, documented):**
    - the candidate rule's check of `integration_verified`: with `--repo` the reconstruction always runs or the build stops, so commits verified implies reconstruction verified;
    - `synthetic-prewrite.py`'s read-back comparison: the encoder always reproduces the layout;
    - the explicit `tar.umask`: once the config scrubbing is in place, no configuration source is left that could set it.

## Build-only CI (C4)

The [`meshcore-builds`](../../.github/workflows/meshcore-builds.yml) workflow runs this folder's checks and builds its recipes on GitHub-hosted runners. It uses the same script and recipes as the local builds (owner decision C4, 2026-12-03). It adds no workflow to the fork's upstream-facing branches and publishes nothing.

- **Triggers:** manual dispatch, plus pull requests and pushes to `main` that change this folder, `tools/cardlab/src`, `manifests/firmware.toml` or the workflow.
- **Build tooling** (ubuntu-latest and macos-latest): shellcheck (`-S warning`), shfmt (`-i 2 -ci`, bats dialect for the suite) and `bats research/meshcore-builds/tests`.
  - Before bats, the job fetches every recipe's base and patch commits by id from the public repositories, as the firmware job does.
  - bats runs with `MC_FORK_REPO` set and `REQUIRE_MC_FORK_REPO=1`, so the reconstruction and app-link tests never skip there.
- **Firmware builds:** always on ubuntu-latest. On macos-latest only on manual dispatch, when this folder or the workflow changes, or on a push of several commits, which the scope check does not diff. Only those files can change the firmware bytes; cardlab and the manifest decide only the checks. Each run builds every recipe in [`recipes/`](recipes/) (`combined-opt`, `combined-opt-2`, `combined-opt-82`, `combined`); a recipe that is not built or has no recorded build fails the job, and so does a build recorded as not path-dependent without its masked digest and the host that enforces it (or a `RECORDED` that is not a JSON object). Each run:
  1. fetches the recipes' base and patch commits by id from the public repositories into a scratch bare repository;
  2. runs `--describe --repo` and `--integrate` for each recipe;
  3. builds a fresh `LAB_CACHE` from public sources, cached under a key derived from the recipes' `pins`:
     - PlatformIO Core: pioarduino 6.2.0.post1 from its PyPI wheel, checked by SHA-256 (`efa66c8b…`). Its RECORD equals the lab cache's installation [V];
     - the pinned tool packages at their exact versions, then the platform, `tool-scons` and MeshCore through the tree's own `lib_deps`;
     - the seeded libraries at the versions under Provenance. Every library's content equals the lab seed's [V, first CI runs]. Two PlatformIO records are rewritten to the lab seed's form: MeshCore's `.piopm` moves out of `.git`, which is dropped, and the registry `id` in each library's `.piopm` is set to null;
     - the manifest digest must then equal `pins.libdeps_sha256`, and the build checks it again;
  4. builds each recipe with `--repo`, so every check in "Checks on a recipe build" runs and each build must be a deployment candidate;
  5. compares each `firmware.bin` with the recorded build. The job summary gets each version, size, slot headroom, erase range and digest, and each recipe's recorded source tar.
- **Masked digest:** the SHA-256 of `firmware.bin` without the 65 bytes the core path changes. Those are the embedded ELF SHA-256 at 0xb0 (zeroed), the checksum byte (zeroed) and the appended image SHA-256 (dropped). For the recorded target it is `abf10341ba38a57f550282f98107cbe9a73ad7c749e013c3238afbbe2dad73d6`; for the integration candidate `combined-opt-2`, `5b06fca1…`; for the #82 candidate `combined-opt-82`, `f8a0b9bb…` (both above). The target's value comes from a local rebuild of the target from the public commits, which reproduced `e9763c66…` byte for byte. The masked check is drift detection only: deployment writes the exact retained artifact that passed hardware acceptance, never a CI build.
- **Failure policy:** a job fails when a check or build fails, when a recipe no longer builds its recorded version, or when a build is not a deployment candidate. It also fails when the masked digest of the target, the integration candidate or the #82 candidate differs on macOS ARM64. Exact digests are reported, not enforced:
  - **Exact digests can't match on a runner.** A runner's core path is not the recorded build's, and the core path changes the embedded ELF hash [V, above].
  - **The masked digest is enforced on macOS ARM64.** There the toolchain package is the recorded build's, so a mismatch means the public pinned inputs no longer reproduce the candidate's code and data. Possible causes are a package changed under its pinned version (pins are by version only), a script change or a changed runner toolchain.
  - **On Linux it is reported.** The Linux toolchain package embeds other build paths (above), so its image differs as expected. Those differences are not regressions.
  - **The fallback is reported only.** It has no prefix map, so a different core path also changes its size.
- **Nothing is published.** No firmware, ELF, map or other build output is uploaded. The outputs stay on the ephemeral runner.
- **Hardening:** a read-only token, actions pinned by full commit SHA, no secrets, `persist-credentials: false`, and the shfmt binary and pioarduino wheel checked by SHA-256.

**First results** (PR #65, two runs on 2026-12-04, one building the cache and one restoring it, with identical digests; images `ubuntu-26`, x86_64, and `macos-26-arm64`):

| Runner | Recipe | `firmware.bin` | Free in slot | Masked digest vs recorded | Exact `firmware.bin` SHA-256 |
|---|---|---|---|---|---|
| macOS ARM64 | target | 1,417,376 (= recorded) | 89,952 | **match** (`abf10341…`) | `bea25d5c…` (another core path) |
| macOS ARM64 | fallback | 1,504,688 | 2,640 | differs (path-dependent) | `af3f9e03…` |
| Linux X64 | target | 1,417,200 | 90,128 | differs: `009fe77b…` (toolchain host) | `f2c7290f…` |
| Linux X64 | fallback | 1,504,496 | 2,832 | differs (path-dependent) | `e8b2f0de…` |

- On both runners the seeded libraries matched `2137862d…`, the reconstructed source tar was `31c5de0b…`, and both builds were deployment candidates.
- **Run time:**
  - The firmware job took about 3 minutes with the cache and 4–5½ without it. Installing the toolchain took about 100–120 s, and each build 55–75 s.
  - The build-tooling job took 1–1½ minutes on Linux and 2–2½ on macOS, most of it the bats suite.
- **Not hardware-validated:** a CI build is evidence about the build, not the device. The binaries to validate on the device stay the recorded candidates.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-03, issue #51 (Workstream 3) |
| Host | macOS 26.7.3 (Darwin 25.6.0), arm64; git 2.56.1 |
| PlatformIO | Core 6.2.0.post1; `platformio/espressif32` 6.11.0 |
| Framework | `framework-arduinoespressif32` 3.20017.241212+sha.dcc1105b (arduino-esp32 2.0.17, ESP-IDF v4.4.7 precompiled) |
| Toolchain | `toolchain-xtensa-esp32s3` 8.4.0+2021r2-patch5 (GCC 8.4.0); `tool-scons` 4.41101.0; `tool-esptoolpy` 1.40501.0 |
| Libraries | MeshCore 1.10.0+sha.81dbae5, RadioLib 7.7.1, M5Cardputer 1.1.1, M5Unified 0.2.29, M5GFX 0.2.36, Crypto 0.4.0, RTClib 2.1.4, Melopero RV3028 1.2.0, CayenneLPP 1.6.1, base64 1.4.0, ArduinoJson 7.4.3, Adafruit BusIO 1.17.4, IRremote 5.0.0 (seeded set: 2,249 files, manifest digest `2137862d0f16759cdcd9daa900113f0d02a44d900af0e97c4d240a51b79b4f7b`) |
| Stock release | `zbruceli/meshcore_cardputer` `v0.5.0`, published 2026-11-25; GitHub's asset digest equals the pinned SHA-256 |
| Downloads | none in any build log. The dead proxy blocks only proxy-respecting downloads; the build is not network-isolated |
| cardlab | `tools/cardlab/src` at the commit of this branch, run with Python 3.12.15 (uv); `slot plan` and its parser, reused unchanged |
| Integration | `--integrate` from the fork clone (read-only, objects through alternates) and `resolutions/e34760b04ca064bf4ddcfce902f67fd8808e9e55.patch` (SHA-256 `d9c4166dcc6c8d87371ddbdb22c1d574066dbf75ee2a47ae6c2e628b255d75dc`); git 2.56.1 |
| Recipe builds | 2026-12-03, same host, cache and core path; script mode `--recipe`; inputs checked against the fork clone (`--repo`); `jq` 1.8.2 for the canonical form |
| CI (C4) | GitHub-hosted `ubuntu-latest` and `macos-latest` (images `ubuntu-26` and `macos-26-arm64` on 2026-12-04); uv 0.13.10; Python 3.12 (cardlab) and 3.13.18 (PlatformIO venv); pioarduino 6.2.0.post1 wheel SHA-256 `efa66c8bc9902d203c1f9fa6383c515ed3ed2e707d3511a1b4feac11179162a4`; inputs fetched from the public repositories by commit id |
| Fork state used | fork `main` = upstream `main` = tag `v0.5.0` = `a06ed3a` (clean mirror); PR #1 head = `7f27c7d` (8 commits on the base), PR #2 head = `010cfcb` (7 commits on the base); neither contains the other |

## Limitations

- **Build-time results only.** Nothing measured here says how a build behaves at runtime, on the radio or over Bluetooth. The runtime evidence is recorded elsewhere: the owner-operated disposable session (#51) and the real migration (#5).
- **The digests depend on the lab's cached inputs.** A fresh library resolution or another framework package changes them.
- **Exact digests are host- and core-path-specific.** Path independence holds for the build tree only. The recorded target reproduces byte for byte only with the recorded core path; elsewhere on macOS ARM64 it reproduces up to the 65 path-dependent bytes, and a Linux build differs further (see [Build-only CI (C4)](#build-only-ci-c4)).
- **The size research's other options were not built.** newlib-nano, LTO and the rest are excluded at this stage by the owner's decision.
- **The recipe digest pins the recipe, not the script, host or core path.** The provenance records the script's SHA-256 and the host. A changed script that still accepts a recipe could in principle build differently; the pinned tree, toolchain and flags make that unlikely [I].
- **The version stamp is verified in the image's splash string, and on the device only in Settings.** Settings → Firmware showed `0.5.0-lab.1+8f9fc03b` at the real migration's first boot (Stage 8g, 2026-12-10; owner-observed). That the serial line shows the same value follows from the define applying to every file [I]; it wasn't checked. That the splash is clipped is [I].
- **The phone app cannot tell the builds apart.** All report `cardputer-v0.5.0` by design. Use Settings → Firmware or the serial boot line.
- **The fallback's digests are path-dependent** (no prefix map). It has only 2,496 B of slot headroom, and its erase range is the whole slot.
- **The slot check uses a synthetic table, not a device read.** It establishes that the image fits the manifest's Launcher layout. `fgate` must still plan against the real pre-write read (#48).
- **Packages are pinned by version metadata, not content**, and the seed digest does not cover file modes or timestamps (see "Seeded libraries").
- **CI enforces reproduction on macOS ARM64 only.** On Linux the target's masked digest is reported, so drift there shows only in the job summary. The CI cache is trusted like the lab's: its packages are checked by version and its libraries by manifest digest.
- **Cached packages are checked before the build, by version.** The seeded library copy is checked before and after it. A package changed during a build would not be detected.

Privacy review before committing: no keys, MACs, device data, flash-image digests, private folder names or absolute paths.
