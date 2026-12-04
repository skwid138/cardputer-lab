#!/usr/bin/env bats
# Failure-path tests for the migration's partition-write gate. esptool and cardlab are
# stubs; jq, realpath and shasum are real, because the partition selection logic lives in
# jq's filter and the migration source is bound by the recovery session (#47).

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
STANDALONE_TABLE='{"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x670000", "size": "0x180000"}]}'
LAUNCHER_TABLE='{"partitions": [{"label": "mcdata", "type": "data", "subtype": "spiffs"}, {"label": "spiffs", "type": "data", "subtype": "spiffs"}]}'

table_json() {
  # A Launcher-style layout: mcdata (SPIFFS) lowest, then a guest's LittleFS-on-spiffs.
  local mcdata_offset="${1:-1638400}" mcdata_size="${2:-458752}"
  cat <<JSON
{"version": 1, "passed": true, "partitions": [
 {"label": "nvs", "type": "data", "subtype": "nvs", "offset": "0x9000", "offset_bytes": 36864, "size_bytes": 20480},
 {"label": "launcher", "type": "app", "subtype": "test", "offset": "0x10000", "offset_bytes": 65536, "size_bytes": 1376256},
 {"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": "$(printf '0x%x' "$mcdata_offset")", "offset_bytes": $mcdata_offset, "size_bytes": $mcdata_size},
 {"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x200000", "offset_bytes": 2097152, "size_bytes": 458752}
]}
JSON
}

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  B="$BATS_TEST_TMPDIR/backup"
  P="$BATS_TEST_TMPDIR/work"
  SRC="$P/flash-current.bin"
  SRCPART=mcdata
  PART=mcdata
  PARTSIZE=0x70000
  VOL="$P/volume.bin"
  PORT=/dev/null
  mkdir -p "$B" "$P"
  printf '%s\n' "$FAKE_MAC" >"$B/mac.txt"
  dd if=/dev/zero of="$P/flash-current.bin" bs=1048576 count=8 2>/dev/null
  dd if=/dev/zero of="$VOL" bs=4096 count=112 2>/dev/null
  ESP_READ_MAC_OUT=$(printf 'MAC:                %s\nMAC:                %s\n' "$FAKE_MAC" "$FAKE_MAC")
  TABLE_JSON="$(table_json)"
  export B P SRC SRCPART PART PARTSIZE VOL PORT

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac)
        [ -z "${ESP_READ_MAC_HOOK-}" ] || eval "$ESP_READ_MAC_HOOK"
        printf '%s\n' "$ESP_READ_MAC_OUT"
        return "${ESP_READ_MAC_RC:-0}"
        ;;
      get-security-info) printf '%s\n' "${ESP_SECURITY_OUT-$SECURITY_DISABLED}" ;;
      verify-flash)
        [ -z "${ESP_VERIFY_HOOK-}" ] || eval "$ESP_VERIFY_HOOK"
        return "${ESP_VERIFY_RC:-0}"
        ;;
      write-flash) echo "WROTE $2"; return 0 ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    case "$1 $2" in
      "table show") printf '%s\n' "$TABLE_JSON"; return "${CARDLAB_TABLE_RC:-0}" ;;
      "image verify")
        # The migration source's own verify (standalone context), as rgate runs it.
        printf '%s\n' "{\"version\": 1, \"passed\": true, \"partition_table\": ${SOURCE_TABLE-$STANDALONE_TABLE}}"
        return "${CARDLAB_VERIFY_RC:-0}"
        ;;
      "spiffs verify")
        [ -z "${VOLUME_HOOK-}" ] || eval "$VOLUME_HOOK"
        echo '{"passed": true}'
        return "${CARDLAB_VOLUME_RC:-0}"
        ;;
    esac
  }
}

# Migration mode: SRC is the backup B's flash.bin, which the recovery session in BK binds
# for this device and phase (written literally, independent of rbind).
migration_mode() {
  BK="$BATS_TEST_TMPDIR/bk"
  RPHASE=migration
  SRC="$B/flash.bin"
  SRCPART=spiffs
  [ -d "$BK" ] || mkdir -m 700 "$BK"
  cp "$P/flash-current.bin" "$SRC"
  printf '\x01' | dd of="$SRC" bs=1 seek=4096 conv=notrunc 2>/dev/null
  (cd "$B" && shasum -a 256 flash.bin >SHA256SUMS)
  bind_session migration "$B" "$SRC"
  export BK RPHASE
}

bind_session() { # PHASE DIR IMAGE
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261203T000000Z",
 "phase": "$1", "device_mac": "$FAKE_MAC", "backup_dir": "$(realpath "$2")",
 "image": "$(realpath "$3")", "image_sha256": "$(shasum -a 256 <"$3" | cut -d' ' -f1)",
 "layout": "standalone"}
JSON
}

write() { pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"; }
refute_written() { ! grep -q 'write-flash' "$CALLS"; }
refute_device() { ! grep -q '^esp ' "$CALLS"; }
# Output assertions that fail the test under bash 3.2 too, where a failing [[ ]] that is not
# a test's last command does not (bats with bash < 4.1).
has() { [[ "$output" == *"$1"* ]] || { echo "not in the output: $1" >&2; return 1; }; }

@test "pgate: writes the volume at mcdata's offset when every condition holds" {
  run write
  [ "$status" -eq 0 ]
  [[ "$output" == *"PGATE-OK mcdata at 0x190000"* ]]
  grep -q 'esp write-flash 0x190000' "$CALLS"
}

@test "pgate: checks the volume against the source partition at the intended size" {
  run write
  grep -q "cardlab spiffs verify $VOL --against $SRC --partition mcdata --expect-size 458752" "$CALLS"
}

spiffs_pair() {
  # Two SPIFFS partitions in a chosen table order: $1/$2 = first label/offset, $3/$4 = second.
  cat <<JSON
{"partitions": [
 {"label": "$1", "type": "data", "subtype": "spiffs", "offset": "$(printf '0x%x' "$2")", "offset_bytes": $2, "size_bytes": 458752},
 {"label": "$3", "type": "data", "subtype": "spiffs", "offset": "$(printf '0x%x' "$4")", "offset_bytes": $4, "size_bytes": 458752}]}
JSON
}

@test "pgate: mcdata at the lowest offset but not first in table order blocks the write" {
  # ESP-IDF's label-less SPIFFS mount takes the first entry in table order, so MeshCore
  # would mount 'spiffs' here even though mcdata has the lower offset.
  TABLE_JSON="$(spiffs_pair spiffs 3145728 mcdata 1638400)"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: mcdata first in table order but not at the lowest offset blocks the write" {
  # Launcher rewrites tables sorted by offset; the selection must survive that re-sort.
  TABLE_JSON="$(spiffs_pair mcdata 3145728 spiffs 1638400)"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: mcdata first in table order and at the lowest offset is accepted" {
  TABLE_JSON="$(spiffs_pair mcdata 1638400 spiffs 3145728)"
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
}

@test "pgate: a volume that is not exactly PARTSIZE blocks the write" {
  dd if=/dev/zero of="$VOL" bs=4096 count=111 2>/dev/null
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a source that is neither the current read nor the approved backup blocks the write" {
  SRC="$BATS_TEST_TMPDIR/some-other-device.bin"
  cp "$P/flash-current.bin" "$SRC"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: the approved backup is accepted only while it matches its checksum" {
  migration_mode
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  printf 'x' >>"$SRC"
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  has "does not match $B/SHA256SUMS"
  refute_written
  refute_device
}

# --- The migration source is bound by the recovery session (#47) ---

@test "pgate migration: the bound backup is written, and the session is recorded in P" {
  migration_mode
  run write
  [ "$status" -eq 0 ]
  has "PGATE-OK mcdata at 0x190000"
  grep -q "cardlab spiffs verify $VOL --against $B/flash.bin --partition spiffs --expect-size 458752" "$CALLS"
  cmp -s "$BK/recovery-session.json" "$P/session-now.json"
}

@test "pgate migration: unset or empty BK or RPHASE blocks the write before the device" {
  migration_mode
  local var how
  for var in BK RPHASE; do
    for how in unset empty; do
      (
        if [ "$how" = unset ]; then unset "$var"; else eval "$var="; fi
        : >"$CALLS"
        run write
        [ "$status" -ne 0 ] || exit 1
        has "set BK and RPHASE" || exit 1
        refute_device || exit 1
        [ ! -e "$P/part-offset.txt" ] || exit 1
      ) || { echo "accepted with $var $how" >&2; return 1; }
    done
  done
}

@test "pgate migration: a missing, symlinked or invalid session blocks the write before the device" {
  migration_mode
  cp "$BK/recovery-session.json" "$BK/good.json"
  for variant in missing symlink garbage extra-field; do
    rm -f "$BK/recovery-session.json"
    case "$variant" in
      missing) ;;
      symlink) ln -s "$BK/good.json" "$BK/recovery-session.json" ;;
      garbage) echo 'not json' >"$BK/recovery-session.json" ;;
      extra-field) jq -c '.extra = 1' "$BK/good.json" >"$BK/recovery-session.json" ;;
    esac
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "accepted: $variant" >&2; return 1; }
    refute_written
    refute_device
    [ ! -e "$P/part-offset.txt" ]
  done
}

@test "pgate migration: a session for another phase blocks the write before the device" {
  migration_mode
  RPHASE=rehearsal
  run write
  [ "$status" -ne 0 ]
  has "for phase 'migration', not 'rehearsal'"
  refute_device
}

@test "pgate migration: P0 while P1 is bound, or another image in P1, blocks the write before the device" {
  migration_mode
  P1="$B"
  B="$BATS_TEST_TMPDIR/p0"
  mkdir -m 700 "$B"
  cp "$P1/mac.txt" "$B/mac.txt"
  cp "$P/flash-current.bin" "$B/flash.bin"
  (cd "$B" && shasum -a 256 flash.bin >SHA256SUMS)
  SRC="$B/flash.bin"
  run write
  [ "$status" -ne 0 ]
  has "not the session's rollback source"
  refute_device
  # P1 with a session that binds another image in it: refused, naming SRC.
  B="$P1"
  SRC="$B/flash.bin"
  cp "$P/flash-current.bin" "$B/other.bin"
  bind_session migration "$B" "$B/other.bin"
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  has "pgate: SRC is not the session's rollback image"
  refute_device
}

@test "pgate migration: a session binding another device blocks the write before the device" {
  migration_mode
  jq -c ".device_mac = \"$OTHER_MAC\"" "$BK/recovery-session.json" >"$BK/edited.json"
  mv "$BK/edited.json" "$BK/recovery-session.json"
  run write
  [ "$status" -ne 0 ]
  has "binds another device"
  refute_device
}

@test "pgate migration: a source changed after binding blocks the write, even with updated SHA256SUMS" {
  migration_mode
  printf '\x02' | dd of="$SRC" bs=1 seek=4096 conv=notrunc 2>/dev/null
  (cd "$B" && shasum -a 256 flash.bin >SHA256SUMS)
  run write
  [ "$status" -ne 0 ]
  has "differs from the one bound"
  refute_device
}

@test "pgate migration: a source changed during the device checks blocks the write" {
  migration_mode
  cp "$SRC" "$BATS_TEST_TMPDIR/bound.bin"
  local change='printf "\003" | dd of="$SRC" bs=1 seek=8192 conv=notrunc 2>/dev/null'
  for hook in verify-flash volume-verify; do
    ESP_VERIFY_HOOK=""
    VOLUME_HOOK=""
    if [ "$hook" = verify-flash ]; then ESP_VERIFY_HOOK="$change"; else VOLUME_HOOK="$change"; fi
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "written after a change during $hook" >&2; return 1; }
    has "is no longer the bound file with the bound SHA-256"
    refute_written
    [ ! -e "$P/part-offset.txt" ]
    cp "$BATS_TEST_TMPDIR/bound.bin" "$SRC"
  done
}

@test "pgate migration: a source path resolving to another, identical file after the device checks blocks the write" {
  migration_mode
  # B reaches the bound backup through a symlink that is retargeted, during the device
  # checks, to a byte-identical copy elsewhere: the same bytes, but not the bound file.
  mv "$B" "$BATS_TEST_TMPDIR/p1-real"
  ln -s "$BATS_TEST_TMPDIR/p1-real" "$B"
  cp -R "$BATS_TEST_TMPDIR/p1-real" "$BATS_TEST_TMPDIR/p1-copy"
  bind_session migration "$BATS_TEST_TMPDIR/p1-real" "$BATS_TEST_TMPDIR/p1-real/flash.bin"
  run pgate
  [ "$status" -eq 0 ]
  ESP_VERIFY_HOOK='rm "$B" && ln -s "$BATS_TEST_TMPDIR/p1-copy" "$B"'
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  has "is no longer the bound file"
  refute_written
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate migration: the source comes from SRC, never from an IMG left in the shell" {
  migration_mode
  IMG="$BATS_TEST_TMPDIR/unrelated.bin"
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  pgate >/dev/null
  [ "$IMG" = "$BATS_TEST_TMPDIR/unrelated.bin" ]
}

@test "pgate rehearsal: the device's own read needs no recovery session, BK or RPHASE" {
  unset BK RPHASE
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  [ ! -e "$P/session-now.json" ]
  # A session bound to something else does not matter either: the source is the device.
  migration_mode
  SRC="$P/flash-current.bin"
  SRCPART=mcdata
  bind_session daily "$B" "$B/flash.bin"
  : >"$CALLS"
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  [ ! -e "$P/session-now.json" ]
}

@test "pgate: a safety read changed during the checks blocks the write, in either mode" {
  local change='printf x | dd of="$P/flash-current.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null'
  for mode in rehearsal migration; do
    [ "$mode" = rehearsal ] || migration_mode
    for hook in verify-flash volume-verify; do
      cp "$P/flash-current.bin" "$BATS_TEST_TMPDIR/read.bin"
      ESP_VERIFY_HOOK=""
      VOLUME_HOOK=""
      if [ "$hook" = verify-flash ]; then ESP_VERIFY_HOOK="$change"; else VOLUME_HOOK="$change"; fi
      : >"$CALLS"
      run write
      [ "$status" -ne 0 ] || { echo "$mode: written after a change during $hook" >&2; return 1; }
      has "flash-current.bin or VOL changed during the checks"
      refute_written
      [ ! -e "$P/part-offset.txt" ]
      cp "$BATS_TEST_TMPDIR/read.bin" "$P/flash-current.bin"
    done
  done
}

@test "pgate: a safety read or volume that cannot be hashed blocks the write before the device" {
  shasum() { return 1; }
  run write
  unset -f shasum
  [ "$status" -ne 0 ]
  has "cannot hash"
  refute_device
  [ ! -e "$P/part-offset.txt" ]
  # Only the safety read's hash fails (rehearsal mode hashes it first).
  shasum() {
    if [ ! -e "$BATS_TEST_TMPDIR/hashed" ]; then
      : >"$BATS_TEST_TMPDIR/hashed"
      return 1
    fi
    command shasum "$@"
  }
  : >"$CALLS"
  run write
  unset -f shasum
  [ "$status" -ne 0 ]
  has "cannot hash"
  refute_device
  rm "$VOL"
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  has "cannot hash"
  refute_device
}

@test "pgate: a volume changed during the checks blocks the write, in either mode" {
  # The write reopens VOL by path: the bytes written must be the ones spiffs verify checked.
  local change='printf "EVIL" | dd of="$VOL" bs=1 seek=0 conv=notrunc 2>/dev/null'
  for mode in rehearsal migration; do
    [ "$mode" = rehearsal ] || migration_mode
    for hook in verify-flash volume-verify; do
      cp "$VOL" "$BATS_TEST_TMPDIR/volume.bin"
      ESP_VERIFY_HOOK=""
      VOLUME_HOOK=""
      if [ "$hook" = verify-flash ]; then ESP_VERIFY_HOOK="$change"; else VOLUME_HOOK="$change"; fi
      : >"$CALLS"
      run write
      [ "$status" -ne 0 ] || { echo "$mode: written after VOL changed during $hook" >&2; return 1; }
      has "or VOL changed during the checks"
      refute_written
      [ ! -e "$P/part-offset.txt" ]
      cp "$BATS_TEST_TMPDIR/volume.bin" "$VOL"
    done
  done
}

@test "pgate: the offset is recorded only after every check, never while one is running" {
  VOLUME_HOOK='[ ! -e "$P/part-offset.txt" ] || echo OFFSET-RECORDED-DURING-VERIFY'
  run write
  [ "$status" -eq 0 ]
  [[ "$output" != *OFFSET-RECORDED-DURING-VERIFY* ]] || return 1
  grep -q 'esp write-flash 0x190000' "$CALLS"
}

@test "pgate: a partly written offset is removed when writing it fails" {
  printf() { # the offset's own write: part of it lands, then it fails (e.g. a full disk)
    if [ "${1-}" = '%s\n' ] && [ "${2-}" = 0x190000 ]; then
      builtin printf '0x1'
      return 1
    fi
    builtin printf "$@"
  }
  run write
  unset -f printf
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate rehearsal: another partition of the device's own read as the source blocks the write" {
  SRCPART=spiffs
  run write
  [ "$status" -ne 0 ]
  has "SRCPART must be PART"
  refute_device
}

@test "pgate: any other spelling of either source is refused before the device" {
  migration_mode
  ln -s "$B/flash.bin" "$BATS_TEST_TMPDIR/p1-image.bin"
  ln -s "$P/flash-current.bin" "$BATS_TEST_TMPDIR/current.bin"
  for spelling in "$B/./flash.bin" "$BATS_TEST_TMPDIR/p1-image.bin" "$B//flash.bin" \
    "$P/./flash-current.bin" "$BATS_TEST_TMPDIR/current.bin"; do
    SRC="$spelling"
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "accepted: $spelling" >&2; return 1; }
    has "SRC must be"
    refute_device
  done
}

# --- R62.1-R62.3: the recorded session, the device identity and the source context ---

@test "pgate migration: a recorded session changed during the device checks blocks the write" {
  migration_mode
  ESP_VERIFY_HOOK='jq -c ".created_utc = \"20261204T000000Z\"" "$P/session-now.json" >"$P/s.tmp" && mv "$P/s.tmp" "$P/session-now.json"'
  run write
  [ "$status" -ne 0 ]
  has "the recorded session $P/session-now.json changed during the checks"
  refute_written
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate migration: another device, with the backup's MAC record changed to match it, blocks the write" {
  migration_mode
  ESP_READ_MAC_HOOK='printf "%s\n" "$OTHER_MAC" >"$B/mac.txt"'
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  run write
  [ "$status" -ne 0 ]
  has "differs from the session's"
  refute_written
}

@test "pgate migration: a source bound with a Launcher layout blocks the write before the device" {
  migration_mode
  jq -c '. + {layout: "launcher", resident: "mcdata", resident_size: "0x70000", guest: "spiffs", guest_size: "0x70000", guest_filesystem: "littlefs"}' \
    "$BK/recovery-session.json" >"$BK/edited.json"
  mv "$BK/edited.json" "$BK/recovery-session.json"
  run write
  [ "$status" -ne 0 ]
  has "the migration source must be bound as a standalone image"
  refute_device
}

@test "pgate migration: a source partition other than the standalone spiffs blocks the write before the device" {
  migration_mode
  for part in mcdata vfs; do
    SRCPART="$part"
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "accepted SRCPART=$part" >&2; return 1; }
    has "SRCPART must be spiffs"
    refute_device
  done
}

@test "pgate migration: a source image that isn't standalone is refused before the device, whatever the session says" {
  migration_mode
  SOURCE_TABLE="$LAUNCHER_TABLE"
  run write
  [ "$status" -ne 0 ]
  has "the migration source does not verify as the session's standalone image"
  refute_device
  SOURCE_TABLE="$STANDALONE_TABLE"
  CARDLAB_VERIFY_RC=1
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  refute_device
}

@test "pgate migration leaves no captured session values behind in the caller's shell" {
  migration_mode
  pgate >/dev/null
  [ -z "${_rs_image-}" ] && [ -z "${_rs_sha256-}" ] && [ -z "${_rs_mac-}" ]
}

@test "pgate migration: a second run keeps the first run's session record" {
  migration_mode
  run pgate
  [ "$status" -eq 0 ]
  cp "$P/session-now.json" "$BATS_TEST_TMPDIR/first-session.json"
  jq -c '.created_utc = "20261204T000000Z"' "$BK/recovery-session.json" >"$BK/edited.json"
  mv "$BK/edited.json" "$BK/recovery-session.json"
  run pgate
  [ "$status" -eq 0 ]
  cmp -s "$BATS_TEST_TMPDIR/first-session.json" "$P/gate-history/"*-before-pgate/session-now.json
  grep -q 20261204T000000Z "$P/session-now.json"
  # The source's own verify report is kept too.
  [ -s "$(ls -d "$P/gate-history/"*-before-pgate)/backup-verify.json" ]
  [ -e "$(ls -d "$P/gate-history/"*-before-pgate)/backup-verify.log" ]
}

@test "pgate: a missing target partition blocks the write" {
  PART=nope
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate: rehearsal attempt 1's layout (rename never written, one shared spiffs) blocks the write" {
  # The table read from the device after rehearsal attempt 1 (2026-12-01, #5): the Stage 3
  # rename to mcdata never reached flash, so Bit Pirate's install reused MeshCore's spiffs.
  TABLE_JSON='{"version": 1, "passed": true, "partitions": [
   {"label": "nvs", "type": "data", "subtype": "nvs", "offset": "0x9000", "offset_bytes": 36864, "size_bytes": 20480},
   {"label": "otadata", "type": "data", "subtype": "ota", "offset": "0xe000", "offset_bytes": 57344, "size_bytes": 8192},
   {"label": "app0", "type": "app", "subtype": "test", "offset": "0x10000", "offset_bytes": 65536, "size_bytes": 1376256},
   {"label": "coredump", "type": "data", "subtype": "coredump", "offset": "0x160000", "offset_bytes": 1441792, "size_bytes": 65536},
   {"label": "meshco", "type": "app", "subtype": "ota_0", "offset": "0x170000", "offset_bytes": 1507328, "size_bytes": 1507328},
   {"label": "spiffs", "type": "data", "subtype": "spiffs", "offset": "0x2e0000", "offset_bytes": 3014656, "size_bytes": 458752},
   {"label": "bitpir", "type": "app", "subtype": "ota_1", "offset": "0x350000", "offset_bytes": 3473408, "size_bytes": 4063232}]}'
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
  [[ "$output" == *"'mcdata' must be the first and lowest-offset SPIFFS partition"* ]]
}

@test "pgate: a target that is not the lowest-offset SPIFFS partition blocks the write" {
  # NULL-label SPIFFS.begin() mounts the lowest-offset SPIFFS partition, so anything else
  # would leave MeshCore reading (and formatting) the wrong partition.
  TABLE_JSON="$(table_json 3145728)"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a duplicated target label blocks the write" {
  TABLE_JSON='{"partitions": [
   {"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": "0x190000", "offset_bytes": 1638400, "size_bytes": 458752},
   {"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": "0x200000", "offset_bytes": 2097152, "size_bytes": 458752}]}'
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a target label that an app also carries blocks the write" {
  # Launcher lets an OTA app share a label, and the table is valid, but a label that names
  # more than one partition selects none (cardlab's PartitionTable.labelled).
  TABLE_JSON='{"partitions": [
   {"label": "mcdata", "type": "data", "subtype": "spiffs", "offset": "0x190000", "offset_bytes": 1638400, "size_bytes": 458752},
   {"label": "mcdata", "type": "app", "subtype": "ota_1", "offset": "0x350000", "offset_bytes": 3473408, "size_bytes": 4063232}]}'
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
  [[ "$output" == *"the only partition with that label"* ]]
}

@test "pgate: a size mismatch between volume and partition blocks the write" {
  TABLE_JSON="$(table_json 1638400 1572864)"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a volume that fails verification blocks the write" {
  CARDLAB_VOLUME_RC=1
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate: an invalid device partition table blocks the write" {
  CARDLAB_TABLE_RC=1
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a different device blocks the write" {
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: enabled flash encryption blocks the write" {
  ESP_SECURITY_OUT=$'Secure Boot: Disabled\nFlash Encryption: Enabled'
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: no rollback read, or one that no longer matches the device, blocks the write" {
  ESP_VERIFY_RC=2
  run write
  [ "$status" -ne 0 ]
  refute_written
  rm "$P/flash-current.bin"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: a backup without a MAC record blocks the write" {
  rm "$B/mac.txt"
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "pgate: unset variables block the write" {
  for var in SRCPART PARTSIZE; do
    (
      unset "$var"
      run write
      [ "$status" -ne 0 ]
    )
  done
  refute_written
}

# --- Evidence of earlier runs (#42): set aside, never overwritten ---

PGATE_FILES="mac-now.txt mac-now.txt.log security-now.txt verify-current.log table-now.json table-now.log part-offset.txt volume-verify.json volume-verify.log"

history_dirs() { ls "$P/gate-history" 2>/dev/null; }

@test "pgate: a first run creates no history folder" {
  run write
  [ "$status" -eq 0 ]
  [ ! -e "$P/gate-history" ]
}

@test "pgate: a second run keeps the first run's evidence byte for byte, and the write still works" {
  run pgate
  [ "$status" -eq 0 ]
  mkdir "$BATS_TEST_TMPDIR/first"
  for f in $PGATE_FILES; do cp "$P/$f" "$BATS_TEST_TMPDIR/first/$f"; done
  # The second run sees a different (still valid) table, so its evidence differs.
  TABLE_JSON="$(table_json | sed 's/"passed": true/"passed": true, "run": 2/')"
  : >"$CALLS"
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  [ "$(history_dirs | wc -l | tr -d ' ')" = 1 ]
  kept="$P/gate-history/$(history_dirs)"
  [[ "$kept" == *-before-pgate ]]
  [ "$(ls -ld "$P/gate-history" | cut -c1-10)" = "drwx------" ]
  [ "$(ls -ld "$kept" | cut -c1-10)" = "drwx------" ]
  for f in $PGATE_FILES; do
    cmp -s "$BATS_TEST_TMPDIR/first/$f" "$kept/$f"
    [ -e "$P/$f" ]
  done
  [ "$(ls "$kept" | wc -l | tr -d ' ')" = 9 ]
  grep -q '"run": 2' "$P/table-now.json"
  [ "$(grep -c '"run": 2' "$kept/table-now.json")" = 0 ]
}

@test "pgate: an earlier run's part-offset.txt cannot outlive a later failing run" {
  run pgate
  [ "$status" -eq 0 ]
  ESP_READ_MAC_OUT="MAC:                $OTHER_MAC"
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
  [ "$(cat "$P/gate-history/$(history_dirs)/part-offset.txt")" = 0x190000 ]
}

@test "pgate: evidence that cannot be set aside blocks the write; only the old offset is dropped" {
  run pgate
  [ "$status" -eq 0 ]
  mkdir "$BATS_TEST_TMPDIR/first"
  for f in $PGATE_FILES; do cp "$P/$f" "$BATS_TEST_TMPDIR/first/$f"; done
  touch "$P/gate-history"
  mv() { echo "mv $*" >>"$CALLS"; return 1; } # nothing may be moved without a history folder
  : >"$CALLS"
  run write
  unset -f mv
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was written"* ]]
  [ ! -s "$CALLS" ]
  [ ! -e "$P/part-offset.txt" ]
  for f in $PGATE_FILES; do
    [ "$f" = part-offset.txt ] || cmp -s "$BATS_TEST_TMPDIR/first/$f" "$P/$f"
  done
}

@test "pgate: a failed move blocks the write before the device is touched" {
  run pgate
  [ "$status" -eq 0 ]
  mv() { return 1; }
  : >"$CALLS"
  run write
  unset -f mv
  [ "$status" -ne 0 ]
  [ ! -s "$CALLS" ]
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate: a move failing partway loses no evidence but the old offset, and writes nothing" {
  run pgate
  [ "$status" -eq 0 ]
  mkdir "$BATS_TEST_TMPDIR/first"
  for f in $PGATE_FILES; do cp "$P/$f" "$BATS_TEST_TMPDIR/first/$f"; done
  MOVES=0
  mv() { # the 5th move (table-now.json) fails; part-offset.txt (7th) is never reached
    MOVES=$((MOVES + 1))
    [ "$MOVES" -ne 5 ] || return 1
    command mv "$@"
  }
  : >"$CALLS"
  run write
  unset -f mv
  [ "$status" -ne 0 ]
  [ ! -s "$CALLS" ]
  [ ! -e "$P/part-offset.txt" ]
  kept="$P/gate-history/$(history_dirs)"
  [ "$(ls "$kept" | LC_ALL=C sort | tr '\n' ' ')" = "mac-now.txt mac-now.txt.log security-now.txt verify-current.log " ]
  for f in $PGATE_FILES; do
    [ "$f" != part-offset.txt ] || continue
    if [ -e "$kept/$f" ]; then
      cmp -s "$BATS_TEST_TMPDIR/first/$f" "$kept/$f"
      [ ! -e "$P/$f" ]
    else
      cmp -s "$BATS_TEST_TMPDIR/first/$f" "$P/$f"
    fi
  done
}

@test "pgate: dangling symlinks at evidence names are set aside, never written through" {
  ln -s "$BATS_TEST_TMPDIR/outside-offset" "$P/part-offset.txt"
  ln -s "$BATS_TEST_TMPDIR/outside-maclog" "$P/mac-now.txt.log"
  run write
  [ "$status" -eq 0 ]
  grep -q 'esp write-flash 0x190000' "$CALLS"
  kept="$P/gate-history/$(history_dirs)"
  [ -L "$kept/part-offset.txt" ]
  [ -L "$kept/mac-now.txt.log" ]
  [ ! -L "$P/part-offset.txt" ]
  [ ! -L "$P/mac-now.txt.log" ]
  [ ! -e "$BATS_TEST_TMPDIR/outside-offset" ]
  [ ! -e "$BATS_TEST_TMPDIR/outside-maclog" ]
}

@test "pgate: history folders are named in UTC" {
  date() { # fails unless asked for UTC
    [ "${1-}" = -u ] || return 1
    command date "$@"
  }
  run pgate
  run write
  unset -f date
  [ "$status" -eq 0 ]
  [[ "$(history_dirs)" =~ ^[0-9]{8}T[0-9]{6}Z-before-pgate$ ]]
}

@test "zsh: pgate keeps an earlier run's evidence, writes, and blocks when it can't set it aside" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  table_json >"$BATS_TEST_TMPDIR/table.json"
  cat >"$BATS_TEST_TMPDIR/pgate.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; VOL="$VOL"; SRC="$SRC"; SRCPART=mcdata; PART=mcdata; PARTSIZE=0x70000; PORT=/dev/null
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print "WROTE \$2" ;;
  esac
}
cardlab() {
  case "\$1 \$2" in
    "table show") cat "$BATS_TEST_TMPDIR/table.json" ;;
    "spiffs verify") print '{"passed": true}' ;;
  esac
}
pgate || exit 1
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL" || exit 1
[ "\$(ls "\$P/gate-history" | wc -l | tr -d ' ')" = 1 ] || exit 1
rm -rf "\$P/gate-history" && touch "\$P/gate-history"
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/pgate.zsh"
  [ "$status" -ne 0 ]
  [ "$(printf '%s\n' "$output" | grep -c '^WROTE 0x190000$')" = 1 ]
  [[ "$output" == *"nothing was written"* ]]
  [ ! -e "$P/part-offset.txt" ]
}

@test "zsh: pgate writes the bound migration source, and refuses another phase or a missing BK" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  migration_mode
  table_json >"$BATS_TEST_TMPDIR/table.json"
  cat >"$BATS_TEST_TMPDIR/pgate.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; VOL="$VOL"; SRC="$B/flash.bin"; SRCPART=spiffs; PART=mcdata; PARTSIZE=0x70000; PORT=/dev/null
BK="$BK"; RPHASE=migration
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) [ -z "\${CHANGE_SRC-}" ] || print x >>"\$SRC" ;;
    write-flash) print "WROTE \$2" ;;
  esac
}
cardlab() {
  case "\$1 \$2" in
    "table show") cat "$BATS_TEST_TMPDIR/table.json" ;;
    "image verify") print '{"passed": true, "partition_table": $STANDALONE_TABLE}' ;;
    "spiffs verify") print '{"passed": true}' ;;
  esac
}
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL"
cp "\$SRC" "$BATS_TEST_TMPDIR/bound.bin"
CHANGE_SRC=1
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL"
unset CHANGE_SRC
cp "$BATS_TEST_TMPDIR/bound.bin" "\$SRC"
RPHASE=daily
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL"
RPHASE=migration
unset BK
pgate && esp write-flash "\$(cat "\$P/part-offset.txt")" "\$VOL"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/pgate.zsh"
  [ "$(printf '%s\n' "$output" | grep -c '^WROTE 0x190000$')" = 1 ]
  [[ "$output" == *"for phase 'migration', not 'daily'"* ]]
  [[ "$output" == *"set BK and RPHASE"* ]]
  [[ "$output" == *"is no longer the bound file with the bound SHA-256"* ]]
  [ ! -e "$P/part-offset.txt" ]
}

@test "pgate: runs within the same second get distinct history folders" {
  date() { echo 20261202T000000Z; }
  run pgate
  run pgate
  run pgate
  unset -f date
  [ "$status" -eq 0 ]
  [ "$(history_dirs | tr '\n' ' ')" = "20261202T000000Z-before-pgate 20261202T000000Z-before-pgate-1 " ]
}
