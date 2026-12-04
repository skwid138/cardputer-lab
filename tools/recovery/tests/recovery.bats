#!/usr/bin/env bats
# Failure-path tests for the restore safety helpers. esptool and cardlab are replaced by
# stubs so the gate logic is tested without a device. All values are fake.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
GOOD_VERIFY='{"version": 1, "passed": true, "partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x670000", "size": "0x180000"}]}}'
# What the zsh stubs print: the standalone table rgate's standalone context requires (#47).
ZSH_VERIFY='{"partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}]}}'
GOOD_COMPARE='{"version": 1, "passed": false, "code_identical": true, "same_size": true, "boot_slot_identical": true}'

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  B="$BATS_TEST_TMPDIR/backup"
  P="$BATS_TEST_TMPDIR/pre-restore"
  IMG="$B/flash.bin"
  PORT=/dev/null
  mkdir -p "$B" "$P"
  printf '%s\n' "$FAKE_MAC" >"$B/mac.txt"
  dd if=/dev/zero of="$IMG" bs=1048576 count=8 2>/dev/null
  cp "$IMG" "$P/flash-current.bin"
  : >"$B/SHA256SUMS"
  ESP_READ_MAC_OUT=$(printf 'MAC:                %s\nMAC:                %s\n' "$FAKE_MAC" "$FAKE_MAC")
  # The recovery session (#47) binds this backup for this phase; rgate needs it. Written
  # literally here, independent of rbind (tested in rgate-session.bats).
  BK="$BATS_TEST_TMPDIR/bk"
  RPHASE=rehearsal
  mkdir -m 700 "$BK"
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261203T000000Z",
 "phase": "rehearsal", "device_mac": "$FAKE_MAC", "backup_dir": "$(realpath "$B")",
 "image": "$(realpath "$IMG")", "image_sha256": "$(shasum -a 256 <"$IMG" | cut -d' ' -f1)",
 "layout": "standalone"}
JSON
  export B P IMG PORT BK RPHASE

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac) printf '%s\n' "$ESP_READ_MAC_OUT"; return "${ESP_READ_MAC_RC:-0}" ;;
      get-security-info) printf '%s\n' "${ESP_SECURITY_OUT-$SECURITY_DISABLED}"; return "${ESP_SECURITY_RC:-0}" ;;
      verify-flash) return "${ESP_VERIFY_RC:-0}" ;;
      write-flash) echo WROTE; return 0 ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    case "$2" in
      verify)
        [ -z "${CARDLAB_VERIFY_HOOK-}" ] || eval "$CARDLAB_VERIFY_HOOK"
        # Like the real report, the image's own digest.
        printf '%s\n' "${CARDLAB_VERIFY_JSON-$GOOD_VERIFY}" | jq --arg s "$(shasum -a 256 <"$3" | cut -d' ' -f1)" '.image = {sha256: $s}'
        return "${CARDLAB_VERIFY_RC:-0}"
        ;;
      compare)
        [ -z "${CARDLAB_COMPARE_HOOK-}" ] || eval "$CARDLAB_COMPARE_HOOK"
        printf '%s\n' "${CARDLAB_COMPARE_JSON-$GOOD_COMPARE}"
        return "${CARDLAB_COMPARE_RC:-1}"
        ;;
    esac
  }
}

r1() { rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"; }
r2() { rgate && r2check && r2extract && esp write-flash 0x670000 "$P/backup-spiffs.bin"; }
r2tail() { r2check && r2extract && esp write-flash 0x670000 "$P/backup-spiffs.bin"; }

refute_written() { ! grep -q 'write-flash' "$CALLS"; }

# --- macrec ---

@test "macrec: collapses esptool's duplicate MAC lines into one address" {
  run macrec "$P/mac.txt"
  [ "$status" -eq 0 ]
  [ "$(cat "$P/mac.txt")" = "$FAKE_MAC" ]
}

@test "macrec: fails when esptool fails, even if MAC lines were printed" {
  ESP_READ_MAC_RC=2
  run macrec "$P/mac.txt"
  [ "$status" -eq 1 ]
  [ ! -e "$P/mac.txt" ]
}

@test "macrec: fails on no MAC, two different MACs, or a malformed MAC" {
  for output in "nothing here" "MAC: $FAKE_MAC"$'\n'"MAC: $OTHER_MAC" "MAC: not-a-mac"; do
    ESP_READ_MAC_OUT="$output"
    run macrec "$P/mac.txt"
    [ "$status" -eq 1 ]
    [ ! -e "$P/mac.txt" ]
  done
}

@test "macrec: removes a stale record before trying" {
  printf '%s\n' "$OTHER_MAC" >"$P/mac.txt"
  ESP_READ_MAC_RC=2
  run macrec "$P/mac.txt"
  [ ! -e "$P/mac.txt" ]
}

# --- security_ok ---

@test "security_ok: passes only when secure boot and flash encryption are disabled" {
  run security_ok "$P/sec.txt"
  [ "$status" -eq 0 ]
  ESP_SECURITY_OUT=$'Secure Boot: Enabled\nFlash Encryption: Disabled'
  run security_ok "$P/sec.txt"
  [ "$status" -eq 1 ]
  ESP_SECURITY_OUT=$'Secure Boot: Disabled\nFlash Encryption: Enabled'
  run security_ok "$P/sec.txt"
  [ "$status" -eq 1 ]
}

@test "security_ok: fails when esptool fails" {
  ESP_SECURITY_RC=2
  run security_ok "$P/sec.txt"
  [ "$status" -eq 1 ]
}

# --- rgate and the R1 chain ---

@test "rgate: passes and R1 writes when every condition holds" {
  run r1
  [ "$status" -eq 0 ]
  [[ "$output" == *GATE-OK* ]]
  grep -q 'write-flash' "$CALLS"
}

@test "rgate: a backup without a MAC record blocks the write" {
  rm "$B/mac.txt"
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a missing or truncated safety read blocks the write" {
  head -c 4096 "$IMG" >"$P/flash-current.bin"
  run r1
  [ "$status" -ne 0 ]
  refute_written
  rm "$P/flash-current.bin"
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a different device blocks the write" {
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: an esptool failure while reading the MAC blocks the write" {
  ESP_READ_MAC_RC=2
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: enabled flash encryption blocks the write" {
  ESP_SECURITY_OUT=$'Secure Boot: Disabled\nFlash Encryption: Enabled'
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a safety read that no longer matches the device blocks the write" {
  ESP_VERIFY_RC=2
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a backup that no longer verifies blocks the write" {
  CARDLAB_VERIFY_RC=1
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: unset variables block the write" {
  unset IMG
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

# --- R2 ---

@test "r2: writes when the gate passes and the device runs the backup's code" {
  run r2
  [ "$status" -eq 0 ]
  [ "$(wc -c <"$P/backup-spiffs.bin" | tr -d ' ')" = 1572864 ]
  grep -q 'write-flash 0x670000' "$CALLS"
}

@test "r2: recomputes compare instead of trusting an old report" {
  echo '{"code_identical": true, "same_size": true, "boot_slot_identical": true}' >"$P/compare.json"
  CARDLAB_COMPARE_JSON='{"code_identical": false, "same_size": true, "boot_slot_identical": true}'
  run r2
  [ "$status" -ne 0 ]
  refute_written
}

@test "r2: compare that cannot run blocks the write" {
  CARDLAB_COMPARE_RC=2
  CARDLAB_COMPARE_JSON=''
  run r2
  [ "$status" -ne 0 ]
  refute_written
}

@test "r2: a compare crash blocks the write even if it printed plausible JSON" {
  CARDLAB_COMPARE_RC=2
  run r2
  [ "$status" -ne 0 ]
  refute_written
}

@test "r2: a backup whose data partition is not spiffs at 0x670000 blocks the write" {
  CARDLAB_VERIFY_JSON='{"partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x200000", "size": "0x180000"}]}}'
  run r2
  [ "$status" -ne 0 ]
  [[ "$output" == *GATE-OK* ]]
  refute_written
}

@test "r2: a backup image changed after rgate's checks (during r2check) blocks the write" {
  # r2extract cuts the partition from IMG after rgate's own recheck, so it checks IMG again.
  CARDLAB_COMPARE_HOOK='printf x | dd of="$IMG" bs=1 seek=7012352 conv=notrunc 2>/dev/null'
  run r2
  [ "$status" -ne 0 ]
  [[ "$output" == *"r2extract: $IMG is no longer the bound file with the bound SHA-256"* ]] || return 1
  refute_written
}

@test "r2: no extracted partition is left behind when r2extract fails, not even an earlier run's" {
  run r2
  [ "$status" -eq 0 ]
  [ -s "$P/backup-spiffs.bin" ]
  CARDLAB_COMPARE_HOOK='printf x | dd of="$IMG" bs=1 seek=7012352 conv=notrunc 2>/dev/null'
  : >"$CALLS"
  run r2
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/backup-spiffs.bin" ]
  [ ! -e "$P/backup-spiffs.bin.tmp" ]
}

@test "r2extract: a failure before its recheck also removes an earlier run's cut" {
  run r2
  [ "$status" -eq 0 ]
  rm "$P/session-now.json"
  run r2extract
  [ "$status" -ne 0 ]
  [[ "$output" == *"no valid recorded session"* ]] || return 1
  [ ! -e "$P/backup-spiffs.bin" ]
}

@test "r2extract publishes the cut only after its recheck passed" {
  run rgate
  [ "$status" -eq 0 ]
  shasum() { # every hash in r2extract runs before the cut may be published
    [ ! -e "$P/backup-spiffs.bin" ] || echo PUBLISHED-EARLY >>"$CALLS"
    command shasum "$@"
  }
  : >"$CALLS"
  run r2extract
  unset -f shasum
  [ "$status" -eq 0 ]
  [ "$(grep -c PUBLISHED-EARLY "$CALLS")" = 0 ]
  [ -s "$P/backup-spiffs.bin" ]
}

# --- R62.6: R2 uses exactly the safety read rgate verified ---

replace_safety_read() { # a different, complete 8 MiB read in the same place
  chmod 600 "$P/flash-current.bin" 2>/dev/null
  printf '\x07' | dd of="$P/flash-current.bin" bs=1 seek=8192 conv=notrunc 2>/dev/null
}

@test "r2: a safety read replaced after rgate blocks the SPIFFS-only write" {
  run rgate
  [ "$status" -eq 0 ]
  replace_safety_read
  : >"$CALLS"
  run r2tail
  [ "$status" -ne 0 ]
  [[ "$output" == *"is not the safety read rgate verified"* ]] || return 1
  refute_written
  [ ! -e "$P/backup-spiffs.bin" ]
  [ "$(grep -c 'image compare' "$CALLS")" = 0 ] # refused before comparing the wrong read
}

@test "rgate: evidence that cannot be set aside also drops an earlier safety-read digest" {
  run rgate
  [ "$status" -eq 0 ]
  [ -s "$P/safety-read.sha256" ]
  touch "$P/gate-history"
  run rgate
  [ "$status" -ne 0 ]
  [ ! -e "$P/safety-read.sha256" ]
}

@test "r2: a safety read replaced during r2check's compare blocks the SPIFFS-only write" {
  CARDLAB_COMPARE_HOOK='printf "\x07" | dd of="$P/flash-current.bin" bs=1 seek=8192 conv=notrunc 2>/dev/null'
  run r2
  [ "$status" -ne 0 ]
  [[ "$output" == *"r2check: $P/flash-current.bin is not the safety read rgate verified"* ]] || return 1
  refute_written
}

@test "r2: a safety read replaced between r2check and r2extract blocks the SPIFFS-only write" {
  run rgate
  [ "$status" -eq 0 ]
  run r2check
  [ "$status" -eq 0 ]
  replace_safety_read
  : >"$CALLS"
  run r2extract
  [ "$status" -ne 0 ]
  [[ "$output" == *"r2extract: $P/flash-current.bin is not the safety read rgate verified"* ]] || return 1
  [ ! -e "$P/backup-spiffs.bin" ]
}

@test "rgate: a safety read changed during the device checks blocks the write, and no digest is recorded" {
  CARDLAB_VERIFY_HOOK='printf "\x07" | dd of="$P/flash-current.bin" bs=1 seek=8192 conv=notrunc 2>/dev/null'
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"rgate: $P/flash-current.bin changed during the checks"* ]] || return 1
  refute_written
  [ ! -e "$P/safety-read.sha256" ]
}

@test "rgate: a safety read that cannot be hashed blocks the write before the device, and no digest is recorded" {
  replace_safety_read # so its bytes differ from IMG's, which must still hash
  shasum() {           # only the safety read's hashes fail (matched by content: stdin has no path)
    cat >"$BATS_TEST_TMPDIR/hash-input"
    if cmp -s "$BATS_TEST_TMPDIR/hash-input" "$P/flash-current.bin"; then return 1; fi
    command shasum "$@" <"$BATS_TEST_TMPDIR/hash-input"
  }
  run r1
  unset -f shasum
  [ "$status" -ne 0 ]
  [[ "$output" == *"rgate: cannot hash $P/flash-current.bin"* ]] || return 1
  [ "$(grep -c '^esp ' "$CALLS")" = 0 ]
  [ ! -e "$P/safety-read.sha256" ]
}

@test "rgate records the digest of the safety read it verified; r2check needs it" {
  run rgate
  [ "$status" -eq 0 ]
  [ "$(cat "$P/safety-read.sha256")" = "$(shasum -a 256 <"$P/flash-current.bin" | cut -d' ' -f1)" ]
  rm "$P/safety-read.sha256"
  run r2check
  [ "$status" -ne 0 ]
  [[ "$output" == *"is not the safety read rgate verified"* ]] || return 1
}

@test "r2check: a backup report that did not pass blocks the SPIFFS-only restore" {
  run rgate
  [ "$status" -eq 0 ]
  jq '.passed = false' "$P/backup-verify.json" >"$P/v.tmp" && mv "$P/v.tmp" "$P/backup-verify.json"
  run r2check
  [ "$status" -ne 0 ]
  [[ "$output" == *"not for the bound image"* ]] || return 1
}

@test "r2: a short backup image blocks the write" {
  head -c 4096 "$IMG" >"$B/short.bin"
  IMG="$B/short.bin"
  run r2extract
  [ "$status" -ne 0 ]
}

# --- Evidence of earlier runs (#42): set aside, never overwritten ---

RGATE_FILES="mac-now.txt mac-now.txt.log security-now.txt verify-current.log backup-verify.json backup-verify.log session-now.json safety-read.sha256"

history_dirs() { ls "$P/gate-history" 2>/dev/null; }

@test "rgate: a second run keeps the first run's evidence byte for byte, and R1 still writes" {
  run rgate
  [ "$status" -eq 0 ]
  mkdir "$BATS_TEST_TMPDIR/first"
  for f in $RGATE_FILES; do cp "$P/$f" "$BATS_TEST_TMPDIR/first/$f"; done
  CARDLAB_VERIFY_JSON='{"version": 1, "passed": true, "run": 2, "partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}]}}'
  : >"$CALLS"
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
  [ "$(history_dirs | wc -l | tr -d ' ')" = 1 ]
  kept="$P/gate-history/$(history_dirs)"
  [[ "$kept" == *-before-rgate ]]
  [ "$(ls -ld "$kept" | cut -c1-10)" = "drwx------" ]
  for f in $RGATE_FILES; do
    cmp -s "$BATS_TEST_TMPDIR/first/$f" "$kept/$f"
    [ -e "$P/$f" ]
  done
  [ "$(ls "$kept" | wc -l | tr -d ' ')" = 8 ]
  grep -q '"run": 2' "$P/backup-verify.json"
}

@test "rgate and r2check: the runbook preamble's reports are kept, and R2 still writes" {
  echo '{"preamble": "verify"}' >"$P/backup-verify.json"
  echo '{"preamble": "compare"}' >"$P/compare.json"
  run r2
  [ "$status" -eq 0 ]
  grep -q 'write-flash 0x670000' "$CALLS"
  [ "$(history_dirs | sed 's/^.*-before-//' | sort | tr '\n' ' ')" = "r2check rgate " ]
  grep -q preamble "$P/gate-history/"*-before-rgate/backup-verify.json
  grep -q preamble "$P/gate-history/"*-before-r2check/compare.json
  [ "$(grep -c preamble "$P/backup-verify.json" "$P/compare.json" | grep -c ':0$')" = 2 ]
}

@test "r2: the extracted partition and its dd log are never set aside, however often R2 runs" {
  run r2
  [ "$status" -eq 0 ]
  run r2
  [ "$status" -eq 0 ]
  [ "$(ls -ld "$P/gate-history" | cut -c1-10)" = "drwx------" ]
  [ "$(history_dirs | sed 's/^.*-before-//' | sort | tr '\n' ' ')" = "r2check rgate " ]
  [ "$(find "$P/gate-history" -name backup-spiffs.bin -o -name dd.log | wc -l | tr -d ' ')" = 0 ]
  [ -s "$P/backup-spiffs.bin" ]
}

@test "rgate: evidence that cannot be set aside blocks the write and stays in place" {
  run rgate
  [ "$status" -eq 0 ]
  cp "$P/backup-verify.json" "$BATS_TEST_TMPDIR/verify-before"
  touch "$P/gate-history"
  mv() { echo "mv $*" >>"$CALLS"; return 1; } # nothing may be moved without a history folder
  : >"$CALLS"
  run r1
  unset -f mv
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was written"* ]]
  [ ! -s "$CALLS" ]
  cmp -s "$BATS_TEST_TMPDIR/verify-before" "$P/backup-verify.json"
}

@test "rgate: a failed move blocks the write before the device is touched" {
  run rgate
  [ "$status" -eq 0 ]
  mv() { return 1; }
  : >"$CALLS"
  run r1
  unset -f mv
  [ "$status" -ne 0 ]
  [ ! -s "$CALLS" ]
}

@test "r2check: compare evidence that cannot be set aside blocks the write" {
  echo '{"preamble": "compare"}' >"$P/compare.json"
  run rgate
  [ "$status" -eq 0 ]
  touch "$P/gate-history"
  mv() { echo "mv $*" >>"$CALLS"; return 1; } # nothing may be moved without a history folder
  : >"$CALLS"
  run r2check
  unset -f mv
  [ "$status" -ne 0 ]
  [ ! -s "$CALLS" ]
  grep -q preamble "$P/compare.json"
}

# --- zsh, the owner's interactive shell ---

@test "zsh: the helpers work and still block a mismatched device" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  cat >"$BATS_TEST_TMPDIR/run.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; IMG="$IMG"; PORT=/dev/null; BK="$BK"; RPHASE="$RPHASE"
esp() {
  case "\$1" in
    read-mac) print "MAC:                \$ZSH_MAC"; print "MAC:                \$ZSH_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print WROTE ;;
  esac
}
cardlab() { print '$ZSH_VERIFY'; return 0; }
rgate && esp write-flash 0x0 "\$IMG"
EOF
  run env ZSH_MAC="$FAKE_MAC" zsh -f "$BATS_TEST_TMPDIR/run.zsh"
  [ "$status" -eq 0 ]
  [[ "$output" == *WROTE* ]]
  run env ZSH_MAC="$OTHER_MAC" zsh -f "$BATS_TEST_TMPDIR/run.zsh"
  [ "$status" -ne 0 ]
  [[ "$output" != *WROTE* ]]
}

@test "zsh: a second gate run keeps the first run's evidence and still writes" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  cat >"$BATS_TEST_TMPDIR/twice.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; IMG="$IMG"; PORT=/dev/null; BK="$BK"; RPHASE="$RPHASE"
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print WROTE ;;
  esac
}
cardlab() { print "{\"run\": \$RUN, \"partition_table\": {\"partitions\": [{\"label\": \"spiffs\", \"type\": \"data\", \"subtype\": \"spiffs\"}]}}"; return 0; }
RUN=1
rgate || exit 1
RUN=2
rgate && esp write-flash 0x0 "\$IMG"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/twice.zsh"
  [ "$status" -eq 0 ]
  [[ "$output" == *WROTE* ]]
  [ "$(history_dirs | wc -l | tr -d ' ')" = 1 ]
  grep -q '"run": 1' "$P/gate-history/$(history_dirs)/backup-verify.json"
  grep -q '"run": 2' "$P/backup-verify.json"
}

@test "zsh: evidence that cannot be set aside blocks the write" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  cat >"$BATS_TEST_TMPDIR/blocked.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; IMG="$IMG"; PORT=/dev/null; BK="$BK"; RPHASE="$RPHASE"
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print WROTE ;;
  esac
}
cardlab() { print '$ZSH_VERIFY'; return 0; }
rgate || exit 1
touch "\$P/gate-history"
rgate && esp write-flash 0x0 "\$IMG"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/blocked.zsh"
  [ "$status" -ne 0 ]
  [[ "$output" != *WROTE* ]]
  [[ "$output" == *"nothing was written"* ]]
  [ -s "$P/backup-verify.json" ]
}
