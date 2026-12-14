#!/usr/bin/env bats
# Baseline bindings (#9): a development unit's factory or as-found image, which holds no
# MeshCore identity, bound with rbind --baseline (layout "baseline") and restored only through
# rgate. Every gate that needs a MeshCore rollback image refuses such a binding, and the
# MeshCore bindings still refuse a baseline image. esptool and cardlab are stubs; jq, realpath
# and shasum are real. All values are fake.
#
# The cardlab stub models the real verifier, as pinned against it in
# tools/cardlab/tests/test_baseline_session.py: each fake backup dir's KIND file says what its
# image is. A MeshCore image passes a plain verify and fails --baseline; a baseline image fails
# a plain verify and every Launcher context, and passes --baseline with "mode": "baseline".
# The fake baseline image has arduino-esp32's default table, the standalone shape (one SPIFFS
# partition, spiffs at 0x670000): only the binding's layout keeps it from the MeshCore paths.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
LAUNCHER_FLAGS="--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs"
TABLE='{"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x670000", "size": "0x180000"}]}'

backup_dir() { # DIR BYTE KIND [MAC]: a fake backup whose image differs from others by BYTE
  mkdir -m 700 "$1"
  printf '%s\n' "${4:-$FAKE_MAC}" >"$1/mac.txt"
  printf '%s\n' "$3" >"$1/KIND"
  dd if=/dev/zero of="$1/flash.bin" bs=1048576 count=8 2>/dev/null
  printf '%b' "$2" | dd of="$1/flash.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  (cd "$1" && shasum -a 256 flash.bin >SHA256SUMS)
}

# A session as rbind writes it, built independently of rbind: FILE PHASE DIR LAYOUT [MAC].
write_session() {
  local context=""
  if [ "$4" = launcher ]; then
    context=', "resident": "mcdata", "resident_size": "0x70000", "guest": "spiffs", "guest_size": "0x70000", "guest_filesystem": "littlefs"'
  fi
  cat >"$1" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261213T000000Z",
 "phase": "$2", "device_mac": "${5:-$FAKE_MAC}", "backup_dir": "$(realpath "$3")",
 "image": "$(realpath "$3/flash.bin")", "image_sha256": "$(shasum -a 256 <"$3/flash.bin" | cut -d' ' -f1)",
 "layout": "$4"$context}
JSON
}

edit_session() { # JQ_FILTER: rewrite the bound session
  jq "$1" "$BK/recovery-session.json" >"$BK/edited.json" && mv "$BK/edited.json" "$BK/recovery-session.json"
}

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  BK="$BATS_TEST_TMPDIR/dev-root"
  mkdir -m 700 "$BK"
  DX0="$BK/dx0"
  DX1="$BK/dx1"
  backup_dir "$DX0" '\x00' baseline
  backup_dir "$DX1" '\x01' meshcore
  B="$DX0"
  IMG="$DX0/flash.bin"
  RPHASE=rehearsal
  P="$BK/restore"
  mkdir -m 700 "$P"
  cp "$DX1/flash.bin" "$P/flash-current.bin"
  PORT=/dev/null
  ESP_READ_MAC_OUT="MAC:                $FAKE_MAC"
  write_session "$BK/recovery-session.json" rehearsal "$DX0" baseline
  export B P IMG PORT BK RPHASE

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac) printf '%s\n' "$ESP_READ_MAC_OUT" ;;
      get-security-info) printf '%s\n' "${ESP_SECURITY_OUT-$SECURITY_DISABLED}" ;;
      verify-flash) return "${ESP_VERIFY_RC:-0}" ;;
      write-flash | erase-region) echo WROTE ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    local kind sha
    case "$1 $2" in
      "image verify")
        [ "$4" = --sha256sums ] && [ "$5" = "$B/SHA256SUMS" ] || return 2
        kind="$(cat "$(dirname "$3")/KIND")"
        sha="${VERIFY_IMAGE_SHA-$(shasum -a 256 <"$3" | cut -d' ' -f1)}"
        if [ -z "${CARDLAB_FAIL-}" ]; then
          case "$kind:${*:6}" in
            meshcore:)
              echo "{\"version\": 1, \"passed\": true, \"image\": {\"sha256\": \"$sha\"}, \"partition_table\": $TABLE, \"meshcore\": {\"identity\": {\"present\": true}}}"
              return 0
              ;;
            baseline:--baseline)
              echo "{\"version\": 1, ${BASELINE_MODE-\"mode\": \"baseline\",} \"passed\": ${BASELINE_PASSED-true}, \"image\": {\"sha256\": \"$sha\"}, \"partition_table\": $TABLE}"
              return "${BASELINE_RC:-0}"
              ;;
          esac
        fi
        if [ "${*:6}" = --baseline ]; then
          echo "{\"version\": 1, \"mode\": \"baseline\", \"passed\": false, \"image\": {\"sha256\": \"$sha\"}, \"partition_table\": $TABLE}"
        else
          echo "{\"version\": 1, \"passed\": false, \"image\": {\"sha256\": \"$sha\"}, \"partition_table\": $TABLE}"
        fi
        return 1
        ;;
      "image compare")
        echo '{"code_identical": true, "same_size": true, "boot_slot_identical": true}'
        return 1
        ;;
      *)
        echo '{"version": 1, "passed": true}'
        return 0
        ;;
    esac
  }
}

r1() { rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"; }
r2() { rgate && r2check && r2extract && esp write-flash 0x670000 "$P/backup-spiffs.bin"; }
refute_written() { ! grep -q 'WROTE\|write-flash\|erase-region' "$CALLS"; }
refute_device() { ! grep -q '^esp ' "$CALLS"; }
# A bare "! cmd" never fails a bats test (errexit ignores it), so these are functions.
refute_cardlab() { ! grep -q "^cardlab${1-}" "$CALLS"; }
has() { [[ "$output" == *"$1"* ]] || {
  echo "not in the output: $1" >&2
  return 1
}; }
lacks() { [[ "$output" != *"$1"* ]] || {
  echo "unexpected in the output: $1" >&2
  return 1
}; }

# --- rbind --baseline ---

@test "rbind --baseline: binds a non-MeshCore image, verified in baseline mode, offline and privately" {
  rm "$BK/recovery-session.json"
  run rbind --phase rehearsal --baseline
  [ "$status" -eq 0 ]
  has "RBIND-OK phase rehearsal: baseline rollback image $(realpath "$IMG")"
  refute_device
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS --baseline" "$CALLS"
  [ "$(ls -l "$BK/recovery-session.json" | cut -c1-10)" = "-rw-------" ]
  [ ! -e "$BK/recovery-session.json.new" ]
  [ ! -e "$BK/recovery-session.json.new.verify" ]
  _session_valid "$BK/recovery-session.json"
  [ "$(jq -c 'keys' "$BK/recovery-session.json")" = \
    '["backup_dir","created_utc","device_mac","image","image_sha256","kind","layout","phase","version"]' ]
  [ "$(jq -r '[.phase, .device_mac, .image, .layout] | join(" ")' "$BK/recovery-session.json")" = \
    "rehearsal $FAKE_MAC $(realpath "$IMG") baseline" ]
}

@test "rbind --baseline: a MeshCore image is never bound as a baseline" {
  rm "$BK/recovery-session.json"
  B="$DX1"
  IMG="$DX1/flash.bin"
  run rbind --phase rehearsal --baseline
  [ "$status" -ne 0 ]
  has "does not verify"
  [ ! -e "$BK/recovery-session.json" ]
  [ ! -e "$BK/recovery-session.json.new" ]
  [ ! -e "$BK/recovery-session.json.new.verify" ]
}

@test "rbind: a baseline image is still refused as standalone and with a Launcher context" {
  rm "$BK/recovery-session.json"
  run rbind --phase rehearsal --standalone
  [ "$status" -ne 0 ]
  has "does not verify"
  # shellcheck disable=SC2086 # the flags are deliberately split into words
  run rbind --phase rehearsal $LAUNCHER_FLAGS
  [ "$status" -ne 0 ]
  [ ! -e "$BK/recovery-session.json" ]
  refute_cardlab '.*--baseline'
}

@test "rbind --baseline: conflicting, repeated or incomplete options bind nothing, before cardlab runs" {
  rm "$BK/recovery-session.json"
  for args in \
    "--baseline" "--phase rehearsal --baseline --standalone" "--phase rehearsal --standalone --baseline" \
    "--phase rehearsal --baseline --baseline" "--phase rehearsal --baseline $LAUNCHER_FLAGS" \
    "--phase rehearsal $LAUNCHER_FLAGS --baseline" "--phase rehearsal --baseline --resident mcdata" \
    "--phase rehearsal --baseline --guest-filesystem littlefs" "--phase rehearsal --baseline --replaces" \
    "--phase rehearsal --baseline yes" "--phase Rehearsal --baseline"; do
    : >"$CALLS"
    # shellcheck disable=SC2086 # each case is a word list
    run rbind $args
    [ "$status" -ne 0 ] || {
      echo "accepted: $args" >&2
      return 1
    }
    refute_cardlab || {
      echo "cardlab ran: $args" >&2
      return 1
    }
    [ ! -e "$BK/recovery-session.json" ]
    [ ! -e "$BK/recovery-session.json.new" ]
  done
  refute_device
}

@test "rbind --baseline: a report that is not a passed baseline verification of this image binds nothing" {
  rm "$BK/recovery-session.json"
  for case in mode-missing mode-other mode-null digest passed-false failed-status; do
    unset BASELINE_MODE VERIFY_IMAGE_SHA BASELINE_PASSED BASELINE_RC
    case "$case" in
      mode-missing) BASELINE_MODE="" ;;
      mode-other) BASELINE_MODE='"mode": "meshcore",' ;;
      mode-null) BASELINE_MODE='"mode": null,' ;;
      passed-false) BASELINE_PASSED=false ;; # an exit status that disagrees with the report
      failed-status) BASELINE_RC=1 ;;        # and the reverse
      digest) VERIFY_IMAGE_SHA="$(printf '0%.0s' {1..64})" ;;
    esac
    run rbind --phase rehearsal --baseline
    [ "$status" -ne 0 ] || {
      echo "accepted: $case" >&2
      return 1
    }
    [ ! -e "$BK/recovery-session.json" ]
    [ ! -e "$BK/recovery-session.json.new" ]
    [ ! -e "$BK/recovery-session.json.new.verify" ]
  done
}

@test "rbind --baseline: never replaces another device's session (a stale BK)" {
  DAILY="$BATS_TEST_TMPDIR/daily-root"
  mkdir -m 700 "$DAILY"
  backup_dir "$DAILY/o1" '\x02' meshcore "$OTHER_MAC"
  write_session "$DAILY/recovery-session.json" operational "$DAILY/o1" standalone "$OTHER_MAC"
  cp "$DAILY/recovery-session.json" "$BATS_TEST_TMPDIR/daily-before.json"
  BK="$DAILY"
  run rbind --phase rehearsal --replaces operational --baseline
  [ "$status" -ne 0 ]
  has "another device"
  cmp -s "$BATS_TEST_TMPDIR/daily-before.json" "$DAILY/recovery-session.json"
  [ ! -e "$DAILY/recovery-session-history" ]
  [ ! -e "$DAILY/recovery-session.json.new" ]
  refute_cardlab
}

@test "rbind: a baseline session is never replaced by another device's binding" {
  backup_dir "$BK/other" '\x03' meshcore "$OTHER_MAC"
  cp "$BK/recovery-session.json" "$BK/before.json"
  B="$BK/other"
  IMG="$BK/other/flash.bin"
  for layout in --standalone --baseline; do
    run rbind --phase migration --replaces rehearsal "$layout"
    [ "$status" -ne 0 ]
    has "another device"
    cmp -s "$BK/before.json" "$BK/recovery-session.json"
  done
  # shellcheck disable=SC2086 # the flags are deliberately split into words
  run rbind --phase migration --replaces rehearsal $LAUNCHER_FLAGS
  [ "$status" -ne 0 ]
  cmp -s "$BK/before.json" "$BK/recovery-session.json"
  [ ! -e "$BK/recovery-session-history" ]
}

@test "rbind: on the same device, a baseline and a MeshCore binding replace each other with --replaces" {
  cp "$BK/recovery-session.json" "$BK/baseline.json"
  B="$DX1"
  IMG="$DX1/flash.bin"
  run rbind --phase dev-meshcore --standalone
  [ "$status" -ne 0 ]
  has "already bound (phase 'rehearsal'"
  run rbind --phase dev-meshcore --replaces rehearsal --standalone
  [ "$status" -eq 0 ]
  has "replaced the binding for phase rehearsal ($(realpath "$DX0/flash.bin"))"
  cmp -s "$BK/baseline.json" "$BK/recovery-session-history/"*-rehearsal-0.json
  [ "$(jq -r .layout "$BK/recovery-session.json")" = standalone ]
  B="$DX0"
  IMG="$DX0/flash.bin"
  run rbind --phase rehearsal --replaces dev-meshcore --baseline
  [ "$status" -eq 0 ]
  [ "$(jq -r .layout "$BK/recovery-session.json")" = baseline ]
  [ "$(ls "$BK/recovery-session-history" | wc -l | tr -d ' ')" = 2 ]
}

@test "rbind: replacing a MeshCore binding with another MeshCore binding is unchanged (no new check)" {
  # The device check above is for baseline bindings only; MeshCore-to-MeshCore rebinding
  # behaves exactly as before this mode existed.
  backup_dir "$BK/other" '\x03' meshcore "$OTHER_MAC"
  write_session "$BK/recovery-session.json" migration "$DX1" standalone
  B="$BK/other"
  IMG="$BK/other/flash.bin"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -eq 0 ]
  [ "$(jq -r .device_mac "$BK/recovery-session.json")" = "$OTHER_MAC" ]
}

# --- rgate: the one gate that accepts a baseline binding ---

BASELINE_HINT="rgate: baseline image: after the restore, before the device boots (esp leaves it in download mode), take a new full read, confirm it with verify-flash and cmp it with"

@test "rgate: a baseline binding restores its image (R1), and says it is a baseline" {
  run r1
  [ "$status" -eq 0 ]
  has "bound for phase rehearsal (baseline layout)"
  # Review S2: the check after a baseline restore is made before the device boots, by bytes.
  has "$BASELINE_HINT $IMG; cardlab image compare is for MeshCore images only"
  has GATE-OK
  grep -q "write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 $IMG" "$CALLS"
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS --baseline" "$CALLS"
  jq -e '.mode == "baseline" and .passed == true' "$P/backup-verify.json"
  cmp -s "$BK/recovery-session.json" "$P/session-now.json"
  [ -s "$P/safety-read.sha256" ]
}

@test "rgate: a MeshCore binding gets no baseline hint" {
  write_session "$BK/recovery-session.json" rehearsal "$DX1" standalone
  B="$DX1"
  IMG="$DX1/flash.bin"
  run r1
  [ "$status" -eq 0 ]
  has "(standalone layout)"
  has GATE-OK
  lacks "baseline image:"
}

@test "rgate: a baseline binding still needs this device, security off and a matching safety read" {
  for case in mac security verify; do
    : >"$CALLS"
    unset ESP_SECURITY_OUT ESP_VERIFY_RC
    ESP_READ_MAC_OUT="MAC:                $FAKE_MAC"
    case "$case" in
      mac) ESP_READ_MAC_OUT="MAC:                $OTHER_MAC" ;;
      security) ESP_SECURITY_OUT=$'Secure Boot: Enabled\nFlash Encryption: Disabled' ;;
      verify) ESP_VERIFY_RC=1 ;;
    esac
    run r1
    [ "$status" -ne 0 ] || {
      echo "accepted: $case" >&2
      return 1
    }
    refute_written
    lacks GATE-OK
  done
}

@test "rgate: a baseline image that no longer verifies as a baseline is refused at the device stage" {
  CARDLAB_FAIL=1
  run r1
  [ "$status" -ne 0 ]
  has "no longer verifies"
  refute_written
}

@test "rgate: the binding's layout decides the mode, so neither kind of image passes as the other" {
  write_session "$BK/recovery-session.json" rehearsal "$DX1" baseline
  B="$DX1"
  IMG="$DX1/flash.bin"
  run r1
  [ "$status" -ne 0 ]
  refute_written
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS --baseline" "$CALLS"
  : >"$CALLS"
  write_session "$BK/recovery-session.json" rehearsal "$DX0" standalone
  B="$DX0"
  IMG="$DX0/flash.bin"
  run r1
  [ "$status" -ne 0 ]
  refute_written
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS" "$CALLS"
}

@test "rgate: a baseline session with a layout context, or another layout name, is invalid" {
  cp "$BK/recovery-session.json" "$BK/good.json"
  for filter in '.resident = "mcdata"' '.guest_filesystem = "littlefs"' '.mode = "baseline"' \
    '.layout = "Baseline"' '.layout = "baseline-meshcore"' '.layout = null'; do
    cp "$BK/good.json" "$BK/recovery-session.json"
    edit_session "$filter"
    : >"$CALLS"
    run rgate
    [ "$status" -ne 0 ] || {
      echo "accepted: $filter" >&2
      return 1
    }
    has "is invalid"
    refute_device
  done
}

# --- every other gate refuses a baseline binding ---

@test "fgate: refuses a baseline binding before the slot plan and the device" {
  FW="$BATS_TEST_TMPDIR/firmware.bin"
  printf 'fake app image' >"$FW"
  FWSHA="$(shasum -a 256 <"$FW" | cut -d' ' -f1)"
  SLOT=app0 SLOTSUB=ota_0 SLOTOFF=0x10000 SLOTSIZE=0x330000
  export FW FWSHA SLOT SLOTSUB SLOTOFF SLOTSIZE
  run fgate
  [ "$status" -ne 0 ]
  has "baseline"
  lacks FGATE-OK
  refute_device
  refute_cardlab
  [ ! -e "$P/slot-offset.txt" ]
  [ ! -e "$P/slot-artifact.bin" ]
}

@test "egate: refuses a baseline binding before the erase plan and the device" {
  RESIDENT=mcdata RESIDENTSIZE=0x70000 GUEST=spiffs GUESTSIZE=0x70000
  ERASEOFF=0x730000 ERASELEN=0xd0000 GUESTAPP=bitpir
  GUESTFW="$BATS_TEST_TMPDIR/guest.bin"
  printf 'fake guest' >"$GUESTFW"
  GUESTFWSHA="$(shasum -a 256 <"$GUESTFW" | cut -d' ' -f1)"
  export RESIDENT RESIDENTSIZE GUEST GUESTSIZE ERASEOFF ERASELEN GUESTAPP GUESTFW GUESTFWSHA
  run egate
  [ "$status" -ne 0 ]
  has "baseline"
  lacks EGATE-OK
  refute_device
  refute_cardlab
  [ ! -e "$P/erase-offset.txt" ]
  [ ! -e "$P/erase-length.txt" ]
  [ ! -e "$P/erase-artifact.bin" ]
}

@test "R2: r2check refuses a baseline binding after rgate passed, and nothing is written" {
  run r2
  [ "$status" -ne 0 ]
  has GATE-OK
  has "standalone"
  refute_written
  [ ! -e "$P/backup-spiffs.bin" ]
  refute_cardlab ' image compare'
}

@test "r2extract: refuses a baseline binding on its own, and leaves no cut" {
  rgate >/dev/null
  run r2extract
  [ "$status" -ne 0 ]
  has "baseline"
  [ ! -e "$P/backup-spiffs.bin" ]
  [ ! -e "$P/backup-spiffs.bin.tmp" ]
}

@test "pgate: a baseline binding is never a migration source" {
  VOL="$BATS_TEST_TMPDIR/vol.bin"
  dd if=/dev/zero of="$VOL" bs=65536 count=7 2>/dev/null
  SRC="$B/flash.bin" SRCPART=spiffs PART=mcdata PARTSIZE=0x70000
  export VOL SRC SRCPART PART PARTSIZE
  run pgate
  [ "$status" -ne 0 ]
  has "standalone"
  lacks PGATE-OK
  refute_device
  [ ! -e "$P/part-offset.txt" ]
}

# --- zsh, the owner's interactive shell ---

@test "zsh: rbind --baseline, rgate and fgate's refusal work as in bash" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || {
      echo "zsh is required in CI" >&2
      return 1
    }
    skip "zsh not installed"
  fi
  rm "$BK/recovery-session.json"
  cat >"$BATS_TEST_TMPDIR/session.zsh" <<EOF
source "$LIB"
BK="$BK"; P="$P"; PORT=/dev/null; RPHASE=rehearsal
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print "WROTE \$IMG" ;;
  esac
}
cardlab() {
  [ "\${@[-1]}" = --baseline ] || return 1
  print "{\"version\": 1, \"mode\": \"baseline\", \"passed\": true, \"image\": {\"sha256\": \"\$(shasum -a 256 <"\$3" | cut -d' ' -f1)\"}}"
}
B="$DX0"; IMG="$DX0/flash.bin"
rbind --phase rehearsal --baseline || exit 1
rgate && esp write-flash 0x0 "\$IMG"
FW="$DX1/flash.bin" FWSHA=0 SLOT=app0 SLOTSUB=ota_0 SLOTOFF=0x10000 SLOTSIZE=0x330000
fgate && print FGATE-PASSED
exit 0
EOF
  run zsh -f "$BATS_TEST_TMPDIR/session.zsh"
  [ "$status" -eq 0 ]
  has RBIND-OK
  has "(baseline layout)"
  has "WROTE $DX0/flash.bin"
  lacks FGATE-PASSED
}

# --- the runbook's read-back after a baseline restore, before boot (review S2) ---

GUIDE="$BATS_TEST_DIRNAME/../../../docs/guides/meshcore-identity-backup.md"

# The runbook's one sh block that contains MARKER, as the owner pastes it.
guide_block() {
  python3 -I - "$GUIDE" "$1" <<'PY'
import sys
blocks, cur = [], None
for line in open(sys.argv[1], encoding="utf-8").read().split("\n"):
    if cur is None and line.strip() == "```sh":
        cur = []
    elif cur is not None and line.strip() == "```":
        blocks.append("\n".join(cur))
        cur = None
    elif cur is not None:
        cur.append(line)
hits = [b for b in blocks if sys.argv[2] in b]
if len(hits) != 1:
    sys.exit(f"{len(hits)} runbook blocks contain {sys.argv[2]!r}")
print(hits[0])
PY
}

# Runs that block under zsh -f after the real helpers. The device is $FLASH_NOW: read-flash
# copies it (READ_FROM: a stale read of another file instead; READ_CORRUPT flips a byte of the
# copy; READ_TRUNCATE keeps its first 4 MiB), and verify-flash compares a file with it over
# the file's own length, as esptool does.
run_readback() {
  local block
  block="$(guide_block 'echo BASELINE-RESTORE-OK')" || return 1
  cat >"$BATS_TEST_TMPDIR/readback.zsh" <<ZSH
source "$LIB"
B="$B"; IMG="$IMG"; P="$P"; PORT=/dev/null; FLASH_NOW="$FLASH_NOW"; CALLS="$CALLS"
esp() {
  print -r -- "esp \$*" >>"\$CALLS"
  case "\$1" in
    read-mac) print -r -- "MAC:                ${MAC_NOW:-$FAKE_MAC}" ;;
    read-flash)
      cp "${READ_FROM:-\$FLASH_NOW}" "\$4" || return 1
      [[ -z "${READ_CORRUPT-}" ]] || printf 'x' | dd of="\$4" bs=1 seek=65536 conv=notrunc 2>/dev/null
      [[ -z "${READ_TRUNCATE-}" ]] || python3 -I -c 'import sys; open(sys.argv[1], "r+b").truncate(0x400000)' "\$4"
      ;;
    verify-flash) cmp -s -n "\$(( \$(wc -c <"\$3") ))" "\$3" "\$FLASH_NOW" ;;
    *) return 9 ;;
  esac
}
$block
ZSH
  run zsh -f "$BATS_TEST_TMPDIR/readback.zsh"
}

need_zsh() {
  command -v zsh >/dev/null && return 0
  [ -z "${REQUIRE_ZSH-}" ] || {
    echo "zsh is required in CI" >&2
    return 1
  }
  skip "zsh not installed"
}

@test "runbook: an exact baseline restore reads back as BASELINE-RESTORE-OK, before boot and without a write" {
  need_zsh
  FLASH_NOW="$BATS_TEST_TMPDIR/flash-now.bin"
  cp "$IMG" "$FLASH_NOW"
  run_readback
  [ "$status" -eq 0 ]
  has BASELINE-RESTORE-OK
  rv="$(find "$P" -maxdepth 1 -name 'post-restore-*')"
  [ "$(cat "$rv/restore-ok.txt")" = BASELINE-RESTORE-OK ]
  cmp -s "$IMG" "$rv/flash-restored.bin"
  grep -qx "esp verify-flash 0x0 $rv/flash-restored.bin" "$CALLS"
  refute_written
}

@test "runbook: a baseline read-back that differs, is stale, corrupt, short or from another device is never OK" {
  need_zsh
  FLASH_NOW="$BATS_TEST_TMPDIR/flash-now.bin"
  for case in differs stale corrupt short device; do
    : >"$CALLS"
    cp "$IMG" "$FLASH_NOW"
    unset READ_FROM READ_CORRUPT READ_TRUNCATE MAC_NOW
    case "$case" in
      differs) cp "$DX1/flash.bin" "$FLASH_NOW" ;;
      stale)
        cp "$DX1/flash.bin" "$FLASH_NOW"
        READ_FROM="$IMG"
        ;;
      corrupt) READ_CORRUPT=1 ;;
      short) READ_TRUNCATE=1 ;;
      device) MAC_NOW="$OTHER_MAC" ;;
    esac
    P="$BK/restore-$case"
    mkdir -m 700 "$P"
    run_readback
    [ "$status" -ne 0 ] || {
      echo "accepted: $case" >&2
      return 1
    }
    lacks BASELINE-RESTORE-OK
    has "$P/post-restore-"
    [ -z "$(find "$P" -name restore-ok.txt)" ]
    if [ "$case" = device ]; then
      ! grep -q 'esp read-flash' "$CALLS" || return 1
    else
      grep -q 'esp read-flash' "$CALLS"
    fi
    refute_written
  done
}
