#!/usr/bin/env bash
# mc-test-build.sh: offline PlatformIO build of one exported meshcore_cardputer source tree, for the
# MeshCore hardware test builds (issue #51). See README.md in this folder for the recipe format,
# the results and the reproduction commands.
#
# Modes:
# - Recipe build (--recipe, owner decisions C1-C3): a deployment candidate. A recipe
#   (recipes/*.json) pins the source tree, toolchain and flags. The recipe and source tar are
#   snapshotted first and only the snapshots are used. The tar must be the recipe's git tree and
#   the cache must match the pins, both checked before building. FW_VERSION is stamped as
#   <version_base>+<first 8 hex digits of the recipe digest>; app-facing identifiers stay as they
#   are. The image must pass cardlab's slot plan for Launcher's meshco slot.
# - --describe: the recipe digest and version. --integrate: rebuild the recipe's source tree from
#   a clone's commits and the tracked conflict resolution (resolutions/), as a git archive tar.
# - Legacy build (--epoch, --flags): the earlier #54 builds, unchanged so they stay reproducible.
#   Experimental: none of the recipe, tree, pin, image or slot checks; never a deployment candidate.
#
# Why each input is pinned:
# - The tree is unpacked to WORK/tree, and that absolute path is the build path. Without
#   -ffile-prefix-map it reaches the ELF's DWARF and so the image's embedded ELF SHA-256.
# - SOURCE_DATE_EPOCH: RadioLib embeds __DATE__ __TIME__, which GCC takes from it.
# - Packages come from the lab's cached PlatformIO core and libraries from the seeded libdeps.
#   The HTTP(S) proxy variables point at a dead local port, so ordinary proxy-respecting
#   downloads by PlatformIO fail. That is not network isolation: a tool that ignores the
#   proxy variables could still reach the network.
set -uo pipefail

LEGACY_ENV=cardputer_adv_lora1262
SLOT_BYTES=$((0x170000)) # Launcher's meshco app partition (legacy summary)
SLOT_LABEL=meshco        # the deployment target; its geometry comes from the manifest's layout
RECIPE_FORMAT=cardputer-lab/meshcore-build-recipe/1
# Every recipe must pin these. PlatformIO lists the packages a build uses in its log (PACKAGES:),
# except SCons, which runs the build: tool-scons is checked only through its cached package.json.
ESSENTIAL_PACKAGES="framework-arduinoespressif32 toolchain-xtensa-esp32s3 tool-esptoolpy tool-scons"
UNLISTED_PACKAGES="tool-scons"

usage() {
  cat <<'EOF'
Usage: mc-test-build.sh --recipe FILE --source TAR --work DIR --out DIR [--repo DIR]
       mc-test-build.sh --recipe FILE --describe [--repo DIR]
       mc-test-build.sh --recipe FILE --repo DIR --integrate TAR [--resolution PATCH]
       mc-test-build.sh --source TAR --epoch SECONDS --work DIR --out DIR [--flags STRING]

Builds a meshcore_cardputer source tree exported with `git archive` (TAR), offline, from the lab's
cached PlatformIO packages and seeded libraries.

Recipe builds (--recipe) with --repo are deployment candidates. The recipe and TAR are copied first, and only
those snapshots are read, unpacked and recorded. Before building, the script checks that the TAR
is the recipe's git tree, that the cache matches the recipe's pins (only regular files and
directories in the seeded libraries) and that version_base extends the tree's own FW_VERSION. It
stamps FW_VERSION as <version_base>+<first 8 hex digits of the recipe digest>; the recipe digest
is the SHA-256 of `jq -jSc .` of the recipe. After building, it checks that:
  - the log reports the pinned platform and every pinned package (except tool-scons);
  - cardlab's slot plan passes for the manifest layout's meshco slot: one valid ESP32-S3 app
    image (segments, checksum, appended SHA-256, app description, no trailing bytes) that fits
    the slot, with an erase range inside it;
  - the stamp is in the image and the app-reported FIRMWARE_VERSION is unchanged;
  - neither the source tree nor the snapshots changed during the build.

Legacy builds (--epoch) reproduce the earlier experimental builds unchanged. They make none of
these checks and are never deployment candidates.

Options:
  -h, --help         Show this help.
  --recipe FILE      A build recipe (see README.md, "Recipe format").
  --describe         With --recipe: print the recipe digest and firmware version; build nothing.
  --repo DIR         With --recipe: a clone that holds the base and patch commits. Checks each
                     commit's tree, that each patch descends from the base, and that no patch
                     contains another, then reconstructs the recipe's tree from them and the
                     conflict resolution, as --integrate does. Read-only. A recipe build is a
                     deployment candidate only with --repo.
  --integrate TAR    With --recipe and --repo: merge the patches onto the base in order (git
                     merge-tree, objects read from the clone), apply the tracked resolution to
                     the conflicted files, check the result is the recipe's tree, and write it
                     to the new file TAR (git archive, mtime = the recipe's epoch).
  --resolution FILE  With --repo: the conflict resolution (default:
                     resolutions/<source.tree>.patch next to this script).
  --source TAR       The source tree as a tar file (git archive).
  --epoch N          Legacy builds: SOURCE_DATE_EPOCH, in seconds.
  --work DIR         Absolute path of a new or empty directory. The input snapshots go to
                     DIR/inputs; the tree is unpacked to DIR/tree, which is the build path.
  --out DIR          Absolute path of a new directory for firmware.bin, firmware.elf,
                     firmware.map, bootloader.bin, partitions.bin, build.log, build-info.json
                     and SHA256SUMS. Recipe builds add recipe.json, recipe.canonical.json,
                     source.tar and slot-plan.json.
  --flags STRING     Legacy builds: extra build flags (PLATFORMIO_BUILD_FLAGS). In both modes the
                     tokens @TREE@ (DIR/tree) and @FW@ (the cached framework-arduinoespressif32
                     directory) are resolved.

Environment:
  LAB_CACHE       The lab's cache directory (default: <repository>/.cache). It must hold
                  pio-core/penv (PlatformIO Core), pio-core-meshcore (PLATFORMIO_CORE_DIR) and
                  build/meshcore-fork/seed-libdeps.
  CARDLAB_PYTHON  A Python >= 3.12 to run cardlab from source (default: uv's Python 3.12).
  CARDLAB_SRC     cardlab's source directory (default: <repository>/tools/cardlab/src).
  LAB_MANIFEST    The firmware manifest with the Launcher layout (default:
                  <repository>/manifests/firmware.toml).

Output: a JSON summary on stdout ("version": 1); progress and errors on stderr.
Exit codes: 0 built, described or integrated; 1 a check, the integration or the build failed;
2 usage error or invalid recipe; 3 a cached input or command is missing, an unsupported entry is
in the seeded libraries, or the cache does not match the recipe's pins.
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
sha256() { shasum -a 256 "$1" | cut -d' ' -f1; }

# ---------------------------------------------------------------- recipe

# One line per problem, nothing for a valid recipe. Only objects, arrays and printable-ASCII
# strings are allowed, so `jq -jSc .` is a canonical form that no jq version changes.
RECIPE_CHECK=$(
  cat <<'EOF'
def hex($n): type == "string" and test("^[0-9a-f]{\($n)}$");
def text: type == "string" and length > 0;
def name_like: type == "string" and test("^[a-z0-9][a-z0-9._-]*$");
def check($where; cond; $msg): if cond then empty else "\($where) \($msg)" end;
def exact_keys($where; $want):
  if type != "object" then "\($where) must be an object"
  else ((keys - $want) | select(length > 0) | "\($where) has unknown keys: \(join(", "))"),
       (($want - keys) | select(length > 0) | "\($where) is missing: \(join(", "))")
  end;
if type != "object" then "the recipe must be a JSON object" else
  ([.. | scalars | select(type != "string")] | select(length > 0)
    | "values must be strings (no numbers, booleans or null)"),
  ([.. | strings | select(test("^[ -~]*$") | not)] | select(length > 0)
    | "strings must be printable ASCII"),
  exact_keys("the recipe"; ["build", "format", "name", "pins", "source", "version_base"]),
  check("format"; .format == $fmt; "must be \($fmt)"),
  check("name"; .name | type == "string" and test("^[a-z0-9][a-z0-9.-]*$");
    "must be lower-case letters, digits, dots and dashes"),
  check("version_base"; .version_base | type == "string" and
    test("^(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)-[0-9A-Za-z-]+(\\.[0-9A-Za-z-]+)*$");
    "must be a SemVer pre-release without build metadata, such as 0.5.0-lab.1"),
  (.source | exact_keys("source"; ["base", "conflicts_resolved", "patches", "tree"])),
  (.source.base | exact_keys("source.base"; ["commit", "repository", "tree"])),
  check("source.base.commit"; .source.base.commit | hex(40); "must be a 40-hex commit id"),
  check("source.base.tree"; .source.base.tree | hex(40); "must be a 40-hex tree id"),
  check("source.base.repository"; .source.base.repository | text; "must be a URL"),
  check("source.patches"; .source.patches | type == "array"; "must be an array"),
  (.source.patches | arrays | to_entries[] | .key as $i | .value |
    exact_keys("source.patches[\($i)]"; ["branch", "commit", "name", "repository", "tree"]),
    check("source.patches[\($i)].commit"; .commit | hex(40); "must be a 40-hex commit id"),
    check("source.patches[\($i)].tree"; .tree | hex(40); "must be a 40-hex tree id"),
    check("source.patches[\($i)]"; (.name | text) and (.repository | text) and (.branch | text);
      "needs a name, repository and branch")),
  check("source.conflicts_resolved"; .source.conflicts_resolved | type == "array" and all(.[]; text);
    "must be an array of paths"),
  check("source.tree"; .source.tree | hex(40); "must be a 40-hex tree id"),
  (.build | exact_keys("build"; ["env", "flags", "source_date_epoch"])),
  check("build.env"; .build.env | type == "string" and test("^[A-Za-z0-9_]+$");
    "must be a PlatformIO environment name"),
  check("build.source_date_epoch"; .build.source_date_epoch | type == "string" and test("^[0-9]+$");
    "must be whole seconds, as a string"),
  check("build.flags"; .build.flags | type == "array" and all(.[]; type == "string");
    "must be an array of strings"),
  (.build.flags | arrays | .[] | strings
    | select(test("FW_VERSION|FIRMWARE_VERSION|FIRMWARE_VER_CODE|FIRMWARE_BUILD_DATE"))
    | "build.flags must not set version identifiers (\(.)): the script stamps FW_VERSION, the others reach the phone app"),
  (.pins | exact_keys("pins"; ["libdeps_sha256", "packages", "platform", "platformio_core"])),
  check("pins.platformio_core"; .pins.platformio_core | text; "must be a version"),
  (.pins.platform | exact_keys("pins.platform"; ["name", "version"])),
  check("pins.platform"; (.pins.platform.name | name_like) and (.pins.platform.version | text);
    "needs a package name and a version"),
  check("pins.packages"; .pins.packages | type == "object" and length > 0 and
    all(keys[]; name_like) and all(.[]; text); "must map package names to versions"),
  (.pins.packages | objects | ($essential | split(" ")) - keys | select(length > 0)
    | "pins.packages must pin the essential packages; missing: \(join(", "))"),
  check("pins.libdeps_sha256"; .pins.libdeps_sha256 | hex(64); "must be a SHA-256")
end
EOF
)

validate_recipe() {
  local problems
  jq -e . "$1" >/dev/null 2>&1 || die_usage "the recipe is not valid JSON: $recipe"
  problems=$(jq -r --arg fmt "$RECIPE_FORMAT" --arg essential "$ESSENTIAL_PACKAGES" "$RECIPE_CHECK" "$1" 2>&1) ||
    die_usage "the recipe has the wrong shape: $recipe ($problems)"
  if [ -n "$problems" ]; then
    printf '%s\n' "$problems" >&2
    die_usage "invalid recipe: $recipe"
  fi
}

# gitc: git without the caller's configuration or repository overrides, so neither a global or
# system config, nor `git -c` values or GIT_DIR-style variables inherited from the caller, can
# change a tree id, a merge or an archive.
gitc() {
  env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE \
    -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_ATTR_SOURCE -u GIT_NAMESPACE \
    -u GIT_COMMON_DIR GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git "$@"
}

# check_commit REPO COMMIT TREE LABEL
check_commit() {
  local got
  if [ "$(gitc -C "$1" cat-file -t "$2" 2>/dev/null)" != commit ]; then
    echo "error: $4: commit $2 is not in $1" >&2
    return 1
  fi
  got=$(gitc -C "$1" rev-parse --verify -q "$2^{tree}")
  if [ "$got" != "$3" ]; then
    echo "error: $4: commit $2 has tree $got; the recipe says $3" >&2
    return 1
  fi
}

# verify_inputs REPO RECIPE: the base and every patch are in REPO with the recipe's trees; every
# patch descends from the base and none contains another (independent contributions, C1).
verify_inputs() {
  local repo="$1" r="$2" base n i j c t pc
  [ -d "$repo" ] || die_usage "--repo is not a directory: $repo"
  gitc -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || die_usage "--repo is not a git repository: $repo"
  base=$(jq -r .source.base.commit "$r")
  check_commit "$repo" "$base" "$(jq -r .source.base.tree "$r")" "the base" || return 1
  n=$(jq '.source.patches | length' "$r")
  i=0
  while [ "$i" -lt "$n" ]; do
    c=$(jq -r ".source.patches[$i].commit" "$r")
    t=$(jq -r ".source.patches[$i].tree" "$r")
    check_commit "$repo" "$c" "$t" "patch $((i + 1))" || return 1
    if ! gitc -C "$repo" merge-base --is-ancestor "$base" "$c" 2>/dev/null; then
      echo "error: patch $((i + 1)) ($c) does not descend from the base $base" >&2
      return 1
    fi
    j=0
    while [ "$j" -lt "$i" ]; do
      pc=$(jq -r ".source.patches[$j].commit" "$r")
      if gitc -C "$repo" merge-base --is-ancestor "$pc" "$c" 2>/dev/null ||
        gitc -C "$repo" merge-base --is-ancestor "$c" "$pc" 2>/dev/null; then
        echo "error: patches $((j + 1)) and $((i + 1)) are stacked, not independent" >&2
        return 1
      fi
      j=$((j + 1))
    done
    i=$((i + 1))
  done
}

# tree_id DIR GITDIR [PATHSPEC...]: the git tree id of DIR's contents, from a throwaway repository
# outside DIR (gitc: no configuration of the caller's can change the result).
tree_id() {
  local d="$1" gd="$2"
  shift 2
  gitc init -q --bare "$gd" >/dev/null 2>&1 || return 1
  gitc -C "$d" --git-dir="$gd" --work-tree="$d" -c core.autocrlf=false -c core.fileMode=true \
    -c core.symlinks=true -c core.ignorecase=false -c core.excludesFile=/dev/null \
    add -A -f -- . "$@" >/dev/null 2>&1 || return 1
  gitc --git-dir="$gd" write-tree
}

# libdeps_digest DIR [FIND-TEST...]: the documented manifest digest of the seeded libraries (README,
# "Seeded libraries"): the paths and contents of the regular files, except .DS_Store.
# check_seed_entries refuses anything else. Extra find tests narrow it (after the build).
libdeps_digest() {
  local d="$1"
  shift
  (cd "$d" && find . -type f ! -name .DS_Store "$@" -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 |
    shasum -a 256 | cut -d' ' -f1)
}

# unsupported_entry DIR: the first entry below DIR that is neither a regular file nor a directory.
# The manifest digest covers regular files only, so a symlink or special file there would reach the
# build without being covered.
unsupported_entry() {
  find "$1" ! -type f ! -type d -print 2>/dev/null | head -1
}

# check_seed_entries DIR: the cached seed holds only regular files and directories.
check_seed_entries() {
  local bad
  bad=$(unsupported_entry "$1")
  [ -z "$bad" ] || die_missing "a supported seeded library set: $bad is neither a regular file nor a directory (symlinks and special files are not supported)"
}

# check_copy_entries WHEN: the seeded library copy the build consumes holds only regular files and
# directories (R61.8); run on the copy before and after compilation.
check_copy_entries() {
  local bad
  bad=$(unsupported_entry "$libdeps")
  [ -z "$bad" ] || die "the seeded library copy holds ${bad#"$libdeps"/} $1, which is neither a regular file nor a directory"
}

# check_pins RECIPE: the cached PlatformIO Core, platform, packages and libraries are the pinned ones.
check_pins() {
  local r="$1" want got pname name
  want=$(jq -r .pins.platformio_core "$r")
  got=$(pio_cmd --version 2>/dev/null | sed -n 's/.*version //p')
  [ "$got" = "$want" ] || die_missing "PlatformIO Core $want (found ${got:-none})"
  pname=$(jq -r .pins.platform.name "$r")
  want=$(jq -r .pins.platform.version "$r")
  got=$(jq -r '.version // empty' "$core/platforms/$pname/platform.json" 2>/dev/null)
  [ "$got" = "$want" ] || die_missing "platform $pname $want (found ${got:-none})"
  while IFS=$'\t' read -r name want; do
    got=$(jq -r '.version // empty' "$core/packages/$name/package.json" 2>/dev/null)
    [ "$got" = "$want" ] || die_missing "package $name $want (found ${got:-none})"
  done < <(jq -r '.pins.packages | to_entries[] | "\(.key)\t\(.value)"' "$r")
  check_seed_entries "$seed"
  want=$(jq -r .pins.libdeps_sha256 "$r")
  got=$(libdeps_digest "$seed")
  [ "$got" = "$want" ] || die_missing "seeded libraries with manifest digest $want (found ${got:-none})"
}

# check_log_pins LOG RECIPE: the build reports the pinned platform, every package in its PACKAGES
# block is pinned at that version, and every pinned package except the unlisted ones is in it.
check_log_pins() {
  local want line name ver reported=" " n=0
  want=$(jq -r .pins.platform.version "$2")
  line=$(grep -m1 '^PLATFORM: ' "$1")
  case "$line" in
    *"($want)"*) ;;
    *) die "the build used another platform (${line:-none reported}); the recipe pins $want" ;;
  esac
  while read -r name ver; do
    n=$((n + 1))
    want=$(jq -r --arg n "$name" '.pins.packages[$n] // empty' "$2")
    [ "$want" = "$ver" ] || die "the build used $name $ver; the recipe pins ${want:-nothing}"
    reported="$reported$name "
  done < <(awk '/^PACKAGES:/ { block = 1; next } block && /^ - / { print; next } block { exit }' "$1" |
    sed -n 's/^ - \([^ ]*\) @ \([^ ]*\).*/\1 \2/p')
  [ "$n" -gt 0 ] || die "the build log lists no packages, so the pins cannot be checked"
  for name in $(jq -r '.pins.packages | keys[]' "$2"); do
    case " $UNLISTED_PACKAGES " in *" $name "*) continue ;; esac
    case "$reported" in
      *" $name "*) ;;
      *) die "the build log does not report the pinned package $name" ;;
    esac
  done
}

# count_strings BIN GREP-OPTION TEXT: NUL-separated strings in BIN that contain (-F) or are (-xF)
# TEXT. A text search, not a parse: cardlab checks the image's structure.
count_strings() {
  LC_ALL=C tr '\0' '\n' <"$1" | LC_ALL=C grep -a -c "$2" -- "$3"
}

# check_stamp BIN VERSION TREE-FW-VERSION APP-VERSION. The splash string is a compile-time
# concatenation, "MeshCore Cardputer v" FW_VERSION (src/ui.cpp), so it shows which value won.
check_stamp() {
  local n
  n=$(count_strings "$1" -F "MeshCore Cardputer v$2")
  [ "${n:-0}" -gt 0 ] || die "firmware.bin does not contain the stamped version $2 (splash string)"
  n=$(count_strings "$1" -xF "MeshCore Cardputer v$3")
  [ "${n:-0}" -eq 0 ] || die "firmware.bin still contains the tree's own version $3"
  n=$(count_strings "$1" -F "$4")
  [ "${n:-0}" -gt 0 ] || die "firmware.bin lacks the app-reported version $4 (FIRMWARE_VERSION), which must be unchanged"
}

# ini_define TREE NAME: the string value of `-D NAME='"..."'` in the tree's platformio.ini.
ini_define() {
  sed -n "s/.*-D $2='\"\([^\"]*\)\"'.*/\1/p" "$1/platformio.ini" 2>/dev/null | head -1
}

# ---------------------------------------------------------------- cardlab (R61.2, R61.4)

# cardlab runs from this repository's source: it is standard-library Python, so nothing is installed
# (-B: no bytecode is written into the repository).
cardlab() {
  "${py[@]}" -I -B -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from cardlab.cli import main; raise SystemExit(main(sys.argv[1:]))' \
    "$cardlab_src" "$@"
}

# prepare_slot_check: a synthetic pre-write image with the manifest layout's partition table, for
# `cardlab slot plan`, and the target slot's geometry from that layout.
prepare_slot_check() {
  "${py[@]}" -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); import cardlab.slot' "$cardlab_src" 2>/dev/null ||
    die_missing "a Python >= 3.12 that runs cardlab from $cardlab_src (set CARDLAB_PYTHON, or install uv's Python 3.12)"
  slot_info=$("${py[@]}" -I -B "$here/synthetic-prewrite.py" "$cardlab_src" "$manifest" "$SLOT_LABEL" "$stage/prewrite.bin") ||
    die "cannot build the synthetic Launcher layout from $manifest"
  slot_subtype=$(jq -r .slot.subtype <<<"$slot_info")
  slot_offset=$(jq -r .slot.offset <<<"$slot_info")
  slot_size=$(jq -r .slot.size <<<"$slot_info")
}

# slot_check BIN SHA256: cardlab slot plan of BIN for the slot; dies naming every failed check.
slot_check() {
  local failed
  cardlab slot plan "$stage/prewrite.bin" --label "$SLOT_LABEL" --subtype "$slot_subtype" \
    --offset "$(printf '0x%x' "$slot_offset")" --size "$(printf '0x%x' "$slot_size")" \
    --artifact "$1" --artifact-sha256 "$2" >"$work/slot-plan.json" 2>"$work/slot-plan.log"
  if [ "$(jq -r '.passed // empty' "$work/slot-plan.json" 2>/dev/null)" != true ]; then
    failed=$(jq -r '[.checks[]? | select(.passed | not)
      | .name + (if .detail != "" then " (\(.detail))" else "" end)] | join(", ")' "$work/slot-plan.json" 2>/dev/null)
    die "firmware.bin fails cardlab slot plan for $SLOT_LABEL: ${failed:-no report (see $work/slot-plan.log)}"
  fi
}

# ---------------------------------------------------------------- integration (R61.3)

# integrate RECIPE REPO RESOLUTION [OUT]: rebuild the recipe's source tree. The base is merged with
# each patch in order (3-way, base as merge base). Every conflicted file must be listed in
# conflicts_resolved, takes the accumulated side's version, and gets its final content from the
# tracked resolution, which may touch only those files. The result must be the recipe's tree.
# With OUT it is also written there as a git archive tar. --integrate writes the tar; a recipe
# build or --describe with --repo runs it to establish that the recipe's tree derives from its
# commits and the resolution (R61.7).
integrate() {
  local r="$1" repo="$2" res="$3" out_tar="${4-}" objects gd base acc n i t merged rc f
  local conflicted="" listed touched want major minor
  # merge-tree takes trees (not only commits) with --merge-base from git 2.45.
  IFS=. read -r major minor _ <<<"$(git --version | sed 's/^git version //')"
  if [ "${major:-0}" -lt 2 ] || { [ "${major:-0}" -eq 2 ] && [ "${minor:-0}" -lt 45 ]; }; then
    die_missing "git 2.45 or later for --integrate (found $(git --version))"
  fi
  objects="$(gitc -C "$repo" rev-parse --path-format=absolute --git-common-dir)/objects" ||
    die "cannot find the object store of $repo"
  gd="$stage/integrate.git"
  gitc init -q --bare "$gd" >/dev/null 2>&1 || die "cannot create a scratch repository"
  # The clone's objects are read through alternates; nothing is written to the clone.
  ig() {
    env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT -u GIT_WORK_TREE -u GIT_OBJECT_DIRECTORY \
      -u GIT_ATTR_SOURCE -u GIT_NAMESPACE -u GIT_COMMON_DIR GIT_CONFIG_NOSYSTEM=1 \
      GIT_CONFIG_GLOBAL=/dev/null GIT_DIR="$gd" GIT_INDEX_FILE="$stage/integrate.index" \
      GIT_ALTERNATE_OBJECT_DIRECTORIES="$objects" git "$@"
  }
  base=$(ig rev-parse --verify -q "$(jq -r .source.base.commit "$r")^{tree}") || die "cannot read the base"
  n=$(jq '.source.patches | length' "$r")
  acc="$base"
  if [ "$n" -gt 0 ]; then acc=$(ig rev-parse --verify -q "$(jq -r '.source.patches[0].commit' "$r")^{tree}") || die "cannot read patch 1"; fi
  i=1
  while [ "$i" -lt "$n" ]; do
    t=$(ig rev-parse --verify -q "$(jq -r ".source.patches[$i].commit" "$r")^{tree}") || die "cannot read patch $((i + 1))"
    merged=$(ig merge-tree --write-tree --name-only --no-messages --merge-base="$base" "$acc" "$t")
    rc=$?
    [ "$rc" -le 1 ] || die "git merge-tree failed on patch $((i + 1)) (rc=$rc)"
    ig read-tree "$(sed -n 1p <<<"$merged")" || die "cannot read the merge of patch $((i + 1))"
    while IFS= read -r f; do
      [ -n "$f" ] || continue
      if [ "$(jq --arg f "$f" '.source.conflicts_resolved | index($f)' "$r")" = null ]; then
        die "patch $((i + 1)) conflicts in $f, which the recipe does not list in conflicts_resolved"
      fi
      if [ -n "$(ig ls-tree "$acc" -- "$f")" ]; then
        ig update-index --cacheinfo "$(ig ls-tree --format='%(objectmode)' "$acc" -- "$f"),$(ig rev-parse "$acc:$f"),$f" ||
          die "cannot take $f from the accumulated tree"
      else
        ig update-index --force-remove -- "$f" || die "cannot drop $f"
      fi
      conflicted="$conflicted$f"$'\n'
    done < <(sed -n '2,$p' <<<"$merged" | LC_ALL=C sort -u)
    acc=$(ig write-tree) || die "cannot write the merge of patch $((i + 1))"
    i=$((i + 1))
  done
  listed=$(jq -r '.source.conflicts_resolved[]' "$r" | LC_ALL=C sort -u)
  conflicted=$(printf '%s' "$conflicted" | LC_ALL=C sort -u | sed '/^$/d')
  if [ "$listed" != "$conflicted" ]; then
    die "conflicts_resolved lists [$(printf '%s' "$listed" | tr '\n' ' ')] but the patches conflict in [$(printf '%s' "$conflicted" | tr '\n' ' ')]"
  fi
  resolution_sha=""
  if [ -n "$listed" ]; then
    [ -f "$res" ] || die "no conflict resolution at $res"
    cp "$res" "$stage/resolution.patch" || die "cannot snapshot $res"
    resolution_sha=$(sha256 "$stage/resolution.patch")
    touched=$(ig apply --numstat "$stage/resolution.patch" | cut -f3 | LC_ALL=C sort -u) ||
      die "cannot read the resolution $res"
    while IFS= read -r f; do
      if [ "$(jq --arg f "$f" '.source.conflicts_resolved | index($f)' "$r")" = null ]; then
        die "the resolution touches $f, which is not in conflicts_resolved"
      fi
    done <<<"$touched"
    if ! { ig read-tree "$acc" && ig apply --cached "$stage/resolution.patch"; }; then
      die "the resolution does not apply"
    fi
    acc=$(ig write-tree) || die "cannot write the resolved tree"
  elif [ -n "$resolution" ]; then
    die "the recipe lists no conflicts, so no resolution applies"
  fi
  want=$(jq -r .source.tree "$r")
  [ "$acc" = "$want" ] || die "the integration gives tree $acc; the recipe needs $want"
  [ -n "$out_tar" ] || return 0
  # Written in the staging directory and moved, so a failure leaves no partial file behind.
  # tar.umask is git's default, stated so that no configuration can change the archive.
  ig -c tar.umask=0002 archive --format=tar --mtime=@"$(jq -r .build.source_date_epoch "$r")" "$acc" \
    >"$stage/integrated.tar" || die "cannot write the archive"
  integrated_sha=$(sha256 "$stage/integrated.tar")
  mv "$stage/integrated.tar" "$out_tar" || die "cannot write $out_tar"
  [ "$(sha256 "$out_tar")" = "$integrated_sha" ] || die "$out_tar changed while it was written"
}

# ---------------------------------------------------------------- arguments

src="" epoch="" work="" out="" flags="" flags_set=0 recipe="" repo="" describe=0
integrate_to="" resolution=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    --describe)
      describe=1
      shift
      ;;
    --source | --epoch | --work | --out | --flags | --recipe | --repo | --integrate | --resolution)
      [ $# -ge 2 ] || die_usage "$1 needs a value"
      case "$1" in
        --source) src="$2" ;;
        --epoch) epoch="$2" ;;
        --work) work="$2" ;;
        --out) out="$2" ;;
        --flags) flags="$2" flags_set=1 ;;
        --recipe) recipe="$2" ;;
        --repo) repo="$2" ;;
        --integrate) integrate_to="$2" ;;
        --resolution) resolution="$2" ;;
      esac
      shift 2
      ;;
    *) die_usage "unknown argument: $1 (see --help)" ;;
  esac
done

mode=build
if [ -n "$recipe" ]; then
  if [ -n "$epoch" ] || [ "$flags_set" = 1 ]; then
    die_usage "--epoch and --flags come from the recipe; don't pass them with --recipe"
  fi
  if [ "$describe" = 1 ]; then
    mode=describe
    if [ -n "$src$work$out$integrate_to$resolution" ]; then die_usage "--describe takes only --recipe and --repo"; fi
  elif [ -n "$integrate_to" ]; then
    mode=integrate
    [ -n "$repo" ] || die_usage "--integrate needs --repo"
    if [ -n "$src$work$out" ]; then die_usage "--integrate takes only --recipe, --repo and --resolution"; fi
    [ ! -e "$integrate_to" ] || die_usage "--integrate target already exists: $integrate_to"
  elif [ -z "$src" ] || [ -z "$work" ] || [ -z "$out" ]; then
    die_usage "--recipe needs --source, --work and --out (or --describe, or --integrate)"
  fi
  if [ -n "$resolution" ] && [ -z "$repo" ]; then die_usage "--resolution needs --repo"; fi
  if [ -n "$resolution" ] && [ ! -f "$resolution" ]; then die_usage "no resolution file: $resolution"; fi
  [ -f "$recipe" ] || die_usage "no recipe file: $recipe"
else
  if [ "$describe" = 1 ] || [ -n "$repo$integrate_to$resolution" ]; then
    die_usage "--describe, --repo, --integrate and --resolution need --recipe"
  fi
  if [ -z "$src" ] || [ -z "$epoch" ] || [ -z "$work" ] || [ -z "$out" ]; then
    die_usage "--source, --epoch, --work and --out are required"
  fi
  case "$epoch" in '' | *[!0-9]*) die_usage "--epoch must be a whole number of seconds" ;; esac
fi
if [ "$mode" = build ]; then
  case "$work" in /*) ;; *) die_usage "--work must be an absolute path" ;; esac
  case "$out" in /*) ;; *) die_usage "--out must be an absolute path" ;; esac
  [ -f "$src" ] || die_usage "no source tar: $src"
  [ ! -e "$out" ] || die_usage "--out already exists: $out"
  if [ -e "$work" ] && [ -n "$(ls -A "$work" 2>/dev/null)" ]; then
    die_usage "--work is not empty: $work"
  fi
fi

needed="tar shasum jq cp"
if [ -n "$recipe" ]; then needed="$needed git"; fi
for c in $needed; do
  command -v "$c" >/dev/null 2>&1 || die_missing "command $c"
done
here="$(cd "$(dirname "$0")" && pwd)" || die "cannot resolve the script directory"

# ---------------------------------------------------------------- input snapshots (R61.1, R54.1)

# Private by default: the outputs are test artifacts, not for publication.
umask 077
# The recipe and the source tar are copied once, here; everything after reads only the copies,
# and their digests are taken now, not from the original paths at the end.
stage=$(mktemp -d "${TMPDIR:-/tmp}/mc-test-build.XXXXXX") || die "cannot create a staging directory"
trap 'rm -rf "$stage"' EXIT
R="" recipe_sha="" src_sha=""
if [ -n "$recipe" ]; then
  cp "$recipe" "$stage/recipe.json" || die "cannot snapshot $recipe"
  R="$stage/recipe.json"
  recipe_sha=$(sha256 "$R")
fi
if [ "$mode" = build ]; then
  cp "$src" "$stage/source.tar" || die "cannot snapshot $src"
  src_sha=$(sha256 "$stage/source.tar")
fi
# The tooling of a recipe build is hashed now too, and must be unchanged at the end: bash reads
# this script as it runs, and cardlab, its layout helper and the manifest decide the slot check.
cardlab_src="${CARDLAB_SRC:-$here/../../tools/cardlab/src}"
manifest="${LAB_MANIFEST:-$here/../../manifests/firmware.toml}"
tooling_digests() {
  sha256 "$0"
  sha256 "$here/synthetic-prewrite.py"
  sha256 "$manifest"
  (cd "$cardlab_src" && find . -type f -name '*.py' -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 |
    shasum -a 256 | cut -d' ' -f1)
}
tooling_start=""
if [ -n "$recipe" ] && [ "$mode" = build ]; then
  [ -f "$cardlab_src/cardlab/slot.py" ] || die_missing "cardlab's source at $cardlab_src"
  [ -f "$manifest" ] || die_missing "the firmware manifest at $manifest"
  tooling_start=$(tooling_digests) || die "cannot hash the build tooling"
fi

# ---------------------------------------------------------------- recipe: digest, version, inputs

env_name="$LEGACY_ENV" version="" digest="" inputs_verified=false integration_verified=false
resolution_sha=""
if [ -n "$recipe" ]; then
  validate_recipe "$R"
  digest=$(jq -jSc . "$R" | shasum -a 256 | cut -d' ' -f1) || die "cannot hash the recipe"
  version_base=$(jq -r .version_base "$R")
  version="$version_base+${digest:0:8}"
  env_name=$(jq -r .build.env "$R")
  epoch=$(jq -r .build.source_date_epoch "$R")
  flags=$(jq -r '.build.flags | join(" ")' "$R")
  # Settings shows "Firmware" and "v<version>" in one 30-column row (src/ui_screens.cpp, src/ui.cpp).
  if [ "${#version}" -gt 20 ]; then
    echo "warning: v$version is longer than 21 characters; the Settings row will cut its label" >&2
  fi
  res="${resolution:-$here/resolutions/$(jq -r .source.tree "$R").patch}"
  if [ -n "$repo" ]; then
    verify_inputs "$repo" "$R" || die "the recipe's inputs do not match $repo"
    inputs_verified=true
    # The two verification levels: inputs_verified says the commits exist with their trees and
    # ancestry; integration_verified says merging them with the resolution gives the recipe's tree.
    # A build then checks its tar is that tree, so its source derives from those commits.
    if [ "$mode" != integrate ]; then
      integrate "$R" "$repo" "$res"
      integration_verified=true
    fi
  fi
  case "$mode" in
    describe)
      jq -n --arg name "$(jq -r .name "$R")" --arg d "$digest" --arg v "$version" \
        --arg t "$(jq -r .source.tree "$R")" --argjson iv "$inputs_verified" \
        --argjson rv "$integration_verified" \
        '{version: 1, recipe: $name, recipe_sha256: $d, firmware_version: $v, source_tree: $t,
          inputs_verified: $iv, integration_verified: $rv}'
      exit 0
      ;;
    integrate)
      integrate "$R" "$repo" "$res" "$integrate_to"
      jq -n --arg name "$(jq -r .name "$R")" --arg d "$digest" --arg t "$(jq -r .source.tree "$R")" \
        --argjson conflicts "$(jq -c .source.conflicts_resolved "$R")" \
        --arg res_file "$(basename "$res")" --arg res_sha "$resolution_sha" \
        --arg tar_sha "$integrated_sha" --arg git "$(git --version)" \
        '{version: 1, recipe: $name, recipe_sha256: $d, source_tree: $t, inputs_verified: true, git: $git,
          conflicts_resolved: $conflicts,
          resolution: (if $res_sha == "" then null else {file: $res_file, sha256: $res_sha} end),
          tar_sha256: $tar_sha}'
      exit 0
      ;;
  esac
fi

# ---------------------------------------------------------------- cache, pins and cardlab

cache="${LAB_CACHE:-$here/../../.cache}"
pio="$cache/pio-core/penv/bin/pio"
core="$cache/pio-core-meshcore"
seed="$cache/build/meshcore-fork/seed-libdeps"
fw="$core/packages/framework-arduinoespressif32"
[ -x "$pio" ] || die_missing "PlatformIO Core at $pio"
[ -d "$fw" ] || die_missing "cached framework at $fw"
[ -d "$seed/MeshCore" ] || die_missing "seeded libraries at $seed"
# Physical paths: the compiler sees the real directory, so a -ffile-prefix-map token (@FW@) must
# name it, not a symlinked or ../ spelling of it.
cache=$(cd "$cache" && pwd -P) || die "cannot resolve $cache"
pio="$cache/pio-core/penv/bin/pio"
core="$cache/pio-core-meshcore"
seed="$cache/build/meshcore-fork/seed-libdeps"
fw="$core/packages/framework-arduinoespressif32"
# Every pio call gets this allowlisted environment and nothing else the caller exported
# (PLATFORMIO_*, PYTHON*, compiler search paths such as CPATH, NO_PROXY).
base_env=(PATH="$PATH" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}")
for v in LANG LC_ALL LC_CTYPE; do
  if val=$(printenv "$v"); then base_env+=("$v=$val"); fi
done
pio_cmd() { env -i "${base_env[@]}" PLATFORMIO_CORE_DIR="$core" "$pio" "$@"; }
if [ -n "$recipe" ]; then
  check_pins "$R"
  if [ -n "${CARDLAB_PYTHON-}" ]; then
    py=("$CARDLAB_PYTHON")
  else
    command -v uv >/dev/null 2>&1 || die_missing "command uv (or set CARDLAB_PYTHON)"
    py=(uv run --offline --no-project --python 3.12 python)
  fi
  prepare_slot_check
  cardlab_python=$("${py[@]}" -I -B -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])') ||
    die_missing "a Python that runs cardlab"
fi

# ---------------------------------------------------------------- source tree

mkdir -p "$work/inputs" || die "cannot create $work/inputs"
SRC="$work/inputs/source.tar"
mv "$stage/source.tar" "$SRC" || die "cannot move the source snapshot"
[ "$(sha256 "$SRC")" = "$src_sha" ] || die "the source snapshot changed while it was moved"
if [ -n "$recipe" ]; then
  mv "$R" "$work/inputs/recipe.json" || die "cannot move the recipe snapshot"
  R="$work/inputs/recipe.json"
  [ "$(sha256 "$R")" = "$recipe_sha" ] || die "the recipe snapshot changed while it was moved"
fi
mkdir -p "$work/tree" || die "cannot create $work/tree"
tree=$(cd "$work/tree" && pwd -P) || die "cannot resolve $work/tree"
tar -xf "$SRC" -C "$tree" || die "cannot unpack $src"
tree_fw="" app_version="" stamp="" got_tree=""
if [ -n "$recipe" ]; then
  # git add skips .git directories (and records a nested repository as a link), so the tree id
  # would not cover them. git archive never writes them.
  if [ -n "$(find "$tree" -name .git 2>/dev/null | head -1)" ]; then
    die "$src contains .git entries, which a git archive export never has"
  fi
  # Only regular files and directories, as for the seeded libraries: a symlink could lead the
  # build to content the tree id does not cover.
  bad=$(find "$tree" ! -type f ! -type d -print 2>/dev/null | head -1)
  [ -z "$bad" ] || die "$src contains ${bad#"$tree"/}, which is neither a regular file nor a directory"
  want_tree=$(jq -r .source.tree "$R")
  got_tree=$(tree_id "$tree" "$work/source.git") || die "cannot compute the git tree id of $src"
  rm -rf "$work/source.git"
  [ "$got_tree" = "$want_tree" ] || die "$src is git tree $got_tree; the recipe needs $want_tree"
  tree_fw=$(ini_define "$tree" FW_VERSION)
  app_version=$(ini_define "$tree" FIRMWARE_VERSION)
  [ -n "$tree_fw" ] || die "the tree's platformio.ini defines no FW_VERSION to stamp"
  [ -n "$app_version" ] || die "the tree's platformio.ini defines no FIRMWARE_VERSION"
  case "$version_base" in
    "$tree_fw"-*) ;;
    *) die "version_base $version_base is not a pre-release of the tree's FW_VERSION $tree_fw" ;;
  esac
  # PLATFORMIO_BUILD_FLAGS follows platformio.ini's build_flags, and GCC keeps the last -D.
  stamp="-D FW_VERSION='\"$version\"'"
  flags="${flags:+$flags }$stamp"
fi
mkdir -p "$out" || die "cannot create $out"
libdeps="$tree/.pio/libdeps/$env_name"
if ! { mkdir -p "$libdeps" && cp -R "$seed/." "$libdeps/"; }; then
  die "cannot seed the libraries"
fi
libdeps_sha=""
if [ -n "$recipe" ]; then
  # The copy is what the build consumes.
  libdeps_sha=$(libdeps_digest "$libdeps")
  [ "$libdeps_sha" = "$(jq -r .pins.libdeps_sha256 "$R")" ] || die "the seeded library copy has manifest digest $libdeps_sha"
  # PlatformIO writes one file into libdeps during the build, integrity.dat (its record of the
  # lib_deps specs); everything else must still be what was seeded when the build ends.
  libdeps_core=$(libdeps_digest "$libdeps" ! -path ./integrity.dat)
  check_copy_entries "before the build"
fi

# ---------------------------------------------------------------- build

resolved="${flags//@TREE@/$tree}"
resolved="${resolved//@FW@/$fw}"
pio_args=(run)
if [ -n "$recipe" ]; then
  pio_args=(run -e "$env_name")
else
  echo "legacy mode: an experimental build, not a deployment candidate (no recipe, tree, pin, image or slot checks)" >&2
fi

# The build gets the allowlisted environment (base_env) plus these. The proxy variables point at a
# dead local port, which stops proxy-respecting downloads; it is not network isolation.
build_env=("${base_env[@]}" HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9
  https_proxy=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9
  SOURCE_DATE_EPOCH="$epoch" PLATFORMIO_CORE_DIR="$core" PLATFORMIO_BUILD_FLAGS="$resolved")
build_env_names=$(printf '%s\n' "${build_env[@]}" | sed 's/=.*//' | jq -R . | jq -s -c 'sort')

echo "building $tree (epoch $epoch${version:+, version $version}) ..." >&2
start=$(date +%s)
(
  cd "$tree" || exit 1
  env -i "${build_env[@]}" "$pio" "${pio_args[@]}"
) >"$out/build.log" 2>&1
rc=$?
secs=$(($(date +%s) - start))
echo "rc=$rc secs=$secs" >>"$out/build.log"
if [ "$rc" -ne 0 ]; then
  tail -30 "$out/build.log" >&2
  die "the build failed (rc=$rc); see $out/build.log"
fi

# ---------------------------------------------------------------- checks after the build

b="$tree/.pio/build/$env_name"
# The snapshots must be what they were at the start; the originals may have changed (a warning).
[ "$(sha256 "$SRC")" = "$src_sha" ] || die "the source snapshot changed during the build"
src_origin_unchanged=false
if [ -f "$src" ] && [ "$(sha256 "$src")" = "$src_sha" ]; then src_origin_unchanged=true; fi
if [ "$src_origin_unchanged" = false ]; then
  echo "warning: $src changed during the build; the build used the snapshot taken at its start" >&2
fi
recipe_origin_unchanged=false
if [ -n "$recipe" ]; then
  [ "$(sha256 "$R")" = "$recipe_sha" ] || die "the recipe snapshot changed during the build"
  if [ -f "$recipe" ] && [ "$(sha256 "$recipe")" = "$recipe_sha" ]; then recipe_origin_unchanged=true; fi
  if [ "$recipe_origin_unchanged" = false ]; then
    echo "warning: $recipe changed during the build; the build used the snapshot taken at its start" >&2
  fi
  tooling_end=$(tooling_digests) || die "cannot hash the build tooling"
  if [ "$tooling_end" != "$tooling_start" ]; then
    i=0
    for name in "$0" "$here/synthetic-prewrite.py" "$manifest" "cardlab's source in $cardlab_src"; do
      i=$((i + 1))
      if [ "$(sed -n "${i}p" <<<"$tooling_end")" != "$(sed -n "${i}p" <<<"$tooling_start")" ]; then
        die "$name changed during the build"
      fi
    done
  fi
  # Checked in the build directory, so a failed check leaves no image in --out.
  [ -f "$b/firmware.bin" ] || die "missing build output firmware.bin"
  after_tree=$(tree_id "$tree" "$work/source-after.git" ':(exclude).pio') ||
    die "cannot compute the source tree id after the build"
  rm -rf "$work/source-after.git"
  [ "$after_tree" = "$got_tree" ] || die "the source tree changed during the build (now $after_tree)"
  [ "$(libdeps_digest "$libdeps" ! -path ./integrity.dat)" = "$libdeps_core" ] ||
    die "the seeded library copy changed during the build"
  check_copy_entries "after the build"
  platformio_metadata='[]'
  if [ -f "$libdeps/integrity.dat" ]; then platformio_metadata='["integrity.dat"]'; fi
  check_log_pins "$out/build.log" "$R"
  slot_check "$b/firmware.bin" "$(sha256 "$b/firmware.bin")"
  check_stamp "$b/firmware.bin" "$version" "$tree_fw" "$app_version"
fi
outputs=(firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin)
for f in "${outputs[@]}"; do
  cp "$b/$f" "$out/$f" || die "missing build output $f"
done
# artifacts: each output's size and SHA-256, taken once, right after the copy. A recipe build's
# firmware.bin must be the very file cardlab checked, and the outputs must not change afterwards.
artifacts='{}'
for f in "${outputs[@]}"; do
  artifacts=$(jq -c --arg f "$f" --argjson n "$(wc -c <"$out/$f" | tr -d ' ')" \
    --arg s "$(sha256 "$out/$f")" '. + {($f): {bytes: $n, sha256: $s}}' <<<"$artifacts") ||
    die "cannot record $f"
done
if [ -n "$recipe" ] &&
  [ "$(jq -r '.["firmware.bin"].sha256' <<<"$artifacts")" != "$(jq -r .artifact.sha256 "$work/slot-plan.json")" ]; then
  die "firmware.bin changed after it was checked"
fi

size=$(jq -r '.["firmware.bin"].bytes' <<<"$artifacts")
bin_sha=$(jq -r '.["firmware.bin"].sha256' <<<"$artifacts")
elf_sha=$(jq -r '.["firmware.elf"].sha256' <<<"$artifacts")
ram_line=$(grep -E '^RAM:' "$out/build.log" | tail -1)
flash_line=$(grep -E '^Flash:' "$out/build.log" | tail -1)
pio_version=$(pio_cmd --version 2>/dev/null)
for f in "${outputs[@]}"; do
  [ "$(sha256 "$out/$f")" = "$(jq -r --arg f "$f" '.[$f].sha256' <<<"$artifacts")" ] ||
    die "$f changed after it was checked and copied"
done

if [ -z "$recipe" ]; then
  (cd "$out" && shasum -a 256 firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin >SHA256SUMS) ||
    die "cannot write SHA256SUMS"
  jq -n \
    --arg source_tar_sha256 "$src_sha" --argjson epoch "$epoch" --arg flags "$flags" \
    --arg pio "$pio_version" --argjson bin_bytes "$size" --argjson slot_bytes "$SLOT_BYTES" \
    --arg bin_sha256 "$bin_sha" --arg elf_sha256 "$elf_sha" --arg ram "$ram_line" \
    --arg flash "$flash_line" --argjson secs "$secs" \
    '{version: 1, mode: "legacy-experimental", deployment_candidate: false,
      source_tar_sha256: $source_tar_sha256, source_date_epoch: $epoch,
      extra_build_flags: $flags, platformio: $pio, firmware_bin_bytes: $bin_bytes,
      meshco_slot_bytes: $slot_bytes, free_in_meshco_slot: ($slot_bytes - $bin_bytes),
      firmware_bin_sha256: $bin_sha256, firmware_elf_sha256: $elf_sha256,
      ram: $ram, flash: $flash, build_seconds: $secs}' >"$out/build-info.json" ||
    die "cannot write build-info.json"
else
  cp "$R" "$out/recipe.json" || die "cannot copy the recipe snapshot"
  cp "$SRC" "$out/source.tar" || die "cannot copy the source snapshot"
  cp "$work/slot-plan.json" "$out/slot-plan.json" || die "cannot copy the slot plan"
  jq -jSc . "$R" >"$out/recipe.canonical.json" || die "cannot write the canonical recipe"
  # A deployment candidate also has its commits verified and its tree reconstructed from them and
  # the resolution (--repo); without that, the build is only tree-verified.
  deployment_candidate=false
  if [ "$inputs_verified" = true ] && [ "$integration_verified" = true ]; then deployment_candidate=true; fi
  if [ "$deployment_candidate" = false ]; then
    echo "warning: without --repo the tree is not reconstructed from the recipe's commits: not a deployment candidate" >&2
  fi
  libraries=$(sed -n 's/^|-- //p' "$out/build.log" | jq -R . | jq -s -c .) || die "cannot read the dependency graph"
  listed=$(jq -c --arg unlisted "$UNLISTED_PACKAGES" '.pins.packages | keys - ($unlisted | split(" "))' "$R")
  unlisted=$(jq -c --arg unlisted "$UNLISTED_PACKAGES" '.pins.packages | keys - (keys - ($unlisted | split(" ")))' "$R")
  jq -n \
    --arg name "$(jq -r .name "$R")" --arg digest "$digest" \
    --arg recipe_sha "$recipe_sha" --argjson recipe_origin "$recipe_origin_unchanged" \
    --arg src_sha "$src_sha" --argjson src_origin "$src_origin_unchanged" \
    --arg fw_version "$version" --arg tree_fw "$tree_fw" --arg app_version "$app_version" \
    --arg tree "$got_tree" --arg after_tree "$after_tree" --argjson inputs_verified "$inputs_verified" \
    --argjson integration_verified "$integration_verified" --arg res_sha "$resolution_sha" \
    --arg res_file "$(basename "$res")" \
    --argjson source "$(jq -c .source "$R")" --argjson pins "$(jq -c .pins "$R")" \
    --argjson listed "$listed" --argjson unlisted "$unlisted" --arg libdeps_sha "$libdeps_sha" \
    --argjson epoch "$epoch" --arg flags "$flags" --arg stamp "$stamp" --arg pio "$pio_version" \
    --argjson libraries "$libraries" --argjson artifacts "$artifacts" \
    --argjson slot_info "$slot_info" --argjson plan "$(jq -c . "$out/slot-plan.json")" \
    --arg host "$(uname -sr) $(uname -m)" --arg git "$(git --version)" \
    --arg script_sha "$(sed -n 1p <<<"$tooling_start")" --arg prewrite_sha "$(sed -n 2p <<<"$tooling_start")" \
    --arg manifest_sha "$(sed -n 3p <<<"$tooling_start")" --arg cardlab_digest "$(sed -n 4p <<<"$tooling_start")" \
    --arg cardlab_python "$cardlab_python" --argjson candidate "$deployment_candidate" \
    --argjson build_env "$build_env_names" --argjson pio_meta "$platformio_metadata" \
    --argjson bin_bytes "$size" --arg ram "$ram_line" --arg flash "$flash_line" --argjson secs "$secs" \
    '($plan.write) as $w | ($slot_info.slot) as $s |
     {version: 1, mode: "recipe", deployment_candidate: $candidate,
      recipe: {name: $name, sha256: $digest, canonical: "recipe.canonical.json", file: "recipe.json"},
      inputs: {
        recipe: {sha256: $recipe_sha, file: "recipe.json", origin_unchanged: $recipe_origin},
        source_tar: {sha256: $src_sha, file: "source.tar", origin_unchanged: $src_origin},
        snapshot_unchanged: true},
      firmware_version: $fw_version, version_define: "FW_VERSION", version_flag: $stamp,
      tree_firmware_version: $tree_fw, app_reported_version: $app_version,
      source: ($source + {tree_verified: $tree, tree_after_build: $after_tree,
        inputs_verified: $inputs_verified, integration_verified: $integration_verified,
        resolution: (if $res_sha == "" then null else {file: $res_file, sha256: $res_sha} end)}),
      source_date_epoch: $epoch, build_flags: $flags,
      toolchain: {pins: $pins, platformio: $pio, checked_in_build_log: $listed,
        checked_by_package_json_only: $unlisted},
      libdeps: {manifest_sha256: $libdeps_sha, unchanged_after_build: true,
        written_by_platformio: $pio_meta,
        covers: "paths and contents of regular files (not .DS_Store); symlinks and special files refused"},
      build_environment: $build_env,
      libraries: $libraries,
      slot: {layout: $slot_info.layout, label: $s.label, subtype: $s.subtype, offset: $s.offset,
        size: $s.size, firmware_bytes: $bin_bytes, free_bytes: ($s.size - $bin_bytes),
        erase_offset: ($w.offset), erase_end: ($w.erase_end), erase_bytes: $w.erase_bytes,
        erase_headroom_bytes: ($s.size - $w.erase_bytes), table_sha256: $slot_info.table_sha256,
        report: "slot-plan.json"},
      image: {chip_id: $plan.artifact.chip_id, app_description: {project: $plan.artifact.project,
        version: $plan.artifact.app_version}, cardlab_checks: [$plan.checks[].name]},
      host: $host, git: $git,
      tooling: {script_sha256: $script_sha, synthetic_prewrite_sha256: $prewrite_sha,
        manifest_sha256: $manifest_sha, cardlab_source_digest: $cardlab_digest,
        cardlab_python: $cardlab_python, unchanged_after_build: true},
      artifacts: $artifacts, firmware_bin_bytes: $bin_bytes, meshco_slot_bytes: $s.size,
      free_in_meshco_slot: ($s.size - $bin_bytes),
      ram: $ram, flash: $flash, build_seconds: $secs}' >"$out/build-info.json" ||
    die "cannot write build-info.json"
  (cd "$out" && shasum -a 256 "${outputs[@]}" build.log build-info.json recipe.json recipe.canonical.json \
    source.tar slot-plan.json >SHA256SUMS) || die "cannot write SHA256SUMS"
  printf 'slot %s: %s of %s bytes, %s free; erases %s-%s\n' "$SLOT_LABEL" "$size" "$slot_size" \
    "$((slot_size - size))" "$(jq -r .write.offset "$out/slot-plan.json")" \
    "$(jq -r .write.erase_last "$out/slot-plan.json")" >&2
fi

# The build directory is large and fully reproducible; the tree stays for inspection.
rm -rf "$tree/.pio/build"
cat "$out/build-info.json"
