#!/usr/bin/env bats
# The recovery session (#47): rgate accepts only the rollback image that
# $BK/recovery-session.json binds for this device and phase, verified with the layout
# context the session records; rbind writes that file. esptool and cardlab are stubs;
# jq, realpath and shasum are real. All values are fake.
#
# The cardlab stub models the real verifier's layout behaviour: a standalone image verifies
# only without a context; a Launcher (mixed) image verifies with exactly its context, and
# without one only when its guest holds a clean LittleFS (CLEAN_GUEST, the worst case: the
# real verifier accepts that before #52 and refuses it after). Reports carry the image's
# partition table. tools/cardlab/tests/test_rollback_context.py pins this against the real
# cardlab.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
LAUNCHER_ARGS="--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs"
LAUNCHER_FLAGS="--resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs"
STANDALONE_TABLE='{"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x670000", "size": "0x180000"}]}'
LAUNCHER_TABLE='{"partitions": [{"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": "0x2e0000", "size": "0x70000"}, {"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x730000", "size": "0x70000"}]}'

backup_dir() { # DIR BYTE: a backup of this device whose image differs from others by BYTE
  mkdir -m 700 "$1"
  printf '%s\n' "$FAKE_MAC" >"$1/mac.txt"
  dd if=/dev/zero of="$1/flash.bin" bs=1048576 count=8 2>/dev/null
  printf '%b' "$2" | dd of="$1/flash.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  (cd "$1" && shasum -a 256 flash.bin >SHA256SUMS)
}

# A session as rbind writes it, built independently of rbind: PHASE DIR IMAGE LAYOUT.
write_session() {
  local context=""
  if [ "$4" = launcher ]; then
    context=', "resident": "mcdata", "resident_size": "0x70000", "guest": "spiffs", "guest_size": "0x70000", "guest_filesystem": "littlefs"'
  fi
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261203T000000Z",
 "phase": "$1", "device_mac": "$FAKE_MAC", "backup_dir": "$(realpath "$2")",
 "image": "$(realpath "$3")", "image_sha256": "$(shasum -a 256 <"$3" | cut -d' ' -f1)",
 "layout": "$4"$context}
JSON
}

edit_session() { # JQ_FILTER: rewrite the bound session (e.g. to make it invalid)
  jq "$1" "$BK/recovery-session.json" >"$BK/edited.json" && mv "$BK/edited.json" "$BK/recovery-session.json"
}

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  BK="$BATS_TEST_TMPDIR/bk"
  mkdir -m 700 "$BK"
  P0="$BK/p0"
  P1="$BK/p1"
  backup_dir "$P0" '\x00'
  backup_dir "$P1" '\x01'
  B="$P1"
  IMG="$P1/flash.bin"
  RPHASE=migration
  P="$BK/restore"
  mkdir -m 700 "$P"
  cp "$P0/flash.bin" "$P/flash-current.bin"
  PORT=/dev/null
  IMAGE_LAYOUT=standalone
  ESP_READ_MAC_OUT=$(printf 'MAC:                %s\nMAC:                %s\n' "$FAKE_MAC" "$FAKE_MAC")
  write_session migration "$P1" "$P1/flash.bin" standalone
  export B P IMG PORT BK RPHASE

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac)
        [ -z "${ESP_READ_MAC_HOOK-}" ] || eval "$ESP_READ_MAC_HOOK"
        printf '%s\n' "$ESP_READ_MAC_OUT"
        ;;
      get-security-info) printf '%s\n' "$SECURITY_DISABLED" ;;
      verify-flash)
        [ -z "${ESP_VERIFY_HOOK-}" ] || eval "$ESP_VERIFY_HOOK"
        return "${ESP_VERIFY_RC:-0}"
        ;;
      write-flash) echo WROTE ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    local context table=""
    case "$1 $2" in
      "image verify")
        [ -z "${CARDLAB_VERIFY_HOOK-}" ] || eval "$CARDLAB_VERIFY_HOOK"
        [ "$4" = --sha256sums ] && [ "$5" = "$B/SHA256SUMS" ] || return 2
        context="${*:6}"
        if [ "${CARDLAB_VERIFY_RC:-0}" != 0 ]; then
          # Like the real cardlab, a failed verify still reports the image's table.
          echo "{\"version\": 1, \"passed\": false, \"partition_table\": $STANDALONE_TABLE}"
          return "$CARDLAB_VERIFY_RC"
        fi
        case "$IMAGE_LAYOUT:$context" in
          "standalone:") table="$STANDALONE_TABLE" ;;
          "launcher:$LAUNCHER_ARGS") table="$LAUNCHER_TABLE" ;;
          "launcher:") [ -z "${CLEAN_GUEST-}" ] || table="$LAUNCHER_TABLE" ;;
        esac
        if [ -n "$table" ]; then
          echo "{\"version\": 1, \"passed\": true, \"image\": {\"sha256\": \"${VERIFY_IMAGE_SHA-$(shasum -a 256 <"$3" | cut -d' ' -f1)}\"}, \"partition_table\": ${VERIFY_TABLE-$table}}"
          return 0
        fi
        echo '{"version": 1, "passed": false}'
        return 1
        ;;
      "image compare")
        echo '{"code_identical": true, "same_size": true, "boot_slot_identical": true}'
        return 1
        ;;
    esac
  }
}

r1() { rgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 "$IMG"; }
r2() { rgate && r2check && r2extract && esp write-flash 0x670000 "$P/backup-spiffs.bin"; }
refute_written() { ! grep -q 'write-flash' "$CALLS"; }
refute_device() { ! grep -q '^esp ' "$CALLS"; }
# Output assertions that fail the test under bash 3.2 too (see pgate.bats).
has() { [[ "$output" == *"$1"* ]] || { echo "not in the output: $1" >&2; return 1; }; }
lacks() { [[ "$output" != *"$1"* ]] || { echo "unexpected in the output: $1" >&2; return 1; }; }

# --- rgate: the bound source ---

@test "rgate: the bound image for this phase and device passes, and R1 writes it" {
  run r1
  [ "$status" -eq 0 ]
  [[ "$output" == *"bound for phase migration (standalone layout)"* ]]
  [[ "$output" == *GATE-OK* ]]
  grep -q "write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 $IMG" "$CALLS"
  cmp -s "$BK/recovery-session.json" "$P/session-now.json"
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS" "$CALLS"
}

@test "rgate: P0 selected while P1 is bound blocks the write before the device is touched" {
  B="$P0"
  IMG="$P0/flash.bin"
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"not the session's rollback source"* ]]
  refute_written
  refute_device
}

@test "rgate: a backup dir other than the bound one blocks the write, even with the bound image" {
  B="$P0"
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"not the session's rollback source"* ]]
  refute_written
  refute_device
}

@test "rgate: a session whose image lies outside its backup dir blocks the write, even when B and IMG match it" {
  write_session migration "$P1" "$P0/flash.bin" standalone
  IMG="$P0/flash.bin"
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"is invalid"* ]]
  refute_written
  refute_device
}

@test "rgate: a session whose image lies in a subfolder of its backup dir blocks the write" {
  mkdir "$P1/sub"
  cp "$P1/flash.bin" "$P1/sub/flash.bin"
  IMG="$P1/sub/flash.bin"
  write_session migration "$P1" "$IMG" standalone
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"is invalid"* ]]
  refute_written
  refute_device
}

@test "rgate: another image in the bound backup dir blocks the write" {
  cp "$P1/flash.bin" "$P1/copy.bin"
  IMG="$P1/copy.bin"
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"not the session's rollback image"* ]]
  refute_written
  refute_device
}

@test "rgate: the bound source spelt differently (trailing slash, dot segments) still passes" {
  B="$P1/"
  IMG="$BK/./p0/../p1/flash.bin"
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
}

@test "rgate: the bound source reached through a symlink still passes (same files)" {
  ln -s "$P1" "$BK/p1-link"
  B="$BK/p1-link"
  IMG="$BK/p1-link/flash.bin"
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
}

@test "rgate: on a case-insensitive volume, the bound source spelt in another case passes" {
  if ! [ "$P1" -ef "$BK/P1" ]; then
    skip "the test folder is on a case-sensitive volume"
  fi
  B="$BK/P1"
  IMG="$BK/P1/FLASH.BIN"
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
}

@test "rgate: a session that cannot be recorded in P blocks the write before the device" {
  chmod 500 "$P"
  run r1
  chmod 700 "$P"
  [ "$status" -ne 0 ]
  [[ "$output" == *"cannot record the recovery session"* ]]
  refute_written
  refute_device
}

@test "rgate: a session for another phase is stale and blocks the write" {
  RPHASE=daily
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"for phase 'migration', not 'daily'"* ]]
  refute_written
  refute_device
}

@test "rgate: unset RPHASE or BK blocks the write" {
  unset RPHASE
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *RPHASE* ]]
  refute_written
  RPHASE=migration
  unset BK
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *BK* ]]
  refute_written
}

@test "rgate: a missing session blocks the write before the device is touched" {
  rm "$BK/recovery-session.json"
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"no recovery session"* ]]
  refute_written
  refute_device
}

@test "rgate: a session that is a symlink blocks the write, even to a valid session" {
  mv "$BK/recovery-session.json" "$BK/elsewhere.json"
  ln -s "$BK/elsewhere.json" "$BK/recovery-session.json"
  run r1
  [ "$status" -ne 0 ]
  refute_written
  refute_device
}

@test "rgate: an unreadable, empty, repeated or wrapped session blocks the write" {
  cp "$BK/recovery-session.json" "$BK/good.json"
  for variant in empty garbage twice array truncated; do
    case "$variant" in
      empty) : >"$BK/recovery-session.json" ;;
      garbage) echo 'not json' >"$BK/recovery-session.json" ;;
      twice) cat "$BK/good.json" "$BK/good.json" >"$BK/recovery-session.json" ;;
      array) jq -s . "$BK/good.json" >"$BK/recovery-session.json" ;;
      truncated) head -c 100 "$BK/good.json" >"$BK/recovery-session.json" ;;
    esac
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "accepted: $variant" >&2; return 1; }
    [[ "$output" == *"is invalid"* ]]
    refute_written
    refute_device
  done
}

@test "rgate: each malformed or extra session field blocks the write" {
  cp "$BK/recovery-session.json" "$BK/good.json"
  # Several of these would also slip past a plain string comparison, e.g. a trailing
  # newline, which command substitution strips: only the validator catches those.
  for filter in \
    '.version = 2' '.version = "1"' '.kind = "other"' '.created_utc = "yesterday"' \
    '.phase = "Migration"' '.phase += "\n"' '.device_mac += "\n"' '.device_mac = "02:00:00:00:00:0A"' \
    '.backup_dir += "\n"' '.image += "\n"' '.image_sha256 += "\n"' '.image_sha256 |= .[1:]' \
    '.backup_dir |= ltrimstr("/")' '.backup_dir += "/."' '.image = .backup_dir + "/../flash.bin"' \
    '.image = .backup_dir + "/sub/flash.bin"' '.image = "/flash.bin"' '.layout = "mixed"' \
    '.extra = 1' 'del(.created_utc)' 'del(.layout)' '. + {"resident": "mcdata"}'; do
    cp "$BK/good.json" "$BK/recovery-session.json"
    edit_session "$filter"
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "accepted: $filter" >&2; return 1; }
    refute_written
    refute_device
  done
}

@test "rgate: a session binding another device blocks the write before the device is touched" {
  edit_session ".device_mac = \"$OTHER_MAC\""
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"binds another device"* ]]
  refute_written
  refute_device
}

@test "rgate: a connected device other than the bound one blocks the write" {
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: an image changed after binding blocks the write, even with updated SHA256SUMS" {
  chmod 600 "$P1/flash.bin"
  printf '\x02' | dd of="$P1/flash.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  (cd "$P1" && shasum -a 256 flash.bin >SHA256SUMS)
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"differs from the one bound"* ]]
  refute_written
  refute_device
}

# --- rgate: the bound image is checked again after the device checks (#47) ---

@test "rgate: the bound image changed during the device checks blocks the write" {
  # The write reopens IMG by path minutes after the session check. A change while the device
  # is checked must stop the chain: during verify-flash, with SHA256SUMS rewritten to match
  # (so the real backup verify would pass too), or during that final backup verify.
  cp "$P1/flash.bin" "$BK/bound.bin"
  cp "$P1/SHA256SUMS" "$BK/bound.sums"
  local change='chmod 600 "$IMG" && printf "\x02" | dd of="$IMG" bs=1 seek=4096 conv=notrunc 2>/dev/null && (cd "$B" && shasum -a 256 flash.bin >SHA256SUMS)'
  for hook in verify-flash backup-verify; do
    ESP_VERIFY_HOOK=""
    CARDLAB_VERIFY_HOOK=""
    if [ "$hook" = verify-flash ]; then ESP_VERIFY_HOOK="$change"; else CARDLAB_VERIFY_HOOK="$change"; fi
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "written after a change during $hook" >&2; return 1; }
    has "$IMG is no longer the bound file with the bound SHA-256"
    lacks GATE-OK
    refute_written
    cp "$BK/bound.bin" "$P1/flash.bin"
    cp "$BK/bound.sums" "$P1/SHA256SUMS"
  done
}

@test "rgate: a bound image removed during the device checks blocks the write" {
  ESP_VERIFY_HOOK='mv "$IMG" "$BK/moved.bin"'
  run r1
  [ "$status" -ne 0 ]
  has "is no longer the bound file"
  refute_written
}

@test "rgate: an image path that resolves to another, identical file after the device checks blocks the write" {
  # B and IMG reach P1 through a symlink, retargeted during the device checks to a
  # byte-identical copy: the digest still matches, but it is no longer the bound file.
  ln -s "$P1" "$BK/p1-link"
  cp -R "$P1" "$BK/p1-copy"
  B="$BK/p1-link"
  IMG="$BK/p1-link/flash.bin"
  run rgate
  [ "$status" -eq 0 ]
  ESP_VERIFY_HOOK='rm "$BK/p1-link" && ln -s "$BK/p1-copy" "$BK/p1-link"'
  : >"$CALLS"
  run r1
  [ "$status" -ne 0 ]
  has "is no longer the bound file"
  refute_written
}

@test "rgate: the recheck uses the session as recorded, not the live file" {
  # Rebinding the changed image while the device is checked does not let it through.
  ESP_VERIFY_HOOK='chmod 600 "$IMG" && printf "\x02" | dd of="$IMG" bs=1 seek=4096 conv=notrunc 2>/dev/null && write_session migration "$P1" "$P1/flash.bin" standalone'
  run r1
  [ "$status" -ne 0 ]
  has "is no longer the bound file with the bound SHA-256"
  refute_written
}

# --- the recorded session and the device identity stay consistent through a gate run (R62.1/2) ---

@test "rgate: a recorded session changed during the device checks blocks the write" {
  local edit
  for edit in '.created_utc = "20261204T000000Z"' '.layout = "standalone"'; do
    ESP_VERIFY_HOOK="jq -c '$edit' \"\$P/session-now.json\" >\"\$P/s.tmp\" && mv \"\$P/s.tmp\" \"\$P/session-now.json\""
    rm -rf "$P/gate-history"
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "written after the recorded session changed: $edit" >&2; return 1; }
    has "the recorded session $P/session-now.json changed during the checks"
    refute_written
  done
}

@test "rgate: another device, with the backup's MAC record changed to match it, blocks the write" {
  # The device MAC is compared with the session's, not only with mac.txt, which could change.
  ESP_READ_MAC_HOOK='printf "%s\n" "$OTHER_MAC" >"$B/mac.txt"'
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  run r1
  [ "$status" -ne 0 ]
  has "differs from the session's"
  refute_written
}

@test "rgate: a recorded session that changes while it is being loaded is refused before the device" {
  # The copy is rewritten between the reads of its fields (the third jq call in the run), so
  # the loaded values could mix two versions: the load must notice and refuse.
  jq() { # counted in a file: most calls run in command substitutions (subshells)
    echo x >>"$BATS_TEST_TMPDIR/jq-calls"
    if [ "$(grep -c . "$BATS_TEST_TMPDIR/jq-calls")" -eq 3 ] && [ -f "$P/session-now.json" ]; then
      command jq -c '.created_utc = "20261204T000000Z"' "$P/session-now.json" >"$P/s.tmp" &&
        command mv "$P/s.tmp" "$P/session-now.json"
    fi
    command jq "$@"
  }
  run r1
  unset -f jq
  [ "$status" -ne 0 ]
  has "is invalid"
  refute_written
  refute_device
}

@test "rgate: the backup is verified with the validated Launcher context, even if the record changes and is restored" {
  # The context comes from the values loaded once, not from the file minutes later.
  IMAGE_LAYOUT=launcher
  write_session migration "$P1" "$P1/flash.bin" launcher
  ESP_VERIFY_HOOK='cp "$P/session-now.json" "$BK/kept.json" && jq -c ".guest_filesystem = \"erased\"" "$BK/kept.json" >"$P/session-now.json"'
  CARDLAB_VERIFY_HOOK='[ ! -f "$BK/kept.json" ] || cp "$BK/kept.json" "$P/session-now.json"'
  run r1
  [ "$status" -eq 0 ]
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS $LAUNCHER_ARGS" "$CALLS"
}

@test "rgate: a standalone record turned into a Launcher one during the device checks is refused as changed" {
  ESP_VERIFY_HOOK='jq -c ". + {layout: \"launcher\", resident: \"mcdata\", resident_size: \"0x70000\", guest: \"spiffs\", guest_size: \"0x70000\", guest_filesystem: \"littlefs\"}" "$P/session-now.json" >"$P/s.tmp" && mv "$P/s.tmp" "$P/session-now.json"'
  run r1
  [ "$status" -ne 0 ]
  has "the recorded session $P/session-now.json changed during the checks"
  refute_written
}

@test "r2check and r2extract leave no captured session values behind either" {
  rgate >/dev/null && r2check >/dev/null && r2extract >/dev/null
  [ -z "${_rs_image-}" ] && [ -z "${_rs_sha256-}" ] && [ -z "${_rs_mac-}" ]
}

@test "rgate leaves no captured session values behind in the caller's shell" {
  rgate >/dev/null
  [ -z "${_rs_image-}" ] && [ -z "${_rs_sha256-}" ] && [ -z "${_rs_mac-}" ]
}

@test "r2check: a backup report for another image than the bound one blocks the SPIFFS-only restore" {
  VERIFY_IMAGE_SHA="$(printf '%064d' 7)"
  run r2
  [ "$status" -ne 0 ]
  has "not for the bound image"
  refute_written
}

@test "rgate: a corrupted backup that no longer verifies blocks the write" {
  CARDLAB_VERIFY_RC=1
  run r1
  [ "$status" -ne 0 ]
  [[ "$output" == *"no longer verifies"* ]]
  refute_written
}

@test "rgate: a safety read that no longer matches the device still blocks the write" {
  ESP_VERIFY_RC=2
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

# --- rgate: the layout context of the rollback image ---

@test "rgate: a mixed-layout image passes with its bound Launcher context, and R1 writes it" {
  IMAGE_LAYOUT=launcher
  write_session migration "$P1" "$P1/flash.bin" launcher
  run r1
  [ "$status" -eq 0 ]
  [[ "$output" == *"(launcher layout)"* ]]
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS $LAUNCHER_ARGS" "$CALLS"
  grep -q 'write-flash' "$CALLS"
}

@test "rgate: a mixed-layout image bound as standalone blocks the write" {
  IMAGE_LAYOUT=launcher
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a mixed image that passes a plain verify (clean guest) bound as standalone blocks the write" {
  IMAGE_LAYOUT=launcher
  CLEAN_GUEST=1
  run r1
  [ "$status" -ne 0 ]
  grep -q 'not a standalone layout' "$P/backup-verify.log"
  refute_written
}

@test "rgate: a standalone context requires exactly one SPIFFS partition, named spiffs" {
  for table in '{"partitions": []}' \
    '{"partitions": [{"label": "mcdata", "type": "data", "subtype": "spiffs"}]}' \
    '{"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}, {"label": "vfs", "type": "data", "subtype": "spiffs"}]}' \
    '{"partitions": [{"label": "spiffs", "type": "app", "subtype": "spiffs"}]}' \
    '{"partitions": [{"label": "spiffs", "type": "data", "subtype": "fat"}]}' '{}'; do
    VERIFY_TABLE="$table"
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "accepted: $table" >&2; return 1; }
    refute_written
  done
  VERIFY_TABLE='{"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}, {"label": "nvs", "type": "data", "subtype": "nvs"}]}'
  : >"$CALLS"
  run r1
  [ "$status" -eq 0 ]
}

@test "rgate: a standalone image bound with a Launcher context blocks the write" {
  write_session migration "$P1" "$P1/flash.bin" launcher
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: a Launcher context that differs from the image blocks the write" {
  IMAGE_LAYOUT=launcher
  write_session migration "$P1" "$P1/flash.bin" launcher
  edit_session '.guest_filesystem = "erased"'
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

@test "rgate: an incomplete or invalid Launcher context blocks the write before the device" {
  IMAGE_LAYOUT=launcher
  write_session migration "$P1" "$P1/flash.bin" launcher
  cp "$BK/recovery-session.json" "$BK/good.json"
  for filter in \
    'del(.guest_filesystem)' 'del(.resident)' 'del(.resident_size)' 'del(.guest)' \
    'del(.guest_size)' '.resident = "spiffs" | .guest = "vfs"' '.guest = "mcdata"' '.resident_size = "0x0"' \
    '.guest_size = "448K"' '.resident_size = "0X70000"' '.guest_filesystem = "fat"' \
    '.resident = "a-label-too-long"' '.guest = "two words"' '.resident = 1' \
    '.resident = "-mcdata"' '.guest = "--deleted"' \
    '.layout = "standalone"' '.extra = 1'; do
    cp "$BK/good.json" "$BK/recovery-session.json"
    edit_session "$filter"
    : >"$CALLS"
    run r1
    [ "$status" -ne 0 ] || { echo "accepted: $filter" >&2; return 1; }
    refute_written
    refute_device
  done
}

@test "r2check: a Launcher session blocks the SPIFFS-only restore" {
  IMAGE_LAYOUT=launcher
  # A report that would satisfy R2's partition check, so the session's layout is what blocks.
  VERIFY_TABLE="$STANDALONE_TABLE"
  write_session migration "$P1" "$P1/flash.bin" launcher
  run r2
  [ "$status" -ne 0 ]
  [[ "$output" == *GATE-OK* ]]
  [[ "$output" == *"standalone layout"* ]]
  refute_written
}

@test "r2check: a standalone session still allows the SPIFFS-only restore" {
  run r2
  [ "$status" -eq 0 ]
  grep -q 'write-flash 0x670000' "$CALLS"
}

@test "rgate and r2check enforce the session as recorded, even if the live file changes" {
  # The live session turns into a Launcher binding while the device is being checked.
  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac) printf '%s\n' "$ESP_READ_MAC_OUT" ;;
      get-security-info) printf '%s\n' "$SECURITY_DISABLED" ;;
      verify-flash) write_session migration "$P1" "$P1/flash.bin" launcher ;;
      write-flash) echo WROTE ;;
    esac
  }
  run r2
  [ "$status" -eq 0 ]
  [[ "$output" == *"(standalone layout)"* ]]
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS" "$CALLS"
  grep -q 'write-flash 0x670000' "$CALLS"
  jq -e '.layout == "launcher"' "$BK/recovery-session.json"
}

@test "rgate: a second run keeps the first run's session record" {
  run rgate
  [ "$status" -eq 0 ]
  cp "$P/session-now.json" "$BATS_TEST_TMPDIR/first-session.json"
  edit_session '.created_utc = "20261204T000000Z"'
  run rgate
  [ "$status" -eq 0 ]
  cmp -s "$BATS_TEST_TMPDIR/first-session.json" "$P/gate-history/"*-before-rgate/session-now.json
  grep -q 20261204T000000Z "$P/session-now.json"
}

# --- rbind ---

@test "rbind: binds a standalone image offline, privately, in a form rgate accepts" {
  rm "$BK/recovery-session.json"
  run rbind --phase migration --standalone
  [ "$status" -eq 0 ]
  [[ "$output" == *"RBIND-OK phase migration: standalone rollback image $(realpath "$IMG")"* ]]
  refute_device
  [ "$(ls -l "$BK/recovery-session.json" | cut -c1-10)" = "-rw-------" ]
  [ ! -e "$BK/recovery-session.json.new" ]
  [ ! -e "$BK/recovery-session.json.new.verify" ]
  _session_valid "$BK/recovery-session.json"
  [ "$(jq -r '[.phase, .device_mac, .backup_dir, .image, .image_sha256, .layout] | join(" ")' "$BK/recovery-session.json")" = \
    "migration $FAKE_MAC $(realpath "$P1") $(realpath "$IMG") $(shasum -a 256 <"$IMG" | cut -d' ' -f1) standalone" ]
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
}

@test "rbind: binds a mixed-layout image with its Launcher context, checked by cardlab" {
  rm "$BK/recovery-session.json"
  IMAGE_LAYOUT=launcher
  # shellcheck disable=SC2086 # the flags are deliberately split into words
  run rbind --phase disposable $LAUNCHER_FLAGS
  [ "$status" -eq 0 ]
  grep -qx "cardlab image verify $IMG --sha256sums $B/SHA256SUMS $LAUNCHER_ARGS" "$CALLS"
  [ "$(jq -r '[.layout, .resident, .resident_size, .guest, .guest_size, .guest_filesystem] | join(" ")' "$BK/recovery-session.json")" = \
    "launcher mcdata 0x70000 spiffs 0x70000 littlefs" ]
  RPHASE=disposable
  run r1
  [ "$status" -eq 0 ]
  grep -q 'write-flash' "$CALLS"
}

@test "rbind: incomplete, conflicting, unknown or repeated options bind nothing" {
  rm "$BK/recovery-session.json"
  for args in \
    "--standalone" "--phase migration" "--phase migration --standalone --standalone" \
    "--phase migration --standalone --resident mcdata" \
    "--phase migration --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000" \
    "--phase migration --standalone --force" "--phase migration --force yes --standalone" \
    "--phase migration --standalone --phase daily" \
    "--phase migration --standalone --replaces"; do
    # shellcheck disable=SC2086 # each case is a word list
    run rbind $args
    [ "$status" -ne 0 ] || { echo "accepted: $args" >&2; return 1; }
    [ ! -e "$BK/recovery-session.json" ]
    [ ! -e "$BK/recovery-session.json.new" ]
  done
  refute_device
}

@test "rbind: invalid values are refused by the validator, before cardlab runs" {
  rm "$BK/recovery-session.json"
  for args in \
    "--phase Migration --standalone" "--phase migration/x --standalone" \
    "--phase ../x --standalone" "--phase -x --standalone" \
    "--phase migration --resident spiffs --resident-size 0x70000 --guest vfs --guest-size 0x70000 --guest-filesystem littlefs" \
    "--phase migration --resident mcdata --resident-size 0x70000 --guest mcdata --guest-size 0x70000 --guest-filesystem littlefs" \
    "--phase migration --resident -mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs" \
    "--phase migration --resident mcdata --resident-size 0x0 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs" \
    "--phase migration --resident mcdata --resident-size 458752 --guest spiffs --guest-size 0x70000 --guest-filesystem littlefs" \
    "--phase migration --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-filesystem fat"; do
    : >"$CALLS"
    # shellcheck disable=SC2086 # each case is a word list
    run rbind $args
    [ "$status" -ne 0 ] || { echo "accepted: $args" >&2; return 1; }
    [[ "$output" == *"invalid binding"* ]]
    ! grep -q '^cardlab' "$CALLS"
    [ ! -e "$BK/recovery-session.json" ]
    [ ! -e "$BK/recovery-session.json.new" ]
  done
}

@test "rbind: a one-line MAC record in the wrong format is refused before cardlab runs" {
  rm "$BK/recovery-session.json"
  for mac in "02:00:00:00:00:0A" "x02:00:00:00:00:01" "02:00:00:00:00:01x" "02-00-00-00-00-01"; do
    printf '%s\n' "$mac" >"$P1/mac.txt"
    : >"$CALLS"
    run rbind --phase migration --standalone
    [ "$status" -ne 0 ] || { echo "accepted: $mac" >&2; return 1; }
    [[ "$output" == *"invalid binding"* ]]
    ! grep -q '^cardlab' "$CALLS"
    [ ! -e "$BK/recovery-session.json" ]
  done
}

@test "rbind: stores the canonical backup dir and image, however they are spelt" {
  rm "$BK/recovery-session.json"
  B="$BK/./p1/"
  IMG="$BK/p0/../p1/flash.bin"
  run rbind --phase migration --standalone
  [ "$status" -eq 0 ]
  [ "$(jq -r .backup_dir "$BK/recovery-session.json")" = "$(realpath "$P1")" ]
  [ "$(jq -r .image "$BK/recovery-session.json")" = "$(realpath "$P1/flash.bin")" ]
}

@test "rbind: an image that is not a complete image in B, or a bad MAC record, binds nothing" {
  rm "$BK/recovery-session.json"
  head -c 4096 "$P1/flash.bin" >"$P1/short.bin"
  cp "$P1/flash.bin" "$BK/outside.bin"
  for case in short outside missing nomac twomacs; do
    IMG="$P1/flash.bin"
    printf '%s\n' "$FAKE_MAC" >"$P1/mac.txt"
    case "$case" in
      short) IMG="$P1/short.bin" ;;
      outside) IMG="$BK/outside.bin" ;;
      missing) IMG="$P1/none.bin" ;;
      nomac) : >"$P1/mac.txt" ;;
      twomacs) printf '%s\n%s\n' "$FAKE_MAC" "$OTHER_MAC" >"$P1/mac.txt" ;;
    esac
    run rbind --phase migration --standalone
    [ "$status" -ne 0 ] || { echo "accepted: $case" >&2; return 1; }
    [ ! -e "$BK/recovery-session.json" ]
    if [ "$case" = outside ]; then
      [[ "$output" == *"directly in B"* ]]
    fi
  done
}

@test "rbind: rebinding the same image for another phase says so" {
  run rbind --phase daily --replaces migration --standalone
  [ "$status" -eq 0 ]
  [[ "$output" == *"replaced the binding for phase migration ($(realpath "$IMG"))"* ]]
  [[ "$output" == *"the same image as before, now bound for phase daily"* ]]
}

@test "rbind: a mixed image with a clean guest cannot be bound as standalone" {
  rm "$BK/recovery-session.json"
  IMAGE_LAYOUT=launcher
  CLEAN_GUEST=1
  run rbind --phase migration --standalone
  [ "$status" -ne 0 ]
  [[ "$output" == *"not a standalone layout"* ]]
  [ ! -e "$BK/recovery-session.json" ]
  [ ! -e "$BK/recovery-session.json.new.verify" ]
}

@test "rbind: an image that does not verify with the stated context binds nothing" {
  rm "$BK/recovery-session.json"
  IMAGE_LAYOUT=launcher
  run rbind --phase migration --standalone
  [ "$status" -ne 0 ]
  [[ "$output" == *"does not verify"* ]]
  [ ! -e "$BK/recovery-session.json" ]
  [ ! -e "$BK/recovery-session.json.new" ]
}

@test "rbind: a BK inside a git work tree binds nothing" {
  rm "$BK/recovery-session.json"
  mkdir "$BATS_TEST_TMPDIR/.git"
  run rbind --phase migration --standalone
  [ "$status" -ne 0 ]
  [[ "$output" == *"outside any git work tree"* ]]
  [ ! -e "$BK/recovery-session.json" ]
}

@test "rbind: an existing session is kept unless --replaces names its phase" {
  cp "$BK/recovery-session.json" "$BK/before.json"
  B="$P0"
  IMG="$P0/flash.bin"
  for args in "--phase historical --standalone" "--phase historical --replaces rehearsal --standalone"; do
    # shellcheck disable=SC2086 # each case is a word list
    run rbind $args
    [ "$status" -ne 0 ]
    [[ "$output" == *"already bound (phase 'migration'"* ]]
    cmp -s "$BK/before.json" "$BK/recovery-session.json"
    [ ! -e "$BK/recovery-session-history" ]
  done
}

@test "rbind: two replacements in the same second keep both earlier bindings" {
  date() { echo 20261203T000000Z; }
  cp "$BK/recovery-session.json" "$BK/first.json"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -eq 0 ]
  cp "$BK/recovery-session.json" "$BK/second.json"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -eq 0 ]
  unset -f date
  cmp -s "$BK/first.json" "$BK/recovery-session-history/20261203T000000Z-migration-0.json"
  cmp -s "$BK/second.json" "$BK/recovery-session-history/20261203T000000Z-migration-1.json"
}

@test "rbind: a dangling symlink at the session path counts as a bound session" {
  rm "$BK/recovery-session.json"
  ln -s "$BK/nowhere.json" "$BK/recovery-session.json"
  run rbind --phase migration --standalone
  [ "$status" -ne 0 ]
  [ -L "$BK/recovery-session.json" ]
  [ ! -e "$BK/nowhere.json" ]
}

@test "rbind: a leftover temporary file or symlink is replaced, never written through" {
  rm "$BK/recovery-session.json"
  echo outside >"$BATS_TEST_TMPDIR/outside.txt"
  ln -s "$BATS_TEST_TMPDIR/outside.txt" "$BK/recovery-session.json.new"
  run rbind --phase migration --standalone
  [ "$status" -eq 0 ]
  [ "$(cat "$BATS_TEST_TMPDIR/outside.txt")" = outside ]
  _session_valid "$BK/recovery-session.json"
}

@test "rbind: a failed final move reports failure and no RBIND-OK" {
  rm "$BK/recovery-session.json"
  mv() {
    case "$2" in
      */recovery-session.json) return 1 ;;
      *) command mv "$@" ;;
    esac
  }
  run rbind --phase migration --standalone
  unset -f mv
  [ "$status" -ne 0 ]
  [[ "$output" != *RBIND-OK* ]]
  [[ "$output" == *"no session is bound now"* ]]
}

@test "rbind: --replaces without a bound session binds nothing" {
  rm "$BK/recovery-session.json"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -ne 0 ]
  [ ! -e "$BK/recovery-session.json" ]
}

@test "rbind: an invalid or symlinked existing session is never replaced" {
  echo '{"phase": "migration"}' >"$BK/recovery-session.json"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -ne 0 ]
  [ "$(cat "$BK/recovery-session.json")" = '{"phase": "migration"}' ]
  write_session migration "$P1" "$P1/flash.bin" standalone
  mv "$BK/recovery-session.json" "$BK/real.json"
  ln -s "$BK/real.json" "$BK/recovery-session.json"
  run rbind --phase migration --replaces migration --standalone
  [ "$status" -ne 0 ]
  [ -L "$BK/recovery-session.json" ]
}

@test "rbind: a failed move of the old session leaves it bound and binds nothing new" {
  cp "$BK/recovery-session.json" "$BK/before.json"
  B="$P0"
  IMG="$P0/flash.bin"
  # Only the move into the history folder fails; putting a new session in place would work.
  mv() {
    case "$2" in
      *recovery-session-history*) return 1 ;;
      *) command mv "$@" ;;
    esac
  }
  run rbind --phase historical --replaces migration --standalone
  unset -f mv
  [ "$status" -ne 0 ]
  cmp -s "$BK/before.json" "$BK/recovery-session.json"
  [ ! -e "$BK/recovery-session.json.new" ]
}

@test "historical restore: P0 passes only after an explicit rbind --replaces, which archives P1's binding" {
  cp "$BK/recovery-session.json" "$BK/p1-binding.json"
  B="$P0"
  IMG="$P0/flash.bin"
  RPHASE=historical
  run r1
  [ "$status" -ne 0 ]
  refute_written
  run rbind --phase historical --replaces migration --standalone
  [ "$status" -eq 0 ]
  [[ "$output" == *"replaced the binding for phase migration ($(realpath "$P1/flash.bin"))"* ]]
  [[ "$output" != *"same image as before"* ]]
  [ "$(ls -ld "$BK/recovery-session-history" | cut -c1-10)" = "drwx------" ]
  [ "$(ls "$BK/recovery-session-history" | wc -l | tr -d ' ')" = 1 ]
  cmp -s "$BK/p1-binding.json" "$BK/recovery-session-history/"*-migration-0.json
  run r1
  [ "$status" -eq 0 ]
  grep -q "write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 $P0/flash.bin" "$CALLS"
  B="$P1"
  IMG="$P1/flash.bin"
  : >"$CALLS"
  run r1
  [ "$status" -ne 0 ]
  refute_written
}

# --- zsh, the owner's interactive shell ---

@test "zsh: rbind and rgate work, and P0 is refused while P1 is bound" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  rm "$BK/recovery-session.json"
  cat >"$BATS_TEST_TMPDIR/session.zsh" <<EOF
source "$LIB"
BK="$BK"; P="$P"; PORT=/dev/null; RPHASE=migration
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print "WROTE \$IMG" ;;
  esac
}
cardlab() { print '{"partition_table": $STANDALONE_TABLE}'; return 0; }
B="$P1"; IMG="$P1/flash.bin"
rbind --phase migration --standalone || exit 1
B="$P0"; IMG="$P0/flash.bin"
rgate && esp write-flash 0x0 "\$IMG"
B="$P1"; IMG="$P1/flash.bin"
rgate && esp write-flash 0x0 "\$IMG"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/session.zsh"
  [ "$status" -eq 0 ]
  [[ "$output" == *RBIND-OK* ]]
  [[ "$output" == *"WROTE $P1/flash.bin"* ]]
  [[ "$output" != *"WROTE $P0/flash.bin"* ]]
  [[ "$output" == *"not the session's rollback source"* ]]
}
