#!/usr/bin/env bats
# Failure-path tests for the migration's partition-write gate. esptool and cardlab are
# stubs; jq is real, because the partition selection logic lives in its filter.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'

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
  SRC="$B/source.bin"
  SRCPART=spiffs
  PART=mcdata
  VOL="$P/volume.bin"
  PORT=/dev/null
  mkdir -p "$B" "$P"
  printf '%s\n' "$FAKE_MAC" >"$B/mac.txt"
  dd if=/dev/zero of="$P/flash-current.bin" bs=1048576 count=8 2>/dev/null
  dd if=/dev/zero of="$VOL" bs=4096 count=112 2>/dev/null
  : >"$SRC"
  ESP_READ_MAC_OUT=$(printf 'MAC:                %s\nMAC:                %s\n' "$FAKE_MAC" "$FAKE_MAC")
  TABLE_JSON="$(table_json)"
  export B P SRC SRCPART PART VOL PORT

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac) printf '%s\n' "$ESP_READ_MAC_OUT"; return "${ESP_READ_MAC_RC:-0}" ;;
      get-security-info) printf '%s\n' "${ESP_SECURITY_OUT-$SECURITY_DISABLED}" ;;
      verify-flash) return "${ESP_VERIFY_RC:-0}" ;;
      write-flash) echo "WROTE $2"; return 0 ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    case "$1 $2" in
      "table show") printf '%s\n' "$TABLE_JSON"; return "${CARDLAB_TABLE_RC:-0}" ;;
      "spiffs verify") echo '{"passed": true}'; return "${CARDLAB_VOLUME_RC:-0}" ;;
    esac
  }
}

write() { pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"; }
refute_written() { ! grep -q 'write-flash' "$CALLS"; }

@test "pgate: writes the volume at mcdata's offset when every condition holds" {
  run write
  [ "$status" -eq 0 ]
  [[ "$output" == *"PGATE-OK mcdata at 0x190000"* ]]
  grep -q 'esp write-flash 0x190000' "$CALLS"
}

@test "pgate: checks the volume against the source partition at the volume's size" {
  run write
  grep -q "cardlab spiffs verify $VOL --against $SRC --partition spiffs --expect-size 458752" "$CALLS"
}

@test "pgate: a missing target partition blocks the write" {
  PART=nope
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/part-offset.txt" ]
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
  unset SRCPART
  run write
  [ "$status" -ne 0 ]
  refute_written
}
