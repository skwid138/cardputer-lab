# Reproducible builds and supply chain for lab firmware (#9)

How the lab pinned, isolated and verified the toolchain behind its Launcher fork builds of 2026-12-13, what the
reproducibility rebuilds and the upstream comparison did and did not prove, and the host-process rules that came out of
the work. MeshCore recipe builds have their own record: [`research/meshcore-builds/`](../../research/meshcore-builds/README.md).

- **Status:** research and build tooling. The tooling and the records are *implemented* and *automatically validated*
  (bats suites, mutation checks, an independent review); they are private, not in this repository. **No build here is
  hardware-validated**, and accepting a build's provenance is not permission to write it to a device.
- **Scope:** two candidate builds of the lab's Launcher fork: the 3.1.0 integration branch (`44431d7`) and the managed
  fixed-slot branch (`957f73a`, draft #14). Both use identical toolchain inputs; only the Launcher commit differs.
  The managed build is superseded for hardware readiness (see the
  [partition note](esp32-partition-filesystem-and-nvs-behaviour.md#4-app-only-versus-merged-images)).
- **Two properties, kept apart:** *local reproducibility* (lab builds agree with each other) and *upstream integrity*
  (the lab's bytes are what the publisher serves). Neither is *authenticity* (who built it, from what).
- **Labels:** [V] verified on 2026-12-15 in the cited primary source; [S] a private session record of 2026-12-13/14
  (checked against upstream APIs then, not re-run here) or a community source; [I] inference; [?] unresolved.

## Summary

1. **Inputs are pinned by content, not by version.** The PlatformIO core directory, the outer PlatformIO environment and
   the Python installation each have a full-content manifest digest (every file, link, directory and mode). A build
   refuses to start, and a finished build is not promoted, when any of them differs [S].
2. **All pinned inputs matched what upstream served on 2026-12-14** (19 components, about 801 MB re-downloaded or
   compared) [S]. That is integrity against the publishers' channels: it shows nothing changed since download, not who
   built the artefacts.
3. **Strongest links:** the Xtensa toolchain (a PGP-signed ESP-IDF v6.1.1 tag → `tools/tools.json` → archive digest →
   installed tree) and CPython 3.13.18 and uv 0.13.10 (Sigstore build attestations). **Weakest:** the prebuilt ESP-IDF
   libraries (a GitHub digest on a mutable rolling release only), the embedded web UI header (made by a third-party web
   minifier) and PlatformIO 6.2.0 itself (no attestation, unsigned tag) [S; tag and release states V].
4. **Same tree, same normalized digest.** Six builds of one source tree over four days, from different directories and
   with four generations of build scripts, gave one normalized firmware digest and identical bootloader and table [S].
   That shows a deterministic toolchain on this host; it does not show equality with upstream's release binary.
5. **A cloned PlatformIO core is not isolated by copying.** Its entry points still name the original. Running one ran
   the shared core's own PlatformIO copy, wrote into the shared environment and armed PlatformIO's post-upgrade
   maintenance step. No toolchain file or build result changed [S], but builds now prepare a relocated clone, prove it
   equal to the source, and record the environment versions that could have run.
6. **Host runs are bounded by process group.** A Python `subprocess.run(timeout=)` kills only its direct child [V];
   orphaned test binaries kept running for about two days. By rule, every build, test and mutant now runs in its own
   process group with a deadline, and the fork's lifecycle test binaries also end themselves.

## 1. What a build is pinned to

| Input | Version | Upstream evidence (2026-12-14) | Result [S unless marked] |
|---|---|---|---|
| Launcher source | upstream 3.1.0 `20f41f0` + fork commits | commit and tree ID; upstream tag lightweight and unsigned; fork commits unsigned | pinned by commit ID, not by signature |
| Submodules | ArduinoJson v7.4.3 and three display/input libraries at recorded gitlinks | GitHub commits | the four used checkouts equal GitHub tarballs of those commits |
| Arduino libraries (PlatformIO registry) | Adafruit BusIO 1.17.4, GFX 2.0.0, SH110X 2.1.15, TCA8418 1.0.2 | registry checksum; archives not downloadable outside PlatformIO | content equals the GitHub tag tarballs |
| Web UI header `include/webFiles.h` | generated 2026-12-01 | **none** | sources equal the git blobs; output went through a web minifier (below) |
| PlatformIO Core | 6.2.0 (PyPI, outer environment) | PyPI sha256; no PEP 740 attestation; tag `v6.2.0` unsigned [V] | installed files equal the wheel (289/289); the wheel's package equals the tag's source |
| Outer environment | 22 PyPI distributions | PyPI sha256; PEP 740 for 11 of 23 (the 22 plus PlatformIO, which has none) | every member identical; every installed file owned by a matching RECORD |
| Python | CPython 3.13.18 (python-build-standalone 20261124) | `SHA256SUMS`, GitHub digest, Sigstore attestation, immutable release | 1678/1680 files identical; the other 2 are explained by uv's install-time patching (dylib ID, sysconfig prefix) |
| uv | 0.13.10 (Homebrew bottle) | formula sha256 and Sigstore attestation | match; created both environments |
| pioarduino platform | espressif32 61.04.00 | GitHub digest; mutable release; no attestation | 662/662 files identical |
| Arduino core | framework-arduinoespressif32 4.0.0 | GitHub digest; mutable release [V]; lightweight unsigned tag | 2429/2430 identical; one `idf_component.yml` re-serialised by the platform at build time |
| Prebuilt ESP-IDF libraries | `launcher_v4` 20261201-132518 (6.1.1+sha.051e4c4eb2, 657 MB, `bmorcelli/myLibBuilder` release `builds`) | **GitHub digest only**, on a mutable rolling release [V]; bot uploader; the build reports `v6.1.1-dirty` | 27,331/27,331 files equal the served asset |
| Xtensa toolchain | 15.2.0+20251204 | Espressif checksum file, GitHub digest, and ESP-IDF v6.1.1 `tools.json` inside a PGP-signed tag (GitHub: verified [V]) | archive equals all four; installed 3954/3954 |
| esptool | 5.6.0 (pioarduino fork) | registry and GitHub digest; Espressif's 5.6.0 sdist has PEP 740 | 3 files differ from Espressif's (progress output, one chip-name entry, lint config); image-writing code identical |
| SCons, platform Python env | SCons 4.11.1; 48 PyPI distributions | registry checksum; PyPI sha256, PEP 740 for 22 of 48 | identical |

**The web UI header.** Launcher's `support_files/prep_web_files.py` posts the CSS, JavaScript and HTML sources to a
third-party minifier web API and embeds the reply; its fallback test `minify_req is False` can never be true for a
response object, so the reply is used whatever its status (`:50-60` [V `20f41f0`; I Python semantics]). The lab's
header shows the round trip: two non-ASCII characters in `scripts.js` arrive as cp1252-decoded UTF-8 [S]. A heuristic
audit found no URL or host in the output that is not in the source [S]; that the minified JavaScript means the same as
the source is not provable this way. Regenerating the header offline would change the firmware: an owner decision.

## 2. What a match proves

- **A matching registry or release checksum** proves the lab's bytes equal what PyPI, GitHub or the PlatformIO registry
  serves under that name, so nothing changed between download (2026-12-10) and the check. It does not prove who built
  the artefact, from which source, or that the account or its CI was not compromised. A checksum file in the same
  release by the same account adds integrity, not independent authenticity.
- **Mutable releases.** Every relevant GitHub release except uv's and python-build-standalone's is `immutable=false`:
  assets can be deleted and re-uploaded under the same name. All assets checked predate the lab's download, consistent with no swap since [I].
- **Unsigned or lightweight tags** pin *what*, not *who*. A "verified" commit by `GitHub` is a web-flow signature: it
  shows GitHub created the commit for an authenticated user.
- **Sigstore attestations** (CPython, the uv bottle) bind a digest to a workflow, source commit and run; checked with
  `gh attestation verify`. **PEP 740** publisher records were listed, not verified. **The ESP-IDF tag signature**
  rests on the key GitHub associates with the signer's account, not on a fingerprint pinned out of band.

## 3. Isolated core directories

A PlatformIO core directory (`PLATFORMIO_CORE_DIR`: platforms, packages and the platform's Python environment
`penv`) is mutable at build time: the platform re-installs an editable esptool finder, its component manager rewrites
framework files, Python writes bytecode, `uvx` writes into a shared cache, and a Finder window drops `.DS_Store` files
[S]. Builds therefore never use a shared core directly:

1. **Prepare:** clone the pinned source with an APFS clone (`/bin/cp -c -R`; the source is only read); delete derived
   caches (`__pycache__`, `.pyc`, the core's own `.cache`) in the clone; rewrite every reference to the source path
   (script shebangs, finders, `.piopm`, `idf-env.json`, link targets) and refuse binary files that name it; then prove
   that the clone's normalized manifest equals the source's. Two independent clones gave the same digest [S].
2. **One prepared core per work stream.** Parallel work streams never share a prepared core or write into another's;
   they clone from a read-only source and record which one [S].
3. **Run** the pinned environment's interpreter directly (`python -I -X pycache_prefix=<attempt> -m platformio`), never
   `uvx` and never the core's own `penv` PlatformIO.
4. **Confine** the build: offline, under a macOS sandbox profile that denies writes under the home directory except the
   attempt and the prepared core, denies writes to the checker's own copy, mounted volumes and disk devices, and denies
   opening serial devices. A project whose environment would run an upload target is refused before PlatformIO runs.
5. **Check after the build:** re-hash the checker snapshot, re-take all three manifests, and require a probe inside the
   SCons process and a census of every imported Python file to show the pinned interpreter and PlatformIO 6.2.0 ran.
   Only then are artefacts promoted. A `.DS_Store` written into the checkout or core during a build made two attempts
   fail closed, as intended [S].

## 4. The shared-environment event and what provenance records now

**What happened** [S, 2026-12-12; analysed 2026-12-13]. A cloned core's `penv/bin/pio` was run once. A cloned virtual
environment keeps the original's absolute shebangs, so the script started the *shared* core's `penv` interpreter and
its PlatformIO, pioarduino 6.2.1, which had been in that `penv` since the core's first build. It wrote 134 bytecode
files into the shared `penv`. Because the clone's `appstate.json` recorded `last_version` 6.2.0, the running 6.2.1 also
performed its one-time post-upgrade step on the clone, which reported an "upgrade".

**Why it matters** [V pioarduino/platformio-core `v6.2.1`]: `after_upgrade()` compares `last_version` with the running
version, clears the HTTP cache and calls `update_core_packages()` (`platformio/maintenance.py:95-120`), which updates
core packages and removes ones it considers unnecessary (`platformio/package/manager/core.py:52-61`). Run against a
shared core, that can change the toolchain under every later build.

**What it changed:** bytecode only; no package, platform, tool or `penv` distribution file in the shared core, which
still recorded 6.2.0 [S]. Every recorded Launcher build ran PlatformIO 6.2.0 from the outer environment, as the probe
and census show for the 2026-12-13 builds and as their reproduced digests support for the earlier ones [S; I for the
pre-probe builds].

**Recorded in provenance since:** the outer PlatformIO version and interpreter; the `penv` distributions and versions
(including the unused pioarduino 6.2.1); the core's full-content manifest, which also covers its `appstate.json` and so
its `last_version` [I]; both environments' `pyvenv.cfg` `home`, its real path and every symlink on the way; the
checker's interpreter and git version; and whether the build child ran in its own process group. **uv's minor-version link** (`cpython-3.13-…` → the newest installed 3.13 patch) is part of that
chain: a routine `uv python upgrade` retargets it, after which every build refuses until the environments are prepared
and pinned again. That refusal is intended [S].

## 5. Reproducibility rebuilds: what they did and did not prove

**Normalized digest.** The SHA-256 of the app image up to its checksum byte, with the 32-byte `app_elf_sha256` at 0xB0
zeroed after checking that it equals the ELF's SHA-256. Raw digests differ between directories because the ELF's DWARF
paths change that field and therefore the checksum and appended hash; the MeshCore builds measured the same 65-byte
effect ([reproducibility notes](../../research/meshcore-builds/README.md#reproducibility-of-the-optimized-build)). A
second check writes the old ELF's digest into the new image, recomputes the trailer and requires byte equality [S].

| Comparison (2026-12-13) | Relation | Result [S] |
|---|---|---|
| Integration tree `1b0ffbd` vs builds of 2026-12-10, 2026-12-11 (two tool versions), 2026-12-13 (first and final tools) | same tree | normalized digest `c7db5e2b…` equal; substitution byte-identical; bootloader and table identical |
| Managed `957f73a` vs earlier managed builds and vs the integration build | different tree | bootloader and table identical; app size deltas recorded |

Every earlier artefact was first checked against its record, and every record against a digest list taken before the
work began. Images were also checked against a format definition derived from the pinned esptool and table generator
(every recorded image checked passed: 84/84, later 90/90) and round-tripped through the pinned tools [S].

**Proved** [S/I]: the pinned toolchain is deterministic for this tree on this host, modulo the ELF digest field; the
2026-12-12 environment event and the tooling changes did not change the firmware; the image formats are the ones the
pinned toolchain writes. **Not proved:** equality with upstream's 3.1.0 release binary (not in the lab cache, not
compared); independence from the toolchain (a compromised toolchain reproduces just as well); behaviour on another
host or OS; anything about runtime behaviour on a device; a trust anchor for the 2026-12-10 to 12 records older than
the same-day digest list (their integrity before that rests on file times and stored copies).

## 6. Provenance records

Each build attempt writes one JSON record (`"version": 1`) with: source commit, tree and submodule gitlinks; the
libraries' and web header's content digests; the core, environment and interpreter manifest digests; the build tools'
own SHA-256; the environment facts in §4; a sandbox profile digest; `SHA256SUMS` of the artefacts; the normalized
digest; sizes, static RAM and app-slot headroom; and the format-check and oracle results. A runner writes the digest
list of a set of builds itself, exclusively, so later comparisons take the new side's digest from a list rather than
from the build's own claim. A test-harness run can never be promoted or compared as a build [S].

**Verified originals outside the cache.** The 151 downloads (about 801 MB) and the core's 4 archives were copied, with
their per-file SHA-256 list (size, URL, UTC time), into private persistent storage outside the disposable `.cache`
(978 MB), re-hashed on both sides (151/151 + 4/4), and re-verified on 2026-12-15. An offline script re-runs every
comparison against them in about 25 s. They are upstream binaries and stay out of Git [S].

## 7. Process hygiene for bounded host runs

**What went wrong** [S, 2026-12-13]. Three mutation runs on 2026-12-11 each timed out once on the same mutant, one that
removed a loop bound. The harness used `subprocess.run(['bash', 'run.sh', …], timeout=…)`; on timeout CPython kills
only the direct child (`Lib/subprocess.py:558-559`, `send_signal` → `os.kill(self.pid, sig)` `:2246` [V v3.13.18]).
The test binary that `run.sh` had started was re-parented and kept running, and `run.sh`'s `EXIT` trap never ran. The
three AddressSanitizer binaries ran for about two days at full CPU each, about 400 MB resident each.

**The fix, in two layers:**
- **A bounded runner** (private helper): starts the command as a new session leader; on timeout, on SIGTERM/SIGHUP to
  the runner, and after a normal exit when descendants remain, signals the whole process group (TERM, then KILL after a
  grace) and reports leftovers; exit 124 on timeout; a JSON summary on stderr. 8 synthetic tests and 7 of 7 targeted
  mutants detected; its first mutant run, made the old way, reproduced the orphaning [S].
- **A self-deadline in the tests** (Launcher fork draft PR #15, head `3bb5573`): each lifecycle test binary ends itself
  after `LC_DEADLINE_S` seconds (default 600, `0` off); `run.sh` maps that to 124, runs binaries in the background so
  its trap can stop them on TERM, INT or HUP, and keeps the first failing step's status (`test/host/lifecycle/run.sh`,
  `deadline.h` [V `3bb5573`]). Runner checks 6/6 (4 of 6 fail on the previous runner), a status matrix of 38 cases
  under bash 5.3 and 3.2, and 6 of 6 mutants detected [S].

**Rules that follow** [S]: run every build, test or mutant that might hang through the bounded runner; never nest it,
and never start `setsid`/`nohup` or a new session inside it (that group escapes the outer kill); afterwards check that
nothing started by the run is still running; never signal a process you did not start. **Limits:** a descendant that
starts its own session escapes the group kill, and a SIGKILL of the runner itself cannot be handled; the binaries'
own deadline covers the second case only for suites that have one.

## 8. Measured limitations

- **Integrity, not authenticity**, for every component (§2). No CI logs were read; no PEP 740 bundle and no PGP
  signature was verified by the lab itself.
- **The prebuilt libraries' sources are not established.** Their build ran in third-party CI from a branch head and
  reports a `-dirty` tree; the link from asset to CI run is a time correlation [I].
- **Heuristic checks:** the web header audit and the `idf_component.yml` equivalence (same token multiset) [I].
- **The probe and census are written by the build**, so they catch accidental drift, not a hostile build; the sandbox,
  the re-hashed checker and the post-build manifests are what such a build would have to defeat. Native tools are
  covered by the core's content pin only.
- **Sandbox scope:** reads are unrestricted, and writes outside the home directory (for example under `/private/tmp`)
  are allowed.
- **One host:** macOS on Apple silicon. Full suites took about 13 minutes under a load of about 30 on 16 cores; a timing
  flake could only produce a spurious mutant kill, and each kill's failing assertion was matched to its mutant [S].
- **Unresolved:** the cause of one bash job-control warning (`setpgid … Operation not permitted`) in one superseded
  build's stderr [?]; the build now records whether its child owns its process group.

## Provenance

| Item | Value |
|---|---|
| Date | 2026-12-15 (this note); work of 2026-12-10 to 2026-12-15 |
| Primary sources re-read 2026-12-15 | pioarduino/platformio-core `v6.2.1` → `a199436dde34ad9135f91226f5fe7d7de52a5391` (`maintenance.py`, `package/manager/core.py`, `__init__.py` `VERSION = (6, 2, 1)`); platformio/platformio-core `v6.2.0` tag (unsigned) → `9999a438566310060f78b4ee483e9b06182a208d`; CPython `v3.13.18` → `0d4bd512fc429e3d4eacdd113c975e161f21644d` (`Lib/subprocess.py`); ESP-IDF `v6.1.1` → `051e4c4eb20346e043cdd47bc388fde75ff8af63` (tag verified by GitHub); Launcher 3.1.0 `20f41f0d315fefc6903cc4016ef72d571f5f475b` (`support_files/prep_web_files.py`); Launcher fork `3bb557329c770e830d543828093afbbae578e3a2` (draft #15); release mutability of arduino-esp32 `4.0.0` and the libraries' `builds` release (GitHub API) |
| Builds described | Launcher fork `44431d79ae804454998b79d4098b4191363266e1` (integration) and `957f73af0e35e60d0d3b587c5787d4a78b205a99` (managed, draft #14) |
| Private records | build-provenance tooling and records (2026-12-13), upstream-integrity comparison (2026-12-13/14), process-hygiene investigation (2026-12-13/14), verified-archive copy (2026-12-14), integration checklist (2026-12-15) |
| Method | read-only `git` on local clones and GitHub API reads; nothing built, installed or run for this note |

**Limitations.** Every [S] figure comes from private records that were not re-run for this note; the component table
is a summary, not the per-file evidence. The private tooling is not in this repository, so its behaviour can't be
reproduced from here; promoting it is an owner decision. Results apply to one host and to the pinned versions above;
any new core, library or interpreter needs its own comparison.
