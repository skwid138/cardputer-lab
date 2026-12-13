#!/usr/bin/env bats
# app-link-check.sh, and every published recipe's reconstruction from its pinned commits.
#
# The synthetic tests always run. The others need the recipes' base and patch commits: set MC_FORK_REPO to a
# repository that holds them (a clone of the fork with upstream fetched, or a bare repository fetched by commit id,
# as CI does). Without it they skip, unless REQUIRE_MC_FORK_REPO=1 (CI), which makes them fail instead.
# Needs bats >= 1.5, git >= 2.45, jq, perl and a C++17 compiler with AddressSanitizer and UBSan.

bats_require_minimum_version 1.5.0

setup() {
  CHECK="$BATS_TEST_DIRNAME/../app-link-check.sh"
  BUILD="$BATS_TEST_DIRNAME/../mc-test-build.sh"
  RECIPES="$BATS_TEST_DIRNAME/../recipes"
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
}

# The source tar each published recipe's --integrate writes (README.md). A new recipe needs an entry.
recorded_tar() {
  case "$1" in
    combined | combined-opt) echo 31c5de0bb83004cb830fad995f402091e651b72bba947c923dddce3a41c9e4e3 ;;
    combined-opt-2) echo a49fcfeab387916ecca715152a9c85aa758643a4db3a22ff7ed3490dc6ca7831 ;;
    combined-opt-82) echo 398a2ff9f69f1502c62e61106e385b218ab283915868448dc61efaaf03458f8c ;;
    *) return 1 ;;
  esac
}

need_fork() {
  if [ -n "${MC_FORK_REPO-}" ]; then return 0; fi
  if [ "${REQUIRE_MC_FORK_REPO-}" = 1 ]; then
    echo "MC_FORK_REPO is not set, and REQUIRE_MC_FORK_REPO=1" >&2
    return 1
  fi
  skip "set MC_FORK_REPO to a repository holding the recipes' commits"
}

# integrated NAME: the recipe's --integrate tar, made once per test file.
integrated() {
  local tar="$BATS_FILE_TMPDIR/$1.tar"
  if [ ! -f "$tar" ]; then
    "$BUILD" --recipe "$RECIPES/$1.json" --repo "$MC_FORK_REPO" --integrate "$tar" >"$BATS_FILE_TMPDIR/$1.json" ||
      return 1
  fi
  echo "$tar"
}

# A synthetic tree: main.cpp from stdin, and empty stand-ins for the two wrappers' headers (the static checks
# never read them).
synthetic_tree() {
  T="$BATS_TEST_TMPDIR/tree"
  mkdir -p "$T/src"
  cat >"$T/src/main.cpp"
  : >"$T/src/companion_gate.h"
  : >"$T/src/sent_msgs.h"
}

COMPOSED_MAIN='class RadioGateSerial : public BaseSerialInterface {
public:
};
static RadioGateSerial gate(interface_manager);
static void appSent(const AppSend& s) { client.onAppSend(s); }
static AppSendTap<BaseSerialInterface> app_link(gate, appSent);
void setup() {
  the_mesh.startInterface(app_link);
}'

failed_check() { jq -r '[.checks[] | select(.passed | not) | .name] | join(",")' <<<"$output"; }

# ---------------------------------------------------------------- command line and static checks (synthetic)

@test "--help prints the usage on stdout and exits 0" {
  run --separate-stderr "$CHECK" --help
  [ "$status" -eq 0 ]
  [[ "$output" == Usage:* ]]
  [ -z "$stderr" ]
}

@test "usage errors exit 2" {
  run "$CHECK"
  [ "$status" -eq 2 ]
  run "$CHECK" --tree "$BATS_TEST_TMPDIR" --source "$BATS_TEST_TMPDIR/x.tar"
  [ "$status" -eq 2 ]
  run "$CHECK" --tree "$BATS_TEST_TMPDIR/missing"
  [ "$status" -eq 2 ]
  run "$CHECK" --tree
  [ "$status" -eq 2 ]
  run "$CHECK" --bogus
  [ "$status" -eq 2 ]
}

@test "a tree without both wrappers is not applicable" {
  synthetic_tree <<<"$COMPOSED_MAIN"
  rm "$T/src/sent_msgs.h"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 0 ]
  [ "$(jq -r .applicable <<<"$output")" = false ]
  [ "$(jq -r .has_gate <<<"$output")" = true ]
  [ "$(jq -r .has_tap <<<"$output")" = false ]
  [ "$(jq -r .version <<<"$output")" = 1 ]
}

@test "the static checks refuse an engine started on anything but app_link" {
  synthetic_tree <<<"${COMPOSED_MAIN/startInterface(app_link)/startInterface(interface_manager)}"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "engine started on app_link,engine not started on interface_manager" ]
  # nothing was compiled
  [ "$(jq '[.checks[] | select(.name == "composition compiles")] | length' <<<"$output")" -eq 0 ]
  synthetic_tree <<<"$COMPOSED_MAIN
void other() { the_mesh.startInterface(app_link); }"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "engine started on app_link" ]
}

@test "the static checks refuse two app_link definitions and a missing or doubled wrapper" {
  synthetic_tree <<<"${COMPOSED_MAIN/static RadioGateSerial gate(/static RadioGateSerial app_link(}"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "app_link defined once" ]
  synthetic_tree <<<"${COMPOSED_MAIN/static AppSendTap<BaseSerialInterface> app_link(gate, appSent);/}"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "tap instance,app_link defined once" ]
  synthetic_tree <<<"$COMPOSED_MAIN
static RadioGateSerial gate2(interface_manager);"
  run --separate-stderr "$CHECK" --tree "$T"
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "gate instance" ]
}

# ---------------------------------------------------------------- the published recipes (pinned commits)

@test "every published recipe reconstructs its tree and recorded source tar" {
  need_fork
  n=0
  for r in "$RECIPES"/*.json; do
    name=$(basename "$r" .json)
    want=$(recorded_tar "$name")
    tar=$(integrated "$name")
    [ "$(jq -r .tar_sha256 "$BATS_FILE_TMPDIR/$name.json")" = "$want" ]
    [ "$(shasum -a 256 "$tar" | cut -d' ' -f1)" = "$want" ]
    n=$((n + 1))
  done
  [ "$n" -ge 4 ]
}

@test "the composition holds in every integrated tree that has both wrappers" {
  need_fork
  applicable=""
  for r in "$RECIPES"/*.json; do
    name=$(basename "$r" .json)
    tar=$(integrated "$name")
    run --separate-stderr "$CHECK" --source "$tar"
    [ "$status" -eq 0 ]
    if [ "$(jq -r .applicable <<<"$output")" = true ]; then
      [ "$(jq -r .passed <<<"$output")" = true ]
      applicable="$applicable $name"
    fi
  done
  # Not vacuous: the integration candidate has both wrappers. The deployed recipes have neither, and the #82
  # candidate (combined-opt-82) only the tap.
  [ "$applicable" = " combined-opt-2" ]
}

# mutant PERL-SUBSTITUTION: the integration candidate's tree with main.cpp changed by the substitution, which must
# change it. Then the check runs on it.
mutant() {
  need_fork
  local tar
  tar=$(integrated combined-opt-2)
  M="$BATS_TEST_TMPDIR/mutant"
  mkdir -p "$M"
  tar -xf "$tar" -C "$M"
  cp "$M/src/main.cpp" "$BATS_TEST_TMPDIR/main.orig"
  perl -0pi -e "$1" "$M/src/main.cpp"
  if cmp -s "$M/src/main.cpp" "$BATS_TEST_TMPDIR/main.orig"; then
    echo "the mutant left main.cpp unchanged" >&2
    return 1
  fi
  run --separate-stderr "$CHECK" --tree "$M"
}

@test "mutant: the tap wraps interface_manager, bypassing the gate" {
  mutant 's/app_link\(gate, appSent\)/app_link(interface_manager, appSent)/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "composition behaves" ]
}

@test "mutant: reversed nesting (the gate outside the tap, the engine on the gate)" {
  mutant 's/^static RadioGateSerial gate\(interface_manager\);\n//m; s/^(static AppSendTap<BaseSerialInterface> app_link)\(gate, appSent\);$/$1(interface_manager, appSent);\nstatic RadioGateSerial gate(app_link);/m; s/startInterface\(app_link\)/startInterface(gate)/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "engine started on app_link" ]
}

@test "mutant: the engine started on interface_manager" {
  mutant 's/startInterface\(app_link\)/startInterface(interface_manager)/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "engine started on app_link,engine not started on interface_manager" ]
}

@test "mutant: the tap dropped (fork PR #4's own wiring)" {
  mutant 's/^static void appSent\(.*\n//m; s/^static AppSendTap<BaseSerialInterface> app_link\(.*\n//m; s/^static RadioGateSerial gate\(/static RadioGateSerial app_link(/m'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "appSent,tap instance" ]
}

@test "mutant: both wrappers named app_link (the plain merge)" {
  mutant 's/^static RadioGateSerial gate\(/static RadioGateSerial app_link(/m; s/app_link\(gate, appSent\)/app_link(interface_manager, appSent)/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "app_link defined once" ]
}

@test "mutant: the gate ignores the radio state" {
  mutant 's/gateRecvFrame\(link, radio_status\.ready\(\), dest\)/gateRecvFrame(link, true, dest)/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "composition behaves" ]
}

@test "mutant: appSent does not reach the chat client" {
  mutant 's/\{ client\.onAppSend\(s\); \}/{ (void)s; }/'
  [ "$status" -eq 1 ]
  [ "$(failed_check)" = "composition behaves" ]
}
