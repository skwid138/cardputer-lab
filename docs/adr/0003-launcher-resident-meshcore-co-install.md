# ADR-0003: Launcher co-install with a resident MeshCore and one guest

- Status: Accepted. Historically scoped: it records the configuration validated in Stage 8, not the lab's future firmware-lifecycle architecture ([#9](https://github.com/skwid138/cardputer-lab/issues/9))
- Date: 2026-12-10 (layout chosen by the owner 2026-11-30; validated and accepted 2026-12-10)

## Context

The Cardputer holds a MeshCore identity that must not be lost, and the owner wanted to run other firmware beside it. Stock M5Launcher 3.0.0 installs firmwares from SD into app slots, but records no owner for a data partition: an install adopts any partition with the label it declares, and most firmwares, zbruceli MeshCore v0.5.0 included, use `spiffs`. [Rehearsal attempt 1](../research/m5launcher-rehearsal-attempt-1.md) lost a disposable identity to that collision. Keeping MeshCore's original 1.5 MiB data partition left no room for the first guest, Bit Pirate.

It passes the three ADR gates: it is hard to reverse (the real identity now lives in this layout, and changing it means gated full-flash work), surprising without context (a renamed partition, a registry link deliberately left pointing at another app's partition, a lab build instead of the release), and the result of real trade-offs (below).

## Decision

The device runs this configuration, validated once in Stage 8, on one device and on success paths only ([#5](https://github.com/skwid138/cardputer-lab/issues/5), [record](../research/m5launcher-stage-8-record.md)):

1. **Stock Launcher 3.0.0** in `app0`, unmodified.
2. **A resident MeshCore that is never deleted,** in `meshco`, with its node data in a dedicated 448 KiB SPIFFS partition, **`mcdata`**. The partition was renamed from `spiffs` with Apply Changes, is the first and lowest-offset SPIFFS partition, and is linked to no app in Launcher's registry, so deleting an app can't erase it. Partition Manager can still format or remove it; the guide's rules forbid that without a reviewed plan.
3. **The strict label mount:** the resident is the lab's build `0.5.0-lab.1+8f9fc03b` (zbruceli v0.5.0 with fork PRs #1 and #2), which mounts only the partition labelled `mcdata` and stops without changing anything if that is missing or ambiguous. The stock release's table-order rule stays enforced by the gates and checkpoints, for any stock MeshCore.
4. **One guest at a time, with its own `spiffs`:** Bit Pirate v1.8 today. Only guests the [firmware catalog](../ecosystem/firmware-compatibility.md) classes compatible, or compatible with conditions, at their exact assets.
5. **Recovery by full flash image,** bound by the recovery session, never by Launcher's `/bkp`.

## Consequences and trade-offs

- **Guest capacity:** a guest gets about 4.7 MiB of flash for its app and data. Images that don't fit beside the resident (Bruce 1.17, UIFlow2) are out. MeshCore's own caps use at most about 31% of `mcdata`.
- **Stock Launcher's data-ownership hazards stay:** MeshCore's registry link points at the guest's `spiffs`, so the tile's backup and restore would act on the guest. Deleting, reinstalling, "Use … partition" installs, partition edits and 3.1.0's Update can destroy or misattribute data ([#77](https://github.com/skwid138/cardputer-lab/issues/77)). Only rules and documentation guard against them.
- **Recovery is coarse:** the only verified recovery is restoring a bound full image. Restoring the pre-migration image undoes the migration; a recovery point for this layout is [#76](https://github.com/skwid138/cardputer-lab/issues/76).
- **The strict mount exists only in the lab build** ([#29](https://github.com/skwid138/cardputer-lab/issues/29)). A stock MeshCore relies on table order alone.
- **Compatibility, not isolation:** any firmware can still read, erase or format any partition, and NVS is shared.

## Alternatives considered

- **Keep MeshCore's 1.5 MiB data partition (Option B):** Bit Pirate doesn't fit (7.26 of 6.56 MiB).
- **A shared `spiffs`:** a storage collision by design; attempt 1 showed it.
- **The stock release as the resident:** it ran in the disposable session, but its mount depends on table order alone.
- **No Launcher:** standalone MeshCore, with no co-install. It remains the rollback state.

## Why the lifecycle architecture stays open

This ADR fixes what was validated, not where the lab is going. The objective in #9 is on-device, stateful firmware lifecycle management: choose a firmware from SD, save the outgoing app's state, replace it, restore the chosen app's state (or start it deliberately fresh) and boot it safely, with a computer needed only for development, verification and emergency recovery. MeshCore stays the primary firmware, but **permanent residency is optional**. Stock Launcher lacks what that needs (a data-ownership record, verified backups, a fail-closed restore before boot; #17–#21, #77), so the architecture is still being compared. When the owner selects one, a new ADR supersedes this one, and this file stays.
