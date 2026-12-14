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
# device, and a gate that publishes an offset or a range (pgate, fgate, egate) also deletes
# an earlier one (with its plan digest).
#
# Recovery session (#47): rgate restores, or protects a write with, only the rollback image
# that the private session file $BK/recovery-session.json binds for this device and phase.
# rbind writes that file, after checking the image with its explicit layout context. It
# guards against operator mistakes (P0 selected while P1 is authoritative, a binding left
# from an earlier phase, the wrong layout context). It is not an authorization mechanism or
# a security boundary: anyone who can run these helpers can rebind. Every gate checks the
# bound image again after its device checks, and pgate binds its migration source the same
# way.
#
# Consistency within a gate run, and its limits (#47, R62.1/R62.5): a gate loads the
# recorded session ($P/session-now.json) once, validated, and uses those values for the rest
# of the run (including a Launcher layout's context for the backup verify). Right after the
# device's MAC is read it must equal the session's as well as the backup's record, and at
# the end the recorded file and the bound image must be unchanged. Plans
# (slot-plan.json, erase-plan.json) are hashed when first proven and must be the same file
# when proven again after the device checks; their digest is recorded with the offset or
# range, and the post-write checks (fcheck, echeck) require it. Offsets and ranges are
# written last, only by a run in which every check passed, after earlier runs' files were
# set aside. These are checks at fixed points, not atomicity: a file changed and restored
# between two checks, two runs in the same folder at once, or a change in the seconds
# between the gate and esptool opening its file are not excluded (each esp call is its own
# connection). They catch operator mistakes, stale evidence and accidental file changes;
# they are not a boundary against a hostile local process.
#
# R2 (R62.6): rgate hashes the safety read before the device checks, requires the same file
# after them, and records that digest in $P/safety-read.sha256; r2check (before and after
# its compare) and r2extract (before publishing the cut) require that exact read.
#
# Single app-slot writes (#48): fgate makes every rgate check, then checks one firmware
# artifact against one app partition of the verified pre-write read (cardlab slot plan);
# fcheck verifies the post-write read before anything boots.
#
# One-time sanitation of reclaimed flash (#50, B6): egate makes every rgate check, then plans
# the erase of the flash the migration's layout reclaims (cardlab region plan, on the bound
# standalone image and the verified pre-erase read) and records the one range the owner's
# chained erase-region may use; echeck verifies the post-erase read before anything boots.
#
# Baseline bindings (#9): a development unit's factory or as-found image holds no MeshCore
# identity, so it can't pass the MeshCore verification the standalone and Launcher layouts
# use. rbind --baseline binds it with layout "baseline", verified by cardlab image verify
# --baseline (integrity, partition table and boot app, and no data partition holding the
# name of MeshCore's identity file, so a MeshCore image keeping its identity on SPIFFS or
# LittleFS is never a baseline; app partitions and unpartitioned flash aren't searched).
# Of the gates only rgate accepts such a binding: like any rgate pass, it guards whatever
# full-flash write follows, with the bound image as the rollback point. fgate, egate,
# r2check, r2extract and pgate's migration mode refuse it. Helpers from before this mode
# treat a baseline session as invalid. When either the bound or the new binding is a
# baseline, rbind replaces it only for the same device MAC (one backup root per device);
# a first binding in a BK with no session isn't checked against other roots, but every gate
# still refuses any device but the bound one.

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

# --- Recovery session (#47) ---

_SESSION_KIND="cardputer-lab recovery session"

# _session_valid FILE: succeed only if FILE holds exactly one well-formed session: known keys
# only, and a layout context that is either standalone, the complete Launcher context, or
# baseline (no context: the image holds no MeshCore identity, #9).
# The single validator for what rbind writes and what the gates accept.
_session_valid() {
  jq -e -s --arg kind "$_SESSION_KIND" '
    def str($re): type == "string" and test($re);
    def abspath: str("\\A/[^\\x00-\\x1f]+\\z")
      and (split("/") | .[1:] | map(. != "" and . != "." and . != "..") | all);
    def partlabel: str("\\A[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}\\z");
    def size: str("\\A0x[0-9a-f]{1,8}\\z") and (test("\\A0x0+\\z") | not);
    ["version", "kind", "created_utc", "phase", "device_mac", "backup_dir", "image",
      "image_sha256", "layout"] as $base
    | ["resident", "resident_size", "guest", "guest_size", "guest_filesystem"] as $context
    | length == 1 and (.[0] | type == "object") and (.[0]
      | .version == 1 and .kind == $kind
      and (.created_utc | str("\\A[0-9]{8}T[0-9]{6}Z\\z"))
      and (.phase | str("\\A[a-z][a-z0-9-]{0,31}\\z"))
      and (.device_mac | str("\\A[0-9a-f]{2}(:[0-9a-f]{2}){5}\\z"))
      and (.backup_dir | abspath) and (.image | abspath)
      and (.backup_dir as $dir | .image | startswith($dir + "/")
        and (.[($dir | length) + 1:] | test("/") | not))
      and (.image_sha256 | str("\\A[0-9a-f]{64}\\z"))
      and (if .layout == "standalone" then keys == ($base | sort)
        elif .layout == "launcher" then keys == ($base + $context | sort)
          and (.resident | partlabel) and .resident != "spiffs"
          and (.guest | partlabel) and .guest != .resident
          and (.resident_size | size) and (.guest_size | size)
          and (.guest_filesystem | . == "erased" or . == "littlefs" or . == "spiffs"
            or . == "unformatted")
        elif .layout == "baseline" then keys == ($base | sort)
        else false end))' "$1" >/dev/null 2>&1
}

# _session_verify REPORT: cardlab image verify of $IMG against $B/SHA256SUMS, with the layout
# context of the session loaded by _session_load (never read from the file again); the JSON
# report goes to REPORT. A plain verify also passes some Launcher layouts (a guest's clean
# LittleFS is reported, not failed), so a standalone context must also be one: exactly one
# SPIFFS partition, named spiffs. A Launcher context gets cardlab's resident and guest checks.
# A baseline session is verified in cardlab's baseline mode only, and its report must say so
# and be for the bound digest: no other verification ever stands in for it (#9).
_session_verify() {
  case "$_rs_layout" in
    standalone)
      cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" >"$1" || return 1
      if ! jq -e '[.partition_table.partitions[] | select(.type == "data" and .subtype == "spiffs")
          | .label] == ["spiffs"]' "$1" >/dev/null 2>&1; then
        echo "the image is not a standalone layout (exactly one SPIFFS partition, named spiffs)" >&2
        return 1
      fi
      ;;
    launcher)
      cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" \
        --resident "$_rs_resident" --resident-size "$_rs_resident_size" \
        --guest "$_rs_guest" --guest-size "$_rs_guest_size" \
        --guest-filesystem "$_rs_guest_fs" >"$1"
      ;;
    baseline)
      cardlab image verify "$IMG" --sha256sums "$B/SHA256SUMS" --baseline >"$1" || return 1
      if ! jq -e --arg sha "$_rs_sha256" '.mode == "baseline" and .passed == true
          and .image.sha256 == $sha' "$1" >/dev/null 2>&1; then
        echo "the report is not a passed baseline verification of the bound image" >&2
        return 1
      fi
      ;;
    *) return 1 ;;
  esac
}

_sha256_of() { shasum -a 256 <"$1" | awk '{ print $1 }'; }

# _session_load FILE: validate a recorded session and load what it binds into the caller's
# _rs_phase, _rs_mac, _rs_dir, _rs_image, _rs_sha256 and _rs_layout, a Launcher layout's
# context (_rs_resident, _rs_resident_size, _rs_guest, _rs_guest_size, _rs_guest_fs; empty for
# standalone), and the file's own SHA-256 in _rs_file_sha256. Every gate declares these local, so the values live exactly as
# long as one gate run and never leak into the owner's shell. The file is hashed before and
# after it is read, so the values all come from the one validated version (#47, R62.1).
_session_load() {
  local before
  before="$(_sha256_of "$1")"
  _session_valid "$1" || return 1
  _rs_phase="$(jq -r .phase "$1")"
  _rs_mac="$(jq -r .device_mac "$1")"
  _rs_dir="$(jq -r .backup_dir "$1")"
  _rs_image="$(jq -r .image "$1")"
  _rs_sha256="$(jq -r .image_sha256 "$1")"
  _rs_layout="$(jq -r .layout "$1")"
  _rs_resident="$(jq -r '.resident // ""' "$1")"
  _rs_resident_size="$(jq -r '.resident_size // ""' "$1")"
  _rs_guest="$(jq -r '.guest // ""' "$1")"
  _rs_guest_size="$(jq -r '.guest_size // ""' "$1")"
  _rs_guest_fs="$(jq -r '.guest_filesystem // ""' "$1")"
  [ -n "$before" ] && [ "$(_sha256_of "$1")" = "$before" ] || return 1
  _rs_file_sha256="$before"
}

# _session_check GATE [NAME]: copy $BK/recovery-session.json to $P/session-now.json (this
# run's record), load and validate the copy (_session_load), and require it to bind exactly
# this phase ($RPHASE), backup dir ($B), image ($IMG, with its recorded SHA-256) and device
# ($B/mac.txt). B and IMG are compared by file identity (-ef), not spelling: GNU realpath
# keeps the case as typed, so two spellings of one folder on a case-insensitive volume differ
# as strings. Offline: it runs before the gate touches the device. NAME is the variable the
# caller's image came from, for messages (default IMG; pgate's is SRC). Later checks in the
# same gate run use the loaded values, never the file again; _session_recheck requires the
# file to be unchanged at the end.
_session_check() {
  local gate="$1" what="${2:-IMG}" session="$BK/recovery-session.json" copy="$P/session-now.json"
  if [ -L "$session" ] || [ ! -f "$session" ]; then
    echo "$gate: no recovery session ($session); bind the intended rollback image with rbind" >&2
    return 1
  fi
  if ! cp "$session" "$copy"; then
    echo "$gate: cannot record the recovery session in $copy" >&2
    return 1
  fi
  if ! _session_load "$copy"; then
    echo "$gate: the recovery session $session is invalid; bind the rollback image again with rbind" >&2
    return 1
  fi
  if [ "$_rs_phase" != "$RPHASE" ]; then
    echo "$gate: the recovery session is for phase '$_rs_phase', not '$RPHASE' (stale, or the wrong phase)" >&2
    return 1
  fi
  if [ ! -d "$B" ] || ! [ "$B" -ef "$_rs_dir" ]; then
    echo "$gate: B is not the session's rollback source ($_rs_dir); another source needs its own approved rbind" >&2
    return 1
  fi
  if [ ! -f "$IMG" ] || ! [ "$IMG" -ef "$_rs_image" ]; then
    echo "$gate: $what is not the session's rollback image ($_rs_image)" >&2
    return 1
  fi
  if [ "$(cat "$B/mac.txt")" != "$_rs_mac" ]; then
    echo "$gate: the session binds another device than the backup's MAC record" >&2
    return 1
  fi
  if [ "$(_sha256_of "$IMG")" != "$_rs_sha256" ]; then
    echo "$gate: the image's SHA-256 differs from the one bound in the session" >&2
    return 1
  fi
}

# _in_git_work_tree DIR: succeed if DIR or a parent holds .git (as cardlab's extract checks).
_in_git_work_tree() {
  local dir
  dir="$(realpath "$1" 2>/dev/null)" || return 0
  while [ -n "$dir" ]; do
    if [ -e "$dir/.git" ]; then
      return 0
    fi
    [ "$dir" = / ] && return 1
    dir="$(dirname "$dir")"
  done
  return 0
}

# rbind --phase PHASE [--replaces PHASE] (--standalone | --resident LABEL --resident-size SIZE
#   --guest LABEL --guest-size SIZE --guest-filesystem KIND | --baseline)
# Bind the rollback image $IMG in backup dir $B (whose mac.txt names the device) as the only
# source rgate accepts for PHASE, by writing $BK/recovery-session.json (0600). Offline; it
# never touches the device. The layout flags describe the rollback image, which need not
# match the device's current layout, and the image must pass cardlab image verify with them.
# --baseline is for an image that holds no MeshCore identity (a development unit's factory
# or as-found read, #9): it is verified in cardlab's baseline mode, and only rgate accepts it.
# An existing session is replaced only with --replaces naming its phase; it is moved to
# $BK/recovery-session-history/. Binding an older image while a newer one is authoritative
# (a historical restore) is this same explicit step, approved on its own. When the bound or
# the new binding is a baseline, both must name the same device: a baseline never replaces
# another device's binding (a stale BK pointing at another root), nor the reverse. That is
# checked only against a session being replaced, not against other backup roots.
rbind() {
  : "${BK:?}" "${B:?}" "${IMG:?}"
  local phase="" replaces="" layout="" resident="" resident_size="" guest="" guest_size=""
  local guest_fs="" session="$BK/recovery-session.json" tmp="$BK/recovery-session.json.new"
  local current="" previous="" history n=0 stamp
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs
  while [ "$#" -gt 0 ]; do
    if [ "$1" = --standalone ]; then
      [ -z "$layout" ] || {
        echo "rbind: --standalone given twice, or with --baseline" >&2
        return 1
      }
      layout=standalone
      shift
      continue
    fi
    if [ "$1" = --baseline ]; then
      [ -z "$layout" ] || {
        echo "rbind: --baseline given twice, or with --standalone" >&2
        return 1
      }
      layout=baseline
      shift
      continue
    fi
    if [ "$#" -lt 2 ]; then
      echo "rbind: $1 needs a value (or is unknown)" >&2
      return 1
    fi
    case "$1" in
      --phase) [ -z "$phase" ] && phase="$2" ;;
      --replaces) [ -z "$replaces" ] && replaces="$2" ;;
      --resident) [ -z "$resident" ] && resident="$2" ;;
      --resident-size) [ -z "$resident_size" ] && resident_size="$2" ;;
      --guest) [ -z "$guest" ] && guest="$2" ;;
      --guest-size) [ -z "$guest_size" ] && guest_size="$2" ;;
      --guest-filesystem) [ -z "$guest_fs" ] && guest_fs="$2" ;;
      *) false ;;
    esac || {
      echo "rbind: $1 is unknown or given twice" >&2
      return 1
    }
    shift 2
  done
  if [ -n "$resident$resident_size$guest$guest_size$guest_fs" ]; then
    if [ -n "$layout" ] || [ -z "$resident" ] || [ -z "$resident_size" ] || [ -z "$guest" ] ||
      [ -z "$guest_size" ] || [ -z "$guest_fs" ]; then
      echo "rbind: a Launcher layout needs all of --resident, --resident-size, --guest, --guest-size and --guest-filesystem, and neither --standalone nor --baseline" >&2
      return 1
    fi
    layout=launcher
  fi
  if [ -z "$phase" ] || [ -z "$layout" ]; then
    echo "rbind: state the phase (--phase) and the rollback image's layout (--standalone, the Launcher context, or --baseline)" >&2
    return 1
  fi
  if [ ! -d "$BK" ] || _in_git_work_tree "$BK"; then
    echo "rbind: BK must be an existing private folder outside any git work tree" >&2
    return 1
  fi
  if [ ! -d "$B" ] || [ ! -f "$IMG" ] || [ "$(_file_size "$IMG")" != "$CARDPUTER_FLASH_SIZE" ]; then
    echo "rbind: IMG must be a complete 8 MiB image and B its backup dir" >&2
    return 1
  fi
  if [ "$(dirname "$(realpath "$IMG")")" != "$(realpath "$B")" ]; then
    echo "rbind: IMG must be directly in B (the backup dir whose SHA256SUMS and mac.txt it uses)" >&2
    return 1
  fi
  if [ "$(grep -c . "$B/mac.txt" 2>/dev/null)" != 1 ]; then
    echo "rbind: the backup's MAC record ($B/mac.txt) must hold exactly one address" >&2
    return 1
  fi
  if [ -e "$session" ] || [ -L "$session" ]; then
    current="$(jq -r .phase "$session" 2>/dev/null)"
    previous="$(jq -r .image "$session" 2>/dev/null)"
    if [ -z "$replaces" ] || [ -L "$session" ] || ! _session_valid "$session" ||
      [ "$current" != "$replaces" ]; then
      echo "rbind: a recovery session is already bound (phase '$current', $(jq -r .image "$session" 2>/dev/null)); replacing it needs --replaces with that phase (an unreadable one must be moved aside by hand)" >&2
      return 1
    fi
    if { [ "$layout" = baseline ] || [ "$(jq -r .layout "$session")" = baseline ]; } &&
      [ "$(jq -r .device_mac "$session")" != "$(cat "$B/mac.txt")" ]; then
      echo "rbind: the bound session is for another device than $B/mac.txt; a baseline binding never replaces another device's, nor is replaced by one (each device has its own BK)" >&2
      return 1
    fi
  elif [ -n "$replaces" ]; then
    echo "rbind: --replaces given, but no recovery session is bound" >&2
    return 1
  fi
  rm -f "$tmp" "$tmp.verify"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)" || return 1
  if ! (umask 077 && jq -n --arg kind "$_SESSION_KIND" --arg created "$stamp" \
    --arg phase "$phase" --arg mac "$(cat "$B/mac.txt")" --arg dir "$(realpath "$B")" \
    --arg img "$(realpath "$IMG")" --arg sha "$(_sha256_of "$IMG")" --arg layout "$layout" \
    --arg res "$resident" --arg res_size "$resident_size" --arg guest "$guest" \
    --arg guest_size "$guest_size" --arg guest_fs "$guest_fs" '
      {version: 1, kind: $kind, created_utc: $created, phase: $phase, device_mac: $mac,
        backup_dir: $dir, image: $img, image_sha256: $sha, layout: $layout}
      + if $layout == "launcher" then {resident: $res, resident_size: $res_size,
          guest: $guest, guest_size: $guest_size, guest_filesystem: $guest_fs} else {} end' \
    >"$tmp") || ! _session_load "$tmp"; then
    rm -f "$tmp"
    echo "rbind: invalid binding: check the phase (lower case, e.g. migration), labels, sizes (e.g. 0x70000), filesystem and the MAC record" >&2
    return 1
  fi
  if ! _session_verify "$tmp.verify"; then
    rm -f "$tmp" "$tmp.verify"
    echo "rbind: the image does not verify with this layout context and $B/SHA256SUMS; nothing was bound" >&2
    return 1
  fi
  rm -f "$tmp.verify"
  if [ -n "$current" ]; then
    history="$BK/recovery-session-history"
    if [ ! -d "$history" ] && ! mkdir -m 700 "$history"; then
      rm -f "$tmp"
      echo "rbind: cannot create $history; nothing was bound" >&2
      return 1
    fi
    while [ -e "$history/$stamp-$current-$n.json" ] || [ -L "$history/$stamp-$current-$n.json" ]; do
      n=$((n + 1))
    done
    if ! mv "$session" "$history/$stamp-$current-$n.json"; then
      rm -f "$tmp"
      echo "rbind: cannot move the current session into $history; nothing was bound" >&2
      return 1
    fi
  fi
  if ! mv "$tmp" "$session"; then
    echo "rbind: cannot put the new session in place; no session is bound now" >&2
    return 1
  fi
  if [ -n "$current" ]; then
    echo "rbind: replaced the binding for phase $current ($previous)"
    if [ "$previous" = "$(realpath "$IMG")" ]; then
      echo "rbind: the same image as before, now bound for phase $phase"
    fi
  fi
  echo "RBIND-OK phase $phase: $layout rollback image $(realpath "$IMG")"
}

# The checks every gate in front of a write to this device shares (rgate, fgate), split so a
# gate can add its own offline checks before the device is touched. They use B, P, IMG, BK
# and RPHASE; messages start with the gate's name. _rollback_device ends with
# _session_recheck, so every gate built on it checks the bound image again last.
#
# _rollback_offline GATE: the backup's MAC record, a complete safety read ($P/flash-current.bin)
# and a recovery session binding exactly this source. Nothing touches the device.
_rollback_offline() {
  if [ ! -s "$B/mac.txt" ]; then
    echo "$1: the backup has no MAC record ($B/mac.txt)" >&2
    return 1
  fi
  if [ ! -f "$P/flash-current.bin" ] || [ "$(_file_size "$P/flash-current.bin")" != "$CARDPUTER_FLASH_SIZE" ]; then
    echo "$1: the safety read is missing or not a complete 8 MiB image" >&2
    return 1
  fi
  _session_check "$1" || return 1
}

# _session_recheck GATE: after the device checks, the recorded session must be unchanged (the
# version _session_load validated), and the image (IMG) still the file it binds, with the
# bound SHA-256. _session_check hashed it before the device
# checks, which take minutes, and the write reopens IMG by path afterwards: this narrows the
# gap between the last check and the write to the seconds after the gate (#47).
_session_recheck() {
  if [ -z "${_rs_file_sha256-}" ] || [ "$(_sha256_of "$P/session-now.json")" != "$_rs_file_sha256" ]; then
    echo "$1: the recorded session $P/session-now.json changed during the checks; nothing was written" >&2
    return 1
  fi
  if ! [ "$IMG" -ef "$_rs_image" ] || [ "$(_sha256_of "$IMG")" != "$_rs_sha256" ]; then
    echo "$1: $IMG is no longer the bound file with the bound SHA-256 (it changed during the device checks); nothing was written" >&2
    return 1
  fi
}

# _rollback_device GATE: the connected device is the backup's, security is off, the safety
# read equals its flash right now, the bound rollback image still verifies with the
# session's layout context, and it is still the bound file and digest after all of that.
_rollback_device() {
  macrec "$P/mac-now.txt" || return 1
  if ! cmp -s "$B/mac.txt" "$P/mac-now.txt"; then
    echo "$1: the connected device's MAC differs from the backup's" >&2
    return 1
  fi
  # Also the session's own MAC: the backup's record was checked minutes ago and is a file.
  if [ "$(cat "$P/mac-now.txt")" != "$_rs_mac" ]; then
    echo "$1: the connected device's MAC differs from the session's" >&2
    return 1
  fi
  security_ok "$P/security-now.txt" || return 1
  if ! esp verify-flash 0x0 "$P/flash-current.bin" >"$P/verify-current.log" 2>&1; then
    echo "$1: the safety read does not match the device's flash; take it again" >&2
    return 1
  fi
  if ! _session_verify "$P/backup-verify.json" 2>"$P/backup-verify.log"; then
    echo "$1: the backup image no longer verifies with the session's layout context; see $P/backup-verify.log" >&2
    return 1
  fi
  _session_recheck "$1" || return 1
}

# rgate: the restore gate. Needs B (backup dir), P (pre-restore dir), IMG (backup image),
# BK (where the recovery session is) and RPHASE (the phase this operation belongs to).
rgate() {
  : "${B:?}" "${P:?}" "${IMG:?}" "${BK:?}" "${RPHASE:?}"
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs read_sha256
  if ! _keep_earlier rgate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    backup-verify.json backup-verify.log session-now.json safety-read.sha256; then
    rm -f "$P/safety-read.sha256"
    return 1
  fi
  _rollback_offline rgate || return 1
  # The safety read verify-flash confirms below must be the same file at the end; its digest
  # is then recorded, and R2's r2check and r2extract use only that read (R62.6).
  read_sha256="$(_sha256_of "$P/flash-current.bin")"
  if [ -z "$read_sha256" ]; then
    echo "rgate: cannot hash $P/flash-current.bin; nothing was written" >&2
    return 1
  fi
  _rollback_device rgate || return 1
  if [ "$(_sha256_of "$P/flash-current.bin")" != "$read_sha256" ]; then
    echo "rgate: $P/flash-current.bin changed during the checks; nothing was written" >&2
    return 1
  fi
  if ! printf '%s\n' "$read_sha256" >"$P/safety-read.sha256"; then
    rm -f "$P/safety-read.sha256"
    return 1
  fi
  echo "rgate: rollback image $IMG, bound for phase $RPHASE ($_rs_layout layout)"
  if [ "$_rs_layout" = baseline ]; then
    echo "rgate: baseline image: after the restore, before the device boots (esp leaves it in download mode), take a new full read, confirm it with verify-flash and cmp it with $IMG; cardlab image compare is for MeshCore images only"
  fi
  echo GATE-OK
}

# fgate: the application-slot write gate (#48). Writes one firmware artifact into one app
# partition, and only on a device whose rollback image is bound and verified: it makes every
# rgate check. Needs rgate's B, P, IMG, BK and RPHASE ($P/flash-current.bin is the fresh
# pre-write read), and:
#   FW        the artifact: exactly one ESP32-S3 app image (not a merged full-flash image)
#   FWSHA     its expected SHA-256, from the pinned release
#   SLOT SLOTSUB SLOTOFF SLOTSIZE  the exact target app partition as the pre-write read's
#             table holds it: label, subtype (e.g. ota_0), offset and size (e.g. 0x170000)
# fgate copies FW to $P/slot-artifact.bin (read-only) and checks only that copy: the path FW
# names may change (a rebuild) while the device is checked, and the write must be exactly
# the bytes that were planned. cardlab slot plan checks, on files only, the target, the
# artifact and the sectors the write really erases (inside the slot, clear of the
# bootloader, the table and every other partition); after the device checks, the copy and
# the pre-write read must still be the planned ones. The write is:
#   fgate && esp write-flash --flash-mode keep --flash-freq keep --flash-size keep "$(cat "$P/slot-offset.txt")" "$P/slot-artifact.bin"
# Never add --diff-with or --trust-flash-content. Then, before any boot and without
# resetting the device: a new full read confirmed by verify-flash, and fcheck on it.
# fgate protects the flashing operation, not what the installed firmware does at run time.
fgate() {
  : "${B:?}" "${P:?}" "${IMG:?}" "${BK:?}" "${RPHASE:?}" "${FW:?}" "${FWSHA:?}" "${SLOT:?}" \
    "${SLOTSUB:?}" "${SLOTOFF:?}" "${SLOTSIZE:?}"
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs plan_sha256
  # As with pgate's offset: only this run's slot-offset.txt may ever reach a write.
  if ! _keep_earlier fgate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    backup-verify.json backup-verify.log session-now.json slot-plan.json slot-plan.log \
    slot-plan.sha256 slot-offset.txt slot-artifact.bin slot-check.json slot-check.log; then
    rm -f "$P/slot-offset.txt" "$P/slot-plan.sha256"
    return 1
  fi
  _rollback_offline fgate || return 1
  # A baseline binding (#9) is only ever restored whole, through rgate.
  if [ "$_rs_layout" = baseline ]; then
    echo "fgate: the recovery session binds a baseline image; fgate does not accept a baseline binding (only rgate restores one)" >&2
    return 1
  fi
  if ! (umask 077 && cp "$FW" "$P/slot-artifact.bin" && chmod 400 "$P/slot-artifact.bin"); then
    echo "fgate: cannot copy FW to $P/slot-artifact.bin" >&2
    return 1
  fi
  if ! cardlab slot plan "$P/flash-current.bin" --label "$SLOT" --subtype "$SLOTSUB" \
    --offset "$SLOTOFF" --size "$SLOTSIZE" --artifact "$P/slot-artifact.bin" \
    --artifact-sha256 "$FWSHA" >"$P/slot-plan.json" 2>"$P/slot-plan.log"; then
    echo "fgate: the target slot, the artifact or the write range is not as stated; see $P/slot-plan.log" >&2
    return 1
  fi
  if ! jq -e --arg off "$SLOTOFF" '.passed == true and .write.offset == $off' "$P/slot-plan.json" >/dev/null 2>&1; then
    echo "fgate: the planned write does not start at SLOTOFF (write it as cardlab does, e.g. 0x170000)" >&2
    return 1
  fi
  plan_sha256="$(_sha256_of "$P/slot-plan.json")"
  _rollback_device fgate || return 1
  # The plan file is read again here, minutes later: it must be the very file proven above
  # (same SHA-256), and all of it is proven again against the files as they are now. Then
  # its digest and SLOTOFF itself, which it has just been proven to hold, are recorded.
  if [ -z "$plan_sha256" ] || [ "$(_sha256_of "$P/slot-plan.json")" != "$plan_sha256" ] ||
    ! jq -e --arg off "$SLOTOFF" --arg want "$FWSHA" --arg fw "$(_sha256_of "$P/slot-artifact.bin")" \
      --arg pre "$(_sha256_of "$P/flash-current.bin")" '.passed == true and .write.offset == $off
      and .artifact.sha256 == $fw and $fw == ($want | ascii_downcase) and .prewrite.sha256 == $pre' \
      "$P/slot-plan.json" >/dev/null 2>&1; then
    echo "fgate: the artifact copy, the pre-write read or the plan changed after the plan; nothing was written" >&2
    return 1
  fi
  if ! printf '%s\n' "$plan_sha256" >"$P/slot-plan.sha256" ||
    ! printf '%s\n' "$SLOTOFF" >"$P/slot-offset.txt"; then
    rm -f "$P/slot-offset.txt" "$P/slot-plan.sha256"
    return 1
  fi
  echo "fgate: $(jq -r '"\(.write.length) bytes at \(.write.offset), erasing \(.write.offset)-\(.write.erase_last)"' "$P/slot-plan.json") in $SLOT"
  echo "FGATE-OK $SLOT at $(cat "$P/slot-offset.txt")"
}

# fcheck POSTREAD: the read-only check after an fgate write, before anything boots. POSTREAD
# is a new full read taken after the write (newer than fgate's offset record, and not the
# pre-write read itself) and confirmed with verify-flash. Uses fgate's variables. Passes only
# when the pre-write read fgate planned on is unchanged, the check covers the very write
# fgate planned (target, range and artifact), the slot holds exactly the artifact copy, the
# rest of the erased sectors are 0xFF, and every other byte is unchanged.
fcheck() {
  local post="${1:?usage: fcheck POST_WRITE_READ}"
  : "${P:?}" "${FW:?}" "${FWSHA:?}" "${SLOT:?}" "${SLOTSUB:?}" "${SLOTOFF:?}" "${SLOTSIZE:?}"
  _keep_earlier fcheck slot-check.json slot-check.log || return 1
  if [ ! -s "$P/slot-offset.txt" ] || ! jq -e '.passed == true' "$P/slot-plan.json" >/dev/null 2>&1; then
    echo "fcheck: $P holds no passed fgate run" >&2
    return 1
  fi
  if [ ! -s "$P/slot-plan.sha256" ] || [ "$(_sha256_of "$P/slot-plan.json")" != "$(cat "$P/slot-plan.sha256")" ]; then
    echo "fcheck: $P/slot-plan.json is not the plan fgate passed (its SHA-256 differs from the one fgate recorded)" >&2
    return 1
  fi
  if [ "$(_sha256_of "$P/flash-current.bin")" != "$(jq -r .prewrite.sha256 "$P/slot-plan.json")" ]; then
    echo "fcheck: $P/flash-current.bin changed after fgate planned the write" >&2
    return 1
  fi
  if [ ! -f "$post" ] || [ "$post" -ef "$P/flash-current.bin" ] || ! [ "$post" -nt "$P/slot-offset.txt" ]; then
    echo "fcheck: $post must be a new read taken after the write (not the pre-write read)" >&2
    return 1
  fi
  if ! cardlab slot verify-write "$P/flash-current.bin" "$post" --label "$SLOT" \
    --subtype "$SLOTSUB" --offset "$SLOTOFF" --size "$SLOTSIZE" \
    --artifact "$P/slot-artifact.bin" --artifact-sha256 "$FWSHA" \
    >"$P/slot-check.json" 2>"$P/slot-check.log"; then
    echo "fcheck: the flash is not exactly the planned write; don't boot it; see $P/slot-check.log" >&2
    return 1
  fi
  if ! jq -e -s '.[1].passed == true and .[0].write == .[1].write and .[0].target == .[1].target
      and .[0].artifact.sha256 == .[1].artifact.sha256' "$P/slot-plan.json" "$P/slot-check.json" >/dev/null 2>&1; then
    echo "fcheck: this check is not for the write fgate planned (target, range or artifact differ)" >&2
    return 1
  fi
  echo "FCHECK-OK $SLOT holds the artifact; every other byte is unchanged"
}

# _egate_plan_holds: $P/erase-plan.json passed, is for the session's image (the digest egate
# loaded from the recorded session), for the pre-erase read as it is now, for GUESTAPP and for
# egate's copy of the guest's firmware as it is now (whose digest must be GUESTFWSHA), and is
# exactly one range: ERASEOFF, ERASELEN.
_egate_plan_holds() {
  jq -e --arg off "$ERASEOFF" --arg len "$ERASELEN" --arg sha "$_rs_sha256" \
    --arg pre "$(_sha256_of "$P/flash-current.bin")" --arg app "$GUESTAPP" \
    --arg fw "$(_sha256_of "$P/erase-artifact.bin")" --arg want "$GUESTFWSHA" '
      .passed == true and .source.sha256 == $sha and .preerase.sha256 == $pre
      and .guest_app.label == $app and .guest_artifact.sha256 == $fw
      and $fw == ($want | ascii_downcase)
      and (.erase.ranges | length) == 1
      and .erase.ranges[0].offset == $off and .erase.ranges[0].length == $len' \
    "$P/erase-plan.json" >/dev/null 2>&1
}

# egate: the one-time erase gate for reclaimed flash (#50, owner decision B6). Erases the
# flash the migration's new layout reclaims (the guest's new data partition and newly free
# space that the standalone layout used for data), once, so it doesn't keep stale bytes of
# the old node-data partition. It makes every rgate check: the rollback image IMG is the
# standalone P1 that the recovery session binds for RPHASE, and $P/flash-current.bin is the
# fresh, verified pre-erase read of the Launcher layout. Needs rgate's B, P, IMG, BK, RPHASE
# and:
#   RESIDENT RESIDENTSIZE  the resident data partition in the pre-erase read (mcdata, 0x70000)
#   GUEST GUESTSIZE        the guest's new data partition, before its first use (spiffs, 0x70000)
#   ERASEOFF ERASELEN      the one range the owner expects to erase, as cardlab writes it
#                          (e.g. 0x730000 and 0xd0000)
#   GUESTAPP GUESTFW GUESTFWSHA  the guest's app partition (bitpir), the pinned firmware
#                          file Launcher installed there, and its SHA-256
# egate copies GUESTFW to $P/erase-artifact.bin (read-only) and plans with that copy, as
# fgate does with its artifact. cardlab region plan computes the reclaimed ranges on files
# only (IMG, the pre-erase read and the copy): 4 KiB aligned, clear of the bootloader, the
# table and every retained partition, and consistent with the source's bytes (every bit the
# source set still set); the guest's data partition shows no filesystem signature; and the
# source data the destination keeps lies only in GUESTAPP, which holds exactly the app from
# the artifact, with 0xFF past it. These are checks of the flash as it is now, not of its
# history: that the guest has not used its storage is a prerequisite the procedure
# establishes (migration guide 8d and 8e2). The plan must be exactly one range, equal to
# ERASEOFF and ERASELEN, and for the bound image, this pre-erase read, GUESTAPP and the copy
# (GUESTFWSHA). After the device checks the plan must be the same file (same SHA-256) and is
# proven again against the files as they are then; its digest (erase-plan.sha256), ERASEOFF
# and ERASELEN themselves are then recorded.
# Nothing is in $P/erase-offset.txt or $P/erase-length.txt before that. The erase is:
#   egate && esp erase-region "$(cat "$P/erase-offset.txt")" "$(cat "$P/erase-length.txt")"
# Never erase-flash, never --force. Then, before any boot and without resetting the device:
# a new full read confirmed by verify-flash, and echeck on it. This removes stale data once;
# it is not isolation between firmware.
egate() {
  : "${B:?}" "${P:?}" "${IMG:?}" "${BK:?}" "${RPHASE:?}" "${RESIDENT:?}" "${RESIDENTSIZE:?}" \
    "${GUEST:?}" "${GUESTSIZE:?}" "${ERASEOFF:?}" "${ERASELEN:?}" "${GUESTAPP:?}" "${GUESTFW:?}" \
    "${GUESTFWSHA:?}"
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs plan_sha256
  # As with fgate's offset: only this run's range may ever reach an erase.
  if ! _keep_earlier egate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    backup-verify.json backup-verify.log session-now.json erase-plan.json erase-plan.log \
    erase-plan.sha256 erase-offset.txt erase-length.txt erase-artifact.bin erase-check.json \
    erase-check.log; then
    rm -f "$P/erase-offset.txt" "$P/erase-length.txt" "$P/erase-plan.sha256"
    return 1
  fi
  _rollback_offline egate || return 1
  # The standalone source is required by cardlab region plan below; a baseline binding (#9)
  # could have that shape too (one SPIFFS partition), so it is refused here by its layout.
  if [ "$_rs_layout" = baseline ]; then
    echo "egate: the recovery session binds a baseline image, not the migration's standalone MeshCore image" >&2
    return 1
  fi
  # The path GUESTFW names may change while the device is checked; the plan and the checks
  # use only this read-only copy.
  if ! (umask 077 && cp "$GUESTFW" "$P/erase-artifact.bin" && chmod 400 "$P/erase-artifact.bin"); then
    echo "egate: cannot copy GUESTFW to $P/erase-artifact.bin" >&2
    return 1
  fi
  if ! cardlab region plan "$IMG" "$P/flash-current.bin" --resident "$RESIDENT" \
    --resident-size "$RESIDENTSIZE" --guest "$GUEST" --guest-size "$GUESTSIZE" \
    --guest-app "$GUESTAPP" --guest-artifact "$P/erase-artifact.bin" \
    --guest-artifact-sha256 "$GUESTFWSHA" >"$P/erase-plan.json" 2>"$P/erase-plan.log"; then
    echo "egate: the layouts, the guest or the reclaimed ranges are not as required; see $P/erase-plan.log" >&2
    return 1
  fi
  if ! _egate_plan_holds; then
    echo "egate: the plan is not exactly one range at ERASEOFF of ERASELEN bytes (write them as cardlab does, e.g. 0x730000 and 0xd0000), for GUESTAPP and GUESTFWSHA; see $P/erase-plan.json" >&2
    return 1
  fi
  plan_sha256="$(_sha256_of "$P/erase-plan.json")"
  _rollback_device egate || return 1
  # The plan file is read again, minutes later: it must be the very file proven above (same
  # SHA-256), and all of it is proven again against the files as they are now. Then its
  # digest, ERASEOFF and ERASELEN, which it has just been proven to hold, are recorded.
  if [ -z "$plan_sha256" ] || [ "$(_sha256_of "$P/erase-plan.json")" != "$plan_sha256" ] ||
    ! _egate_plan_holds; then
    echo "egate: the pre-erase read, the firmware copy or the plan changed after the plan; nothing was written" >&2
    return 1
  fi
  if ! printf '%s\n' "$plan_sha256" >"$P/erase-plan.sha256" ||
    ! printf '%s\n' "$ERASEOFF" >"$P/erase-offset.txt" ||
    ! printf '%s\n' "$ERASELEN" >"$P/erase-length.txt"; then
    rm -f "$P/erase-offset.txt" "$P/erase-length.txt" "$P/erase-plan.sha256"
    return 1
  fi
  echo "egate: erasing $(jq -r '.erase.ranges[0] | "\(.offset)-\(.last) (\(.length) bytes)"' "$P/erase-plan.json"): $(jq -r '[.reclaimed[] | "\(.source) to \(.destination)"] | join(", ")' "$P/erase-plan.json")"
  echo "EGATE-OK erase $(cat "$P/erase-offset.txt") length $(cat "$P/erase-length.txt")"
}

# echeck POSTREAD: the read-only check after an egate erase, before anything boots. POSTREAD
# is a new full read taken after the erase (newer than egate's range record, not the
# pre-erase read itself) and confirmed with verify-flash. Uses egate's variables. Passes only
# when the plan is the file egate passed (erase-plan.sha256), the pre-erase read egate planned
# on and its firmware copy are unchanged, the check (run on that copy) covers the very range,
# guest app, artifact and retained stretches egate planned and recorded, that range is all
# 0xFF, and every other byte is unchanged.
echeck() {
  local post="${1:?usage: echeck POST_ERASE_READ}"
  # GUESTFW is required with the rest of egate's variables so the same block sets them all,
  # but never read: echeck checks egate's copy, which must still be the planned one.
  : "${P:?}" "${IMG:?}" "${RESIDENT:?}" "${RESIDENTSIZE:?}" "${GUEST:?}" "${GUESTSIZE:?}" \
    "${GUESTAPP:?}" "${GUESTFW:?}" "${GUESTFWSHA:?}"
  _keep_earlier echeck erase-check.json erase-check.log || return 1
  if [ ! -s "$P/erase-offset.txt" ] || [ ! -s "$P/erase-length.txt" ] ||
    ! jq -e '.passed == true' "$P/erase-plan.json" >/dev/null 2>&1; then
    echo "echeck: $P holds no passed egate run" >&2
    return 1
  fi
  if [ ! -s "$P/erase-plan.sha256" ] || [ "$(_sha256_of "$P/erase-plan.json")" != "$(cat "$P/erase-plan.sha256")" ]; then
    echo "echeck: $P/erase-plan.json is not the plan egate passed (its SHA-256 differs from the one egate recorded)" >&2
    return 1
  fi
  if [ "$(_sha256_of "$P/flash-current.bin")" != "$(jq -r .preerase.sha256 "$P/erase-plan.json")" ]; then
    echo "echeck: $P/flash-current.bin changed after egate planned the erase" >&2
    return 1
  fi
  if ! jq -e --arg fw "$(_sha256_of "$P/erase-artifact.bin")" --arg want "$GUESTFWSHA" \
    --arg app "$GUESTAPP" '.guest_artifact.sha256 == $fw and $fw == ($want | ascii_downcase)
      and .guest_app.label == $app' "$P/erase-plan.json" >/dev/null 2>&1; then
    echo "echeck: egate's firmware copy $P/erase-artifact.bin, GUESTAPP or GUESTFWSHA is not the one planned" >&2
    return 1
  fi
  if [ ! -f "$post" ] || [ "$post" -ef "$P/flash-current.bin" ] || ! [ "$post" -nt "$P/erase-offset.txt" ]; then
    echo "echeck: $post must be a new read taken after the erase (not the pre-erase read)" >&2
    return 1
  fi
  if ! cardlab region verify-erase "$IMG" "$P/flash-current.bin" "$post" --resident "$RESIDENT" \
    --resident-size "$RESIDENTSIZE" --guest "$GUEST" --guest-size "$GUESTSIZE" \
    --guest-app "$GUESTAPP" --guest-artifact "$P/erase-artifact.bin" \
    --guest-artifact-sha256 "$GUESTFWSHA" >"$P/erase-check.json" 2>"$P/erase-check.log"; then
    echo "echeck: the flash is not exactly the planned erase; don't boot it; see $P/erase-check.log" >&2
    return 1
  fi
  if ! jq -e -s --arg off "$(cat "$P/erase-offset.txt")" --arg len "$(cat "$P/erase-length.txt")" '
      .[1].passed == true
      and (.[0] | {source, preerase, resident, guest, guest_app, guest_artifact, reclaimed, retained,
        kept_in_place, erase}) == (.[1] | {source, preerase, resident, guest, guest_app,
        guest_artifact, reclaimed, retained, kept_in_place, erase})
      and .[1].erase.ranges[0].offset == $off and .[1].erase.ranges[0].length == $len' \
    "$P/erase-plan.json" "$P/erase-check.json" >/dev/null 2>&1; then
    echo "echeck: this check is not for the erase egate planned and recorded" >&2
    return 1
  fi
  echo "ECHECK-OK $(cat "$P/erase-offset.txt") length $(cat "$P/erase-length.txt") is erased; every other byte is unchanged"
}

# _safety_read_check NAME: $P/flash-current.bin must be the very safety read rgate verified
# (its digest equal to the one rgate recorded in $P/safety-read.sha256).
_safety_read_check() {
  if [ ! -s "$P/safety-read.sha256" ] ||
    [ "$(_sha256_of "$P/flash-current.bin")" != "$(cat "$P/safety-read.sha256")" ]; then
    echo "$1: $P/flash-current.bin is not the safety read rgate verified (none recorded, or its SHA-256 differs); run rgate again" >&2
    return 1
  fi
}

# r2check: preconditions for restoring only the SPIFFS partition (R2). Recomputes the
# comparison against the safety read that rgate has just proven matches the device, so a
# stale report cannot authorise the write.
r2check() {
  : "${P:?}" "${IMG:?}"
  local rc=0 _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs
  _keep_earlier r2check compare.json compare.log || return 1
  if ! _session_load "$P/session-now.json" || [ "$_rs_layout" != standalone ]; then
    echo "r2check: R2 restores a standalone layout's spiffs; run rgate with a standalone session first" >&2
    return 1
  fi
  # rgate's report must be for the bound image: r2check reads its partition table below.
  if ! jq -e --arg sha "$_rs_sha256" '.passed == true and .image.sha256 == $sha' "$P/backup-verify.json" >/dev/null 2>&1; then
    echo "r2check: $P/backup-verify.json is not for the bound image; run rgate again" >&2
    return 1
  fi
  _safety_read_check r2check || return 1
  cardlab image compare "$IMG" "$P/flash-current.bin" >"$P/compare.json" 2>"$P/compare.log" || rc=$?
  # The compare read the file by path: it must still be rgate's read.
  _safety_read_check r2check || return 1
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
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs
  # R2 writes this file by its literal name: it must exist only after a run that passed, so
  # an earlier run's copy goes first, and the cut is moved into place only after the checks.
  rm -f "$P/backup-spiffs.bin" "$P/backup-spiffs.bin.tmp"
  if ! dd if="$IMG" of="$P/backup-spiffs.bin.tmp" bs=4096 skip=$((0x670000 / 4096)) count=$((0x180000 / 4096)) 2>"$P/dd.log"; then
    rm -f "$P/backup-spiffs.bin.tmp"
    echo "r2extract: dd failed; see $P/dd.log" >&2
    return 1
  fi
  if [ "$(_file_size "$P/backup-spiffs.bin.tmp")" != "$CARDPUTER_SPIFFS_SIZE" ]; then
    rm -f "$P/backup-spiffs.bin.tmp"
    echo "r2extract: the extracted partition is not $CARDPUTER_SPIFFS_SIZE bytes" >&2
    return 1
  fi
  # The cut is taken after rgate's own recheck: IMG must still be the bound image now.
  if ! _session_load "$P/session-now.json"; then
    rm -f "$P/backup-spiffs.bin.tmp"
    echo "r2extract: no valid recorded session in $P; run rgate first" >&2
    return 1
  fi
  if [ "$_rs_layout" = baseline ]; then
    rm -f "$P/backup-spiffs.bin.tmp"
    echo "r2extract: the recorded session binds a baseline image, which holds no MeshCore node data to restore" >&2
    return 1
  fi
  if ! _session_recheck r2extract || ! _safety_read_check r2extract ||
    ! mv "$P/backup-spiffs.bin.tmp" "$P/backup-spiffs.bin"; then
    rm -f "$P/backup-spiffs.bin.tmp" "$P/backup-spiffs.bin"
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
# Source binding (no identity from anywhere else can be written). The mode is chosen by
# SRC's exact spelling, and any other spelling is refused:
#   rehearsal  SRC is "$P/flash-current.bin": this device's current contents, proven by
#              verify-flash below, and SRCPART must be PART, so the identity written back
#              is the one already in that partition. No recovery session is involved: the
#              source is the device itself.
#   migration  SRC is "$B/flash.bin", checksum-verified by "$B/SHA256SUMS", in the backup
#              dir whose mac.txt matches the connected device, and (#47) the rollback image
#              that the recovery session binds for this device and phase, as a standalone
#              image, with SRCPART its spiffs partition: also needs BK and RPHASE. The
#              session is checked before the device is touched, the connected device's MAC
#              against the session's too, and the recorded session and SRC are checked again
#              after the device checks, as rgate checks IMG.
# In both modes the safety read and VOL must be unchanged from before the device checks to the
# end (the write reopens VOL by path), and part-offset.txt is written only after every check.
pgate() {
  : "${B:?}" "${P:?}" "${VOL:?}" "${SRC:?}" "${SRCPART:?}" "${PART:?}" "${PARTSIZE:?}"
  local size mode read_sha vol_sha offset IMG
  local _rs_phase _rs_mac _rs_dir _rs_image _rs_sha256 _rs_layout _rs_file_sha256 \
    _rs_resident _rs_resident_size _rs_guest _rs_guest_size _rs_guest_fs
  # Also moves an earlier run's part-offset.txt away, so only this run's can reach the write.
  # If setting aside fails (even partway), that offset is deleted instead: it must never
  # outlive a failing run, and it can be re-derived from that run's table-now.json.
  if ! _keep_earlier pgate mac-now.txt mac-now.txt.log security-now.txt verify-current.log \
    table-now.json table-now.log part-offset.txt volume-verify.json volume-verify.log \
    session-now.json backup-verify.json backup-verify.log; then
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
  if [ "$SRC" = "$P/flash-current.bin" ]; then
    mode=rehearsal
    if [ "$SRCPART" != "$PART" ]; then
      echo "pgate: SRC is the device's own read (rehearsal): SRCPART must be PART, its own partition" >&2
      return 1
    fi
  elif [ "$SRC" = "$B/flash.bin" ]; then
    mode=migration
  else
    echo "pgate: SRC must be \$P/flash-current.bin (rehearsal) or \$B/flash.bin (approved backup)" >&2
    return 1
  fi
  if [ "$mode" = migration ]; then
    if ! (cd "$B" && shasum -a 256 -c SHA256SUMS >/dev/null 2>&1); then
      echo "pgate: $B/flash.bin does not match $B/SHA256SUMS" >&2
      return 1
    fi
    if [ -z "${BK-}" ] || [ -z "${RPHASE-}" ]; then
      echo "pgate: SRC is the backup (migration): set BK and RPHASE, for a recovery session that binds it" >&2
      return 1
    fi
    IMG="$SRC"
    _session_check pgate SRC || return 1
    # The migration copies the standalone layout's node data: P1 bound as standalone, and its
    # one SPIFFS partition, spiffs, as the source (R62.3).
    if [ "$_rs_layout" != standalone ]; then
      echo "pgate: the migration source must be bound as a standalone image (the session's layout is $_rs_layout)" >&2
      return 1
    fi
    if [ "$SRCPART" != spiffs ]; then
      echo "pgate: SRC is the standalone backup: SRCPART must be spiffs, its node-data partition" >&2
      return 1
    fi
    # The image itself, not only the session's word for it: cardlab image verify against
    # SHA256SUMS, and exactly one SPIFFS partition, spiffs (as rgate checks its image).
    if ! _session_verify "$P/backup-verify.json" 2>"$P/backup-verify.log"; then
      echo "pgate: the migration source does not verify as the session's standalone image; see $P/backup-verify.log" >&2
      return 1
    fi
  fi
  read_sha="$(_sha256_of "$P/flash-current.bin")"
  vol_sha="$(_sha256_of "$VOL")"
  if [ -z "$read_sha" ] || [ -z "$vol_sha" ]; then
    echo "pgate: cannot hash $P/flash-current.bin or VOL ($VOL); nothing was written" >&2
    return 1
  fi
  macrec "$P/mac-now.txt" || return 1
  if ! cmp -s "$B/mac.txt" "$P/mac-now.txt"; then
    echo "pgate: the connected device's MAC differs from the backup's" >&2
    return 1
  fi
  if [ "$mode" = migration ] && [ "$(cat "$P/mac-now.txt")" != "$_rs_mac" ]; then
    echo "pgate: the connected device's MAC differs from the session's" >&2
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
  # offset (partition_table_model.cpp) cannot change which partition MeshCore mounts. PART
  # must also be the only entry with its label: Launcher lets an OTA app share a label, but
  # such a label selects nothing (cardlab's PartitionTable.labelled).
  if ! offset="$(jq -er --arg part "$PART" --argjson size "$size" '
      [.partitions[] | select(.type == "data" and .subtype == "spiffs")] as $sp
      | ($sp | map(select(.label == $part))) as $m
      | select(([.partitions[] | select(.label == $part)] | length) == 1)
      | select(($m | length) == 1)
      | select($sp[0].label == $part)
      | select(($sp | min_by(.offset_bytes)).label == $part)
      | select($m[0].size_bytes == $size)
      | $m[0].offset' "$P/table-now.json")"; then
    echo "pgate: '$PART' must be the first and lowest-offset SPIFFS partition, exactly $size bytes, and the only partition with that label" >&2
    return 1
  fi
  if ! cardlab spiffs verify "$VOL" --against "$SRC" --partition "$SRCPART" --expect-size "$size" >"$P/volume-verify.json" 2>"$P/volume-verify.log"; then
    echo "pgate: the volume does not hold exactly the source partition's files; see $P/volume-verify.json" >&2
    return 1
  fi
  if [ "$(_sha256_of "$P/flash-current.bin")" != "$read_sha" ] || [ "$(_sha256_of "$VOL")" != "$vol_sha" ]; then
    echo "pgate: $P/flash-current.bin or VOL changed during the checks; nothing was written" >&2
    return 1
  fi
  if [ "$mode" = migration ] && ! _session_recheck pgate; then
    return 1
  fi
  # Written last, so an interrupted run never leaves an offset behind for a write.
  if ! printf '%s\n' "$offset" >"$P/part-offset.txt"; then
    rm -f "$P/part-offset.txt"
    return 1
  fi
  echo "PGATE-OK $PART at $offset"
}
