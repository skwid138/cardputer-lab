#!/usr/bin/env bats
# The Stage 8 blocks of docs/guides/m5launcher-migration.md that findings RT.37-RT.42 added or
# changed, run as the owner runs them: extracted from the guide itself and run under zsh -f.
# esp, macrec, security_ok, cardlab, echeck, fcheck, rgate and pgate are stubs; python3, jq, shasum, cmp and
# the filesystem are real. The stubs report what cardlab would decide (its own rules are tested
# in tools/cardlab/tests); these tests pin the guide's chains around them: which line prints
# only when every check before it passed, and which device commands a failed check prevents.
# Synthetic 8 MiB images and fake values only.
# The JSON reports below live in exported variables as data; nothing re-parses them as shell.
# shellcheck disable=SC2089,SC2090

GUIDE="$BATS_TEST_DIRNAME/../../../docs/guides/m5launcher-migration.md"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
PINNED_LAUNCHER_SHA="de1f3f285f9873e4cc083c6e11281e610acfed4049e9b8381b2c752a4dc4adee"

setup() {
  # A failing [[ ]] in mid-test fails a bats test only on bash 4.1 and later.
  if [ "${BASH_VERSINFO[0]}" -lt 4 ] || { [ "${BASH_VERSINFO[0]}" -eq 4 ] && [ "${BASH_VERSINFO[1]}" -lt 1 ]; }; then
    echo "these tests need bats on bash >= 4.1" >&2
    return 1
  fi
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || {
      echo "zsh is required in CI" >&2
      return 1
    }
    skip "zsh not installed"
  fi
  BK="$BATS_TEST_TMPDIR/bk"
  mkdir -m 700 "$BK"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  MAC_NOW="$FAKE_MAC"
  FLASH_NOW="$BATS_TEST_TMPDIR/flash-now.bin"
  VERIFY_JSON='{"version": 1, "passed": true}'
  VERIFY_RC=0
  COMPARE_JSON="$(compare_json)"
  COMPARE_RC=0
  UNALLOC_RC=0
  ECHECK_RC=0
  VERIFY_FLASH_RC=0
  COMPARE_P0_RC=0
  TABLE_JSON='{"version": 1, "partitions": [{"label": "coredump", "offset_bytes": 1441792, "size_bytes": 65536}]}'
  export BK CALLS MAC_NOW FLASH_NOW VERIFY_JSON VERIFY_RC COMPARE_JSON COMPARE_RC UNALLOC_RC \
    ECHECK_RC TABLE_JSON VERIFY_FLASH_RC COMPARE_P0_RC
  STUBS="$BATS_TEST_TMPDIR/stubs.zsh"
  cat >"$STUBS" <<'ZSH'
_out() {
  local prev= a
  for a in "$@"; do
    [[ $prev == --output ]] && print -r -- "$a"
    prev=$a
  done
}
esp() {
  print -r -- "esp $*" >>"$CALLS"
  case "$1" in
    read-flash) cp "$FLASH_NOW" "$4" ;;
    verify-flash)
      [[ $2 != 0x0 ]] && return 0
      cmp -s "$3" "$FLASH_NOW" || return 1
      return $VERIFY_FLASH_RC
      ;;
    write-flash) return 0 ;;
    *) return 9 ;;
  esac
}
macrec() {
  print -r -- "macrec $*" >>"$CALLS"
  print -r -- "$MAC_NOW" >"$1"
}
security_ok() {
  print -r -- "security_ok $*" >>"$CALLS"
  print -r -- 'Secure Boot: Disabled' >"$1"
}
echeck() {
  : "${P:?}" "${IMG:?}" "${RESIDENT:?}" "${RESIDENTSIZE:?}" "${GUEST:?}" "${GUESTSIZE:?}" "${GUESTAPP:?}" "${GUESTFW:?}" "${GUESTFWSHA:?}"
  print -r -- "echeck P=$P $*" >>"$CALLS"
  [[ $ECHECK_RC == 0 ]] && print -r -- 'ECHECK-OK stub'
  return $ECHECK_RC
}
fcheck() {
  print -r -- "fcheck $*" >>"$CALLS"
  print -r -- 'FCHECK-OK stub'
}
rgate() {
  print -r -- "rgate" >>"$CALLS"
  print -r -- GATE-OK
}
pgate() {
  : "${RPHASE:?}" "${B:?}" "${P:?}" "${SRC:?}" "${SRCPART:?}" "${PART:?}" "${PARTSIZE:?}" "${VOL:?}"
  print -r -- "pgate" >>"$CALLS"
  print -r -- 0x2e0000 >"$P/part-offset.txt"
  print -r -- PGATE-OK
}
cardlab() {
  print -r -- "cardlab $*" >>"$CALLS"
  case "$1 $2" in
    "table show") print -r -- "$TABLE_JSON" ;;
    "image verify") print -r -- "$VERIFY_JSON"; return $VERIFY_RC ;;
    "image compare")
      print -r -- "$COMPARE_JSON"
      [[ -n ${P0-} && $3 == "$P0/flash.bin" ]] && return $COMPARE_P0_RC
      return $COMPARE_RC
      ;;
    "image compare-unallocated") print -r -- '{"version": 1, "passed": true}'; return $UNALLOC_RC ;;
    "image extract-spiffs") mkdir -p "$(_out "$@")" ;;
    "spiffs pack") print -r -- 'packed volume' >"$(_out "$@")" ;;
    "spiffs verify") return 0 ;;
    *) return 9 ;;
  esac
}
ZSH
}

# The one fenced sh block of the guide that contains MARKER, with its list indentation removed.
guide_block() {
  python3 -I - "$GUIDE" "$1" <<'PY'
import sys
blocks, cur, indent = [], None, 0
for line in open(sys.argv[1], encoding="utf-8").read().split("\n"):
    stripped = line.lstrip(" ")
    if cur is None and stripped == "```sh":
        cur, indent = [], len(line) - len(stripped)
    elif cur is not None and stripped == "```":
        blocks.append("\n".join(cur))
        cur = None
    elif cur is not None:
        cur.append(line[indent:])
hits = [b for b in blocks if sys.argv[2] in b]
if len(hits) != 1:
    sys.exit(f"{len(hits)} guide blocks contain {sys.argv[2]!r}")
print(hits[0])
PY
}

# Runs the block containing MARKER under zsh -f after the stubs. Further arguments are
# OLD=NEW replacements applied to the block first (placeholders the owner edits); OLD=>NEW
# when OLD itself contains "=". Each OLD must occur in the block.
run_block() {
  local marker="$1" block pair old new
  shift
  block="$(guide_block "$marker")" || return 1
  for pair in "$@"; do
    if [[ "$pair" == *"=>"* ]]; then
      old="${pair%%=>*}" new="${pair#*=>}"
    else
      old="${pair%%=*}" new="${pair#*=}"
    fi
    [[ "$block" == *"$old"* ]] || {
      echo "replacement matches nothing: $old" >&2
      return 1
    }
    block="${block//"$old"/"$new"}"
  done
  { cat "$STUBS"; printf '%s\n' "$block"; } >"$BATS_TEST_TMPDIR/block.zsh"
  run env -u PORT -u REPO zsh -f "$BATS_TEST_TMPDIR/block.zsh"
}

# An 8 MiB image with a byte pattern (no 0xFF runs that could pass for erased flash).
make_image() {
  python3 -I -c 'import sys; b = bytes((i * 7 + 3) % 251 for i in range(251)); open(sys.argv[1], "wb").write((b * (0x800000 // 251 + 1))[:0x800000])' "$1"
}

# poke FILE OFFSET VALUE: overwrite one byte.
poke() {
  python3 -I -c 'import sys; f = open(sys.argv[1], "r+b"); f.seek(int(sys.argv[2], 0)); f.write(bytes([int(sys.argv[3], 0)]))' "$1" "$2" "$3"
}

# fill FILE START END VALUE: overwrite [START, END) with one byte value.
fill() {
  python3 -I -c 'import sys; f = open(sys.argv[1], "r+b"); s, e = int(sys.argv[2], 0), int(sys.argv[3], 0); f.seek(s); f.write(bytes([int(sys.argv[4], 0)]) * (e - s))' "$1" "$2" "$3" "$4"
}

# compare_json [CHANGED_REGION ...]: a compare report in which only those regions differ.
# CHANGED_FILE, if set, is a MeshCore file that differs.
compare_json() {
  local changed=" $* "
  local regions="" name
  for name in bootloader partition_table partition:nvs partition:otadata partition:app0 partition:app1 \
    partition:coredump partition:meshco partition:mcdata partition:bitpir partition:spiffs; do
    case "$changed" in
      *" $name "*) regions="$regions{\"name\": \"$name\", \"equal\": false}," ;;
      *) regions="$regions{\"name\": \"$name\", \"equal\": true}," ;;
    esac
  done
  local files='{"name": "/identity/_main.id", "equal": true, "in_a": true, "in_b": true}'
  if [ -n "${CHANGED_FILE-}" ]; then
    files="$files, {\"name\": \"$CHANGED_FILE\", \"equal\": false, \"in_a\": true, \"in_b\": true}"
  fi
  printf '{"version": 1, "passed": true, "regions": [%s], "meshcore_files": [%s]}\n' \
    "${regions%,}" "$files"
}

# Removes the timestamped folders an earlier run of a block created, so a rerun within the same
# second doesn't fail at mkdir (which the blocks deliberately use without -p).
forget_runs() {
  rm -rf "$BK"/*-"$1"
}

# Fails the test when FILE has a line matching PATTERN (bats ignores a bare "! command").
refute_grep() {
  if grep -q -- "$1" "$2"; then
    echo "unexpected match for $1 in $2" >&2
    return 1
  fi
}

refute_exists() {
  local f
  for f in "$@"; do
    if [ -e "$f" ]; then
      echo "unexpected file: $f" >&2
      return 1
    fi
  done
}

new_folder() {
  mkdir -m 700 "$1"
  printf '%s\n' "$FAKE_MAC" >"$1/mac.txt"
}

# --- every block parses ---

@test "every sh block in the guide parses under zsh -n" {
  python3 -I - "$GUIDE" "$BATS_TEST_TMPDIR/blocks" <<'PY'
import os, sys
os.mkdir(sys.argv[2])
n, cur, indent = 0, None, 0
for line in open(sys.argv[1], encoding="utf-8").read().split("\n"):
    stripped = line.lstrip(" ")
    if cur is None and stripped == "```sh":
        cur, indent = [], len(line) - len(stripped)
    elif cur is not None and stripped == "```":
        n += 1
        open(os.path.join(sys.argv[2], f"{n:03d}.zsh"), "w").write("\n".join(cur) + "\n")
        cur = None
    elif cur is not None:
        cur.append(line[indent:])
PY
  local count=0 f
  for f in "$BATS_TEST_TMPDIR"/blocks/*.zsh; do
    zsh -f -n "$f" || {
      echo "does not parse: $f" >&2
      cat "$f" >&2
      return 1
    }
    count=$((count + 1))
  done
  [ "$count" -ge 30 ]
}

# --- 8a: a fresh P1, accepted against S7's final read (RT.41) ---

setup_8a() {
  new_folder "$BK/s7r"
  make_image "$BK/s7r/flash-current.bin"
  (cd "$BK/s7r" && shasum -a 256 flash-current.bin >SHA256SUMS)
  printf '%s\n' '{"data_partitions": [{"label": "spiffs", "files": 11}]}' >"$BK/s7r/verify.json"
  touch -t 202612070000 "$BK/s7r/flash-current.bin"
  new_folder "$BK/p1"
  make_image "$BK/p1/flash.bin"
  (cd "$BK/p1" && shasum -a 256 flash.bin >SHA256SUMS)
  printf '%s\n' 'Secure Boot: Disabled' 'Flash Encryption: Disabled' >"$BK/p1/security-info.txt"
  VERIFY_JSON='{"version": 1, "passed": true, "data_partitions": [{"label": "spiffs", "files": 12}]}'
  export VERIFY_JSON
  new_folder "$BK/p0"
  make_image "$BK/p0/flash.bin"
  P0="$BK/p0"
  export P0
}

run_8a() {
  run_block P1-ACCEPTED P1_DIR_NAME=p1 S7_FINAL_READ_DIR_NAME=s7r XXXXXXXX=ABCDEF01
}

@test "8a: P1 is accepted when only spiffs and nvs changed, and each change is listed" {
  setup_8a
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:spiffs partition:nvs)"
  export COMPARE_JSON
  run_8a
  [ "$status" -eq 0 ]
  [[ "$output" == *P1-ACCEPTED* ]]
  [[ "$output" == *"DIFF partition:spiffs"* ]]
  [[ "$output" == *"DIFF partition:nvs"* ]]
  [[ "$output" == *"FILE /msgs in_s7r=true in_p1=true"* ]]
  [[ "$output" == *"FILES s7r=11 p1=12"* ]]
  [ -s "$BK/p1/p1-accepted.txt" ]
  grep -q "cardlab image verify $BK/p1/flash.bin --expect-pubkey-prefix ABCDEF01 --identity-source $BK/s7r/flash-current.bin --identity-source-partition spiffs" "$CALLS"
  grep -q "cardlab image compare $BK/s7r/flash-current.bin $BK/p1/flash.bin" "$CALLS"
  grep -q "cardlab image compare $BK/p0/flash.bin $BK/p1/flash.bin" "$CALLS"
}

@test "8a: a change in code, bookkeeping or coredump is not accepted" {
  setup_8a
  local region
  for region in bootloader partition_table partition:app0 partition:app1 partition:otadata partition:coredump; do
    COMPARE_JSON="$(compare_json partition:spiffs "$region")"
    export COMPARE_JSON
    run_8a
    [[ "$output" != *P1-ACCEPTED* ]] || {
      echo "accepted a change in $region" >&2
      return 1
    }
    [[ "$output" == *"DIFF $region"* ]]
  done
}

@test "8a: identity, checksum, device or P0 failures stop the chain" {
  setup_8a
  VERIFY_RC=1
  export VERIFY_RC
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  VERIFY_RC=0

  COMPARE_RC=1
  export VERIFY_RC COMPARE_RC
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  COMPARE_RC=0
  export COMPARE_RC

  : >"$CALLS"
  poke "$BK/s7r/flash-current.bin" 0x100 0xff
  touch -t 202612070000 "$BK/s7r/flash-current.bin"
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_grep '^cardlab' "$CALLS"
  (cd "$BK/s7r" && shasum -a 256 flash-current.bin >SHA256SUMS)
  touch -t 202612070000 "$BK/s7r/flash-current.bin"

  : >"$CALLS"
  printf '%s\n' "$OTHER_MAC" >"$BK/s7r/mac.txt"
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_grep '^cardlab' "$CALLS"
  printf '%s\n' "$FAKE_MAC" >"$BK/s7r/mac.txt"

  sed -i.bak 's/Flash Encryption: Disabled/Flash Encryption: Enabled/' "$BK/p1/security-info.txt"
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_grep '^cardlab' "$CALLS"
  printf '%s\n' 'Secure Boot: Disabled' 'Flash Encryption: Disabled' >"$BK/p1/security-info.txt"

  touch -t 202612060000 "$BK/p1/flash.bin"
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_grep '^cardlab' "$CALLS"
  refute_exists "$BK/p1/p1-accepted.txt"
}

# --- 8b and 8f: the packed volume's verified bytes are pinned ---

setup_8f() {
  new_folder "$BK/p1"
  make_image "$BK/p1/flash.bin"
  P1="$BK/p1"
  SPIFFSGEN="$BATS_TEST_TMPDIR/spiffsgen.py"
  : >"$SPIFFSGEN"
  export P1 SPIFFSGEN
  run_block '-migration-pack" && mkdir'
  [ "$status" -eq 0 ]
  [[ "$output" == *PACK-OK* ]]
  X="$(printf '%s\n' "$BK"/*-migration-pack)"
  [ -d "$X" ]
  new_folder "$BK/e"
  echo POSTERASE-OK >"$BK/e/posterase-ok.txt"
  new_folder "$BK/d"
  echo DEPLOY-OK >"$BK/d/deploy-ok.txt"
  E="$BK/e"
  D="$BK/d"
  export X E D
}

@test "8b pins the volume read-only; 8f writes it only while it still matches" {
  setup_8f
  [ "$(ls -l "$X/mcdata.spiffs.bin" | cut -c1-10)" = "-r--------" ]
  grep -q ' mcdata.spiffs.bin$' "$X/SHA256SUMS"
  [ "$(ls -l "$X/SHA256SUMS" | cut -c1-10)" = "-r--------" ]
  : >"$CALLS"
  run_block volume-sha256sums-check.txt
  [[ "$output" == *WRITE-COMPLETED* ]]
  grep -q '^pgate$' "$CALLS"
  grep -q "^esp write-flash 0x2e0000 $X/mcdata.spiffs.bin$" "$CALLS"
}

@test "8f: a volume changed after 8b stops before pgate, and nothing is written" {
  setup_8f
  chmod 600 "$X/mcdata.spiffs.bin"
  echo 'changed' >>"$X/mcdata.spiffs.bin"
  : >"$CALLS"
  run_block volume-sha256sums-check.txt
  [ "$status" -ne 0 ]
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep pgate "$CALLS"
  refute_grep 'write-flash' "$CALLS"
  grep -q FAILED "$BK"/*-stage8f-write/volume-sha256sums-check.txt
}

# --- 8c: Launcher's post-write verification (RT.37) ---

# A 5000-byte stand-in for the Launcher copy: written 0x0-0x1387, its sector erased to 0x1fff.
setup_8c() {
  new_folder "$BK/p1"
  make_image "$BK/p1/flash.bin"
  P1="$BK/p1"
  P="$BK/stage8c"
  mkdir -m 700 "$P"
  cp "$P1/flash.bin" "$P/flash-current.bin"
  python3 -I -c 'import sys; open(sys.argv[1], "wb").write(bytes((i * 13 + 5) % 256 for i in range(5000)))' "$P/launcher.bin"
  chmod 400 "$P/launcher.bin"
  LAUNCHER_SHA="$(shasum -a 256 <"$P/launcher.bin" | cut -d' ' -f1)"
  printf '%s\n' 'Flash will be erased from 0x00000000 to 0x00001fff...' \
    'Wrote 5000 bytes (100 compressed) at 0x00000000 in 0.1 seconds (1.0 kbit/s).' \
    'Hash of data verified.' 'Staying in bootloader.' >"$P/write-flash.log"
  python3 -I -c 'import sys; v = bytearray(open(sys.argv[1], "rb").read()); l = open(sys.argv[2], "rb").read(); v[:5000] = l; v[5000:0x2000] = b"\xff" * (0x2000 - 5000); open(sys.argv[3], "wb").write(v)' "$P1/flash.bin" "$P/launcher.bin" "$FLASH_NOW"
  export P1 P
}

run_8c() {
  run_block "ONLY-LAUNCHER-CHANGED | tee" "$PINNED_LAUNCHER_SHA=$LAUNCHER_SHA" STAGE8C_DIR_NAME=stage8c
}

@test "8c: only Launcher's sectors changed: the copy, then 0xFF to its sector end, then P1" {
  setup_8c
  run_8c
  [ "$status" -eq 0 ]
  [[ "$output" == *"written 0x0-0x1387, erased to 0x1fff"* ]]
  [[ "$output" == *ONLY-LAUNCHER-CHANGED* ]]
  L="$(printf '%s\n' "$BK"/*-stage8c-postwrite)"
  [ -s "$L/launcher-ok.txt" ]
  [ "$(ls -l "$L/flash-current.bin" | cut -c1-10)" = "-r--------" ]
  (cd "$L" && shasum -a 256 -c SHA256SUMS)
}

@test "8c: any byte outside the copy's write and erase boundaries fails, and so does the copy" {
  local offset
  for offset in 0x2000 0x7fffff 0x1f00 0x1388 0x0 0x1387; do
    setup_8c_again
    poke "$FLASH_NOW" "$offset" 0x00
    run_8c
    [[ "$output" == *"written 0x0-0x1387, erased to 0x1fff"* ]]
    [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]] || {
      echo "accepted a change at $offset" >&2
      return 1
    }
    refute_exists "$BK"/*-stage8c-postwrite/launcher-ok.txt
  done
}

setup_8c_again() {
  rm -rf "$BK" "$FLASH_NOW"
  mkdir -m 700 "$BK"
  setup_8c
}

@test "8c: esptool's logged erase range and byte count must match the copy" {
  setup_8c
  sed -i.bak 's/0x00001fff/0x00002fff/' "$P/write-flash.log"
  run_8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
  setup_8c_again
  sed -i.bak 's/Wrote 5000 bytes/Wrote 4096 bytes/' "$P/write-flash.log"
  run_8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
}

@test "8c: a copy that isn't the pinned Launcher, or another device, stops before the read" {
  setup_8c
  run_block "ONLY-LAUNCHER-CHANGED | tee" STAGE8C_DIR_NAME=stage8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
  refute_grep 'esp read-flash' "$CALLS"
  MAC_NOW="$OTHER_MAC"
  export MAC_NOW
  forget_runs stage8c-postwrite
  run_8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
  grep -q '^macrec' "$CALLS"
  refute_grep 'esp read-flash' "$CALLS"
}

@test "8c: a read that verify-flash doesn't confirm is not accepted" {
  setup_8c
  VERIFY_FLASH_RC=1
  export VERIFY_FLASH_RC
  run_8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
  grep -q 'esp verify-flash 0x0' "$CALLS"
}

# --- 8d: the temporary identity baseline (RT.38) ---

@test "8d: the temporary identity must be established and differ from P1's" {
  new_folder "$BK/a"
  A="$BK/a"
  P1="$BK/p1"
  export A P1
  VERIFY_JSON='{"version": 1, "passed": false, "identity_source": {"equal": false}}'
  VERIFY_RC=1
  export VERIFY_JSON VERIFY_RC
  run_block TEMPORARY-IDENTITY-NOT-P1
  [[ "$output" == *TEMPORARY-IDENTITY-NOT-P1* ]]
  grep -q "cardlab image verify $BK/a/flash-current.bin --resident mcdata --resident-size 0x70000 --identity-source $BK/p1/flash.bin --identity-source-partition spiffs" "$CALLS"

  local report
  for report in '{"version": 1, "passed": true, "identity_source": {"equal": true}}' \
    '{"version": 1, "passed": false, "identity_source": {"equal": null}}' \
    '{"version": 1, "passed": false}'; do
    VERIFY_JSON="$report"
    export VERIFY_JSON
    run_block TEMPORARY-IDENTITY-NOT-P1
    [[ "$output" != *TEMPORARY-IDENTITY-NOT-P1* ]] || {
      echo "accepted $report" >&2
      return 1
    }
  done
}

# --- 8e2: interrupted erase keeps the original baseline (RT.40) ---

setup_8e2() {
  new_folder "$BK/p1"
  P1="$BK/p1"
  new_folder "$BK/a"
  A="$BK/a"
  new_folder "$BK/r2"
  R2="$BK/r2"
  make_image "$R2/flash-current.bin"
  cp "$R2/flash-current.bin" "$FLASH_NOW"
  fill "$FLASH_NOW" 0x730000 0x800000 0xff
  FWCACHE="$BATS_TEST_TMPDIR/cache"
  export P1 A R2 FWCACHE
}

@test "8e2: the post-erase read equals the original R2 below the range, then echeck" {
  setup_8e2
  run_block "POSTERASE-OK | tee"
  [ "$status" -eq 0 ]
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" == *POSTERASE-OK* ]]
  [ -s "$(printf '%s\n' "$BK"/*-stage8e2-posterase)/posterase-ok.txt" ]
  grep -q -- "--guest-filesystem erased --identity-source $BK/a/flash-current.bin --identity-source-partition mcdata" "$CALLS"
  grep -q "cardlab image compare-unallocated $BK/r2/flash-current.bin" "$CALLS"
}

@test "8e2: a change below the range stops before echeck" {
  setup_8e2
  poke "$FLASH_NOW" 0x72ffff 0x00
  run_block "POSTERASE-OK | tee"
  [[ "$output" != *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *POSTERASE-OK* ]]
  refute_grep '^echeck' "$CALLS"
}

@test "8e2: an interrupted erase records the outside comparison, then echeck stops it" {
  setup_8e2
  cp "$R2/flash-current.bin" "$FLASH_NOW"
  fill "$FLASH_NOW" 0x730000 0x760000 0xff
  ECHECK_RC=1
  export ECHECK_RC
  run_block "POSTERASE-OK | tee"
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *POSTERASE-OK* ]]
  grep -q '^echeck' "$CALLS"
  refute_exists "$BK"/*-stage8e2-posterase/posterase-ok.txt
}

@test "8e2 retry: the fresh read R2R must equal the original R2 below the range" {
  setup_8e2
  cp "$R2/flash-current.bin" "$FLASH_NOW"
  fill "$FLASH_NOW" 0x730000 0x760000 0xff
  run_block migration-layout-retry
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" == *CHECKPOINT-OK* ]]
  [ -f "$R2/flash-current.bin" ]
  poke "$FLASH_NOW" 0x2e0000 0x00
  forget_runs migration-layout-retry
  run_block migration-layout-retry
  [[ "$output" != *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]
}

# --- 8g: the first real boot against V (RT.39, RT.42) ---

setup_8g() {
  new_folder "$BK/p1"
  P1="$BK/p1"
  new_folder "$BK/v"
  V="$BK/v"
  make_image "$V/flash-current.bin"
  make_image "$FLASH_NOW"
  export P1 V
}

run_8g() {
  forget_runs migrated
  run_block '"$R3/compare.json" > /dev/null && echo NO-NEW-COREDUMP' XXXXXXXX=ABCDEF01
}

@test "8g: only otadata and nvs may change at the first boot" {
  setup_8g
  COMPARE_JSON="$(compare_json partition:otadata partition:nvs)"
  export COMPARE_JSON
  run_8g
  [[ "$output" == *COMPARE-OK* ]]
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  [[ "$output" == *CHECKPOINT-OK* ]]
  grep -q -- "--guest-filesystem erased --expect-pubkey-prefix ABCDEF01 --identity-source $BK/p1/flash.bin --identity-source-partition spiffs" "$CALLS"
  grep -q "cardlab image compare $BK/v/flash-current.bin .* --expect-boot-b meshco" "$CALLS"
  grep -q "cardlab image compare-unallocated $BK/v/flash-current.bin" "$CALLS"
}

@test "8g: a change in mcdata, the guest or code is a finding: no COMPARE-OK" {
  setup_8g
  local region
  for region in partition:mcdata partition:spiffs partition:meshco partition:bitpir partition_table bootloader; do
    COMPARE_JSON="$(compare_json partition:otadata "$region")"
    export COMPARE_JSON
    run_8g
    [[ "$output" != *COMPARE-OK* ]] || {
      echo "accepted a change in $region" >&2
      return 1
    }
    [[ "$output" != *CHECKPOINT-OK* ]]
    [[ "$output" == *"DIFF $region"* ]]
  done
}

@test "8g: a changed MeshCore file is a finding and is listed by name" {
  setup_8g
  COMPARE_JSON="$(CHANGED_FILE=/new_prefs compare_json partition:otadata partition:mcdata)"
  export COMPARE_JSON
  run_8g
  [[ "$output" != *COMPARE-OK* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]
  [[ "$output" == *"FILE /new_prefs in_v=true in_r3=true"* ]]
}

@test "8g: a new crash dump records the evidence but stops before CHECKPOINT-OK" {
  setup_8g
  COMPARE_JSON="$(compare_json partition:otadata partition:coredump)"
  export COMPARE_JSON
  run_8g
  [[ "$output" == *COMPARE-OK* ]]
  [[ "$output" != *NO-NEW-COREDUMP* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]
  [ -s "$(printf '%s\n' "$BK"/*-migrated)/unallocated.json" ]
}

@test "8g: a failed verify or unallocated check stops the chain" {
  setup_8g
  VERIFY_RC=1
  export VERIFY_RC
  run_8g
  [[ "$output" != *CHECKPOINT-OK* ]]
  refute_grep 'cardlab image compare ' "$CALLS"
  VERIFY_RC=0
  UNALLOC_RC=1
  export VERIFY_RC UNALLOC_RC
  run_8g
  [[ "$output" != *COMPARE-OK* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]
}

# --- 8h and 8j: crash dumps after the guest's save, switches, reload and mesh use (RT.42) ---

@test "8h-8j: every comparison stops before NO-NEW-COREDUMP on a new crash dump" {
  local folder allowed
  new_folder "$BK/r3" && new_folder "$BK/s" && new_folder "$BK/t" && new_folder "$BK/u" && new_folder "$BK/r4"
  R3="$BK/r3" S="$BK/s" T="$BK/t" U="$BK/u" R4="$BK/r4"
  export R3 S T U R4
  for folder in S T U R4; do
    case "$folder" in
      S) allowed="partition:spiffs partition:otadata" ;;
      R4) allowed="partition:mcdata partition:nvs" ;;
      *) allowed="partition:otadata partition:nvs" ;;
    esac
    # shellcheck disable=SC2086
    COMPARE_JSON="$(compare_json $allowed)"
    export COMPARE_JSON
    run_block "\"\$$folder/compare.json\" > /dev/null && echo NO-NEW-COREDUMP"
    [[ "$output" == *COMPARE-OK* && "$output" == *UNALLOCATED-OK* && "$output" == *NO-NEW-COREDUMP* ]] || {
      echo "$folder: an allowed change failed: $output" >&2
      return 1
    }
    # shellcheck disable=SC2086
    COMPARE_JSON="$(compare_json $allowed partition:coredump)"
    export COMPARE_JSON
    run_block "\"\$$folder/compare.json\" > /dev/null && echo NO-NEW-COREDUMP"
    [[ "$output" == *COMPARE-OK* && "$output" == *UNALLOCATED-OK* && "$output" != *NO-NEW-COREDUMP* ]] || {
      echo "$folder: a new crash dump passed: $output" >&2
      return 1
    }
  done
}

@test "8j lists every changed region and MeshCore file for accounting" {
  new_folder "$BK/u" && new_folder "$BK/r4"
  U="$BK/u" R4="$BK/r4"
  export U R4
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 11}]}' >"$U/verify.json"
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 14}]}' >"$R4/verify.json"
  COMPARE_JSON="$(CHANGED_FILE=/contacts3 compare_json partition:mcdata partition:nvs)"
  export COMPARE_JSON
  run_block '"$R4/compare.json" > /dev/null && echo NO-NEW-COREDUMP'
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  [[ "$output" == *"DIFF partition:mcdata"* ]]
  [[ "$output" == *"FILE /contacts3 in_u=true in_r4=true"* ]]
  [[ "$output" == *"FILES u=11 r4=14"* ]]
}

# --- 8c's write requires 8a's acceptance record ---

@test "8c: the Launcher write runs only after P1-ACCEPTED was recorded" {
  setup_8c
  LAUNCHER="$P/launcher.bin"
  export LAUNCHER
  cp "$P1/flash.bin" "$FLASH_NOW"
  run_block SAFETY-READ-EQUALS-P1 "$PINNED_LAUNCHER_SHA=$LAUNCHER_SHA"
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep '^esp' "$CALLS"
  refute_grep '^rgate' "$CALLS"
  echo P1-ACCEPTED >"$P1/p1-accepted.txt"
  run_block SAFETY-READ-EQUALS-P1 "$PINNED_LAUNCHER_SHA=$LAUNCHER_SHA"
  [[ "$output" == *SAFETY-READ-EQUALS-P1* ]]
  [[ "$output" == *WRITE-COMPLETED* ]]
  grep -q '^esp write-flash .* 0x0 .*-stage8c/launcher.bin$' "$CALLS"
}

@test "8c: the post-write check refuses a folder whose safety read isn't P1's" {
  setup_8c
  poke "$P/flash-current.bin" 0x400000 0x00
  run_8c
  [[ "$output" != *ONLY-LAUNCHER-CHANGED* ]]
  refute_grep 'esp read-flash' "$CALLS"
}

# --- 8e: the temporary identity and no crash across 8d's boots (RT.38, RT.42) ---

setup_8e() {
  new_folder "$BK/p1"
  P1="$BK/p1"
  new_folder "$BK/a"
  A="$BK/a"
  new_folder "$BK/l"
  L="$BK/l"
  make_image "$L/flash-current.bin"
  printf '%s\n' "$TABLE_JSON" >"$L/table.json"
  echo ONLY-LAUNCHER-CHANGED >"$L/launcher-ok.txt"
  cp "$L/flash-current.bin" "$FLASH_NOW"
  poke "$FLASH_NOW" 0x2e0000 0x00
  export P1 A L
}

run_8e() {
  forget_runs migration-layout
  run_block '-migration-layout" &&'
}

@test "8e: the temporary identity is A's and coredump is still L's bytes" {
  setup_8e
  run_8e
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  [[ "$output" == *CHECKPOINT-OK* ]]
  grep -q -- "--guest spiffs --guest-size 0x70000 --identity-source $BK/a/flash-current.bin --identity-source-partition mcdata" "$CALLS"
}

@test "8e: a dump written during 8d, or a missing coredump partition, stops before CHECKPOINT-OK" {
  setup_8e
  poke "$FLASH_NOW" 0x16fff0 0x00
  run_8e
  [[ "$output" != *NO-NEW-COREDUMP* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]
  cp "$L/flash-current.bin" "$FLASH_NOW"
  TABLE_JSON='{"version": 1, "partitions": []}'
  export TABLE_JSON
  run_8e
  [[ "$output" != *NO-NEW-COREDUMP* ]]
}

@test "8e: no read before 8c's post-write record exists" {
  setup_8e
  rm "$L/launcher-ok.txt"
  run_8e
  [[ "$output" != *CHECKPOINT-OK* ]]
  refute_grep '^esp' "$CALLS"
}

# --- 8e3 and 8f: the post-deploy and post-write reads ---

@test "8e3: the post-deploy read still holds A's temporary identity" {
  new_folder "$BK/p1" && new_folder "$BK/a" && new_folder "$BK/e"
  P1="$BK/p1" A="$BK/a" E="$BK/e"
  export P1 A E
  printf '%s\n' '{"artifact": {"sha256": "abc"}}' >"$E/slot-plan.json"
  make_image "$FLASH_NOW"
  run_block "DEPLOY-OK | tee"
  [[ "$output" == *DEPLOY-OK* ]]
  grep -q -- "--guest-filesystem erased --identity-source $BK/a/flash-current.bin --identity-source-partition mcdata" "$CALLS"
}

setup_8f_postwrite() {
  new_folder "$BK/p1" && new_folder "$BK/d"
  P1="$BK/p1" D="$BK/d"
  X="$BK/x"
  mkdir -m 700 "$X"
  python3 -I -c 'import sys; open(sys.argv[1], "wb").write(bytes((i * 3 + 1) % 256 for i in range(0x70000)))' "$X/mcdata.spiffs.bin"
  (cd "$X" && shasum -a 256 mcdata.spiffs.bin >SHA256SUMS)
  make_image "$D/flash-current.bin"
  python3 -I -c 'import sys; v = bytearray(open(sys.argv[1], "rb").read()); v[0x2E0000:0x350000] = open(sys.argv[2], "rb").read(); open(sys.argv[3], "wb").write(v)' "$D/flash-current.bin" "$X/mcdata.spiffs.bin" "$FLASH_NOW"
  export P1 D X
}

@test "8f: the post-write read holds exactly 8b's volume and nothing else changed" {
  setup_8f_postwrite
  run_block stage8f-postwrite XXXXXXXX=ABCDEF01
  [[ "$output" == *POSTWRITE-OK* ]]
  grep -q "^esp verify-flash 0x2e0000 $X/mcdata.spiffs.bin$" "$CALLS"
  poke "$FLASH_NOW" 0x350000 0x00
  run_block stage8f-postwrite XXXXXXXX=ABCDEF01
  [[ "$output" != *POSTWRITE-OK* ]]
}

@test "8f: a volume changed since 8b stops the post-write check before the device" {
  setup_8f_postwrite
  chmod 600 "$X/mcdata.spiffs.bin"
  poke "$X/mcdata.spiffs.bin" 0x10 0xff
  run_block stage8f-postwrite XXXXXXXX=ABCDEF01
  [[ "$output" != *POSTWRITE-OK* ]]
  refute_grep '^esp' "$CALLS"
}

# --- review follow-ups: gating that only a distinct failure can show ---

@test "8a: a failed P0 comparison or a changed P1 image stops the acceptance" {
  setup_8a
  COMPARE_P0_RC=1
  export COMPARE_P0_RC
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  grep -q "cardlab image compare $BK/p0/flash.bin $BK/p1/flash.bin" "$CALLS"
  COMPARE_P0_RC=0
  export COMPARE_P0_RC
  : >"$CALLS"
  poke "$BK/p1/flash.bin" 0x100 0xff
  run_8a
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_grep '^cardlab' "$CALLS"
}

@test "8e2 after a retry: echeck uses R2R, the outside comparison keeps the original R2" {
  setup_8e2
  new_folder "$BK/r2r"
  R2R="$BK/r2r"
  export R2R
  cp "$R2/flash-current.bin" "$R2R/flash-current.bin"
  fill "$R2R/flash-current.bin" 0x730000 0x760000 0xff
  run_block "POSTERASE-OK | tee" 'P="$R2"=>P="$R2R"'
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" == *POSTERASE-OK* ]]
  grep -q "^echeck P=$BK/r2r " "$CALLS"
  grep -q "compare-unallocated $BK/r2/flash-current.bin .*-stage8e2-posterase/flash-current.bin --expect-erased 0x730000:0xd0000$" "$CALLS"

  : >"$CALLS"
  forget_runs stage8e2-posterase
  poke "$R2R/flash-current.bin" 0x100 0x00
  cp "$R2R/flash-current.bin" "$FLASH_NOW"
  fill "$FLASH_NOW" 0x730000 0x800000 0xff
  run_block "POSTERASE-OK | tee" 'P="$R2"=>P="$R2R"'
  [[ "$output" != *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *POSTERASE-OK* ]]
  refute_grep '^echeck' "$CALLS"
}

@test "8e2: a failed verify or unallocated check withholds POSTERASE-OK" {
  setup_8e2
  VERIFY_RC=1
  export VERIFY_RC
  run_block "POSTERASE-OK | tee"
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *POSTERASE-OK* ]]
  VERIFY_RC=0
  UNALLOC_RC=1
  export VERIFY_RC UNALLOC_RC
  forget_runs stage8e2-posterase
  run_block "POSTERASE-OK | tee"
  [[ "$output" != *POSTERASE-OK* ]]
  refute_exists "$BK"/*-stage8e2-posterase/posterase-ok.txt
}

@test "8e2 retry: R2 is never modified, and the device, boundary and identity are checked" {
  setup_8e2
  local before
  before="$(shasum -a 256 <"$R2/flash-current.bin")"
  cp "$R2/flash-current.bin" "$FLASH_NOW"
  fill "$FLASH_NOW" 0x730000 0x760000 0xff
  run_block migration-layout-retry
  [[ "$output" == *CHECKPOINT-OK* ]]
  [ "$(shasum -a 256 <"$R2/flash-current.bin")" = "$before" ]
  grep -q -- "--identity-source $BK/a/flash-current.bin --identity-source-partition mcdata" "$CALLS"

  poke "$FLASH_NOW" 0x72ffff 0x00
  forget_runs migration-layout-retry
  run_block migration-layout-retry
  [[ "$output" != *OUTSIDE-RANGE-EQUALS-R2* ]]
  poke "$FLASH_NOW" 0x72ffff 41

  VERIFY_RC=1
  export VERIFY_RC
  forget_runs migration-layout-retry
  run_block migration-layout-retry
  [[ "$output" == *OUTSIDE-RANGE-EQUALS-R2* ]]
  [[ "$output" != *CHECKPOINT-OK* ]]

  : >"$CALLS"
  MAC_NOW="$OTHER_MAC"
  export MAC_NOW
  forget_runs migration-layout-retry
  run_block migration-layout-retry
  [[ "$output" != *OUTSIDE-RANGE-EQUALS-R2* ]]
  refute_grep 'esp read-flash' "$CALLS"
  [ "$(shasum -a 256 <"$R2/flash-current.bin")" = "$before" ]
}

@test "8f: no pgate without 8e2's and 8e3's verification records" {
  setup_8f
  rm "$E/posterase-ok.txt"
  : >"$CALLS"
  run_block volume-sha256sums-check.txt
  refute_grep pgate "$CALLS"
  refute_grep 'write-flash' "$CALLS"
  echo POSTERASE-OK >"$E/posterase-ok.txt"
  rm "$D/deploy-ok.txt"
  forget_runs stage8f-write
  run_block volume-sha256sums-check.txt
  refute_grep pgate "$CALLS"
  refute_grep 'write-flash' "$CALLS"
}

@test "8h-8j: each step's allow-list, unallocated check and expected app are enforced" {
  local folder previous app forbidden region allowed
  new_folder "$BK/r3" && new_folder "$BK/s" && new_folder "$BK/t" && new_folder "$BK/u" && new_folder "$BK/r4"
  R3="$BK/r3" S="$BK/s" T="$BK/t" U="$BK/u" R4="$BK/r4"
  export R3 S T U R4
  for folder in S T U R4; do
    case "$folder" in
      S) previous=R3 app=bitpir allowed=partition:spiffs forbidden="partition:mcdata partition:meshco partition:bitpir partition:app0 bootloader partition_table" ;;
      T) previous=S app=meshco allowed=partition:otadata forbidden="partition:spiffs partition:mcdata partition:meshco partition:bitpir" ;;
      U) previous=T app=bitpir allowed=partition:nvs forbidden="partition:spiffs partition:mcdata partition:meshco partition:bitpir" ;;
      R4) previous=U app=meshco allowed=partition:mcdata forbidden="partition:spiffs partition:meshco partition:bitpir partition_table" ;;
    esac
    for region in $forbidden; do
      COMPARE_JSON="$(compare_json "$allowed" "$region")"
      export COMPARE_JSON
      run_block "\"\$$folder/compare.json\" > /dev/null && echo NO-NEW-COREDUMP"
      [[ "$output" != *COMPARE-OK* && "$output" != *NO-NEW-COREDUMP* ]] || {
        echo "$folder accepted a change in $region" >&2
        return 1
      }
    done
    COMPARE_JSON="$(compare_json "$allowed")"
    UNALLOC_RC=1
    export COMPARE_JSON UNALLOC_RC
    : >"$CALLS"
    run_block "\"\$$folder/compare.json\" > /dev/null && echo NO-NEW-COREDUMP"
    [[ "$output" == *COMPARE-OK* && "$output" != *UNALLOCATED-OK* && "$output" != *NO-NEW-COREDUMP* ]] || {
      echo "$folder: a failed unallocated check passed" >&2
      return 1
    }
    grep -q "cardlab image compare ${!previous}/flash-current.bin ${!folder}/flash-current.bin .*--expect-boot-b $app >" "$CALLS" ||
      grep -q "cardlab image compare ${!previous}/flash-current.bin ${!folder}/flash-current.bin .*--expect-boot-b $app$" "$CALLS" || {
      echo "$folder: expected --expect-boot-b $app" >&2
      return 1
    }
    UNALLOC_RC=0
    export UNALLOC_RC
  done
}
