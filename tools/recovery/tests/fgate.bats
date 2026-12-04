#!/usr/bin/env bats
# fgate, the single application-slot write gate, and fcheck, its read-only post-write check
# (#48). esptool and cardlab are stubs; jq, realpath and shasum are real. The slot rules
# themselves (target, artifact, erase range, post-write bytes) are cardlab's and are tested
# in tools/cardlab/tests/test_slot.py; these tests pin the gate around them. Fake values.

LIB="$BATS_TEST_DIRNAME/../recovery.sh"
FAKE_MAC="02:00:00:00:00:01"
OTHER_MAC="02:00:00:00:00:02"
SECURITY_DISABLED=$'Secure Boot: Disabled\nFlash Encryption: Disabled'
GOOD_VERIFY='{"version": 1, "passed": true, "partition_table": {"partitions": [{"label": "spiffs", "type": "data", "subtype": "spiffs"}]}}'

# A report as cardlab slot plan/verify-write prints it: OFFSET [ARTIFACT_SHA256].
plan_json() {
  local off="${1:-0x170000}" fw_sha="${2:-$FWSHA}"
  printf '{"version": 1, "passed": true, "prewrite": {"sha256": "%s"}, "target": {"label": "meshco", "type": "app", "subtype": "ota_0", "offset": "%s", "size": "0x170000"}, "artifact": {"sha256": "%s"}, "write": {"offset": "%s", "length": 8208, "erase_end": "0x173000", "erase_last": "0x172fff", "erase_bytes": 12288}}\n' \
    "$PRE_SHA" "$off" "$fw_sha" "$off"
}

setup() {
  # shellcheck source=../recovery.sh
  source "$LIB"
  CALLS="$BATS_TEST_TMPDIR/calls.log"
  : >"$CALLS"
  BK="$BATS_TEST_TMPDIR/bk"
  B="$BK/p1"
  IMG="$B/flash.bin"
  P="$BK/slot-write"
  mkdir -m 700 "$BK" "$B" "$P"
  printf '%s\n' "$FAKE_MAC" >"$B/mac.txt"
  dd if=/dev/zero of="$IMG" bs=1048576 count=8 2>/dev/null
  : >"$B/SHA256SUMS"
  cp "$IMG" "$P/flash-current.bin"
  PRE_SHA="$(shasum -a 256 <"$P/flash-current.bin" | cut -d' ' -f1)"
  RPHASE=migration
  cat >"$BK/recovery-session.json" <<JSON
{"version": 1, "kind": "cardputer-lab recovery session", "created_utc": "20261203T000000Z",
 "phase": "migration", "device_mac": "$FAKE_MAC", "backup_dir": "$(realpath "$B")",
 "image": "$(realpath "$IMG")", "image_sha256": "$(shasum -a 256 <"$IMG" | cut -d' ' -f1)",
 "layout": "standalone"}
JSON
  FW="$BATS_TEST_TMPDIR/firmware.bin"
  printf 'fake app image' >"$FW"
  FWSHA="$(shasum -a 256 <"$FW" | cut -d' ' -f1)"
  SLOT=meshco
  SLOTSUB=ota_0
  SLOTOFF=0x170000
  SLOTSIZE=0x170000
  PORT=/dev/null
  ESP_READ_MAC_OUT="MAC:                $FAKE_MAC"
  export B P IMG BK RPHASE FW FWSHA SLOT SLOTSUB SLOTOFF SLOTSIZE PORT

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
      write-flash) echo WROTE ;;
    esac
  }
  cardlab() {
    echo "cardlab $*" >>"$CALLS"
    case "$1 $2" in
      "image verify") echo "$GOOD_VERIFY"; return "${CARDLAB_VERIFY_RC:-0}" ;;
      "slot plan")
        # Like the real planner: an artifact whose digest is not the stated one fails.
        if [ "$(shasum -a 256 <"${13}" | cut -d' ' -f1)" != "${15}" ]; then
          echo '{"version": 1, "passed": false}'
          return 1
        fi
        printf '%s\n' "${PLAN_JSON-$(plan_json)}"
        return "${PLAN_RC:-0}"
        ;;
      "slot verify-write") printf '%s\n' "${CHECK_JSON-$(plan_json)}"; return "${CHECK_RC:-0}" ;;
    esac
  }
}

write() { fgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "$(cat "$P/slot-offset.txt")" "$P/slot-artifact.bin"; }
refute_written() { ! grep -q 'write-flash' "$CALLS"; }
refute_device() { ! grep -q '^esp ' "$CALLS"; }

# --- fgate ---

@test "fgate: writes the artifact at the planned slot offset when every condition holds" {
  run write
  [ "$status" -eq 0 ]
  [[ "$output" == *"8208 bytes at 0x170000, erasing 0x170000-0x172fff"* ]]
  [[ "$output" == *"FGATE-OK meshco at 0x170000"* ]]
  grep -qx "esp write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x170000 $P/slot-artifact.bin" "$CALLS"
  [ "$(cat "$P/slot-offset.txt")" = 0x170000 ]
  cmp -s "$FW" "$P/slot-artifact.bin"
  [ "$(ls -l "$P/slot-artifact.bin" | cut -c1-10)" = "-r--------" ]
}

@test "fgate: plans on the safety read with exactly the stated target and artifact" {
  run fgate
  [ "$status" -eq 0 ]
  grep -qx "cardlab slot plan $P/flash-current.bin --label meshco --subtype ota_0 --offset 0x170000 --size 0x170000 --artifact $P/slot-artifact.bin --artifact-sha256 $FWSHA" "$CALLS"
}

@test "fgate: a plan that fails or cannot run blocks the write before the device is touched" {
  for rc in 1 2; do
    PLAN_RC=$rc
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ]
    [[ "$output" == *"see $P/slot-plan.log"* ]]
    refute_written
    refute_device
    [ ! -e "$P/slot-offset.txt" ]
  done
}

@test "fgate: an artifact that no longer has the stated digest blocks the write" {
  printf 'a different build' >"$FW"
  run write
  [ "$status" -ne 0 ]
  refute_written
  refute_device
  grep -q -- "--artifact-sha256 $FWSHA\$" "$CALLS"
}

@test "fgate: a rebuild of FW during the device checks cannot change what is written" {
  cp "$FW" "$BATS_TEST_TMPDIR/planned.bin"
  # The path FW names is rebuilt (larger) while the device is being checked.
  ESP_VERIFY_HOOK='printf "a larger rebuild of the firmware" >"$FW"'
  run write
  [ "$status" -eq 0 ]
  grep -q "write-flash .* 0x170000 $P/slot-artifact.bin\$" "$CALLS"
  cmp -s "$BATS_TEST_TMPDIR/planned.bin" "$P/slot-artifact.bin"
}

@test "fgate: an artifact copy or pre-write read changed during the device checks blocks the write" {
  for target in slot-artifact.bin flash-current.bin; do
    rm -rf "$P/gate-history" "$P/slot-artifact.bin"
    ESP_VERIFY_HOOK="chmod 600 \"\$P/$target\" && printf x >>\"\$P/$target\""
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "written after $target changed" >&2; return 1; }
    [[ "$output" == *"changed after the plan; nothing was written"* ]]
    refute_written
    [ ! -e "$P/slot-offset.txt" ]
    head -c 8388608 "$P/flash-current.bin" >"$P/read.tmp" && mv "$P/read.tmp" "$P/flash-current.bin"
  done
}

@test "fgate: a plan file rewritten during the device checks cannot change what is written" {
  # E.g. a second fgate run in the same P while the first is still checking the device.
  local json
  for json in "$(plan_json 0x350000)" "$(plan_json | jq -c '.passed = false')" \
    "$(plan_json | jq -c 'del(.write)')" "$(plan_json 0x170000 "$(printf '%064d' 0)")"; do
    rm -rf "$P/gate-history"
    printf '%s\n' "$json" >"$BATS_TEST_TMPDIR/rewritten.json"
    ESP_VERIFY_HOOK='cp "$BATS_TEST_TMPDIR/rewritten.json" "$P/slot-plan.json"'
    : >"$CALLS"
    run write
    [ "$status" -ne 0 ] || { echo "written after the plan became: $json" >&2; return 1; }
    [[ "$output" == *"or the plan changed after the plan; nothing was written"* ]] || return 1
    refute_written
    [ ! -e "$P/slot-offset.txt" ]
  done
  # The copy changed and the plan rewritten to match it: the copy is no longer FWSHA.
  rm -rf "$P/gate-history" "$P/slot-artifact.bin"
  ESP_VERIFY_HOOK='chmod 600 "$P/slot-artifact.bin" && printf x >>"$P/slot-artifact.bin" && plan_json 0x170000 "$(shasum -a 256 <"$P/slot-artifact.bin" | cut -d" " -f1)" >"$P/slot-plan.json"'
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/slot-offset.txt" ]
}

@test "fgate: a plan file rewritten with the same meaning during the device checks blocks the write" {
  # Any change to the validated plan file is refused, not only one that changes its meaning.
  plan_json | jq -c '.note = "rewritten"' >"$BATS_TEST_TMPDIR/rewritten.json"
  ESP_VERIFY_HOOK='cp "$BATS_TEST_TMPDIR/rewritten.json" "$P/slot-plan.json"'
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/slot-offset.txt" ]
}

@test "fcheck: a check report that did not pass fails, whatever cardlab returned" {
  run fgate
  [ "$status" -eq 0 ]
  V="$BATS_TEST_TMPDIR/postwrite"
  mkdir -m 700 "$V"
  cp "$P/flash-current.bin" "$V/flash-current.bin"
  touch -t 209901010000 "$V/flash-current.bin"
  CHECK_JSON="$(plan_json | jq -c '.passed = false')"
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"not for the write fgate planned"* ]] || return 1
}

@test "fgate leaves no captured session values behind in the caller's shell" {
  fgate >/dev/null
  [ -z "${_rs_image-}" ] && [ -z "${_rs_sha256-}" ] && [ -z "${_rs_mac-}" ]
}

@test "fcheck: a plan file changed after fgate passed fails the check" {
  run fgate
  [ "$status" -eq 0 ]
  V="$BATS_TEST_TMPDIR/postwrite"
  mkdir -m 700 "$V"
  cp "$P/flash-current.bin" "$V/flash-current.bin"
  touch -t 209901010000 "$V/flash-current.bin"
  jq -c '.note = "edited"' "$P/slot-plan.json" >"$P/plan.tmp" && mv "$P/plan.tmp" "$P/slot-plan.json"
  : >"$CALLS"
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"not the plan fgate passed"* ]] || return 1
  ! grep -q 'verify-write' "$CALLS"
}

@test "fgate: a plan report that did not pass blocks the write, whatever cardlab returned" {
  PLAN_JSON="$(plan_json | jq -c '.passed = false')"
  run write
  [ "$status" -ne 0 ]
  refute_written
  refute_device
}

@test "fgate: a planned offset other than SLOTOFF blocks the write" {
  PLAN_JSON="$(plan_json 0x350000)"
  run write
  [ "$status" -ne 0 ]
  [[ "$output" == *"does not start at SLOTOFF"* ]]
  refute_written
  refute_device
}

@test "fgate: a SLOTOFF not written as cardlab writes it blocks the write" {
  SLOTOFF=0x00170000
  run write
  [ "$status" -ne 0 ]
  refute_written
}

@test "fgate and fcheck: every unset variable is refused by its own check, before anything runs" {
  for var in B P IMG BK RPHASE FW FWSHA SLOT SLOTSUB SLOTOFF SLOTSIZE; do
    : >"$CALLS"
    run bash -c "source '$LIB'; unset $var; esp() { echo \"esp \$*\" >>'$CALLS'; }; cardlab() { echo cardlab >>'$CALLS'; }; (fgate && esp write-flash 0x170000 x) || exit 1"
    [ "$status" -eq 1 ] || { echo "fgate accepted without $var" >&2; return 1; }
    [[ "$output" == *"$var: parameter null or not set"* ]]
    [ ! -s "$CALLS" ]
  done
  for var in P FW FWSHA SLOT SLOTSUB SLOTOFF SLOTSIZE; do
    : >"$CALLS"
    run bash -c "source '$LIB'; unset $var; cardlab() { echo cardlab >>'$CALLS'; }; (fcheck '$P/flash-current.bin') || exit 1"
    [ "$status" -eq 1 ] || { echo "fcheck accepted without $var" >&2; return 1; }
    [[ "$output" == *"$var: parameter null or not set"* ]]
    [ ! -s "$CALLS" ]
  done
}

@test "fgate: every rollback condition of rgate still blocks the write" {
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
        security-on) ESP_SECURITY_OUT=$'Secure Boot: Disabled\nFlash Encryption: Enabled' ;;
        read-mismatch) ESP_VERIFY_RC=1 ;;
        backup-fails) CARDLAB_VERIFY_RC=1 ;;
        image-changes) ESP_VERIFY_HOOK='printf x | dd of="$IMG" bs=1 seek=4096 conv=notrunc 2>/dev/null' ;;
        session-record-changes) ESP_VERIFY_HOOK='jq -c ".created_utc = \"20261204T000000Z\"" "$P/session-now.json" >"$P/s.tmp" && mv "$P/s.tmp" "$P/session-now.json"' ;;
        mac-record-swapped) ESP_READ_MAC_HOOK='printf "%s\n" "$OTHER_MAC" >"$B/mac.txt"' && ESP_READ_MAC_OUT="MAC:                $OTHER_MAC" ;;
      esac
      # errexit does not apply inside a subshell tested with ||: every check exits itself.
      : >"$CALLS"
      run write
      [ "$status" -ne 0 ] || { echo "written despite $case" >&2; exit 1; }
      refute_written || exit 1
      [ ! -e "$P/slot-offset.txt" ] || exit 1
      case "$case" in
        no-mac-record | short-read | no-session | other-source | stale-phase) refute_device || exit 1 ;;
      esac
      if [ "$case" = no-mac-record ]; then
        [[ "$output" == *"no MAC record"* ]] || exit 1
      fi
      if [ "$case" = image-changes ]; then
        [[ "$output" == *"is no longer the bound file with the bound SHA-256"* ]] || exit 1
      fi
    ) || { echo "failed: $case" >&2; return 1; }
    rm -rf "$BK" && mv "$BATS_TEST_TMPDIR/saved" "$BK"
  done
}

@test "fgate: an earlier run's offset never outlives a later failing run" {
  run fgate
  [ "$status" -eq 0 ]
  ESP_VERIFY_RC=1
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  refute_written
  [ ! -e "$P/slot-offset.txt" ]
  [ "$(cat "$P/gate-history/"*-before-fgate/slot-offset.txt)" = 0x170000 ]
}

@test "fgate: evidence that cannot be set aside blocks the write and drops an earlier offset" {
  run fgate
  [ "$status" -eq 0 ]
  touch "$P/gate-history"
  : >"$CALLS"
  run write
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was written"* ]]
  [ ! -s "$CALLS" ]
  [ ! -e "$P/slot-offset.txt" ]
}

@test "fgate: a second run keeps the first run's records byte for byte" {
  run fgate
  [ "$status" -eq 0 ]
  cp "$P/slot-plan.json" "$BATS_TEST_TMPDIR/first-plan.json"
  PLAN_JSON="$(plan_json | jq -c '.run = 2')"
  run fgate
  [ "$status" -eq 0 ]
  kept="$(ls -d "$P/gate-history/"*-before-fgate)"
  cmp -s "$BATS_TEST_TMPDIR/first-plan.json" "$kept/slot-plan.json"
  for f in slot-offset.txt slot-plan.sha256 slot-plan.log slot-artifact.bin session-now.json \
    mac-now.txt backup-verify.json verify-current.log; do
    [ -e "$kept/$f" ]
  done
  grep -q '"run":2' "$P/slot-plan.json"
}

# --- fcheck ---

after_write() {
  run fgate
  [ "$status" -eq 0 ]
  V="$BATS_TEST_TMPDIR/postwrite"
  mkdir -m 700 "$V"
  cp "$P/flash-current.bin" "$V/flash-current.bin"
  touch -t 209901010000 "$V/flash-current.bin" # read after the write
  : >"$CALLS"
}

@test "fcheck: passes when the post-write read is exactly the planned write" {
  after_write
  run fcheck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  [[ "$output" == *FCHECK-OK* ]]
  grep -qx "cardlab slot verify-write $P/flash-current.bin $V/flash-current.bin --label meshco --subtype ota_0 --offset 0x170000 --size 0x170000 --artifact $P/slot-artifact.bin --artifact-sha256 $FWSHA" "$CALLS"
  refute_device
}

@test "fcheck: a post-write read that is not exactly the planned write fails" {
  after_write
  for rc in 1 2; do
    CHECK_RC=$rc
    run fcheck "$V/flash-current.bin"
    [ "$status" -ne 0 ]
    [[ "$output" == *"don't boot it"* ]]
  done
}

@test "fcheck: a check for another write or artifact than fgate planned fails" {
  after_write
  for json in "$(plan_json 0x350000)" "$(plan_json 0x170000 "$(printf '%064d' 0)")" \
    "$(plan_json | jq -c '.target.subtype = "ota_1"')"; do
    CHECK_JSON="$json"
    run fcheck "$V/flash-current.bin"
    [ "$status" -ne 0 ] || { echo "accepted: $json" >&2; return 1; }
    [[ "$output" == *"not for the write fgate planned"* ]]
  done
}

@test "fcheck: the pre-write read, or a read older than the gate run, is not a post-write read" {
  after_write
  run fcheck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"must be a new read"* ]]
  # Even with a later timestamp (same bytes, so it still matches the plan), it is refused.
  touch -t 209901010000 "$P/flash-current.bin"
  run fcheck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"must be a new read"* ]]
  touch -t 200001010000 "$V/flash-current.bin"
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"must be a new read"* ]]
  run fcheck "$V/missing.bin"
  [ "$status" -ne 0 ]
  ! grep -q 'verify-write' "$CALLS"
}

@test "fcheck: after an fgate run whose device checks failed, it fails" {
  ESP_VERIFY_RC=1
  run fgate
  [ "$status" -ne 0 ]
  jq -e '.passed == true' "$P/slot-plan.json"
  [ ! -e "$P/slot-offset.txt" ]
  cp "$P/flash-current.bin" "$BATS_TEST_TMPDIR/post.bin"
  : >"$CALLS"
  run fcheck "$BATS_TEST_TMPDIR/post.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"holds no passed fgate run"* ]]
  ! grep -q 'verify-write' "$CALLS"
}

@test "fcheck: records that cannot be set aside block the check" {
  after_write
  run fcheck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  rm -rf "$P/gate-history"
  touch "$P/gate-history"
  : >"$CALLS"
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was written"* ]]
  ! grep -q 'verify-write' "$CALLS"
}

@test "fgate: a new gate run sets aside fcheck's records of the earlier write" {
  after_write
  run fcheck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  run fgate
  [ "$status" -eq 0 ]
  kept="$(ls -d "$P/gate-history/"*-before-fgate | tail -1)"
  [ -s "$kept/slot-check.json" ]
  [ -e "$kept/slot-check.log" ]
}

@test "fcheck: a pre-write read changed after fgate planned the write fails" {
  after_write
  chmod 600 "$P/flash-current.bin"
  printf 'x' | dd of="$P/flash-current.bin" bs=1 seek=4096 conv=notrunc 2>/dev/null
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  [[ "$output" == *"changed after fgate planned"* ]]
  ! grep -q 'verify-write' "$CALLS"
}

@test "fcheck: without a passed fgate run in P it fails" {
  run fcheck "$P/flash-current.bin"
  [ "$status" -ne 0 ]
  after_write
  jq -c '.passed = false' "$P/slot-plan.json" >"$P/plan.tmp" && mv "$P/plan.tmp" "$P/slot-plan.json"
  run fcheck "$V/flash-current.bin"
  [ "$status" -ne 0 ]
  ! grep -q 'verify-write' "$CALLS"
}

@test "fcheck: a missing argument fails, and a second run keeps the first run's record" {
  after_write
  run fcheck
  [ "$status" -ne 0 ]
  run fcheck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  cp "$P/slot-check.json" "$BATS_TEST_TMPDIR/first-check.json"
  run fcheck "$V/flash-current.bin"
  [ "$status" -eq 0 ]
  cmp -s "$BATS_TEST_TMPDIR/first-check.json" "$P/gate-history/"*-before-fcheck/slot-check.json
  [ -e "$(ls -d "$P/gate-history/"*-before-fcheck)/slot-check.log" ]
}

# --- zsh, the owner's interactive shell ---

@test "zsh: fgate writes at the planned offset, and a wrong offset writes nothing" {
  if ! command -v zsh >/dev/null; then
    [ -z "${REQUIRE_ZSH-}" ] || { echo "zsh is required in CI" >&2; return 1; }
    skip "zsh not installed"
  fi
  plan_json >"$BATS_TEST_TMPDIR/plan.json"
  plan_json 0x350000 >"$BATS_TEST_TMPDIR/wrong-plan.json"
  cat >"$BATS_TEST_TMPDIR/fgate.zsh" <<EOF
source "$LIB"
B="$B"; P="$P"; IMG="$IMG"; BK="$BK"; RPHASE=migration; PORT=/dev/null
FW="$FW"; FWSHA="$FWSHA"; SLOT=meshco; SLOTSUB=ota_0; SLOTOFF=0x170000; SLOTSIZE=0x170000
esp() {
  case "\$1" in
    read-mac) print "MAC:                $FAKE_MAC" ;;
    get-security-info) print 'Secure Boot: Disabled'; print 'Flash Encryption: Disabled' ;;
    verify-flash) return 0 ;;
    write-flash) print "WROTE \$8" ;;
  esac
}
cardlab() {
  case "\$1 \$2" in
    "image verify") print '$GOOD_VERIFY' ;;
    "slot plan" | "slot verify-write") cat "\$PLAN" ;;
  esac
}
PLAN="$BATS_TEST_TMPDIR/plan.json"
fgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "\$(cat "\$P/slot-offset.txt")" "\$P/slot-artifact.bin"
cp "\$P/flash-current.bin" "$BATS_TEST_TMPDIR/post.bin" && touch -t 209901010000 "$BATS_TEST_TMPDIR/post.bin"
fcheck "$BATS_TEST_TMPDIR/post.bin"
PLAN="$BATS_TEST_TMPDIR/wrong-plan.json"
fgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "\$(cat "\$P/slot-offset.txt")" "\$P/slot-artifact.bin"
EOF
  run zsh -f "$BATS_TEST_TMPDIR/fgate.zsh"
  [ "$(grep -c '^WROTE' <<<"$output")" = 1 ]
  [[ "$output" == *"WROTE 0x170000"* ]]
  [[ "$output" == *FCHECK-OK* ]]
  [[ "$output" == *"does not start at SLOTOFF"* ]]
}
