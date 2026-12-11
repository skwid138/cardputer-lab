#!/usr/bin/env bats
# The recovery blocks of docs/guides/m5launcher-migration.md that issue #76 added or changed: the emergency
# rollback (with its gate-only twin), 7c and 7e with their Launcher variants, and the operational recovery point
# O1 (O1a-O1d and the binding's scratch rehearsal). Each block is extracted from the guide and run as the owner
# runs it, under zsh -f, after tools/recovery/recovery.sh is sourced: rgate, rbind, macrec and security_ok are the
# real helpers. esp and cardlab are stubs; python3, jq, shasum, cmp, realpath and the filesystem are real.
#
# The esp stub models the device as one file ($FLASH_NOW): a read copies it, verify-flash compares a file with it,
# and a write replaces it. The cardlab stub models the rollback-image check that rbind and rgate make (image verify
# --sha256sums): cardlab's own checksum-list match (the first line naming the image, as image.py's _sums_entry)
# and the layout, read from a tag byte in the synthetic image ('S' standalone, 'L' Launcher), which must match the
# context passed. Every other cardlab call returns the report and status a test sets; cardlab's own rules are
# tested in tools/cardlab/tests. Synthetic 8 MiB images and fake values only.
# The JSON reports below live in exported variables as data; nothing re-parses them as shell.
# shellcheck disable=SC2089,SC2090

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
GUIDE="$BATS_TEST_DIRNAME/../../../docs/guides/m5launcher-migration.md"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
O1_GUEST="1111111111111111111111111111111111111111111111111111111111111111"
LAUNCHER_ROLES="--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs"

# Markers: a string that occurs in exactly one block of the guide.
EMERGENCY='echo "ROLLBACK-SOURCE $B IMAGE $RBIMG PHASE $RPHASE"'
RESTORE_STANDALONE='--identity-source-partition spiffs > "$RV/verify.json"'
RESTORE_LAUNCHER='--identity-source-partition mcdata > "$RV/verify.json"'
FINAL_LAUNCHER='echo "$RV" > "$RF/restore-verification.txt"'
FINAL_REVIEW='echo RESTORED-STATE-OK | tee'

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
  VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [], \"guest\": {\"sha256\": \"$O1_GUEST\"}, \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 15}]}"
  VERIFY_RC=0
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs partition:spiffs)"
  COMPARE_RC=0
  UNALLOC_RC=0
  STUB_DIR="$BATS_TEST_TMPDIR"
  export LIB BK CALLS MAC_NOW FLASH_NOW VERIFY_JSON VERIFY_RC COMPARE_JSON COMPARE_RC UNALLOC_RC STUB_DIR
  cat >"$STUB_DIR/rollback_verify.py" <<'PY'
import hashlib, json, sys

image, sums, context, rc = sys.argv[1:5]
name = image.rsplit("/", 1)[-1]
blob = open(image, "rb").read()
recorded = None
for line in open(sums).read().splitlines():
    parts = line.split()
    if len(parts) >= 2 and parts[-1].lstrip("*").split("/")[-1] == name:
        recorded = parts[0].lower()
        break
layout = {b"S": "standalone", b"L": "launcher"}.get(blob[0x8000:0x8001])
contexts = {
    "standalone": "",
    "launcher": "--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs",
}
spiffs = {"type": "data", "subtype": "spiffs"}
tables = {
    "standalone": {"partitions": [dict(spiffs, label="spiffs")]},
    "launcher": {"partitions": [dict(spiffs, label="mcdata"), dict(spiffs, label="spiffs")]},
}
ok = (
    rc == "0"
    and len(blob) == 0x800000
    and recorded == hashlib.sha256(blob).hexdigest()
    and layout is not None
    and context == contexts[layout]
)
print(json.dumps({"version": 1, "passed": ok, "partition_table": tables.get(layout, {"partitions": []})}))
sys.exit(0 if ok else 1)
PY
  STUBS="$STUB_DIR/stubs.zsh"
  cat >"$STUBS" <<'ZSH'
source "$LIB"
date() {
  if [[ -n ${FAKE_DATE-} && "$*" == *"+%Y%m%d-%H%M%S"* ]]; then print -r -- "$FAKE_DATE"; else command date "$@"; fi
}
esp() {
  print -r -- "esp $*" >>"$CALLS"
  case "$1" in
    read-mac) print -r -- "MAC:                $MAC_NOW" ;;
    get-security-info)
      print -r -- "Secure Boot: ${SECURE_BOOT:-Disabled}"
      print -r -- 'Flash Encryption: Disabled'
      ;;
    read-flash) cp "$FLASH_NOW" "$4" ;;
    verify-flash) [[ -n ${VERIFY_FLASH_LIES-} ]] || cmp -s "$3" "$FLASH_NOW" ;;
    write-flash)
      cp "${@[-1]}" "$FLASH_NOW" || return 1
      print -r -- 'Wrote 8388608 bytes at 0x00000000 in 0.1 seconds (stub).'
      print -r -- 'Hash of data verified.'
      print -r -- 'Staying in bootloader.'
      ;;
    *) return 9 ;;
  esac
}
cardlab() {
  print -r -- "cardlab $*" >>"$CALLS"
  case "$1 $2" in
    "image verify")
      if [[ $4 == --sha256sums ]]; then
        python3 -I "$STUB_DIR/rollback_verify.py" "$3" "$5" "${(j: :)@[6,-1]}" "${ROLLBACK_VERIFY_RC:-0}"
        return
      fi
      print -r -- "$VERIFY_JSON"
      return $VERIFY_RC
      ;;
    "image compare") print -r -- "$COMPARE_JSON"; return $COMPARE_RC ;;
    "image compare-unallocated")
      if [[ $UNALLOC_RC == 0 ]]; then print -r -- '{"version": 1, "passed": true}'; else print -r -- '{"version": 1, "passed": false}'; fi
      return $UNALLOC_RC
      ;;
    *) return 9 ;;
  esac
}
[[ -z ${BLOCK_CWD-} ]] || cd "$BLOCK_CWD"
ZSH
}

# --- running guide blocks (as guide-stage8.bats does) ---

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

# The block containing MARKER, with OLD=NEW replacements (OLD=>NEW when OLD itself contains "="). Each OLD must
# occur in the block.
block_text() {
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
  printf '%s\n' "$block"
}

# Runs TEXT under zsh -f after the stubs.
run_text() {
  { cat "$STUBS"; printf '%s\n' "$1"; } >"$BATS_TEST_TMPDIR/block.zsh"
  run env -u PORT -u REPO zsh -f "$BATS_TEST_TMPDIR/block.zsh"
}

run_block() {
  local text
  text="$(block_text "$@")" || return 1
  run_text "$text"
}

# --- fixtures ---

# make_image FILE TAG SEED: an 8 MiB image with a byte pattern (SEED tells images apart) and the layout tag at 0x8000.
make_image() {
  python3 -I -c 'import sys; b = bytes((i * 7 + int(sys.argv[3])) % 251 for i in range(251)); d = bytearray((b * (0x800000 // 251 + 1))[:0x800000]); d[0x8000] = ord(sys.argv[2]); open(sys.argv[1], "wb").write(d)' "$1" "$2" "$3"
}

# poke FILE OFFSET VALUE: overwrite one byte.
poke() {
  python3 -I -c 'import sys; f = open(sys.argv[1], "r+b"); f.seek(int(sys.argv[2], 0)); f.write(bytes([int(sys.argv[3], 0)]))' "$1" "$2" "$3"
}

new_folder() {
  mkdir -m 700 "$1"
  printf '%s\n' "$FAKE_MAC" >"$1/mac.txt"
}

# compare_json [CHANGED_REGION ...]: a passing compare report in which only those regions differ.
# CHANGED_FILE, if set, is a MeshCore file that differs.
compare_json() {
  local changed=" $* " regions="" name files
  for name in bootloader partition_table partition:nvs partition:otadata partition:app0 partition:coredump \
    partition:meshco partition:mcdata partition:bitpir partition:spiffs; do
    case "$changed" in
      *" $name "*) regions="$regions{\"name\": \"$name\", \"equal\": false}," ;;
      *) regions="$regions{\"name\": \"$name\", \"equal\": true}," ;;
    esac
  done
  files='{"name": "/identity/_main.id", "equal": true, "in_a": true, "in_b": true}'
  if [ -n "${CHANGED_FILE-}" ]; then
    files="$files, {\"name\": \"$CHANGED_FILE\", \"equal\": false, \"in_a\": true, \"in_b\": true}"
  fi
  printf '{"version": 1, "passed": true, "regions": [%s], "meshcore_files": [%s]}\n' "${regions%,}" "$files"
}

# A standalone backup as runbook L1 leaves it: flash.bin, its SHA256SUMS and mac.txt. DIR SEED.
backup_folder() {
  new_folder "$1"
  make_image "$1/flash.bin" S "$2"
  (cd "$1" && shasum -a 256 flash.bin >SHA256SUMS)
  chmod 400 "$1/flash.bin" "$1/SHA256SUMS"
}

setup_p1() {
  P1="$BK/p1"
  backup_folder "$P1" 2
  export P1
}

# R4 as 8j left it: the read, the comparison's reports and the recorded review, all in SHA256SUMS.
setup_r4() {
  R4="$BK/r4"
  new_folder "$R4"
  make_image "$R4/flash-current.bin" L 4
  printf '%s\n' '{"version": 1, "passed": true, "data_partitions": [{"label": "mcdata", "files": 14}]}' >"$R4/verify.json"
  printf '%s\n' '{"version": 1, "passed": true}' >"$R4/compare.json"
  printf '%s\n' '{"version": 1, "passed": true}' >"$R4/unallocated.json"
  printf '%s\n' 'DIFF partition:mcdata' 'FILES u=11 r4=14' >"$R4/accounting.txt"
  sed 's/$/: synthetic/' "$R4/accounting.txt" >"$R4/accounting-review.txt"
  (cd "$R4" && shasum -a 256 flash-current.bin verify.json compare.json unallocated.json accounting.txt accounting-review.txt >SHA256SUMS)
  chmod 400 "$R4"/*
  export R4
}

# A Launcher-layout snapshot folder as O1a leaves it (made directly, for the emergency block's tests). DIR SEED.
snapshot_folder() {
  new_folder "$1"
  make_image "$1/flash-current.bin" L "$2"
  printf '%s\n' '{"version": 1, "passed": true}' >"$1/verify.json"
  (cd "$1" && shasum -a 256 flash-current.bin verify.json mac.txt >SHA256SUMS)
}

# Writes a review that explains every line of FOLDER's accounting.txt.
review_all() { sed 's/$/: explained (synthetic)/' "$1/accounting.txt" >"$1/accounting-review.txt"; }

# bind PHASE DIR IMAGE LAYOUT [MAC]: a session as rbind writes it, built independently of rbind.
bind() {
  local context=""
  if [ "$4" = launcher ]; then
    context=', "resident": "mcdata", "resident_size": "0x70000", "guest": "spiffs", "guest_size": "0x70000", "guest_filesystem": "littlefs"'
  fi
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261210T000000Z",
 "phase": "$1", "device_mac": "${5:-$FAKE_MAC}", "backup_dir": "$(realpath "$2")",
 "image": "$(realpath "$3")", "image_sha256": "$(shasum -a 256 <"$3" | cut -d' ' -f1)",
 "layout": "$4"$context}
JSON
  chmod 600 "$BK/recovery-session.json"
}

# O1 for the emergency tests: a snapshot folder bound for phase operational; the device holds another state.
setup_bound_o1() {
  O1="$BK/20261211-120000-operational-snapshot"
  snapshot_folder "$O1" 5
  bind operational "$O1" "$O1/flash-current.bin" launcher
  make_image "$FLASH_NOW" L 9
  export O1
}

# --- assertions ---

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

has() { [[ "$output" == *"$1"* ]] || { echo "not in the output: $1" >&2; return 1; }; }
lacks() { [[ "$output" != *"$1"* ]] || { echo "unexpected in the output: $1" >&2; return 1; }; }

folders() { # SUFFIX: how many folders in BK end with it
  find "$BK" -maxdepth 1 -name "*-$1" | wc -l | tr -d ' '
}

mode_of() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }

# The emergency block stopped before it created a folder or touched the device.
refused_early() {
  [ "$status" -ne 0 ] || { echo "the block succeeded: $output" >&2; return 1; }
  lacks ROLLBACK-SOURCE
  [ "$(folders emergency-restore)" = 0 ] || { echo "a folder was created" >&2; return 1; }
  refute_grep '^esp ' "$CALLS"
}

# The emergency block stopped in rgate's session check: after the safety read, before rgate's device checks.
refused_at_session() {
  [ "$status" -ne 0 ]
  has ROLLBACK-SOURCE
  lacks GATE-OK
  lacks WRITE-COMPLETED
  refute_grep 'write-flash' "$CALLS"
  refute_grep 'read-mac' "$CALLS"
  grep -q '^esp read-flash' "$CALLS"
}

# Each run gets its own folder time (unless the test sets FAKE_DATE): the blocks' mkdir deliberately has no -p, so
# two runs in the same second would collide.
RUN_N=0

run_emergency() { # PHASE FOLDER IMAGE
  RUN_N=$((RUN_N + 1))
  FAKE_DATE="${FAKE_DATE:-$(printf '20261211-15%04d' "$RUN_N")}" \
    run_block "$EMERGENCY" "SELECT_PHASE=$1" "SELECT_SOURCE_FOLDER=$2" "SELECT_IMAGE_NAME=$3"
}

# --- the emergency block: what it accepts ---

@test "emergency: P0 and P1 restore as standalone flash.bin images, as before (rehearsal, migration)" {
  local phase folder
  for phase in rehearsal migration; do
    folder="$BK/$phase-source"
    backup_folder "$folder" "$([ "$phase" = rehearsal ] && echo 1 || echo 2)"
    bind "$phase" "$folder" "$folder/flash.bin" standalone
    make_image "$FLASH_NOW" L 9
    : >"$CALLS"
    FAKE_DATE="20261211-12000$([ "$phase" = rehearsal ] && echo 1 || echo 2)" run_emergency "$phase" "$folder" flash.bin
    [ "$status" -eq 0 ]
    has "ROLLBACK-SOURCE $folder IMAGE flash.bin PHASE $phase"
    has "bound for phase $phase (standalone layout)"
    has GATE-OK
    has WRITE-COMPLETED
    has 'Hash of data verified.'
    grep -q "^esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 $folder/flash.bin$" "$CALLS"
    cmp -s "$folder/flash.bin" "$FLASH_NOW"
  done
}

@test "emergency: O1 restores as a Launcher-layout flash-current.bin for phase operational, and records all three choices" {
  setup_bound_o1
  FAKE_DATE=20261211-130000 run_emergency operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has "ROLLBACK-SOURCE $O1 IMAGE flash-current.bin PHASE operational"
  has "bound for phase operational (launcher layout)"
  has GATE-OK
  has WRITE-COMPLETED
  local p="$BK/20261211-130000-emergency-restore"
  [ "$(cat "$p/rollback-source.txt")" = "$O1" ]
  [ "$(cat "$p/rollback-image.txt")" = flash-current.bin ]
  [ "$(cat "$p/rollback-phase.txt")" = operational ]
  grep -q "^cardlab image verify $O1/flash-current.bin --sha256sums $O1/SHA256SUMS $LAUNCHER_ROLES$" "$CALLS"
  grep -q "^esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 $O1/flash-current.bin$" "$CALLS"
  cmp -s "$O1/flash-current.bin" "$FLASH_NOW"
}

@test "emergency: a disposable Launcher-layout checkpoint still restores under rehearsal (the S6 path)" {
  local c="$BK/disposable-checkpoint"
  snapshot_folder "$c" 6
  bind rehearsal "$c" "$c/flash-current.bin" launcher
  make_image "$FLASH_NOW" S 9
  run_emergency rehearsal "$c" flash-current.bin
  [ "$status" -eq 0 ]
  has "bound for phase rehearsal (launcher layout)"
  has WRITE-COMPLETED
  cmp -s "$c/flash-current.bin" "$FLASH_NOW"
}

# --- the emergency block: refused before any folder or device access ---

@test "emergency: the unedited block, or a phase outside the three, stops before any folder or device access" {
  setup_bound_o1
  run_block "$EMERGENCY"
  refused_early
  local phase
  for phase in restore Operational operational-1 end-state historical OPERATIONAL '""'; do
    run_emergency "$phase" "$O1" flash-current.bin
    refused_early || {
      echo "phase $phase was not refused" >&2
      return 1
    }
  done
}

@test "emergency: an image name other than exactly flash.bin or flash-current.bin stops early, even a listed file" {
  setup_bound_o1
  local name
  for name in verify.json mac.txt SHA256SUMS ./flash-current.bin "$O1/flash-current.bin" \
    "../$(basename "$O1")/flash-current.bin" sub/flash-current.bin flash-current.bin/ Flash-current.bin flash flash-current; do
    run_emergency operational "$O1" "$name"
    refused_early || {
      echo "image name $name was not refused" >&2
      return 1
    }
  done
}

@test "emergency: a relative source folder stops early, even one that resolves" {
  setup_bound_o1
  BLOCK_CWD="$BK"
  export BLOCK_CWD
  run_emergency operational "$(basename "$O1")" flash-current.bin
  refused_early
  run_emergency operational "./$(basename "$O1")" flash-current.bin
  refused_early
}

@test "emergency: a missing image, mac.txt or SHA256SUMS stops early (flash.bin named in O1's folder)" {
  setup_bound_o1
  run_emergency operational "$O1" flash.bin
  refused_early
  mv "$O1/mac.txt" "$O1/mac.txt.away"
  run_emergency operational "$O1" flash-current.bin
  refused_early
  : >"$O1/mac.txt"
  run_emergency operational "$O1" flash-current.bin
  refused_early
  mv "$O1/mac.txt.away" "$O1/mac.txt"
  mv "$O1/SHA256SUMS" "$O1/SHA256SUMS.away"
  run_emergency operational "$O1" flash-current.bin
  refused_early
  mv "$O1/SHA256SUMS.away" "$O1/SHA256SUMS"
  mv "$O1/flash-current.bin" "$O1/flash-current.bin.away"
  run_emergency operational "$O1" flash-current.bin
  refused_early
  mv "$O1/flash-current.bin.away" "$O1/flash-current.bin"
  run_emergency operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has WRITE-COMPLETED
}

# write_sums DIR LINE...: replaces DIR's SHA256SUMS with exactly these lines (printf %s, so \r and the like stay).
write_sums() {
  local dir="$1"
  shift
  printf '%s' "$@" >"$dir/SHA256SUMS"
}

@test "emergency: an image missing from SHA256SUMS, or listed twice or in another spelling, stops early" {
  setup_bound_o1
  local img ver mac
  img="$(shasum -a 256 "$O1/flash-current.bin" | cut -d' ' -f1)"
  ver="$(shasum -a 256 "$O1/verify.json" | cut -d' ' -f1)"
  mac="$(shasum -a 256 "$O1/mac.txt" | cut -d' ' -f1)"
  local -a cases=(
    "$ver  verify.json"$'\n'"$mac  mac.txt"$'\n'
    "$img  flash-current.bin"$'\n'"$img  flash-current.bin"$'\n'
    "$img  flash-current.bin"$'\n'"$ver  verify.json"$'\n'"$img  flash-current.bin"$'\n'
    "$img  ./flash-current.bin"$'\n'"$img  flash-current.bin"$'\n'
    "$img  flash-current.bin"$'\n'"$img *flash-current.bin"$'\n'
    "$img *flash-current.bin"$'\n'
    "$img  sub/flash-current.bin"$'\n'
  )
  local entry
  for entry in "${cases[@]}"; do
    write_sums "$O1" "$entry"
    run_emergency operational "$O1" flash-current.bin
    refused_early || {
      echo "not refused: $entry" >&2
      return 1
    }
  done
  write_sums "$O1" "$img  flash-current.bin"$'\n'"$ver  verify.json"$'\n'
  run_emergency operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has WRITE-COMPLETED
}

@test "emergency: a malformed SHA256SUMS stops early, even when the image's own line is well formed" {
  setup_bound_o1
  local img ver upper
  img="$(shasum -a 256 "$O1/flash-current.bin" | cut -d' ' -f1)"
  ver="$(shasum -a 256 "$O1/verify.json" | cut -d' ' -f1)"
  upper="$(printf '%s' "$img" | tr a-f A-F)"
  local -a cases=(
    ""
    $'\n'
    "$upper  flash-current.bin"$'\n'
    "$img flash-current.bin"$'\n'
    "${img:1}  flash-current.bin"$'\n'
    "$img  flash-current.bin"$'\r\n'
    "$img  flash-current.bin "$'\n'
    " $img  flash-current.bin"$'\n'
    "$img  flash-current.bin"$'\n\n'"$ver  verify.json"$'\n'
    "$img  flash-current.bin"$'\n'"garbage"$'\n'
    "$img  flash-current.bin"$'\n'"$ver  verify .json"$'\n'
    "$img  flash-current.bin"$'\n'"$ver  ve"$'\xc3\xa9'"rify.json"$'\n'
  )
  local entry
  for entry in "${cases[@]}"; do
    write_sums "$O1" "$entry"
    run_emergency operational "$O1" flash-current.bin
    refused_early || {
      echo "not refused: $(printf '%q' "$entry")" >&2
      return 1
    }
  done
  write_sums "$O1" "$img  flash-current.bin"
  run_emergency operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has WRITE-COMPLETED
}

# --- the emergency block: refused before any write (the real rgate's session check) ---

@test "emergency: P1 for migration while O1 is bound for operational is refused before any write" {
  setup_p1
  setup_bound_o1
  run_emergency migration "$P1" flash.bin
  refused_at_session
  has "is for phase 'operational', not 'migration'"
  run_emergency operational "$P1" flash.bin
  refused_at_session
  has "B is not the session's rollback source"
}

@test "emergency: R4, or another listed image, while O1 is bound is refused before any write" {
  setup_r4
  setup_bound_o1
  run_emergency operational "$R4" flash-current.bin
  refused_at_session
  has "B is not the session's rollback source"
  /bin/cp "$O1/flash-current.bin" "$O1/flash.bin"
  (cd "$O1" && shasum -a 256 flash-current.bin flash.bin verify.json mac.txt >SHA256SUMS)
  run_emergency operational "$O1" flash.bin
  refused_at_session
  has "IMG is not the session's rollback image"
}

@test "emergency: O1 changed since binding, even with its SHA256SUMS updated, is refused before any write" {
  setup_bound_o1
  poke "$O1/flash-current.bin" 0x100 0x00
  (cd "$O1" && shasum -a 256 flash-current.bin verify.json mac.txt >SHA256SUMS)
  run_emergency operational "$O1" flash-current.bin
  refused_at_session
  has "SHA-256 differs from the one bound"
}

@test "emergency: a session for another device, a missing session or O1 typed while P1 is still bound is refused" {
  setup_p1
  setup_bound_o1
  bind operational "$O1" "$O1/flash-current.bin" launcher "$OTHER_MAC"
  run_emergency operational "$O1" flash-current.bin
  refused_at_session
  has "binds another device"
  rm "$BK/recovery-session.json"
  run_emergency operational "$O1" flash-current.bin
  refused_at_session
  has "no recovery session"
  bind migration "$P1" "$P1/flash.bin" standalone
  run_emergency operational "$O1" flash-current.bin
  refused_at_session
  has "is for phase 'migration', not 'operational'"
}

# --- the gate-only twin (O1e) ---

# The documented twin: the block up to rgate, with rgate's trailing " &&" and the lines after it removed.
twin_text() {
  printf '%s\n' "$1" | awk '$0 == "rgate &&" { print "rgate"; exit } { print }'
}

run_twin() { # PHASE FOLDER IMAGE
  RUN_N=$((RUN_N + 1))
  FAKE_DATE="${FAKE_DATE:-$(printf '20261211-16%04d' "$RUN_N")}" \
    run_text "$(twin_text "$(block_text "$EMERGENCY" "SELECT_PHASE=$1" "SELECT_SOURCE_FOLDER=$2" "SELECT_IMAGE_NAME=$3")")"
}

@test "gate-only twin: exactly three lines follow rgate, and the twin passes O1 on the device without writing" {
  setup_bound_o1
  local block
  block="$(block_text "$EMERGENCY")"
  [ "$(printf '%s\n' "$block" | awk 'f { n++ } $0 == "rgate &&" { f = 1 } END { print n }')" = 3 ]
  local before
  before="$(shasum -a 256 "$FLASH_NOW")"
  run_twin operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has "ROLLBACK-SOURCE $O1 IMAGE flash-current.bin PHASE operational"
  has "bound for phase operational (launcher layout)"
  has GATE-OK
  lacks WRITE-COMPLETED
  refute_grep 'write-flash' "$CALLS"
  grep -q '^esp read-mac' "$CALLS"
  [ "$(shasum -a 256 "$FLASH_NOW")" = "$before" ]
  local p
  p="$(find "$BK" -maxdepth 1 -name '*-emergency-restore')"
  [ -f "$p/flash-current.bin" ] && [ -f "$p/safety-read.sha256" ]
  refute_exists "$p/write-flash.log"
}

@test "gate-only twin: the negative cases are refused without a write" {
  setup_p1
  setup_r4
  setup_bound_o1
  run_twin migration "$P1" flash.bin
  refused_at_session
  has "is for phase 'operational', not 'migration'"
  run_twin operational "$R4" flash-current.bin
  refused_at_session
  has "B is not the session's rollback source"
  refute_grep 'write-flash' "$CALLS"
  refute_grep 'read-mac' "$CALLS"
}

# --- 7c: the exact restoration before boot ---

run_restore_launcher() { # FOLDER IMAGE
  run_block "$RESTORE_LAUNCHER" "SELECT_SOURCE_FOLDER=$1" "SELECT_IMAGE_NAME=$2"
}

# The device as an emergency rollback to O1 leaves it.
restored_o1() {
  setup_bound_o1
  /bin/cp "$O1/flash-current.bin" "$FLASH_NOW"
  chmod 600 "$FLASH_NOW"
}

@test "7c Launcher variant: RESTORE-OK after a byte-identical readback, with the roles and O1's own identity" {
  setup_p1
  restored_o1
  FAKE_DATE=20261211-140000 run_restore_launcher "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  has RESTORE-OK
  local rv="$BK/20261211-140000-postrestore"
  [ "$(cat "$rv/restore-ok.txt")" = RESTORE-OK ]
  cmp -s "$O1/flash-current.bin" "$rv/flash-current.bin"
  grep -q "^cardlab image verify $rv/flash-current.bin $LAUNCHER_ROLES --identity-source $O1/flash-current.bin --identity-source-partition mcdata$" "$CALLS"
  grep -q "^cardlab image compare $O1/flash-current.bin $rv/flash-current.bin $LAUNCHER_ROLES$" "$CALLS"
  refute_grep "identity-source $P1" "$CALLS"
  refute_grep 'expect-boot-b' "$CALLS"
}

@test "7c standalone: RESTORE-OK for P1 with no roles and P1's own identity" {
  setup_p1
  bind migration "$P1" "$P1/flash.bin" standalone
  /bin/cp "$P1/flash.bin" "$FLASH_NOW"
  chmod 600 "$FLASH_NOW"
  FAKE_DATE=20261211-140000 run_block "$RESTORE_STANDALONE" "SELECT_SOURCE_FOLDER=$P1" SELECT_IMAGE_NAME=flash.bin
  [ "$status" -eq 0 ]
  has RESTORE-OK
  local rv="$BK/20261211-140000-postrestore"
  [ "$(cat "$rv/restore-ok.txt")" = RESTORE-OK ]
  grep -q "^cardlab image verify $rv/flash-current.bin --identity-source $P1/flash.bin --identity-source-partition spiffs$" "$CALLS"
  grep -q "^cardlab image compare $P1/flash.bin $rv/flash-current.bin$" "$CALLS"
}

@test "7c standalone: a readback that differs by one byte withholds RESTORE-OK, even when verify-flash passes" {
  setup_p1
  bind migration "$P1" "$P1/flash.bin" standalone
  /bin/cp "$P1/flash.bin" "$FLASH_NOW"
  chmod 600 "$FLASH_NOW"
  poke "$FLASH_NOW" 0x200 0x00
  VERIFY_FLASH_LIES=1
  export VERIFY_FLASH_LIES
  run_block "$RESTORE_STANDALONE" "SELECT_SOURCE_FOLDER=$P1" SELECT_IMAGE_NAME=flash.bin
  lacks RESTORE-OK
  refute_exists "$BK"/*-postrestore/restore-ok.txt
  refute_grep '^cardlab' "$CALLS"
}

# No RESTORE-OK and no restore-ok.txt from the last run of 7c's Launcher variant.
no_restore_ok() {
  lacks RESTORE-OK
  refute_exists "$BK"/*-postrestore/restore-ok.txt
}

@test "7c Launcher variant: a flash that isn't the image, or a readback that differs by one byte, withholds RESTORE-OK" {
  restored_o1
  poke "$FLASH_NOW" 0x200 0x00
  run_restore_launcher "$O1" flash-current.bin
  no_restore_ok
  rm -rf "$BK"/*-postrestore
  : >"$CALLS"
  VERIFY_FLASH_LIES=1
  export VERIFY_FLASH_LIES
  run_restore_launcher "$O1" flash-current.bin
  no_restore_ok
  grep -q "^esp read-flash" "$CALLS"
  refute_grep '^cardlab' "$CALLS"
}

@test "7c Launcher variant: a failed role-aware verify or compare, another device or enabled security withholds RESTORE-OK" {
  restored_o1
  local failure
  for failure in verify compare mac security; do
    rm -rf "$BK"/*-postrestore
    VERIFY_RC=0 COMPARE_RC=0 MAC_NOW="$FAKE_MAC" SECURE_BOOT=Disabled
    case "$failure" in
      verify) VERIFY_RC=1 ;;
      compare) COMPARE_RC=1 ;;
      mac) MAC_NOW="$OTHER_MAC" ;;
      security) SECURE_BOOT=Enabled ;;
    esac
    export VERIFY_RC COMPARE_RC MAC_NOW SECURE_BOOT
    run_restore_launcher "$O1" flash-current.bin
    no_restore_ok || {
      echo "RESTORE-OK despite a failed $failure" >&2
      return 1
    }
  done
}

@test "7c (both variants): unedited placeholders, a missing image or a missing MAC record stop before the device" {
  restored_o1
  run_block "$RESTORE_LAUNCHER"
  [ "$status" -ne 0 ]
  run_block "$RESTORE_STANDALONE"
  [ "$status" -ne 0 ]
  run_restore_launcher "$O1" flash.bin
  [ "$status" -ne 0 ]
  mv "$O1/mac.txt" "$O1/mac.txt.away"
  run_restore_launcher "$O1" flash-current.bin
  [ "$status" -ne 0 ]
  refute_grep '^esp ' "$CALLS"
  [ "$(folders postrestore)" = 0 ]
}

# --- 7e, Launcher variant: the runtime changes after boot, accounted ---

# A passed 7c Launcher variant (RV), then the device after 7d's boots: allowed runtime changes. Sets RV.
booted_after_restore() {
  restored_o1
  FAKE_DATE=20261211-140000 run_restore_launcher "$O1" flash-current.bin
  has RESTORE-OK
  RV="$BK/20261211-140000-postrestore"
  poke "$FLASH_NOW" 0x300000 0x00
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs)"
  VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [], \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 16}]}"
  export COMPARE_JSON VERIFY_JSON
  : >"$CALLS"
}

run_final() { # [FOLDER IMAGE]
  run_block "$FINAL_LAUNCHER" "SELECT_SOURCE_FOLDER=${1:-$O1}" "SELECT_IMAGE_NAME=${2:-flash-current.bin}" \
    RESTORE_VERIFICATION_DIR_NAME="$(basename "$RV")"
}

final_folder() { find "$BK" -maxdepth 1 -name '*-restored-final' | sort | tail -n 1; }

@test "7e Launcher variant: allowed runtime changes are reported, recorded and pass up to NO-NEW-COREDUMP" {
  booted_after_restore
  run_final
  [ "$status" -eq 0 ]
  [[ "$output" == *COMPARE-OK*UNALLOCATED-OK*NO-NEW-COREDUMP* ]]
  has "DIFF partition:mcdata"
  has "FILE /msgs in_image=true in_final=true"
  has "FILES image=15 final=16"
  local rf
  rf="$(final_folder)"
  [ "$(cat "$rf/restore-verification.txt")" = "$RV" ]
  grep -q '  accounting\.txt$' "$rf/SHA256SUMS"
  (cd "$rf" && shasum -a 256 -c SHA256SUMS)
  [ "$(mode_of "$rf/accounting.txt")" = 400 ]
  grep -q "^cardlab image compare $O1/flash-current.bin $rf/flash-current.bin $LAUNCHER_ROLES --expect-boot-b meshco$" "$CALLS"
  grep -q "^cardlab image verify $rf/flash-current.bin $LAUNCHER_ROLES --identity-source $O1/flash-current.bin --identity-source-partition mcdata$" "$CALLS"
  grep -q "^cardlab image compare-unallocated $O1/flash-current.bin $rf/flash-current.bin$" "$CALLS"
}

@test "7e Launcher variant: it starts only from 7c's passed record for this image" {
  booted_after_restore
  local bad
  for bad in "" FAILED "RESTORE-OK extra" restore-ok; do
    chmod 600 "$RV/restore-ok.txt"
    printf '%s\n' "$bad" >"$RV/restore-ok.txt"
    run_final
    lacks COMPARE-OK
    [ "$(folders restored-final)" = 0 ] || {
      echo "a final read started with a record holding '$bad'" >&2
      return 1
    }
  done
  rm "$RV/restore-ok.txt"
  run_final
  [ "$(folders restored-final)" = 0 ]
  printf '%s\n' RESTORE-OK >"$RV/restore-ok.txt"
  setup_p1
  run_final "$P1" flash.bin
  [ "$(folders restored-final)" = 0 ]
  refute_grep '^esp ' "$CALLS"
}

@test "7e Launcher variant: a guest or code change, a crash dump or an unallocated change is a finding" {
  booted_after_restore
  local case_
  for case_ in guest code coredump unallocated report device; do
    rm -rf "$BK"/*-restored-final
    : >"$CALLS"
    COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs)" COMPARE_RC=0 UNALLOC_RC=0 MAC_NOW="$FAKE_MAC"
    VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [], \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 16}]}"
    case "$case_" in
      guest) COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)" ;;
      code) COMPARE_JSON="$(compare_json partition:mcdata partition:meshco)" COMPARE_RC=1 ;;
      coredump) COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)" ;;
      unallocated) UNALLOC_RC=1 ;;
      report) VERIFY_JSON='{"version": 1, "passed": true, "checks": [], "data_partitions": [{"label": "mcdata"}]}' ;;
      device) MAC_NOW="$OTHER_MAC" ;;
    esac
    export COMPARE_JSON COMPARE_RC UNALLOC_RC VERIFY_JSON MAC_NOW
    run_final
    lacks NO-NEW-COREDUMP
    case "$case_" in
      coredump) has COMPARE-OK && has UNALLOCATED-OK ;;
      unallocated) has COMPARE-OK && lacks UNALLOCATED-OK ;;
      report) lacks COMPARE-OK && grep -qx 'FILES image=15 final=null' "$(final_folder)/accounting.txt" ;;
      device) lacks COMPARE-OK && refute_grep '^esp read-flash.*restored-final' "$CALLS" ;;
      *) lacks COMPARE-OK ;;
    esac
  done
}

run_final_review() { run_block "$FINAL_REVIEW" RESTORED_FINAL_DIR_NAME="$(basename "$1")"; }

@test "7e review: RESTORED-STATE-OK only when every line is explained and nothing changed since" {
  booted_after_restore
  run_final
  has NO-NEW-COREDUMP
  local rf
  rf="$(final_folder)"
  grep -v '^DIFF partition:nvs' "$rf/accounting.txt" | sed 's/$/: explained (synthetic)/' >"$rf/accounting-review.txt"
  run_final_review "$rf"
  lacks RESTORED-STATE-OK
  has "UNEXPLAINED DIFF partition:nvs"
  refute_exists "$rf/restored-state-ok.txt"
  sed 's/$/: explained (synthetic)/' "$rf/accounting.txt" >"$rf/accounting-review.txt"
  chmod 600 "$rf/verify.json"
  printf '%s\n' '{"changed": true}' >"$rf/verify.json"
  run_final_review "$rf"
  lacks RESTORED-STATE-OK
  refute_exists "$rf/restored-state-ok.txt"
  printf '%s\n' "$VERIFY_JSON" >"$rf/verify.json"
  run_final_review "$rf"
  [ "$status" -eq 0 ]
  has RESTORED-STATE-OK
  [ "$(cat "$rf/restored-state-ok.txt")" = RESTORED-STATE-OK ]
  grep -q '  accounting-review\.txt$' "$rf/SHA256SUMS"
}

@test "7e review: a crash dump, or a comparison that recorded nothing, records no success" {
  booted_after_restore
  COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)"
  export COMPARE_JSON
  run_final
  has COMPARE-OK
  lacks NO-NEW-COREDUMP
  local rf
  rf="$(final_folder)"
  sed 's/$/: explained (synthetic)/' "$rf/accounting.txt" >"$rf/accounting-review.txt"
  run_final_review "$rf"
  lacks RESTORED-STATE-OK
  rm -rf "$BK"/*-restored-final
  COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)"
  export COMPARE_JSON
  run_final
  lacks COMPARE-OK
  rf="$(final_folder)"
  sed 's/$/: explained (synthetic)/' "$rf/accounting.txt" >"$rf/accounting-review.txt"
  run_final_review "$rf"
  lacks RESTORED-STATE-OK
  refute_exists "$rf/restored-state-ok.txt"
}

@test "7e review: a record that doesn't list verify.json or accounting.txt records no success" {
  booted_after_restore
  run_final
  has NO-NEW-COREDUMP
  local rf missing
  rf="$(final_folder)"
  review_all "$rf"
  chmod u+w "$rf/SHA256SUMS"
  cp "$rf/SHA256SUMS" "$rf/SHA256SUMS.full"
  for missing in verify.json accounting.txt; do
    grep -v "  $missing\$" "$rf/SHA256SUMS.full" >"$rf/SHA256SUMS"
    run_final_review "$rf"
    lacks RESTORED-STATE-OK || {
      echo "recorded a success without $missing in the record" >&2
      return 1
    }
  done
  cp "$rf/SHA256SUMS.full" "$rf/SHA256SUMS"
  run_final_review "$rf"
  has RESTORED-STATE-OK
}
