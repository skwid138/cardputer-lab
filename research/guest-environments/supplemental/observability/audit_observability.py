#!/usr/bin/env python3
"""Static observability audit for explicit-state storage models.  RESEARCH ONLY.

Flags places where *protocol* functions read simulator ground truth instead of going
through the model's observation API.  It is a lint, not a proof: it reports syntactic
reads of named hidden fields / oracle methods inside named protocol functions, and the
reviewer classifies each hit (true positive, benign-under-assumption, false positive).

Usage:
  python3 audit_observability.py txn   <path/to/txn_model.py>
  python3 audit_observability.py byte  <path/to/harness/system.py>
  python3 audit_observability.py txn   <file> --json

The spec for each target lists:
  protocol    functions that model Launcher decisions (must use observations only)
  hidden      attribute names on the state that hold ground truth, with a category
  oracle_calls  method/function names that expose ground truth (charge levels etc.)
  guards      attribute comparisons that mark a branch as an explicitly declared oracle
              policy (reported, but tagged 'declared')
Observation helpers (rd_slot, rd_magic, authoritative, rd, read_store, ...) are not
listed: reads through them are not flagged because they never appear as hidden-field
accesses inside protocol code.
"""
from __future__ import annotations

import ast
import json
import sys

# Category keys follow the owner's brief (section 3, A.2).
CATS = {
    'blank': 'blank-slot detection / slot occupancy',
    'auth': 'authoritative record selection',
    'empty': "B1'' empty-vs-unreadable store",
    'unit': 'data-unit validity / content',
    'done': 'completed-operation status',
    'sd': 'SD generation durability / readability',
    'prev': 'whether a previous session completed an operation',
    'fault': 'knowledge of the fault class / cell margin',
    'image': 'image validity / magic byte',
}

SPECS = {
    'txn': dict(
        protocol={'session_P', 'leave_P', 'stage_P', 'write_record', 'scrub_others', 'blank_slot',
                  'blank_entry', 'collect', 'repersist', 'pick_slot', 'torn_seen', 'find_committed',
                  'capture', 'precheck', 'target_gen', 'source', 'session_D', 'stage_D'},
        # attribute name -> category.  'lra' and 'magic' hold raw ground truth (a marginal
        # record is ('U', rec), a marginal magic is ('U', a, b)); the observation API is
        # rd_slot()/rd_magic().  hdr/body/data/nvs are deterministic in the abstract
        # model, so direct reads equal a hash check *only while torn content reads
        # stably* (fault level L2).
        hidden={'lra': 'blank', 'magic': 'image', 'hdr': 'image', 'body': 'image',
                'data': 'unit', 'nvs': 'unit', 'corrupt': 'sd', 'gens': 'sd', 'heads': 'sd',
                'sdseq': 'sd', 'ghost': 'prev', 'ver': 'prev', 'sdp': 'sd'},
        oracle_calls={'intact': 'sd', 'image_is': 'image', 'disabled_family': 'image',
                      'gen_by_id': 'sd', 'head': 'sd'},
        guards=set(),
        state_roots={'s', 'ctx'},
    ),
    'byte': dict(
        protocol={'session', 'leave', 'stage', 'reverify', 'write_record', 'scrub_others', 'blank_slot',
                  'collect', 'repersist', 'find_committed', 'capture', 'precheck', 'source',
                  'need_disable', 'disabled_family', 'matches', 'recover_blank', 'holds', 'reads_valid',
                  'is_blank', 'gc_candidate', 'magic_now', 'gen', 'committed', 'head', 'manifest',
                  'gen_unreadable'},
        hidden={'known': 'done', 'ver': 'prev', 'ghost': 'prev', 'srv': 'prev', 'pending': 'sd',
                'sec': 'fault', 'leaky': 'fault'},
        oracle_calls={'pristine': 'blank', 'planes': 'fault', 'weak_mask': 'fault', 'is_weak': 'fault',
                      'weak_sectors': 'fault', 'leak_victims': 'fault', 'solid_live': 'fault',
                      'unit_decode': 'unit', 'live': 'unit'},
        guards={'blank', 'disable', 'skip'},
        state_roots={'st', 'ctx', 'fl', 'self'},
    ),
}


def _src(node, text):
    return ast.get_source_segment(text, node) or ast.dump(node)[:80]


class Audit(ast.NodeVisitor):
    def __init__(self, spec, text):
        self.spec, self.text, self.hits = spec, text, []
        self.func = None
        self.guard_stack = []

    def visit_FunctionDef(self, node):
        outer = self.func
        if node.name in self.spec['protocol']:
            self.func = node.name
        elif outer is None:
            self.func = None
        self.generic_visit(node)
        self.func = outer

    def visit_If(self, node):
        declared = self._is_oracle_guard(node.test)
        self.visit(node.test)
        self.guard_stack.append(declared)
        for n in node.body:
            self.visit(n)
        self.guard_stack.pop()
        for n in node.orelse:
            self.visit(n)

    def _is_oracle_guard(self, test):
        """`pol.<x> == 'oracle'` (or `self.pol.<x> == 'oracle'`) marks a declared oracle."""
        for n in ast.walk(test):
            if isinstance(n, ast.Compare) and isinstance(n.left, ast.Attribute) and \
                    n.left.attr in self.spec['guards'] and \
                    any(isinstance(c, ast.Constant) and c.value == 'oracle' for c in n.comparators):
                return True
        return False

    def _rooted(self, node):
        while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
            node = node.value if not isinstance(node, ast.Call) else node.func
        return isinstance(node, ast.Name) and node.id in self.spec['state_roots']

    def _hit(self, node, kind, cat):
        self.hits.append(dict(line=node.lineno, func=self.func, kind=kind, category=cat,
                              declared_oracle=any(self.guard_stack), expr=_src(node, self.text)))

    def visit_Attribute(self, node):
        if self.func and node.attr in self.spec['hidden'] and self._rooted(node):
            self._hit(node, 'hidden-field', self.spec['hidden'][node.attr])
        self.generic_visit(node)

    def visit_Call(self, node):
        if self.func:
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
            if name in self.spec['oracle_calls']:
                self._hit(node, 'oracle-call', self.spec['oracle_calls'][name])
            # A NOR read at an explicit constant threshold (t=1 or LEVELS) instead of the
            # boot's resolution: a margin read the part does not offer.
            if name == 'read' and isinstance(f, ast.Attribute) and len(node.args) >= 3:
                t = node.args[2]
                if isinstance(t, ast.Constant) or (isinstance(t, ast.Name) and t.id == 'LEVELS'):
                    self._hit(node, 'fixed-threshold-read', 'fault')
        self.generic_visit(node)


def run(target, path):
    text = open(path, encoding='utf-8').read()
    a = Audit(SPECS[target], text)
    a.visit(ast.parse(text))
    # de-duplicate nested attribute chains on the same line/expr
    seen, out = set(), []
    for h in sorted(a.hits, key=lambda h: (h['line'], h['expr'])):
        k = (h['line'], h['kind'], h['category'], h['func'])
        if k in seen:
            continue
        seen.add(k)
        out.append(h)
    return out


def main(argv):
    if len(argv) < 3 or argv[1] in ('-h', '--help') or argv[1] not in SPECS:
        print(__doc__)
        return 0 if len(argv) > 1 and argv[1] in ('-h', '--help') else 2
    hits = run(argv[1], argv[2])
    if '--json' in argv:
        print(json.dumps(dict(version=1, target=argv[1], file=argv[2], hits=hits), indent=1))
        return 0
    for h in hits:
        tag = ' [declared oracle]' if h['declared_oracle'] else ''
        print(f"{h['line']:5d} {h['func']:<16} {h['kind']:<20} {h['category']:<6} {h['expr'][:70]}{tag}")
    print(f'# {len(hits)} hits', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
