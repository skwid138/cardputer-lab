"""Differential checks: the byte-level model against the abstract model.  RESEARCH ONLY.

Two levels, both on configurations where the two models make the same assumptions
(Policy 'oracle' decisions, fault profile 'abstract', records programmed in one
transaction so a torn record is the abstract all-or-nothing marginal record):

  traces    uninterrupted switch sequences must produce identical op-name traces
            and statuses (`trace_diff`);
  verdicts  exhaustive exploration must reach the same *kinds* of outcome
            (converged, safe stops, STUCK stops, violations) (`verdict_diff`).

Node counts differ by design: the byte model has more crash points per operation
(between an erase and its program, inside each program transaction).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'models'))

import system as sy  # noqa: E402
import txn_model as tm  # noqa: E402


def pair(slots=3, pick='first', conservative=False, reserve=0):
    """A matching (byte Policy, abstract Cfg) pair for G1c without premise R."""
    pol = sy.Policy(slots=slots, pick=pick, reserve=reserve, rec_chunk=128,
                    rec_erase_faults=None if conservative else ())
    cfg = tm.Cfg('P', firm='copy', slots=slots, pick=pick, reserve=reserve, reprogram_torn='invalid',
                 erase_torn=conservative)
    return pol, cfg


def trace_diff(pol, cfg, intents='BABABA'):
    """None if every uninterrupted session matches, else a description of the first difference."""
    st, s = sy.initial_state(pol), tm.initial_state(cfg)
    for n, intent in enumerate(intents):
        tr, st, a = sy.run_session(st, pol, {}, intent)
        tr2, s, b = tm.run_session(s, cfg, {}, intent)
        n1, n2 = [op.name for _x, op in tr], [op.name for _x, op in tr2]
        if (n1, a) != (n2, b):
            return f'session {n} ({intent}): byte {a} {n1} != abstract {b} {n2}'
        st, v1 = sy.guest_run(st, pol, {}, intent)
        s, v2 = tm.guest_run(s, cfg, {}, intent, None)
        if v1 or v2:
            return f'session {n}: guest run {v1} / {v2}'
    return None


def kind(outcome):
    """'converged', 'safe-stop:refused:no-sd', 'INV3:lost-writes-of-B', ... (counts dropped)."""
    return str(outcome)


def verdict_diff(pol, cfg, depth):
    o1, _obs1, _f1, n1 = sy.explore(pol, depth=depth, stop_first=False)
    o2, _obs2, _f2, n2 = tm.explore(cfg, depth=depth, stop_first=False)
    k1, k2 = {kind(k) for k in o1}, {kind(k) for k in o2}
    return dict(byte_only=sorted(k1 - k2), abstract_only=sorted(k2 - k1), byte=o1, abstract=o2,
                byte_nodes=n1, abstract_nodes=n2)
