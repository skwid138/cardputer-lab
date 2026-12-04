#!/usr/bin/env bats
# egate, the one-time erase gate for reclaimed flash, and echeck, its read-only post-erase
# check (#50, owner decision B6). esptool and cardlab are stubs; jq, realpath and shasum are
# real. The region rules themselves (reclaimed ranges, boundaries, post-erase bytes) are
# cardlab's and are tested in tools/cardlab/tests/test_reclaim.py, which also runs egate and
# echeck end to end with the real cardlab; these tests pin the gate around them. Fake values.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
GOOD_VERIFY='{"version": 1, "passed": true, "partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}]}}'

# A report as cardlab region plan/verify-erase prints it: [OFFSET [LENGTH [SOURCE_SHA]]].
plan_json() {
  local off="${1:-0x730000}" len="${2:-0xd0000}" src="${3:-$SRC_SHA}"
  printf '{"version": 1, "passed": true, "source": {"sha256": "%s"}, "preerase": {"sha256": "%s"}, "guest_app": {"label": "bitpir", "type": "app", "subtype": "ota_1", "offset": "0x350000", "size": "0x3e0000"}, "guest_artifact": {"bytes": 24, "sha256": "%s", "format": "merged image", "app_offset": "0x10000", "app_size": "0x3df920"}, "reclaimed": [{"offset": "0x730000", "length": "0x70000", "source": "spiffs", "destination": "guest spiffs"}, {"offset": "0x7a0000", "length": "0x60000", "source": "spiffs", "destination": "unallocated"}], "retained": [{"offset": "0x670000", "length": "0xc0000", "source": "spiffs", "destination": "bitpir"}], "kept_in_place": [], "erase": {"ranges": [{"offset": "%s", "length": "%s", "end": "0x800000", "last": "0x7fffff"}], "bytes": 851968}}\n' \
    "$src" "$PRE_SHA" "$GUESTFWSHA" "$off" "$len"
}

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  BK="$BATS_TEST_TMPDIR/bk"
  B="$BK/p1"
  IMG="$B/flash.bin"
  P="$BK/erase"
  mkdir -m 700 "$BK" "$B" "$P"
  printf '%s\n' "$FAKE_MAC" >"$B/mac.txt"
  dd if=/dev/zero of="$IMG" bs=1048576 count=8 2>/dev/null
  : >"$B/SHA256SUMS"
  cp "$IMG" "$P/flash-current.bin"
  printf '\x01' | dd of="$P/flash-current.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  PRE_SHA="$(shasum -a 256 <"$P/flash-current.bin" | cut -d' ' -f1)"
  SRC_SHA="$(shasum -a 256 <"$IMG" | cut -d' ' -f1)"
  RPHASE=migration
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261203T000000Z",
 "phase": "migration", "device_mac": "$FAKE_MAC", "backup_dir": "$(realpath "$B")",
 "image": "$(realpath "$IMG")", "image_sha256": "$SRC_SHA", "layout": "standalone"}
JSON
  RESIDENT=mcdata
  RESIDENTSIZE=0x70000
  GUEST=spiffs
  GUESTSIZE=0x70000
  ERASEOFF=0x730000
  ERASELEN=0xd0000
  GUESTAPP=bitpir
  GUESTFW="$BATS_TEST_TMPDIR/guest-firmware.bin"
  printf 'fake pinned guest firmware' >"$GUESTFW"
  GUESTFWSHA="$(shasum -a 256 <"$GUESTFW" | cut -d' ' -f1)"
  PORT=/dev/null
  ESP_READ_MAC_OUT="MAC:                $FAKE_MAC"
  export B P IMG BK RPHASE RESIDENT RESIDENTSIZE GUEST GUESTSIZE ERASEOFF ERASELEN GUESTAPP \
    GUESTFW GUESTFWSHA PORT

  esp() {
    echo "esp $*" >>"$CALLS"
    case "$1" in
      read-mac)
        [ -z "${ESP_READ_MAC_HOOK-}" ] || eval "$ESP_READ_MAC_HOOK"
        printf '%s\n' "$ESP_READ_MAC_OUT"
        ;;
      get-security-info) printf '%s\n' "${ESP_SECURITY_OUT-$SECURITY_DISABLED}" ;;
      verify-flash)
        [ -z "${ESP_VERIFY_HOOK-}" ] || eval "$ESP_VERIFY_HOOK"
        return "${ESP_VERIFY_RC:-0}"
        ;;
      erase-region) echo "ERASED $2 $3" ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    case "$1 $2" in
      "image verify") echo "$GOOD_VERIFY"; return "${CARDLAB_VERIFY_RC:-0}" ;;
      "region plan")
        # Like the real planner: an artifact whose digest is not the stated one fails.
        if [ "$(shasum -a 256 <"${16}" | cut -d' ' -f1)" != "${18}" ]; then
          echo '{"version": 1, "passed": false}'
          return 1
        fi
        printf '%s\n' "${PLAN_JSON-$(plan_json)}"
        return "${PLAN_RC:-0}"
        ;;
      "region verify-erase") printf '%s\n' "${CHECK_JSON-$(plan_json)}"; return "${CHECK_RC:-0}" ;;
    esac
  }
}

erase() { egate && esp erase-region "$(cat "$P/erase-offset.txt")" "$(cat "$P/erase-length.txt")"; }
refute_erased() { ! grep -q 'erase-region' "$CALLS"; }
refute_device() { ! grep -q '^esp ' "$CALLS"; }
refute_range() { [ ! -e "$P/erase-offset.txt" ] && [ ! -e "$P/erase-length.txt" ]; }
# Output assertions that fail the test under bash 3.2 too, where a failing [[ ]] that is not
# a test's last command does not (bats with bash < 4.1).
has() { [[ "$output" == *"$1"* ]] || { echo "not in the output: $1" >&2; return 1; }; }

# --- egate ---

@test "egate: erases exactly the planned range when every condition holds" {
  run erase
  [ "$status" -eq 0 ]
  has "egate: erasing 0x730000-0x7fffff (0xd0000 bytes): spiffs to guest spiffs, spiffs to unallocated"
  has "EGATE-OK erase 0x730000 length 0xd0000"
  grep -qx "esp erase-region 0x730000 0xd0000" "$CALLS"
  [ "$(cat "$P/erase-offset.txt")" = 0x730000 ]
  [ "$(cat "$P/erase-length.txt")" = 0xd0000 ]
}

@test "egate: plans on the bound image and the safety read with exactly the stated roles" {
  run egate
  [ "$status" -eq 0 ]
  grep -qx "cardlab region plan $IMG $P/flash-current.bin --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-app bitpir --guest-artifact $P/erase-artifact.bin --guest-artifact-sha256 $GUESTFWSHA" "$CALLS"
  # The plan runs before the device is touched.
  [ "$(grep -n '' "$CALLS" | grep -m1 'region plan' | cut -d: -f1)" -lt "$(grep -n '' "$CALLS" | grep -m1 '^[0-9]*:esp ' | cut -d: -f1)" ]
}

@test "egate: a plan that fails or cannot run blocks the erase before the device is touched" {
  for rc in 1 2; do
    PLAN_RC=$rc
    : >"$CALLS"
    run erase
    [ "$status" -ne 0 ]
    has "see $P/erase-plan.log"
    refute_erased
    refute_device
    refute_range
  done
}

@test "egate: a plan report that did not pass blocks the erase, whatever cardlab returned" {
  PLAN_JSON="$(plan_json | jq -c '.passed = false')"
  run erase
  [ "$status" -ne 0 ]
  refute_erased
  refute_device
  refute_range
}

@test "egate: a planned range other than exactly ERASEOFF and ERASELEN blocks the erase" {
  local json
  for json in "$(plan_json 0x740000)" "$(plan_json 0x730000 0xc0000)" \
    "$(plan_json | jq -c '.erase.ranges += [{"offset": "0x7f0000", "length": "0x10000"}]')" \
    "$(plan_json | jq -c '.erase.ranges = []')" "$(plan_json | jq -c 'del(.erase)')"; do
    PLAN_JSON="$json"
    : >"$CALLS"
    run erase
    [ "$status" -ne 0 ] || { echo "erased with: $json" >&2; return 1; }
    has "not exactly one range at ERASEOFF of ERASELEN bytes"
    refute_erased
    refute_device
    refute_range
  done
}

@test "egate: ERASEOFF or ERASELEN not written as cardlab writes them blocks the erase" {
  for case in 0x00730000 0X730000 7536640; do
    ERASEOFF="$case"
    : >"$CALLS"
    run erase
    [ "$status" -ne 0 ] || { echo "erased with ERASEOFF=$case" >&2; return 1; }
    refute_erased
  done
  ERASEOFF=0x730000
  ERASELEN=0xD0000
  : >"$CALLS"
  run erase
  [ "$status" -ne 0 ]
  refute_erased
}

@test "egate: a plan made on another source than the bound image blocks the erase" {
  PLAN_JSON="$(plan_json 0x730000 0xd0000 "$(printf '%064d' 0)")"
  run erase
  [ "$status" -ne 0 ]
  has "not exactly one range"
  refute_erased
  refute_device
}

@test "egate and echeck: every unset variable is refused by its own check, before anything runs" {
  for var in B P IMG BK RPHASE RESIDENT RESIDENTSIZE GUEST GUESTSIZE ERASEOFF ERASELEN GUESTAPP GUESTFW GUESTFWSHA; do
    : >"$CALLS"
    run bash -c "source '$LIB'; unset $var; esp() { echo \"esp \$*\" >>'$CALLS'; }; cardlab() { echo cardlab >>'$CALLS'; }; (egate && esp erase-region 0x730000 0xd0000) || exit 1"
    [ "$status" -eq 1 ] || { echo "egate accepted without $var" >&2; return 1; }
    has "$var: parameter null or not set"
    [ ! -s "$CALLS" ]
  done
  for var in P IMG RESIDENT RESIDENTSIZE GUEST GUESTSIZE GUESTAPP GUESTFW GUESTFWSHA; do
    : >"$CALLS"
    run bash -c "source '$LIB'; unset $var; cardlab() { echo cardlab >>'$CALLS'; }; (echeck '$P/flash-current.bin') || exit 1"
    [ "$status" -eq 1 ] || { echo "echeck accepted without $var" >&2; return 1; }
    has "$var: parameter null or not set"
    [ ! -s "$CALLS" ]
  done
}

@test "egate: every rollback condition of rgate still blocks the erase" {
  local case
  for case in no-mac-record short-read no-session other-source stale-phase other-device \
    security-on read-mismatch backup-fails image-changes session-record-changes mac-record-swapped; do
    rm -rf "$BATS_TEST_TMPDIR/saved" && cp -R "$BK" "$BATS_TEST_TMPDIR/saved"
    (
      case "$case" in
        no-mac-record) rm "$B/mac.txt" ;;
        short-read) head -c 4096 "$IMG" >"$P/flash-current.bin" ;;
        no-session) rm "$BK/recovery-session.json" ;;
        other-source) mkdir -m 700 "$BK/p0" && cp "$IMG" "$B/mac.txt" "$BK/p0/" && B="$BK/p0" && IMG="$B/flash.bin" ;;
        stale-phase) RPHASE=daily ;;
        other-device) ESP_READ_MAC_OUT="MAC:                $OTHER_MAC" ;;
        security-on) ESP_SECURITY_OUT=$'Secure Boot: Enabled\nFlash Encryption: Disabled' ;;
        read-mismatch) ESP_VERIFY_RC=1 ;;
        backup-fails) CARDLAB_VERIFY_RC=1 ;;
        image-changes) ESP_VERIFY_HOOK='printf x | dd of="$IMG" bs=1 seek=4096 conv=notrunc 2>/dev/null' ;;
        session-record-changes) ESP_VERIFY_HOOK='jq -c ".created_utc = \"20261204T000000Z\"" "$P/session-now.json" >"$P/s.tmp" && mv "$P/s.tmp" "$P/session-now.json"' ;;
        mac-record-swapped) ESP_READ_MAC_HOOK='printf "%s\n" "$OTHER_MAC" >"$B/mac.txt"' && ESP_READ_MAC_OUT="MAC:                $OTHER_MAC" ;;
      esac
      # errexit does not apply inside a subshell tested with ||: every check exits itself.
      : >"$CALLS"
      run erase
      [ "$status" -ne 0 ] || { echo "erased despite $case" >&2; exit 1; }
      refute_erased || exit 1
      refute_range || exit 1
      case "$case" in
        no-mac-record | short-read | no-session | other-source | stale-phase)
          refute_device || exit 1
          ! grep -q 'region plan' "$CALLS" || exit 1
          ;;
      esac
      if [ "$case" = image-changes ]; then
        has "is no longer the bound file with the bound SHA-256" || exit 1
      fi
    ) || { echo "failed: $case" >&2; return 1; }
    rm -rf "$BK" && mv "$BATS_TEST_TMPDIR/saved" "$BK"
  done
}

@test "egate: a pre-erase read changed during the device checks blocks the erase" {
  # The verify-flash stub changes the read after the device has confirmed it.
  ESP_VERIFY_HOOK='printf x | dd of="$P/flash-current.bin" bs=1 seek=8192 conv=notrunc 2>/dev/null'
  run erase
  [ "$status" -ne 0 ]
  has "the pre-erase read, the firmware copy or the plan changed after the plan; nothing was written"
  refute_erased
  refute_range
}

@test "egate: a plan file rewritten during the device checks cannot change what is erased" {
  # E.g. a second egate run in the same P while the owner's chain is checking the device.
  local json
  for json in "$(plan_json 0x2e0000 0x70000)" "$(plan_json | jq -c '.passed = false')" \
    "$(plan_json | jq -c 'del(.erase)')" "$(plan_json 0x730000 0xd0000 "$(printf '%064d' 0)")" \
    "$(plan_json | jq -c '.preerase.sha256 = "'"$(printf '%064d' 1)"'"')"; do
    rm -rf "$P/gate-history"
    printf '%s\n' "$json" >"$BATS_TEST_TMPDIR/rewritten.json"
    ESP_VERIFY_HOOK='cp "$BATS_TEST_TMPDIR/rewritten.json" "$P/erase-plan.json"'
    : >"$CALLS"
    run erase
    [ "$status" -ne 0 ] || { echo "erased after the plan became: $json" >&2; return 1; }
    has "the pre-erase read, the firmware copy or the plan changed after the plan; nothing was written"
    refute_erased
    refute_range
  done
}

@test "egate: a plan file rewritten with the same meaning during the device checks blocks the erase" {
  plan_json | jq -c '.note = "rewritten"' >"$BATS_TEST_TMPDIR/rewritten.json"
  ESP_VERIFY_HOOK='cp "$BATS_TEST_TMPDIR/rewritten.json" "$P/erase-plan.json"'
  run erase
  [ "$status" -ne 0 ]
  has "the pre-erase read, the firmware copy or the plan changed after the plan; nothing was written"
  refute_erased
  refute_range
}

@test "egate leaves no captured session values behind in the caller's shell" {
  egate >/dev/null
  [ -z "${_rs_image-}" ] && [ -z "${_rs_sha256-}" ] && [ -z "${_rs_mac-}" ]
}

@test "echeck: a plan file changed after egate passed fails the check" {
  after_erase
  jq -c '.note = "edited"' "$P/erase-plan.json" >"$P/plan.tmp" && mv "$P/plan.tmp" "$P/erase-plan.json"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "not the plan egate passed"
  ! grep -q 'verify-erase' "$CALLS"
}

# --- the guest app and its pinned firmware (R63.2 wiring) ---

@test "egate: plans and checks a read-only copy of GUESTFW, so a rebuild of GUESTFW can't matter" {
  cp "$GUESTFW" "$BATS_TEST_TMPDIR/planned.bin"
  ESP_VERIFY_HOOK='printf "a different build" >"$GUESTFW"'
  run erase
  [ "$status" -eq 0 ]
  cmp -s "$BATS_TEST_TMPDIR/planned.bin" "$P/erase-artifact.bin"
  [ "$(ls -l "$P/erase-artifact.bin" | cut -c1-10)" = "-r--------" ]
}

@test "egate: a GUESTFW that is not GUESTFWSHA, or that can't be copied, blocks the erase before the device" {
  printf 'another build' >"$GUESTFW"
  run erase
  [ "$status" -ne 0 ]
  refute_erased
  refute_device
  refute_range
  rm -f "$GUESTFW"
  : >"$CALLS"
  run erase
  [ "$status" -ne 0 ]
  has "cannot copy GUESTFW"
  refute_device
  [ "$(grep -c 'region plan' "$CALLS")" = 0 ]
}

@test "egate: the firmware copy changed during the device checks blocks the erase" {
  ESP_VERIFY_HOOK='chmod 600 "$P/erase-artifact.bin" && printf x >>"$P/erase-artifact.bin"'
  run erase
  [ "$status" -ne 0 ]
  has "the pre-erase read, the firmware copy or the plan changed after the plan"
  refute_erased
  refute_range
}

@test "egate: a plan for another guest app or firmware than stated blocks the erase" {
  local json
  for json in "$(plan_json | jq -c '.guest_app.label = "meshco"')" \
    "$(plan_json | jq -c '.guest_artifact.sha256 = "'"$(printf '%064d' 3)"'"')" \
    "$(plan_json | jq -c 'del(.guest_artifact)')"; do
    PLAN_JSON="$json"
    : >"$CALLS"
    run erase
    [ "$status" -ne 0 ] || { echo "erased with: $json" >&2; return 1; }
    refute_erased
    refute_device
    refute_range
  done
}

@test "echeck: a firmware copy changed after egate, or another GUESTAPP or GUESTFWSHA, fails the check" {
  after_erase
  GUESTAPP=meshco run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "is not the one planned"
  GUESTFWSHA="$(printf '%064d' 4)" run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "is not the one planned"
  chmod 600 "$P/erase-artifact.bin" && printf x >>"$P/erase-artifact.bin"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "is not the one planned"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: a check for another guest app, artifact, stretch, resident or guest than planned fails" {
  after_erase
  local json
  for json in "$(plan_json | jq -c '.guest_app.offset = "0x360000"')" \
    "$(plan_json | jq -c '.guest_artifact.app_size = "0x3df900"')" \
    "$(plan_json | jq -c '.retained = []')" "$(plan_json | jq -c '.reclaimed = []')" \
    "$(plan_json | jq -c '.kept_in_place = [{"offset": "0x9000"}]')" \
    "$(plan_json | jq -c '.resident = {"label": "other"}')" "$(plan_json | jq -c '.guest = {"label": "other"}')"; do
    CHECK_JSON="$json"
    run echeck "$V/flash-current.bin"
    [ "$status" -ne 0 ] || { echo "accepted: $json" >&2; return 1; }
    has "not for the erase egate planned and recorded"
  done
}

@test "egate: an earlier run's range never outlives a later failing run" {
  run egate
  [ "$status" -eq 0 ]
  ESP_VERIFY_RC=1
  : >"$CALLS"
  run erase
  [ "$status" -ne 0 ]
  refute_erased
  refute_range
  kept="$(ls -d "$P/gate-history/"*-before-egate)"
  [ "$(cat "$kept/erase-offset.txt")" = 0x730000 ]
  [ "$(cat "$kept/erase-length.txt")" = 0xd0000 ]
}

@test "egate: evidence that cannot be set aside blocks the erase and drops an earlier range" {
  run egate
  [ "$status" -eq 0 ]
  touch "$P/gate-history"
  : >"$CALLS"
  run erase
  [ "$status" -ne 0 ]
  has "nothing was written"
  [ ! -s "$CALLS" ]
  refute_range
}

@test "egate: a move failing partway drops both recorded values before anything runs" {
  run egate
  [ "$status" -eq 0 ]
  mv() { # the move of erase-length.txt fails, after erase-offset.txt was set aside
    case "$1" in
      */erase-length.txt) return 1 ;;
      *) command mv "$@" ;;
    esac
  }
  : >"$CALLS"
  run erase
  unset -f mv
  [ "$status" -ne 0 ]
  [ ! -s "$CALLS" ]
  refute_range
}

@test "egate: a second run keeps the first run's records byte for byte" {
  run egate
  [ "$status" -eq 0 ]
  cp "$P/erase-plan.json" "$BATS_TEST_TMPDIR/first-plan.json"
  PLAN_JSON="$(plan_json | jq -c '.run = 2')"
  run egate
  [ "$status" -eq 0 ]
  kept="$(ls -d "$P/gate-history/"*-before-egate)"
  cmp -s "$BATS_TEST_TMPDIR/first-plan.json" "$kept/erase-plan.json"
  for f in erase-offset.txt erase-length.txt erase-plan.sha256 erase-plan.log session-now.json \
    mac-now.txt backup-verify.json verify-current.log security-now.txt; do
    [ -e "$kept/$f" ] || { echo "not kept: $f" >&2; return 1; }
  done
  grep -q '"run":2' "$P/erase-plan.json"
}

# --- echeck ---

after_erase() {
  run egate
  [ "$status" -eq 0 ]
  V="$BATS_TEST_TMPDIR/posterase"
  mkdir -m 700 "$V"
  cp "$P/flash-current.bin" "$V/flash-current.bin"
  touch -t 209901010000 "$V/flash-current.bin" # read after the erase
  : >"$CALLS"
}

@test "echeck: passes when the post-erase read is exactly the planned erase" {
  after_erase
  run echeck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  has "ECHECK-OK 0x730000 length 0xd0000 is erased; every other byte is unchanged"
  grep -qx "cardlab region verify-erase $IMG $P/flash-current.bin $V/flash-current.bin --resident mcdata --resident-size 0x70000 --guest spiffs --guest-size 0x70000 --guest-app bitpir --guest-artifact $P/erase-artifact.bin --guest-artifact-sha256 $GUESTFWSHA" "$CALLS"
  refute_device
}

@test "echeck: a post-erase read that is not exactly the planned erase fails" {
  after_erase
  for rc in 1 2; do
    CHECK_RC=$rc
    run echeck "$V/flash-current.bin"
    [ "$status" -ne 0 ]
    has "don't boot it"
  done
}

@test "echeck: a check for another range, source or pre-erase read than egate planned fails" {
  after_erase
  local json
  for json in "$(plan_json 0x740000)" "$(plan_json 0x730000 0xc0000)" \
    "$(plan_json 0x730000 0xd0000 "$(printf '%064d' 0)")" \
    "$(plan_json | jq -c '.preerase.sha256 = "'"$(printf '%064d' 1)"'"')" \
    "$(plan_json | jq -c '.erase.ranges[0].last = "0x7ffffe"')"; do
    CHECK_JSON="$json"
    run echeck "$V/flash-current.bin"
    [ "$status" -ne 0 ] || { echo "accepted: $json" >&2; return 1; }
    has "not for the erase egate planned and recorded"
  done
}

@test "echeck: a check report that did not pass fails, whatever cardlab returned" {
  after_erase
  CHECK_JSON="$(plan_json | jq -c '.passed = false')"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "not for the erase egate planned and recorded"
}

@test "echeck: recorded values changed after egate fail the check" {
  after_erase
  echo 0x740000 >"$P/erase-offset.txt"
  touch -t 200001010000 "$P/erase-offset.txt"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "not for the erase egate planned and recorded"
  echo 0x730000 >"$P/erase-offset.txt"
  echo 0xc0000 >"$P/erase-length.txt"
  touch -t 200001010000 "$P/erase-offset.txt"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "not for the erase egate planned and recorded"
}

@test "echeck: the pre-erase read, or a read older than the gate run, is not a post-erase read" {
  after_erase
  run echeck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  has "must be a new read"
  touch -t 209901010000 "$P/flash-current.bin"
  run echeck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  has "must be a new read"
  touch -t 200001010000 "$V/flash-current.bin"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "must be a new read"
  run echeck "$V/missing.bin"
  [ "$status" -ne 0 ]
  mkdir "$V/a-folder"
  touch -t 209901010000 "$V/a-folder"
  run echeck "$V/a-folder"
  [ "$status" -ne 0 ]
  has "must be a new read"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: after an egate run whose device checks failed, it fails" {
  ESP_VERIFY_RC=1
  run egate
  [ "$status" -ne 0 ]
  jq -e '.passed == true' "$P/erase-plan.json"
  refute_range
  cp "$P/flash-current.bin" "$BATS_TEST_TMPDIR/post.bin"
  : >"$CALLS"
  run echeck "$BATS_TEST_TMPDIR/post.bin"
  [ "$status" -ne 0 ]
  has "holds no passed egate run"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: without a passed egate plan, or with a range file missing, it fails" {
  run echeck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  after_erase
  for f in erase-offset.txt erase-length.txt; do
    mv "$P/$f" "$BATS_TEST_TMPDIR/$f"
    run echeck "$V/flash-current.bin"
    [ "$status" -ne 0 ]
    has "holds no passed egate run"
    mv "$BATS_TEST_TMPDIR/$f" "$P/$f"
  done
  jq -c '.passed = false' "$P/erase-plan.json" >"$P/plan.tmp" && mv "$P/plan.tmp" "$P/erase-plan.json"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "holds no passed egate run"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: a pre-erase read changed after egate planned the erase fails" {
  after_erase
  printf 'x' | dd of="$P/flash-current.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "changed after egate planned the erase"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: records that cannot be set aside block the check" {
  after_erase
  run echeck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  rm -rf "$P/gate-history"
  touch "$P/gate-history"
  : >"$CALLS"
  run echeck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  has "nothing was written"
  ! grep -q 'verify-erase' "$CALLS"
}

@test "echeck: a missing argument fails, and a second run keeps the first run's record" {
  after_erase
  run echeck
  [ "$status" -ne 0 ]
  run echeck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  cp "$P/erase-check.json" "$BATS_TEST_TMPDIR/first-check.json"
  run echeck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  cmp -s "$BATS_TEST_TMPDIR/first-check.json" "$P/gate-history/"*-before-echeck/erase-check.json
  [ -e "$(ls -d "$P/gate-history/"*-before-echeck)/erase-check.log" ]
}

@test "egate: a new gate run sets aside echeck's records of the earlier erase" {
  after_erase
  run echeck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  run egate
  [ "$status" -eq 0 ]
  kept="$(ls -d "$P/gate-history/"*-before-egate | tail -1)"
  [ -s "$kept/erase-check.json" ]
  [ -e "$kept/erase-check.log" ]
}

# --- zsh, the owner's interactive shell ---

@test "zsh: egate erases the planned range, echeck passes, and a wrong length erases nothing" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  plan_json >"$BATS_TEST_TMPDIR/plan.json"
  cat >"$BATS_TEST_TMPDIR/egate.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; IMG="$IMG"; BK="$BK"; RPHASE=migration; PORT=/dev/null
RESIDENT=mcdata; RESIDENTSIZE=0x70000; GUEST=spiffs; GUESTSIZE=0x70000; ERASEOFF=0x730000; ERASELEN=0xd0000
GUESTAPP=bitpir; GUESTFW="$GUESTFW"; GUESTFWSHA=$GUESTFWSHA
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    erase-region) print "ERASED \$2 \$3" ;;
  esac
}
cardlab() {
  case "\$1 \$2" in
    "image verify") print '$GOOD_VERIFY' ;;
    "region plan" | "region verify-erase") cat "$BATS_TEST_TMPDIR/plan.json" ;;
  esac
}
egate && esp erase-region "\$(cat "\$P/erase-offset.txt")" "\$(cat "\$P/erase-length.txt")"
cp "\$P/flash-current.bin" "$BATS_TEST_TMPDIR/post.bin" && touch -t 209901010000 "$BATS_TEST_TMPDIR/post.bin"
echeck "$BATS_TEST_TMPDIR/post.bin"
ERASELEN=0xc0000
egate && esp erase-region "\$(cat "\$P/erase-offset.txt")" "\$(cat "\$P/erase-length.txt")"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/egate.zsh"
  [ "$(grep -c '^ERASED' <<<"$output")" = 1 ]
  has "ERASED 0x730000 0xd0000"
  has ECHECK-OK
  has "not exactly one range at ERASEOFF of ERASELEN bytes"
  [ ! -e "$P/erase-offset.txt" ]
}
