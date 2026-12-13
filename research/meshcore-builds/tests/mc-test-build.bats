#!/usr/bin/env bats
# mc-test-build.sh through its command line. A real build needs the lab's PlatformIO cache (about
# 2.5 GB), so build tests use a fake LAB_CACHE whose `pio` is tests/fixtures/pio: it writes a
# structurally valid ESP32-S3 app image (cardlab's test builders) and the log lines the script
# checks. Everything else is real: recipe validation and digests, input snapshots, git tree
# verification, integration from a fixture repository, pin checks, version stamping, cardlab's
# image and slot checks against the manifest's Launcher layout, and provenance.
# Needs bats >= 1.5, git >= 2.45, jq, and uv with Python 3.12 (or CARDLAB_PYTHON).

bats_require_minimum_version 1.5.0

setup_file() {
  # One interpreter for the script's cardlab calls and the stub's image fixture.
  if [ -z "${CARDLAB_PYTHON-}" ]; then
    CARDLAB_PYTHON=$(uv run --offline --no-project --python 3.12 python -c 'import sys; print(sys.executable)')
  fi
  export CARDLAB_PYTHON
}

setup() {
  SCRIPT="$BATS_TEST_DIRNAME/../mc-test-build.sh"
  RECIPES="$BATS_TEST_DIRNAME/../recipes"
  export STUB_FIXTURES="$BATS_TEST_DIRNAME/fixtures"
  export CARDLAB_TESTS="$BATS_TEST_DIRNAME/../../../tools/cardlab/tests"
  SRC="$BATS_TEST_TMPDIR/src.tar"
  : >"$SRC"
  EMPTY_CACHE="$BATS_TEST_TMPDIR/cache"
  mkdir -p "$EMPTY_CACHE"
  W="$BATS_TEST_TMPDIR/w"
  O="$BATS_TEST_TMPDIR/o"
  # Fixture repositories must not pick up the user's git configuration (signing, hooks, templates).
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  BASE_C=1111111111111111111111111111111111111111 BASE_T=2222222222222222222222222222222222222222
  P1_C=3333333333333333333333333333333333333333 P1_T=4444444444444444444444444444444444444444
  P2_C=5555555555555555555555555555555555555555 P2_T=6666666666666666666666666666666666666666
  RESULT_T=7777777777777777777777777777777777777777
  LIBDEPS_SHA=8888888888888888888888888888888888888888888888888888888888888888
  CONFLICTS='[]'
}

g() { git -c user.name=lab -c user.email=lab@example.invalid -c commit.gpgsign=false -c init.defaultBranch=main "$@"; }
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }

fixture_base() {
  FIX="$BATS_TEST_TMPDIR/fork"
  g init -q "$FIX"
  mkdir -p "$FIX/src"
  cat >"$FIX/platformio.ini" <<'EOF'
[env:cardputer_adv_lora1262]
build_flags =
  -D FW_VERSION='"0.5.0"'   ; bump before tagging a release
  -D FIRMWARE_VERSION='"cardputer-v0.5.0"'   ; reported to the phone app
EOF
  echo 'int main() { return 0; }' >"$FIX/src/main.cpp"
  printf 'MeshCore\nline two\nline three\n' >"$FIX/README.md"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m base
  BASE_C=$(g -C "$FIX" rev-parse HEAD) BASE_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
}

# A tiny fork: a base commit and two independent patch branches, merged cleanly into the result
# tree, exported with git archive as the source tar.
make_fixture() {
  fixture_base
  g -C "$FIX" checkout -q -b p1
  echo 'int p1;' >"$FIX/src/p1.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m p1
  P1_C=$(g -C "$FIX" rev-parse HEAD) P1_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" checkout -q -b p2 "$BASE_C"
  echo 'int p2;' >"$FIX/src/p2.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m p2
  P2_C=$(g -C "$FIX" rev-parse HEAD) P2_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" checkout -q -b combined "$P1_C"
  g -C "$FIX" merge -q --no-edit p2
  RESULT_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  TAR="$BATS_TEST_TMPDIR/source.tar"
  g -C "$FIX" archive --format=tar --mtime=@1796259925 "$RESULT_T" >"$TAR"
}

# As make_fixture, but both patches change README.md's second line, so the merge conflicts.
# The owner's resolution keeps both; RESOLUTION is its diff from patch 1, as the lab tracks it.
make_conflict_fixture() {
  fixture_base
  g -C "$FIX" checkout -q -b p1
  printf 'MeshCore\nline two (p1)\nline three\n' >"$FIX/README.md"
  echo 'int p1;' >"$FIX/src/p1.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m p1
  P1_C=$(g -C "$FIX" rev-parse HEAD) P1_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" checkout -q -b p2 "$BASE_C"
  printf 'MeshCore\nline two (p2)\nline three\n' >"$FIX/README.md"
  echo 'int p2;' >"$FIX/src/p2.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m p2
  P2_C=$(g -C "$FIX" rev-parse HEAD) P2_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" checkout -q -b combined "$P1_C"
  run g -C "$FIX" merge -q --no-edit p2
  [ "$status" -ne 0 ]
  printf 'MeshCore\nline two (p1, p2)\nline three\n' >"$FIX/README.md"
  g -C "$FIX" add -A && g -C "$FIX" commit -q --no-edit
  RESULT_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  RESOLUTION="$BATS_TEST_TMPDIR/resolution.patch"
  g -C "$FIX" diff "$P1_C" HEAD -- README.md >"$RESOLUTION"
  CONFLICTS='["README.md"]'
  TAR="$BATS_TEST_TMPDIR/source.tar"
  g -C "$FIX" archive --format=tar --mtime=@1796259925 "$RESULT_T" >"$TAR"
}

# The git tree id of a tar's contents.
tar_tree() {
  local d="$BATS_TEST_TMPDIR/tar-tree-$RANDOM"
  mkdir -p "$d/t"
  tar -xf "$1" -C "$d/t"
  g init -q --bare "$d/g"
  g -C "$d/t" --git-dir="$d/g" --work-tree="$d/t" add -A -f .
  g --git-dir="$d/g" write-tree
}

# Refs, objects and status of the fixture clone, to prove a command left it unchanged.
repo_state() {
  g -C "$FIX" for-each-ref
  g -C "$FIX" count-objects -v
  g -C "$FIX" status --porcelain
  g -C "$FIX" rev-parse HEAD
}

# A fake LAB_CACHE with the stub pio, package versions and a small seeded library set.
make_cache() {
  CACHE="$BATS_TEST_TMPDIR/cache-ok"
  local core="$CACHE/pio-core-meshcore"
  SEED="$CACHE/build/meshcore-fork/seed-libdeps"
  mkdir -p "$CACHE/pio-core/penv/bin" "$core/platforms/espressif32" "$SEED/MeshCore/src" "$SEED/Adafruit BusIO"
  cp "$BATS_TEST_DIRNAME/fixtures/pio" "$CACHE/pio-core/penv/bin/pio"
  chmod +x "$CACHE/pio-core/penv/bin/pio"
  pkg framework-arduinoespressif32 3.20017.241212+sha.dcc1105b
  pkg tool-esptoolpy 1.40501.0
  pkg tool-scons 4.41101.0
  pkg toolchain-riscv32-esp 8.4.0+2021r2-patch5
  pkg toolchain-xtensa-esp32s3 8.4.0+2021r2-patch5
  echo '{"name": "espressif32", "version": "6.11.0"}' >"$core/platforms/espressif32/platform.json"
  echo '{"name": "MeshCore"}' >"$SEED/MeshCore/library.json"
  echo '// mesh' >"$SEED/MeshCore/src/Mesh.h"
  echo '// busio' >"$SEED/Adafruit BusIO/Adafruit_I2CDevice.h"
  # The documented libdeps manifest digest (README), computed independently of the script.
  LIBDEPS_SHA=$(cd "$SEED" && find . -type f ! -name .DS_Store -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -d' ' -f1)
}
# stub_env: the stub's settings. mc-test-build.sh gives pio an allowlisted environment, so the
# stub reads them from stub.env: the fixed paths plus every STUB_* variable set for this run.
stub_env() {
  local v
  {
    printf 'export CARDLAB_PYTHON=%q STUB_FIXTURES=%q CARDLAB_TESTS=%q\n' "$CARDLAB_PYTHON" "$STUB_FIXTURES" "$CARDLAB_TESTS"
    for v in $(compgen -e | grep '^STUB_'); do printf 'export %s=%q\n' "$v" "${!v}"; done
  } >"$CACHE/pio-core/penv/bin/stub.env"
}
pkg() {
  mkdir -p "$CACHE/pio-core-meshcore/packages/$1"
  printf '{"name": "%s", "version": "%s"}\n' "$1" "$2" >"$CACHE/pio-core-meshcore/packages/$1/package.json"
}

# write_recipe FILE [JQ-FILTER]: the fixture recipe, pretty-printed, optionally modified.
write_recipe() {
  jq -n --arg bc "$BASE_C" --arg bt "$BASE_T" --arg p1c "$P1_C" --arg p1t "$P1_T" \
    --arg p2c "$P2_C" --arg p2t "$P2_T" --arg rt "$RESULT_T" --arg lib "$LIBDEPS_SHA" \
    --argjson conflicts "$CONFLICTS" '{
      format: "cardputer-lab/meshcore-build-recipe/1",
      name: "fixture",
      version_base: "0.5.0-lab.1",
      source: {
        base: {repository: "https://example.invalid/upstream", commit: $bc, tree: $bt},
        patches: [
          {name: "p1", repository: "https://example.invalid/fork", branch: "p1", commit: $p1c, tree: $p1t},
          {name: "p2", repository: "https://example.invalid/fork", branch: "p2", commit: $p2c, tree: $p2t}
        ],
        conflicts_resolved: $conflicts,
        tree: $rt
      },
      build: {
        env: "cardputer_adv_lora1262",
        source_date_epoch: "1796259925",
        flags: ["-D DATA_PARTITION='"'"'\"mcdata\"'"'"'", "-ffile-prefix-map=@TREE@=."]
      },
      pins: {
        platformio_core: "6.2.0.post1",
        platform: {name: "espressif32", version: "6.11.0"},
        packages: {
          "framework-arduinoespressif32": "3.20017.241212+sha.dcc1105b",
          "tool-esptoolpy": "1.40501.0",
          "tool-scons": "4.41101.0",
          "toolchain-riscv32-esp": "8.4.0+2021r2-patch5",
          "toolchain-xtensa-esp32s3": "8.4.0+2021r2-patch5"
        },
        libdeps_sha256: $lib
      }
    }' | jq "${2:-.}" >"$1"
}

digest_of() { jq -jSc . "$1" | shasum -a 256 | cut -d' ' -f1; }

build() {
  stub_env
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O" "$@"
}
legacy() {
  stub_env
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --source "$TAR" --epoch 1796259925 --work "$W" --out "$O" "$@"
}
integrate() { run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --repo "$FIX" --integrate "$BATS_TEST_TMPDIR/int.tar" "$@"; }

# ---------------------------------------------------------------- arguments (all modes)

@test "--help prints usage on stdout and exits 0" {
  run --separate-stderr "$SCRIPT" --help
  [ "$status" -eq 0 ]
  [[ "$output" == Usage:* ]]
}

@test "missing required options is a usage error" {
  run "$SCRIPT" --source "$SRC"
  [ "$status" -eq 2 ]
}

@test "an unknown argument is a usage error" {
  run "$SCRIPT" --bogus
  [ "$status" -eq 2 ]
}

@test "a non-numeric epoch is a usage error" {
  run "$SCRIPT" --source "$SRC" --epoch soon --work "$W" --out "$O"
  [ "$status" -eq 2 ]
}

@test "a relative work directory is a usage error" {
  run "$SCRIPT" --source "$SRC" --epoch 1 --work relative/w --out "$O"
  [ "$status" -eq 2 ]
}

@test "an existing output directory is refused" {
  mkdir -p "$O"
  run "$SCRIPT" --source "$SRC" --epoch 1 --work "$W" --out "$O"
  [ "$status" -eq 2 ]
}

@test "a non-empty work directory is refused" {
  mkdir -p "$W" && : >"$W/leftover"
  run "$SCRIPT" --source "$SRC" --epoch 1 --work "$W" --out "$O"
  [ "$status" -eq 2 ]
}

@test "a missing cache exits 3 before creating anything" {
  LAB_CACHE="$EMPTY_CACHE" run "$SCRIPT" --source "$SRC" --epoch 1 --work "$W" --out "$O"
  [ "$status" -eq 3 ]
  [ ! -e "$O" ]
  [ ! -e "$W" ]
}

@test "--recipe with --epoch or --flags is a usage error" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$SRC" --epoch 1 --work "$W" --out "$O"
  [ "$status" -eq 2 ]
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$SRC" --flags -Os --work "$W" --out "$O"
  [ "$status" -eq 2 ]
}

@test "--describe needs --recipe and takes no build options" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  run "$SCRIPT" --describe
  [ "$status" -eq 2 ]
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe --out "$O"
  [ "$status" -eq 2 ]
}

@test "--integrate needs --recipe and --repo, and no build options" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  mkdir -p "$BATS_TEST_TMPDIR/repo"
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --integrate "$BATS_TEST_TMPDIR/int.tar"
  [ "$status" -eq 2 ]
  run "$SCRIPT" --repo "$BATS_TEST_TMPDIR/repo" --integrate "$BATS_TEST_TMPDIR/int.tar"
  [ "$status" -eq 2 ]
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --repo "$BATS_TEST_TMPDIR/repo" --integrate "$BATS_TEST_TMPDIR/int.tar" --out "$O"
  [ "$status" -eq 2 ]
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$SRC" --work "$W" --out "$O" --resolution "$SRC"
  [ "$status" -eq 2 ]
  : >"$BATS_TEST_TMPDIR/int.tar"
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --repo "$BATS_TEST_TMPDIR/repo" --integrate "$BATS_TEST_TMPDIR/int.tar"
  [ "$status" -eq 2 ]
}

# ---------------------------------------------------------------- recipe digest and version

@test "--describe gives the canonical digest and the lab version" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe
  [ "$status" -eq 0 ]
  d=$(digest_of "$BATS_TEST_TMPDIR/r.json")
  [ "$(jq -r .version <<<"$output")" = 1 ]
  [ "$(jq -r .recipe_sha256 <<<"$output")" = "$d" ]
  [ "$(jq -r .firmware_version <<<"$output")" = "0.5.0-lab.1+${d:0:8}" ]
  [ "$(jq -r .source_tree <<<"$output")" = "$RESULT_T" ]
  [ "$(jq -r .inputs_verified <<<"$output")" = false ]
  [ "$(jq -r .integration_verified <<<"$output")" = false ]
}

@test "the digest ignores formatting and key order" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  jq -c '{pins, build, source, version_base, name, format}' "$BATS_TEST_TMPDIR/r.json" >"$BATS_TEST_TMPDIR/r2.json"
  run -1 cmp -s "$BATS_TEST_TMPDIR/r.json" "$BATS_TEST_TMPDIR/r2.json"
  a=$("$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe | jq -r .recipe_sha256)
  b=$("$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r2.json" --describe | jq -r .recipe_sha256)
  [[ "$a" =~ ^[0-9a-f]{64}$ ]]
  [ "$a" = "$b" ]
}

@test "the digest changes with a flag, the patch order or the version base" {
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  a=$("$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe | jq -r .recipe_sha256)
  write_recipe "$BATS_TEST_TMPDIR/f.json" '.build.flags += ["-fno-exceptions"]'
  write_recipe "$BATS_TEST_TMPDIR/p.json" '.source.patches |= reverse'
  write_recipe "$BATS_TEST_TMPDIR/v.json" '.version_base = "0.5.0-lab.2"'
  for f in f p v; do
    b=$("$SCRIPT" --recipe "$BATS_TEST_TMPDIR/$f.json" --describe | jq -r .recipe_sha256)
    [ -n "$b" ]
    [ "$a" != "$b" ]
  done
}

@test "an invalid recipe is a usage error" {
  cases=(
    '.format = "other/1"'
    'del(.source.tree)'
    '.build.source_date_epoch = 1796259925'
    '.name = "Fixture Recipe"'
    '.version_base = "0.5.0"'
    '.version_base = "0.5.0-lab.1+abc"'
    '.extra = "x"'
    '.source.patches[0].tree = "abc"'
    '.pins.packages["../escape"] = "1"'
    '.build.env = "../env"'
    '.build.flags += ["-D FW_VERSION=x"]'
    '.build.flags += ["-D FIRMWARE_VERSION=x"]'
    '.source.base.repository = "café"'
    '.pins.libdeps_sha256 = "short"'
    'del(.pins.packages["tool-scons"])'
    'del(.pins.packages["framework-arduinoespressif32"])'
  )
  for c in "${cases[@]}"; do
    write_recipe "$BATS_TEST_TMPDIR/r.json" "$c"
    run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe
    [ "$status" -eq 2 ] || {
      echo "accepted: $c"
      return 1
    }
  done
  echo 'not json' >"$BATS_TEST_TMPDIR/r.json"
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe
  [ "$status" -eq 2 ]
}

@test "a recipe with no patches is valid" {
  write_recipe "$BATS_TEST_TMPDIR/r.json" '.source.patches = [] | .build.flags = []'
  run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe
  [ "$status" -eq 0 ]
}

@test "the published recipes give the versions in the README" {
  run --separate-stderr "$SCRIPT" --recipe "$RECIPES/combined-opt.json" --describe
  [ "$status" -eq 0 ]
  [ "$(jq -r .firmware_version <<<"$output")" = "0.5.0-lab.1+8f9fc03b" ]
  [ "$(jq -r .recipe_sha256 <<<"$output")" = "8f9fc03b21d5feacab1bba7f7dd07b19a6a1c0e7a6960640c2b6073c21c83b94" ]
  run --separate-stderr "$SCRIPT" --recipe "$RECIPES/combined.json" --describe
  [ "$status" -eq 0 ]
  [ "$(jq -r .firmware_version <<<"$output")" = "0.5.0-lab.1+12750f77" ]
  [ "$(jq -r .recipe_sha256 <<<"$output")" = "12750f771480ee1294e80fa0878a79dd5814d3e873c96a51e267d113f6b8cce3" ]
  run --separate-stderr "$SCRIPT" --recipe "$RECIPES/combined-opt-2.json" --describe
  [ "$status" -eq 0 ]
  [ "$(jq -r .firmware_version <<<"$output")" = "0.5.0-lab.2+253aacb5" ]
  [ "$(jq -r .recipe_sha256 <<<"$output")" = "253aacb5ce87dea0d95147baa7f434172b1de55970f9c641eea1636d23dacd55" ]
  run --separate-stderr "$SCRIPT" --recipe "$RECIPES/combined-opt-82.json" --describe
  [ "$status" -eq 0 ]
  [ "$(jq -r .firmware_version <<<"$output")" = "0.5.0-lab.3+da2576c3" ]
  [ "$(jq -r .recipe_sha256 <<<"$output")" = "da2576c3e819eb4441f8782d824ffed7edca83f7a57e2438989f9e1f0c1abb44" ]
  # Every published version fits Settings' Firmware row ("v" + at most 20 characters): no length warning.
  for r in "$RECIPES"/*.json; do
    run --separate-stderr "$SCRIPT" --recipe "$r" --describe
    [ "$status" -eq 0 ]
    [ "${#stderr}" -eq 0 ]
    v=$(jq -r .firmware_version <<<"$output")
    [ "${#v}" -le 20 ]
  done
}

# ---------------------------------------------------------------- inputs in a repository

@test "--repo verifies the base and patch trees and ancestry" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe --repo "$FIX"
  [ "$status" -eq 0 ]
  [ "$(jq -r .inputs_verified <<<"$output")" = true ]
  [ "$(jq -r .integration_verified <<<"$output")" = true ]
}

@test "--repo refuses a wrong tree, an unknown commit, a foreign base and stacked patches" {
  make_fixture
  g -C "$FIX" checkout -q --orphan other
  g -C "$FIX" commit -q -m other
  OTHER_C=$(g -C "$FIX" rev-parse HEAD) OTHER_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" checkout -q -b stacked "$P1_C"
  echo 'int s;' >"$FIX/src/s.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m stacked
  S_C=$(g -C "$FIX" rev-parse HEAD) S_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  cases=(
    ".source.patches[1].tree = \"$P1_T\""
    ".source.base.tree = \"$P1_T\""
    '.source.patches[0].commit = "9999999999999999999999999999999999999999"'
    ".source.patches[1].commit = \"$OTHER_C\" | .source.patches[1].tree = \"$OTHER_T\""
    ".source.patches[1].commit = \"$S_C\" | .source.patches[1].tree = \"$S_T\""
  )
  for c in "${cases[@]}"; do
    write_recipe "$BATS_TEST_TMPDIR/r.json" "$c"
    run "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe --repo "$FIX"
    [ "$status" -eq 1 ] || {
      echo "accepted: $c (status $status)"
      return 1
    }
  done
}

@test "--repo names a commit that is missing from the clone" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json" '.source.patches[0].commit = "9999999999999999999999999999999999999999"'
  run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe --repo "$FIX"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"9999999999999999999999999999999999999999 is not in"* ]]
}

# ---------------------------------------------------------------- integration (R61.3)

@test "--integrate rebuilds a clean merge from the clone and leaves the clone unchanged" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  before=$(repo_state)
  integrate
  [ "$status" -eq 0 ]
  [ "$(tar_tree "$BATS_TEST_TMPDIR/int.tar")" = "$RESULT_T" ]
  cmp -s "$TAR" "$BATS_TEST_TMPDIR/int.tar"
  [ "$(jq -r .source_tree <<<"$output")" = "$RESULT_T" ]
  [ "$(jq -r .tar_sha256 <<<"$output")" = "$(sha "$BATS_TEST_TMPDIR/int.tar")" ]
  [ "$(jq -r .resolution <<<"$output")" = null ]
  [ "$(repo_state)" = "$before" ]
}

@test "--integrate applies the tracked conflict resolution and reproduces the resolved tree" {
  make_conflict_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  before=$(repo_state)
  integrate --resolution "$RESOLUTION"
  [ "$status" -eq 0 ]
  [ "$(tar_tree "$BATS_TEST_TMPDIR/int.tar")" = "$RESULT_T" ]
  [ "$(jq -r .resolution.sha256 <<<"$output")" = "$(sha "$RESOLUTION")" ]
  [ "$(jq -c .conflicts_resolved <<<"$output")" = '["README.md"]' ]
  [ "$(repo_state)" = "$before" ]
}

@test "--integrate refuses a resolution that gives another tree" {
  make_conflict_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  sed 's/line two (p1, p2)/line two (p2, p1)/' "$RESOLUTION" >"$BATS_TEST_TMPDIR/wrong.patch"
  integrate --resolution "$BATS_TEST_TMPDIR/wrong.patch"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"the recipe needs $RESULT_T"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/int.tar" ]
}

@test "--integrate refuses unlisted conflicts, listed non-conflicts and a missing resolution" {
  make_conflict_fixture
  CONFLICTS='[]'
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  integrate --resolution "$RESOLUTION"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"conflicts in README.md, which the recipe does not list"* ]]
  CONFLICTS='["README.md", "src/main.cpp"]'
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  integrate --resolution "$RESOLUTION"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"src/main.cpp"* ]]
  CONFLICTS='["README.md"]'
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  integrate
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"no conflict resolution at "*"resolutions/$RESULT_T.patch"* ]]
  integrate --resolution "$BATS_TEST_TMPDIR/no-such.patch"
  [ "$status" -eq 2 ]
  [ ! -e "$BATS_TEST_TMPDIR/int.tar" ]
}

@test "--integrate refuses a resolution for a recipe without conflicts" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  : >"$BATS_TEST_TMPDIR/empty.patch"
  integrate --resolution "$BATS_TEST_TMPDIR/empty.patch"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"no resolution applies"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/int.tar" ]
}

@test "--integrate refuses a resolution that touches a file outside conflicts_resolved" {
  make_conflict_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  {
    cat "$RESOLUTION"
    g -C "$FIX" diff "$BASE_C" "$P1_C" -- src/p1.cpp | sed 's/int p1;/int p1x;/'
  } >"$BATS_TEST_TMPDIR/extra.patch"
  integrate --resolution "$BATS_TEST_TMPDIR/extra.patch"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"touches src/p1.cpp, which is not in conflicts_resolved"* ]]
}

@test "the published recipes have tracked resolutions for exactly their conflicted files" {
  for r in "$RECIPES"/*.json; do
    tree=$(jq -r .source.tree "$r")
    want=$(jq -r '.source.conflicts_resolved[]' "$r" | LC_ALL=C sort)
    patch="$BATS_TEST_DIRNAME/../resolutions/$tree.patch"
    if [ -z "$want" ]; then continue; fi
    [ -f "$patch" ]
    # From outside any repository: inside one, git apply ignores paths outside the current directory.
    got=$(cd "$BATS_TEST_TMPDIR" && git apply --numstat "$patch" | cut -f3 | LC_ALL=C sort)
    [ "$got" = "$want" ]
  done
}

# ---------------------------------------------------------------- recipe builds (stub cache)

@test "a recipe build snapshots its inputs, checks them, stamps the version and writes provenance" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  d=$(digest_of "$BATS_TEST_TMPDIR/r.json")
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build --repo "$FIX"
  [ "$status" -eq 0 ]
  info="$O/build-info.json"
  [ "$output" = "$(cat "$info")" ]
  [ "$(jq -r .version "$info")" = 1 ]
  [ "$(jq -r .mode "$info")" = recipe ]
  [ "$(jq -r .deployment_candidate "$info")" = true ]
  [ "$(jq -r .recipe.sha256 "$info")" = "$d" ]
  [ "$(jq -r .firmware_version "$info")" = "0.5.0-lab.1+${d:0:8}" ]
  [ "$(jq -r .app_reported_version "$info")" = cardputer-v0.5.0 ]
  # The inputs consumed: snapshots taken at the start, retained and hashed, unchanged at the end.
  [ "$(jq -r .inputs.recipe.sha256 "$info")" = "$(sha "$BATS_TEST_TMPDIR/r.json")" ]
  [ "$(jq -r .inputs.source_tar.sha256 "$info")" = "$(sha "$TAR")" ]
  [ "$(jq -r .inputs.snapshot_unchanged "$info")" = true ]
  [ "$(jq -r .inputs.recipe.origin_unchanged "$info")" = true ]
  [ "$(jq -r .inputs.source_tar.origin_unchanged "$info")" = true ]
  cmp -s "$BATS_TEST_TMPDIR/r.json" "$O/recipe.json"
  cmp -s "$TAR" "$O/source.tar"
  [ "$(sha "$O/recipe.canonical.json")" = "$d" ]
  [ "$(jq -r .source.tree_verified "$info")" = "$RESULT_T" ]
  [ "$(jq -r .source.tree_after_build "$info")" = "$RESULT_T" ]
  [ "$(jq -r .source.inputs_verified "$info")" = true ]
  [ "$(jq -r .source.integration_verified "$info")" = true ]
  [ "$(jq -r .source.resolution "$info")" = null ]
  [ "$(jq -r .libdeps.manifest_sha256 "$info")" = "$LIBDEPS_SHA" ]
  [ "$(jq -r .libdeps.unchanged_after_build "$info")" = true ]
  [ "$(jq -r .tooling.script_sha256 "$info")" = "$(sha "$SCRIPT")" ]
  [ "$(jq -r .tooling.synthetic_prewrite_sha256 "$info")" = "$(sha "$BATS_TEST_DIRNAME/../synthetic-prewrite.py")" ]
  [ "$(jq -r .tooling.manifest_sha256 "$info")" = "$(sha "$BATS_TEST_DIRNAME/../../../manifests/firmware.toml")" ]
  [[ "$(jq -r .tooling.cardlab_python "$info")" == 3.* ]]
  [ "$(jq -c '.build_environment | index("PLATFORMIO_BUILD_FLAGS") != null' "$info")" = true ]
  [ "$(jq -r '.toolchain.pins.packages["toolchain-xtensa-esp32s3"]' "$info")" = 8.4.0+2021r2-patch5 ]
  [ "$(jq -c .toolchain.checked_by_package_json_only "$info")" = '["tool-scons"]' ]
  [ "$(jq -r '.toolchain.checked_in_build_log | index("framework-arduinoespressif32") != null' "$info")" = true ]
  # Slot capacity and structure, from cardlab slot plan against the manifest's Launcher layout.
  size=$(wc -c <"$O/firmware.bin" | tr -d ' ')
  [ "$(jq -r .slot.layout "$info")" = launcher-3.0.0-resident ]
  [ "$(jq -r .slot.label "$info")" = meshco ]
  [ "$(jq -r .slot.offset "$info")" -eq $((0x170000)) ]
  [ "$(jq -r .slot.size "$info")" -eq $((0x170000)) ]
  [ "$(jq -r .slot.free_bytes "$info")" -eq $((0x170000 - size)) ]
  [ "$(jq -r .slot.erase_bytes "$info")" -eq $(((size + 4095) / 4096 * 4096)) ]
  [ "$(jq -r .free_in_meshco_slot "$info")" -eq $((0x170000 - size)) ]
  [ "$(jq -r .image.chip_id "$info")" = 9 ]
  [ "$(jq -r .passed "$O/slot-plan.json")" = true ]
  [ "$(jq -r '[.checks[].name] | index("artifact_is_one_image") != null' "$O/slot-plan.json")" = true ]
  [ "$(jq -r '.artifacts["firmware.bin"].sha256' "$info")" = "$(sha "$O/firmware.bin")" ]
  (cd "$O" && shasum -a 256 -c SHA256SUMS >/dev/null)
  for f in recipe.canonical.json build-info.json source.tar slot-plan.json; do grep -q "  $f\$" "$O/SHA256SUMS"; done
  # The recipe flags with tokens resolved, then the stamp, last, so it overrides platformio.ini.
  # @TREE@ is the tree's physical path, the one the compiler sees (on macOS /var is a symlink).
  tree=$(cd "$W/tree" && pwd -P)
  [ "$(cat "$BATS_TEST_TMPDIR/flags")" = "-D DATA_PARTITION='\"mcdata\"' -ffile-prefix-map=$tree=. -D FW_VERSION='\"0.5.0-lab.1+${d:0:8}\"'" ]
  LC_ALL=C grep -a -q -F "MeshCore Cardputer v0.5.0-lab.1+${d:0:8}" "$O/firmware.bin"
  [[ "$stderr" == *"free"* ]]
  [ ! -e "$W/source.git" ]
}

@test "a source tar that is not the recipe's tree is refused before building" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json" ".source.tree = \"$P1_T\""
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"tree"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
  [ ! -e "$O" ]
}

@test "a source tar with .git entries is refused before building" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  mkdir -p "$BATS_TEST_TMPDIR/x/src/.git"
  tar -xf "$TAR" -C "$BATS_TEST_TMPDIR/x"
  echo 'ref: refs/heads/main' >"$BATS_TEST_TMPDIR/x/src/.git/HEAD"
  (cd "$BATS_TEST_TMPDIR/x" && tar -cf "$TAR" .)
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *".git"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
  [ ! -e "$O" ]
}

@test "a pin mismatch exits 3 before creating anything" {
  make_fixture
  make_cache
  for c in '.pins.packages["tool-scons"] = "4.0.0"' '.pins.platform.version = "6.10.0"' \
    '.pins.platformio_core = "6.1.0"' '.pins.libdeps_sha256 = "0000000000000000000000000000000000000000000000000000000000000000"' \
    '.pins.packages["toolchain-missing"] = "1.0.0"'; do
    write_recipe "$BATS_TEST_TMPDIR/r.json" "$c"
    build
    [ "$status" -eq 3 ] || {
      echo "accepted: $c (status $status)"
      return 1
    }
    [ ! -e "$O" ]
    [ ! -e "$W" ]
  done
}

@test "a symlink or special file in the seeded libraries exits 3 before creating anything" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  ln -s Mesh.h "$SEED/MeshCore/src/Link.h"
  build
  [ "$status" -eq 3 ]
  [[ "$stderr" == *"Link.h"* ]]
  [ ! -e "$O" ]
  [ ! -e "$W" ]
  rm "$SEED/MeshCore/src/Link.h"
  mkfifo "$SEED/MeshCore/src/fifo"
  build
  [ "$status" -eq 3 ]
  [[ "$stderr" == *"fifo"* ]]
}

@test "a build that reports an unpinned package version fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_TOOLCHAIN_VERSION=8.4.0+2021r2-patch6 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"toolchain-xtensa-esp32s3"* ]]
}

@test "a build log that omits a pinned package fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_DROP_PACKAGE=tool-esptoolpy build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"tool-esptoolpy"* ]]
  [ ! -e "$O/firmware.bin" ]
}

@test "a build log without packages fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_NO_PACKAGES=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"no packages"* ]]
}

@test "a build whose platform version differs from the pin fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_PLATFORM_VERSION=6.10.0 build
  [ "$status" -eq 1 ]
}

@test "an image without the stamped version fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_IGNORE_VERSION=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"does not contain the stamped version"* ]]
}

@test "an image that still holds the stock splash string fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_STOCK_SPLASH_TOO=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"still contains"* ]]
}

@test "an image without the app-reported version fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_NO_APP_VERSION=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"cardputer-v0.5.0"* ]]
}

@test "a structurally invalid image fails the named cardlab check and leaves no image" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  cases=(
    "STUB_BAD_CHECKSUM artifact_valid"
    "STUB_BAD_HASH artifact_valid"
    "STUB_BAD_SEGMENT artifact_is_esp_image"
    "STUB_TRAILING artifact_is_one_image"
    "STUB_WRONG_CHIP artifact_chip_esp32s3"
    "STUB_NO_APP_DESC artifact_is_app"
  )
  for c in "${cases[@]}"; do
    k=${c% *} check=${c#* }
    rm -rf "$W" "$O"
    export "$k=1"
    build
    unset "$k"
    [ "$status" -eq 1 ] || {
      echo "accepted: $k (status $status)"
      return 1
    }
    [[ "$stderr" == *"$check"* ]] || {
      echo "$k: expected $check in: $stderr"
      return 1
    }
    [ ! -e "$O/firmware.bin" ]
  done
}

@test "an otherwise valid image larger than the meshco slot fails the slot check" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_OVERSIZE=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"artifact_fits_slot"* ]]
  # Only the size checks fail: the image is otherwise valid.
  [ "$(jq -c '[.checks[] | select(.passed | not) | .name]' "$W/slot-plan.json")" = '["artifact_fits_slot","erase_range_inside_target","erase_range_clear_of_protected_regions"]' ]
  [ ! -e "$O/firmware.bin" ]
}

@test "a version base not derived from the tree's version is refused before building" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json" '.version_base = "0.6.0-lab.1"'
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build
  [ "$status" -eq 1 ]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
}

@test "a failed recipe build exits 1" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_PIO_FAIL=1 build
  [ "$status" -eq 1 ]
}

@test "a recipe build reproduces from a second work directory" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  build
  [ "$status" -eq 0 ]
  W2="$BATS_TEST_TMPDIR/a-longer-second-path/w" O2="$BATS_TEST_TMPDIR/o2"
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W2" --out "$O2"
  [ "$status" -eq 0 ]
  cmp -s "$O/firmware.bin" "$O2/firmware.bin"
  # Without the prefix map, the stub (like the compiler) keeps the build path, so the images differ:
  # the comparison above can detect a path leak.
  write_recipe "$BATS_TEST_TMPDIR/r.json" '.build.flags = ["-D DATA_PARTITION='"'"'\"mcdata\"'"'"'"]'
  rm -rf "$W" "$O" "$W2" "$O2"
  build
  [ "$status" -eq 0 ]
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W2" --out "$O2"
  [ "$status" -eq 0 ]
  run -1 cmp -s "$O/firmware.bin" "$O2/firmware.bin"
}

@test "a build uses the inputs snapshotted at its start, even if the originals change" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  tar_sha=$(sha "$TAR") recipe_sha=$(sha "$BATS_TEST_TMPDIR/r.json")
  cp "$TAR" "$BATS_TEST_TMPDIR/tar.orig"
  STUB_DURING_BUILD="printf junk >>'$TAR'; printf ' ' >>'$BATS_TEST_TMPDIR/r.json'" build
  [ "$status" -eq 0 ]
  [ "$(jq -r .inputs.source_tar.sha256 "$O/build-info.json")" = "$tar_sha" ]
  [ "$(jq -r .inputs.recipe.sha256 "$O/build-info.json")" = "$recipe_sha" ]
  [ "$(jq -r .inputs.source_tar.origin_unchanged "$O/build-info.json")" = false ]
  [ "$(jq -r .inputs.recipe.origin_unchanged "$O/build-info.json")" = false ]
  cmp -s "$BATS_TEST_TMPDIR/tar.orig" "$O/source.tar"
  [[ "$stderr" == *"changed during the build"* ]]
}

@test "a source tar replaced after the snapshot does not reach the build" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  cp "$TAR" "$BATS_TEST_TMPDIR/tar.orig"
  g -C "$FIX" archive --format=tar "$P1_C" >"$BATS_TEST_TMPDIR/other.tar"
  # Runs during the pin check, after the snapshot and before the tree is unpacked and verified.
  STUB_ON_VERSION="cp '$BATS_TEST_TMPDIR/other.tar' '$TAR'" build
  [ "$status" -eq 0 ]
  [ "$(jq -r .source.tree_verified "$O/build-info.json")" = "$RESULT_T" ]
  [ "$(jq -r .inputs.source_tar.origin_unchanged "$O/build-info.json")" = false ]
  cmp -s "$BATS_TEST_TMPDIR/tar.orig" "$O/source.tar"
}

@test "a change to an input snapshot during the build fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_DURING_BUILD="printf junk >>'$W/inputs/source.tar'" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"source snapshot changed"* ]]
  [ ! -e "$O/firmware.bin" ]
  rm -rf "$W" "$O"
  STUB_DURING_BUILD="printf ' ' >>'$W/inputs/recipe.json'" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"recipe snapshot changed"* ]]
  [ ! -e "$O/firmware.bin" ]
}

@test "a change to the source tree during the build fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_DURING_BUILD="echo '// changed' >>src/main.cpp" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"source tree changed"* ]]
  [ ! -e "$O/firmware.bin" ]
}

@test "a recipe build without --repo is not a deployment candidate" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  build
  [ "$status" -eq 0 ]
  [ "$(jq -r .deployment_candidate "$O/build-info.json")" = false ]
  [ "$(jq -r .source.inputs_verified "$O/build-info.json")" = false ]
  [ "$(jq -r .source.integration_verified "$O/build-info.json")" = false ]
  [[ "$stderr" == *"not a deployment candidate"* ]]
}

@test "a deployment-candidate build reconstructs its tree from the commits and the resolution" {
  make_conflict_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  build --repo "$FIX" --resolution "$RESOLUTION"
  [ "$status" -eq 0 ]
  [ "$(jq -r .deployment_candidate "$O/build-info.json")" = true ]
  [ "$(jq -r .source.integration_verified "$O/build-info.json")" = true ]
  [ "$(jq -r .source.resolution.sha256 "$O/build-info.json")" = "$(sha "$RESOLUTION")" ]
  [ "$(jq -r .source.tree_verified "$O/build-info.json")" = "$RESULT_T" ]
}

@test "a recipe tree that the commits do not produce is refused for a deployment candidate" {
  make_fixture
  make_cache
  # The tar and the recipe agree on a tree, and the commits check out, but merging the commits
  # does not give that tree: only patch 1's tree is supplied.
  g -C "$FIX" archive --format=tar --mtime=@1796259925 "$P1_T" >"$TAR"
  write_recipe "$BATS_TEST_TMPDIR/r.json" ".source.tree = \"$P1_T\""
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build --repo "$FIX"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"the integration gives tree $RESULT_T; the recipe needs $P1_T"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
  [ ! -e "$O" ]
  # Without --repo the same build runs, at the lower verification level only.
  build
  [ "$status" -eq 0 ]
  [ "$(jq -r .deployment_candidate "$O/build-info.json")" = false ]
  [ "$(jq -r .source.integration_verified "$O/build-info.json")" = false ]
  [ "$(jq -r .source.tree_verified "$O/build-info.json")" = "$P1_T" ]
}

@test "a wrong conflict resolution refuses a deployment-candidate build" {
  make_conflict_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  sed 's/line two (p1, p2)/line two (p2, p1)/' "$RESOLUTION" >"$BATS_TEST_TMPDIR/wrong.patch"
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build --repo "$FIX" --resolution "$BATS_TEST_TMPDIR/wrong.patch"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"the recipe needs $RESULT_T"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
}

@test "a symlink in the source tree is refused before building" {
  make_fixture
  make_cache
  g -C "$FIX" checkout -q combined
  ln -s main.cpp "$FIX/src/link.cpp"
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m link
  RESULT_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
  g -C "$FIX" archive --format=tar --mtime=@1796259925 "$RESULT_T" >"$TAR"
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"link.cpp"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
}

@test "a package line outside the PACKAGES block does not count" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_DROP_PACKAGE=tool-esptoolpy STUB_LATE_PACKAGE="tool-esptoolpy @ 1.40501.0" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"does not report the pinned package tool-esptoolpy"* ]]
}

@test "pio gets only the allowlisted environment" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_ENV_MARKER="$BATS_TEST_TMPDIR/env" NO_PROXY='*' no_proxy='*' PLATFORMIO_LIBDEPS_DIR=/elsewhere \
    PLATFORMIO_EXTRA_SCRIPTS=/evil.py CPATH=/evil PYTHONPATH=/evil build --repo "$FIX"
  [ "$status" -eq 0 ]
  for v in NO_PROXY no_proxy PLATFORMIO_LIBDEPS_DIR PLATFORMIO_EXTRA_SCRIPTS CPATH PYTHONPATH; do
    run -1 grep -q "^$v=" "$BATS_TEST_TMPDIR/env"
  done
  grep -q '^HTTPS_PROXY=http://127.0.0.1:9$' "$BATS_TEST_TMPDIR/env"
  grep -q '^SOURCE_DATE_EPOCH=1796259925$' "$BATS_TEST_TMPDIR/env"
  run -1 jq -e '.build_environment | index("NO_PROXY")' "$O/build-info.json"
}

@test "the user's git configuration changes neither the integration nor the tree check" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  integrate
  [ "$status" -eq 0 ]
  clean=$(sha "$BATS_TEST_TMPDIR/int.tar")
  rm "$BATS_TEST_TMPDIR/int.tar"
  printf '[tar]\n\tumask = 0022\n[core]\n\tautocrlf = true\n' >"$BATS_TEST_TMPDIR/hostile.gitconfig"
  GIT_CONFIG_GLOBAL="$BATS_TEST_TMPDIR/hostile.gitconfig" GIT_CONFIG_PARAMETERS="'tar.umask'='0022' 'core.autocrlf'='true'" integrate
  [ "$status" -eq 0 ]
  [ "$(sha "$BATS_TEST_TMPDIR/int.tar")" = "$clean" ]
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # An attributes file and a clean filter, injected the way `git -c` passes them on, would rewrite
  # every blob that git add stores, and so the tree id.
  echo '* filter=evil' >"$BATS_TEST_TMPDIR/attributes"
  GIT_CONFIG_GLOBAL="$BATS_TEST_TMPDIR/hostile.gitconfig" \
    GIT_CONFIG_PARAMETERS="'core.attributesFile'='$BATS_TEST_TMPDIR/attributes' 'filter.evil.clean'='tr a-z A-Z'" build --repo "$FIX"
  [ "$status" -eq 0 ]
  [ "$(jq -r .source.tree_verified "$O/build-info.json")" = "$RESULT_T" ]
}

@test "--integrate needs git 2.45 or later" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  mkdir -p "$BATS_TEST_TMPDIR/oldgit"
  real=$(command -v git)
  printf '#!/usr/bin/env bash\nif [ "$1" = --version ]; then echo "git version 2.44.2"; exit 0; fi\nexec %q "$@"\n' "$real" >"$BATS_TEST_TMPDIR/oldgit/git"
  chmod +x "$BATS_TEST_TMPDIR/oldgit/git"
  PATH="$BATS_TEST_TMPDIR/oldgit:$PATH" integrate
  [ "$status" -eq 3 ]
  [[ "$stderr" == *"git 2.45 or later"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/int.tar" ]
}

@test "a change to the seeded library copy during the build fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_DURING_BUILD="echo '#define EVIL 1' >>.pio/libdeps/cardputer_adv_lora1262/MeshCore/src/Mesh.h" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"seeded library copy changed during the build"* ]]
  [ ! -e "$O/firmware.bin" ]
}

@test "a symlink added to the seeded library copy during the build fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # The digest covers regular files only, so only the entry check sees a new symlink.
  STUB_DURING_BUILD="ln -s Mesh.h .pio/libdeps/cardputer_adv_lora1262/MeshCore/src/Link.h" build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"MeshCore/src/Link.h"* ]]
  [[ "$stderr" == *"seeded library copy"* ]]
  [ ! -e "$O/firmware.bin" ]
}

@test "a symlink that reaches the seeded library copy before the build fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # Added to the seed after the pin check (through the Python wrapper), so it reaches the copy.
  cat >"$BATS_TEST_TMPDIR/py" <<EOF
#!/usr/bin/env bash
case "\$*" in *synthetic-prewrite.py*) ln -sf Mesh.h "$SEED/MeshCore/src/Link.h" ;; esac
exec "$CARDLAB_PYTHON" "\$@"
EOF
  chmod +x "$BATS_TEST_TMPDIR/py"
  # The stub reads its knobs from stub.env (pio's environment is allowlisted).
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" stub_env
  CARDLAB_PYTHON="$BATS_TEST_TMPDIR/py" LAB_CACHE="$CACHE" \
    run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"MeshCore/src/Link.h"* ]]
  [[ "$stderr" == *"seeded library copy"* ]]
  [ ! -e "$BATS_TEST_TMPDIR/flags" ]
}

@test "a seed that changes after the pin check is caught in the copy" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # A Python wrapper that edits the seed when the script prepares the slot check, after check_pins.
  cat >"$BATS_TEST_TMPDIR/py" <<EOF
#!/usr/bin/env bash
case "\$*" in *synthetic-prewrite.py*) echo '// late' >>"$SEED/MeshCore/src/Mesh.h" ;; esac
exec "$CARDLAB_PYTHON" "\$@"
EOF
  chmod +x "$BATS_TEST_TMPDIR/py"
  stub_env
  CARDLAB_PYTHON="$BATS_TEST_TMPDIR/py" LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" \
    --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"the seeded library copy has manifest digest"* ]]
}

@test "a published firmware.bin that is not the checked one fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # pio --version also runs after the outputs are copied: change the published image then.
  STUB_ON_VERSION="if [ -f '$O/firmware.bin' ]; then printf x >>'$O/firmware.bin'; fi" build --repo "$FIX"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"firmware.bin changed after"* ]]
  [ ! -e "$O/SHA256SUMS" ]
}

@test "an image that changes after cardlab checked it is not published" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  # A Python wrapper that lets cardlab check the image, then changes it before it is copied out.
  cat >"$BATS_TEST_TMPDIR/py" <<EOF
#!/usr/bin/env bash
"$CARDLAB_PYTHON" "\$@"
rc=\$?
case "\$*" in *"slot plan"*)
  while [ \$# -gt 0 ]; do if [ "\$1" = --artifact ]; then printf x >>"\$2"; fi; shift; done ;;
esac
exit \$rc
EOF
  chmod +x "$BATS_TEST_TMPDIR/py"
  stub_env
  CARDLAB_PYTHON="$BATS_TEST_TMPDIR/py" LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" \
    --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O" --repo "$FIX"
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"firmware.bin changed after it was checked"* ]]
  [ ! -e "$O/SHA256SUMS" ]
}

@test "the script, the slot helper and the manifest must not change during the build" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  for f in mc-test-build.sh synthetic-prewrite.py manifest; do
    rm -rf "$W" "$O" "$BATS_TEST_TMPDIR/sc"
    mkdir -p "$BATS_TEST_TMPDIR/sc"
    cp "$SCRIPT" "$BATS_TEST_DIRNAME/../synthetic-prewrite.py" "$BATS_TEST_TMPDIR/sc/"
    cp "$BATS_TEST_DIRNAME/../../../manifests/firmware.toml" "$BATS_TEST_TMPDIR/sc/manifest"
    export STUB_DURING_BUILD="echo '# changed' >>'$BATS_TEST_TMPDIR/sc/$f'"
    stub_env
    unset STUB_DURING_BUILD
    CARDLAB_SRC="$BATS_TEST_DIRNAME/../../../tools/cardlab/src" LAB_MANIFEST="$BATS_TEST_TMPDIR/sc/manifest" \
      LAB_CACHE="$CACHE" run --separate-stderr "$BATS_TEST_TMPDIR/sc/mc-test-build.sh" \
      --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O"
    [ "$status" -eq 1 ] || {
      echo "accepted a change to $f (status $status)"
      return 1
    }
    [[ "$stderr" == *"changed during the build"* ]]
    [ ! -e "$O/firmware.bin" ]
  done
}

# ---------------------------------------------------------------- legacy mode (stub cache)

@test "legacy mode is labelled experimental and keeps its summary fields" {
  make_fixture
  make_cache
  legacy --flags "-D X=1"
  [ "$status" -eq 0 ]
  [ "$(jq -c 'keys' <<<"$output")" = '["build_seconds","deployment_candidate","extra_build_flags","firmware_bin_bytes","firmware_bin_sha256","firmware_elf_sha256","flash","free_in_meshco_slot","meshco_slot_bytes","mode","platformio","ram","source_date_epoch","source_tar_sha256","version"]' ]
  [ "$(jq -r .mode <<<"$output")" = legacy-experimental ]
  [ "$(jq -r .deployment_candidate <<<"$output")" = false ]
  [ "$(jq -r .extra_build_flags <<<"$output")" = "-D X=1" ]
  [[ "$stderr" == *"not a deployment candidate"* ]]
  (cd "$O" && shasum -a 256 -c SHA256SUMS >/dev/null)
  LC_ALL=C grep -a -q -F "MeshCore Cardputer v0.5.0" "$O/firmware.bin"
}

@test "legacy mode records the source tar it snapshotted at its start" {
  make_fixture
  make_cache
  tar_sha=$(sha "$TAR")
  STUB_DURING_BUILD="printf junk >>'$TAR'" legacy --flags ""
  [ "$status" -eq 0 ]
  [ "$(jq -r .source_tar_sha256 <<<"$output")" = "$tar_sha" ]
  [[ "$stderr" == *"changed during the build"* ]]
}
