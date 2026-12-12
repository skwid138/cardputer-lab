#!/usr/bin/env bash
# Host tests for the fixture core: C++17 with AddressSanitizer and UBSan, plus the Python mirror
# of the generator that must agree with the shared golden vectors.
# Exit status: 0 all pass, 1 a test fails, 2 the build fails or inputs are missing.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
core="$here/../../core"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python3 -I "$here/golden_mirror.py" check "$here/golden.txt" || {
  echo "run.sh: golden.txt differs from the Python mirror" >&2
  exit 1
}
c++ -std=c++17 -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined -Wall -Wextra \
  -I"$core" -I"$here" "$core/fixture_core.cpp" "$here/test_core.cpp" -o "$work/test_core" || exit 2
"$work/test_core" "$here/golden.txt"
