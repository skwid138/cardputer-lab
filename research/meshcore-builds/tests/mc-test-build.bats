#!/usr/bin/env bats
# Failure paths of mc-test-build.sh. The build itself needs the lab's PlatformIO cache (about 2.5 GB),
# so these tests cover only argument checks and the missing-cache exit, which must leave nothing behind.

bats_require_minimum_version 1.5.0

setup() {
  SCRIPT="$BATS_TEST_DIRNAME/../mc-test-build.sh"
  SRC="$BATS_TEST_TMPDIR/src.tar"
  : >"$SRC"
  EMPTY_CACHE="$BATS_TEST_TMPDIR/cache"
  mkdir -p "$EMPTY_CACHE"
}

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
  run "$SCRIPT" --source "$SRC" --epoch soon --work "$BATS_TEST_TMPDIR/w" --out "$BATS_TEST_TMPDIR/o"
  [ "$status" -eq 2 ]
}

@test "a relative work directory is a usage error" {
  run "$SCRIPT" --source "$SRC" --epoch 1 --work relative/w --out "$BATS_TEST_TMPDIR/o"
  [ "$status" -eq 2 ]
}

@test "an existing output directory is refused" {
  mkdir -p "$BATS_TEST_TMPDIR/o"
  run "$SCRIPT" --source "$SRC" --epoch 1 --work "$BATS_TEST_TMPDIR/w" --out "$BATS_TEST_TMPDIR/o"
  [ "$status" -eq 2 ]
}

@test "a non-empty work directory is refused" {
  mkdir -p "$BATS_TEST_TMPDIR/w" && : >"$BATS_TEST_TMPDIR/w/leftover"
  run "$SCRIPT" --source "$SRC" --epoch 1 --work "$BATS_TEST_TMPDIR/w" --out "$BATS_TEST_TMPDIR/o"
  [ "$status" -eq 2 ]
}

@test "a missing cache exits 3 before creating anything" {
  LAB_CACHE="$EMPTY_CACHE" run "$SCRIPT" --source "$SRC" --epoch 1 --work "$BATS_TEST_TMPDIR/w" --out "$BATS_TEST_TMPDIR/o"
  [ "$status" -eq 3 ]
  [ ! -e "$BATS_TEST_TMPDIR/o" ]
  [ ! -e "$BATS_TEST_TMPDIR/w" ]
}
