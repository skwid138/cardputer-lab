"""Synthetic SD-card file store with power-loss behaviour.  RESEARCH ONLY.

A dictionary of named files.  No real filesystem, card or device is involved.

Each fault is an explicit, named assumption:
  SD-ABSENT  the card is missing for a whole Launcher session (every access fails).
  SD-TORN    a write cut by power loss leaves a truncated file (FatFs appnote: an
             interrupted write can leave the file in its initial state or damaged [V]).
  SD-REVERT  a write that was synced and read back successfully reverts at the next
             power cut, as if the card had not yet made it durable (the read-back was
             served from the card's volatile state).  Only writes made since the
             current Launcher session started can revert; earlier ones are durable.
             [S by analogy: SSD/MLC power-loss studies; no SD-specific source found.]
  SD-ROT     a committed file later becomes unreadable (a detectable media fault, the
             abstract model's `gen_rot`).
"""
from __future__ import annotations


class SDAbsent(Exception):
    """The card is not present (SD-ABSENT)."""


class SD:
    __slots__ = ('files', 'pending', 'present')

    def __init__(self, files=None, pending=(), present=True):
        self.files = dict(files or {})      # name -> bytes (the card's current view)
        self.pending = tuple(pending)       # (name, previous bytes or None), oldest first
        self.present = present

    def key(self):
        return (tuple(sorted(self.files.items())), self.pending, self.present)

    def copy(self):
        return SD(self.files, self.pending, self.present)

    def read(self, name):
        if not self.present:
            raise SDAbsent()
        return self.files.get(name)

    def names(self):
        if not self.present:
            raise SDAbsent()
        return sorted(self.files)

    def write(self, name, data):
        """Write, sync, close and read back.  Succeeds unless the card is absent."""
        if not self.present:
            raise SDAbsent()
        self.pending += ((name, self.files.get(name)),)
        self.files[name] = bytes(data)

    def tear(self, name, data):
        """SD-TORN: the write was cut; the file holds a truncated prefix."""
        if not self.present:
            raise SDAbsent()
        self.pending += ((name, self.files.get(name)),)
        self.files[name] = bytes(data[: len(data) // 2])

    def settle(self):
        """Everything written so far is durable (start of a new Launcher session)."""
        self.pending = ()

    def revert(self, how):
        """SD-REVERT at a power cut: 'last' undoes the newest write, 'all' every pending one."""
        undo = self.pending[-1:] if how == 'last' else self.pending
        for name, old in reversed(undo):
            if old is None:
                self.files.pop(name, None)
            else:
                self.files[name] = old
        self.pending = ()

    def rot(self, name):
        """SD-ROT: the file stays but no longer verifies."""
        data = self.files[name]
        self.files[name] = bytes([data[0] ^ 0xFF]) + data[1:]
