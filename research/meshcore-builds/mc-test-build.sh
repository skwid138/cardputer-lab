#!/usr/bin/env bash
# mc-test-build.sh: offline PlatformIO build of one exported meshcore_cardputer source tree, for the
# MeshCore hardware test builds (issue #51). See README.md in this folder for the recipe.
#
# Why each input is pinned:
# - The tree is unpacked to WORK/tree, and that absolute path is the build path. Without
#   -ffile-prefix-map it reaches the ELF's DWARF and so the image's embedded ELF SHA-256.
# - SOURCE_DATE_EPOCH: RadioLib embeds __DATE__ __TIME__, which GCC takes from it.
# - Packages come from the lab's cached PlatformIO core, libraries from the seeded libdeps, and
#   HTTP(S) goes to a dead proxy: anything PlatformIO would download fails the build instead.
set -uo pipefail

usage() {
  cat <<'EOF'
Usage: mc-test-build.sh --source TAR --epoch SECONDS --work DIR --out DIR [--flags STRING]

Builds env cardputer_adv_lora1262 of a meshcore_cardputer source tree exported with
`git archive` (TAR), offline, from the lab's cached PlatformIO packages and seeded libraries.

Options:
  -h, --help       Show this help.
  --source TAR     The source tree as a tar file (git archive).
  --epoch N        SOURCE_DATE_EPOCH, in seconds.
  --work DIR       Absolute path of a new or empty directory. The tree is unpacked to DIR/tree,
                   which is the build path.
  --out DIR        Absolute path of a new directory for firmware.bin, firmware.elf, firmware.map,
                   bootloader.bin, partitions.bin, build.log, build-info.json and SHA256SUMS.
  --flags STRING   Extra build flags (PLATFORMIO_BUILD_FLAGS). Tokens: @TREE@ is DIR/tree,
                   @FW@ is the cached framework-arduinoespressif32 directory.

Environment:
  LAB_CACHE   The lab's cache directory (default: <repository>/.cache). It must hold
              pio-core/penv (PlatformIO Core), pio-core-meshcore (PLATFORMIO_CORE_DIR) and
              build/meshcore-fork/seed-libdeps.

Output: a JSON summary on stdout ("version": 1); progress and errors on stderr.
Exit codes: 0 built; 1 the build failed; 2 usage error; 3 a cached input or command is missing.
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

src="" epoch="" work="" out="" flags=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    --source | --epoch | --work | --out | --flags)
      [ $# -ge 2 ] || die_usage "$1 needs a value"
      case "$1" in
        --source) src="$2" ;;
        --epoch) epoch="$2" ;;
        --work) work="$2" ;;
        --out) out="$2" ;;
        --flags) flags="$2" ;;
      esac
      shift 2
      ;;
    *) die_usage "unknown argument: $1 (see --help)" ;;
  esac
done

[ -n "$src" ] && [ -n "$epoch" ] && [ -n "$work" ] && [ -n "$out" ] || die_usage "--source, --epoch, --work and --out are required"
case "$epoch" in '' | *[!0-9]*) die_usage "--epoch must be a whole number of seconds" ;; esac
case "$work" in /*) ;; *) die_usage "--work must be an absolute path" ;; esac
case "$out" in /*) ;; *) die_usage "--out must be an absolute path" ;; esac
[ -f "$src" ] || die_usage "no source tar: $src"
[ ! -e "$out" ] || die_usage "--out already exists: $out"
if [ -e "$work" ] && [ -n "$(ls -A "$work" 2>/dev/null)" ]; then
  die_usage "--work is not empty: $work"
fi

for c in tar shasum jq cp; do
  command -v "$c" >/dev/null 2>&1 || die_missing "command $c"
done
here="$(cd "$(dirname "$0")" && pwd)" || die "cannot resolve the script directory"
cache="${LAB_CACHE:-$here/../../.cache}"
pio="$cache/pio-core/penv/bin/pio"
core="$cache/pio-core-meshcore"
seed="$cache/build/meshcore-fork/seed-libdeps"
fw="$core/packages/framework-arduinoespressif32"
[ -x "$pio" ] || die_missing "PlatformIO Core at $pio"
[ -d "$fw" ] || die_missing "cached framework at $fw"
[ -d "$seed/MeshCore" ] || die_missing "seeded libraries at $seed"

# Private by default: the outputs are test artifacts, not for publication.
umask 077
tree="$work/tree"
mkdir -p "$tree" "$out" || die "cannot create $tree or $out"
tar -xf "$src" -C "$tree" || die "cannot unpack $src"
libdeps="$tree/.pio/libdeps/cardputer_adv_lora1262"
if ! { mkdir -p "$libdeps" && cp -R "$seed/." "$libdeps/"; }; then
  die "cannot seed the libraries"
fi

resolved="${flags//@TREE@/$tree}"
resolved="${resolved//@FW@/$fw}"

echo "building $tree (epoch $epoch) ..." >&2
start=$(date +%s)
(
  cd "$tree" || exit 1
  HTTPS_PROXY=http://127.0.0.1:9 HTTP_PROXY=http://127.0.0.1:9 \
    https_proxy=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 \
    SOURCE_DATE_EPOCH="$epoch" PLATFORMIO_CORE_DIR="$core" \
    PLATFORMIO_BUILD_FLAGS="$resolved" "$pio" run
) >"$out/build.log" 2>&1
rc=$?
secs=$(($(date +%s) - start))
echo "rc=$rc secs=$secs" >>"$out/build.log"
if [ "$rc" -ne 0 ]; then
  tail -30 "$out/build.log" >&2
  die "the build failed (rc=$rc); see $out/build.log"
fi

b="$tree/.pio/build/cardputer_adv_lora1262"
for f in firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin; do
  cp "$b/$f" "$out/$f" || die "missing build output $f"
done
(cd "$out" && shasum -a 256 firmware.bin firmware.elf firmware.map bootloader.bin partitions.bin >SHA256SUMS) ||
  die "cannot write SHA256SUMS"

size=$(wc -c <"$out/firmware.bin" | tr -d ' ')
slot=$((0x170000))
bin_sha=$(shasum -a 256 "$out/firmware.bin" | cut -d' ' -f1)
elf_sha=$(shasum -a 256 "$out/firmware.elf" | cut -d' ' -f1)
src_sha=$(shasum -a 256 "$src" | cut -d' ' -f1)
ram_line=$(grep -E '^RAM:' "$out/build.log" | tail -1)
flash_line=$(grep -E '^Flash:' "$out/build.log" | tail -1)
pio_version=$("$pio" --version 2>/dev/null)

jq -n \
  --arg source_tar_sha256 "$src_sha" --argjson epoch "$epoch" --arg flags "$flags" \
  --arg pio "$pio_version" --argjson bin_bytes "$size" --argjson slot_bytes "$slot" \
  --arg bin_sha256 "$bin_sha" --arg elf_sha256 "$elf_sha" --arg ram "$ram_line" \
  --arg flash "$flash_line" --argjson secs "$secs" \
  '{version: 1, source_tar_sha256: $source_tar_sha256, source_date_epoch: $epoch,
    extra_build_flags: $flags, platformio: $pio, firmware_bin_bytes: $bin_bytes,
    meshco_slot_bytes: $slot_bytes, free_in_meshco_slot: ($slot_bytes - $bin_bytes),
    firmware_bin_sha256: $bin_sha256, firmware_elf_sha256: $elf_sha256,
    ram: $ram, flash: $flash, build_seconds: $secs}' >"$out/build-info.json" ||
  die "cannot write build-info.json"

# The build directory is large and fully reproducible; the tree stays for inspection.
rm -rf "$tree/.pio/build"
cat "$out/build-info.json"
