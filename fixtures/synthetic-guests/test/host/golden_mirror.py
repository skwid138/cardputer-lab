#!/usr/bin/env python3
"""Independent Python mirror of the fixture generator and manifest, for the shared golden vectors.

  golden_mirror.py write   prints the vectors computed here
  golden_mirror.py check FILE   exits 0 when FILE (golden.txt) equals what this mirror computes

The C++ host test checks the same golden.txt against fixture_core.cpp, so the two
implementations agree on every vector (a one-sided golden file would only pin one of them).
"""
import hashlib
import sys

M = (1 << 64) - 1
CHUNK, PAYLOAD_PCT = 16000, 97
PERMILLE = {"empty": 0, "p25": 250, "p75": 750, "near-full": 850}
PARTITION = 0x70000
IDS = [("fixture-a", 0xA11CE5EED0000001), ("fixture-b", 0xB0B5EED000000002)]


def mix(z):
    z &= M
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M
    return z ^ (z >> 31)


def fnv(s):
    h = 0xCBF29CE484222325
    for c in s.encode():
        h = ((h ^ c) * 0x100000001B3) & M
    return h


def gen(app, seed, index, offset, n):
    key = mix(fnv(app) ^ mix(seed) ^ mix(index + 1))
    out = bytearray()
    for pos in range(offset, offset + n):
        w = mix((key + (pos // 8 + 1) * 0x9E3779B97F4A7C15) & M)
        out.append((w >> (8 * (pos % 8))) & 255)
    return bytes(out)


def plan(profile, partition):
    left = partition * PERMILLE[profile] // 1000 * PAYLOAD_PCT // 100
    sizes = []
    while left > 0:
        sizes.append(min(left, CHUNK))
        left -= sizes[-1]
    return sizes


def manifest(app, seed, profile, partition):
    m = f"fixture-manifest 1\napp {app}\nseed 0x{seed:016x}\nprofile {profile}\npartition_size {partition}\n"
    for i, size in enumerate(plan(profile, partition)):
        m += f"file {size} {hashlib.sha256(gen(app, seed, i, 0, size)).hexdigest()} /data/{i:03d}.bin\n"
    m += f"manifest_sha256 {hashlib.sha256(m.encode()).hexdigest()}\n"
    return m


def vectors():
    out = []
    for app, seed in IDS:
        out.append(f"gen {app} 0x{seed:016x} 0 0 {gen(app, seed, 0, 0, 16).hex()}")
        out.append(f"gen {app} 0x{seed:016x} 3 1000 {gen(app, seed, 3, 1000, 16).hex()}")
        out.append(f"filesha {app} 0x{seed:016x} 0 16000 {hashlib.sha256(gen(app, seed, 0, 0, 16000)).hexdigest()}")
        for profile in PERMILLE:
            m = manifest(app, seed, profile, PARTITION)
            n = len(plan(profile, PARTITION))
            out.append(f"manifest {app} 0x{seed:016x} {profile} {PARTITION} files={n} {hashlib.sha256(m.encode()).hexdigest()}")
    out.append(f"sha256 abc {hashlib.sha256(b'abc').hexdigest()}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    if sys.argv[1:2] == ["write"]:
        sys.stdout.write(vectors())
    elif sys.argv[1:2] == ["check"] and len(sys.argv) == 3:
        sys.exit(0 if open(sys.argv[2]).read() == vectors() else 1)
    else:
        sys.exit(2)
