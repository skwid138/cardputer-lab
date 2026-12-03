#!/usr/bin/env bats
# mc-test-build.sh through its command line. A real build needs the lab's PlatformIO cache (about
# 2.5 GB), so build tests use a fake LAB_CACHE whose `pio` is tests/fixtures/pio: it writes small
# outputs and the log lines the script checks. Everything else is real: recipe validation and
# digests, git tree verification of the source tar, pin checks, version stamping, image and stamp
# checks, and provenance.

bats_require_minimum_version 1.5.0

setup() {
  SCRIPT="$BATS_TEST_DIRNAME/../mc-test-build.sh"
  RECIPES="$BATS_TEST_DIRNAME/../recipes"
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
}

g() { git -c user.name=lab -c user.email=lab@example.invalid -c commit.gpgsign=false -c init.defaultBranch=main "$@"; }

# A tiny fork: a base commit and two independent patch branches, merged into the result tree,
# exported with git archive as the source tar.
make_fixture() {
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
  g -C "$FIX" add -A && g -C "$FIX" commit -q -m base
  BASE_C=$(g -C "$FIX" rev-parse HEAD) BASE_T=$(g -C "$FIX" rev-parse 'HEAD^{tree}')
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

# A fake LAB_CACHE with the stub pio, package versions and a small seeded library set.
make_cache() {
  CACHE="$BATS_TEST_TMPDIR/cache-ok"
  local core="$CACHE/pio-core-meshcore" seed="$CACHE/build/meshcore-fork/seed-libdeps"
  mkdir -p "$CACHE/pio-core/penv/bin" "$core/platforms/espressif32" "$seed/MeshCore/src" "$seed/Adafruit BusIO"
  cp "$BATS_TEST_DIRNAME/fixtures/pio" "$CACHE/pio-core/penv/bin/pio"
  chmod +x "$CACHE/pio-core/penv/bin/pio"
  pkg framework-arduinoespressif32 3.20017.241212+sha.dcc1105b
  pkg tool-esptoolpy 1.40501.0
  pkg tool-scons 4.41101.0
  pkg toolchain-riscv32-esp 8.4.0+2021r2-patch5
  pkg toolchain-xtensa-esp32s3 8.4.0+2021r2-patch5
  echo '{"name": "espressif32", "version": "6.11.0"}' >"$core/platforms/espressif32/platform.json"
  echo '{"name": "MeshCore"}' >"$seed/MeshCore/library.json"
  echo '// mesh' >"$seed/MeshCore/src/Mesh.h"
  echo '// busio' >"$seed/Adafruit BusIO/Adafruit_I2CDevice.h"
  # The documented libdeps manifest digest (README), computed independently of the script.
  LIBDEPS_SHA=$(cd "$seed" && find . -type f ! -name .DS_Store -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -d' ' -f1)
}
pkg() {
  mkdir -p "$CACHE/pio-core-meshcore/packages/$1"
  printf '{"name": "%s", "version": "%s"}\n' "$1" "$2" >"$CACHE/pio-core-meshcore/packages/$1/package.json"
}

# write_recipe FILE [JQ-FILTER]: the fixture recipe, pretty-printed, optionally modified.
write_recipe() {
  jq -n --arg bc "$BASE_C" --arg bt "$BASE_T" --arg p1c "$P1_C" --arg p1t "$P1_T" \
    --arg p2c "$P2_C" --arg p2t "$P2_T" --arg rt "$RESULT_T" --arg lib "$LIBDEPS_SHA" '{
      format: "cardputer-lab/meshcore-build-recipe/1",
      name: "fixture",
      version_base: "0.5.0-lab.1",
      source: {
        base: {repository: "https://example.invalid/upstream", commit: $bc, tree: $bt},
        patches: [
          {name: "p1", repository: "https://example.invalid/fork", branch: "p1", commit: $p1c, tree: $p1t},
          {name: "p2", repository: "https://example.invalid/fork", branch: "p2", commit: $p2c, tree: $p2t}
        ],
        conflicts_resolved: [],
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

build() { LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" --work "$W" --out "$O" "$@"; }

# ---------------------------------------------------------------- arguments (both modes)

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
}

# ---------------------------------------------------------------- inputs in a repository

@test "--repo verifies the base and patch trees and ancestry" {
  make_fixture
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --describe --repo "$FIX"
  [ "$status" -eq 0 ]
  [ "$(jq -r .inputs_verified <<<"$output")" = true ]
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

# ---------------------------------------------------------------- recipe builds (stub cache)

@test "a recipe build verifies the tree, stamps the version and writes provenance" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  d=$(digest_of "$BATS_TEST_TMPDIR/r.json")
  STUB_PIO_MARKER="$BATS_TEST_TMPDIR/flags" build --repo "$FIX"
  [ "$status" -eq 0 ]
  info="$O/build-info.json"
  [ "$(jq -r .version "$info")" = 1 ]
  [ "$(jq -r .recipe.sha256 "$info")" = "$d" ]
  [ "$(jq -r .firmware_version "$info")" = "0.5.0-lab.1+${d:0:8}" ]
  [ "$(jq -r .app_reported_version "$info")" = cardputer-v0.5.0 ]
  [ "$(jq -r .source.tree_verified "$info")" = "$RESULT_T" ]
  [ "$(jq -r .source.inputs_verified "$info")" = true ]
  [ "$(jq -r .toolchain.packages.\"toolchain-xtensa-esp32s3\" "$info")" = 8.4.0+2021r2-patch5 ]
  [ "$(jq -r .image.chip_id "$info")" = 9 ]
  [ "$(jq -r .image.appended_sha256_valid "$info")" = true ]
  [ "$(jq -r '.artifacts["firmware.bin"].sha256' "$info")" = "$(shasum -a 256 "$O/firmware.bin" | cut -d' ' -f1)" ]
  [ "$(jq -r .free_in_meshco_slot "$info")" -eq $((0x170000 - $(wc -c <"$O/firmware.bin"))) ]
  [ "$output" = "$(cat "$info")" ]
  # The recipe travels with the artifacts; its canonical form hashes to the digest.
  cmp -s "$BATS_TEST_TMPDIR/r.json" "$O/recipe.json"
  [ "$(shasum -a 256 "$O/recipe.canonical.json" | cut -d' ' -f1)" = "$d" ]
  (cd "$O" && shasum -a 256 -c SHA256SUMS >/dev/null)
  grep -q '  recipe.canonical.json$' "$O/SHA256SUMS"
  grep -q '  build-info.json$' "$O/SHA256SUMS"
  # The recipe flags with tokens resolved, then the stamp, last, so it overrides platformio.ini.
  [ "$(cat "$BATS_TEST_TMPDIR/flags")" = "-D DATA_PARTITION='\"mcdata\"' -ffile-prefix-map=$W/tree=. -D FW_VERSION='\"0.5.0-lab.1+${d:0:8}\"'" ]
  LC_ALL=C grep -a -q -F "MeshCore Cardputer v0.5.0-lab.1+${d:0:8}" "$O/firmware.bin"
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

@test "a build that reports an unpinned package version fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_TOOLCHAIN_VERSION=8.4.0+2021r2-patch6 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"toolchain-xtensa-esp32s3"* ]]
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
  [[ "$stderr" == *"version"* ]]
}

@test "an image without the app-reported version fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_NO_APP_VERSION=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"cardputer-v0.5.0"* ]]
}

@test "an image with a wrong appended SHA-256 fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_BAD_HASH=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"SHA-256"* ]]
}

@test "an image that is not an ESP32-S3 app image with an appended SHA-256 fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  for k in STUB_BAD_MAGIC STUB_WRONG_CHIP STUB_NO_HASH_FLAG; do
    rm -rf "$W" "$O"
    export "$k=1"
    build
    unset "$k"
    [ "$status" -eq 1 ] || {
      echo "accepted: $k (status $status)"
      return 1
    }
    [ ! -e "$O/firmware.bin" ]
  done
}

@test "an image that still holds the stock splash string fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_STOCK_SPLASH_TOO=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"still contains"* ]]
}

@test "a build log without packages fails" {
  make_fixture
  make_cache
  write_recipe "$BATS_TEST_TMPDIR/r.json"
  STUB_NO_PACKAGES=1 build
  [ "$status" -eq 1 ]
  [[ "$stderr" == *"no packages"* ]]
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
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --recipe "$BATS_TEST_TMPDIR/r.json" --source "$TAR" \
    --work "$BATS_TEST_TMPDIR/a-longer-second-path/w" --out "$BATS_TEST_TMPDIR/o2"
  [ "$status" -eq 0 ]
  cmp -s "$O/firmware.bin" "$BATS_TEST_TMPDIR/o2/firmware.bin"
}

# ---------------------------------------------------------------- legacy mode (stub cache)

@test "legacy mode keeps its summary fields" {
  make_fixture
  make_cache
  LAB_CACHE="$CACHE" run --separate-stderr "$SCRIPT" --source "$TAR" --epoch 1796259925 --work "$W" --out "$O" --flags "-D X=1"
  [ "$status" -eq 0 ]
  [ "$(jq -c 'keys' <<<"$output")" = '["build_seconds","extra_build_flags","firmware_bin_bytes","firmware_bin_sha256","firmware_elf_sha256","flash","free_in_meshco_slot","meshco_slot_bytes","platformio","ram","source_date_epoch","source_tar_sha256","version"]' ]
  [ "$(jq -r .extra_build_flags <<<"$output")" = "-D X=1" ]
  (cd "$O" && shasum -a 256 -c SHA256SUMS >/dev/null)
  LC_ALL=C grep -a -q -F "MeshCore Cardputer v0.5.0" "$O/firmware.bin"
}
