#!/usr/bin/env bats
# The recovery blocks of docs/guides/m5launcher-migration.md that issue #76 added or changed: the emergency
# rollback (with its gate-only twin), 7c and 7e with their Launcher variants, and the operational recovery point
# O1 (O1a-O1d and the binding's scratch rehearsal). Each block is extracted from the guide and run as the owner
# runs it, under zsh -f, after tools/recovery/recovery.sh is sourced: rgate, rbind, macrec and security_ok are the
# real helpers. esp and cardlab are stubs; python3, jq, shasum, cmp, realpath and the filesystem are real.
#
# The esp stub models the device as one file ($FLASH_NOW): a read copies it, verify-flash compares a file with it
# (the file's own length, as esptool does), and a write replaces it; fault modes inject failed, corrupt, truncated
# or stale reads and failed writes. The cardlab stub is a small model (cardlab_model.py below): an image's layout is
# a tag byte in the synthetic image ('S' standalone, 'L' Launcher), roles must match it, and the rollback-image
# check that rbind and rgate make also models cardlab's checksum-list match. Reports are the ones a test sets;
# cardlab's own rules are tested in tools/cardlab/tests. Synthetic 8 MiB images and fake values only.
# The JSON reports below live in exported variables as data; nothing re-parses them as shell.
# shellcheck disable=SC2089,SC2090

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
GUIDE="$BATS_TEST_DIRNAME/../../../docs/guides/m5launcher-migration.md"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
O1_GUEST="1111111111111111111111111111111111111111111111111111111111111111"
LAUNCHER_ROLES="--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs"

# Markers: a string that occurs in exactly one block of the guide.
EMERGENCY='-emergency-restore" && mkdir'
RESTORE_STANDALONE='--identity-source-partition spiffs > "$RV/verify.json"'
RESTORE_LAUNCHER='--identity-source-partition mcdata > "$RV/verify.json"'
FINAL_LAUNCHER='echo "$RV" > "$RF/restore-verification.txt"'
FINAL_REVIEW='echo RESTORED-STATE-OK | tee'
# What 7e's final read records in its SHA256SUMS, in its order; the review adds accounting-review.txt.
FINAL_SUMS="flash-current.bin verify.json compare.json unallocated.json accounting.txt restore-verification.txt"
TWIN='echo SESSION-MATCHES-SELECTION'
O1A='echo NEWEST-SNAPSHOT'
O1B='echo O1-COMPARED | tee'
O1C='echo O1-ACCEPTED | tee'
O1D='^umask 077 && W='
DRYBIND='BK=DRY_FOLDER'
DRYRUN='echo DRYRUN-READY'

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
  VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [{\"name\": \"identity_matches_source\", \"passed\": true}], \"guest\": {\"sha256\": \"$O1_GUEST\"}, \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 15}]}"
  VERIFY_RC=0
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs partition:spiffs)"
  COMPARE_RC=0
  UNALLOC_RC=0
  STUB_DIR="$BATS_TEST_TMPDIR"
  export LIB BK CALLS MAC_NOW FLASH_NOW VERIFY_JSON VERIFY_RC COMPARE_JSON COMPARE_RC UNALLOC_RC STUB_DIR
  cat >"$STUB_DIR/cardlab_model.py" <<'PY'
# The cardlab stub: a small model of what these blocks rely on, never cardlab's own parsing (tools/cardlab/tests).
# An image is valid when it is 8 MiB with a layout tag at 0x8000 ('S' standalone, 'L' Launcher). Roles must be
# given exactly for a Launcher image, and an identity source must be another valid image named with its own
# layout's partition. The rollback-image check (verify --sha256sums, as rbind and rgate call it) also models
# cardlab's checksum-list match: the first line naming the image (image.py _sums_entry). Every other call prints
# the report a test sets, with "passed" false when the model or the test's status (VERIFY_RC, COMPARE_RC,
# UNALLOC_RC) says so.
import hashlib, json, os, sys

SIZE = 0x800000
ROLES = ["--resident", "mcdata", "--resident-size", "0x70000", "--guest", "spiffs", "--guest-size", "0x70000",
         "--guest-filesystem", "littlefs"]
SPIFFS = {"type": "data", "subtype": "spiffs"}
TABLES = {"S": {"partitions": [dict(SPIFFS, label="spiffs")]},
          "L": {"partitions": [dict(SPIFFS, label="mcdata"), dict(SPIFFS, label="spiffs")]}}


def image(path):
    try:
        blob = open(path, "rb").read()
    except OSError:
        return None, b""
    tag = blob[0x8000:0x8001].decode("latin-1") if len(blob) == SIZE else ""
    return (tag if tag in ("S", "L") else None), blob


def roles_ok(tag, args):
    has = any(args[i:i + len(ROLES)] == ROLES for i in range(len(args)))
    return has if tag == "L" else "--resident" not in args


def opt(args, name):
    return args[args.index(name) + 1] if name in args[:-1] else None


def emit(variable, ok, rc_variable, extra=None):
    ok = ok and os.environ.get(rc_variable, "0") == "0"
    report = json.loads(os.environ[variable])
    report.update(extra or {})
    if not ok:
        report["passed"] = False
    print(json.dumps(report))
    sys.exit(0 if ok else 1)


command, args = sys.argv[1:3], sys.argv[3:]
if command == ["image", "verify"] and args[1:2] == ["--sha256sums"]:
    tag, blob = image(args[0])
    name = args[0].rsplit("/", 1)[-1]
    recorded = None
    for line in open(args[2]).read().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*").split("/")[-1] == name:
            recorded = parts[0].lower()
            break
    ok = (os.environ.get("ROLLBACK_VERIFY_RC", "0") == "0" and tag is not None
          and recorded == hashlib.sha256(blob).hexdigest() and args[3:] == (ROLES if tag == "L" else []))
    print(json.dumps({"version": 1, "passed": ok, "partition_table": TABLES.get(tag, {"partitions": []})}))
    sys.exit(0 if ok else 1)
if command == ["image", "verify"]:
    tag, _ = image(args[0])
    ok = tag is not None and roles_ok(tag, args[1:])
    source = opt(args, "--identity-source")
    if source is not None:
        source_tag, _ = image(source)
        ok = (ok and source_tag is not None and os.path.realpath(source) != os.path.realpath(args[0])
              and opt(args, "--identity-source-partition") == {"S": "spiffs", "L": "mcdata"}[source_tag])
    emit("VERIFY_JSON", ok, "VERIFY_RC")
if command == ["image", "compare"]:
    tag_a, blob_a = image(args[0])
    tag_b, blob_b = image(args[1])
    digests = {"a": {"sha256": hashlib.sha256(blob_a).hexdigest()}, "b": {"sha256": hashlib.sha256(blob_b).hexdigest()}}
    emit("COMPARE_JSON", tag_a is not None and tag_a == tag_b and roles_ok(tag_a, args[2:]), "COMPARE_RC", digests)
if command == ["image", "compare-unallocated"]:
    tag_a, _ = image(args[0])
    tag_b, _ = image(args[1])
    ok = tag_a is not None and tag_a == tag_b and os.environ.get("UNALLOC_RC", "0") == "0"
    print(json.dumps({"version": 1, "passed": ok}))
    sys.exit(0 if ok else 1)
sys.exit(9)
PY
  STUBS="$STUB_DIR/stubs.zsh"
  cat >"$STUBS" <<'ZSH'
source "$LIB"
date() {
  if [[ -n ${FAKE_DATE-} && "$*" == *"+%Y%m%d-%H%M%S"* ]]; then print -r -- "$FAKE_DATE"; else command date "$@"; fi
}
# The device is $FLASH_NOW. Fault modes: READ_FAIL, READ_CORRUPT (one byte flipped in the copy), READ_TRUNCATE
# (the first 4 MiB), READ_FROM (a stale read: another file's bytes), VERIFY_FLASH_LIES (verify-flash always
# passes), WRITE_FAIL. verify-flash compares only the file's own length at its offset, as esptool 5.7.0 does.
esp() {
  print -r -- "esp $*" >>"$CALLS"
  case "$1" in
    read-mac) print -r -- "MAC:                $MAC_NOW" ;;
    get-security-info)
      print -r -- "Secure Boot: ${SECURE_BOOT:-Disabled}"
      print -r -- 'Flash Encryption: Disabled'
      ;;
    read-flash)
      [[ -z ${READ_FAIL-} ]] || { print -r -- 'A fatal error occurred: read failed (stub)'; return 2; }
      cp "${READ_FROM:-$FLASH_NOW}" "$4" || return 1
      [[ -z ${READ_CORRUPT-} ]] || python3 -I -c 'import sys; f = open(sys.argv[1], "r+b"); f.seek(0x400000); b = f.read(1); f.seek(0x400000); f.write(bytes([b[0] ^ 0xFF]))' "$4"
      [[ -z ${READ_TRUNCATE-} ]] || python3 -I -c 'import sys; f = open(sys.argv[1], "r+b"); f.truncate(0x400000)' "$4"
      ;;
    verify-flash)
      [[ -n ${VERIFY_FLASH_LIES-} ]] || python3 -I -c 'import sys; o = int(sys.argv[1], 0); f = open(sys.argv[2], "rb").read(); d = open(sys.argv[3], "rb").read(); sys.exit(0 if f and d[o:o + len(f)] == f else 1)' "$2" "$3" "$FLASH_NOW"
      ;;
    write-flash)
      [[ -z ${WRITE_FAIL-} ]] || { print -r -- 'A fatal error occurred: write failed (stub)'; return 2; }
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
  python3 -I "$STUB_DIR/cardlab_model.py" "$@"
}
[[ -z ${BLOCK_CWD-} ]] || cd "$BLOCK_CWD"
ZSH
}

# --- running guide blocks (as guide-stage8.bats does) ---

# The one fenced sh block of the guide that contains MARKER (or, for "^TEXT", that starts with TEXT), with its list
# indentation removed.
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
m = sys.argv[2]
hits = [b for b in blocks if (b.startswith(m[1:]) if m.startswith("^") else m in b)]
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
  run env -u PORT -u REPO -u RV -u EP -u RF -u SUMS zsh -f "$BATS_TEST_TMPDIR/block.zsh"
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

# A fresh, empty BK for the next case of a loop.
fresh_bk() {
  chmod -R u+w "${BK:?}"
  rm -rf "${BK:?}"
  mkdir -m 700 "$BK"
  : >"$CALLS"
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

# Fails the test when TEXT has a line matching PATTERN.
refute_grep_text() {
  if printf '%s\n' "$2" | grep -q -- "$1"; then
    echo "unexpected match for $1 in: $2" >&2
    return 1
  fi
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
  lacks ROLLBACK-SOURCE || return 1
  [ "$(folders emergency-restore)" = 0 ] || { echo "a folder was created" >&2; return 1; }
  refute_grep '^esp ' "$CALLS" || return 1
}

# The emergency block stopped in rgate's session check: after the safety read, before rgate's device checks.
refused_at_session() {
  [ "$status" -ne 0 ] || { echo "the block succeeded: $output" >&2; return 1; }
  has ROLLBACK-SOURCE || return 1
  lacks GATE-OK || return 1
  lacks WRITE-COMPLETED || return 1
  refute_grep 'write-flash' "$CALLS" || return 1
  refute_grep 'read-mac' "$CALLS" || return 1
  grep -q '^esp read-flash' "$CALLS" || { echo "no safety read" >&2; return 1; }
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
  grep -q '^flash-current.bin: OK$' "$p/rollback-sha256sums-check.txt"
  grep -q '^verify.json: OK$' "$p/rollback-sha256sums-check.txt"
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

# --- the gate-only twin (the agent's preflight, O1e) ---

run_twin() { # PHASE FOLDER IMAGE
  RUN_N=$((RUN_N + 1))
  FAKE_DATE="${FAKE_DATE:-$(printf '20261211-16%04d' "$RUN_N")}" \
    run_block "$TWIN" "SELECT_PHASE=$1" "SELECT_SOURCE_FOLDER=$2" "SELECT_IMAGE_NAME=$3"
}

# The twin's offline pre-check: the line that prints SESSION-MATCHES-SELECTION.
precheck_line() { printf '%s\n' "$1" | grep -F 'echo SESSION-MATCHES-SELECTION'; }

@test "gate-only twin: it is the emergency block up to rgate, plus only the offline pre-check before any folder or device access" {
  local emergency twin expected actual
  emergency="$(block_text "$EMERGENCY")"
  twin="$(block_text "$TWIN")"
  [ "$(printf '%s\n' "$twin" | grep -cF 'echo SESSION-MATCHES-SELECTION')" = 1 ]
  expected="$(printf '%s\n' "$emergency" | awk '$0 == "rgate &&" { print "rgate"; exit } { print }')"
  actual="$(printf '%s\n' "$twin" | grep -vF 'echo SESSION-MATCHES-SELECTION' | sed "s/-rollback-gate-only\"/-emergency-restore\"/; s/-rollback-gate-only'/-emergency-restore'/")"
  [ "$actual" = "$expected" ] || {
    diff <(printf '%s\n' "$expected") <(printf '%s\n' "$actual") >&2
    return 1
  }
  [ "$(printf '%s\n' "$twin" | tail -n 1)" = rgate ]
  local pre mk rd
  pre="$(printf '%s\n' "$twin" | grep -nF 'echo SESSION-MATCHES-SELECTION' | cut -d: -f1)"
  mk="$(printf '%s\n' "$twin" | grep -n 'mkdir' | cut -d: -f1)"
  rd="$(printf '%s\n' "$twin" | grep -n 'esp read-flash' | cut -d: -f1)"
  [ "$pre" -lt "$mk" ]
  [ "$pre" -lt "$rd" ]
  refute_grep_text 'esp ' "$(precheck_line "$twin")"
}

@test "gate-only twin: the bound O1 passes the pre-check, then rgate on the device, without writing" {
  setup_bound_o1
  local before p
  before="$(shasum -a 256 "$FLASH_NOW")"
  run_twin operational "$O1" flash-current.bin
  [ "$status" -eq 0 ]
  [[ "$output" == SESSION-MATCHES-SELECTION$'\n'"${BK:?}"/*-rollback-gate-only$'\n'NEWEST-ROLLBACK-FOLDER$'\n'"ROLLBACK-SOURCE $O1 IMAGE flash-current.bin PHASE operational"* ]]
  has "bound for phase operational (launcher layout)"
  has GATE-OK
  lacks WRITE-COMPLETED
  refute_grep 'write-flash' "$CALLS"
  grep -q '^esp read-mac' "$CALLS"
  [ "$(shasum -a 256 "$FLASH_NOW")" = "$before" ]
  p="$(find "$BK" -maxdepth 1 -name '*-rollback-gate-only')"
  [ -f "$p/flash-current.bin" ]
  [ -f "$p/safety-read.sha256" ]
  refute_exists "$p/write-flash.log"
  [ "$(folders emergency-restore)" = 0 ]
}

# Stale selections while O1 is bound for operational, each differing from the binding in one respect only (or a
# realistic mistake): CASE sets the typed PHASE, FOLDER and IMAGE.
stale_selection() {
  case "$1" in
    phase) PHASE=migration FOLDER="$O1" IMAGE=flash-current.bin ;;
    folder)
      FOLDER="$BK/20261211-120001-operational-snapshot"
      new_folder "$FOLDER"
      ln "$O1/flash-current.bin" "$FOLDER/flash-current.bin"
      cp "$O1/verify.json" "$FOLDER/"
      (cd "$FOLDER" && shasum -a 256 flash-current.bin verify.json mac.txt >SHA256SUMS)
      PHASE=operational IMAGE=flash-current.bin
      ;;
    image)
      /bin/cp "$O1/flash-current.bin" "$O1/flash.bin"
      (cd "$O1" && shasum -a 256 flash-current.bin flash.bin verify.json mac.txt >SHA256SUMS)
      PHASE=operational FOLDER="$O1" IMAGE=flash.bin
      ;;
    digest)
      poke "$O1/flash-current.bin" 0x100 0x00
      (cd "$O1" && shasum -a 256 flash-current.bin verify.json mac.txt >SHA256SUMS)
      PHASE=operational FOLDER="$O1" IMAGE=flash-current.bin
      ;;
    device)
      bind operational "$O1" "$O1/flash-current.bin" launcher "$OTHER_MAC"
      PHASE=operational FOLDER="$O1" IMAGE=flash-current.bin
      ;;
    session)
      rm "$BK/recovery-session.json"
      PHASE=operational FOLDER="$O1" IMAGE=flash-current.bin
      ;;
    p1) PHASE=migration FOLDER="$P1" IMAGE=flash.bin ;;
    r4) PHASE=operational FOLDER="$R4" IMAGE=flash-current.bin ;;
  esac
}

STALE_CASES="phase folder image digest device session p1 r4"

@test "gate-only twin: a stale selection is refused offline, before any folder or device access" {
  local case_
  for case_ in $STALE_CASES; do
    fresh_bk
    setup_p1
    setup_r4
    setup_bound_o1
    stale_selection "$case_"
    run_twin "$PHASE" "$FOLDER" "$IMAGE"
    if [ "$status" -eq 0 ] || [[ "$output" == *SESSION-MATCHES-SELECTION* ]] || [[ "$output" == *ROLLBACK-SOURCE* ]]; then
      echo "the pre-check passed a stale selection ($case_): $output" >&2
      return 1
    fi
    [ "$(folders rollback-gate-only)" = 0 ]
    refute_grep '^esp ' "$CALLS"
  done
}

@test "gate-only twin: rgate stays authoritative; without the pre-check it refuses the same stale selections before its device checks" {
  local case_ twin
  twin="$(block_text "$TWIN" | grep -vF 'echo SESSION-MATCHES-SELECTION')"
  for case_ in $STALE_CASES; do
    fresh_bk
    setup_p1
    setup_r4
    setup_bound_o1
    stale_selection "$case_"
    run_text "$(printf '%s\n' "$twin" | sed -e "s|SELECT_PHASE|$PHASE|" -e "s|SELECT_SOURCE_FOLDER|$FOLDER|" -e "s|SELECT_IMAGE_NAME|$IMAGE|")"
    refused_at_session || {
      echo "rgate didn't refuse the stale selection ($case_)" >&2
      return 1
    }
  done
}

@test "emergency and twin: a listed file changed since SHA256SUMS was recorded stops before the safety read" {
  local block
  for block in emergency twin; do
    fresh_bk
    setup_bound_o1
    printf '%s\n' '{"version": 1, "passed": true, "changed": true}' >"$O1/verify.json"
    if [ "$block" = emergency ]; then
      run_emergency operational "$O1" flash-current.bin
    else
      run_twin operational "$O1" flash-current.bin
    fi
    [ "$status" -ne 0 ]
    has ROLLBACK-SOURCE
    refute_grep '^esp ' "$CALLS"
    grep -q '^verify.json: FAILED' "$BK"/*-{emergency-restore,rollback-gate-only}/rollback-sha256sums-check.txt 2>/dev/null
  done
}

@test "emergency: a failed write prints no WRITE-COMPLETED" {
  setup_bound_o1
  WRITE_FAIL=1
  export WRITE_FAIL
  run_emergency operational "$O1" flash-current.bin
  [ "$status" -ne 0 ]
  has GATE-OK
  lacks WRITE-COMPLETED
  grep -q 'write-flash' "$CALLS"
}

@test "emergency and twin: a near-miss name listed alone is not the image (string comparison, not a pattern or prefix)" {
  local block img entry
  for block in emergency twin; do
    for entry in flash-currentXbin flash-current.bin.old xflash-current.bin flash-current; do
      fresh_bk
      setup_bound_o1
      img="$(shasum -a 256 "$O1/flash-current.bin" | cut -d' ' -f1)"
      printf '%s\n' "$img  $entry" >"$O1/SHA256SUMS"
      if [ "$block" = emergency ]; then
        run_emergency operational "$O1" flash-current.bin
      else
        run_twin operational "$O1" flash-current.bin
      fi
      if [ "$status" -eq 0 ] || [[ "$output" == *ROLLBACK-SOURCE* ]] || grep -q '^esp ' "$CALLS"; then
        echo "$block accepted $entry for flash-current.bin" >&2
        return 1
      fi
    done
  done
  for entry in flash.bin.old flashXbin; do
    fresh_bk
    setup_p1
    bind migration "$P1" "$P1/flash.bin" standalone
    make_image "$FLASH_NOW" L 9
    chmod u+w "$P1/SHA256SUMS"
    printf '%s\n' "$(shasum -a 256 "$P1/flash.bin" | cut -d' ' -f1)  $entry" >"$P1/SHA256SUMS"
    run_emergency migration "$P1" flash.bin
    refused_early || {
      echo "accepted $entry for flash.bin" >&2
      return 1
    }
  done
}

@test "emergency, twin and O1a: a rerun in the same second stops at mkdir, before the device, and keeps the first run's folder" {
  local block before
  for block in emergency twin; do
    fresh_bk
    setup_bound_o1
    if [ "$block" = emergency ]; then
      FAKE_DATE=20261211-170000 run_emergency operational "$O1" flash-current.bin
      has WRITE-COMPLETED
    else
      FAKE_DATE=20261211-170000 run_twin operational "$O1" flash-current.bin
      has GATE-OK
    fi
    before="$(cat "$BK"/*-{emergency-restore,rollback-gate-only}/*.txt 2>/dev/null | shasum -a 256)"
    : >"$CALLS"
    if [ "$block" = emergency ]; then
      FAKE_DATE=20261211-170000 run_emergency operational "$O1" flash-current.bin
    else
      FAKE_DATE=20261211-170000 run_twin operational "$O1" flash-current.bin
    fi
    [ "$status" -ne 0 ]
    has mkdir:
    lacks ROLLBACK-SOURCE
    refute_grep '^esp ' "$CALLS"
    [ "$(cat "$BK"/*-{emergency-restore,rollback-gate-only}/*.txt 2>/dev/null | shasum -a 256)" = "$before" ]
  done
}

@test "emergency and twin: a clock behind an existing folder of its kind stops after mkdir, before the device, writing nothing" {
  local block before
  for block in emergency twin; do
    fresh_bk
    setup_bound_o1
    if [ "$block" = emergency ]; then
      FAKE_DATE=20261211-170000 run_emergency operational "$O1" flash-current.bin
      has WRITE-COMPLETED
    else
      FAKE_DATE=20261211-170000 run_twin operational "$O1" flash-current.bin
      has GATE-OK
    fi
    has NEWEST-ROLLBACK-FOLDER
    poke "$FLASH_NOW" 0x200 0x00
    before="$(shasum -a 256 <"$FLASH_NOW")"
    : >"$CALLS"
    if [ "$block" = emergency ]; then
      FAKE_DATE=20261211-165900 run_emergency operational "$O1" flash-current.bin
    else
      FAKE_DATE=20261211-165900 run_twin operational "$O1" flash-current.bin
    fi
    [ "$status" -ne 0 ]
    has 20261211-165900-
    lacks NEWEST-ROLLBACK-FOLDER
    lacks ROLLBACK-SOURCE
    refute_grep '^esp ' "$CALLS"
    [ "$(shasum -a 256 <"$FLASH_NOW")" = "$before" ]
    [ -z "$(ls -A "$BK"/20261211-165900-*)" ]
  done
}

@test "gate-only twin: an unparsable or empty session file is refused offline" {
  local content
  for content in '{' '' 'not json'; do
    fresh_bk
    setup_bound_o1
    printf '%s' "$content" >"$BK/recovery-session.json"
    run_twin operational "$O1" flash-current.bin
    if [ "$status" -eq 0 ] || [[ "$output" == *SESSION-MATCHES-SELECTION* ]] || grep -q '^esp ' "$CALLS"; then
      echo "the twin passed a session holding '$content'" >&2
      return 1
    fi
    [ "$(folders rollback-gate-only)" = 0 ]
  done
}

# --- 7c: the exact restoration before boot ---

# restored launcher|standalone: an emergency rollback to O1 (7c's Launcher variant) or to P1 (7c), run by the guide's
# own block. Sets SRC, NAME, MARK (7c's block) and EP (the restore's folder, its write log dated back to 2020 so a
# later read is newer than it); the device then holds the restored image.
restored() {
  local phase
  if [ "$1" = launcher ]; then
    setup_bound_o1
    SRC="$O1" NAME=flash-current.bin MARK="$RESTORE_LAUNCHER" phase=operational
  else
    setup_p1
    bind migration "$P1" "$P1/flash.bin" standalone
    make_image "$FLASH_NOW" L 9
    SRC="$P1" NAME=flash.bin MARK="$RESTORE_STANDALONE" phase=migration
  fi
  FAKE_DATE=20261211-133000 run_emergency "$phase" "$SRC" "$NAME"
  has WRITE-COMPLETED
  EP="$BK/20261211-133000-emergency-restore"
  touch -t 202001010000 "$EP/write-flash.log"
  : >"$CALLS"
  export SRC NAME MARK EP
}

run_restore() { # [FOLDER IMAGE RESTORE_FOLDER]
  run_block "$MARK" "SELECT_SOURCE_FOLDER=${1:-$SRC}" "SELECT_IMAGE_NAME=${2:-$NAME}" \
    RESTORE_DIR_NAME="$(basename "${3:-$EP}")"
}

# The other of the two image names (a byte-identical copy under it is "another file" for -ef).
other_name() { if [ "$1" = flash.bin ]; then echo flash-current.bin; else echo flash.bin; fi; }

# Regenerates DIR's SHA256SUMS over the names it lists (and EXTRA names).
resum() {
  local dir="$1" names
  shift
  chmod u+w "$dir" "$dir/SHA256SUMS"
  names="$(awk '{ print $2 }' "$dir/SHA256SUMS" | tr '\n' ' ') $*"
  # shellcheck disable=SC2086
  (cd "$dir" && shasum -a 256 $names >SHA256SUMS.new && mv SHA256SUMS.new SHA256SUMS)
}

@test "7c Launcher variant: RESTORE-OK after a byte-identical readback, with the roles and O1's own identity" {
  setup_p1
  restored launcher
  FAKE_DATE=20261211-140000 run_restore
  [ "$status" -eq 0 ]
  has RESTORE-OK
  local rv="$BK/20261211-140000-postrestore"
  [ "$(cat "$rv/restore-ok.txt")" = RESTORE-OK ]
  [ "$(cat "$rv/restore-folder.txt")" = "$EP" ]
  cmp -s "$O1/flash-current.bin" "$rv/flash-current.bin"
  grep -q "^cardlab image verify $rv/flash-current.bin $LAUNCHER_ROLES --identity-source $O1/flash-current.bin --identity-source-partition mcdata$" "$CALLS"
  grep -q "^cardlab image compare $O1/flash-current.bin $rv/flash-current.bin $LAUNCHER_ROLES$" "$CALLS"
  refute_grep "identity-source $P1" "$CALLS"
  refute_grep 'expect-boot-b' "$CALLS"
}

@test "7c standalone: RESTORE-OK for P1 with no roles and P1's own identity" {
  restored standalone
  FAKE_DATE=20261211-140000 run_restore
  [ "$status" -eq 0 ]
  has RESTORE-OK
  local rv="$BK/20261211-140000-postrestore"
  [ "$(cat "$rv/restore-ok.txt")" = RESTORE-OK ]
  [ "$(cat "$rv/restore-folder.txt")" = "$EP" ]
  grep -q "^cardlab image verify $rv/flash-current.bin --identity-source $P1/flash.bin --identity-source-partition spiffs$" "$CALLS"
  grep -q "^cardlab image compare $P1/flash.bin $rv/flash-current.bin$" "$CALLS"
}

# No RESTORE-OK and no restore-ok.txt from the last run of 7c.
no_restore_ok() {
  lacks RESTORE-OK || return 1
  refute_exists "${BK:?}"/*-postrestore/restore-ok.txt || return 1
}

@test "7c (both variants): a flash or a readback that isn't the image withholds RESTORE-OK" {
  local variant fault
  for variant in launcher standalone; do
    for fault in flash lying-verify stale-read read-fails; do
      fresh_bk
      restored "$variant"
      VERIFY_FLASH_LIES="" READ_FROM="" READ_FAIL=""
      case "$fault" in
        flash) poke "$FLASH_NOW" 0x200 0x00 ;;
        lying-verify)
          poke "$FLASH_NOW" 0x200 0x00
          VERIFY_FLASH_LIES=1
          ;;
        stale-read)
          cp "$SRC/$NAME" "$BATS_TEST_TMPDIR/stale.bin"
          READ_FROM="$BATS_TEST_TMPDIR/stale.bin"
          poke "$FLASH_NOW" 0x200 0x00
          ;;
        read-fails) READ_FAIL=1 ;;
      esac
      export VERIFY_FLASH_LIES READ_FROM READ_FAIL
      run_restore
      no_restore_ok || {
        echo "RESTORE-OK with $fault ($variant)" >&2
        return 1
      }
      VERIFY_FLASH_LIES="" READ_FROM="" READ_FAIL=""
      export VERIFY_FLASH_LIES READ_FROM READ_FAIL
    done
  done
}

@test "7c (both variants): a failed role-aware verify or compare, another device or enabled security withholds RESTORE-OK" {
  local variant failure
  for variant in launcher standalone; do
    for failure in verify compare mac security; do
      fresh_bk
      VERIFY_RC=0 COMPARE_RC=0 MAC_NOW="$FAKE_MAC" SECURE_BOOT=Disabled
      export VERIFY_RC COMPARE_RC MAC_NOW SECURE_BOOT
      restored "$variant"
      case "$failure" in
        verify) VERIFY_RC=1 ;;
        compare) COMPARE_RC=1 ;;
        mac) MAC_NOW="$OTHER_MAC" ;;
        security) SECURE_BOOT=Enabled ;;
      esac
      export VERIFY_RC COMPARE_RC MAC_NOW SECURE_BOOT
      run_restore
      no_restore_ok || {
        echo "RESTORE-OK despite a failed $failure ($variant)" >&2
        return 1
      }
    done
  done
}

@test "7c (both variants): before the device, it needs the source's SHA256SUMS, the restore's verified write and its bound image" {
  local variant case_ other
  for variant in launcher standalone; do
    for case_ in placeholders missing-image missing-mac sums unverified-write no-restore other-file changed-image; do
      fresh_bk
      restored "$variant"
      other="$(other_name "$NAME")"
      case "$case_" in
        placeholders) run_block "$MARK" ;;
        missing-image) run_restore "$SRC" "$other" ;;
        missing-mac)
          mv "$SRC/mac.txt" "$SRC/mac.txt.away"
          run_restore
          ;;
        sums)
          chmod u+w "$SRC/SHA256SUMS"
          sed -i.bak "1s/^[0-9a-f]\{8\}/00000000/" "$SRC/SHA256SUMS"
          run_restore
          ;;
        unverified-write)
          printf '%s\n' 'A fatal error occurred (synthetic)' >"$EP/write-flash.log"
          run_restore
          ;;
        no-restore) run_restore "$SRC" "$NAME" "$BK/20261211-000000-emergency-restore" ;;
        other-file)
          /bin/cp "$SRC/$NAME" "$SRC/$other"
          resum "$SRC" "$other"
          run_restore "$SRC" "$other"
          ;;
        changed-image)
          chmod u+w "$SRC/$NAME"
          poke "$SRC/$NAME" 0x100 0x00
          resum "$SRC"
          run_restore
          ;;
      esac
      if [ "$status" -eq 0 ] || [ "$(folders postrestore)" != 0 ] || grep -q '^esp ' "$CALLS"; then
        echo "7c ($variant) went on with $case_: $output" >&2
        return 1
      fi
    done
  done
}

@test "7c (both variants): a rerun in the same second, or a clock behind an existing 7c folder, stops before the device" {
  local variant when first before
  for variant in launcher standalone; do
    for when in 20261211-140000 20261211-135900; do
      fresh_bk
      restored "$variant"
      FAKE_DATE=20261211-140000 run_restore
      has NEWEST-RESTORE-VERIFICATION
      has RESTORE-OK
      first="$BK/20261211-140000-postrestore"
      before="$(cat "$first"/*.txt | shasum -a 256)"
      : >"$CALLS"
      FAKE_DATE="$when" run_restore
      [ "$status" -ne 0 ]
      lacks NEWEST-RESTORE-VERIFICATION
      lacks RESTORE-OK
      refute_grep '^esp ' "$CALLS" || {
        echo "7c ($variant) touched the device at $when" >&2
        return 1
      }
      if [ "$when" = 20261211-140000 ]; then has mkdir:; else refute_exists "$BK/$when-postrestore/restore-folder.txt"; fi
      [ "$(cat "$first"/*.txt | shasum -a 256)" = "$before" ]
    done
  done
}

# --- 7e, Launcher variant: the runtime changes after boot, accounted ---

# A passed 7c Launcher variant (RV, at 14:00), then the device after 7d's boots: allowed runtime changes. Sets RV.
booted_after_restore() {
  restored launcher
  FAKE_DATE=20261211-140000 run_restore
  has RESTORE-OK
  RV="$BK/20261211-140000-postrestore"
  poke "$FLASH_NOW" 0x300000 0x00
  COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs)"
  VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [{\"name\": \"identity_matches_source\", \"passed\": true}], \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 16}]}"
  export COMPARE_JSON VERIFY_JSON RV
  : >"$CALLS"
}

run_final() { # [FOLDER IMAGE]
  run_block "$FINAL_LAUNCHER" "SELECT_SOURCE_FOLDER=${1:-$O1}" "SELECT_IMAGE_NAME=${2:-flash-current.bin}" \
    RESTORE_VERIFICATION_DIR_NAME="$(basename "$RV")"
}

final_folder() { find "$BK" -maxdepth 1 -name '*-restored-final' | sort | tail -n 1; }

forget_final() {
  chmod -R u+w "${BK:?}"/*-restored-final 2>/dev/null || true
  rm -rf "${BK:?}"/*-restored-final
}

@test "7e Launcher variant: allowed runtime changes are reported, recorded and pass up to NO-NEW-COREDUMP" {
  booted_after_restore
  run_final
  [ "$status" -eq 0 ]
  [[ "$output" == *COMPARE-OK*UNALLOCATED-OK*NO-NEW-COREDUMP* ]]
  has "DIFF partition:mcdata"
  has "FILE /msgs in_image=true in_final=true"
  has "FILES image=15 final=16"
  has NEWEST-FINAL-READ
  local rf f
  rf="$(final_folder)"
  [ "$(cat "$rf/restore-verification.txt")" = "$RV" ]
  [ "$(awk '{ print $2 }' "$rf/SHA256SUMS" | tr '\n' ' ')" = "$FINAL_SUMS " ]
  (cd "$rf" && shasum -a 256 -c SHA256SUMS)
  for f in $FINAL_SUMS; do
    [ "$(mode_of "$rf/$f")" = 400 ]
  done
  grep -q "^cardlab image compare $O1/flash-current.bin $rf/flash-current.bin $LAUNCHER_ROLES --expect-boot-b meshco$" "$CALLS"
  grep -q "^cardlab image verify $rf/flash-current.bin $LAUNCHER_ROLES --identity-source $O1/flash-current.bin --identity-source-partition mcdata$" "$CALLS"
  grep -q "^cardlab image compare-unallocated $O1/flash-current.bin $rf/flash-current.bin$" "$CALLS"
}

# The final read started nothing: no folder, no device access.
no_final_read() {
  [ "$(folders restored-final)" = 0 ] || { echo "a final read started" >&2; return 1; }
  refute_grep '^esp ' "$CALLS" || return 1
}

@test "7e Launcher variant: it starts only from 7c's passed record for this image" {
  booted_after_restore
  local bad
  for bad in "" FAILED "RESTORE-OK extra" restore-ok; do
    chmod 600 "$RV/restore-ok.txt"
    printf '%s\n' "$bad" >"$RV/restore-ok.txt"
    run_final
    { lacks COMPARE-OK && no_final_read; } || {
      echo "a final read started with a record holding '$bad'" >&2
      return 1
    }
  done
  rm "$RV/restore-ok.txt"
  run_final
  no_final_read
  printf '%s\n' RESTORE-OK >"$RV/restore-ok.txt"
  setup_p1
  run_final "$P1" flash.bin
  no_final_read
}

@test "7e Launcher variant: only the newest 7c, of the newest restore, read after that restore's write" {
  local case_
  for case_ in newer-7c later-restore read-before-write other-restore changed-read; do
    fresh_bk
    booted_after_restore
    case "$case_" in
      newer-7c) mkdir -m 700 "$BK/20261211-140500-postrestore" ;;
      later-restore)
        FAKE_DATE=20261211-141000 run_emergency operational "$O1" flash-current.bin
        has WRITE-COMPLETED
        : >"$CALLS"
        ;;
      read-before-write) touch -t 201901010000 "$RV/flash-current.bin" ;;
      changed-read) poke "$RV/flash-current.bin" 0x500 0x00 ;;
      other-restore)
        mkdir -m 700 "$BK/20261211-120000-emergency-restore"
        printf '%s\n' "$BK/20261211-120000-emergency-restore" >"$RV/restore-folder.txt"
        ;;
    esac
    run_final
    { lacks COMPARE-OK && no_final_read; } || {
      echo "a final read started with $case_" >&2
      return 1
    }
  done
}

@test "7e Launcher variant: it needs the source's SHA256SUMS and the image the restore bound" {
  local case_
  for case_ in sums other-file; do
    fresh_bk
    booted_after_restore
    case "$case_" in
      sums)
        chmod u+w "$O1/SHA256SUMS"
        sed -i.bak "1s/^[0-9a-f]\{8\}/00000000/" "$O1/SHA256SUMS"
        run_final
        ;;
      other-file)
        /bin/cp "$O1/flash-current.bin" "$O1/flash.bin"
        resum "$O1" flash.bin
        run_final "$O1" flash.bin
        ;;
    esac
    { lacks COMPARE-OK && no_final_read; } || {
      echo "a final read started with $case_" >&2
      return 1
    }
  done
}

@test "7e Launcher variant: a final read that isn't the newest stops before the device (a clock behind, the same second)" {
  booted_after_restore
  FAKE_DATE=20261211-150000 run_final
  has NO-NEW-COREDUMP
  local first="$BK/20261211-150000-restored-final" before
  before="$(cat "$first/SHA256SUMS")"
  : >"$CALLS"
  FAKE_DATE=20261211-145900 run_final
  [ "$status" -ne 0 ]
  has 20261211-145900-restored-final
  lacks NEWEST-FINAL-READ
  refute_grep '^esp ' "$CALLS"
  refute_exists "$BK/20261211-145900-restored-final/SHA256SUMS"
  : >"$CALLS"
  FAKE_DATE=20261211-150000 run_final
  [ "$status" -ne 0 ]
  has mkdir:
  lacks NEWEST-FINAL-READ
  refute_grep '^esp ' "$CALLS"
  [ "$(cat "$first/SHA256SUMS")" = "$before" ]
}

@test "7e Launcher variant: a guest or code change, a crash dump, an unallocated change or a failed read or check is a finding" {
  booted_after_restore
  local case_
  for case_ in guest code coredump unallocated report device security verify corrupt-read; do
    forget_final
    : >"$CALLS"
    COMPARE_JSON="$(CHANGED_FILE=/msgs compare_json partition:mcdata partition:otadata partition:nvs)" COMPARE_RC=0 UNALLOC_RC=0
    MAC_NOW="$FAKE_MAC" SECURE_BOOT=Disabled VERIFY_RC=0 READ_CORRUPT=""
    VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [], \"data_partitions\": [{\"label\": \"mcdata\", \"files\": 16}]}"
    case "$case_" in
      guest) COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)" ;;
      code) COMPARE_JSON="$(compare_json partition:mcdata partition:meshco)" COMPARE_RC=1 ;;
      coredump) COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)" ;;
      unallocated) UNALLOC_RC=1 ;;
      report) VERIFY_JSON='{"version": 1, "passed": true, "checks": [], "data_partitions": [{"label": "mcdata"}]}' ;;
      device) MAC_NOW="$OTHER_MAC" ;;
      security) SECURE_BOOT=Enabled ;;
      verify) VERIFY_RC=1 ;;
      corrupt-read) READ_CORRUPT=1 ;;
    esac
    export COMPARE_JSON COMPARE_RC UNALLOC_RC VERIFY_JSON MAC_NOW SECURE_BOOT VERIFY_RC READ_CORRUPT
    run_final
    lacks NO-NEW-COREDUMP
    case "$case_" in
      coredump)
        has COMPARE-OK
        has UNALLOCATED-OK
        ;;
      unallocated)
        has COMPARE-OK
        lacks UNALLOCATED-OK
        ;;
      report)
        lacks COMPARE-OK
        grep -qx 'FILES image=15 final=null' "$(final_folder)/accounting.txt"
        ;;
      device | security)
        lacks COMPARE-OK
        refute_grep '^esp read-flash.*restored-final' "$CALLS"
        ;;
      corrupt-read)
        lacks COMPARE-OK
        refute_grep '^cardlab' "$CALLS"
        ;;
      *) lacks COMPARE-OK ;;
    esac
  done
}

run_final_review() { run_block "$FINAL_REVIEW" RESTORED_FINAL_DIR_NAME="$(basename "$1")"; }

# A passed 7e final read at TIME (default 15:00) with a review explaining every line. Sets RF and SUMS (RF's
# SHA256SUMS as the read recorded it).
reviewable_final() {
  FAKE_DATE="${1:-20261211-150000}" run_final
  has NO-NEW-COREDUMP || return 1
  RF="$BK/${1:-20261211-150000}-restored-final"
  review_all "$RF"
  SUMS="$(cat "$RF/SHA256SUMS")"
  export RF SUMS
}

# The review of RF was refused and recorded nothing: no success, no record of it, RF's evidence list unchanged.
review_refused() {
  [ "$status" -ne 0 ] || { echo "the review succeeded: $output" >&2; return 1; }
  lacks RESTORED-STATE-OK || return 1
  refute_exists "$RF/restored-state-ok.txt" || return 1
  [ "$(cat "$RF/SHA256SUMS")" = "$SUMS" ] || { echo "RF's SHA256SUMS changed" >&2; return 1; }
}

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
  sed 's/$/:   /' "$rf/accounting.txt" >"$rf/accounting-review.txt"
  RF="$rf"
  SUMS="$(cat "$rf/SHA256SUMS")"
  run_final_review "$rf"
  review_refused
  has "UNEXPLAINED DIFF partition:nvs"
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
  [ "$(awk '{ print $2 }' "$rf/SHA256SUMS" | tr '\n' ' ')" = "$FINAL_SUMS accounting-review.txt " ]
  (cd "$rf" && shasum -a 256 -c SHA256SUMS)
  [ "$(mode_of "$rf/accounting-review.txt")" = 400 ]
  [ "$(mode_of "$rf/SHA256SUMS")" = 400 ]
}

@test "7e review: a crash dump, or a comparison that recorded nothing, records no success" {
  booted_after_restore
  COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)"
  export COMPARE_JSON
  run_final
  has COMPARE-OK
  lacks NO-NEW-COREDUMP
  RF="$(final_folder)"
  SUMS="$(cat "$RF/SHA256SUMS")"
  review_all "$RF"
  run_final_review "$RF"
  review_refused
  forget_final
  COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)"
  export COMPARE_JSON
  run_final
  lacks COMPARE-OK
  RF="$(final_folder)"
  SUMS=""
  refute_exists "$RF/SHA256SUMS"
  review_all "$RF"
  run_final_review "$RF"
  review_refused
}

@test "7e review (stale or forged record): the reports, verify.json and 7c's folder are read again, and changed evidence is refused" {
  local case_ rf
  for case_ in passed region guest unallocated empty verified identity unchecked image final record restore-record changed; do
    fresh_bk
    booted_after_restore
    run_final
    has NO-NEW-COREDUMP
    rf="$(final_folder)"
    review_all "$rf"
    chmod u+w "$rf"/*
    case "$case_" in
      passed) jq -c '.passed = false' "$rf/compare.json" >"$rf/c.json" && mv "$rf/c.json" "$rf/compare.json" ;;
      region) jq -c '.regions += [{"name": "partition:bitpir", "equal": false}]' "$rf/compare.json" >"$rf/c.json" && mv "$rf/c.json" "$rf/compare.json" ;;
      guest) jq -c '(.regions[] | select(.name == "partition:spiffs") | .equal) = false' "$rf/compare.json" >"$rf/c.json" && mv "$rf/c.json" "$rf/compare.json" ;;
      unallocated) printf '%s\n' '{"version": 1, "passed": false}' >"$rf/unallocated.json" ;;
      empty)
        : >"$rf/accounting.txt"
        : >"$rf/accounting-review.txt"
        ;;
      verified) jq -c '.passed = false' "$rf/verify.json" >"$rf/v.json" && mv "$rf/v.json" "$rf/verify.json" ;;
      identity) jq -c '(.checks[] | select(.name == "identity_matches_source") | .passed) = false' "$rf/verify.json" >"$rf/v.json" && mv "$rf/v.json" "$rf/verify.json" ;;
      unchecked) jq -c '.checks = []' "$rf/verify.json" >"$rf/v.json" && mv "$rf/v.json" "$rf/verify.json" ;;
      image) jq -c --arg z "$ZEROS" '.a.sha256 = $z' "$rf/compare.json" >"$rf/c.json" && mv "$rf/c.json" "$rf/compare.json" ;;
      final) jq -c --arg z "$ZEROS" '.b.sha256 = $z' "$rf/compare.json" >"$rf/c.json" && mv "$rf/c.json" "$rf/compare.json" ;;
      record) printf '%s\n' "$BK/20261211-135900-postrestore" >"$rf/restore-verification.txt" ;;
      restore-record)
        mkdir -m 700 "$BK/20261211-120000-emergency-restore"
        printf '%s\n' "$BK/20261211-120000-emergency-restore" >"$RV/restore-folder.txt"
        ;;
      changed) jq -c . "$rf/verify.json" >"$rf/v.json" && mv "$rf/v.json" "$rf/verify.json" ;;
    esac
    if [ "$case_" = changed ]; then
      jq -e '.passed == true' "$rf/verify.json" >/dev/null
    else
      resum "$rf"
      (cd "$rf" && shasum -a 256 -c SHA256SUMS >/dev/null) || {
        echo "the forged record for $case_ doesn't verify" >&2
        return 1
      }
    fi
    RF="$rf" SUMS="$(cat "$rf/SHA256SUMS")"
    run_final_review "$rf"
    review_refused || {
      echo "the review went on with a forged $case_" >&2
      return 1
    }
  done
}

# Each case leaves the 15:00 read otherwise valid.
@test "7e review: only the newest final read, of the newest passed 7c, of the newest restore, records a success" {
  local case_
  for case_ in none newer-final-failed newer-7c-failed later-restore second-rollback restore-ok read-before-write; do
    fresh_bk
    booted_after_restore
    reviewable_final
    case "$case_" in
      newer-final-failed)
        UNALLOC_RC=1 FAKE_DATE=20261211-151000 run_final
        has NEWEST-FINAL-READ
        lacks UNALLOCATED-OK
        ;;
      newer-7c-failed)
        FAKE_DATE=20261211-151000 run_restore
        lacks RESTORE-OK
        ;;
      later-restore)
        FAKE_DATE=20261211-151000 run_emergency operational "$O1" flash-current.bin
        has WRITE-COMPLETED
        ;;
      second-rollback)
        FAKE_DATE=20261211-151000 run_emergency operational "$O1" flash-current.bin
        has WRITE-COMPLETED
        touch -t 202001010000 "$BK/20261211-151000-emergency-restore/write-flash.log"
        EP="$BK/20261211-151000-emergency-restore" FAKE_DATE=20261211-151500 run_restore
        has RESTORE-OK
        poke "$FLASH_NOW" 0x300000 0x00
        UNALLOC_RC=1 RV="$BK/20261211-151500-postrestore" FAKE_DATE=20261211-152000 run_final
        has NEWEST-FINAL-READ
        lacks UNALLOCATED-OK
        ;;
      restore-ok)
        chmod u+w "$RV/restore-ok.txt"
        printf '%s\n' FAILED >"$RV/restore-ok.txt"
        ;;
      read-before-write) touch -t 201901010000 "$RV/flash-current.bin" ;;
    esac
    : >"$CALLS"
    run_final_review "$RF"
    if [ "$case_" = none ]; then
      has RESTORED-STATE-OK
      continue
    fi
    review_refused || {
      echo "the review of the earlier read went on with $case_" >&2
      return 1
    }
  done
}

@test "7e review: a later restore or 7c whose clock is behind stops before the device, and the final read's records stay" {
  local case_
  for case_ in restore 7c; do
    fresh_bk
    booted_after_restore
    reviewable_final
    : >"$CALLS"
    if [ "$case_" = restore ]; then
      FAKE_DATE=20261211-120000 run_emergency operational "$O1" flash-current.bin
      lacks NEWEST-ROLLBACK-FOLDER
      lacks WRITE-COMPLETED
    else
      FAKE_DATE=20261211-135000 run_restore
      lacks NEWEST-RESTORE-VERIFICATION
      lacks RESTORE-OK
    fi
    [ "$status" -ne 0 ]
    refute_grep '^esp ' "$CALLS" || {
      echo "a $case_ behind the clock touched the device" >&2
      return 1
    }
    [ "$(cat "$RF/SHA256SUMS")" = "$SUMS" ]
    refute_exists "$RF/restored-state-ok.txt"
  done
}

@test "7e review: the current cycle stays reviewable: a passing final read after a failed one, and a second rollback's own records" {
  local case_
  for case_ in retry second-rollback; do
    fresh_bk
    booted_after_restore
    if [ "$case_" = retry ]; then
      UNALLOC_RC=1 FAKE_DATE=20261211-150000 run_final
      has NEWEST-FINAL-READ
      lacks UNALLOCATED-OK
      reviewable_final 20261211-151000
    else
      reviewable_final
      FAKE_DATE=20261211-151000 run_emergency operational "$O1" flash-current.bin
      has WRITE-COMPLETED
      touch -t 202001010000 "$BK/20261211-151000-emergency-restore/write-flash.log"
      EP="$BK/20261211-151000-emergency-restore" FAKE_DATE=20261211-151500 run_restore
      has RESTORE-OK
      poke "$FLASH_NOW" 0x300000 0x00
      RV="$BK/20261211-151500-postrestore"
      reviewable_final 20261211-152000
    fi
    run_final_review "$RF"
    [ "$status" -eq 0 ] && has RESTORED-STATE-OK || {
      echo "the current cycle's review was refused ($case_): $output" >&2
      return 1
    }
    [ "$(cat "$RF/restored-state-ok.txt")" = RESTORED-STATE-OK ]
  done
}

@test "7e review: a review already recorded, or half-recorded by an interrupted run, is refused and never listed twice" {
  local case_ ok
  for case_ in half rerun restored-list; do
    fresh_bk
    booted_after_restore
    reviewable_final
    case "$case_" in
      half) (cd "$RF" && shasum -a 256 accounting-review.txt >>SHA256SUMS) ;;
      rerun | restored-list)
        run_final_review "$RF"
        has RESTORED-STATE-OK
        chmod u+w "$RF/SHA256SUMS" "$RF/accounting-review.txt"
        [ "$case_" = rerun ] || printf '%s\n' "$SUMS" >"$RF/SHA256SUMS"
        ;;
    esac
    SUMS="$(cat "$RF/SHA256SUMS")"
    ok="$(cat "$RF/restored-state-ok.txt" 2>/dev/null || echo none)"
    run_final_review "$RF"
    [ "$status" -ne 0 ] && lacks RESTORED-STATE-OK || {
      echo "the review was recorded again ($case_): $output" >&2
      return 1
    }
    [ "$(cat "$RF/SHA256SUMS")" = "$SUMS" ] || {
      echo "the evidence list changed ($case_)" >&2
      return 1
    }
    [ "$(grep -c 'accounting-review\.txt$' "$RF/SHA256SUMS")" -le 1 ]
    [ "$(cat "$RF/restored-state-ok.txt" 2>/dev/null || echo none)" = "$ok" ]
  done
}

@test "7e review: the read's record lists each of its files exactly once, well formed, and nothing else" {
  local case_ f
  booted_after_restore
  reviewable_final
  chmod u+w "$RF/SHA256SUMS"
  for case_ in missing duplicate replaced extra path binary; do
    for f in $FINAL_SUMS; do
      case "$case_" in
        missing) printf '%s\n' "$SUMS" | grep -v "  $f\$" >"$RF/SHA256SUMS" ;;
        duplicate) { printf '%s\n' "$SUMS"; printf '%s\n' "$SUMS" | grep "  $f\$"; } >"$RF/SHA256SUMS" ;;
        replaced) { printf '%s\n' "$SUMS" | grep -v "  $f\$"; (cd "$RF" && shasum -a 256 mac.txt); } >"$RF/SHA256SUMS" ;;
        extra)
          [ "$f" = flash-current.bin ] || continue
          { printf '%s\n' "$SUMS"; (cd "$RF" && shasum -a 256 mac.txt); } >"$RF/SHA256SUMS"
          ;;
        path) printf '%s\n' "$SUMS" | sed "s|  $f\$|  ./$f|" >"$RF/SHA256SUMS" ;;
        binary) printf '%s\n' "$SUMS" | sed "s|  $f\$| *$f|" >"$RF/SHA256SUMS" ;;
      esac
      (cd "$RF" && shasum -a 256 -c SHA256SUMS >/dev/null 2>&1) || {
        echo "the $case_ list for $f doesn't verify, so it tests nothing new" >&2
        return 1
      }
      run_final_review "$RF"
      lacks RESTORED-STATE-OK || {
        echo "recorded a success with $f $case_ in the record" >&2
        return 1
      }
      refute_exists "$RF/restored-state-ok.txt"
      grep -q 'accounting-review\.txt$' "$RF/SHA256SUMS" && {
        echo "the review was listed with $f $case_" >&2
        return 1
      }
    done
  done
  printf '%s\n' "$SUMS" >"$RF/SHA256SUMS"
  run_final_review "$RF"
  has RESTORED-STATE-OK
}

# --- O1: the operational recovery point ---

# P1 bound for migration, R4, and the device holding the current state (FLASH_NOW).
setup_operational() {
  setup_p1
  setup_r4
  bind migration "$P1" "$P1/flash.bin" standalone
  make_image "$FLASH_NOW" L 5
}

run_o1a() { # [TIME]: sets O1
  FAKE_DATE="${1:-20261211-120000}"
  export FAKE_DATE
  run_block "$O1A" XXXXXXXX=ABCDEF01
  unset FAKE_DATE
  O1="$BK/${1:-20261211-120000}-operational-snapshot"
  export O1
}

run_o1b() { run_block "$O1B" O1_DIR_NAME="$(basename "$O1")"; }
run_o1c() { run_block "$O1C" O1_DIR_NAME="$(basename "$O1")"; }

run_o1d() { # [TIME]
  FAKE_DATE="${1:-20261211-130000}"
  export FAKE_DATE
  run_block "$O1D" O1_DIR_NAME="$(basename "$O1")"
  unset FAKE_DATE
}

# O1 read, compared, reviewed and accepted by the guide's own blocks.
accept_o1() {
  run_o1a
  has CHECKPOINT-OK
  run_o1b
  has O1-COMPARED
  review_all "$O1"
  run_o1c
  has O1-ACCEPTED
}

# Rewrites FILE in O1 (TEXT) and regenerates O1's SHA256SUMS over the same names: a forged but consistent record.
forge() {
  local names
  chmod u+w "$O1" "$O1"/* 2>/dev/null
  if [ -n "$2" ]; then printf '%s\n' "$2" >"$O1/$1"; else : >"$O1/$1"; fi
  names="$(awk '{ print $2 }' "$O1/SHA256SUMS" | tr '\n' ' ')"
  # shellcheck disable=SC2086
  (cd "$O1" && shasum -a 256 $names >SHA256SUMS.new && mv SHA256SUMS.new SHA256SUMS)
}

ZEROS="0000000000000000000000000000000000000000000000000000000000000000"

# forged_record CASE: one change to O1's recorded evidence, with SHA256SUMS regenerated so the record is consistent
# (except "changed", which leaves it stale and "duplicate"/"incomplete", which change the list itself). Each case
# differs from a good record in one respect only, so a block that misses it is missing exactly one re-check.
forged_record() {
  local line
  case "$1" in
    coredump) forge compare.json "$(jq -c '.regions += [{"name": "partition:coredump", "equal": false}]' "$O1/compare.json")" ;;
    passed) forge compare.json "$(jq -c '.passed = false' "$O1/compare.json")" ;;
    region) forge compare.json "$(jq -c '.regions += [{"name": "partition:bitpir", "equal": false}]' "$O1/compare.json")" ;;
    pair) forge compare.json "$(jq -c --arg z "$ZEROS" '.a.sha256 = $z' "$O1/compare.json")" ;;
    unallocated) forge unallocated.json '{"version": 1, "passed": false}' ;;
    identity) forge verify.json "$(jq -c '(.checks[] | select(.name == "identity_matches_source") | .passed) = false' "$O1/verify.json")" ;;
    verified) forge verify.json "$(jq -c '.passed = false' "$O1/verify.json")" ;;
    baseline) forge verify.json "$(jq -c '.guest = {}' "$O1/verify.json")" ;;
    review) forge accounting-review.txt "$(grep -v '^DIFF partition:spiffs' "$O1/accounting-review.txt")" ;;
    empty)
      forge accounting.txt ""
      forge accounting-review.txt ""
      ;;
    duplicate)
      chmod u+w "$O1/SHA256SUMS"
      line="$(grep 'compare\.json$' "$O1/SHA256SUMS")"
      printf '%s\n' "$line" >>"$O1/SHA256SUMS"
      ;;
    incomplete)
      chmod u+w "$O1/SHA256SUMS"
      grep -v 'guest-baseline\.txt$' "$O1/SHA256SUMS" >"$O1/SHA256SUMS.new"
      mv "$O1/SHA256SUMS.new" "$O1/SHA256SUMS"
      ;;
    changed)
      chmod u+w "$O1/accounting.txt"
      printf '%s\n' 'DIFF partition:mcdata' >"$O1/accounting.txt"
      ;;
  esac
}

session_unchanged() { # the session still binds P1, and nothing was archived
  jq -e --arg d "$(realpath "$P1")" '.phase == "migration" and .backup_dir == $d' "$BK/recovery-session.json" >/dev/null || {
    echo "the session no longer binds P1 for migration" >&2
    return 1
  }
  refute_exists "$BK/recovery-session-history" || return 1
}

@test "O1a: a verified read with the roles and P1's identity, no guest digest, recorded read-only" {
  setup_operational
  run_o1a
  [[ "$output" == "$O1"$'\n'NEWEST-SNAPSHOT$'\n'* ]]
  has CHECKPOINT-OK
  grep -q "^cardlab image verify $O1/flash-current.bin $LAUNCHER_ROLES --expect-pubkey-prefix ABCDEF01 --identity-source $P1/flash.bin --identity-source-partition spiffs$" "$CALLS"
  refute_grep 'guest-sha256' "$CALLS"
  [ "$(awk '{ print $2 }' "$O1/SHA256SUMS" | tr '\n' ' ')" = "flash-current.bin verify.json mac.txt " ]
  (cd "$O1" && shasum -a 256 -c SHA256SUMS)
  [ "$(mode_of "$O1/flash-current.bin")" = 400 ]
  [ "$(mode_of "$O1/verify.json")" = 400 ]
}

@test "O1a: another device, enabled security, a failed verify or a changed P1 records nothing" {
  setup_operational
  local failure n=0
  for failure in mac security verify p1; do
    n=$((n + 1))
    MAC_NOW="$FAKE_MAC" SECURE_BOOT=Disabled VERIFY_RC=0
    case "$failure" in
      mac) MAC_NOW="$OTHER_MAC" ;;
      security) SECURE_BOOT=Enabled ;;
      verify) VERIFY_RC=1 ;;
      p1) chmod 600 "$P1/flash.bin" && poke "$P1/flash.bin" 0x100 0x00 ;;
    esac
    export MAC_NOW SECURE_BOOT VERIFY_RC
    run_o1a "20261211-12000$n"
    lacks CHECKPOINT-OK
    refute_exists "$O1/SHA256SUMS"
  done
}

@test "O1a: a clock behind an existing snapshot stops before the device" {
  setup_operational
  run_o1a 20261211-120005
  has CHECKPOINT-OK
  : >"$CALLS"
  run_o1a 20261211-120001
  lacks NEWEST-SNAPSHOT
  refute_grep '^esp ' "$CALLS"
  refute_exists "$O1/SHA256SUMS"
}

@test "O1a: an unedited or malformed prefix stops before any folder or device access" {
  setup_operational
  local prefix
  for prefix in XXXXXXXX ABCDEF0 ABCDEF012 ABCDEFGH; do
    if [ "$prefix" = XXXXXXXX ]; then
      FAKE_DATE=20261211-121500 run_block "$O1A"
    else
      FAKE_DATE=20261211-121500 run_block "$O1A" "XXXXXXXX=$prefix"
    fi
    [ "$status" -ne 0 ]
    lacks NEWEST-SNAPSHOT
    [ "$(folders operational-snapshot)" = 0 ]
    refute_grep '^esp ' "$CALLS"
  done
}

@test "O1a: a corrupt or failed read records nothing" {
  setup_operational
  local fault n=0
  for fault in READ_CORRUPT READ_FAIL READ_TRUNCATE; do
    n=$((n + 1))
    READ_CORRUPT="" READ_FAIL="" READ_TRUNCATE=""
    export READ_CORRUPT READ_FAIL READ_TRUNCATE
    export "$fault=1"
    run_o1a "20261211-12100$n"
    lacks CHECKPOINT-OK
    refute_exists "$O1/SHA256SUMS"
  done
}

@test "O1a: a rerun in the same second stops at mkdir, before the device" {
  setup_operational
  run_o1a 20261211-120000
  has CHECKPOINT-OK
  local before
  before="$(cat "$O1/SHA256SUMS")"
  : >"$CALLS"
  run_o1a 20261211-120000
  has mkdir:
  lacks NEWEST-SNAPSHOT
  refute_grep '^esp ' "$CALLS"
  [ "$(cat "$O1/SHA256SUMS")" = "$before" ]
}

@test "O1b: changes in mcdata, otadata, nvs and the guest are reported and recorded; O1-COMPARED" {
  setup_operational
  run_o1a
  run_o1b
  [ "$status" -eq 0 ]
  [[ "$output" == *COMPARE-OK*UNALLOCATED-OK*NO-NEW-COREDUMP*O1-COMPARED* ]]
  has "DIFF partition:spiffs"
  has "FILE /msgs in_r4=true in_o1=true"
  has "FILES r4=14 o1=15"
  [ "$(cat "$O1/o1-compared.txt")" = O1-COMPARED ]
  grep -q "^cardlab image compare $R4/flash-current.bin $O1/flash-current.bin $LAUNCHER_ROLES --expect-boot-b meshco$" "$CALLS"
  grep -q "^cardlab image compare-unallocated $R4/flash-current.bin $O1/flash-current.bin --expect-erased 0x730000:0xd0000$" "$CALLS"
  local f
  for f in compare.json unallocated.json accounting.txt; do
    grep -q "  $f\$" "$O1/SHA256SUMS"
    [ "$(mode_of "$O1/$f")" = 400 ]
  done
  (cd "$O1" && shasum -a 256 -c SHA256SUMS)
}

@test "O1b: a code change, another region, a crash dump, an unallocated change or a missing report writes no O1-COMPARED" {
  setup_operational
  run_o1a
  local case_
  for case_ in code region coredump unallocated report; do
    chmod u+w "$O1" "$O1"/* && rm -f "$O1/compare.json" "$O1/unallocated.json" "$O1/accounting.txt" "$O1/o1-compared.txt"
    (cd "$O1" && shasum -a 256 flash-current.bin verify.json mac.txt >SHA256SUMS)
    COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)" COMPARE_RC=0 UNALLOC_RC=0
    case "$case_" in
      code) COMPARE_JSON="$(compare_json partition:mcdata partition:meshco)" COMPARE_RC=1 ;;
      region) COMPARE_JSON="$(compare_json partition:mcdata partition:bitpir)" ;;
      coredump) COMPARE_JSON="$(compare_json partition:mcdata partition:coredump)" ;;
      unallocated) UNALLOC_RC=1 ;;
      report) COMPARE_JSON='{"version": 1, "passed": true, "regions": [{"name": "partition:mcdata", "equal": false}]}' ;;
    esac
    export COMPARE_JSON COMPARE_RC UNALLOC_RC
    run_o1b
    lacks O1-COMPARED
    refute_exists "$O1/o1-compared.txt"
    case "$case_" in
      coredump)
        has UNALLOCATED-OK
        lacks NO-NEW-COREDUMP
        grep -q '  accounting\.txt$' "$O1/SHA256SUMS"
        ;;
      unallocated)
        has COMPARE-OK
        lacks UNALLOCATED-OK
        ;;
      *) lacks COMPARE-OK ;;
    esac
  done
}

@test "O1b: a read whose file count can't be reported writes no O1-COMPARED" {
  setup_operational
  VERIFY_JSON="{\"version\": 1, \"passed\": true, \"checks\": [], \"guest\": {\"sha256\": \"$O1_GUEST\"}, \"data_partitions\": [{\"label\": \"mcdata\"}]}"
  export VERIFY_JSON
  run_o1a
  has CHECKPOINT-OK
  run_o1b
  lacks COMPARE-OK
  grep -qx 'FILES r4=14 o1=null' "$O1/accounting.txt"
  refute_exists "$O1/o1-compared.txt"
}

@test "O1b: a rerun after a failed comparison refuses before comparing, and keeps the failed run's output" {
  setup_operational
  run_o1a
  COMPARE_JSON="$(compare_json partition:mcdata partition:meshco | sed 's/"passed": true/"passed": false/')" COMPARE_RC=1
  export COMPARE_JSON COMPARE_RC
  run_o1b
  lacks COMPARE-OK
  local failed
  failed="$(shasum -a 256 "$O1/compare.json")"
  COMPARE_JSON="$(compare_json partition:mcdata)" COMPARE_RC=0
  export COMPARE_JSON COMPARE_RC
  : >"$CALLS"
  run_o1b
  lacks COMPARE-OK
  lacks O1-COMPARED
  refute_grep '^cardlab' "$CALLS"
  [ "$(shasum -a 256 "$O1/compare.json")" = "$failed" ]
  refute_exists "$O1/o1-compared.txt"
}

@test "O1b: it needs O1's read record, R4's recorded review, both unchanged, the newest O1 and no earlier comparison" {
  setup_operational
  run_o1a
  local before
  before="$(cat "$O1/SHA256SUMS")"
  chmod u+w "$O1/SHA256SUMS"
  grep -v 'verify\.json$' "$O1/SHA256SUMS" >"$O1/SHA256SUMS.new" && mv "$O1/SHA256SUMS.new" "$O1/SHA256SUMS"
  : >"$CALLS"
  run_o1b
  lacks COMPARE-OK
  printf '%s\n' "$before" >"$O1/SHA256SUMS"
  chmod u+w "$O1/verify.json" && printf '%s\n' '{}' >"$O1/verify.json"
  run_o1b
  lacks COMPARE-OK
  printf '%s\n' "$VERIFY_JSON" >"$O1/verify.json"
  (cd "$O1" && shasum -a 256 -c SHA256SUMS)
  chmod u+w "$R4" "$R4/SHA256SUMS"
  grep -v 'accounting-review\.txt$' "$R4/SHA256SUMS" >"$R4/SHA256SUMS.new" && mv "$R4/SHA256SUMS.new" "$R4/SHA256SUMS"
  run_o1b
  lacks COMPARE-OK
  (cd "$R4" && shasum -a 256 flash-current.bin verify.json compare.json unallocated.json accounting.txt accounting-review.txt >SHA256SUMS)
  chmod u+w "$R4/flash-current.bin" && poke "$R4/flash-current.bin" 0x100 0x00
  run_o1b
  lacks COMPARE-OK
  refute_grep '^cardlab' "$CALLS"
  poke "$R4/flash-current.bin" 0x100 "$(python3 -I -c 'print((0x100 * 7 + 4) % 251)')"
  mkdir -m 700 "$BK/20261211-120009-operational-snapshot"
  run_o1b
  lacks COMPARE-OK
  refute_grep '^cardlab' "$CALLS"
  rmdir "$BK/20261211-120009-operational-snapshot"
  run_o1b
  has O1-COMPARED
  run_o1b
  lacks COMPARE-OK
  [ "$(cat "$O1/o1-compared.txt")" = O1-COMPARED ]
}

@test "O1c: O1-ACCEPTED with every line explained; the guest baseline is recorded with the review" {
  setup_operational
  accept_o1
  [ "$status" -eq 0 ]
  [ "$(cat "$O1/o1-accepted.txt")" = O1-ACCEPTED ]
  [ "$(cat "$O1/guest-baseline.txt")" = "$O1_GUEST" ]
  grep -q '  accounting-review\.txt$' "$O1/SHA256SUMS"
  grep -q '  guest-baseline\.txt$' "$O1/SHA256SUMS"
  (cd "$O1" && shasum -a 256 -c SHA256SUMS)
  local f
  for f in accounting-review.txt guest-baseline.txt SHA256SUMS; do
    [ "$(mode_of "$O1/$f")" = 400 ]
  done
}

@test "O1c: a guest change that is only allow-listed, not explained, is refused" {
  setup_operational
  run_o1a
  run_o1b
  grep -v '^DIFF partition:spiffs' "$O1/accounting.txt" | sed 's/$/: explained (synthetic)/' >"$O1/accounting-review.txt"
  run_o1c
  lacks O1-ACCEPTED
  has "UNEXPLAINED DIFF partition:spiffs"
  refute_exists "$O1/o1-accepted.txt" "$O1/guest-baseline.txt"
  sed 's/$/: /' "$O1/accounting.txt" >"$O1/accounting-review.txt"
  run_o1c
  lacks O1-ACCEPTED
  rm "$O1/accounting-review.txt"
  run_o1c
  lacks O1-ACCEPTED
  refute_exists "$O1/o1-accepted.txt"
}

@test "O1c: without O1-COMPARED, after acceptance, or with a newer snapshot, nothing is accepted" {
  setup_operational
  run_o1a
  run_o1b
  review_all "$O1"
  local bad
  for bad in "" FAILED "O1-COMPARED extra" O1-ACCEPTED; do
    printf '%s\n' "$bad" >"$O1/o1-compared.txt"
    run_o1c
    lacks O1-ACCEPTED || {
      echo "accepted with a comparison record holding '$bad'" >&2
      return 1
    }
  done
  rm "$O1/o1-compared.txt"
  run_o1c
  lacks O1-ACCEPTED
  printf '%s\n' O1-COMPARED >"$O1/o1-compared.txt"
  mkdir -m 700 "$BK/20261211-120009-operational-snapshot"
  run_o1c
  lacks O1-ACCEPTED
  rmdir "$BK/20261211-120009-operational-snapshot"
  run_o1c
  has O1-ACCEPTED
  chmod u+w "$O1/guest-baseline.txt" "$O1/SHA256SUMS"
  run_o1c
  lacks O1-ACCEPTED
  [ "$(grep -c 'accounting-review\.txt$' "$O1/SHA256SUMS")" = 1 ]
}

@test "O1c (stale or forged comparison record): the reports and verify.json are read again, and changed evidence is refused" {
  setup_operational
  run_o1a
  local case_ pristine="$BATS_TEST_TMPDIR/o1-read"
  cp -Rp "$O1" "$pristine"
  for case_ in coredump passed region pair unallocated identity verified baseline empty duplicate changed; do
    chmod -R u+w "$O1"
    rm -rf "${O1:?}"
    cp -Rp "$pristine" "$O1"
    COMPARE_JSON="$(compare_json partition:mcdata partition:spiffs)"
    export COMPARE_JSON
    run_o1b
    has O1-COMPARED
    review_all "$O1"
    forged_record "$case_"
    if [ "$case_" = changed ]; then
      review_all "$O1"
    else
      (cd "$O1" && shasum -a 256 -c SHA256SUMS >/dev/null) || {
        echo "the forged record for $case_ doesn't verify" >&2
        return 1
      }
    fi
    run_o1c
    lacks O1-ACCEPTED || {
      echo "accepted with a stale or forged $case_" >&2
      return 1
    }
    refute_exists "$O1/o1-accepted.txt"
  done
}

@test "O1c: an existing acceptance is never redone, even with the checksum list restored to before it" {
  setup_operational
  run_o1a
  run_o1b
  review_all "$O1"
  cp "$O1/SHA256SUMS" "$BATS_TEST_TMPDIR/sums-before-acceptance"
  run_o1c
  has O1-ACCEPTED
  chmod u+w "$O1/SHA256SUMS" "$O1/guest-baseline.txt" "$O1/accounting-review.txt"
  cp "$BATS_TEST_TMPDIR/sums-before-acceptance" "$O1/SHA256SUMS"
  run_o1c
  lacks O1-ACCEPTED
}

@test "O1c: a review half-recorded by an interrupted run is refused, and never listed twice" {
  setup_operational
  run_o1a
  run_o1b
  review_all "$O1"
  (cd "$O1" && shasum -a 256 accounting-review.txt >>SHA256SUMS)
  run_o1c
  lacks O1-ACCEPTED
  refute_exists "$O1/o1-accepted.txt"
  [ "$(grep -c 'accounting-review\.txt$' "$O1/SHA256SUMS")" = 1 ]
}

@test "O1d: binds O1 for operational, archives P1's binding byte for byte, and prints O1-BOUND-OPERATIONAL" {
  setup_operational
  accept_o1
  cp "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/p1-session.json"
  run_o1d
  [ "$status" -eq 0 ]
  has "rbind: replaced the binding for phase migration ($(realpath "$P1/flash.bin"))"
  has "RBIND-OK phase operational: launcher rollback image $(realpath "$O1/flash-current.bin")"
  has O1-BOUND-OPERATIONAL
  jq -e --arg d "$(realpath "$O1")" '.phase == "operational" and .layout == "launcher" and .backup_dir == $d and .resident == "mcdata" and .guest_filesystem == "littlefs"' "$BK/recovery-session.json" >/dev/null
  local w="$BK/20261211-130000-o1-bind-operational" h
  [ "$(cat "$w/o1-bound.txt")" = O1-BOUND-OPERATIONAL ]
  h="$(cat "$w/history-file.txt")"
  [ "$(find "$BK/recovery-session-history" -type f | wc -l | tr -d ' ')" = 1 ]
  cmp -s "$h" "$BATS_TEST_TMPDIR/p1-session.json"
  cmp -s "$w/session-before.json" "$BATS_TEST_TMPDIR/p1-session.json"
  cmp -s "$w/session-after.json" "$BK/recovery-session.json"
  has "HELD IN $h"
  (cd "$P1" && shasum -a 256 -c SHA256SUMS)
  (cd "$R4" && shasum -a 256 -c SHA256SUMS)
  cp "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/o1-session.json"
  run_o1d 20261211-130001
  lacks RBIND-OK
  lacks O1-BOUND-OPERATIONAL
  cmp -s "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/o1-session.json"
  [ "$(folders o1-bind-operational)" = 1 ]
}

@test "O1d then the emergency block: the bound O1 passes rgate, and P1 for migration is refused" {
  setup_operational
  accept_o1
  run_o1d
  has O1-BOUND-OPERATIONAL
  make_image "$FLASH_NOW" L 9
  : >"$CALLS"
  run_emergency migration "$P1" flash.bin
  refused_at_session
  run_twin operational "$O1" flash-current.bin
  has GATE-OK
  refute_grep 'write-flash' "$CALLS"
}

@test "O1d: an acceptance record that isn't O1-ACCEPTED, or a newer snapshot, binds nothing" {
  setup_operational
  accept_o1
  local bad
  for bad in "" O1-COMPARED "O1-ACCEPTED extra" o1-accepted; do
    chmod 600 "$O1/o1-accepted.txt"
    printf '%s\n' "$bad" >"$O1/o1-accepted.txt"
    run_o1d
    lacks RBIND-OK || {
      echo "bound with a record holding '$bad'" >&2
      return 1
    }
  done
  rm "$O1/o1-accepted.txt"
  run_o1d
  lacks RBIND-OK
  lacks Traceback
  lacks "HELD IN"
  printf '%s\n' O1-ACCEPTED >"$O1/o1-accepted.txt"
  mkdir -m 700 "$BK/20261211-120009-operational-snapshot"
  run_o1d
  lacks RBIND-OK
  session_unchanged
  [ "$(folders o1-bind-operational)" = 0 ]
  run_block "$O1D"
  lacks RBIND-OK
  session_unchanged
}

@test "O1d (stale or forged acceptance): checksums alone don't bind; the reports, verify.json and the review are read again" {
  setup_operational
  accept_o1
  local saved="$BATS_TEST_TMPDIR/o1-saved" case_
  cp -Rp "$O1" "$saved"
  for case_ in coredump passed region pair unallocated identity verified review empty incomplete duplicate changed; do
    chmod -R u+w "$O1"
    rm -rf "${O1:?}"
    cp -Rp "$saved" "$O1"
    forged_record "$case_"
    run_o1d
    lacks RBIND-OK || {
      echo "bound with a stale or forged $case_" >&2
      return 1
    }
    session_unchanged
  done
  [ "$(folders o1-bind-operational)" = 0 ]
}

@test "O1d: another device's record, a changed P1 or R4, or a session that isn't P1's for migration binds nothing" {
  setup_operational
  accept_o1
  local case_
  for case_ in mac p1 r4 phase source copy layout digest; do
    session_unchanged
    case "$case_" in
      mac) chmod u+w "$O1/mac.txt" && printf '%s\n' "$OTHER_MAC" >"$O1/mac.txt" && (cd "$O1" && chmod u+w SHA256SUMS && sed -i.bak "s/^[0-9a-f]*  mac\.txt$/$(shasum -a 256 mac.txt | cut -d' ' -f1)  mac.txt/" SHA256SUMS && rm SHA256SUMS.bak) ;;
      p1) chmod u+w "$P1/SHA256SUMS" && cp "$P1/SHA256SUMS" "$BK/p1-sums" && printf '%s\n' "0000000000000000000000000000000000000000000000000000000000000000  flash.bin" >"$P1/SHA256SUMS" ;;
      r4) chmod u+w "$R4/verify.json" && printf '%s\n' '{}' >"$R4/verify.json" ;;
      phase) bind restore "$P1" "$P1/flash.bin" standalone ;;
      source)
        backup_folder "$BK/p0" 1
        bind migration "$BK/p0" "$BK/p0/flash.bin" standalone
        ;;
      copy)
        new_folder "$BK/p1-copy"
        /bin/cp "$P1/flash.bin" "$P1/SHA256SUMS" "$BK/p1-copy/"
        bind migration "$BK/p1-copy" "$BK/p1-copy/flash.bin" standalone
        ;;
      layout) bind migration "$P1" "$P1/flash.bin" launcher ;;
      digest) jq '.image_sha256 = "0000000000000000000000000000000000000000000000000000000000000000"' "$BK/recovery-session.json" >"$BK/s.json" && mv "$BK/s.json" "$BK/recovery-session.json" ;;
    esac
    cp "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/before.json"
    run_o1d
    lacks RBIND-OK || {
      echo "bound despite $case_" >&2
      return 1
    }
    cmp -s "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/before.json"
    refute_exists "$BK/recovery-session-history"
    case "$case_" in
      mac) (cd "$O1" && printf '%s\n' "$FAKE_MAC" >mac.txt && sed -i.bak "s/^[0-9a-f]*  mac\.txt$/$(shasum -a 256 mac.txt | cut -d' ' -f1)  mac.txt/" SHA256SUMS && rm SHA256SUMS.bak) ;;
      p1) cp "$BK/p1-sums" "$P1/SHA256SUMS" ;;
      r4) printf '%s\n' '{"version": 1, "passed": true, "data_partitions": [{"label": "mcdata", "files": 14}]}' >"$R4/verify.json" ;;
      *) bind migration "$P1" "$P1/flash.bin" standalone ;;
    esac
  done
  run_o1d
  has O1-BOUND-OPERATIONAL
}

@test "O1d (failed transition): rbind failing after moving P1's binding stops, names the exact history file, retries nothing" {
  setup_operational
  accept_o1
  cp "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/p1-session.json"
  local text
  text="$(block_text "$O1D" O1_DIR_NAME="$(basename "$O1")")"
  run_text "mv() { case \"\$2\" in */recovery-session.json) return 1 ;; *) command mv \"\$@\" ;; esac; }
FAKE_DATE=20261211-130000
$text"
  [ "$status" -eq 0 ]
  has "no session is bound now"
  lacks O1-BOUND-OPERATIONAL
  refute_exists "$BK/recovery-session.json"
  local h
  h="$(find "$BK/recovery-session-history" -type f)"
  [ "$(printf '%s\n' "$h" | wc -l | tr -d ' ')" = 1 ]
  cmp -s "$h" "$BATS_TEST_TMPDIR/p1-session.json"
  cmp -s "$h" "$BK/20261211-130000-o1-bind-operational/session-before.json"
  has "HELD IN $h"
  refute_exists "$BK/20261211-130000-o1-bind-operational/o1-bound.txt"
  run_o1d 20261211-130005
  lacks RBIND-OK
  lacks O1-BOUND-OPERATIONAL
  refute_exists "$BK/recovery-session.json"
  [ "$(find "$BK/recovery-session-history" -type f | wc -l | tr -d ' ')" = 1 ]
  [ "$(folders o1-bind-operational)" = 1 ]
}

@test "O1d (failed transition): rbind refusing before the move leaves P1 bound and archives nothing" {
  setup_operational
  accept_o1
  ROLLBACK_VERIFY_RC=1
  export ROLLBACK_VERIFY_RC
  run_o1d
  has "nothing was bound"
  lacks RBIND-OK
  lacks O1-BOUND-OPERATIONAL
  lacks "HELD IN"
  session_unchanged
}

@test "O1d (fault injection): an rbind that reports success but binds something else, or drops the old binding, gets no marker" {
  setup_operational
  accept_o1
  local text fault
  text="$(block_text "$O1D" O1_DIR_NAME="$(basename "$O1")")"
  # Each fault breaks exactly one post-check: the real rbind runs, then the fault changes what it left behind.
  local -A faults=(
    [wrong-context]="jq '.guest_filesystem = \"spiffs\"' \"\$BK/recovery-session.json\" >\"\$BK/s.json\" && command mv \"\$BK/s.json\" \"\$BK/recovery-session.json\""
    [other-device]="jq '.device_mac = \"$OTHER_MAC\"' \"\$BK/recovery-session.json\" >\"\$BK/s.json\" && command mv \"\$BK/s.json\" \"\$BK/recovery-session.json\""
    [dropped]="command rm -f \"\$BK\"/recovery-session-history/*"
    [other-image]="ln \"\$O1/flash-current.bin\" \"\$O1/flash-hardlink.bin\" && jq --arg i \"\$(realpath \"\$O1\")/flash-hardlink.bin\" '.image = \$i' \"\$BK/recovery-session.json\" >\"\$BK/s.json\" && command mv \"\$BK/s.json\" \"\$BK/recovery-session.json\""
  )
  for fault in wrong-context other-device dropped other-image; do
    rm -f "$O1/flash-hardlink.bin"
    bind migration "$P1" "$P1/flash.bin" standalone
    rm -rf "${BK:?}/recovery-session-history" "${BK:?}"/*-o1-bind-operational
    run_text "functions -c rbind real_rbind
rbind() { real_rbind \"\$@\" || return; ${faults[$fault]}; }
FAKE_DATE=20261211-130000
$text"
    has "RBIND-OK phase operational"
    lacks O1-BOUND-OPERATIONAL || {
      echo "marker printed with a faulty rbind ($fault)" >&2
      return 1
    }
    refute_exists "$BK/20261211-130000-o1-bind-operational/o1-bound.txt"
  done
}

# The rehearsal block with its scratch folder and O1 filled in.
dry_text() { # DRY_FOLDER
  block_text "$DRYBIND" "DRY_FOLDER=$1" O1_DIR_NAME="$(basename "$O1")"
}

run_prep() { FAKE_DATE="${1:-20261211-125900}" run_block "$DRYRUN" O1_DIR_NAME="$(basename "$O1")"; }

@test "O1d-1: the rehearsal is O1d-2's exact chain, inside a subshell that sets BK to a scratch folder only" {
  local dry live
  dry="$(block_text "$DRYBIND")"
  live="$(block_text "$O1D")"
  [ "$(printf '%s\n' "$dry" | head -n 1)" = '( W="" && BK=DRY_FOLDER && case "$BK" in /*-o1-bind-dryrun) ;; *) false ;; esac &&' ]
  [ "$(printf '%s\n' "$dry" | tail -n 1)" = ')' ]
  [ "$(printf '%s\n' "$dry" | sed '1d;$d')" = "$live" ]
}

@test "O1d-1: the rehearsal binds only inside its scratch folder; the real binding, history, BK and W are unchanged" {
  setup_operational
  accept_o1
  cp "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/p1-session.json"
  run_prep
  [ "$status" -eq 0 ]
  has DRYRUN-READY
  local dry="$BK/20261211-125900-o1-bind-dryrun"
  [ -d "$dry/$(basename "$O1")" ]
  run_text "W=caller-w
FAKE_DATE=20261211-130000
$(dry_text "$dry")
print -r -- \"AFTER BK=\$BK W=\$W\""
  has O1-BOUND-OPERATIONAL
  has "AFTER BK=$BK W=caller-w"
  jq -e --arg d "$(realpath "$dry/$(basename "$O1")")" '.phase == "operational" and .backup_dir == $d' "$dry/recovery-session.json" >/dev/null
  [ -f "$dry/20261211-130000-o1-bind-operational/o1-bound.txt" ]
  cmp -s "$BK/recovery-session.json" "$BATS_TEST_TMPDIR/p1-session.json"
  refute_exists "$BK/recovery-session-history"
  [ "$(folders o1-bind-operational)" = 0 ]
}

@test "O1d-1: a BK that isn't an absolute scratch dry-run folder is refused, and binds nothing" {
  setup_operational
  accept_o1
  run_prep
  has DRYRUN-READY
  local bad
  for bad in "$BK" "20261211-125900-o1-bind-dryrun" "$BK/20261211-125900-o1-bind-dryrun/" "$BK/other"; do
    run_text "FAKE_DATE=20261211-130000
$(dry_text "$bad")"
    lacks RBIND-OK || {
      echo "the rehearsal ran with BK=$bad" >&2
      return 1
    }
    session_unchanged
    [ "$(folders o1-bind-operational)" = 0 ]
    refute_exists "$BK/20261211-125900-o1-bind-dryrun/recovery-session-history"
  done
}

@test "O1d-2: a W left in the shell by an earlier run is reset, so a refused run names no history file" {
  setup_operational
  accept_o1
  run_o1d
  has O1-BOUND-OPERATIONAL
  local old="$BK/20261211-130000-o1-bind-operational"
  run_text "W=$old
FAKE_DATE=20261211-130005
$(block_text "$O1D" O1_DIR_NAME="$(basename "$O1")")"
  lacks RBIND-OK
  lacks "HELD IN"
}

@test "O1d-1: a W left in the shell is reset even when the scratch-folder guard refuses" {
  setup_operational
  accept_o1
  local other="$BK/other" old="$BATS_TEST_TMPDIR/old-w"
  mkdir -m 700 "$other" "$other/recovery-session-history" "$old"
  printf '%s\n' '{"synthetic": "binding"}' >"$old/session-before.json"
  cp "$old/session-before.json" "$other/recovery-session-history/20261211T000000Z-migration-0.json"
  run_text "W=$old
$(dry_text "$other")"
  lacks RBIND-OK
  lacks "HELD IN"
}

@test "O1d-1: the preparation refuses an O1 whose evidence changed since its SHA256SUMS" {
  setup_operational
  accept_o1
  chmod u+w "$O1/accounting.txt"
  printf '%s\n' 'DIFF partition:mcdata' >"$O1/accounting.txt"
  run_prep
  lacks DRYRUN-READY
}
