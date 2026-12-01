# Design D counterexamples (baseline model)

Each counterexample below is the first one the model's exhaustive search found. They come from `suite-all-depth4.txt` (`python3 -I txn_model.py --suite all --depth 4`), first configuration: design D, stock keyboot, marginal record programs allowed.

## How to read a trace

- **One line per boot.**
  - `reset=L` is a power-on-class reset: the keyboot picks Launcher.
  - `reset=O` is any other reset: the keyboot boots the otadata app, falling back to Launcher if it's invalid.
- **`res={('lra', 1): False}`:** on this boot, the marginal cells in record slot 1 read invalid.
- **`ops[i] NAME torn#k` / `crash-before`:** power was cut during, or just before, Launcher's i-th flash operation in that session.
- **`guest X wrote`:** the bootloader started guest X and it changed its data. In the model, every guest run writes.

## 1. Lost guest writes after a marginal STAGED record (INV3, 3 faults)

```
reset=L -> Launcher [SD absent] => refused:no-sd
reset=O -> guest A wrote
reset=L -> Launcher: ops[10] prog-lra0:STAGEDA->B torn#1
reset=O res={('lra', 0): True} -> Launcher: ops[2] erase-lra1 crash-before
reset=O res={('lra', 0): False} -> guest B wrote
reset=L res={('lra', 0): False} -> Launcher: ops[9] prog-lra1:ACTIVEB-> torn#1
```

1. The STAGED(A→B) record program is interrupted and left marginal.
2. On the next boot it reads valid, so D rolls forward and makes B bootable (header with magic) before ACTIVE is written. Power is cut again.
3. B boots on an O-class reset and writes data. The record still isn't ACTIVE: this is the pre-ACTIVE guest window.
4. Launcher now reads STAGED as invalid. The older STAGING record wins, and D "restarts at step 3": it erases and re-stages B from its old generation, **over the data B just wrote**.

## 2. Guest boots on torn `nvs` (INV1, 2 faults)

```
reset=L -> Launcher [SD absent] => refused:no-sd
reset=O -> guest A wrote
reset=L -> Launcher [SD absent] => refused:no-sd
reset=O -> guest A wrote
reset=L -> Launcher: ops[10] prog-lra0:STAGEDA->B torn#1
reset=O res={('lra', 0): False} -> Launcher: ops[4] nvs:=('B', 0) torn#0
reset=L res={('lra', 0): True} -> Launcher => switched
normal use
```

1. STAGED is marginal and reads invalid. D re-stages from STAGING and is interrupted while writing `nvs`, leaving it torn.
2. On the next boot STAGED reads valid again. D's roll-forward trusts it, enables B, writes ACTIVE, and B runs on torn `nvs`.

## 3. Both records lost (STUCK: no record, 2 faults)

```
… reset=L -> Launcher: ops[10] prog-lra1:STAGEDB->A torn#1
reset=O res={('lra', 1): True} -> Launcher: ops[3] prog-lra0:ACTIVEA-> torn#1
reset=L res={('lra', 0): False, ('lra', 1): False} -> Launcher => recovery:no-record
```

1. D's next record write erases the other slot, which holds the only *stable* record, while the newest record is marginal.
2. Both slots can then read invalid, and the device needs owner intervention.
3. P avoids this by re-persisting the authoritative record **in place** before acting. Mutant `rp_other_slot` reproduces this failure in P.

## 4. The pre-ACTIVE guest, as an observation

D has no INV2 check: its record never says a guest may run before ACTIVE. The model therefore counts such runs as observations, not violations. At depth 4:

- `D:B-ran-while-record-STAGED=815` and `D:B-ran-while-record-STAGING=2339`;
- `D:A-ran-while-record-STAGED=1669` and `D:A-ran-while-record-STAGING=723`.

Every one of them is a schedule in which a guest executed, and wrote, before the switch was committed.

## Rates

| Run | D result | P result |
|---|---|---|
| Random, 100k runs, ≤ 12 faults, seed 7 (`deep-runs.txt`) | **312 runs** violate INV1 or INV3: INV1 58 + 102, INV3 57 + 95 | 0 |
| Exhaustive, torn reads always invalid (`deep-runs.txt`) | none to depth 5 | — |
