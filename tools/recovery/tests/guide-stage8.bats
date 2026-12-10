#!/usr/bin/env bats
# The Stage 8 blocks of docs/guides/m5launcher-migration.md that findings RT.37-RT.43 and RT.49
# added or changed, run as the owner runs them: extracted from the guide itself and run under zsh -f.
# esp, macrec, security_ok, cardlab, echeck, fcheck, rgate, rbind, fgate and pgate are stubs; python3, jq, shasum, cmp and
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
date() {
  if [[ -n ${FAKE_DATE-} ]]; then print -r -- "$FAKE_DATE"; else command date "$@"; fi
}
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
  [[ ${FCHECK_RC-0} == 0 ]] && print -r -- 'FCHECK-OK stub'
  return ${FCHECK_RC-0}
}
rgate() {
  print -r -- "rgate" >>"$CALLS"
  print -r -- GATE-OK
}
rbind() {
  : "${BK:?}" "${B:?}" "${IMG:?}"
  print -r -- "rbind $* B=$B IMG=$IMG" >>"$CALLS"
  print -r -- "{\"phase\": \"migration\", \"backup_dir\": \"$B\", \"image\": \"$IMG\", \"layout\": \"standalone\"}" >"$BK/recovery-session.json"
  print -r -- "RBIND-OK phase migration: standalone rollback image $IMG"
}
fgate() {
  : "${RPHASE:?}" "${B:?}" "${IMG:?}" "${P:?}" "${FW:?}" "${FWSHA:?}" "${SLOT:?}" "${SLOTSUB:?}" "${SLOTOFF:?}" "${SLOTSIZE:?}"
  print -r -- "fgate" >>"$CALLS"
  cp "$FW" "$P/slot-artifact.bin"
  print -r -- 0x170000 >"$P/slot-offset.txt"
  print -r -- "FGATE-OK $SLOT at 0x170000"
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

# --- 8a: a fresh P1, verified against S7's final read (RT.41), then accepted (RT.43) ---

# S7R, P0 and P1's L1 records around an existing "$BK/p1/flash.bin".
prepare_8a_inputs() {
  new_folder "$BK/s7r"
  make_image "$BK/s7r/flash-current.bin"
  (cd "$BK/s7r" && shasum -a 256 flash-current.bin >SHA256SUMS)
  printf '%s\n' '{"data_partitions": [{"label": "spiffs", "files": 11}]}' >"$BK/s7r/verify.json"
  touch -t 202612070000 "$BK/s7r/flash-current.bin"
  (cd "$BK/p1" && shasum -a 256 flash.bin >SHA256SUMS)
  printf '%s\n' 'Secure Boot: Disabled' 'Flash Encryption: Disabled' >"$BK/p1/security-info.txt"
  VERIFY_JSON='{"version": 1, "passed": true, "data_partitions": [{"label": "spiffs", "files": 12}]}'
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:spiffs partition:nvs)"
  export VERIFY_JSON COMPARE_JSON
  new_folder "$BK/p0"
  make_image "$BK/p0/flash.bin"
  P0="$BK/p0"
  P1="$BK/p1"
  export P0 P1
}

setup_8a() {
  new_folder "$BK/p1"
  make_image "$BK/p1/flash.bin"
  prepare_8a_inputs
}

# Removes P1's acceptance attempts, so a rerun within the same second doesn't fail at mkdir.
forget_attempts() {
  rm -rf "$BK"/p1/acceptance-*
}

run_8a() {
  run_block 'echo P1-VERIFIED' P1_DIR_NAME=p1 S7_FINAL_READ_DIR_NAME=s7r XXXXXXXX=ABCDEF01
}

# run_8a with the attempt folder's timestamp fixed, so the order of attempts is deterministic.
run_8a_at() {
  FAKE_DATE="$1"
  export FAKE_DATE
  run_8a
  unset FAKE_DATE
}

# The newest acceptance attempt in P1.
attempt() {
  find "$BK/p1" -maxdepth 1 -name 'acceptance-*' | sort | tail -n 1
}

# Writes a review that explains every line of the attempt's accounting.txt.
review_all() {
  sed 's/$/: explained (synthetic)/' "$1/accounting.txt" >"$1/accounting-review.txt"
}

run_accept() {
  run_block 'echo P1-ACCEPTED' P1_DIR_NAME=p1 ACCEPTANCE_DIR_NAME="$(basename "$1")"
}

# A P1 verified and accepted by the guide's own blocks, at TIME (default 20261209-120000); sets Q.
accept_p1() {
  run_8a_at "${1:-20261209-120000}"
  [[ "$output" == *P1-VERIFIED* ]] || return 1
  Q="$(attempt)"
  review_all "$Q"
  run_accept "$Q"
  [[ "$output" == *P1-ACCEPTED* ]] || return 1
  export Q
}

@test "8a verification: only spiffs and nvs changed; every change is reported and recorded" {
  setup_8a
  run_8a
  [ "$status" -eq 0 ]
  [[ "$output" == *P1-VERIFIED* ]]
  [[ "$output" != *P1-ACCEPTED* ]]
  [[ "$output" == *"DIFF partition:spiffs"* ]]
  [[ "$output" == *"DIFF partition:nvs"* ]]
  [[ "$output" == *"FILE /msgs in_s7r=true in_p1=true"* ]]
  [[ "$output" == *"FILES s7r=11 p1=12"* ]]
  Q="$(attempt)"
  [ "$(cat "$Q/p1-verified.txt")" = P1-VERIFIED ]
  refute_exists "$Q/p1-accepted.txt"
  grep -qx 'DIFF partition:spiffs' "$Q/accounting.txt"
  grep -qx 'FILES s7r=11 p1=12' "$Q/accounting.txt"
  grep -q '  \.\./flash\.bin$' "$Q/SHA256SUMS"
  grep -q '  accounting\.txt$' "$Q/SHA256SUMS"
  (cd "$Q" && shasum -a 256 -c SHA256SUMS)
  [ "$(ls -l "$Q/accounting.txt" | cut -c1-10)" = "-r--------" ]
  grep -q "cardlab image verify $BK/p1/flash.bin --expect-pubkey-prefix ABCDEF01 --identity-source $BK/s7r/flash-current.bin --identity-source-partition spiffs" "$CALLS"
  grep -q "cardlab image compare $BK/s7r/flash-current.bin $BK/p1/flash.bin" "$CALLS"
  grep -q "cardlab image compare $BK/p0/flash.bin $BK/p1/flash.bin" "$CALLS"
}

@test "8a verification: a change in code, bookkeeping or coredump is reported but not verified" {
  setup_8a
  local region
  for region in bootloader partition_table partition:app0 partition:app1 partition:otadata partition:coredump; do
    forget_attempts
    COMPARE_JSON="$(compare_json partition:spiffs "$region")"
    export COMPARE_JSON
    run_8a
    [[ "$output" != *P1-VERIFIED* ]] || {
      echo "verified a change in $region" >&2
      return 1
    }
    [[ "$output" == *"DIFF $region"* ]]
    refute_exists "$(attempt)/p1-verified.txt"
  done
}

@test "8a verification: identity, checksum, device or freshness failures stop the chain" {
  setup_8a
  VERIFY_RC=1
  export VERIFY_RC
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  VERIFY_RC=0
  COMPARE_RC=1
  export VERIFY_RC COMPARE_RC
  forget_attempts
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  COMPARE_RC=0
  export COMPARE_RC

  forget_attempts
  : >"$CALLS"
  poke "$BK/s7r/flash-current.bin" 0x100 0xff
  touch -t 202612070000 "$BK/s7r/flash-current.bin"
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  (cd "$BK/s7r" && shasum -a 256 flash-current.bin >SHA256SUMS)
  touch -t 202612070000 "$BK/s7r/flash-current.bin"

  forget_attempts
  printf '%s\n' "$OTHER_MAC" >"$BK/s7r/mac.txt"
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  printf '%s\n' "$FAKE_MAC" >"$BK/s7r/mac.txt"

  local setting
  for setting in 'Secure Boot' 'Flash Encryption'; do
    forget_attempts
    sed -i.bak "s/$setting: Disabled/$setting: Enabled/" "$BK/p1/security-info.txt"
    run_8a
    [[ "$output" != *P1-VERIFIED* ]]
    refute_grep '^cardlab' "$CALLS"
    printf '%s\n' 'Secure Boot: Disabled' 'Flash Encryption: Disabled' >"$BK/p1/security-info.txt"
  done

  forget_attempts
  touch -t 202612060000 "$BK/p1/flash.bin"
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  [ -d "$(attempt)" ]
  refute_exists "$(attempt)/p1-verified.txt"
}

@test "8a verification: a report that can't be generated withholds P1-VERIFIED" {
  setup_8a
  COMPARE_JSON='{"version": 1, "passed": true, "regions": [{"name": "partition:spiffs", "equal": false}]}'
  export COMPARE_JSON
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_exists "$(attempt)/p1-verified.txt"

  forget_attempts
  COMPARE_JSON="$(compare_json partition:spiffs)"
  VERIFY_JSON='{"version": 1, "passed": true}'
  export COMPARE_JSON VERIFY_JSON
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  [[ "$output" != *"FILES s7r="* ]]
  refute_exists "$(attempt)/p1-verified.txt"

  local report
  for report in '{"version": 1, "passed": true, "data_partitions": [{"label": "spiffs"}]}' \
    '{"version": 1, "passed": true, "data_partitions": [{"label": "mcdata", "files": 12}]}'; do
    forget_attempts
    VERIFY_JSON="$report"
    export VERIFY_JSON
    run_8a
    grep -qx 'FILES s7r=11 p1=null' "$(attempt)/accounting.txt"
    [[ "$output" != *P1-VERIFIED* ]] || {
      echo "verified with a count of null: $report" >&2
      return 1
    }
  done

  forget_attempts
  VERIFY_JSON='{"version": 1, "passed": true, "data_partitions": [{"label": "spiffs", "files": 12}]}'
  export VERIFY_JSON
  printf '%s\n' '{"data_partitions": [{"label": "spiffs"}]}' >"$BK/s7r/verify.json"
  run_8a
  grep -qx 'FILES s7r=null p1=12' "$(attempt)/accounting.txt"
  [[ "$output" != *P1-VERIFIED* ]]

  forget_attempts
  rm "$BK/s7r/verify.json"
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_exists "$(attempt)/p1-verified.txt"
}

@test "8a verification: a failed P0 comparison or a changed P1 image withholds P1-VERIFIED" {
  setup_8a
  COMPARE_P0_RC=1
  export COMPARE_P0_RC
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  grep -q "cardlab image compare $BK/p0/flash.bin $BK/p1/flash.bin" "$CALLS"
  COMPARE_P0_RC=0
  export COMPARE_P0_RC
  forget_attempts
  : >"$CALLS"
  poke "$BK/p1/flash.bin" 0x100 0xff
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
}

@test "8a verification: a rerun never reuses an existing attempt folder" {
  setup_8a
  FAKE_DATE=20261209-120000
  export FAKE_DATE
  COMPARE_JSON="$(compare_json partition:spiffs partition:otadata)"
  export COMPARE_JSON
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  [ -d "$BK/p1/acceptance-20261209-120000" ]
  COMPARE_JSON="$(compare_json partition:spiffs partition:nvs)"
  export COMPARE_JSON
  run_8a
  [[ "$output" != *P1-VERIFIED* ]]
  refute_exists "$BK/p1/acceptance-20261209-120000/p1-verified.txt"
  grep -qx 'DIFF partition:otadata' "$BK/p1/acceptance-20261209-120000/accounting.txt"
}

# Name, mode and digest of every file in a folder: the same before and after means a run changed nothing there.
folder_state() {
  local f mode
  for f in "$1"/*; do
    mode="$(stat -c %a "$f" 2>/dev/null || stat -f %Lp "$f")"
    printf '%s %s %s\n' "$(basename "$f")" "$mode" "$(shasum -a 256 "$f" | cut -d' ' -f1)"
  done
}

attempt_count() {
  find "$BK/p1" -maxdepth 1 -name 'acceptance-*' | wc -l | tr -d ' '
}

@test "8a verification (RT.50): the new attempt is made and confirmed as P1's newest before anything is verified" {
  setup_8a
  run_8a_at 20261209-120000
  [ "$status" -eq 0 ]
  local q="$BK/p1/acceptance-20261209-120000"
  [[ "$output" == "$q"$'\n'NEWEST-ATTEMPT$'\n'* ]] || {
    echo "expected the attempt path, then NEWEST-ATTEMPT, first: $output" >&2
    return 1
  }
  [[ "$output" == *P1-VERIFIED* ]]
}

@test "8a verification (RT.50): a rerun in the same second as an accepted attempt stops and changes nothing" {
  setup_8a
  accept_p1 20261209-120000
  local before
  before="$(folder_state "$Q")"
  : >"$CALLS"
  run_8a_at 20261209-120000
  [ "$status" -ne 0 ]
  [[ "$output" == *mkdir:* ]]
  [[ "$output" != *NEWEST-ATTEMPT* && "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  [ "$(attempt_count)" = 1 ]
  [ "$(folder_state "$Q")" = "$before" ]
  [ "$(cat "$Q/p1-accepted.txt")" = P1-ACCEPTED ]
}

@test "8a verification (RT.50): a run whose clock is behind an existing attempt stops before verifying" {
  setup_8a
  accept_p1 20261209-120005
  local accepted="$Q" before
  before="$(folder_state "$accepted")"
  : >"$CALLS"
  run_8a_at 20261209-120001
  [ "$status" -ne 0 ]
  [[ "$output" == *"$BK/p1/acceptance-20261209-120001"* ]]
  [[ "$output" != *NEWEST-ATTEMPT* && "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  [ -d "$BK/p1/acceptance-20261209-120001" ]
  refute_exists "$BK/p1/acceptance-20261209-120001/p1-verified.txt" "$BK/p1/acceptance-20261209-120001/accounting.txt"
  [ "$(folder_state "$accepted")" = "$before" ]
  [ "$(attempt)" = "$accepted" ]
  run_accept "$BK/p1/acceptance-20261209-120001"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$BK/p1/acceptance-20261209-120001/p1-accepted.txt"
}

@test "8a verification (RT.50): an attempt folder that can't be created stops the run, and earlier records stay" {
  [ "$(id -u)" -ne 0 ] || skip "root ignores the folder's permissions"
  setup_8a
  accept_p1 20261209-120000
  local before
  before="$(folder_state "$Q")"
  chmod 500 "$BK/p1"
  : >"$CALLS"
  run_8a_at 20261209-120001
  chmod 700 "$BK/p1"
  [ "$status" -ne 0 ]
  [[ "$output" == *mkdir:* ]]
  [[ "$output" != *NEWEST-ATTEMPT* && "$output" != *P1-VERIFIED* ]]
  refute_grep '^cardlab' "$CALLS"
  [ "$(attempt_count)" = 1 ]
  [ "$(folder_state "$Q")" = "$before" ]
}

# What the code can't enforce (RT.50): a run that made no newer attempt leaves an earlier attempt as P1's newest.
# The acceptance still accepts it if it was only verified, and the binding still accepts it if it was accepted. The
# guide's stop rule covers these cases, not a check; this test pins the boundary, so a future guard that closes it has
# to update it.
@test "8a (RT.50) boundary: after a run that made no newer attempt, an earlier attempt still accepts and binds" {
  setup_8a
  accept_p1 20261209-120005
  local when
  for when in 20261209-120005 20261209-120001; do
    run_8a_at "$when"
    [[ "$output" != *NEWEST-ATTEMPT* ]]
    : >"$CALLS"
    run_bind "$Q"
    [[ "$output" == *RBIND-OK* ]] || {
      echo "expected the documented boundary after a run at $when" >&2
      return 1
    }
    grep -q "^rbind --phase migration" "$CALLS"
  done

  forget_attempts
  run_8a_at 20261209-120010
  [[ "$output" == *P1-VERIFIED* ]]
  local verified="$BK/p1/acceptance-20261209-120010"
  run_8a_at 20261209-120009
  [[ "$output" != *NEWEST-ATTEMPT* ]]
  review_all "$verified"
  run_accept "$verified"
  [[ "$output" == *P1-ACCEPTED* ]]
}

@test "8a acceptance: P1-ACCEPTED only after every reported line is explained" {
  setup_8a
  run_8a
  Q="$(attempt)"
  review_all "$Q"
  run_accept "$Q"
  [ "$status" -eq 0 ]
  [[ "$output" == *P1-ACCEPTED* ]]
  [ "$(cat "$Q/p1-accepted.txt")" = P1-ACCEPTED ]
  grep -q '  accounting-review\.txt$' "$Q/SHA256SUMS"
  (cd "$Q" && shasum -a 256 -c SHA256SUMS)
  [ "$(ls -l "$Q/accounting-review.txt" | cut -c1-10)" = "-r--------" ]
  [ "$(ls -l "$Q/SHA256SUMS" | cut -c1-10)" = "-r--------" ]
}

@test "8a acceptance: a missing review, an unexplained line or an empty explanation is refused" {
  setup_8a
  run_8a
  Q="$(attempt)"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"

  grep -v '^DIFF partition:nvs' "$Q/accounting.txt" | sed 's/$/: explained/' >"$Q/accounting-review.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  [[ "$output" == *"UNEXPLAINED DIFF partition:nvs"* ]]
  refute_exists "$Q/p1-accepted.txt"

  sed 's/$/: /' "$Q/accounting.txt" >"$Q/accounting-review.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  [[ "$output" == *"UNEXPLAINED FILES s7r=11 p1=12"* ]]
  refute_exists "$Q/p1-accepted.txt"

  sed 's/$/ explained without the separator/' "$Q/accounting.txt" >"$Q/accounting-review.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"
  refute_grep accounting-review "$Q/SHA256SUMS"
}

@test "8a acceptance: refused without a passed verification in that attempt" {
  setup_8a
  COMPARE_JSON="$(compare_json partition:spiffs partition:otadata)"
  export COMPARE_JSON
  run_8a
  Q="$(attempt)"
  [ -d "$Q" ]
  refute_exists "$Q/p1-verified.txt"
  printf '%s\n' 'DIFF partition:spiffs: x' 'DIFF partition:otadata: x' >"$Q/accounting-review.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"

  echo P1-ACCEPTED >"$Q/p1-verified.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"

  forget_attempts
  COMPARE_JSON="$(compare_json partition:spiffs partition:nvs)"
  export COMPARE_JSON
  run_8a
  [[ "$output" == *P1-VERIFIED* ]]
  Q="$(attempt)"
  review_all "$Q"
  local bad
  for bad in "" FAILED P1-ACCEPTED "P1-VERIFIED extra"; do
    printf '%s\n' "$bad" >"$Q/p1-verified.txt"
    run_accept "$Q"
    [[ "$output" != *P1-ACCEPTED* ]] || {
      echo "accepted with a verification record holding '$bad'" >&2
      return 1
    }
  done
  rm "$Q/p1-verified.txt"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"
}

@test "8a acceptance: an earlier attempt can't be accepted after a newer one, even a failed one" {
  setup_8a
  run_8a_at 20261209-120000
  Q1="$(attempt)"
  review_all "$Q1"
  COMPARE_JSON="$(compare_json partition:spiffs partition:otadata)"
  export COMPARE_JSON
  run_8a_at 20261209-120001
  [[ "$output" != *P1-VERIFIED* ]]
  [ "$(attempt)" != "$Q1" ]
  run_accept "$Q1"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q1/p1-accepted.txt"
}

@test "8a acceptance: a P1 image changed since verification, or a second acceptance, is refused" {
  setup_8a
  run_8a
  Q="$(attempt)"
  review_all "$Q"
  poke "$BK/p1/flash.bin" 0x400000 0x00
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  refute_exists "$Q/p1-accepted.txt"

  forget_attempts
  make_image "$BK/p1/flash.bin"
  run_8a
  Q="$(attempt)"
  review_all "$Q"
  run_accept "$Q"
  [[ "$output" == *P1-ACCEPTED* ]]
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  chmod 600 "$Q/SHA256SUMS"
  run_accept "$Q"
  [[ "$output" != *P1-ACCEPTED* ]]
  [ "$(grep -c 'accounting-review.txt' "$Q/SHA256SUMS")" -eq 1 ]
}

# --- the P1 binding and 8c require the completed acceptance record (RT.43, RT.49) ---

run_bind() {
  run_block '--replaces CURRENT_PHASE --standalone' CURRENT_PHASE=end-state ACCEPTANCE_DIR_NAME="$(basename "$1")"
}

@test "bind: rbind runs only with P1's completed acceptance record" {
  setup_8a
  accept_p1
  : >"$CALLS"
  run_bind "$Q"
  [ "$status" -eq 0 ]
  [[ "$output" == *RBIND-OK* ]]
  grep -q "^rbind --phase migration --replaces end-state --standalone B=$BK/p1 IMG=$BK/p1/flash.bin$" "$CALLS"
}

@test "bind: a verified but unaccepted, malformed, unreviewed or unedited record binds nothing" {
  setup_8a
  run_8a
  [[ "$output" == *P1-VERIFIED* ]]
  Q="$(attempt)"
  : >"$CALLS"
  run_bind "$Q"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"
  local bad
  for bad in "" P1-VERIFIED "P1-ACCEPTED extra" "p1-accepted"; do
    printf '%s\n' "$bad" >"$Q/p1-accepted.txt"
    run_bind "$Q"
    [[ "$output" != *RBIND-OK* ]] || {
      echo "bound with a record holding '$bad'" >&2
      return 1
    }
  done
  refute_grep '^rbind' "$CALLS"
  echo P1-ACCEPTED >"$Q/p1-accepted.txt"
  run_bind "$Q"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"
  rm "$Q/p1-accepted.txt"
  review_all "$Q"
  run_accept "$Q"
  [[ "$output" == *P1-ACCEPTED* ]]
  run_block '--replaces CURRENT_PHASE --standalone' CURRENT_PHASE=end-state
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"
  for bad in "" P1-VERIFIED "P1-ACCEPTED extra"; do
    printf '%s\n' "$bad" >"$Q/p1-accepted.txt"
    run_bind "$Q"
    [[ "$output" != *RBIND-OK* ]] || {
      echo "bound a reviewed attempt whose record holds '$bad'" >&2
      return 1
    }
  done
  rm "$Q/p1-accepted.txt"
  run_bind "$Q"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"
}

@test "bind: a newer attempt, a changed P1 or a record copied from another P1 binds nothing" {
  setup_8a
  accept_p1
  local accepted="$Q"
  COMPARE_JSON="$(compare_json partition:spiffs partition:otadata)"
  export COMPARE_JSON
  run_8a_at 20261209-120001
  [[ "$output" != *P1-VERIFIED* ]]
  : >"$CALLS"
  run_bind "$accepted"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"

  rm -rf "$(attempt)"
  chmod 600 "$BK/p1/flash.bin"
  poke "$BK/p1/flash.bin" 0x10 0x00
  run_bind "$accepted"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"

  mv "$BK/p1" "$BK/p1-old"
  new_folder "$BK/p1"
  make_image "$BK/p1/flash.bin"
  poke "$BK/p1/flash.bin" 0x20 0x00
  cp -R "$BK/p1-old/$(basename "$accepted")" "$BK/p1/"
  run_bind "$accepted"
  [[ "$output" != *RBIND-OK* ]]
  refute_grep '^rbind' "$CALLS"
}

@test "bind and 8c: a rerun that fails its first checks still supersedes the earlier acceptance" {
  setup_8a
  accept_p1
  local accepted="$Q" failure
  for failure in s7r-checksum security; do
    case "$failure" in
      s7r-checksum)
        poke "$BK/s7r/flash-current.bin" 0x100 0xff
        touch -t 202612070000 "$BK/s7r/flash-current.bin"
        ;;
      security) sed -i.bak 's/Secure Boot: Disabled/Secure Boot: Enabled/' "$BK/p1/security-info.txt" ;;
    esac
    : >"$CALLS"
    run_8a_at "20261209-12000$([ "$failure" = security ] && echo 2 || echo 1)"
    [[ "$output" != *P1-VERIFIED* ]]
    refute_grep '^cardlab' "$CALLS"
    [ "$(attempt)" != "$accepted" ]
    run_bind "$accepted"
    [[ "$output" != *RBIND-OK* ]] || {
      echo "bound the earlier acceptance after a failed rerun ($failure)" >&2
      return 1
    }
    refute_grep '^rbind' "$CALLS"
  done
}

@test "8a acceptance: any single unexplained or blank-explained line is refused" {
  setup_8a
  run_8a
  [[ "$output" == *P1-VERIFIED* ]]
  Q="$(attempt)"
  local -a acct
  local entry suffix
  mapfile -t acct <"$Q/accounting.txt"
  [ "${#acct[@]}" -ge 4 ]
  for suffix in "" ":   "; do
    for entry in "${acct[@]}"; do
      {
        grep -vxF -- "$entry" "$Q/accounting.txt" | sed 's/$/: explained/'
        [ -z "$suffix" ] || printf '%s%s\n' "$entry" "$suffix"
      } >"$Q/accounting-review.txt"
      run_accept "$Q"
      [[ "$output" == *"UNEXPLAINED $entry"* && "$output" != *P1-ACCEPTED* ]] || {
        echo "accepted with '$entry' unexplained (suffix '$suffix')" >&2
        return 1
      }
    done
  done
  refute_exists "$Q/p1-accepted.txt"
}

@test "8a acceptance: P1's MAC record or any report changed since verification is refused" {
  setup_8a
  run_8a
  [[ "$output" == *P1-VERIFIED* ]]
  Q="$(attempt)"
  review_all "$Q"
  local f
  for f in ../mac.txt verify-vs-s7r.json compare-s7r.json compare-p0.json accounting.txt; do
    cp "$Q/$f" "$BATS_TEST_TMPDIR/saved"
    chmod u+w "$Q/$f"
    printf ' \n' >>"$Q/$f"
    run_accept "$Q"
    [[ "$output" != *P1-ACCEPTED* ]] || {
      echo "accepted after $f changed" >&2
      return 1
    }
    cp "$BATS_TEST_TMPDIR/saved" "$Q/$f"
  done
  run_accept "$Q"
  [[ "$output" == *P1-ACCEPTED* ]]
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

# Runs the 8h/8j comparison block of FOLDER (S, T, U or R4). 8j refuses an R4 that already holds a comparison
# (RT.51), so an earlier run's comparison and accounting are removed first, as a new 8j read would start without them.
run_checkpoint() {
  rm -f "$R4/compare.json" "$R4/unallocated.json" "$R4/accounting.txt"
  record_r4_read
  run_block "\"\$$1/compare.json\" > /dev/null && echo NO-NEW-COREDUMP"
}

@test "8h-8j: every comparison stops before NO-NEW-COREDUMP on a new crash dump" {
  local folder allowed
  new_folder "$BK/r3" && new_folder "$BK/s" && new_folder "$BK/t" && new_folder "$BK/u" && new_folder "$BK/r4"
  R3="$BK/r3" S="$BK/s" T="$BK/t" U="$BK/u" R4="$BK/r4"
  export R3 S T U R4
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 11}]}' >"$U/verify.json"
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 12}]}' >"$R4/verify.json"
  record_r4_read
  for folder in S T U R4; do
    case "$folder" in
      S) allowed="partition:spiffs partition:otadata" ;;
      R4) allowed="partition:mcdata partition:nvs" ;;
      *) allowed="partition:otadata partition:nvs" ;;
    esac
    # shellcheck disable=SC2086
    COMPARE_JSON="$(compare_json $allowed)"
    export COMPARE_JSON
    run_checkpoint "$folder"
    [[ "$output" == *COMPARE-OK* && "$output" == *UNALLOCATED-OK* && "$output" == *NO-NEW-COREDUMP* ]] || {
      echo "$folder: an allowed change failed: $output" >&2
      return 1
    }
    # shellcheck disable=SC2086
    COMPARE_JSON="$(compare_json $allowed partition:coredump)"
    export COMPARE_JSON
    run_checkpoint "$folder"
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
  record_r4_read
  COMPARE_JSON="$(CHANGED_FILE=/contacts3 compare_json partition:mcdata partition:nvs)"
  export COMPARE_JSON
  run_block '"$R4/compare.json" > /dev/null && echo NO-NEW-COREDUMP'
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  [[ "$output" == *"DIFF partition:mcdata"* ]]
  [[ "$output" == *"FILE /contacts3 in_u=true in_r4=true"* ]]
  [[ "$output" == *"FILES u=11 r4=14"* ]]
}

# --- 8j: the 8a reporting contract for the final accounting (RT.51) ---

# U and R4 as 8j's read leaves them: R4's verify.json and image listed in its SHA256SUMS.
setup_8j() {
  new_folder "$BK/u" && new_folder "$BK/r4"
  U="$BK/u" R4="$BK/r4"
  export U R4
  reset_8j_inputs
}

# The checkpoint record that 8j's read writes only after it passed: R4's image and verify.json in SHA256SUMS.
record_r4_read() {
  [ -e "$R4/flash-current.bin" ] || printf 'image\n' >"$R4/flash-current.bin"
  chmod 600 "$R4/SHA256SUMS" 2>/dev/null || true
  (cd "$R4" && shasum -a 256 flash-current.bin verify.json >SHA256SUMS)
}

# The normal 8j inputs again, in the existing U and R4.
reset_8j_inputs() {
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 11}]}' >"$U/verify.json"
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 14}]}' >"$R4/verify.json"
  record_r4_read
  COMPARE_JSON="$(CHANGED_FILE=/contacts3 compare_json partition:mcdata partition:nvs)"
  export COMPARE_JSON
}

run_8j() {
  run_block '"$R4/compare.json" > /dev/null && echo NO-NEW-COREDUMP'
}

run_8j_review() {
  run_block '"$R4/accounting.txt" "$R4/accounting-review.txt"'
}

# Removes the outputs of an earlier 8j comparison, as a new 8j read would start without them.
forget_8j() {
  rm -f "$R4/compare.json" "$R4/unallocated.json" "$R4/accounting.txt" "$R4/accounting-review.txt"
  record_r4_read
}

@test "8j (RT.51): every report is generated, printed and recorded before COMPARE-OK" {
  setup_8j
  run_8j
  [ "$status" -eq 0 ]
  [[ "$output" == *COMPARE-OK*UNALLOCATED-OK*NO-NEW-COREDUMP* ]]
  [ "$(cat "$R4/accounting.txt")" = "$(printf '%s\n' 'DIFF partition:nvs' 'DIFF partition:mcdata' 'FILE /contacts3 in_u=true in_r4=true' 'FILES u=11 r4=14')" ]
  [[ "$output" == *"DIFF partition:mcdata"*"FILES u=11 r4=14"*COMPARE-OK* ]]
  grep -q '  compare\.json$' "$R4/SHA256SUMS"
  grep -q '  unallocated\.json$' "$R4/SHA256SUMS"
  grep -q '  accounting\.txt$' "$R4/SHA256SUMS"
  (cd "$R4" && shasum -a 256 -c SHA256SUMS)
  [ "$(stat -c %a "$R4/accounting.txt" 2>/dev/null || stat -f %Lp "$R4/accounting.txt")" = 400 ]
}

@test "8j (RT.51): no changed region or file is a valid report, not a failure" {
  setup_8j
  COMPARE_JSON="$(compare_json)"
  export COMPARE_JSON
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 11}]}' >"$R4/verify.json"
  record_r4_read
  run_8j
  [ "$status" -eq 0 ]
  [[ "$output" == *COMPARE-OK*NO-NEW-COREDUMP* ]]
  [ "$(cat "$R4/accounting.txt")" = 'FILES u=11 r4=11' ]
  grep -q '  accounting\.txt$' "$R4/SHA256SUMS"
}

@test "8j (RT.51): each report that can't be generated, or an invalid count, stops before COMPARE-OK" {
  setup_8j
  local case
  for case in no-regions no-files bad-json u-verify-missing u-verify-bad u-count-missing r4-count-missing r4-count-text r4-count-fraction r4-other-label; do
    forget_8j
    setup_8j_case "$case"
    : >"$CALLS"
    run_8j
    [[ "$output" != *COMPARE-OK* && "$output" != *NO-NEW-COREDUMP* ]] || {
      echo "$case: accepted a report that couldn't be generated: $output" >&2
      return 1
    }
    grep -q '^cardlab image compare ' "$CALLS" || {
      echo "$case: never reached the comparison" >&2
      return 1
    }
    refute_grep '^cardlab image compare-unallocated' "$CALLS"
    refute_grep '  accounting\.txt$' "$R4/SHA256SUMS"
    reset_8j_inputs
  done
}

# One way a report can fail (reset_8j_inputs restores the normal inputs afterwards).
setup_8j_case() {
  case "$1" in
    no-regions) COMPARE_JSON='{"version": 1, "passed": true, "meshcore_files": []}' ;;
    no-files) COMPARE_JSON='{"version": 1, "passed": true, "regions": [{"name": "partition:mcdata", "equal": false}]}' ;;
    bad-json) COMPARE_JSON='{"version": 1, "passed": true, "regions": [' ;;
    u-verify-missing) rm "$U/verify.json" ;;
    u-verify-bad) printf '%s\n' '{"data_partitions": [' >"$U/verify.json" ;;
    u-count-missing) printf '%s\n' '{"data_partitions": [{"label": "mcdata"}]}' >"$U/verify.json" ;;
    r4-count-missing) printf '%s\n' '{"data_partitions": [{"label": "mcdata"}]}' >"$R4/verify.json" ;;
    r4-count-text) printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": "many"}]}' >"$R4/verify.json" ;;
    r4-count-fraction) printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 14.5}]}' >"$R4/verify.json" ;;
    r4-other-label) printf '%s\n' '{"data_partitions": [{"label": "spiffs", "files": 14}]}' >"$R4/verify.json" ;;
  esac
  # A count problem in R4's own report, recorded by its read, so the chain reaches the FILES check.
  case "$1" in r4-*) record_r4_read ;; esac
  export COMPARE_JSON
}

@test "8j (RT.51): a failed comparison stops before the reports" {
  setup_8j
  COMPARE_RC=1
  export COMPARE_RC
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_exists "$R4/accounting.txt"
  refute_grep '  compare\.json$' "$R4/SHA256SUMS"
  # The failed run's output stays private to the owner (umask 077).
  [ "$(stat -c %a "$R4/compare.json" 2>/dev/null || stat -f %Lp "$R4/compare.json")" = 600 ]
}

@test "8j (RT.51): a second run in the same R4 refuses before comparing, after a success or a failure" {
  setup_8j
  run_8j
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  local before
  before="$(folder_state "$R4")"
  : >"$CALLS"
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"
  [ "$(folder_state "$R4")" = "$before" ]

  forget_8j
  printf '%s\n' '{"data_partitions": [{"label": "mcdata"}]}' >"$R4/verify.json"
  record_r4_read
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  [ -e "$R4/accounting.txt" ]
  : >"$CALLS"
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"
  refute_grep '  accounting\.txt$' "$R4/SHA256SUMS"
}

@test "8j (RT.51): a rerun after a failed comparison refuses before comparing, and keeps its output" {
  setup_8j
  COMPARE_RC=1
  export COMPARE_RC
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  [ -e "$R4/compare.json" ]
  refute_exists "$R4/accounting.txt"
  local before
  before="$(folder_state "$R4")"
  COMPARE_RC=0
  export COMPARE_RC
  : >"$CALLS"
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"
  [ "$(folder_state "$R4")" = "$before" ]
}

@test "8j (RT.51): a region the allow-list refuses, or a failed unallocated check, records nothing and blocks the review" {
  setup_8j
  local failure
  for failure in allow-list unallocated; do
    forget_8j
    reset_8j_inputs
    case "$failure" in
      allow-list) COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)" ;;
      unallocated) UNALLOC_RC=1 ;;
    esac
    export COMPARE_JSON UNALLOC_RC
    run_8j
    [[ "$output" != *NO-NEW-COREDUMP* ]]
    [ -s "$R4/accounting.txt" ]
    if [ "$failure" = allow-list ]; then
      [[ "$output" == *"DIFF partition:spiffs"* && "$output" != *COMPARE-OK* ]]
    fi
    refute_grep '  accounting\.txt$' "$R4/SHA256SUMS"
    sed 's/$/: explained (synthetic)/' "$R4/accounting.txt" >"$R4/accounting-review.txt"
    run_8j_review
    [[ "$output" != *"accounting-review.txt: OK"* ]] || {
      echo "$failure: recorded a review of a refused comparison" >&2
      return 1
    }
    refute_grep 'accounting-review' "$R4/SHA256SUMS"
    UNALLOC_RC=0
    export UNALLOC_RC
  done
}

@test "8j (RT.51): the comparison and the review need the 8j read's checkpoint record" {
  setup_8j
  # The read failed after writing verify.json: no SHA256SUMS (it is written only with CHECKPOINT-OK).
  rm "$R4/SHA256SUMS"
  : >"$CALLS"
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"
  refute_exists "$R4/accounting.txt" "$R4/SHA256SUMS"

  # A list that doesn't cover verify.json (the report the comparison reads) isn't the read's record.
  (cd "$R4" && shasum -a 256 flash-current.bin >SHA256SUMS)
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"

  # verify.json changed after the read recorded it.
  record_r4_read
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 15}]}' >"$R4/verify.json"
  run_8j
  [[ "$output" == *FAILED* && "$output" != *COMPARE-OK* ]]
  refute_grep '^cardlab' "$CALLS"

  # A review over a list that holds the comparison's records but not the read's.
  forget_8j
  reset_8j_inputs
  run_8j
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  sed 's/$/: explained (synthetic)/' "$R4/accounting.txt" >"$R4/accounting-review.txt"
  grep -v -e '  verify\.json$' -e '  flash-current\.bin$' "$R4/SHA256SUMS" >"$R4/SHA256SUMS.new"
  mv "$R4/SHA256SUMS.new" "$R4/SHA256SUMS"
  run_8j_review
  [[ "$output" != *"accounting-review.txt: OK"* ]]
  refute_grep 'accounting-review' "$R4/SHA256SUMS"
}

@test "8j review (RT.51): refused when R4's recorded evidence changed since the comparison" {
  setup_8j
  run_8j
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  chmod 600 "$R4/accounting.txt"
  printf '%s\n' 'FILES u=11 r4=11' >"$R4/accounting.txt"
  printf '%s\n' 'FILES u=11 r4=11: explained (synthetic)' >"$R4/accounting-review.txt"
  run_8j_review
  [[ "$output" == *FAILED* && "$output" != *"accounting-review.txt: OK"* ]]
  refute_grep 'accounting-review' "$R4/SHA256SUMS"
}

@test "8j review (RT.51): recorded only when every reported line is explained" {
  setup_8j
  run_8j
  [[ "$output" == *NO-NEW-COREDUMP* ]]
  run_8j_review
  [[ "$output" != *"accounting-review.txt: OK"* ]]
  head -n 2 "$R4/accounting.txt" | sed 's/$/: explained (synthetic)/' >"$R4/accounting-review.txt"
  run_8j_review
  [[ "$output" == *"UNEXPLAINED FILE /contacts3"* && "$output" != *"accounting-review.txt: OK"* ]]
  sed 's/$/:   /' "$R4/accounting.txt" >"$R4/accounting-review.txt"
  run_8j_review
  [[ "$output" == *UNEXPLAINED* && "$output" != *"accounting-review.txt: OK"* ]]
  refute_grep 'accounting-review' "$R4/SHA256SUMS"
  sed 's/$/: explained (synthetic)/' "$R4/accounting.txt" >"$R4/accounting-review.txt"
  run_8j_review
  [ "$status" -eq 0 ]
  [[ "$output" == *"accounting-review.txt: OK"* ]]
  grep -q '  accounting-review\.txt$' "$R4/SHA256SUMS"
  [ "$(stat -c %a "$R4/accounting-review.txt" 2>/dev/null || stat -f %Lp "$R4/accounting-review.txt")" = 400 ]
  [ "$(stat -c %a "$R4/SHA256SUMS" 2>/dev/null || stat -f %Lp "$R4/SHA256SUMS")" = 400 ]
}

@test "8j review (RT.51): refused when the comparison didn't record its reports or found a coredump change" {
  setup_8j
  printf '%s\n' '{"data_partitions": [{"label": "mcdata"}]}' >"$R4/verify.json"
  record_r4_read
  run_8j
  [[ "$output" != *COMPARE-OK* ]]
  printf '%s\n' 'FILES u=11 r4=null: explained (synthetic)' >"$R4/accounting-review.txt"
  run_8j_review
  [[ "$output" != *"accounting-review.txt: OK"* ]]

  forget_8j
  reset_8j_inputs
  COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)"
  export COMPARE_JSON
  run_8j
  [[ "$output" == *UNALLOCATED-OK* && "$output" != *NO-NEW-COREDUMP* ]]
  grep -q '  accounting\.txt$' "$R4/SHA256SUMS"
  (cd "$R4" && shasum -a 256 -c SHA256SUMS)
  [ "$(stat -c %a "$R4/accounting.txt" 2>/dev/null || stat -f %Lp "$R4/accounting.txt")" = 400 ]
  sed 's/$/: explained (synthetic)/' "$R4/accounting.txt" >"$R4/accounting-review.txt"
  run_8j_review
  [[ "$output" != *"accounting-review.txt: OK"* ]]
  refute_grep 'accounting-review' "$R4/SHA256SUMS"
}

# --- 8c's write requires 8a's acceptance record ---

run_8c_write() {
  run_block SAFETY-READ-EQUALS-P1 "$PINNED_LAUNCHER_SHA=$LAUNCHER_SHA" ACCEPTANCE_DIR_NAME="$(basename "$1")"
}

@test "8c: the Launcher write runs only with P1's completed acceptance record" {
  setup_8c
  prepare_8a_inputs
  LAUNCHER="$P/launcher.bin"
  export LAUNCHER
  run_8a
  Q="$(attempt)"
  cp "$P1/flash.bin" "$FLASH_NOW"
  : >"$CALLS"
  run_8c_write "$Q"
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep '^esp' "$CALLS"
  refute_grep '^rgate' "$CALLS"
  local bad
  for bad in "" P1-VERIFIED "P1-ACCEPTED extra" P1-ACCEPTED; do
    printf '%s\n' "$bad" >"$Q/p1-accepted.txt"
    run_8c_write "$Q"
    [[ "$output" != *WRITE-COMPLETED* ]]
  done
  refute_grep '^esp' "$CALLS"
  rm "$Q/p1-accepted.txt"
  review_all "$Q"
  run_accept "$Q"
  [[ "$output" == *P1-ACCEPTED* ]]
  : >"$CALLS"
  for bad in "" P1-VERIFIED "P1-ACCEPTED extra"; do
    printf '%s\n' "$bad" >"$Q/p1-accepted.txt"
    run_8c_write "$Q"
    [[ "$output" != *WRITE-COMPLETED* ]]
  done
  refute_grep '^esp' "$CALLS"
  echo P1-ACCEPTED >"$Q/p1-accepted.txt"
  forget_runs stage8c
  run_8c_write "$Q"
  [[ "$output" == *SAFETY-READ-EQUALS-P1* ]]
  [[ "$output" == *WRITE-COMPLETED* ]]
  grep -q '^esp write-flash .* 0x0 .*-stage8c/launcher.bin$' "$CALLS"

  : >"$CALLS"
  poke "$FLASH_NOW" 0x700000 0x00
  forget_runs stage8c
  run_8c_write "$Q"
  [[ "$output" != *SAFETY-READ-EQUALS-P1* ]]
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep '^rgate' "$CALLS"
  refute_grep 'write-flash' "$CALLS"
}

@test "8c: a newer acceptance attempt or a P1 changed since acceptance writes nothing" {
  setup_8c
  prepare_8a_inputs
  LAUNCHER="$P/launcher.bin"
  export LAUNCHER
  accept_p1
  cp "$P1/flash.bin" "$FLASH_NOW"
  COMPARE_JSON="$(compare_json partition:spiffs partition:otadata)"
  export COMPARE_JSON
  run_8a_at 20261209-120001
  [[ "$output" != *P1-VERIFIED* ]]
  : >"$CALLS"
  run_8c_write "$Q"
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep '^esp' "$CALLS"
  rm -rf "$(attempt)"
  chmod 600 "$P1/flash.bin"
  poke "$P1/flash.bin" 0x10 0x00
  cp "$P1/flash.bin" "$FLASH_NOW"
  run_8c_write "$Q"
  [[ "$output" != *WRITE-COMPLETED* ]]
  refute_grep '^esp' "$CALLS"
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

@test "8e: no read without 8c's post-write record holding ONLY-LAUNCHER-CHANGED" {
  setup_8e
  rm "$L/launcher-ok.txt"
  run_8e
  [[ "$output" != *CHECKPOINT-OK* ]]
  refute_grep '^esp' "$CALLS"
  local bad
  for bad in "" FAILED "ONLY-LAUNCHER-CHANGED extra" POSTERASE-OK; do
    printf '%s\n' "$bad" >"$L/launcher-ok.txt"
    run_8e
    [[ "$output" != *CHECKPOINT-OK* ]] || {
      echo "accepted a record holding '$bad'" >&2
      return 1
    }
  done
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

setup_8e3() {
  new_folder "$BK/p1" && new_folder "$BK/e"
  P1="$BK/p1" E="$BK/e"
  BUILD="$BK/build"
  mkdir -m 700 "$BUILD"
  printf 'resident build\n' >"$BUILD/firmware.bin"
  FWSHA="$(shasum -a 256 <"$BUILD/firmware.bin" | cut -d' ' -f1)"
  printf '{"mode": "recipe", "deployment_candidate": true, "artifacts": {"firmware.bin": {"sha256": "%s"}}}\n' "$FWSHA" >"$BUILD/build-info.json"
  (cd "$BUILD" && shasum -a 256 firmware.bin build-info.json >SHA256SUMS)
  echo POSTERASE-OK >"$E/posterase-ok.txt"
  export P1 E BUILD FWSHA
}

run_8e3() {
  forget_runs stage8e3-deploy
  run_block DEPLOYMENT-CANDIDATE-OK SELECTED_BUILD_FOLDER="$BUILD" SELECTED_FIRMWARE_SHA256="$FWSHA"
}

@test "8e3: fgate and the write run only after 8e2's record holds POSTERASE-OK" {
  setup_8e3
  run_8e3
  [[ "$output" == *DEPLOYMENT-CANDIDATE-OK* ]]
  [[ "$output" == *WRITE-COMPLETED* ]]
  grep -q '^fgate$' "$CALLS"
  grep -q "^esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x170000 $BK/e/slot-artifact.bin$" "$CALLS"
  : >"$CALLS"
  local bad
  for bad in "" FAILED DEPLOY-OK "POSTERASE-OK extra"; do
    printf '%s\n' "$bad" >"$E/posterase-ok.txt"
    run_8e3
    [[ "$output" != *DEPLOYMENT-CANDIDATE-OK* ]] || {
      echo "accepted a record holding '$bad'" >&2
      return 1
    }
  done
  rm "$E/posterase-ok.txt"
  run_8e3
  [[ "$output" != *DEPLOYMENT-CANDIDATE-OK* ]]
  refute_grep fgate "$CALLS"
  refute_grep '^esp' "$CALLS"
}

@test "8e3: a failed fcheck, verify or unallocated check writes no deploy-ok.txt" {
  new_folder "$BK/p1" && new_folder "$BK/a" && new_folder "$BK/e"
  P1="$BK/p1" A="$BK/a" E="$BK/e"
  export P1 A E
  printf '%s\n' '{"artifact": {"sha256": "abc"}}' >"$E/slot-plan.json"
  make_image "$FLASH_NOW"
  local v
  for v in FCHECK_RC VERIFY_RC UNALLOC_RC; do
    forget_runs stage8e3-postdeploy
    FCHECK_RC=0 VERIFY_RC=0 UNALLOC_RC=0
    printf -v "$v" 1
    export FCHECK_RC VERIFY_RC UNALLOC_RC
    run_block "DEPLOY-OK | tee"
    [[ "$output" != *DEPLOY-OK* ]] || {
      echo "DEPLOY-OK after $v failed" >&2
      return 1
    }
    refute_exists "$BK"/*-stage8e3-postdeploy/deploy-ok.txt
  done
  grep -q '^fcheck ' "$CALLS"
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

@test "8f: records that don't hold their own marker don't count" {
  setup_8f
  : >"$CALLS"
  local bad
  for bad in "" FAILED DEPLOY-OK "POSTERASE-OK extra"; do
    printf '%s\n' "$bad" >"$E/posterase-ok.txt"
    forget_runs stage8f-write
    run_block volume-sha256sums-check.txt
    [[ "$output" != *WRITE-COMPLETED* ]]
  done
  echo POSTERASE-OK >"$E/posterase-ok.txt"
  for bad in "" FAILED POSTERASE-OK "DEPLOY-OK extra"; do
    printf '%s\n' "$bad" >"$D/deploy-ok.txt"
    forget_runs stage8f-write
    run_block volume-sha256sums-check.txt
    [[ "$output" != *WRITE-COMPLETED* ]]
  done
  refute_grep pgate "$CALLS"
  refute_grep 'write-flash' "$CALLS"
}

@test "8h-8j: each step's allow-list, unallocated check and expected app are enforced" {
  local folder previous app forbidden region allowed
  new_folder "$BK/r3" && new_folder "$BK/s" && new_folder "$BK/t" && new_folder "$BK/u" && new_folder "$BK/r4"
  R3="$BK/r3" S="$BK/s" T="$BK/t" U="$BK/u" R4="$BK/r4"
  export R3 S T U R4
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 11}]}' >"$U/verify.json"
  printf '%s\n' '{"data_partitions": [{"label": "mcdata", "files": 12}]}' >"$R4/verify.json"
  record_r4_read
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
      run_checkpoint "$folder"
      [[ "$output" != *COMPARE-OK* && "$output" != *NO-NEW-COREDUMP* ]] || {
        echo "$folder accepted a change in $region" >&2
        return 1
      }
    done
    COMPARE_JSON="$(compare_json "$allowed")"
    UNALLOC_RC=1
    export COMPARE_JSON UNALLOC_RC
    : >"$CALLS"
    run_checkpoint "$folder"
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
