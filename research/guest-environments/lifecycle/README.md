# Lifecycle Stage 0 research (#9, #77)

Host-only research for the stateful firmware lifecycle (issue #9, Session D, reactivated 2026-12-10). Nothing here is
product code, a `cardlab` dependency or hardware evidence.

## Provenance of the placement replay

`replay_post_stage8.py` is the 2026-12-10 scratch replay of Launcher 3.0.0 placement on the post-Stage-8 layout,
committed here unchanged before any refactor.

| Item | Value |
|---|---|
| Original SHA-256 | `7fe0e195bdbc31bc626d98e93a2c53d28978aaebe5d59a1d84de1ab7bdc497a8` |
| Its recorded output | `results/replay-post-stage8-public.json`, SHA-256 `8e30d53b3fa84c82b402085a1ce6f69f10bf93f5a0a6c8ff66410a4d1fcce88b` |
| Inputs (public release assets, never executed) | Meshtastic 2.7.26 ADV `factory.bin` `fcac1774fa88b5bf44662bcefa74e33879a68c3e8b057b9bd441bec98f590959`; Bit Pirate v1.8 `822f66b83f25140964a1e8f25c2853f79bbf6da5498623169607c0467c8d5eab` |
| Reused logic (read-only) | `research/firmware-catalog/inspect_images.py` (install sizing, first fit); `tools/cardlab/src/cardlab/image.py` `_compacted_offsets` (delete compaction) |
| Rules | Launcher `3.0.0` (`4b06de691df15b0fe6a9f09f56d1d107bbf32b12`) |
| Re-run | 2026-12-10, CPython 3.12.15, repository at `8d2dc7b`: byte-identical output |

Command (from the repository root; the firmware files are not in Git):

```sh
python3 -I -B research/guest-environments/lifecycle/replay_post_stage8.py . MESHTASTIC_FACTORY_BIN BIT_PIRATE_BIN
```

**Evidence limits:** the replay applies Launcher 3.0.0's placement and compaction rules as the repository's inspector
and `cardlab` model them. Its moves and layouts are **modelled, not observed** on a device.

**Refactor (after the original commit):** `replay()` returns the dictionary the CLI prints, so
`tests/test_lifecycle_replay.py` can run it on synthetic merged images built in the test (no firmware in Git). The CLI
output on the public inputs stayed byte-identical. `normalize_ota=True` adds Launcher's OTA renumbering after a delete
(`normalizeOtaSubtypes`, `app_registry.cpp:138-144, 482` @ `4b06de6`), which the original omits; offsets are unchanged.
