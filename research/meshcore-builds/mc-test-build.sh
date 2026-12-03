#!/usr/bin/env bash
# mc-test-build.sh: offline PlatformIO build of one exported meshcore_cardputer source tree, for the
# MeshCore hardware test builds (issue #51). See README.md in this folder for the recipe format,
# the results and the reproduction commands.
#
# Two modes:
# - Recipe mode (--recipe, owner decisions C1-C3): a recipe (recipes/*.json) pins the source tree,
#   toolchain and flags. The source tar must be the recipe's git tree and the cache must match the
#   pins, both checked before building. The firmware's user-visible version (FW_VERSION) is stamped
#   as <version_base>+<first 8 hex digits of the recipe digest>; app-facing identifiers stay as they are.
# - Legacy mode (--epoch, --flags): the earlier #54 builds, unchanged, so they stay reproducible.
#
# Why each input is pinned:
# - The tree is unpacked to WORK/tree, and that absolute path is the build path. Without
#   -ffile-prefix-map it reaches the ELF's DWARF and so the image's embedded ELF SHA-256.
# - SOURCE_DATE_EPOCH: RadioLib embeds __DATE__ __TIME__, which GCC takes from it.
# - Packages come from the lab's cached PlatformIO core, libraries from the seeded libdeps, and
#   HTTP(S) goes to a dead proxy: anything PlatformIO would download fails the build instead.
set -uo pipefail

LEGACY_ENV=cardputer_adv_lora1262
SLOT_BYTES=$((0x170000)) # Launcher's meshco app partition
RECIPE_FORMAT=cardputer-lab/meshcore-build-recipe/1

usage() {
  cat <<'EOF'
Usage: mc-test-build.sh --recipe FILE --source TAR --work DIR --out DIR [--repo DIR]
       mc-test-build.sh --recipe FILE --describe [--repo DIR]
       mc-test-build.sh --source TAR --epoch SECONDS --work DIR --out DIR [--flags STRING]

Builds a meshcore_cardputer source tree exported with `git archive` (TAR), offline, from the lab's
cached PlatformIO packages and seeded libraries.

Recipe mode (--recipe) builds the recipe's env with its SOURCE_DATE_EPOCH and flags. Before
building it checks that TAR is the recipe's git tree, that the cache matches the recipe's pins and
that the recipe's version_base extends the tree's own FW_VERSION. It stamps FW_VERSION as
<version_base>+<first 8 hex digits of the recipe digest> (the recipe digest is the SHA-256 of
`jq -jSc .` of the recipe). After building it checks the reported platform and packages, the
image (ESP32-S3 chip id, appended SHA-256) and the stamp, and that the app-reported
FIRMWARE_VERSION is unchanged. Legacy mode (--epoch) reproduces the earlier builds unchanged.

Options:
  -h, --help       Show this help.
  --recipe FILE    A build recipe (see README.md, "Recipe format").
  --describe       With --recipe: print the recipe digest and firmware version; build nothing.
  --repo DIR       With --recipe: a clone that holds the base and patch commits. Checks each
                   commit's tree, that each patch descends from the base, and that no patch
                   contains another. Read-only.
  --source TAR     The source tree as a tar file (git archive).
  --epoch N        Legacy mode: SOURCE_DATE_EPOCH, in seconds.
  --work DIR       Absolute path of a new or empty directory. The tree is unpacked to DIR/tree,
                   which is the build path.
  --out DIR        Absolute path of a new directory for firmware.bin, firmware.elf, firmware.map,
                   bootloader.bin, partitions.bin, build.log, build-info.json and SHA256SUMS
                   (recipe mode adds recipe.json and recipe.canonical.json).
  --flags STRING   Legacy mode: extra build flags (PLATFORMIO_BUILD_FLAGS). In both modes the
                   tokens @TREE@ (DIR/tree) and @FW@ (the cached framework-arduinoespressif32
                   directory) are resolved.

Environment:
  LAB_CACHE   The lab's cache directory (default: <repository>/.cache). It must hold
              pio-core/penv (PlatformIO Core), pio-core-meshcore (PLATFORMIO_CORE_DIR) and
              build/meshcore-fork/seed-libdeps.

Output: a JSON summary on stdout ("version": 1); progress and errors on stderr.
Exit codes: 0 built (or described); 1 a check or the build failed; 2 usage error or invalid
recipe; 3 a cached input or command is missing or does not match the recipe's pins.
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
  check("pins.libdeps_sha256"; .pins.libdeps_sha256 | hex(64); "must be a SHA-256")
end
EOF
)

validate_recipe() {
  local problems
  jq -e . "$1" >/dev/null 2>&1 || die_usage "the recipe is not valid JSON: $1"
  problems=$(jq -r --arg fmt "$RECIPE_FORMAT" "$RECIPE_CHECK" "$1" 2>&1) ||
    die_usage "the recipe has the wrong shape: $1 ($problems)"
  if [ -n "$problems" ]; then
    printf '%s\n' "$problems" >&2
    die_usage "invalid recipe: $1"
  fi
}

# check_commit REPO COMMIT TREE LABEL
check_commit() {
  local got
  if [ "$(git -C "$1" cat-file -t "$2" 2>/dev/null)" != commit ]; then
    echo "error: $4: commit $2 is not in $1" >&2
    return 1
  fi
  got=$(git -C "$1" rev-parse --verify -q "$2^{tree}")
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
  git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || die_usage "--repo is not a git repository: $repo"
  base=$(jq -r .source.base.commit "$r")
  check_commit "$repo" "$base" "$(jq -r .source.base.tree "$r")" "the base" || return 1
  n=$(jq '.source.patches | length' "$r")
  i=0
  while [ "$i" -lt "$n" ]; do
    c=$(jq -r ".source.patches[$i].commit" "$r")
    t=$(jq -r ".source.patches[$i].tree" "$r")
    check_commit "$repo" "$c" "$t" "patch $((i + 1))" || return 1
    if ! git -C "$repo" merge-base --is-ancestor "$base" "$c" 2>/dev/null; then
      echo "error: patch $((i + 1)) ($c) does not descend from the base $base" >&2
      return 1
    fi
    j=0
    while [ "$j" -lt "$i" ]; do
      pc=$(jq -r ".source.patches[$j].commit" "$r")
      if git -C "$repo" merge-base --is-ancestor "$pc" "$c" 2>/dev/null ||
        git -C "$repo" merge-base --is-ancestor "$c" "$pc" 2>/dev/null; then
        echo "error: patches $((j + 1)) and $((i + 1)) are stacked, not independent" >&2
        return 1
      fi
      j=$((j + 1))
    done
    i=$((i + 1))
  done
}

# tree_id DIR GITDIR: the git tree id of DIR's contents, from a throwaway repository outside DIR.
# The user's git configuration is ignored so that no attribute, filter or exclude changes the result.
tree_id() {
  local g=(env GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null git)
  "${g[@]}" init -q --bare "$2" >/dev/null 2>&1 || return 1
  "${g[@]}" -C "$1" --git-dir="$2" --work-tree="$1" -c core.autocrlf=false -c core.fileMode=true \
    -c core.symlinks=true -c core.ignorecase=false -c core.excludesFile=/dev/null \
    add -A -f . >/dev/null 2>&1 || return 1
  "${g[@]}" --git-dir="$2" write-tree
}

# The documented manifest digest of the seeded libraries (README, Provenance).
libdeps_digest() {
  (cd "$1" && find . -type f ! -name .DS_Store -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256 |
    shasum -a 256 | cut -d' ' -f1)
}

# check_pins RECIPE: the cached PlatformIO Core, platform, packages and libraries are the pinned ones.
check_pins() {
  local r="$1" want got pname name
  want=$(jq -r .pins.platformio_core "$r")
  got=$("$pio" --version 2>/dev/null | sed -n 's/.*version //p')
  [ "$got" = "$want" ] || die_missing "PlatformIO Core $want (found ${got:-none})"
  pname=$(jq -r .pins.platform.name "$r")
  want=$(jq -r .pins.platform.version "$r")
  got=$(jq -r '.version // empty' "$core/platforms/$pname/platform.json" 2>/dev/null)
  [ "$got" = "$want" ] || die_missing "platform $pname $want (found ${got:-none})"
  while IFS=$'\t' read -r name want; do
    got=$(jq -r '.version // empty' "$core/packages/$name/package.json" 2>/dev/null)
    [ "$got" = "$want" ] || die_missing "package $name $want (found ${got:-none})"
  done < <(jq -r '.pins.packages | to_entries[] | "\(.key)\t\(.value)"' "$r")
  want=$(jq -r .pins.libdeps_sha256 "$r")
  got=$(libdeps_digest "$seed")
  [ "$got" = "$want" ] || die_missing "seeded libraries with manifest digest $want (found ${got:-none})"
}

# check_log_pins LOG RECIPE: the platform and every package the build reports are the pinned ones.
check_log_pins() {
  local want line name ver n=0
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
  done < <(sed -n 's/^ - \([^ ]*\) @ \([^ ]*\).*/\1 \2/p' "$1")
  [ "$n" -gt 0 ] || die "the build log lists no packages, so the pins cannot be checked"
}

# check_image BIN: an ESP32-S3 app image whose appended SHA-256 matches its contents.
check_image() {
  local f="$1" size magic flag want got
  size=$(wc -c <"$f" | tr -d ' ')
  [ "$size" -gt 56 ] || die "firmware.bin is too small to be an app image"
  magic=$(od -An -tx1 -N1 "$f" | tr -d ' \n')
  [ "$magic" = e9 ] || die "firmware.bin is not an ESP app image (magic byte $magic)"
  chip=$(od -An -tu1 -j12 -N2 "$f" | awk '{print $1 + 256 * $2}')
  [ "$chip" = 9 ] || die "firmware.bin is for chip id $chip, not the ESP32-S3 (9)"
  flag=$(od -An -tu1 -j23 -N1 "$f" | tr -d ' \n')
  [ "$flag" = 1 ] || die "firmware.bin has no appended SHA-256"
  want=$(tail -c 32 "$f" | od -An -v -tx1 | tr -d ' \n')
  got=$(head -c $((size - 32)) "$f" | shasum -a 256 | cut -d' ' -f1)
  [ "$got" = "$want" ] || die "firmware.bin's appended SHA-256 does not match its contents"
}

# count_strings BIN GREP-OPTION TEXT: NUL-separated strings in BIN that contain (-F) or are (-xF) TEXT.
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

# ---------------------------------------------------------------- arguments

src="" epoch="" work="" out="" flags="" flags_set=0 recipe="" repo="" describe=0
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
    --source | --epoch | --work | --out | --flags | --recipe | --repo)
      [ $# -ge 2 ] || die_usage "$1 needs a value"
      case "$1" in
        --source) src="$2" ;;
        --epoch) epoch="$2" ;;
        --work) work="$2" ;;
        --out) out="$2" ;;
        --flags) flags="$2" flags_set=1 ;;
        --recipe) recipe="$2" ;;
        --repo) repo="$2" ;;
      esac
      shift 2
      ;;
    *) die_usage "unknown argument: $1 (see --help)" ;;
  esac
done

if [ -n "$recipe" ]; then
  if [ -n "$epoch" ] || [ "$flags_set" = 1 ]; then
    die_usage "--epoch and --flags come from the recipe; don't pass them with --recipe"
  fi
  if [ "$describe" = 1 ]; then
    if [ -n "$src$work$out" ]; then die_usage "--describe takes only --recipe and --repo"; fi
  elif [ -z "$src" ] || [ -z "$work" ] || [ -z "$out" ]; then
    die_usage "--recipe needs --source, --work and --out (or --describe)"
  fi
  [ -f "$recipe" ] || die_usage "no recipe file: $recipe"
else
  if [ "$describe" = 1 ] || [ -n "$repo" ]; then die_usage "--describe and --repo need --recipe"; fi
  if [ -z "$src" ] || [ -z "$epoch" ] || [ -z "$work" ] || [ -z "$out" ]; then
    die_usage "--source, --epoch, --work and --out are required"
  fi
  case "$epoch" in '' | *[!0-9]*) die_usage "--epoch must be a whole number of seconds" ;; esac
fi
if [ "$describe" = 0 ]; then
  case "$work" in /*) ;; *) die_usage "--work must be an absolute path" ;; esac
  case "$out" in /*) ;; *) die_usage "--out must be an absolute path" ;; esac
  [ -f "$src" ] || die_usage "no source tar: $src"
  [ ! -e "$out" ] || die_usage "--out already exists: $out"
  if [ -e "$work" ] && [ -n "$(ls -A "$work" 2>/dev/null)" ]; then
    die_usage "--work is not empty: $work"
  fi
fi

needed="tar shasum jq cp"
if [ -n "$recipe" ]; then needed="$needed git od"; fi
for c in $needed; do
  command -v "$c" >/dev/null 2>&1 || die_missing "command $c"
done

# ---------------------------------------------------------------- recipe: digest, version, inputs

env_name="$LEGACY_ENV" version="" digest="" inputs_verified=false
if [ -n "$recipe" ]; then
  validate_recipe "$recipe"
  digest=$(jq -jSc . "$recipe" | shasum -a 256 | cut -d' ' -f1) || die "cannot hash the recipe"
  version_base=$(jq -r .version_base "$recipe")
  version="$version_base+${digest:0:8}"
  env_name=$(jq -r .build.env "$recipe")
  epoch=$(jq -r .build.source_date_epoch "$recipe")
  flags=$(jq -r '.build.flags | join(" ")' "$recipe")
  # Settings shows "Firmware" and "v<version>" in one 30-column row (src/ui_screens.cpp, src/ui.cpp).
  if [ "${#version}" -gt 20 ]; then
    echo "warning: v$version is longer than 21 characters; the Settings row will cut its label" >&2
  fi
  if [ -n "$repo" ]; then
    verify_inputs "$repo" "$recipe" || die "the recipe's inputs do not match $repo"
    inputs_verified=true
  fi
  if [ "$describe" = 1 ]; then
    jq -n --arg name "$(jq -r .name "$recipe")" --arg d "$digest" --arg v "$version" \
      --arg t "$(jq -r .source.tree "$recipe")" --argjson iv "$inputs_verified" \
      '{version: 1, recipe: $name, recipe_sha256: $d, firmware_version: $v, source_tree: $t,
        inputs_verified: $iv}'
    exit 0
  fi
fi

# ---------------------------------------------------------------- cache and pins

here="$(cd "$(dirname "$0")" && pwd)" || die "cannot resolve the script directory"
cache="${LAB_CACHE:-$here/../../.cache}"
pio="$cache/pio-core/penv/bin/pio"
core="$cache/pio-core-meshcore"
seed="$cache/build/meshcore-fork/seed-libdeps"
fw="$core/packages/framework-arduinoespressif32"
[ -x "$pio" ] || die_missing "PlatformIO Core at $pio"
[ -d "$fw" ] || die_missing "cached framework at $fw"
[ -d "$seed/MeshCore" ] || die_missing "seeded libraries at $seed"
if [ -n "$recipe" ]; then check_pins "$recipe"; fi

# ---------------------------------------------------------------- source tree

# Private by default: the outputs are test artifacts, not for publication.
umask 077
tree="$work/tree"
mkdir -p "$tree" || die "cannot create $tree"
tar -xf "$src" -C "$tree" || die "cannot unpack $src"
tree_fw="" app_version="" stamp=""
if [ -n "$recipe" ]; then
  # git add skips .git directories (and records a nested repository as a link), so the tree id
  # would not cover them. git archive never writes them.
  if [ -n "$(find "$tree" -name .git 2>/dev/null | head -1)" ]; then
    die "$src contains .git entries, which a git archive export never has"
  fi
  want_tree=$(jq -r .source.tree "$recipe")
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

# ---------------------------------------------------------------- build

resolved="${flags//@TREE@/$tree}"
resolved="${resolved//@FW@/$fw}"
pio_args=(run)
if [ -n "$recipe" ]; then pio_args=(run -e "$env_name"); fi

echo "building $tree (epoch $epoch${version:+, version $version}) ..." >&2
start=$(date +%s)
(
  cd "$tree" || exit 1
  HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 \
    https_proxy=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 \
    SOURCE_DATE_EPOCH="$epoch" PLATFORMIO_CORE_DIR="$core" \
    PLATFORMIO_BUILD_FLAGS="$resolved" "$pio" "${pio_args[@]}"
) >"$out/build.log" 2>&1
rc=$?
secs=$(($(date +%s) - start))
echo "rc=$rc secs=$secs" >>"$out/build.log"
if [ "$rc" -ne 0 ]; then
  tail -30 "$out/build.log" >&2
  die "the build failed (rc=$rc); see $out/build.log"
fi

b="$tree/.pio/build/$env_name"
chip=""
if [ -n "$recipe" ]; then
  # Checked in the build directory, so a failed check leaves no image in --out.
  [ -f "$b/firmware.bin" ] || die "missing build output firmware.bin"
  check_log_pins "$out/build.log" "$recipe"
  check_image "$b/firmware.bin"
  check_stamp "$b/firmware.bin" "$version" "$tree_fw" "$app_version"
fi
outputs=(firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin)
for f in "${outputs[@]}"; do
  cp "$b/$f" "$out/$f" || die "missing build output $f"
done

size=$(wc -c <"$out/firmware.bin" | tr -d ' ')
bin_sha=$(shasum -a 256 "$out/firmware.bin" | cut -d' ' -f1)
elf_sha=$(shasum -a 256 "$out/firmware.elf" | cut -d' ' -f1)
src_sha=$(shasum -a 256 "$src" | cut -d' ' -f1)
ram_line=$(grep -E '^RAM:' "$out/build.log" | tail -1)
flash_line=$(grep -E '^Flash:' "$out/build.log" | tail -1)
pio_version=$("$pio" --version 2>/dev/null)

if [ -z "$recipe" ]; then
  (cd "$out" && shasum -a 256 firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin >SHA256SUMS) ||
    die "cannot write SHA256SUMS"
  jq -n \
    --arg source_tar_sha256 "$src_sha" --argjson epoch "$epoch" --arg flags "$flags" \
    --arg pio "$pio_version" --argjson bin_bytes "$size" --argjson slot_bytes "$SLOT_BYTES" \
    --arg bin_sha256 "$bin_sha" --arg elf_sha256 "$elf_sha" --arg ram "$ram_line" \
    --arg flash "$flash_line" --argjson secs "$secs" \
    '{version: 1, source_tar_sha256: $source_tar_sha256, source_date_epoch: $epoch,
      extra_build_flags: $flags, platformio: $pio, firmware_bin_bytes: $bin_bytes,
      meshco_slot_bytes: $slot_bytes, free_in_meshco_slot: ($slot_bytes - $bin_bytes),
      firmware_bin_sha256: $bin_sha256, firmware_elf_sha256: $elf_sha256,
      ram: $ram, flash: $flash, build_seconds: $secs}' >"$out/build-info.json" ||
    die "cannot write build-info.json"
else
  cp "$recipe" "$out/recipe.json" || die "cannot copy the recipe"
  jq -jSc . "$recipe" >"$out/recipe.canonical.json" || die "cannot write the canonical recipe"
  artifacts='{}'
  for f in "${outputs[@]}"; do
    artifacts=$(jq -c --arg f "$f" --argjson n "$(wc -c <"$out/$f" | tr -d ' ')" \
      --arg s "$(shasum -a 256 "$out/$f" | cut -d' ' -f1)" '. + {($f): {bytes: $n, sha256: $s}}' <<<"$artifacts") ||
      die "cannot record $f"
  done
  libraries=$(sed -n 's/^|-- //p' "$out/build.log" | jq -R . | jq -s -c .) || die "cannot read the dependency graph"
  jq -n \
    --arg name "$(jq -r .name "$recipe")" --arg digest "$digest" \
    --arg recipe_file_sha "$(shasum -a 256 "$recipe" | cut -d' ' -f1)" \
    --arg fw_version "$version" --arg tree_fw "$tree_fw" --arg app_version "$app_version" \
    --arg tree "$got_tree" --arg tar_sha "$src_sha" --argjson inputs_verified "$inputs_verified" \
    --argjson source "$(jq -c .source "$recipe")" --argjson pins "$(jq -c .pins "$recipe")" \
    --argjson epoch "$epoch" --arg flags "$flags" --arg stamp "$stamp" --arg pio "$pio_version" \
    --argjson libraries "$libraries" --argjson artifacts "$artifacts" \
    --arg host "$(uname -sr) $(uname -m)" --arg git "$(git --version)" \
    --arg script_sha "$(shasum -a 256 "$0" | cut -d' ' -f1)" \
    --argjson bin_bytes "$size" --argjson slot_bytes "$SLOT_BYTES" --argjson chip "$chip" \
    --arg ram "$ram_line" --arg flash "$flash_line" --argjson secs "$secs" \
    '{version: 1, mode: "recipe",
      recipe: {name: $name, sha256: $digest, canonical: "recipe.canonical.json",
        file: "recipe.json", file_sha256: $recipe_file_sha},
      firmware_version: $fw_version, version_define: "FW_VERSION", version_flag: $stamp,
      tree_firmware_version: $tree_fw, app_reported_version: $app_version,
      source: ($source + {tree_verified: $tree, tar_sha256: $tar_sha, inputs_verified: $inputs_verified}),
      source_date_epoch: $epoch, build_flags: $flags, toolchain: $pins, platformio: $pio,
      libraries: $libraries, host: $host, git: $git, script_sha256: $script_sha,
      artifacts: $artifacts, firmware_bin_bytes: $bin_bytes, meshco_slot_bytes: $slot_bytes,
      free_in_meshco_slot: ($slot_bytes - $bin_bytes),
      image: {chip_id: $chip, appended_sha256_valid: true},
      ram: $ram, flash: $flash, build_seconds: $secs}' >"$out/build-info.json" ||
    die "cannot write build-info.json"
  (cd "$out" && shasum -a 256 "${outputs[@]}" build.log build-info.json recipe.json recipe.canonical.json >SHA256SUMS) ||
    die "cannot write SHA256SUMS"
fi

# The build directory is large and fully reproducible; the tree stays for inspection.
rm -rf "$tree/.pio/build"
cat "$out/build-info.json"
