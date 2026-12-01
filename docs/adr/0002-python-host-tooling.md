# ADR-0002: Python for host-side tooling

- Status: Accepted
- Date: 2026-11-30

Host tools here mostly parse binary firmware structures: partition tables, ESP image headers, otadata, SPIFFS, and later NVS and manifests. The surrounding ecosystem (esptool, ESP-IDF's generators) is Python. The owner's own scripts are bash, tested with bats.

**Decision.** Host tooling is a Python ≥ 3.12 package under `tools/cardlab`, standard library only at runtime, managed with `uv`, and checked with pytest, ruff and `mypy --strict`. It adopts the owner's script CLI contract unchanged:
- `--help` prints to stdout;
- output is JSON on stdout with `"version": 1`;
- exit codes follow the shared table;
- commands are read-only by default, and writes need an explicit opt-in flag.

Bash is reserved for thin wrappers and follows the owner's bash conventions.

**Why not bash.** Byte-level parsing, checksums and structured reports are error-prone in bash and hard to test. Binary parsing here guards against losing data, so correctness matters more than staying in one language.

**Consequences.**
- Contributors need `uv`.
- Generally useful utilities may later move to the owner's scripts repository. A Python utility would need a decision on language there, or a bash port.
