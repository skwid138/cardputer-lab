#!/usr/bin/env python3
"""Hottest-slot and total record erases per switch versus slot count, per cleanup rule [model].

    python3 -I slot_sweep.py > results/slot-sweep.txt
"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import record_costs as rc  # noqa: E402
sys.path.insert(0, str(rc.DEFAULT / 'harness'))
sys.path.insert(0, str(rc.DEFAULT / 'models'))
import system as sy  # noqa: E402

print('| slots (rotating, no reserve) | rule | record erases/switch | hottest slot/switch | switches to 100k |')
print('|---|---|---|---|---|')
for blank in ('oracle', 'scrub-all', 'gc-all'):
    for slots in (2, 3, 4, 6, 8, 12, 16):
        r = rc.measure(sy, slots, 'next', dict(blank=blank, rec_chunk=128))
        h = r['hottest_slot_per_switch']
        print(f"| {slots} | {blank} | {r['erases_per_switch']:.2f} | {h:.2f} | {100_000 / h:,.0f} |")
