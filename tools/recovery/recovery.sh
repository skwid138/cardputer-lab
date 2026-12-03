# shellcheck shell=bash
# recovery.sh: helpers for the MeshCore identity backup and restore runbook
# (docs/guides/meshcore-identity-backup.md).
#
# Sourced, not executed, into the owner's interactive zsh (or bash). That is why it sets no
# shell options: `set -u` or `pipefail` would leak into the interactive session. Every
# function therefore checks its own commands' exit statuses explicitly.
#
# Safety model: every restore write in the runbook is written as `rgate && esp write-flash
# ...`. rgate re-reads the device's MAC and security state at write time, so a different
# board, an encrypted device, a stale or incomplete safety read, or a backup that no longer
# verifies stops the write instead of relying on someone noticing a printed message.
#
# Evidence: each gate writes its records under fixed names in $P (the latest run is always
# at the documented paths, e.g. $P/part-offset.txt). Before a run writes, any of those files
# an earlier run left are moved into a new folder, $P/gate-history/<UTC time>-before-<gate>/
# (with a -N suffix when runs land in the same second), so a repeated run never overwrites
# earlier evidence (#42). If they can't be set aside, the gate fails before it touches the
# device; pgate then also deletes an earlier part-offset.txt.

CARDPUTER_FLASH_SIZE=8388608
CARDPUTER_SPIFFS_OFFSET=0x670000
CARDPUTER_SPIFFS_SIZE=1572864

et() { uvx --python 3.12 --exclude-newer 2026-11-30 --from esptool==5.7.0 esptool "$@"; }
esp() { et --chip esp32s3 -p "${PORT:?set PORT to the device port}" --after no-reset "$@"; }
cardlab() { uv run --project "${REPO:?set REPO to the repository root}/tools/cardlab" cardlab "$@"; }

_file_size() { wc -c <"$1" | tr -d ' '; }

# _history_dir GATE: create and print a new, unique 0700 folder for an earlier run's files.
_history_dir() {
  local base="$P/gate-history" stamp dir n=0
  stamp="$(date -u +%Y%m%dT%H%M%SZ)" || return 1
  if [ ! -d "$base" ] && ! mkdir -m 700 "$base"; then
    echo "$1: cannot create $base; nothing was written" >&2
    return 1
  fi
  dir="$base/$stamp-before-$1"
  while [ -e "$dir" ]; do
    n=$((n + 1))
    dir="$base/$stamp-before-$1-$n"
  done
  if ! mkdir -m 700 "$dir"; then
    echo "$1: cannot create $dir; nothing was written" >&2
    return 1
  fi
  printf '%s\n' "$dir"
}

# _keep_earlier GATE FILE...: move the FILEs (names in $P) that an earlier run left into a
# new history folder. Fails if any of them can't be moved; the caller must then stop.
_keep_earlier() {
  local gate="$1" name dest=""
  shift
  for name in "$@"; do
    if [ ! -e "$P/$name" ] && [ ! -L "$P/$name" ]; then
      continue
    fi
    if [ -z "$dest" ]; then
      dest="$(_history_dir "$gate")" || return 1
    fi
    if ! mv "$P/$name" "$dest/$name"; then
      echo "$gate: cannot move $P/$name into $dest; nothing was written" >&2
      return 1
    fi
  done
}

# macrec OUTPUT: record the connected device's MAC, exactly one valid address, or fail.
# esptool prints the MAC twice (connect banner and read-mac), so duplicates are collapsed;
# two different addresses, none, or an esptool failure are all errors.
macrec() {
  local out="${1:?usage: macrec OUTPUT_FILE}"
  rm -f "$out"
  if ! esp read-mac >"$out.log" 2>&1; then
    echo "macrec: esptool read-mac failed; see $out.log" >&2
    return 1
  fi
  awk '/^MAC:/ { print $2 }' "$out.log" | sort -u >"$out.tmp"
  if [ "$(grep -c . "$out.tmp")" != 1 ] || ! grep -Eq '^[0-9a-f]{2}(:[0-9a-f]{2}){5}$' "$out.tmp"; then
    rm -f "$out.tmp"
    echo "macrec: expected exactly one MAC address in $out.log" >&2
    return 1
  fi
  mv "$out.tmp" "$out"
}

# security_ok OUTPUT: succeed only if secure boot and flash encryption are both disabled.
# A plaintext restore onto an encrypting device would not boot.
security_ok() {
  local out="${1:?usage: security_ok OUTPUT_FILE}"
  if ! esp get-security-info >"$out" 2>&1; then
    echo "security_ok: esptool get-security-info failed; see $out" >&2
    return 1
  fi
  if ! grep -q '^Secure Boot: Disabled$' "$out" || ! grep -q '^Flash Encryption: Disabled$' "$out"; then
    echo "security_ok: secure boot or flash encryption is not disabled; see $out" >&2
    return 1
  fi
}

# rgate: the restore gate. Needs B (backup dir), P (pre-restore dir), IMG (backup image).
rgate() {
  : "${B:?}" "${P:?}" "${IMG:?}"
  _keep_earlier rgate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    backup-verify.json backup-verify.log || return 1
  if [ ! -s "$B/mac.txt" ]; then
    echo "rgate: the backup has no MAC record ($B/mac.txt)" >&2
    return 1
  fi
  if [ ! -f "$P/flash-current.bin" ] || [ "$(_file_size "$P/flash-current.bin")" != "$CARDPUTER_FLASH_SIZE" ]; then
    echo "rgate: the safety read is missing or not a complete 8 MiB image" >&2
    return 1
  fi
  macrec "$P/mac-now.txt" || return 1
  if ! cmp -s "$B/mac.txt" "$P/mac-now.txt"; then
    echo "rgate: the connected device's MAC differs from the backup's" >&2
    return 1
  fi
  security_ok "$P/security-now.txt" || return 1
  if ! esp verify-flash 0x0 "$P/flash-current.bin" >"$P/verify-current.log" 2>&1; then
    echo "rgate: the safety read does not match the device's flash; take it again" >&2
    return 1
  fi
  if ! cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" >"$P/backup-verify.json" 2>"$P/backup-verify.log"; then
    echo "rgate: the backup image no longer verifies; see $P/backup-verify.log" >&2
    return 1
  fi
  echo GATE-OK
}

# r2check: preconditions for restoring only the SPIFFS partition (R2). Recomputes the
# comparison against the safety read that rgate has just proven matches the device, so a
# stale report cannot authorise the write.
r2check() {
  : "${P:?}" "${IMG:?}"
  local rc=0
  _keep_earlier r2check compare.json compare.log || return 1
  cardlab image compare "$IMG" "$P/flash-current.bin" >"$P/compare.json" 2>"$P/compare.log" || rc=$?
  if [ "$rc" -gt 1 ]; then
    echo "r2check: compare could not run; see $P/compare.log" >&2
    return 1
  fi
  if ! jq -e '.code_identical == true and .same_size == true and .boot_slot_identical == true' "$P/compare.json" >/dev/null; then
    echo "r2check: the device no longer runs the backup's bootloader, partition table and app" >&2
    return 1
  fi
  if ! jq -e --arg off "$CARDPUTER_SPIFFS_OFFSET" '[.partition_table.partitions[] | select(.label == "spiffs" and .offset == $off and .size == "0x180000")] | length == 1' "$P/backup-verify.json" >/dev/null; then
    echo "r2check: the backup's data partition is not spiffs at 0x670000, size 0x180000" >&2
    return 1
  fi
}

# r2extract: cut the backup's SPIFFS partition into $P/backup-spiffs.bin, exactly 1.5 MiB.
r2extract() {
  : "${P:?}" "${IMG:?}"
  if ! dd if="$IMG" of="$P/backup-spiffs.bin" bs=4096 skip=$((0x670000 / 4096)) count=$((0x180000 / 4096)) 2>"$P/dd.log"; then
    echo "r2extract: dd failed; see $P/dd.log" >&2
    return 1
  fi
  if [ "$(_file_size "$P/backup-spiffs.bin")" != "$CARDPUTER_SPIFFS_SIZE" ]; then
    echo "r2extract: the extracted partition is not $CARDPUTER_SPIFFS_SIZE bytes" >&2
    return 1
  fi
}

# pgate: the partition-write gate for the M5Launcher migration (docs/guides/m5launcher-migration.md).
# Writes one SPIFFS volume (VOL) into one named data partition (PART) of a device that has
# already been rearranged by Launcher. Needs:
#   B         backup dir whose mac.txt identifies this device
#   P         work dir holding flash-current.bin, a full read taken just before the write
#   VOL       the volume to write (repacked with Espressif's spiffsgen.py)
#   SRC       the flash image VOL was made from; SRCPART the partition label inside SRC
#   PART      the target partition label on the device (e.g. mcdata)
#   PARTSIZE  the intended partition size (e.g. 0x70000); partition and volume must match it
# The write is: pgate && esp write-flash "$(cat "$P/part-offset.txt")" "$VOL"
#
# Source binding (no identity from anywhere else can be written):
#   rehearsal  SRC is "$P/flash-current.bin": this device's current contents, proven by
#              verify-flash below, so the identity written back is the one already on it;
#   migration  SRC is "$B/flash.bin", checksum-verified by "$B/SHA256SUMS", in the backup
#              dir whose mac.txt matches the connected device.
pgate() {
  : "${B:?}" "${P:?}" "${VOL:?}" "${SRC:?}" "${SRCPART:?}" "${PART:?}" "${PARTSIZE:?}"
  local size
  # Also moves an earlier run's part-offset.txt away, so only this run's can reach the write.
  # If setting aside fails (even partway), that offset is deleted instead: it must never
  # outlive a failing run, and it can be re-derived from that run's table-now.json.
  if ! _keep_earlier pgate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    table-now.json table-now.log part-offset.txt volume-verify.json volume-verify.log; then
    rm -f "$P/part-offset.txt"
    return 1
  fi
  # Redundant with the cmp below (a missing record cannot match); kept for a clear message.
  if [ ! -s "$B/mac.txt" ]; then
    echo "pgate: the backup has no MAC record ($B/mac.txt)" >&2
    return 1
  fi
  if [ ! -f "$P/flash-current.bin" ] || [ "$(_file_size "$P/flash-current.bin")" != "$CARDPUTER_FLASH_SIZE" ]; then
    echo "pgate: take a full read of the device first (the rollback point)" >&2
    return 1
  fi
  if [ "$SRC" != "$P/flash-current.bin" ] && [ "$SRC" != "$B/flash.bin" ]; then
    echo "pgate: SRC must be \$P/flash-current.bin (rehearsal) or \$B/flash.bin (approved backup)" >&2
    return 1
  fi
  if [ "$SRC" = "$B/flash.bin" ] && ! (cd "$B" && shasum -a 256 -c SHA256SUMS >/dev/null 2>&1); then
    echo "pgate: $B/flash.bin does not match $B/SHA256SUMS" >&2
    return 1
  fi
  macrec "$P/mac-now.txt" || return 1
  if ! cmp -s "$B/mac.txt" "$P/mac-now.txt"; then
    echo "pgate: the connected device's MAC differs from the backup's" >&2
    return 1
  fi
  security_ok "$P/security-now.txt" || return 1
  if ! esp verify-flash 0x0 "$P/flash-current.bin" >"$P/verify-current.log" 2>&1; then
    echo "pgate: the rollback read does not match the device's flash; take it again" >&2
    return 1
  fi
  if ! cardlab table show "$P/flash-current.bin" >"$P/table-now.json" 2>"$P/table-now.log"; then
    echo "pgate: the device's partition table is invalid; see $P/table-now.json" >&2
    return 1
  fi
  size=$((PARTSIZE))
  if [ "$(_file_size "$VOL")" != "$size" ]; then
    echo "pgate: the volume is not exactly PARTSIZE ($size bytes)" >&2
    return 1
  fi
  # MeshCore's label-less SPIFFS.begin() mounts the FIRST SPIFFS-subtype entry in table
  # order (ESP-IDF v4.4.7 esp_spiffs.c:163-166, partition.c load_partitions). Require PART to
  # be that entry, and also the lowest-offset one, so Launcher re-sorting the table by
  # offset (partition_table_model.cpp) cannot change which partition MeshCore mounts.
  if ! jq -er --arg part "$PART" --argjson size "$size" '
      [.partitions[] | select(.type == "data" and .subtype == "spiffs")] as $sp
      | ($sp | map(select(.label == $part))) as $m
      | select(($m | length) == 1)
      | select($sp[0].label == $part)
      | select(($sp | min_by(.offset_bytes)).label == $part)
      | select($m[0].size_bytes == $size)
      | $m[0].offset' "$P/table-now.json" >"$P/part-offset.txt"; then
    rm -f "$P/part-offset.txt"
    echo "pgate: '$PART' must be the first and lowest-offset SPIFFS partition, exactly $size bytes" >&2
    return 1
  fi
  if ! cardlab spiffs verify "$VOL" --against "$SRC" --partition "$SRCPART" --expect-size "$size" >"$P/volume-verify.json" 2>"$P/volume-verify.log"; then
    rm -f "$P/part-offset.txt"
    echo "pgate: the volume does not hold exactly the source partition's files; see $P/volume-verify.json" >&2
    return 1
  fi
  echo "PGATE-OK $PART at $(cat "$P/part-offset.txt")"
}
