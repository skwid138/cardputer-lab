#!/usr/bin/env bash
# app-link-check.sh: the phone app's link in a meshcore_cardputer tree that has both the radio gate (fork PR #4,
# src/companion_gate.h) and the app-send tap (fork PR #5, src/sent_msgs.h). Both wrap the engine's link to the app,
# so an integration must nest them; the lab's composition is the gate inside the tap, the engine on the tap
# (README.md, "Integration candidate"). Read-only: the tree is only read, and everything built goes to a temporary
# directory.
#
# 1. Static checks on src/main.cpp: one RadioGateSerial class and instance, one appSent(), one app_link, which is
#    the AppSendTap, and one startInterface() call, on app_link.
# 2. The composition on the host: those declarations, copied verbatim from main.cpp, compiled with the tree's own
#    companion_gate.cpp and sent_msgs.cpp and app-link-check.cpp's fakes, then run.
set -uo pipefail

usage() {
  cat <<'EOF'
Usage: app-link-check.sh --source TAR
       app-link-check.sh --tree DIR

Checks how a meshcore_cardputer tree's src/main.cpp nests the radio gate (src/companion_gate.h, fork PR #4) and
the app-send tap (src/sent_msgs.h, fork PR #5), then runs that composition on the host with the tree's own gate
and tap. A tree without both files is not applicable.

Options:
  -h, --help     Show this help.
  --source TAR   The tree as a tar file (git archive), e.g. from mc-test-build.sh --integrate.
  --tree DIR     The tree as a directory.

Environment:
  CXX            The host C++ compiler (default: c++). It needs C++17, AddressSanitizer and UBSan.

Output: a JSON summary on stdout ("version": 1) with "applicable", "passed" and each check; compiler and test
output on stderr when a check fails.
Exit codes: 0 passed, or not applicable; 1 a check failed; 2 usage error; 3 a command (jq, tar, the compiler) is
missing.
EOF
}

die() {
  echo "error: $1" >&2
  exit 1
}
die_usage() {
  echo "usage: $1" >&2
  exit 2
}
die_missing() {
  echo "missing: $1" >&2
  exit 3
}

src="" tree=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    --source | --tree)
      [ $# -ge 2 ] || die_usage "$1 needs a value"
      case "$1" in
        --source) src="$2" ;;
        --tree) tree="$2" ;;
      esac
      shift 2
      ;;
    *) die_usage "unknown argument: $1 (see --help)" ;;
  esac
done
if [ -n "$src" ] && [ -n "$tree" ]; then die_usage "give --source or --tree, not both"; fi
if [ -z "$src" ] && [ -z "$tree" ]; then die_usage "give --source TAR or --tree DIR"; fi
if [ -n "$src" ] && [ ! -f "$src" ]; then die_usage "no source tar: $src"; fi
if [ -n "$tree" ] && [ ! -d "$tree" ]; then die_usage "no tree directory: $tree"; fi

cxx="${CXX:-c++}"
command -v jq >/dev/null 2>&1 || die_missing "command jq"
if [ -n "$src" ]; then command -v tar >/dev/null 2>&1 || die_missing "command tar"; fi
here="$(cd "$(dirname "$0")" && pwd)" || die "cannot resolve the script directory"
harness="$here/app-link-check.cpp"
[ -f "$harness" ] || die "the host half is missing: $harness"

stage=$(mktemp -d "${TMPDIR:-/tmp}/app-link-check.XXXXXX") || die "cannot create a temporary directory"
trap 'rm -rf "$stage"' EXIT
if [ -n "$src" ]; then
  mkdir "$stage/tree" && tar -xf "$src" -C "$stage/tree" || die "cannot unpack $src"
  tree="$stage/tree"
fi
main="$tree/src/main.cpp"

checks="$stage/checks.jsonl"
: >"$checks"
# record NAME PASSED DETAIL
record() {
  jq -nc --arg n "$1" --argjson p "$2" --arg d "$3" '{name: $n, passed: $p, detail: $d}' >>"$checks"
}
# finish PASSED: the summary on stdout, and the exit status.
finish() {
  jq -s --argjson ok "$1" '{version: 1, applicable: true, passed: $ok, checks: .}' "$checks"
  if [ "$1" = true ]; then exit 0; fi
  exit 1
}

if [ ! -f "$tree/src/companion_gate.h" ] || [ ! -f "$tree/src/sent_msgs.h" ]; then
  jq -n --argjson gate "$([ -f "$tree/src/companion_gate.h" ] && echo true || echo false)" \
    --argjson tap "$([ -f "$tree/src/sent_msgs.h" ] && echo true || echo false)" \
    '{version: 1, applicable: false, passed: null, has_gate: $gate, has_tap: $tap, checks: []}'
  exit 0
fi
[ -f "$main" ] || {
  record "main.cpp" false "no src/main.cpp"
  finish false
}

# ---------------------------------------------------------------- static checks on main.cpp

GATE_CLASS='^class RadioGateSerial : public BaseSerialInterface \{$'
GATE_DECL='^static RadioGateSerial [A-Za-z_][A-Za-z0-9_]*\(.*\);$'
APP_SENT='^static void appSent\(const AppSend& s\) \{.*\}$'
TAP_DECL='^static AppSendTap<BaseSerialInterface> app_link\(.*\);$'
APP_LINK_DEF='^static [A-Za-z_][A-Za-z0-9_<>:]* app_link\('
START_ON_TAP='^[[:space:]]*the_mesh\.startInterface\(app_link\);'

count() { grep -cE "$1" "$main"; }
# expect_one NAME REGEX WHAT
static_ok=true
expect_one() {
  local n
  n=$(count "$2")
  if [ "$n" -eq 1 ]; then
    record "$1" true ""
  else
    record "$1" false "$3: found $n, expected exactly 1"
    static_ok=false
  fi
}
expect_one "gate class" "$GATE_CLASS" "class RadioGateSerial : public BaseSerialInterface"
expect_one "gate instance" "$GATE_DECL" "a one-line 'static RadioGateSerial <name>(...);'"
expect_one "appSent" "$APP_SENT" "a one-line 'static void appSent(const AppSend& s) { ... }'"
expect_one "tap instance" "$TAP_DECL" "a one-line 'static AppSendTap<BaseSerialInterface> app_link(...);'"
expect_one "app_link defined once" "$APP_LINK_DEF" "definitions of app_link"
starts=$(grep -E 'startInterface\(' "$main" | sed 's/^[[:space:]]*//')
n_starts=$(count 'startInterface\(')
if [ "$n_starts" -eq 1 ] && [ "$(count "$START_ON_TAP")" -eq 1 ]; then
  record "engine started on app_link" true ""
else
  record "engine started on app_link" false "startInterface() calls: ${starts:-none}; expected exactly one, the_mesh.startInterface(app_link)"
  static_ok=false
fi
# Not a pipe into grep -q: under pipefail, grep -q's early exit can fail the pipe and hide a match (SC2337).
if grep -q 'interface_manager' <<<"$starts"; then
  record "engine not started on interface_manager" false "a startInterface() call passes interface_manager"
  static_ok=false
else
  record "engine not started on interface_manager" true ""
fi
[ "$static_ok" = true ] || finish false

# ---------------------------------------------------------------- the composition on the host

command -v "$cxx" >/dev/null 2>&1 || die_missing "a C++ compiler ($cxx; set CXX)"
mkdir "$stage/inc" || die "cannot create $stage/inc"
# The class block and the three declarations, verbatim and in main.cpp's order. The patterns go through the
# environment: awk -v would interpret their backslashes.
GC="$GATE_CLASS" GD="$GATE_DECL" AS="$APP_SENT" TD="$TAP_DECL" awk '
  $0 ~ ENVIRON["GC"] { block = 1 }
  block { print; if ($0 ~ /^};$/) block = 0; next }
  $0 ~ ENVIRON["GD"] || $0 ~ ENVIRON["AS"] || $0 ~ ENVIRON["TD"] { print }
' "$main" >"$stage/inc/app-link-extract.inc" || die "cannot extract the composition from $main"

if "$cxx" -std=c++17 -Wall -Wextra -O1 -fsanitize=address,undefined -fno-sanitize-recover=all \
  -I "$stage/inc" -I "$tree/src" -o "$stage/app-link-check" \
  "$harness" "$tree/src/sent_msgs.cpp" "$tree/src/companion_gate.cpp" >"$stage/compile.log" 2>&1; then
  record "composition compiles" true ""
else
  cat "$stage/compile.log" >&2
  record "composition compiles" false "$(grep -m1 'error' "$stage/compile.log" | sed "s|$stage/||g" || echo "the compiler failed")"
  finish false
fi
if "$stage/app-link-check" >"$stage/run.log" 2>&1; then
  record "composition behaves" true "$(tail -1 "$stage/run.log")"
  finish true
fi
cat "$stage/run.log" >&2
record "composition behaves" false "$(grep '^FAIL' "$stage/run.log" | head -3 | tr '\n' ';' | sed 's/;$//')"
finish false
